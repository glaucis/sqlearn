/// @file
/// The normal distribution's float32 kernel (docs/specs/native-engine-phase-3b.md
/// §4.1): every kind in plain double from z = (x − mean)/sd, no
/// double-double and no refinement; the edges, the refusals, a log density
/// near 0 and a quantile whose mean and sd · q cancel go to the float64
/// function (kernel.hpp).
///
/// - pdf and logpdf: −z²/2 − log sd − ½ log 2π, exponentiated for pdf (so
///   a tiny sd cannot overflow the product); z's two roundings and z²'s
///   reach the answer as about z² · 2e-16, under 3e-13 relative where the
///   density is a float above 0 (z below 40).
/// - cdf and sf: Boost's erfc of ∓z/√2 in double, halved, a few double ULPs
///   off, its argument's rounding moving it by under 2u² ε (u = z/√2, under
///   11 where a tail is a float above 0).
/// - logcdf and logsf: the log of the tail below ½, log1p of minus the other
///   above; where the tail is past the doubles' normal range (z past 37.5),
///   its asymptotic series log Q = −z²/2 − log z − ½ log 2π + log(1 − 1/z²
///   + 3/z⁴ − 15/z⁶ + 105/z⁸ − 945/z¹⁰), the next term below 1e-15 there.
/// - ppf and isf: q from Boost's erf_inv (tails from ¼) and erfc_inv
///   (below) in double, their rational approximations alone, as the float64
///   function's start, without its Newton steps and double-double residual;
///   then mean + sd · q, handed to the float64 function where it cancels
///   to below 1e-4 of sd · q (the float64 functions' ruled corner).
///
/// Measured on macOS arm64 (part 2's Task 9): within 0 float ULPs of
/// mpmath's value at the 185 forward and 57 inverse float points of the gate's file, 0 handed on;
/// within 1 float ULP of mpmath's at 1,500 off-grid groups (every kind, dense in the tails and at
/// each switch above); within 1 float ULP of the float64 function rounded to float over 40,000
/// random calls a kind and test_f32.cpp's sweeps. Its cost, a timing smoke check of single calls
/// under load, not a benchmark: pdf 45 ns against 145, cdf 100 against 220, logsf 140 against 700,
/// ppf 130 against 2,600 (the float64 function's).
#include "dist/dist.hpp"
#include "dist/f32/kernel.hpp" // first of Boost: its policy (dist/policy.hpp)

#include <boost/math/distributions/normal.hpp>  // IWYU pragma: keep (erf's parts, engine/iwyu.imp)
#include <boost/math/special_functions/erf.hpp> // IWYU pragma: keep (erf, erfc, erf_inv, erfc_inv)

#include <cmath>
#include <cstdlib>
#include <numbers>
#include <optional>

