/// @file
/// The stack walk on Windows: RtlVirtualUnwind over a copy of the context.
#include "raw/stack_walk.hpp"

#include <windows.h>

#include <cstddef>
#include <cstdint>
#include <span>

namespace sq::raw {

namespace {

/// The instruction a context stands at.
/// @param frame The context.
/// @return Its program counter.
DWORD64 pc_of(const CONTEXT &frame) noexcept {
#if defined(_M_ARM64)
    return frame.Pc;
#else
    return frame.Rip;
#endif
}

/// Step `frame` out of a leaf function, which keeps no unwind entry: its
/// return address is the link register (arm64) or the word at the stack
/// pointer (x64).
/// @param frame The context, changed to the caller's.
void leave_leaf(CONTEXT &frame) noexcept {
#if defined(_M_ARM64)
    frame.Pc = frame.Lr;
#else
    // The return address the call pushed: the stack pointer's word.
    // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast,performance-no-int-to-ptr)
    frame.Rip = *reinterpret_cast<const DWORD64 *>(frame.Rsp);
    frame.Rsp += sizeof(DWORD64);
#endif
}

} // namespace

std::size_t walk_stack(const void *context, std::span<std::uintptr_t> out) noexcept {
    if (context == nullptr) {
        return 0;
    }
    CONTEXT frame = *static_cast<const CONTEXT *>(context);
    std::size_t count = 0;
    DWORD64 last = 0;
    while (count < out.size()) {
        const DWORD64 pc = pc_of(frame);
        if (pc == 0 || pc == last) {
            break;
        }
        out[count] = static_cast<std::uintptr_t>(pc);
        ++count;
        last = pc;
        DWORD64 base = 0;
        PRUNTIME_FUNCTION function = ::RtlLookupFunctionEntry(pc, &base, nullptr);
        if (function == nullptr) {
            leave_leaf(frame);
            continue;
        }
        PVOID handler_data = nullptr;
        DWORD64 establisher = 0;
        (void)::RtlVirtualUnwind(UNW_FLAG_NHANDLER, base, pc, function, &frame, &handler_data,
                                 &establisher, nullptr);
    }
    return count;
}

} // namespace sq::raw
