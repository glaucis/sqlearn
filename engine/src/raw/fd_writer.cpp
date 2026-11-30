/// @file
/// FdWriter: write(2), retried on EINTR and on a short write; on Windows
/// WriteFile, retried on a short write.
#include "raw/fd_writer.hpp"

#include "raw/fixed_text.hpp"

#if defined(_WIN32)
#include <windows.h>

#include <algorithm>
#else
#include <sys/types.h>
#include <unistd.h>

#include <cerrno>
#endif

#include <cstddef>
#include <cstdint>
#include <string_view>

namespace sq::raw {

namespace {

/// Room for a number's text: "0x" and a std::uintmax_t's 20 digits at most.
constexpr std::size_t number_room = 24;

} // namespace

#if defined(_WIN32)

NativeFile standard_error() noexcept {
    return ::GetStdHandle(STD_ERROR_HANDLE);
}

NativeFile invalid_file() noexcept {
    return INVALID_HANDLE_VALUE;
}

void FdWriter::put(const char *bytes, std::size_t size) noexcept {
    // WriteFile takes at most a DWORD's count: a larger text goes in parts.
    constexpr std::size_t most = 1U << 30U;
    while (ok_ && size > 0) {
        DWORD wrote = 0;
        const auto part = static_cast<DWORD>(std::min(size, most));
        if (::WriteFile(file_, bytes, part, &wrote, nullptr) == 0 || wrote == 0) {
            ok_ = false;
            return;
        }
        bytes += wrote;
        size -= wrote;
    }
}

#else

NativeFile standard_error() noexcept {
    return STDERR_FILENO;
}

NativeFile invalid_file() noexcept {
    return -1;
}

void FdWriter::put(const char *bytes, std::size_t size) noexcept {
    while (ok_ && size > 0) {
        const ssize_t wrote = ::write(file_, bytes, size);
        if (wrote < 0 && errno == EINTR) {
            continue;
        }
        if (wrote <= 0) {
            ok_ = false;
            return;
        }
        const auto count = static_cast<std::size_t>(wrote);
        bytes += count;
        size -= count;
    }
}

#endif

FdWriter &FdWriter::text(std::string_view text) noexcept {
    put(text.data(), text.size());
    return *this;
}

FdWriter &FdWriter::hex(std::uintptr_t value) noexcept {
    FixedText<number_room> digits;
    digits.append("0x").append_number(value, hex_base);
    return text(digits.view());
}

FdWriter &FdWriter::decimal(std::uintmax_t value) noexcept {
    FixedText<number_room> digits;
    digits.append_number(value);
    return text(digits.view());
}

FdWriter &FdWriter::decimal(int value) noexcept {
    if (value < 0) {
        text("-");
        // The magnitude of INT_MIN does not fit an int, but does fit here.
        return decimal(static_cast<std::uintmax_t>(-static_cast<std::intmax_t>(value)));
    }
    return decimal(static_cast<std::uintmax_t>(value));
}

} // namespace sq::raw
