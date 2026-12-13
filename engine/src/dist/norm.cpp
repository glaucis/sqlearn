/// @file
/// The normal distribution, to the 4-ULP bar (docs/specs/native-engine-
/// phase-3b.md §2, §4.3). Every edge is answered before Boost is called.
/// z = (x − mean) / sd is formed in double-double, and so is z / √2: a
/// double z's rounding, magnified by the tails' condition number z², cost
/// up to 893 ULPs (part 1's measurement). Boost's erfc, accurate at an exact
/// double (Boost carries z²'s rounding into its exp), takes z / √2's high
/// part, and the low part enters through erfc's derivative; the density
/// takes the double-double square. The quantiles refine Boost's inverse
/// erf and erfc against erf and erfc themselves (refine.hpp), carrying the
/// root in double-double into mean + sd · q, where the two may cancel.
/// The far tail's logsf is an asymptotic series of its own, as scipy's
/// log_ndtr; logcdf is logsf at −z, the normal's symmetry, and a tail
/// above 1/2 has its log as log1p of minus the other.
#include "dist/policy.hpp" // first: the policy before any distribution

#include "dist/checks.hpp"
#include "dist/dist.hpp"
#include "dist/double_double.hpp"
#include "dist/edges.hpp"
#include "dist/erf.hpp"
#include "dist/refine.hpp"

#include <boost/math/distributions/normal.hpp>  // IWYU pragma: keep (erf's parts, engine/iwyu.imp)
#include <boost/math/special_functions/erf.hpp> // IWYU pragma: keep (erf, erfc, erf_inv, erfc_inv)

#include <cmath>
#include <cstdlib>
#include <limits>
#include <optional>
#include <string_view>

