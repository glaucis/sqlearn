/// @file
/// The hardening benchmark's operations (hardening_ops.hpp) under libc++'s
/// `extensive` mode. The mode is this file's own, set before any header; the
/// target drops the flavour's (engine/bench/CMakeLists.txt), so it is the
/// only one.
// libc++'s own switch, set before any header: its name is reserved to the
// library, and only a macro sets it.
// NOLINTBEGIN(bugprone-reserved-identifier,cppcoreguidelines-macro-usage)
#define _LIBCPP_HARDENING_MODE _LIBCPP_HARDENING_MODE_EXTENSIVE
// NOLINTEND(bugprone-reserved-identifier,cppcoreguidelines-macro-usage)

#include "hardening_ops.hpp"

#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>
#include <vector>
#include <version> // IWYU pragma: keep

namespace {

/// This file's tag, of internal linkage, so its instantiations of the
/// operations are its own symbols (hardening_ops.hpp).
struct Mode {};

} // namespace

namespace sq::bench::extensive {

double sum_indexed(const std::vector<double> &values) {
    return ops::sum_indexed<Mode>(values);
}

double sum_span(std::span<const double> values) {
    return ops::sum_span<Mode>(values);
}

double at_positions(std::span<const double> values, std::span<const std::size_t> positions) {
    return ops::at_positions<Mode>(values, positions);
}

std::uint64_t gather_integers(std::span<const std::uint64_t> values,
                              std::span<const std::size_t> positions) {
    return ops::gather_integers<Mode>(values, positions);
}

std::size_t view_slices(std::string_view text, std::size_t width) {
    return ops::view_slices<Mode>(text, width);
}

double optional_values(std::span<const std::optional<double>> values) {
    return ops::optional_values<Mode>(values);
}

} // namespace sq::bench::extensive
