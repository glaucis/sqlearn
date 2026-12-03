/// @file
/// The property the moments of centred columns keep for every input, one
/// place for the fuzz target (libFuzzer's inputs) and the replay (the kept
/// corpus; spec docs/specs/archived/native-engine-phase-2.md §4.4). The input is a
/// header (width, target, block size, which of two states takes each block,
/// and how the values are read) and then the values. The rows are cut into
/// blocks, added to two states, and the states merged into a fresh third.
///
/// The extension refuses NULL, NaN and infinity before add_block, so the
/// property models that: an input holding one is dropped, never added. Raw
/// bit patterns reach add_block too (denormals, values near the largest
/// double, whose products overflow); there the only claim is that nothing
/// crashes and no sanitizer fires. Where every result is finite, the count
/// is the rows, each mean lies within its column's [min, max] and the
/// squares sum to no less than zero.
#pragma once

#include "gram/moments.hpp"

#include <algorithm>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <span>
#include <vector>

namespace sq::fuzz {

namespace detail {

using sq::gram::Moments;
using sq::gram::Shape;

/// The input's header, in bytes.
inline constexpr std::size_t header_bytes = 4;
/// The bits of a double and of a byte.
inline constexpr std::size_t double_bytes = 8;
inline constexpr std::size_t byte_bits = 8;
/// The tame reading: two bytes, a multiple of 1/16 within ±2048, so sums stay
/// finite and the assertions bind.
inline constexpr std::size_t tame_bytes = 2;
inline constexpr double tame_zero = 32768.0;
inline constexpr double tame_unit = 16.0;
/// The widest the header asks for, and the longest block it asks for apart
/// from a whole one.
inline constexpr std::size_t widest = 16;
inline constexpr std::size_t longest_block = 128;
/// States the blocks are dealt to, by the bits of one header byte.
inline constexpr std::size_t deal_bits = 8;

/// Read eight bytes as a double, whatever its bits: denormals, huge values,
/// NaN and infinity all come out.
/// @param bytes At least eight bytes.
/// @return The double.
inline double raw_double(std::span<const std::uint8_t> bytes) {
    std::uint64_t bits = 0;
    std::size_t shift = 0;
    for (const std::uint8_t byte : bytes.first(double_bytes)) {
        bits |= static_cast<std::uint64_t>(byte) << shift;
        shift += byte_bits;
    }
    return std::bit_cast<double>(bits);
}

/// Read two bytes as a small value.
/// @param bytes At least two bytes.
/// @return The value.
inline double tame_double(std::span<const std::uint8_t> bytes) {
    const auto low = static_cast<std::uint32_t>(bytes.first<1>().front());
    const auto high = static_cast<std::uint32_t>(bytes.subspan<1, 1>().front());
    const std::uint32_t word = low | (high << byte_bits);
    return (static_cast<double>(word) - tame_zero) / tame_unit;
}

/// Return one of the header's bytes.
/// @param input The input, at least header_bytes long.
/// @param index A place in the header.
/// @return The byte.
inline std::uint8_t header_byte(std::span<const std::uint8_t> input, std::size_t index) {
    return input.subspan(index, 1).front();
}

/// A state's memory and row count, owned together.
struct State {
    /// Make a fresh state.
    /// @param shape The state's shape.
    explicit State(Shape shape) : memory(sq::gram::state_doubles(shape)) {}

    std::uint64_t count = 0;
    std::vector<double> memory;
};

/// What an input says: the shape, how to cut the rows, and the rows.
struct Input {
    Shape shape;
    std::size_t block_size;
    std::uint8_t assignment;
    std::size_t rows;
    /// Row-major, rows × (columns + target).
    std::vector<double> values;

    /// Return the values of one row's column.
    /// @param row A row.
    /// @param column A column, the target's last.
    /// @return The value.
    [[nodiscard]] double at(std::size_t row, std::size_t column) const {
        return values.at((row * width()) + column);
    }

