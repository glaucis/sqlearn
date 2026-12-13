/// @file
/// Double-double arithmetic: a number carried as the unevaluated sum of two
/// doubles, hi + lo with |lo| at most half an ULP of hi, about 106 bits, for
/// the arguments the distributions form before a special function (the
/// normal's (x − mean) / sd and z / √2, for one) where a double's rounding,
/// magnified by the function, would cost the 4-ULP bar
/// (docs/specs/native-engine-phase-3b.md §4.3). The error-free
/// transformations are Knuth's two-sum and the product through std::fma
/// (FMA contraction is off, ADR 0071: the only fused operation is the
/// explicit one); the rest are the classic double-double algorithms (Dekker
/// 1971; Bailey's QD), each with its error bound beside it, in units of
/// u = 2^-53. Never `-ffast-math` (ADR 0063): it reassociates the sums these
/// depend on. A result whose high part is not finite has a low part of 0,
/// so an overflow gives ±∞, never NaN. The dist group's own.
#pragma once

#include <array>
#include <cmath>
#include <iterator>
#include <limits>

namespace sq::dist {

/// A double-double: the number hi + lo, normalised (hi = hi + lo rounded).
struct DoubleDouble {
    double hi; ///< The leading double.
    double lo; ///< The rounding error of hi, at most half an ULP of it.
};

/// Return `hi` and `lo` as they are when hi is finite, else hi and 0.
/// @param hi The leading part.
/// @param lo The trailing part.
/// @return The double-double.
[[nodiscard]] inline DoubleDouble finite_or_edge(double hi, double lo) noexcept {
    return std::isfinite(hi) ? DoubleDouble{.hi = hi, .lo = lo} : DoubleDouble{.hi = hi, .lo = 0};
}

/// Return a + b exactly, for any a and b (Knuth's two-sum, six operations):
/// hi = a + b rounded, lo its exact rounding error.
/// @param a One double.
/// @param b The other.
/// @return a + b as a double-double, exact unless it overflows.
[[nodiscard]] inline DoubleDouble two_sum(double a, double b) noexcept {
    const double hi = a + b;
    const double b_part = hi - a;
    const double lo = (a - (hi - b_part)) + (b - b_part);
    return finite_or_edge(hi, lo);
}

/// Return a + b exactly when |a| ≥ |b| or a is 0 (Dekker's fast two-sum,
/// three operations).
/// @param a The larger in magnitude.
/// @param b The smaller.
/// @return a + b as a double-double, exact unless it overflows.
[[nodiscard]] inline DoubleDouble fast_two_sum(double a, double b) noexcept {
    const double hi = a + b;
    const double lo = b - (hi - a);
    return finite_or_edge(hi, lo);
}

/// Return a · b exactly: hi = a · b rounded, lo = std::fma(a, b, −hi), its
/// exact rounding error unless the product underflows (below about 2^-969
/// lo itself rounds to the subnormals) or overflows.
/// @param a One double.
/// @param b The other.
/// @return a · b as a double-double.
[[nodiscard]] inline DoubleDouble two_prod(double a, double b) noexcept {
    const double hi = a * b;
    return finite_or_edge(hi, std::fma(a, b, -hi));
}

/// Return the double nearest the double-double.
/// @param a The double-double.
/// @return hi + lo rounded.
[[nodiscard]] inline double to_double(DoubleDouble a) noexcept {
    return a.hi + a.lo;
}

/// Return −a, exactly.
/// @param a The double-double.
/// @return Its negation.
[[nodiscard]] inline DoubleDouble operator-(DoubleDouble a) noexcept {
    return {.hi = -a.hi, .lo = -a.lo};
}

/// Return a + b, within 2u² of it relative to |a| + |b| (the accurate
/// addition: both parts two-summed).
/// @param a One double-double.
/// @param b The other.
/// @return The sum.
[[nodiscard]] inline DoubleDouble operator+(DoubleDouble a, DoubleDouble b) noexcept {
    const DoubleDouble high = two_sum(a.hi, b.hi);
    const DoubleDouble low = two_sum(a.lo, b.lo);
    DoubleDouble sum = fast_two_sum(high.hi, high.lo + low.hi);
    sum = fast_two_sum(sum.hi, sum.lo + low.lo);
    return finite_or_edge(sum.hi, sum.lo);
}

/// Return a + b, within 2u² of it relative to |a| + |b|.
/// @param a The double-double.
/// @param b The double.
/// @return The sum.
[[nodiscard]] inline DoubleDouble operator+(DoubleDouble a, double b) noexcept {
    const DoubleDouble high = two_sum(a.hi, b);
    return fast_two_sum(high.hi, high.lo + a.lo);
}

/// Return a − b.
/// @param a The double-double.
/// @param b The double-double taken from it.
/// @return The difference.
[[nodiscard]] inline DoubleDouble operator-(DoubleDouble a, DoubleDouble b) noexcept {
    return a + (-b);
}

/// Return a − b.
/// @param a The double-double.
/// @param b The double taken from it.
/// @return The difference.
[[nodiscard]] inline DoubleDouble operator-(DoubleDouble a, double b) noexcept {
    return a + (-b);
}

/// Return a · b, within 4u² of it relative (Bailey's product: the exact
/// product of the highs, the cross terms added; lo · lo is below u²).
/// @param a One double-double.
/// @param b The other.
/// @return The product.
[[nodiscard]] inline DoubleDouble operator*(DoubleDouble a, DoubleDouble b) noexcept {
    const DoubleDouble product = two_prod(a.hi, b.hi);
    if (!std::isfinite(product.hi)) {
        return product;
    }
    return fast_two_sum(product.hi, product.lo + ((a.hi * b.lo) + (a.lo * b.hi)));
}

/// Return a · b, within 3u² of it relative.
/// @param a The double-double.
/// @param b The double.
/// @return The product.
[[nodiscard]] inline DoubleDouble operator*(DoubleDouble a, double b) noexcept {
    const DoubleDouble product = two_prod(a.hi, b);
    if (!std::isfinite(product.hi)) {
        return product;
    }
    return fast_two_sum(product.hi, product.lo + (a.lo * b));
}

/// Return a / b, within 4u² of it relative: the first quotient's remainder
/// a − q · b formed exactly by std::fma (exact unless it underflows, below
/// about 2^-969: scale both first where it might), then divided again.
/// @param a The double-double dividend.
/// @param b The double divisor, not 0.
/// @return The quotient.
[[nodiscard]] inline DoubleDouble operator/(DoubleDouble a, double b) noexcept {
    const double first = a.hi / b;
    if (!std::isfinite(first)) {
        return {.hi = first, .lo = 0};
    }
    const double remainder = std::fma(-first, b, a.hi) + a.lo;
    return fast_two_sum(first, remainder / b);
}

/// Return a / b, within 8u² of it relative: the first quotient's remainder
/// a − q · b formed in double-double, then divided again.
/// @param a The double-double dividend.
/// @param b The double-double divisor, not 0.
/// @return The quotient.
[[nodiscard]] inline DoubleDouble operator/(DoubleDouble a, DoubleDouble b) noexcept {
    const double first = a.hi / b.hi;
    if (!std::isfinite(first)) {
        return {.hi = first, .lo = 0};
    }
    const DoubleDouble remainder = a - (b * first);
    return fast_two_sum(first, remainder.hi / b.hi);
}

/// Return √a, within 4u² of it relative (one Newton step from the double
/// square root, its residual a − s² formed in double-double).
/// @param a The double-double, at least 0.
/// @return Its square root.
[[nodiscard]] inline DoubleDouble sqrt(DoubleDouble a) noexcept {
    const double root = std::sqrt(a.hi);
    if (root == 0 || !std::isfinite(root)) {
        return {.hi = root, .lo = 0};
    }
    const DoubleDouble residual = a - two_prod(root, root);
    return fast_two_sum(root, residual.hi / (2 * root));
}

/// Return a², within 3u² of it relative.
/// @param a The double-double.
/// @return Its square.
[[nodiscard]] inline DoubleDouble square(DoubleDouble a) noexcept {
    const DoubleDouble product = two_prod(a.hi, a.hi);
    if (!std::isfinite(product.hi)) {
        return product;
    }
    return fast_two_sum(product.hi, product.lo + (2 * a.hi * a.lo));
}

/// log 2 in double-double (mpmath at 50 digits, the value and its remainder
/// rounded to doubles).
inline constexpr DoubleDouble log_two{.hi = 0.6931471805599453, .lo = 2.3190468138462996e-17};

/// log 2 − log_two, its third word (mpmath at 60 digits).
inline constexpr double log_two_third = 5.707708438416212e-34;

/// Return e^a in double-double, within 1e-31 of it relative where it is a
/// normal double (measured against mpmath): a = k log 2 + r, |r| ≤ log 2 /
/// 2, k log 2 in three words, exact by two_prod; e^r as (1 + s)^(2^9), s = e^(r /
/// 2^9) − 1 by its Taylor series to degree 8 by Horner's rule, the
/// coefficients 1/n! in double-double (|r / 2^9| < 6.8e-4, so the next term
/// is below 1e-34 of it), then squared nine times in the form s ← 2s + s²,
/// which keeps s's digits; times 2^k. 0 below about −745, ∞ above about
/// 709.8; a subnormal result keeps the subnormals' digits. About 250 ns on
/// an Apple M-series core, against libm's 2 (exp_extended: 34).
/// @param a The exponent, a double-double.
/// @return e^a.
[[nodiscard]] inline DoubleDouble exp_dd(DoubleDouble a) noexcept {
    constexpr double overflows = 709.8;
    constexpr double underflows = -745.2;
    if (a.hi > overflows) {
        return {.hi = std::numeric_limits<double>::infinity(), .lo = 0};
    }
    if (a.hi < underflows) {
        return {.hi = 0, .lo = 0};
    }
    // 1/n! for n = 2 to 8 (mpmath at 50 digits); 1/1! is 1.
    constexpr std::array<DoubleDouble, 7> inverse_factorials = {{
        {.hi = 0.5, .lo = 0},
        {.hi = 0.16666666666666666, .lo = 9.25185853854297e-18},
        {.hi = 0.041666666666666664, .lo = 2.3129646346357427e-18},
        {.hi = 0.008333333333333333, .lo = 1.1564823173178714e-19},
        {.hi = 0.001388888888888889, .lo = -5.300543954373577e-20},
        {.hi = 0.0001984126984126984, .lo = 1.7209558293420705e-22},
        {.hi = 2.48015873015873e-05, .lo = 2.1511947866775882e-23},
    }};
    const double k = std::nearbyint(a.hi / log_two.hi);
    // k log 2 in three words, each product exact by two_prod but the
    // last's, so the reduction adds under 1e-33 however large k is (log 2
    // in two words, its low product rounded, left |a| · 2e-32).
    DoubleDouble r =
        ((a - two_prod(log_two.hi, k)) - two_prod(log_two.lo, k)) - (log_two_third * k);
    constexpr int halvings = 9;
    r = {.hi = std::ldexp(r.hi, -halvings), .lo = std::ldexp(r.lo, -halvings)};
    // s = r (1 + r (1/2! + r (1/3! + … + r / 8!))).
    DoubleDouble s = inverse_factorials.back();
    for (auto c = inverse_factorials.rbegin() + 1; c != inverse_factorials.rend(); ++c) {
        s = (s * r) + *c;
    }
    s = ((s * r) + 1.0) * r;
    constexpr double two = 2;
    for (int i = 0; i < halvings; ++i) {
        s = (s * two) + (s * s);
    }
    const DoubleDouble one_plus = s + 1.0;
    const int power = static_cast<int>(k);
    // In two steps, so 2^power itself never overflows or underflows first.
    const int first = power / 2;
    const auto scale = [](DoubleDouble v, int by) {
        return DoubleDouble{.hi = std::ldexp(v.hi, by), .lo = std::ldexp(v.lo, by)};
    };
    const DoubleDouble scaled = scale(scale(one_plus, first), power - first);
    return finite_or_edge(scaled.hi, scaled.lo);
}

/// Return e^a to about 2^-61 of it relative (a double and a half, measured
/// against mpmath: under 5e-19), as a double-double, for a factor that must
/// not add its own rounding to a double answer (erfc's e^(−u²)) at a
/// fraction of exp_dd's cost (about 34 ns against 250): a = k log 2 + r,
/// |r| ≤ log 2 / 2, k log 2 exact by two_prod; e^r = 1 + r + r²/2 + r³/6
/// in double-double, the terms from r⁴/4! to r^16/16! in double (each
/// below 2^-10, so a double's rounding of them is below 2^-63; the next
/// term is below 2^-67); times 2^k. 0 below about −745, ∞ above about
/// 709.8.
/// @param a The exponent, a double-double.
/// @return e^a, hi + lo.
[[nodiscard]] inline DoubleDouble exp_extended(DoubleDouble a) noexcept {
    constexpr double overflows = 709.8;
    constexpr double underflows = -745.2;
    if (a.hi > overflows) {
        return {.hi = std::numeric_limits<double>::infinity(), .lo = 0};
    }
    if (a.hi < underflows) {
        return {.hi = 0, .lo = 0};
    }
    // 1/n! for n = 4 to 16, highest first (mpmath at 40 digits).
    constexpr std::array<double, 13> inverse_factorials = {
        4.779477332387385e-14,  7.647163731819816e-13,  1.1470745597729725e-11,
        1.6059043836821613e-10, 2.08767569878681e-09,   2.505210838544172e-08,
        2.755731922398589e-07,  2.7557319223985893e-06, 2.48015873015873e-05,
        0.0001984126984126984,  0.001388888888888889,   0.008333333333333333,
        0.041666666666666664,
    };
    constexpr DoubleDouble sixth{.hi = 0.16666666666666666, .lo = 9.25185853854297e-18};
    const double k = std::nearbyint(a.hi / log_two.hi);
    const DoubleDouble r = a - (log_two * k);
    double tail = 0;
    for (const double c : inverse_factorials) {
        tail = (tail * r.hi) + c;
    }
    const double r_squared = r.hi * r.hi;
    tail *= r_squared * r_squared;
    const DoubleDouble square_r = square(r);
    constexpr double half = 0.5;
    const DoubleDouble low_terms = r + (square_r * half) + ((square_r * r) * sixth);
    const DoubleDouble one_plus = (low_terms + tail) + 1.0;
    const int power = static_cast<int>(k);
    // In two steps, so 2^power itself never overflows or underflows first.
    const int first = power / 2;
    const auto scale = [](DoubleDouble v, int by) {
        return DoubleDouble{.hi = std::ldexp(v.hi, by), .lo = std::ldexp(v.lo, by)};
    };
    const DoubleDouble scaled = scale(scale(one_plus, first), power - first);
    return finite_or_edge(scaled.hi, scaled.lo);
}

/// Return log a in double-double, a positive and finite, within 1e-31 of
/// it relative (measured against mpmath at 60 digits): a = m · 2^k, m in [√½, √2), k log 2 exact by
/// two_prod; log m from the double log y = log(m.hi) and one Newton step,
/// y + (m e^(−y) − 1), whose error is the square of the double's, below
/// 2^-106.
/// @param a The positive double-double.
/// @return Its log.
[[nodiscard]] inline DoubleDouble log_dd(DoubleDouble a) noexcept {
    int exponent = 0;
    const double mantissa_hi = std::frexp(a.hi, &exponent);
    DoubleDouble m{.hi = mantissa_hi, .lo = std::ldexp(a.lo, -exponent)};
    constexpr double root_half = 0.7071067811865476;
    if (m.hi < root_half) {
        constexpr double two = 2;
        m = m * two;
        --exponent;
    }
    const double y = std::log(m.hi);
    const DoubleDouble step = (m * exp_dd({.hi = -y, .lo = 0})) - 1.0;
    return (log_two * static_cast<double>(exponent)) + (step + y);
}

} // namespace sq::dist
