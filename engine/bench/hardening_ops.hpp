/// @file
/// The operations the hardening benchmark times (bench_hardening.cpp) under
/// each of libc++'s hardening modes, and their declarations for the three
/// modes: none, fast and extensive.
///
/// Each mode is one translation unit (hardening_none.cpp, hardening_fast.cpp,
/// hardening_extensive.cpp) that sets _LIBCPP_HARDENING_MODE itself before any
/// header. The bodies are written once, here, so the three modes compile the
/// same code. They are templates over `Mode`, a type of internal linkage each
/// mode's file declares, so each file's instantiation is a symbol of its own:
/// an inline function of ours shared by the three would be one symbol, and the
/// linker would keep one mode's copy for all three. libc++'s own inline
/// functions carry the mode in their ABI tag (engine/cmake/hardening.cmake),
/// so its copies stay apart too. libstdc++ and MSVC's STL have no such tags,
/// and the files are built only with libc++ (engine/bench/CMakeLists.txt).
///
/// The container indexes are the checks under measurement: written with
/// operator[], the form the hardened modes check, and not with .at(), which
/// throws in every mode.
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>
#include <vector>

namespace sq::bench::ops {

// NOLINTBEGIN(cppcoreguidelines-pro-bounds-avoid-unchecked-container-access): operator[] is the
// check under measurement

/// Sum `values` by index.
/// @tparam Mode The calling mode's own tag, of internal linkage.
/// @param values The values.
/// @return Their sum, in order.
template <typename Mode> double sum_indexed(const std::vector<double> &values) {
    double sum = 0.0;
    for (std::size_t i = 0; i < values.size(); ++i) {
        sum += values[i];
    }
    return sum;
}

/// Sum `values` by index, through a span.
/// @tparam Mode The calling mode's own tag, of internal linkage.
/// @param values The values.
/// @return Their sum, in order.
template <typename Mode> double sum_span(std::span<const double> values) {
    double sum = 0.0;
    for (std::size_t i = 0; i < values.size(); ++i) {
        sum += values[i];
    }
    return sum;
}

/// Sum the values at `positions`, a gather whose indexes are data: the
/// compiler cannot prove them in range, so a hardened mode checks each one.
/// @tparam Mode The calling mode's own tag, of internal linkage.
/// @param values The values.
/// @param positions Indexes into `values`.
/// @return The sum of values[p] for each p of `positions`, in order.
template <typename Mode>
double at_positions(std::span<const double> values, std::span<const std::size_t> positions) {
    double sum = 0.0;
    for (std::size_t i = 0; i < positions.size(); ++i) {
        sum += values[positions[i]];
    }
    return sum;
}

/// Sum the integers at `positions`: the gather of at_positions over
/// integers. Its adds take one cycle each, so the check on each index is
/// not hidden behind a floating-point add's latency, as at_positions' is.
/// @tparam Mode The calling mode's own tag, of internal linkage.
/// @param values The integers.
/// @param positions Indexes into `values`.
/// @return The sum of values[p] for each p of `positions`, wrapping.
template <typename Mode>
std::uint64_t gather_integers(std::span<const std::uint64_t> values,
                              std::span<const std::size_t> positions) {
    std::uint64_t sum = 0;
    for (std::size_t i = 0; i < positions.size(); ++i) {
        sum += values[positions[i]];
    }
    return sum;
}

/// Walk `text` in slices of `width` characters (the last may be shorter),
/// each read at its front and back: string_view's front, back and
/// remove_prefix, which a hardened mode checks.
/// @tparam Mode The calling mode's own tag, of internal linkage.
/// @param text The text.
/// @param width The characters of each slice; 0 counts nothing.
/// @return The sum of each slice's first and last character, as bytes.
template <typename Mode> std::size_t view_slices(std::string_view text, std::size_t width) {
    if (width == 0) {
        return 0;
    }
    std::size_t total = 0;
    std::string_view rest = text;
    while (!rest.empty()) {
        const std::size_t taken = std::min(width, rest.size());
        const std::string_view slice = rest.substr(0, taken);
        total += static_cast<unsigned char>(slice.front());
        total += static_cast<unsigned char>(slice.back());
        rest.remove_prefix(taken);
    }
    return total;
}

/// Sum the values present in `values`, each read through operator*, which a
/// hardened mode checks holds a value.
/// @tparam Mode The calling mode's own tag, of internal linkage.
/// @param values Values, some missing.
/// @return The sum of those present, in order.
template <typename Mode> double optional_values(std::span<const std::optional<double>> values) {
    double sum = 0.0;
    for (std::size_t i = 0; i < values.size(); ++i) {
        const std::optional<double> &value = values[i];
        if (value.has_value()) {
            sum += *value;
        }
    }
    return sum;
}

// NOLINTEND(cppcoreguidelines-pro-bounds-avoid-unchecked-container-access)

} // namespace sq::bench::ops

