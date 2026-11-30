/// @file
/// The stack of a crashed thread on Windows, walked from the exception's
/// CONTEXT with the unwind tables of each module: no allocation, so the
/// crash report's exception filter may use it (engine/src/crash/). Reading
/// a thread's registers and stack is the raw layer's work (ADR 0065).
#pragma once

#include <cstddef>
#include <cstdint>
#include <span>

namespace sq::raw {

#if defined(_WIN32)
/// Fill `out` with the return addresses of the stack `context` stands at,
/// innermost first, the context's own instruction first of all: each frame
/// is unwound with RtlLookupFunctionEntry and RtlVirtualUnwind, and a leaf
/// function, which has no unwind entry, by its return address (x64: at the
/// stack pointer; arm64: the link register). Stops at the first address of
/// 0, when it repeats, or when `out` is full.
/// @param context An exception's CONTEXT record, copied, never changed; or
///        null.
/// @param out Where to put the addresses.
/// @return How many were written.
std::size_t walk_stack(const void *context, std::span<std::uintptr_t> out) noexcept;
#endif

} // namespace sq::raw
