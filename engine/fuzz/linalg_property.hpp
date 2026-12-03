/// @file
/// The property the linear algebra's core (the linalg group) keeps for every
/// input, one place for the fuzz target (libFuzzer's inputs) and the replay
/// (the kept corpus; docs/specs/native-engine-phase-3a.md §4.1). The input is
/// a header (the order, how the values are read and laid out, the right-hand
/// sides) and then the values, which repeat from the first when they run out,
/// so a few bytes reach an order of 64.
///
/// Each of the four functions is called as the extension calls it: the
/// checks first (require_order, require_finite, and require_symmetric for
/// eigh and cholesky), then the decomposition on scratch its own sizer gives.
/// Each either answers, every output finite, or refuses with sqlearn's error;
/// a PreconditionError (a caller's bug, which this caller never is) or any
/// other exception breaks the property, and nothing may crash or make a
/// sanitizer fire. Where an answer comes, what is cheap and always true is
/// checked too: eigh's values ascending, cholesky's upper triangle zeros and
/// diagonal positive, solve's and inv's rcond above 0.
#pragma once

#include "core/error.hpp"
#include "linalg/cholesky.hpp"
#include "linalg/eigh.hpp"
#include "linalg/matrix.hpp"
#include "linalg/solve.hpp"
#include "raw/blas.hpp"

#include <algorithm>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <optional>
#include <span>
#include <vector>

