/// @file
/// The normal distribution over Boost.Math's standard normal, x standardised
/// by sqlearn and every edge answered before Boost is called, and the far
/// tail's logsf by an asymptotic series of its own, as scipy's log_ndtr;
/// logcdf is logsf at −z, the normal's symmetry, and log1p(−sf) where the
/// lower tail is above 1/2 (docs/specs/native-engine-phase-3b.md §4.2).
#include "dist/policy.hpp" // first: the policy before any distribution

#include "dist/checks.hpp"
#include "dist/dist.hpp"
#include "dist/edges.hpp"

#include <boost/math/distributions/complement.hpp>
#include <boost/math/distributions/normal.hpp>

#include <cmath>
#include <cstdlib>
#include <limits>
#include <numbers>
#include <optional>
#include <string_view>

namespace sq::dist {

namespace {

/// The most terms of the far tail's series: at z ≥ 37 each shrinks the
/// last by (2k − 1) / z² ≤ 0.06 for the first 40, far past ε of the sum
/// before then, so the bound is only a guard.
constexpr int most_terms = 40;

/// The smallest upper tail whose log is taken directly: below it the tail
/// nears the doubles' underflow, and its log comes of the series.
constexpr double smallest_direct_tail = 1e-300;

/// Return log Φ(−z), the log of the standard normal's upper tail at z, for
/// z far in it (z ≥ 37, where the tail is below 1e-300): −z²/2 −
/// log(z √(2π)) + log(1 − 1/z² + 3/z⁴ − 15/z⁶ + …), the series summed
/// until a term is below ε of the sum.
/// @param z The standardised value, at least 37 or +∞.
/// @return The log of the tail, finite until −z²/2 overflows.
double log_far_tail(double z) {
    const double inverse_square = 1 / (z * z);
    double term = 1;
    double sum = 0; // of the terms after the first, 1
    for (int k = 1; k <= most_terms; ++k) {
        term *= -static_cast<double>((2 * k) - 1) * inverse_square;
        sum += term;
        if (std::abs(term) < std::numeric_limits<double>::epsilon() * std::abs(1 + sum)) {
            break;
        }
    }
    const double half_log_two_pi = std::log(2 * std::numbers::pi) / 2;
    return (-(z * z) / 2) - (std::log(z) + half_log_two_pi) + std::log1p(sum);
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

/// The standard normal, which every call takes: sqlearn standardises x
/// itself, since Boost's normal with a large sd overflows inside (sd · √2,
/// (x − mean)² / (2 sd²)) and answers NaN for finite arguments.
using Standard = boost::math::normal_distribution<double, Policy>;

/// Answer an inverse: mean + sd · q, q the standard normal's quantile of p
/// (an answer past the largest double is ±∞, honest).
/// @param kind ppf or isf.
/// @param p The probability, inside (0, 1).
/// @param mean The mean, finite.
/// @param sd The standard deviation, above 0 and finite.
/// @return The x.
double inverse(Kind kind, double p, double mean, double sd) {
    const Standard standard;
    const double q = kind == Kind::ppf
                         ? boost::math::quantile(standard, p)
                         : boost::math::quantile(boost::math::complement(standard, p));
    return mean + (sd * q);
}

/// Return the log of the standard normal's upper tail at z: the log of
/// Boost's tail where that is at least smallest_direct_tail, else the far
/// tail's series (log_far_tail), finite past the tail's underflow.
/// @param z The standardised value, finite.
/// @return The log of the tail.
double log_upper_tail(double z) {
    const double tail = boost::math::cdf(boost::math::complement(Standard(), z));
    if (tail >= smallest_direct_tail) {
        return std::log(tail);
    }
    return log_far_tail(z);
}

/// Answer `kind` at the standardised value z, by Boost's standard normal.
/// @param kind One of pdf, logpdf, cdf, logcdf, sf and logsf.
/// @param z (x − mean) / sd, finite.
/// @param sd The standard deviation, above 0 and finite.
/// @return The answer: the densities scaled by sd, the tails as they are.
double at(Kind kind, double z, double sd) {
    const Standard standard;
    switch (kind) {
    case Kind::pdf: {
        const double density = boost::math::pdf(standard, z);
        // A density below the normal doubles has lost digits: by its log.
        if (density < std::numeric_limits<double>::min()) {
            return std::exp(boost::math::logpdf(standard, z) - std::log(sd));
        }
        return density / sd;
    }
    case Kind::logpdf:
        return boost::math::logpdf(standard, z) - std::log(sd);
    case Kind::cdf:
        return boost::math::cdf(standard, z);
    case Kind::logcdf:
        // Above the centre the lower tail is near 1, and the log of its
        // complement, the upper tail below 1/2, keeps the digits of a log
        // near 0; at or below it, the lower tail at z is the upper tail at
        // −z, whose log is finite past its underflow.
        if (z > 0) {
            return std::log1p(-boost::math::cdf(boost::math::complement(standard, z)));
        }
        return log_upper_tail(-z);
    case Kind::sf:
        return boost::math::cdf(boost::math::complement(standard, z));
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
    // x − mean may overflow, and the quotient past a tiny sd: an infinite
    // z is an edge of its own.
    const double z = (x - mean) / sd;
    if (const auto answer = line_edge(kind, z)) {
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