namespace sq::dist {

namespace {

/// 1/√2, √2, 1/√(2π) and log √(2π) in double-double, and 2/√π, (mpmath at
/// 50 digits, the value and its remainder rounded to doubles).
constexpr DoubleDouble inverse_root_two{.hi = 0.7071067811865476, .lo = -4.833646656726457e-17};
constexpr DoubleDouble root_two{.hi = 1.4142135623730951, .lo = -9.667293313452913e-17};
constexpr DoubleDouble inverse_root_two_pi{.hi = 0.3989422804014327, .lo = -2.49232720227773e-17};
constexpr DoubleDouble log_root_two_pi{.hi = 0.9189385332046728, .lo = -3.8782941580672414e-17};
constexpr double two_over_root_pi = 1.1283791670955126;

/// The most terms of the far tail's series: at z ≥ 37 each shrinks the
/// last by (2k − 1) / z² ≤ 0.06 for the first 40, far past ε of the sum
/// before then, so the bound is only a guard.
constexpr int most_terms = 40;

/// The smallest upper tail whose log is taken directly: below it the tail
/// nears the doubles' underflow, and its log comes of the series.
constexpr double smallest_direct_tail = 1e-300;

/// The most Newton steps a quantile's refinement takes: Boost's inverse
/// starts within a few ULPs, and Newton ends in one or two; the bound is
/// a guard.
constexpr int most_steps = 8;

/// Return z = (x − mean) / sd in double-double, within 4u² of it relative:
/// x − mean exact by two_sum, then divided. Scaled first by powers of two
/// (exact): down by 4 where x or the mean nears the largest double, so
/// x − mean cannot overflow; up by 2^600 where sd is below 2^-900, so the
/// division's remainder stays above the subnormals (a tiny sd's remainder
/// lost there cost the density 2216 ULPs). An infinite z has a low part
/// of 0.
/// @param x The value, finite.
/// @param mean The mean, finite.
/// @param sd The standard deviation, above 0 and finite.
/// @return z.
DoubleDouble standardize(double x, double mean, double sd) {
    constexpr double near_largest = 0x1p1020;
    constexpr int quarter = -2;
    if (std::abs(x) > near_largest || std::abs(mean) > near_largest) {
        x = std::ldexp(x, quarter);
        mean = std::ldexp(mean, quarter);
        sd = std::ldexp(sd, quarter);
    }
    DoubleDouble difference = two_sum(x, -mean);
    if (difference.hi == 0) {
        return {.hi = 0, .lo = 0};
    }
    constexpr double tiny_sd = 0x1p-900;
    constexpr int lift = 600;
    if (sd < tiny_sd) {
        difference =
            finite_or_edge(std::ldexp(difference.hi, lift), std::ldexp(difference.lo, lift));
        sd = std::ldexp(sd, lift);
    }
    return difference / sd;
}

/// Return erfc(u) at a double-double u: Boost's erfc at u's high part,
/// accurate at that exact double, less u's low part times erfc's slope
/// there, −(2/√π) e^(−u²). The second order, (u.lo)² · u · e^(−u²), is
/// below 2u⁴ (u.lo / u)² of the answer, under 1e-26 of it for u ≤ 27.
/// @param u The argument, finite.
/// @return erfc(u), within Boost's erfc's error at a double.
double erfc_of(DoubleDouble u) {
    const double at_high = boost::math::erfc(u.hi, Policy());
    if (u.lo == 0) {
        return at_high;
    }
    return at_high - (u.lo * two_over_root_pi * std::exp(-(u.hi * u.hi)));
}

/// Return the standard normal's upper tail at a double-double z: erfc(z /
/// √2) / 2, z / √2 in double-double.
/// @param z The standardised value, finite.
/// @return The tail.
double upper_tail(DoubleDouble z) {
    return erfc_of(z * inverse_root_two) / 2;
}

/// Return −z²/2 in double-double, as (z · ½) · z, which overflows only
/// where z²/2 does (−∞ then).
/// @param z The standardised value.
/// @return −z²/2.
DoubleDouble minus_half_square(DoubleDouble z) {
    constexpr double half = 0.5;
    return -((z * half) * z);
}

/// Return log Φ(−z), the log of the standard normal's upper tail at z, for
/// z far in it (z ≥ 37, where the tail is below 1e-300): −z²/2 −
/// log(z √(2π)) + log(1 − 1/z² + 3/z⁴ − 15/z⁶ + …), the series summed
/// until a term is below ε of the sum, and the rest summed in double-double
/// from the double-double z, so its error is the last rounding's.
/// @param z The standardised value, at least 36 and finite.
/// @return The log of the tail in double-double, −∞ only where −z²/2 is
/// past the doubles.
DoubleDouble log_far_tail(DoubleDouble z) {
    const double inverse_square = 1 / (z.hi * z.hi);
    double term = 1;
    double sum = 0; // of the terms after the first, 1
    for (int k = 1; k <= most_terms; ++k) {
        term *= -static_cast<double>((2 * k) - 1) * inverse_square;
        sum += term;
        if (std::abs(term) < std::numeric_limits<double>::epsilon() * std::abs(1 + sum)) {
            break;
        }
    }
    const DoubleDouble exponent = minus_half_square(z);
    if (!std::isfinite(exponent.hi)) {
        return {.hi = -std::numeric_limits<double>::infinity(), .lo = 0};
    }
    return exponent - log_dd(z) - log_root_two_pi + std::log1p(sum);
}

/// Return the log of the standard normal's upper tail at z: log1p of minus
/// the lower tail where z < 0 (the upper tail above 1/2); the log of the
/// tail where it is at least smallest_direct_tail; else the far tail's
/// series (log_far_tail), finite past the tail's underflow.
/// @param z The standardised value, finite.
/// @return The log of the tail.
double log_upper_tail(DoubleDouble z) {
    if (z.hi < 0) {
        return std::log1p(-upper_tail(-z));
    }
    const double tail = upper_tail(z);
    if (tail >= smallest_direct_tail) {
        return std::log(tail);
    }
    return to_double(log_far_tail(z));
}

/// Return the density φ(z) / sd: e^(−z²/2) / √(2π) / sd, the exponent in
/// double-double, its low part entering as e^lo ≈ 1 + lo (lo is below
/// an ULP of z²/2, its square below u²). sd's power of two, 2^−k, joins
/// the exponent as −k · log 2 (exact by two_prod) wherever e^(−z²/2) alone
/// would underflow and the density not (a tiny sd: 5e-299 at sd = 1e-300
/// is 5.4e-244); elsewhere it scales the product last. The error: exp's at
/// an exact double, and the product's rounding.
/// @param z The standardised value, finite.
/// @param sd The standard deviation, above 0 and finite.
/// @return The density.
double density(DoubleDouble z, double sd) {
    DoubleDouble exponent = minus_half_square(z);
    if (!std::isfinite(exponent.hi)) {
        return 0;
    }
    int k = 0;
    const double mantissa = std::frexp(sd, &k);
    int scale = -k; // the power of two still to apply
    constexpr double exp_underflows = -700;
    if (exponent.hi < exp_underflows && scale > 0) {
        exponent = exponent + (log_two * static_cast<double>(scale));
        scale = 0;
    }
    const double e = std::exp(exponent.hi);
    DoubleDouble product = two_prod(e, inverse_root_two_pi.hi);
    product = fast_two_sum(product.hi,
                           product.lo + (e * inverse_root_two_pi.lo) + (product.hi * exponent.lo));
    return std::ldexp(to_double(product / mantissa), scale);
}

/// Return the log of the density: −z²/2 − log √(2π) − log sd, summed in
/// double-double, log sd too (log_dd), so a log near 0 keeps its digits
/// (at sd = 1e-300, 690.8 of log sd and 703 of z²/2 leave 13: a double log
/// sd alone cost 67 ULPs there; at sd = 0.398, a density near 1, 32).
/// @param z The standardised value, finite.
/// @param sd The standard deviation, above 0 and finite.
/// @return The log of the density, −∞ where it is past the doubles.
double log_density(DoubleDouble z, double sd) {
    const DoubleDouble exponent = minus_half_square(z);
    if (!std::isfinite(exponent.hi)) {
        return -std::numeric_limits<double>::infinity();
    }
    return to_double(exponent - log_root_two_pi - log_dd({.hi = sd, .lo = 0}));
}

/// The SQL refusals' reasons and fixes of the normal's parameters.
constexpr auto sd_why = "a normal distribution's standard deviation is a positive finite number: "
                        "at 0 or below it has no density, and an infinite one spreads it to "
                        "nothing";
constexpr auto sd_fix = "pass a standard deviation above 0 and finite; a column whose standard "
                        "deviation is 0 is constant, and its rows can be left out (WHERE sd > 0)";
constexpr auto mean_why = "a normal distribution's mean is a finite number: one centred at "
                          "infinity has no values to give";
constexpr auto mean_fix = "pass a finite mean: find where the infinite value comes from (an "
                          "overflow, a division by zero) and leave out its rows (WHERE "
                          "isfinite(mean))";

/// Return the standard normal's upper quantile in double-double: the q ≥ 0
/// whose upper tail is r. Each range refines Boost's inverse against the
/// function it inverts, evaluated at exact doubles (refine.hpp), so no
/// argument is rounded on the way; then one Newton correction from the
/// best double, its residual in double-double (erf_dd, erfc_dd), carries q
/// past a double's digits, for mean + sd · q where the two cancel (a double
/// q, within an ULP, cost 5 ULPs at ppf(0.0988; 345, 307)):
/// - r ≥ 1/4: erf(u) = 1 − 2r (exact, Sterbenz), from Boost's erf_inv; q =
///   √2 u. Near the centre erf keeps the digits of a small q that erfc,
///   near 1 there, would lose.
/// - 1e-300 ≤ r < 1/4: erfc(u) = 2r (exact), from Boost's erfc_inv; q =
///   √2 u.
/// - r < 1e-300 (subnormal included), where erfc's slope underflows: log
///   of the tail (the far series, in double-double) = log r (log_dd), in
///   q itself, its slope −(q + 1/q) to O(q⁻³), so Newton converges by a
///   factor of about q⁻⁴ a step; the residual is a double-double already,
///   within about 1e-19 of the log (the series' sum, a double), so q is
///   within 1e-22 of itself.
/// @param r The upper tail, inside (0, 1/2].
/// @return q, hi + lo.
DoubleDouble standard_upper_quantile(double r) {
    const auto slope_at = [](double u) { return two_over_root_pi * std::exp(-(u * u)); };
    constexpr double quarter = 0.25;
    if (r >= quarter) {
        const double target = 1 - (2 * r);
        const auto erf_at = [&](double u) {
            return Evaluation{.value = boost::math::erf(u, Policy()), .slope = slope_at(u)};
        };
        // NOLINTNEXTLINE(misc-include-cleaner): erf.hpp's, from its detail header
        const double start = boost::math::erf_inv(target, Policy());
        const double u = refine_root(erf_at, target, start, most_steps).hi;
        const double residual = to_double(DoubleDouble{.hi = target, .lo = 0} - erf_dd(u));
        return DoubleDouble{.hi = u, .lo = residual / slope_at(u)} * root_two;
    }
    if (r >= smallest_direct_tail) {
        const double target = 2 * r;
        const auto erfc_at = [&](double u) {
            return Evaluation{.value = boost::math::erfc(u, Policy()), .slope = -slope_at(u)};
        };
        // NOLINTNEXTLINE(misc-include-cleaner): erf.hpp's, from its detail header
        const double start = boost::math::erfc_inv(target, Policy());
        const double u = refine_root(erfc_at, target, start, most_steps, {.lower = 0}).hi;
        const double residual = to_double(DoubleDouble{.hi = target, .lo = 0} - erfc_dd(u));
        return DoubleDouble{.hi = u, .lo = -residual / slope_at(u)} * root_two;
    }
    const DoubleDouble log_r = log_dd({.hi = r, .lo = 0});
    const auto log_tail_at = [&](double q) {
        return Evaluation{.value = to_double(log_far_tail({.hi = q, .lo = 0}) - log_r),
                          .slope = -(q + (1 / q))};
    };
    const double start = std::sqrt(-2 * to_double(log_r));
    return refine_root(log_tail_at, 0, start, most_steps, {.lower = 0});
}

/// Answer an inverse: mean + sd · q, q the standard normal's quantile of p
/// in double-double, the sum formed in double-double and rounded once (the
/// mean and sd · q may cancel: at ppf(0.01; 5, 2) to 0.35 from 5 and 4.65,
/// where a double q cost 12 ULPs). The tail below 1/2 is the one inverted,
/// 1 − p exact (Sterbenz) above it, and the side set by the sign. An
/// answer past the largest double is ±∞, honest.
/// @param kind ppf or isf.
/// @param p The probability, inside (0, 1).
/// @param mean The mean, finite.
/// @param sd The standard deviation, above 0 and finite.
/// @return The x.
double inverse(Kind kind, double p, double mean, double sd) {
    constexpr double half = 0.5;
    bool below_mean = kind == Kind::ppf; // ppf of a p below 1/2 is below the mean
    double tail = p;
    if (p > half) {
        tail = 1 - p;
        below_mean = !below_mean;
    }
    DoubleDouble q = standard_upper_quantile(tail);
    if (below_mean) {
        q = -q;
    }
    return to_double((q * sd) + mean);
}

/// Answer `kind` at the standardised value z.
/// @param kind One of pdf, logpdf, cdf, logcdf, sf and logsf.
/// @param z (x − mean) / sd in double-double, finite.
/// @param sd The standard deviation, above 0 and finite.
/// @return The answer: the densities scaled by sd, the tails as they are.
double at(Kind kind, DoubleDouble z, double sd) {
    switch (kind) {
    case Kind::pdf:
        return density(z, sd);
    case Kind::logpdf:
        return log_density(z, sd);
    case Kind::cdf:
        // The lower tail at z is the upper tail at −z.
        return upper_tail(-z);
    case Kind::logcdf:
        return log_upper_tail(-z);
    case Kind::sf:
        return upper_tail(z);
    case Kind::logsf:
        return log_upper_tail(z);
    case Kind::ppf:
    case Kind::isf:
        break; // inverse()'s
    }
    return std::numeric_limits<double>::quiet_NaN();
}

/// Answer `kind` inside the edges: x finite, p inside (0, 1).
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param mean The mean, finite.
/// @param sd The standard deviation, above 0 and finite.
/// @return The answer.
double inside(Kind kind, double x, double mean, double sd) {
    if (is_inverse(kind)) {
        return inverse(kind, x, mean, sd);
    }
    // z past the largest double (a tiny sd) is an edge of its own.
    const DoubleDouble z = standardize(x, mean, sd);
    if (const auto answer = line_edge(kind, z.hi)) {
        return *answer;
    }
    return at(kind, z, sd);
}

} // namespace

double norm(Kind kind, double x, double mean, double sd) {
    if (std::isnan(x) || std::isnan(mean) || std::isnan(sd)) {
        return std::numeric_limits<double>::quiet_NaN();
    }
    require_positive(Family::norm, kind, "sd", sd, sd_why, sd_fix);
    require_finite(Family::norm, kind, "mean", mean, mean_why, mean_fix);
    require_probability(Family::norm, kind, x);
    if (const auto answer = line_edge(kind, x)) {
        return *answer;
    }
    return inside(kind, x, mean, sd);
}

} // namespace sq::dist