/// The operations compiled with no hardening (hardening_none.cpp).
namespace sq::bench::none {
/// ops::sum_indexed, unchecked. @param values The values. @return Their sum.
double sum_indexed(const std::vector<double> &values);
/// ops::sum_span, unchecked. @param values The values. @return Their sum.
double sum_span(std::span<const double> values);
/// ops::at_positions, unchecked. @param values The values.
/// @param positions Indexes into them. @return The sum at the indexes.
double at_positions(std::span<const double> values, std::span<const std::size_t> positions);
/// ops::gather_integers, unchecked. @param values The integers.
/// @param positions Indexes into them. @return The sum at the indexes.
std::uint64_t gather_integers(std::span<const std::uint64_t> values,
                              std::span<const std::size_t> positions);
/// ops::view_slices, unchecked. @param text The text.
/// @param width The slices' width. @return Their ends' bytes, summed.
std::size_t view_slices(std::string_view text, std::size_t width);
/// ops::optional_values, unchecked. @param values Values, some missing.
/// @return The sum of those present.
double optional_values(std::span<const std::optional<double>> values);
} // namespace sq::bench::none

/// The operations under libc++'s fast mode (hardening_fast.cpp).
namespace sq::bench::fast {
/// ops::sum_indexed, fast. @param values The values. @return Their sum.
double sum_indexed(const std::vector<double> &values);
/// ops::sum_span, fast. @param values The values. @return Their sum.
double sum_span(std::span<const double> values);
/// ops::at_positions, fast. @param values The values.
/// @param positions Indexes into them. @return The sum at the indexes.
double at_positions(std::span<const double> values, std::span<const std::size_t> positions);
/// ops::gather_integers, fast. @param values The integers.
/// @param positions Indexes into them. @return The sum at the indexes.
std::uint64_t gather_integers(std::span<const std::uint64_t> values,
                              std::span<const std::size_t> positions);
/// ops::view_slices, fast. @param text The text.
/// @param width The slices' width. @return Their ends' bytes, summed.
std::size_t view_slices(std::string_view text, std::size_t width);
/// ops::optional_values, fast. @param values Values, some missing.
/// @return The sum of those present.
double optional_values(std::span<const std::optional<double>> values);
} // namespace sq::bench::fast

/// The operations under libc++'s extensive mode (hardening_extensive.cpp).
namespace sq::bench::extensive {
/// ops::sum_indexed, extensive. @param values The values. @return Their sum.
double sum_indexed(const std::vector<double> &values);
/// ops::sum_span, extensive. @param values The values. @return Their sum.
double sum_span(std::span<const double> values);
/// ops::at_positions, extensive. @param values The values.
/// @param positions Indexes into them. @return The sum at the indexes.
double at_positions(std::span<const double> values, std::span<const std::size_t> positions);
/// ops::gather_integers, extensive. @param values The integers.
/// @param positions Indexes into them. @return The sum at the indexes.
std::uint64_t gather_integers(std::span<const std::uint64_t> values,
                              std::span<const std::size_t> positions);
/// ops::view_slices, extensive. @param text The text.
/// @param width The slices' width. @return Their ends' bytes, summed.
std::size_t view_slices(std::string_view text, std::size_t width);
/// ops::optional_values, extensive. @param values Values, some missing.
/// @return The sum of those present.
double optional_values(std::span<const std::optional<double>> values);
} // namespace sq::bench::extensive