namespace sq::fuzz {

namespace linalg_detail {

using sq::linalg::Scratch;
using sq::linalg::ScratchSize;
using sq::linalg::Square;

/// The input's header, in bytes: the order, the flags, the right-hand sides.
inline constexpr std::size_t header_bytes = 3;
/// The largest order the header asks for.
inline constexpr std::size_t largest_order = 64;
/// The most right-hand sides the header asks for.
inline constexpr std::size_t most_rhs = 4;
/// The bits of a byte, and the bytes of each reading of a value.
inline constexpr std::size_t byte_bits = 8;
inline constexpr std::size_t raw_bytes = 8;
inline constexpr std::size_t tame_bytes = 2;
inline constexpr std::size_t scaled_bytes = 3;
/// The tame reading: two bytes, a multiple of 1/16 within ±2048.
inline constexpr double tame_zero = 32768.0;
inline constexpr double tame_unit = 16.0;
/// The scaled reading: a tame value times 2^(8e − 1024), e a byte, so values
/// from about 1e-308 (and denormals) to past 1e300 come of three bytes.
inline constexpr int scale_step = 8;
inline constexpr int scale_bias = 1024;

/// How the values' bytes are read.
enum class Reading : std::uint8_t {
    /// Eight bytes, any bits: NaN, ±inf, denormals, 1e±300.
    raw,
    /// Two bytes, a small value.
    tame,
    /// Three bytes, a small value at any scale.
    scaled,
};

/// Read eight bytes as a double, whatever its bits.
/// @param bytes At least eight bytes.
/// @return The double.
inline double raw_double(std::span<const std::uint8_t> bytes) {
    std::uint64_t bits = 0;
    std::size_t shift = 0;
    for (const std::uint8_t byte : bytes.first(raw_bytes)) {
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

/// Read three bytes as a small value at a scale.
/// @param bytes At least three bytes.
/// @return The value; 0, a denormal or infinite at the scale's ends.
inline double scaled_double(std::span<const std::uint8_t> bytes) {
    const int exponent =
        (static_cast<int>(bytes.subspan<2, 1>().front()) * scale_step) - scale_bias;
    return std::ldexp(tame_double(bytes), exponent);
}

/// What an input says: the matrix, and the right-hand sides of solve.
struct Input {
    std::size_t order;
    std::size_t rhs;
    /// Column-major, order².
    std::vector<double> a;
    /// Column-major, order × rhs.
    std::vector<double> b;
};

/// Decode an input: the order (1 to 64), the flags (the reading in bits 0
/// and 1; bit 2 mirrors the upper triangle into the lower, so eigh and
/// cholesky get past the symmetry check; bit 3 adds to each diagonal entry
/// the order times the largest |value|, so cholesky and solve see matrices
/// they can answer), the right-hand sides (1 to 4), then the values, read
/// into the matrix (its upper triangle alone when mirrored) and then b,
/// repeating from the first when they run out. An input with no whole value
/// is dropped: the extension has no matrix to call anything on.
/// @param input The input's bytes.
/// @return The matrix and b, or nothing when the input is dropped.
inline std::optional<Input> decode(std::span<const std::uint8_t> input) {
    if (input.size() < header_bytes) {
        return std::nullopt;
    }
    const std::size_t order = 1 + (input.first<1>().front() % largest_order);
    const std::uint8_t flags = input.subspan<1, 1>().front();
    const std::size_t rhs = 1 + (input.subspan<2, 1>().front() % most_rhs);
    constexpr std::uint8_t reading_bits = 3U;
    const auto reading = static_cast<Reading>(std::min<std::uint8_t>(flags & reading_bits, 2U));
    const bool mirrored = (flags & 4U) != 0;
    const bool dominant = (flags & 8U) != 0;
    const std::size_t per_value = reading == Reading::raw    ? raw_bytes
                                  : reading == Reading::tame ? tame_bytes
                                                             : scaled_bytes;
    const auto bytes = input.subspan(header_bytes);
    const std::size_t count = bytes.size() / per_value;
    if (count == 0) {
        return std::nullopt;
    }
    std::size_t next = 0;
    const auto value = [&]() {
        const auto at = bytes.subspan((next % count) * per_value, per_value);
        ++next;
        switch (reading) {
        case Reading::raw:
            return raw_double(at);
        case Reading::tame:
            return tame_double(at);
        case Reading::scaled:
            return scaled_double(at);
        }
        return 0.0;
    };
    Input in{.order = order, .rhs = rhs, .a = std::vector<double>(order * order), .b = {}};
    for (std::size_t j = 0; j < order; ++j) {
        for (std::size_t i = 0; i < order; ++i) {
            if (!mirrored) {
                in.a.at((j * order) + i) = value();
            } else if (i <= j) {
                const double v = value();
                in.a.at((j * order) + i) = v;
                in.a.at((i * order) + j) = v;
            }
        }
    }
    if (dominant) {
        double largest = 0.0;
        for (const double v : in.a) {
            largest = std::max(largest, std::fabs(v));
        }
        const double boost = static_cast<double>(order) * largest;
        for (std::size_t i = 0; i < order; ++i) {
            in.a.at((i * order) + i) += boost;
        }
    }
    in.b.resize(order * rhs);
    for (double &v : in.b) {
        v = value();
    }
    return in;
}

/// Whether every value is finite.
/// @param values The values.
/// @return True when none is NaN or infinite.
inline bool all_finite(std::span<const double> values) {
    return std::ranges::all_of(values, [](double v) { return std::isfinite(v); });
}

/// Scratch a sizer gave, owned.
struct Owned {
    /// Make the scratch.
    /// @param size What the sizer asks for.
    explicit Owned(ScratchSize size) : doubles(size.doubles), ints(size.ints) {}

    /// Return a view of it.
    /// @return The scratch.
    Scratch view() { return {.doubles = doubles, .ints = ints}; }

    std::vector<double> doubles;
    std::vector<int> ints;
};

/// What one call came to.
enum class Outcome : std::uint8_t {
    /// It answered; the answer is to be checked.
    answered,
    /// It refused with sqlearn's error, as it may.
    refused,
    /// A precondition failed, or another exception came out: a bug.
    broken,
};

/// Call `body`, sorting what comes out.
/// @param body The call.
/// @return answered, refused for sqlearn's error, broken for any other.
template <typename Body> Outcome attempt(Body &&body) {
    try {
        body();
        return Outcome::answered;
    } catch (const sq::core::PreconditionError &) {
        return Outcome::broken;
    } catch (const sq::core::Error &) {
        return Outcome::refused;
    } catch (const std::exception &) {
        return Outcome::broken;
    }
}

/// eigh, after the order, finiteness and symmetry checks.
/// @param a The matrix.
/// @return False when the property fails.
inline bool eigh_holds(Square a) {
    const auto p = a.order;
    std::vector<double> values(p);
    std::vector<double> vectors(p * p);
    const auto outcome = attempt([&] {
        sq::linalg::require_order(p, "sqlearn_eigh");
        sq::linalg::require_finite(a, "sqlearn_eigh");
        sq::linalg::require_symmetric(a, "sqlearn_eigh");
        Owned scratch{sq::linalg::eigh_scratch(p)};
        sq::linalg::eigh(a, values, vectors, scratch.view());
    });
    if (outcome != Outcome::answered) {
        return outcome == Outcome::refused;
    }
    return all_finite(values) && all_finite(vectors) && std::ranges::is_sorted(values);
}

/// cholesky, after the order, finiteness and symmetry checks.
/// @param a The matrix.
/// @return False when the property fails.
inline bool cholesky_holds(Square a) {
    const auto p = a.order;
    std::vector<double> lower(p * p);
    const auto outcome = attempt([&] {
        sq::linalg::require_order(p, "sqlearn_cholesky");
        sq::linalg::require_finite(a, "sqlearn_cholesky");
        sq::linalg::require_symmetric(a, "sqlearn_cholesky");
        Owned scratch{sq::linalg::cholesky_scratch(p)};
        sq::linalg::cholesky(a, lower, scratch.view());
    });
    if (outcome != Outcome::answered) {
        return outcome == Outcome::refused;
    }
    if (!all_finite(lower)) {
        return false;
    }
    for (std::size_t j = 0; j < p; ++j) {
        if (!(lower.at((j * p) + j) > 0.0)) {
            return false;
        }
        for (std::size_t i = 0; i < j; ++i) {
            if (lower.at((j * p) + i) != 0.0) {
                return false;
            }
        }
    }
    return true;
}

/// solve, after the order and finiteness checks of the matrix and of b
/// (the extension refuses a b that is not finite before the call).
/// @param a The matrix.
/// @param b The right-hand sides.
/// @param rhs How many.
/// @return False when the property fails.
inline bool solve_holds(Square a, std::span<const double> b, std::size_t rhs) {
    if (!all_finite(b)) {
        return true;
    }
    std::vector<double> x(b.size());
    double rcond = 0.0;
    const auto outcome = attempt([&] {
        sq::linalg::require_order(a.order, "sqlearn_solve");
        sq::linalg::require_finite(a, "sqlearn_solve");
        Owned scratch{sq::linalg::solve_scratch(a.order, rhs)};
        rcond = sq::linalg::solve(a, b, rhs, x, scratch.view());
    });
    if (outcome != Outcome::answered) {
        return outcome == Outcome::refused;
    }
    return all_finite(x) && std::isfinite(rcond) && rcond > 0.0;
}

/// inv, after the order and finiteness checks.
/// @param a The matrix.
/// @return False when the property fails.
inline bool inv_holds(Square a) {
    std::vector<double> out(a.order * a.order);
    double rcond = 0.0;
    const auto outcome = attempt([&] {
        sq::linalg::require_order(a.order, "sqlearn_inv");
        sq::linalg::require_finite(a, "sqlearn_inv");
        Owned scratch{sq::linalg::inv_scratch(a.order)};
        rcond = sq::linalg::inv(a, out, scratch.view());
    });
    if (outcome != Outcome::answered) {
        return outcome == Outcome::refused;
    }
    return all_finite(out) && std::isfinite(rcond) && rcond > 0.0;
}

} // namespace linalg_detail

/// Run one input through eigh, cholesky, solve and inv and check that each
/// answers with every output finite or refuses with sqlearn's error, and
/// nothing else. An input with no whole value holds the property; nothing
/// may crash on any input.
/// @param bytes The input's bytes.
/// @return False when a claim fails.
[[nodiscard]] inline bool linalg_holds(std::span<const std::uint8_t> bytes) {
    // LAPACK single-threaded on this thread, as each DuckDB thread makes it.
    sq::raw::single_threaded_blas();
    std::optional<linalg_detail::Input> in;
    try {
        in = linalg_detail::decode(bytes);
    } catch (const std::exception &) {
        return false;
    }
    if (!in) {
        return true;
    }
    const linalg_detail::Square a{.values = in->a, .order = in->order};
    // Each runs, a failing one included.
    const bool eigh = linalg_detail::eigh_holds(a);
    const bool cholesky = linalg_detail::cholesky_holds(a);
    const bool solve = linalg_detail::solve_holds(a, in->b, in->rhs);
    const bool inv = linalg_detail::inv_holds(a);
    return eigh && cholesky && solve && inv;
}

} // namespace sq::fuzz
