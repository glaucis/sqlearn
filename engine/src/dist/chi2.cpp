/// @file
/// The chi² distribution over Boost.Math's, every edge answered before Boost
/// is called (docs/specs/native-engine-phase-3b.md §4.2).
#include "dist/policy.hpp" // first: the policy before any distribution

#include "dist/checks.hpp"
#include "dist/dist.hpp"
#include "dist/edges.hpp"

#include <boost/math/distributions/chi_squared.hpp>
#include <boost/math/distributions/complement.hpp>

#include <cmath>
#include <limits>
#include <optional>
#include <string_view>

namespace sq::dist {

namespace {

/// The SQL refusal's reason and fix of chi²'s degrees of freedom.
constexpr auto df_why = "a chi² distribution's degrees of freedom are a positive finite number: "
                        "at 0 or below it has no density, and infinite ones spread it to nothing";
constexpr auto df_fix = "pass degrees of freedom above 0 and finite: a count of categories or "
                        "constraints that comes to 0 or less leaves no test to make, and its "
                        "rows can be left out (WHERE df > 0)";

/// The chi² density's limit at 0 with 2 degrees of freedom: e^0 / 2.
constexpr double limit_at_zero = 0.5;

/// Chi², with sqlearn's policy.
using ChiSquared = boost::math::chi_squared_distribution<double, Policy>;

/// Answer `kind` inside the edges: x finite and above 0, p inside (0, 1).
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The answer.
double inside(Kind kind, double x, double df) {
    const ChiSquared dist(df);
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

double chi2(Kind kind, double x, double df) {
    if (std::isnan(x) || std::isnan(df)) {
        return std::numeric_limits<double>::quiet_NaN();
    }
    require_positive(Family::chi2, kind, "df", df, df_why, df_fix);
    require_probability(Family::chi2, kind, x);
    if (const auto answer = half_line_edge(kind, x, df, limit_at_zero)) {
        return *answer;
    }
    return checked(Family::chi2, kind, inside(kind, x, df), 0, {x, df});
}

} // namespace sq::dist
