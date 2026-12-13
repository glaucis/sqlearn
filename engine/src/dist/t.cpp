/// @file
/// Student's t distribution over Boost.Math's, every edge answered before
/// Boost is called (docs/specs/native-engine-phase-3b.md §4.2).
#include "dist/policy.hpp" // first: the policy before any distribution

#include "dist/checks.hpp"
#include "dist/dist.hpp"
#include "dist/edges.hpp"

#include <boost/math/distributions/complement.hpp>
#include <boost/math/distributions/students_t.hpp>

#include <cmath>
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
        // Boost's own logpdf for this distribution is log(pdf) too.
        return std::log(boost::math::pdf(dist, x));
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
