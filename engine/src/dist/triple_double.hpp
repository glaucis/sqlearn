/// @file
/// Triple-double arithmetic: a number carried as the unevaluated sum of
/// three doubles, about 159 bits, for the few rows where double-double's
/// 2^-104 is not enough: the normal's log density at and around its zeros,
/// where −z²/2, log √(2π) and log sd, each of order 1, cancel to a result
/// as small as 1e-19 or less, whose 4 ULPs are below double-double's floor
/// (docs/specs/native-engine-phase-3b.md §4.3). Every operation gathers the
/// exact parts of its result (two_sum, two_prod) into a short list and
/// renormalises it (renormalize): so each result is within about 2^-150 of
/// itself relative, measured against mpmath through the normal's tests
/// (engine/tests/dist/test_norm.cpp). Slow (a few hundred operations a
/// step): only rows past double-double's reach call it. Never
/// `-ffast-math` (ADR 0063). The dist group's own.
#pragma once

#include "dist/double_double.hpp"

#include <array>
#include <cmath>
#include <cstddef>
#include <iterator>

namespace sq::dist {

/// A triple-double: the number a + b + c, |b| about an ULP of a or less,
/// |c| about an ULP of b or less.
struct TripleDouble {
    double a; ///< The leading double.
    double b; ///< The second.
    double c; ///< The third.
};

/// Return the sum of `terms`, any order and any sizes, as a triple-double:
/// three distillations (each a cascade of two_sum from the last term to
/// the first, which leaves the sum's double at the front and the exact
/// errors behind it), run twice, so a sum that cancels is normalised too.
/// Every step is exact; what is dropped is the terms past the third after
/// the last distillation, about 2^-150 of the sum.
/// @tparam N The number of terms, at least 3.
/// @param terms The terms.
/// @return Their sum.
template <std::size_t N>
[[nodiscard]] inline TripleDouble renormalize(std::array<double, N> terms) noexcept {
    static_assert(N >= 3, "renormalize: three terms or more");
    constexpr int rounds = 2;
    constexpr std::size_t kept = 3;
    for (int round = 0; round < rounds; ++round) {
        for (std::size_t first = 0; first < kept; ++first) {
            for (std::size_t i = N - 1; i > first; --i) {
                const auto here = std::next(terms.begin(), static_cast<std::ptrdiff_t>(i));
                const auto before = std::prev(here);
                const DoubleDouble pair = two_sum(*before, *here);
                *before = pair.hi;
                *here = pair.lo;
            }
        }
    }
    return {.a = terms.front(), .b = *std::next(terms.begin()), .c = *std::next(terms.begin(), 2)};
}

/// Return a double as a triple-double.
/// @param v The double.
/// @return v.
[[nodiscard]] inline TripleDouble triple(double v) noexcept {
    return {.a = v, .b = 0, .c = 0};
}

/// Return a double-double as a triple-double.
/// @param v The double-double.
/// @return v.
[[nodiscard]] inline TripleDouble triple(DoubleDouble v) noexcept {
    return {.a = v.hi, .b = v.lo, .c = 0};
}

/// Return the double-double nearest the triple-double's first two words,
/// the third added in.
/// @param v The triple-double.
/// @return v in double-double.
[[nodiscard]] inline DoubleDouble to_double_double(TripleDouble v) noexcept {
    const DoubleDouble top = two_sum(v.a, v.b);
    return fast_two_sum(top.hi, top.lo + v.c);
}

/// Return x + y.
/// @param x One triple-double.
/// @param y The other.
/// @return The sum.
[[nodiscard]] inline TripleDouble operator+(TripleDouble x, TripleDouble y) noexcept {
    return renormalize(std::array{x.a, y.a, x.b, y.b, x.c, y.c});
}

/// Return x − y.
/// @param x One triple-double.
/// @param y The other.
/// @return The difference.
[[nodiscard]] inline TripleDouble operator-(TripleDouble x, TripleDouble y) noexcept {
    return renormalize(std::array{x.a, -y.a, x.b, -y.b, x.c, -y.c});
}

/// Return x · y: the products of words whose sum is above 2^-106 of the
/// whole exact by two_prod, the others (a·c, b·b, c·a) rounded, each
/// below 2^-106 of it, so their rounding is below 2^-159.
/// @param x One triple-double.
/// @param y The other.
/// @return The product.
[[nodiscard]] inline TripleDouble operator*(TripleDouble x, TripleDouble y) noexcept {
    const DoubleDouble lead = two_prod(x.a, y.a);
    const DoubleDouble cross_one = two_prod(x.a, y.b);
    const DoubleDouble cross_two = two_prod(x.b, y.a);
    return renormalize(std::array{lead.hi, lead.lo, cross_one.hi, cross_two.hi, cross_one.lo,
                                  cross_two.lo, x.a * y.c, x.b * y.b, x.c * y.a});
}

/// Return x · d, d a double.
/// @param x The triple-double.
/// @param d The double.
/// @return The product.
[[nodiscard]] inline TripleDouble operator*(TripleDouble x, double d) noexcept {
    const DoubleDouble a = two_prod(x.a, d);
    const DoubleDouble b = two_prod(x.b, d);
    return renormalize(std::array{a.hi, a.lo, b.hi, b.lo, x.c * d});
}

/// Return x / y by long division: three quotient words, each the
/// remainder's leading word over y's, the remainder formed in
/// triple-double.
/// @param x The dividend.
/// @param y The divisor, not 0.
/// @return The quotient.
[[nodiscard]] inline TripleDouble operator/(TripleDouble x, TripleDouble y) noexcept {
    const double q0 = x.a / y.a;
    const TripleDouble r1 = x - (y * q0);
    const double q1 = r1.a / y.a;
    const TripleDouble r2 = r1 - (y * q1);
    const double q2 = r2.a / y.a;
    return renormalize(std::array{q0, q1, q2});
}

/// log 2 in three words (mpmath at 80 digits).
inline constexpr TripleDouble log_two_triple{.a = log_two.hi, .b = log_two.lo, .c = log_two_third};

/// log(1 + k/64) − log_table[k + 19], the third word of each entry of
/// log_table, for k = −19 to 27 (mpmath at 80 digits).
inline constexpr std::array<double, 47> log_table_third = {
    -3.1050610089331767e-34, 5.649767125549595e-34,
    5.276104140241738e-34,   1.0708025760192953e-33,
    -3.908722279171073e-34,  6.879824723337168e-34,
    -1.866213056968216e-34,  -6.934295861642487e-34,
    6.242317029478891e-34,   2.7615180344397363e-35,
    2.634928587132709e-34,   -1.9543611395855363e-34,
    1.9660163152197876e-34,  -1.9905588892517317e-34,
    1.148776436715296e-34,   1.5943527859717567e-34,
    4.4196182572963884e-35,  -5.938726465918063e-35,
    1.3230954218251688e-35,  0.0,
    -1.590467946689878e-35,  -7.246134058454665e-35,
    1.672907500109968e-35,   -1.0186591508377544e-34,
    -1.0456580084880699e-34, -3.3643143362577896e-34,
    1.501653557345777e-34,   1.6074073738081715e-35,
    -5.5650165501318216e-34, -6.131085144129312e-34,
    -7.51932018824944e-34,   -1.0382896674242226e-34,
    9.450930508669466e-36,   -5.9260012181312075e-34,
    -7.868931695567006e-35,  6.29376658087669e-34,
    3.214814747616343e-35,   -4.663825225185012e-34,
    1.7044043846287857e-34,  1.6898476119360374e-36,
    -6.28047223628448e-34,   -5.871962579719758e-34,
    6.7214555318084905e-34,  -5.654849332876713e-34,
    2.6830404874781335e-35,  2.6026474294830354e-34,
    4.522771214737133e-34,
};

/// Return log m in triple-double, for m a double in [√½, √2): m = c (1 + t)
/// with c = 1 + j/64 the nearest (j from −19 to 27), log c from log_table
/// and its third words, and log m − log c = 2 atanh(s), s = (m − c) / (m +
/// c) at most 1/180 (m − c exact), by its series 2s (1 + s²/3 + s⁴/5 + …)
/// to s^22 (the first left out below 1e-49 of it), every step in
/// triple-double.
/// @param m The mantissa, in [√½, √2).
/// @return log m, within about 2^-150 absolute.
[[nodiscard]] inline TripleDouble log_mantissa_triple(double m) noexcept {
    constexpr double steps = 64;
    constexpr int lowest = -19;
    const double j = std::nearbyint((m - 1) * steps);
    const double c = 1 + (j / steps);
    const TripleDouble s = triple(m - c) / triple(two_sum(m, c));
    const TripleDouble s2 = s * s;
    constexpr int last = 10; // the series' terms s^(2n+1)/(2n+1), n to 10
    TripleDouble sum = triple(1.0) / triple(static_cast<double>((2 * last) + 1));
    for (int n = last - 1; n >= 0; --n) {
        sum = (sum * s2) + (triple(1.0) / triple(static_cast<double>((2 * n) + 1)));
    }
    constexpr double two = 2;
    const auto index = static_cast<std::ptrdiff_t>(j) - lowest;
    const DoubleDouble entry = *std::next(log_table.begin(), index);
    const TripleDouble log_c{
        .a = entry.hi, .b = entry.lo, .c = *std::next(log_table_third.begin(), index)};
    return log_c + ((sum * s) * two);
}

} // namespace sq::dist
