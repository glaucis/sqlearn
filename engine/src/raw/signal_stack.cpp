/// @file
/// The alternate signal stack, through sigaltstack(2).
#include "raw/signal_stack.hpp"

#include <cstddef>
// Kept: include-what-you-use asks for <csignal>, for sigaltstack and
// stack_t; on Linux clang-tidy finds them in glibc's <signal.h> and bits/,
// which engine/.clang-tidy ignores, and would call <csignal> unused.
#include <csignal> // IWYU pragma: keep
#include <span>

namespace sq::raw {

bool use_signal_stack(std::span<std::byte> spare, std::size_t enough) noexcept {
    stack_t current{};
    if (::sigaltstack(nullptr, &current) == 0 &&
        (static_cast<unsigned>(current.ss_flags) & static_cast<unsigned>(SS_DISABLE)) == 0 &&
        current.ss_size >= enough) {
        return true;
    }
    stack_t stack{};
    stack.ss_sp = spare.data();
    stack.ss_size = spare.size();
    stack.ss_flags = 0;
    return ::sigaltstack(&stack, nullptr) == 0;
}

} // namespace sq::raw
