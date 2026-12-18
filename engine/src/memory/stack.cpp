/// @file
/// The stack left to the calling thread, one function a place: no
/// dependency, no library of ours.
#include "memory/memory.hpp"

#include <bit>
#include <cstddef>
#include <cstdint>
#include <optional>

#if defined(__APPLE__)
#include <pthread.h>
#elif defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#include <pthread.h>
#endif

namespace sq::memory {

namespace {

/// Return the stack between a local of the caller and the stack's lowest
/// address, the stack growing down on every place sqlearn builds for.
/// @param low The lowest address of the thread's stack.
/// @return The bytes left, or nothing when the local lies outside it.
std::optional<std::size_t> above(std::uintptr_t low) {
    const char here = 0;
    // The address of a local as a number: nothing is read through it.
    const auto at = std::bit_cast<std::uintptr_t>(&here);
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
    ULONG_PTR low = 0;
    ULONG_PTR high = 0;
    GetCurrentThreadStackLimits(&low, &high);
    const char here = 0;
    MEMORY_BASIC_INFORMATION pages{};
    if (VirtualQuery(&here, &pages, sizeof pages) == 0) {
        return std::nullopt;
    }
    const auto base = std::bit_cast<std::uintptr_t>(pages.BaseAddress);
    if (base >= high) {
        return std::nullopt;
    }
    return static_cast<std::size_t>(high - base);
#else
    return std::nullopt;
#endif
}

} // namespace sq::memory
