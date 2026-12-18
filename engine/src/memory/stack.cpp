/// @file
/// The stack left to the calling thread, one function a place: no
/// dependency, no library of ours.
#include "memory/memory.hpp"

#include <algorithm>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <functional>
#include <optional>
#include <span>
#include <vector>

#if defined(__APPLE__)
#include <pthread.h>
#include <sys/mman.h>
#include <unistd.h>
#elif defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <intrin.h>
#else
#include <pthread.h>
#include <sys/mman.h>
#include <unistd.h>
#endif

namespace sq::memory {

namespace {

/// Return the stack between a local of the caller and the stack's lowest
/// address, the stack growing down on every place sqlearn builds for.
/// @param low The lowest address of the thread's stack.
/// @return The bytes left, or nothing when the local lies outside it.
std::optional<std::size_t> above(std::uintptr_t low) {
    // This frame's address on the thread's own stack: never a local's,
    // which AddressSanitizer may keep on a stack of its own (its
    // use-after-return check), and nothing is read through it.
#if defined(_MSC_VER) && !defined(__clang__)
    const auto at = std::bit_cast<std::uintptr_t>(_AddressOfReturnAddress());
#else
    const auto at = std::bit_cast<std::uintptr_t>(__builtin_frame_address(0));
#endif
    if (at <= low) {
        return std::nullopt;
    }
    return static_cast<std::size_t>(at - low);
}

} // namespace

std::optional<std::size_t> stack_left() {
#if defined(__APPLE__)
    pthread_t self = pthread_self();
    // pthread_get_stackaddr_np gives the stack's top, its highest address.
    const auto top = std::bit_cast<std::uintptr_t>(pthread_get_stackaddr_np(self));
    const std::size_t size = pthread_get_stacksize_np(self);
    if (top < size) {
        return std::nullopt;
    }
    return above(top - size);
#elif defined(_WIN32)
    ULONG_PTR low = 0;
    ULONG_PTR high = 0;
    GetCurrentThreadStackLimits(&low, &high);
    return above(static_cast<std::uintptr_t>(low));
#else
    pthread_attr_t attributes;
    if (pthread_getattr_np(pthread_self(), &attributes) != 0) {
        return std::nullopt;
    }
    void *low = nullptr;
    std::size_t size = 0;
    const int read = pthread_attr_getstack(&attributes, &low, &size);
    (void)pthread_attr_destroy(&attributes);
    if (read != 0) {
        return std::nullopt;
    }
    return above(std::bit_cast<std::uintptr_t>(low));
#endif
}

std::optional<std::size_t> stack_used() {
#if defined(_WIN32)
    // The committed pages are the stack's top part, from its highest
    // address down to the deepest page the thread touched; below them the
    // guard page, then pages only reserved. VirtualQuery answers for the
    // page holding the address asked and those above it alike, so the walk
    // starts at the stack's lowest address, region by region, and the first
    // committed region that is no guard is where the thread reached.
    ULONG_PTR low = 0;
    ULONG_PTR high = 0;
    GetCurrentThreadStackLimits(&low, &high);
    auto at = static_cast<std::uintptr_t>(low);
    while (at < high) {
        MEMORY_BASIC_INFORMATION pages{};
        if (VirtualQuery(std::bit_cast<LPCVOID>(at), &pages, sizeof pages) == 0 ||
            pages.RegionSize == 0) {
            return std::nullopt;
        }
        const auto base = std::bit_cast<std::uintptr_t>(pages.BaseAddress);
        if (pages.State == MEM_COMMIT && (pages.Protect & PAGE_GUARD) == 0) {
            return base >= high ? std::nullopt
                                : std::optional<std::size_t>(static_cast<std::size_t>(high - base));
        }
        at = base + pages.RegionSize;
    }
    return std::nullopt;
#else
    return std::nullopt;
#endif
}

namespace {

/// What a thread of `deepest_on_a_stack` runs, and what it threw.
struct Measured {
    const std::function<void()> *work;
    std::exception_ptr thrown;
    std::optional<std::size_t> committed;
};

#if defined(_WIN32)
/// Run the work, then read how much of its stack the thread committed.
DWORD WINAPI measured_thread(LPVOID argument) {
    auto *measured = static_cast<Measured *>(argument);
    try {
        (*measured->work)();
    } catch (...) {
        measured->thrown = std::current_exception();
    }
    measured->committed = stack_used();
    return 0;
}
#else
/// The byte a painted stack holds until the thread writes over it.
constexpr unsigned char paint = 0xA5;

/// Run the work.
void *measured_thread(void *argument) {
    auto *measured = static_cast<Measured *>(argument);
    try {
        (*measured->work)();
    } catch (...) {
        measured->thrown = std::current_exception();
    }
    return nullptr;
}
#endif

} // namespace

std::optional<std::size_t> deepest_on_a_stack(std::size_t size, const std::function<void()> &work) {
    Measured measured{.work = &work, .thrown = nullptr, .committed = std::nullopt};
#if defined(_WIN32)
    // Reserved, not committed: the thread commits a guard page at a time as
    // it goes deeper, so what it committed is the deepest it went.
    HANDLE thread = CreateThread(nullptr, size, measured_thread, &measured,
                                 STACK_SIZE_PARAM_IS_A_RESERVATION, nullptr);
    if (thread == nullptr) {
        return std::nullopt;
    }
    (void)WaitForSingleObject(thread, INFINITE);
    (void)CloseHandle(thread);
    if (measured.thrown) {
        std::rethrow_exception(measured.thrown);
    }
    return measured.committed;
#else
    // A stack of our own, painted, its lowest page a guard: the deepest the
    // thread went is the lowest byte no longer the paint.
    const auto page = static_cast<std::size_t>(sysconf(_SC_PAGESIZE));
    // The guard page is the lowest of `size`, as a thread the system makes
    // has its guard within the size asked, and outside the stack the thread
    // is given, so `stack_left` there counts none of it.
    const std::size_t pages = std::max<std::size_t>((size + page - 1) / page, 2);
    std::vector<unsigned char> buffer((pages + 1) * page, paint);
    const auto start = std::bit_cast<std::uintptr_t>(buffer.data());
    const std::uintptr_t aligned = (start + page - 1) / page * page;
    const std::size_t length = pages * page;
    const std::span<unsigned char> stack =
        std::span<unsigned char>(buffer).subspan(static_cast<std::size_t>(aligned - start), length);
    unsigned char *const base = stack.data();
    if (mprotect(base, page, PROT_NONE) != 0) {
        return std::nullopt;
    }
    pthread_attr_t attributes;
    (void)pthread_attr_init(&attributes);
    const bool set =
        pthread_attr_setstack(&attributes, stack.subspan(page).data(), length - page) == 0;
    pthread_t thread{};
    const bool made = set && pthread_create(&thread, &attributes, measured_thread, &measured) == 0;
    (void)pthread_attr_destroy(&attributes);
    if (made) {
        (void)pthread_join(thread, nullptr);
    }
    (void)mprotect(base, page, PROT_READ | PROT_WRITE);
    if (!made) {
        return std::nullopt;
    }
    if (measured.thrown) {
        std::rethrow_exception(measured.thrown);
    }
    const std::span<const unsigned char> painted = stack.subspan(page);
    const auto reached =
        std::ranges::find_if(painted, [](unsigned char byte) { return byte != paint; });
    return static_cast<std::size_t>(painted.end() - reached);
#endif
}

} // namespace sq::memory
