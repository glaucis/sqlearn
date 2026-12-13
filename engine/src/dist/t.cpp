/// @file
/// Student's t distribution over Boost.Math's, every edge answered before
/// Boost is called (docs/specs/native-engine-phase-3b.md §4.2).
#include "dist/policy.hpp" // first: the policy before any distribution

#include "dist/checks.hpp"
#include "dist/dist.hpp"
#include "dist/edges.hpp"

#include <boost/math/distributions/complement.hpp>
#include <boost/math/distributions/students_t.hpp>
#include <boost/math/special_functions/beta.hpp> // IWYU pragma: keep (lbeta)

#include <cmath>
#include <cstdlib>
#include <limits>
#include <optional>
#include <string_view>

namespace sq::dist {

namespace {

/// The SQL refusal's reason and fix of t's degrees of freedom.
constexpr auto df_why = "Student's t distribution's degrees of freedom are a positive finite "
                        "number: at 0 or below it has no density, and as they grow without "
                        "bound t becomes the standard normal";
constexpr auto df_fix = "pass degrees of freedom above 0 and finite (a sample of n rows gives "
                        "n - 1, so it needs at least 2 rows); for infinite degrees of freedom, "
                        "t's limit, call sqlearn_norm_* with mean 0 and sd 1";

/// Student's t, with sqlearn's policy.
using StudentsT = boost::math::students_t_distribution<double, Policy>;

/// Return log(1 + x² / df) without overflow: x / √df may pass the largest
/// double, so past e^300 it is 2 log(|x| / √df), its square's log, to
/// within e^(−600).
/// @param x The value, finite.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The log.
double log1p_square(double x, double df) {
    constexpr double largest_log = 300;
    const double log_q = std::log(std::abs(x)) - (std::log(df) / 2);
    if (log_q > largest_log) {
        return 2 * log_q;
    }
    const double q = x / std::sqrt(df);
    return std::log1p(q * q);
}

/// Return the log of t's density at x: the log of Boost's density where
/// that is a normal double, else its formula in logs, −(df + 1)/2 ·
/// log(1 + x²/df) − log(df)/2 − log B(df/2, 1/2), finite where the density
/// underflows. Its last two terms cancel when df is huge, so it is taken
/// only there, where the log is beyond −708 and that error small beside
/// it.
/// @param x The value, finite.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The log of the density.
double logpdf(double x, double df) {
    constexpr double half = 0.5;
    const double value = boost::math::pdf(StudentsT(df), x);
    if (value >= std::numeric_limits<double>::min() && std::isfinite(value)) {
        return std::log(value);
    }
    return (-((df + 1) / 2) * log1p_square(x, df)) - (std::log(df) / 2) -
           boost::math::lbeta(df / 2, half, Policy());
}

/// Answer `kind` inside the edges: x finite, p inside (0, 1).
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The answer.
double inside(Kind kind, double x, double df) {
    const StudentsT dist(df);
    switch (kind) {
    case Kind::pdf:
        return boost::math::pdf(dist, x);
    case Kind::logpdf:
        return logpdf(x, df);
    case Kind::cdf:
        return boost::math::cdf(dist, x);
    case Kind::sf:
        return boost::math::cdf(boost::math::complement(dist, x));
    case Kind::logsf:
        return std::log(boost::math::cdf(boost::math::complement(dist, x)));
    case Kind::ppf:
        return boost::math::quantile(dist, x);
    case Kind::isf:
        return boost::math::quantile(boost::math::complement(dist, x));
    }
    return std::numeric_limits<double>::quiet_NaN();
}

} // namespace

double t(Kind kind, double x, double df) {
    if (std::isnan(x) || std::isnan(df)) {
        return std::numeric_limits<double>::quiet_NaN();
    }
    require_positive(Family::t, kind, "df", df, df_why, df_fix);
    require_probability(Family::t, kind, x);
    if (const auto answer = line_edge(kind, x)) {
        return *answer;
    }
    return checked(Family::t, kind, inside(kind, x, df), -std::numeric_limits<double>::infinity(),
                   {x, df});
}

} // namespace sq::dist