namespace sq::dist::f32 {

namespace {

/// ½ log(2π).
constexpr double log_root_two_pi = 0.91893853320467274178;

/// 1/√2.
constexpr double inverse_root_two = std::numbers::sqrt2 / 2;

/// From this z the upper tail is below the doubles' normal range: its log
/// by the asymptotic series.
constexpr double far_z = 37.5;

/// Return the upper tail Q(z), Boost's erfc in double.
/// @param z The standardised value, finite.
/// @return Q(z).
double upper_tail(double z) {
    constexpr double half = 0.5;
    return half * boost::math::erfc(z * inverse_root_two, FloatPolicy());
}

/// Return log Q(z) for z past far_z by its asymptotic series.
/// @param z The standardised value, at least far_z.
/// @return log Q(z).
double log_far_tail(double z) {
    const double s = 1 / (z * z);
    // 1 − s + 3s² − 15s³ + 105s⁴ − 945s⁵, by Horner's rule.
    constexpr double c2 = 3;
    constexpr double c3 = 15;
    constexpr double c4 = 105;
    constexpr double c5 = 945;
    const double series = -s * (1 - (s * (c2 - (s * (c3 - (s * (c4 - (s * c5))))))));
    constexpr double half = 0.5;
    return (-half * z * z) - std::log(z) - log_root_two_pi + std::log1p(series);
}

/// Return log Q(z): kernel.hpp's log_of_tail of Q(z), Q guessed the smaller
/// tail where z > 0, and past the
/// doubles' normal range the asymptotic series.
/// @param z The standardised value, finite.
/// @return log Q(z).
double log_upper_tail(double z) {
    if (z >= far_z) {
        return log_far_tail(z);
    }
    if (const auto answer =
            log_of_tail(z > 0, [&] { return upper_tail(z); }, [&] { return upper_tail(-z); })) {
        return *answer;
    }
    return log_far_tail(z);
}

/// Return the standard normal's upper quantile q, whose upper tail is r.
/// @param r The upper tail, inside (0, ½].
/// @return q.
double upper_quantile(double r) {
    constexpr double quarter = 0.25;
    if (r >= quarter) {
        // 1 − 2r is exact (Sterbenz).
        // NOLINTNEXTLINE(misc-include-cleaner): erf.hpp's, from its detail header
        return std::numbers::sqrt2 * boost::math::erf_inv(1 - (2 * r), FloatPolicy());
    }
    // NOLINTNEXTLINE(misc-include-cleaner): erf.hpp's, from its detail header
    return std::numbers::sqrt2 * boost::math::erfc_inv(2 * r, FloatPolicy());
}

} // namespace

float norm(Kind kind, float x, double mean, double sd) {
    const auto v = static_cast<double>(x);
    const bool inverse = kind == Kind::ppf || kind == Kind::isf;
    // The edges, NaN and the refusals are the float64 function's; so are
    // a mean or sd so large that sd · q or x − mean could overflow.
    constexpr double near_largest = 1e300;
    const bool inside = sd > 0 && sd < near_largest && std::abs(mean) < near_largest &&
                        (inverse ? (v > 0 && v < 1) : std::isfinite(v));
    if (!inside) {
        return static_cast<float>(dist::norm(kind, v, mean, sd));
    }
    if (inverse) {
        constexpr double half = 0.5;
        const bool upper = (kind == Kind::isf) == (v <= half);
        const double r = v <= half ? v : 1 - v;
        const double q = upper_quantile(r);
        const double step = upper ? sd * q : -(sd * q);
        const double answer = mean + step;
        constexpr double most_cancellation = 1e4;
        if (std::abs(answer) * most_cancellation < std::abs(step)) {
            return static_cast<float>(dist::norm(kind, v, mean, sd));
        }
        return static_cast<float>(answer);
    }
    const double z = (v - mean) / sd;
    constexpr double half = 0.5;
    if (!std::isfinite(z)) {
        return static_cast<float>(dist::norm(kind, v, mean, sd));
    }
    switch (kind) {
    case Kind::pdf:
        return static_cast<float>(std::exp((-half * z * z) - std::log(sd) - log_root_two_pi));
    case Kind::logpdf: {
        const double half_square = half * z * z;
        const double log_sd = std::log(sd);
        return answered(
            [&] {
                return without_cancellation(-half_square - log_sd - log_root_two_pi,
                                            half_square + std::abs(log_sd) + log_root_two_pi);
            },
            [&] { return dist::norm(kind, v, mean, sd); });
    }
    case Kind::cdf:
        return static_cast<float>(upper_tail(-z));
    case Kind::sf:
        return static_cast<float>(upper_tail(z));
    case Kind::logcdf:
        return static_cast<float>(log_upper_tail(-z));
    case Kind::logsf:
        return static_cast<float>(log_upper_tail(z));
    case Kind::ppf:
    case Kind::isf:
        break;
    }
    return static_cast<float>(dist::norm(kind, v, mean, sd));
}

} // namespace sq::dist::f32