    /// Return the values a row holds.
    /// @return columns, and one more with a target.
    [[nodiscard]] std::size_t width() const { return shape.columns + (shape.target ? 1 : 0); }
};

/// Decode an input as the extension's caller would hand it over: no rows,
/// NaN or infinity and nothing reaches the state.
/// @param input The input's bytes.
/// @return The rows, or nothing when the input is dropped.
inline std::optional<Input> decode(std::span<const std::uint8_t> input) {
    if (input.size() < header_bytes) {
        return std::nullopt;
    }
    const std::size_t columns = 1 + (header_byte(input, 0) % widest);
    const std::uint8_t flags = header_byte(input, 1);
    const bool target = (flags & 1U) != 0;
    const bool tame = (flags & 2U) != 0;
    const bool whole_blocks = (flags & 4U) != 0;
    Input in{{columns, target},
             whole_blocks ? sq::gram::block_rows : 1 + (header_byte(input, 2) % longest_block),
             header_byte(input, 3),
             0,
             {}};
    const std::size_t per_value = tame ? tame_bytes : double_bytes;
    const auto bytes = input.subspan(header_bytes);
    in.rows = bytes.size() / (per_value * in.width());
    // No rows: the extension returns NULL and calls nothing.
    if (in.rows == 0) {
        return std::nullopt;
    }
    in.values.resize(in.rows * in.width());
    for (std::size_t k = 0; k < in.values.size(); ++k) {
        const auto at = bytes.subspan(k * per_value, per_value);
        const double value = tame ? tame_double(at) : raw_double(at);
        if (!std::isfinite(value)) {
            return std::nullopt;
        }
        in.values.at(k) = value;
    }
    return in;
}

/// Cut the rows into blocks, add each to one of two states by the header's
/// bits, then merge both into `total`, a fresh state.
/// @param in The rows.
/// @param a The first state, fresh.
/// @param b The second state, fresh.
/// @param total The third state, fresh.
inline void add_and_merge(const Input &in, Moments &a, Moments &b, Moments &total) {
    const Shape shape = in.shape;
    std::vector<double> scratch(sq::gram::scratch_doubles(shape));
    std::vector<double> merge_scratch(sq::gram::merge_doubles(shape));
    std::vector<double> block;
    std::size_t index = 0;
    for (std::size_t first = 0; first < in.rows; first += in.block_size, ++index) {
        const std::size_t n = std::min(in.block_size, in.rows - first);
        block.assign(n * in.width(), 0.0);
        for (std::size_t c = 0; c < in.width(); ++c) {
            for (std::size_t r = 0; r < n; ++r) {
                block.at((c * n) + r) = in.at(first + r, c);
            }
        }
        Moments &into =
            ((static_cast<std::uint32_t>(in.assignment) >> (index % deal_bits)) & 1U) != 0 ? b : a;
        into.add_block(block, n, scratch);
    }
    total.merge(a, merge_scratch); // into a fresh state
    total.merge(b, merge_scratch); // a state that may be fresh too
}

/// Assert each mean lies within its column's [min, max], where finite. Each
/// mean is a sum of at most `rows` terms and Chan's merges, and the rounding
/// of a sum grows with its length, so the slack is (rows + 8) units in the
/// last place of the column's largest magnitude: a mean outside that is no
/// rounding.
/// @param in The rows.
/// @param total The moments of all of them.
/// @return False when a finite mean lies outside its column's range.
inline bool check_means(const Input &in, const Moments &total) {
    constexpr double eps = std::numeric_limits<double>::epsilon();
    constexpr double extra_terms = 8.0;
    const double ulps = (static_cast<double>(in.rows) + extra_terms) * eps;
    for (std::size_t c = 0; c < in.width(); ++c) {
        double low = in.at(0, c);
        double high = low;
        for (std::size_t r = 1; r < in.rows; ++r) {
            low = std::min(low, in.at(r, c));
            high = std::max(high, in.at(r, c));
        }
        const double mean = c < in.shape.columns ? total.mean(c) : total.y_mean();
        // With huge values the products overflow: no claim then.
        if (std::isfinite(mean)) {
            const double slack = ulps * std::max(std::abs(low), std::abs(high));
            if (mean < low - slack || mean > high + slack) {
                return false;
            }
        }
    }
    return true;
}

/// Assert the sums of squares are not negative and the matrix reads the same
/// from either triangle, where finite.
/// @param in The rows.
/// @param total The moments of all of them.
/// @return False when a finite square sum is negative or the triangles differ.
inline bool check_matrix(const Input &in, const Moments &total) {
    for (std::size_t i = 0; i < in.shape.columns; ++i) {
        const double diagonal = total.xtx(i, i);
        if (std::isfinite(diagonal) && diagonal < 0.0) {
            return false;
        }
        for (std::size_t j = 0; j < i; ++j) {
            const double upper = total.xtx(j, i);
            const double lower = total.xtx(i, j);
            if (std::isfinite(upper) && std::isfinite(lower) && upper != lower) {
                return false;
            }
        }
    }
    if (in.shape.target) {
        const double yty = total.yty();
        if (std::isfinite(yty) && yty < 0.0) {
            return false;
        }
    }
    return true;
}

} // namespace detail

/// Run one input through the moments and check what holds of them: the
/// count is the rows, each finite mean lies within its column, each finite
/// square sum is not negative and the matrix reads the same from either
/// triangle. An input the extension would refuse (no rows, NaN, infinity)
/// holds the property; nothing may crash on any input.
/// @param bytes The input's bytes.
/// @return False when a claim fails.
[[nodiscard]] inline bool moments_hold(std::span<const std::uint8_t> bytes) {
    const auto in = detail::decode(bytes);
    if (!in) {
        return true;
    }
    detail::State a{in->shape};
    detail::State b{in->shape};
    detail::State total{in->shape};
    detail::Moments moments_a{in->shape, a.count, a.memory};
    detail::Moments moments_b{in->shape, b.count, b.memory};
    detail::Moments moments_total{in->shape, total.count, total.memory};
    detail::add_and_merge(*in, moments_a, moments_b, moments_total);
    return moments_total.count() == in->rows && moments_a.count() + moments_b.count() == in->rows &&
           detail::check_means(*in, moments_total) && detail::check_matrix(*in, moments_total);
}

} // namespace sq::fuzz
