/// @file
/// libFuzzer's target for the moments of centred columns (`just test local
/// fuzz`; spec docs/specs/native-engine-phase-2.md §4.2). The input is a
/// header (width, target, block size, which of two states takes each block,
/// and how the values are read) and then the values. The rows are cut into
/// blocks, added to two states, and the states merged into a fresh third.
///
/// The extension refuses NULL, NaN and infinity before add_block, so the
/// target models that: an input holding one is dropped, never added. Raw bit
/// patterns reach add_block too (denormals, values near the largest double,
/// whose products overflow); there the only claim is that nothing crashes
/// and no sanitizer fires. Where every result is finite, the count is the
/// rows, each mean lies within its column's [min, max] and the squares sum
/// to no less than zero.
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

namespace {

using sq::gram::Moments;
using sq::gram::Shape;

/// Stop the program, which libFuzzer reports with the input.
[[noreturn]] void fail() {
#if defined(_MSC_VER) && !defined(__clang__)
    std::abort();
#else
    __builtin_trap();
#endif
}

/// Stop unless `ok`.
/// @param ok The claim.
void require(bool ok) {
    if (!ok) {
        fail();
    }
}

/// The input's header, in bytes.
constexpr std::size_t header_bytes = 4;
/// The bits of a double and of a byte.
constexpr std::size_t double_bytes = 8;
constexpr std::size_t byte_bits = 8;
/// The tame reading: two bytes, a multiple of 1/16 within ±2048, so sums stay
/// finite and the assertions bind.
constexpr std::size_t tame_bytes = 2;
constexpr double tame_zero = 32768.0;
constexpr double tame_unit = 16.0;
/// The widest the header asks for, and the longest block it asks for apart
/// from a whole one.
constexpr std::size_t widest = 16;
constexpr std::size_t longest_block = 128;
/// States the blocks are dealt to, by the bits of one header byte.
constexpr std::size_t deal_bits = 8;

/// Read eight bytes as a double, whatever its bits: denormals, huge values,
/// NaN and infinity all come out.
/// @param bytes At least eight bytes.
/// @return The double.
double raw_double(std::span<const std::uint8_t> bytes) {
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
double tame_double(std::span<const std::uint8_t> bytes) {
    const auto low = static_cast<std::uint32_t>(bytes.first<1>().front());
    const auto high = static_cast<std::uint32_t>(bytes.subspan<1, 1>().front());
    const std::uint32_t word = low | (high << byte_bits);
    return (static_cast<double>(word) - tame_zero) / tame_unit;
}

/// Return one of the header's bytes.
/// @param input The input, at least header_bytes long.
/// @param index A place in the header.
/// @return The byte.
std::uint8_t header_byte(std::span<const std::uint8_t> input, std::size_t index) {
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
std::optional<Input> decode(std::span<const std::uint8_t> input) {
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
void add_and_merge(const Input &in, Moments &a, Moments &b, Moments &total) {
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
void check_means(const Input &in, const Moments &total) {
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
        const double mean =
            c < in.shape.columns ? total.mean().subspan(c, 1).front() : total.y_mean();
        // With huge values the products overflow: no claim then.
        if (std::isfinite(mean)) {
            const double slack = ulps * std::max(std::abs(low), std::abs(high));
            require(mean >= low - slack && mean <= high + slack);
        }
    }
}

/// Assert the sums of squares are not negative and the matrix reads the same
/// from either triangle, where finite.
/// @param in The rows.
/// @param total The moments of all of them.
void check_matrix(const Input &in, const Moments &total) {
    for (std::size_t i = 0; i < in.shape.columns; ++i) {
        const double diagonal = total.xtx(i, i);
        require(!std::isfinite(diagonal) || diagonal >= 0.0);
        for (std::size_t j = 0; j < i; ++j) {
            const double upper = total.xtx(j, i);
            const double lower = total.xtx(i, j);
            require(!std::isfinite(upper) || !std::isfinite(lower) || upper == lower);
        }
    }
    if (in.shape.target) {
        const double yty = total.yty();
        require(!std::isfinite(yty) || yty >= 0.0);
    }
}

/// Run one input.
/// @param bytes The input's bytes.
void run(std::span<const std::uint8_t> bytes) {
    const auto in = decode(bytes);
    if (!in) {
        return;
    }
    State a{in->shape};
    State b{in->shape};
    State total{in->shape};
    Moments moments_a{in->shape, a.count, a.memory};
    Moments moments_b{in->shape, b.count, b.memory};
    Moments moments_total{in->shape, total.count, total.memory};
    add_and_merge(*in, moments_a, moments_b, moments_total);
    require(moments_total.count() == in->rows);
    require(moments_a.count() + moments_b.count() == in->rows);
    check_means(*in, moments_total);
    check_matrix(*in, moments_total);
}

} // namespace

int LLVMFuzzerTestOneInput(const std::uint8_t *data, std::size_t size) {
    // libFuzzer's entry is the one place a pointer and a count meet (as
    // replay_parse_version's argv is); the span is built once, then indexed safely.
#if defined(__clang__)
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wunsafe-buffer-usage-in-container"
#endif
    const std::span<const std::uint8_t> input{data, size};
#if defined(__clang__)
#pragma clang diagnostic pop
#endif
    run(input);
    return 0;
}
