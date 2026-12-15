/// @file
/// libFuzzer's target for the column selectors (`just test local fuzz`): any
/// bytes go in, and an input on which resolve() or another call on a selector
/// breaks the property (select_property.hpp) stops the program, which libFuzzer
/// reports with the input.
#include "select_property.hpp"

#include <cstddef>
#include <cstdint>
#include <span>

#if defined(_MSC_VER) && !defined(__clang__)
#include <cstdlib>
#endif

extern "C" {
/// libFuzzer's entry point, called once for each input it tries.
/// @param data The input's bytes.
/// @param size Their number.
/// @return Always 0, as libFuzzer asks.
int LLVMFuzzerTestOneInput(const std::uint8_t *data, std::size_t size);
}

int LLVMFuzzerTestOneInput(const std::uint8_t *data, std::size_t size) {
    // libFuzzer's entry is the one place a pointer and a count meet (as
    // fuzz_dist's is); the span is built once, then indexed safely.
#if defined(__clang__)
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wunsafe-buffer-usage-in-container"
#endif
    const std::span<const std::uint8_t> input{data, size};
#if defined(__clang__)
#pragma clang diagnostic pop
#endif
    if (!sq::fuzz::select_hold(input)) {
#if defined(_MSC_VER) && !defined(__clang__)
        std::abort();
#else
        __builtin_trap();
#endif
    }
    return 0;
}
