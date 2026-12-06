/// @file
/// The loaded images, from dyld on macOS, the process's modules on Windows
/// and dl_iterate_phdr elsewhere.
#include "raw/images.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <span>
#include <string_view>

#if defined(_WIN32)
#include <windows.h>
// After windows.h, which it needs.
#include <psapi.h>

#include <array>
#elif defined(__APPLE__)
#include <mach-o/dyld.h>
#include <mach-o/getsect.h>
#include <mach-o/loader.h>
// ucontext_t and its machine state alone: <ucontext.h> declares the
// deprecated context routines, and refuses to compile without
// _XOPEN_SOURCE.
#include <sys/ucontext.h> // IWYU pragma: keep
// IWYU pragma: no_include <ucontext.h>
// IWYU pragma: no_include <arm/_mcontext.h>
// IWYU pragma: no_include <mach/arm/_structs.h>
#else
#include <elf.h>
#include <link.h>
#include <sys/ucontext.h>
#endif

namespace sq::raw {

namespace {

/// Copy `name` into `names` after its first `used` bytes, NUL-terminated,
/// when it fits whole.
/// @param name The loader's copy, or null.
/// @param names The room for every image's path.
/// @param used How many of its bytes are taken; moved past the copy.
/// @return The copy; null for a null or empty name; names_full.data() when it
///         does not fit.
const char *keep_name(const char *name, std::span<char> names, std::size_t &used) noexcept {
    if (name == nullptr || name[0] == '\0') {
        return nullptr;
    }
    const std::string_view text(name);
    // used never passes names.size(): it moves only past a copy that fit.
    if (names.size() - used <= text.size()) {
        return names_full.data();
    }
    const std::span<char> copy = names.subspan(used, text.size() + 1);
    std::ranges::copy(text, copy.begin());
    copy.back() = '\0';
    used += copy.size();
    return copy.data();
}

} // namespace

#if defined(_WIN32)

std::size_t loaded_images(std::span<Image> out, std::span<char> names) noexcept {
    // A Python process with DuckDB loads a few hundred modules; the table
    // keeps as many as out holds, in the loader's order.
    constexpr std::size_t most = 1024;
    std::array<HMODULE, most> modules{};
    DWORD needed = 0;
    if (::EnumProcessModules(::GetCurrentProcess(), modules.data(),
                             static_cast<DWORD>(sizeof(HMODULE) * modules.size()), &needed) == 0) {
        return 0;
    }
    const std::size_t total = std::min<std::size_t>(needed / sizeof(HMODULE), modules.size());
    std::size_t used = 0;
    std::size_t count = 0;
    // A module's path: MAX_PATH is not a limit with long paths on, so more.
    constexpr std::size_t path_room = 4096;
    std::array<char, path_room> path{};
    for (std::size_t i = 0; i < total && count < out.size(); ++i) {
        MODULEINFO info{};
        if (::GetModuleInformation(::GetCurrentProcess(), modules.at(i), &info, sizeof(info)) ==
            0) {
            continue;
        }
        Image &image = out[count];
        image.load = reinterpret_cast<std::uintptr_t>(info.lpBaseOfDll);
        image.start = image.load;
        image.end = image.start + info.SizeOfImage;
        const DWORD length =
            ::GetModuleFileNameA(modules.at(i), path.data(), static_cast<DWORD>(path.size()));
        image.path =
            length == 0 || length >= path.size() ? nullptr : keep_name(path.data(), names, used);
        ++count;
    }
    return count;
}

#elif defined(__APPLE__)

std::size_t loaded_images(std::span<Image> out, std::span<char> names) noexcept {
    std::size_t used = 0;
    std::size_t count = 0;
    const std::uint32_t total = _dyld_image_count();
    for (std::uint32_t i = 0; i < total && count < out.size(); ++i) {
        const mach_header *header = _dyld_get_image_header(i);
        if (header == nullptr || header->magic != MH_MAGIC_64) {
            continue;
        }
        unsigned long size = 0;
        // Every image sqlearn runs in is 64-bit (MH_MAGIC_64 above).
        const auto *header64 = reinterpret_cast<const mach_header_64 *>(header);
        const std::uint8_t *text = getsegmentdata(header64, "__TEXT", &size);
        if (text == nullptr) {
            continue;
        }
        Image &image = out[count];
        image.load = reinterpret_cast<std::uintptr_t>(header);
        image.start = reinterpret_cast<std::uintptr_t>(text);
        image.end = image.start + size;
        image.path = keep_name(_dyld_get_image_name(i), names, used);
        ++count;
    }
    return count;
}

#else

namespace {

/// Where dl_iterate_phdr's callback writes.
struct Filling {
    std::span<Image> out;  ///< The images' room.
    std::size_t count;     ///< How many are written.
    std::span<char> names; ///< The room for their paths.
    std::size_t used;      ///< How many of its bytes are taken.
};

/// dl_iterate_phdr's callback: one image, each executable segment's range
/// joined into one.
/// @param info The image.
/// @param size The size of `info`.
/// @param data The Filling.
/// @return 0 to go on, 1 when `out` is full.
int add_image(dl_phdr_info *info, std::size_t size, void *data) noexcept {
    (void)size;
    auto &filling = *static_cast<Filling *>(data);
    if (filling.count == filling.out.size()) {
        return 1;
    }
    std::uintptr_t start = UINTPTR_MAX;
    std::uintptr_t end = 0;
    for (ElfW(Half) i = 0; i < info->dlpi_phnum; ++i) {
        const ElfW(Phdr) &segment = info->dlpi_phdr[i];
        if (segment.p_type == PT_LOAD && (segment.p_flags & PF_X) != 0) {
            const std::uintptr_t first = info->dlpi_addr + segment.p_vaddr;
            start = first < start ? first : start;
            end = first + segment.p_memsz > end ? first + segment.p_memsz : end;
        }
    }
    if (end == 0) {
        return 0;
    }
    Image &image = filling.out[filling.count];
    image.load = info->dlpi_addr;
    image.start = start;
    image.end = end;
    // The program itself has an empty name.
    image.path = keep_name(info->dlpi_name, filling.names, filling.used);
    ++filling.count;
    return 0;
}

} // namespace

std::size_t loaded_images(std::span<Image> out, std::span<char> names) noexcept {
    Filling filling{out, 0, names, 0};
    dl_iterate_phdr(add_image, &filling);
    return filling.count;
}

#endif

const Image *image_of(std::span<const Image> images, std::uintptr_t address) noexcept {
    for (const Image &image : images) {
        if (address >= image.start && address < image.end) {
            return &image;
        }
    }
    return nullptr;
}

std::uintptr_t context_pc(const void *context) noexcept {
    if (context == nullptr) {
        return 0;
    }
#if defined(_WIN32)
    const auto *record = static_cast<const CONTEXT *>(context);
#if defined(_M_ARM64)
    return static_cast<std::uintptr_t>(record->Pc);
#else
    return static_cast<std::uintptr_t>(record->Rip);
#endif
#else
    const auto *ucontext = static_cast<const ucontext_t *>(context);
#if defined(__APPLE__) && defined(__aarch64__)
    // NOLINTNEXTLINE(misc-include-cleaner): the SDK's accessor, from <sys/ucontext.h>
    return __darwin_arm_thread_state64_get_pc(ucontext->uc_mcontext->__ss);
#elif defined(__APPLE__) && defined(__x86_64__)
    return ucontext->uc_mcontext->__ss.__rip;
#elif defined(__linux__) && defined(__aarch64__)
    return ucontext->uc_mcontext.pc;
#elif defined(__linux__) && defined(__x86_64__)
    return static_cast<std::uintptr_t>(ucontext->uc_mcontext.gregs[REG_RIP]);
#else
    (void)ucontext;
    return 0;
#endif
#endif
}

std::uintptr_t address_of(const void *pointer) noexcept {
    return reinterpret_cast<std::uintptr_t>(pointer);
}

} // namespace sq::raw
