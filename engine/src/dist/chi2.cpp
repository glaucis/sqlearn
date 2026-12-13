/// @file
/// The chi² distribution over Boost.Math's, every edge answered before Boost
/// is called; logcdf the log of the lower tail, finite past the tail's
/// underflow (docs/specs/native-engine-phase-3b.md §4.2).
#include "dist/policy.hpp" // first: the policy before any distribution

#include "dist/checks.hpp"
#include "dist/dist.hpp"
#include "dist/edges.hpp"

#include <boost/math/distributions/chi_squared.hpp>
#include <boost/math/distributions/complement.hpp>
#include <boost/math/distributions/gamma.hpp>
#include <boost/math/special_functions/gamma.hpp> // IWYU pragma: keep (lower_gamma_series, log_regularised_gamma_prefix)
#include <boost/math/special_functions/lanczos.hpp> // IWYU pragma: keep (lanczos)

#include <cmath>
#include <cstdlib>
#include <limits>
#include <numbers>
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

/// Return the log of chi²'s density at x: the log of Boost's density where
/// that is a normal double, else Boost's own log density of the gamma
/// distribution chi² is (shape df / 2, scale 2), finite where the density
/// underflows. Boost's formula sums terms that cancel when df is huge, so
/// it is taken only there, where the log is beyond −708 and that error
/// small beside it.
/// @param x The value, finite and above 0.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The log of the density.
double logpdf(double x, double df) {
    const double value = boost::math::pdf(ChiSquared(df), x);
    if (value >= std::numeric_limits<double>::min() && std::isfinite(value)) {
        return std::log(value);
    }
    return boost::math::logpdf(boost::math::gamma_distribution<double, Policy>(df / 2, 2), x);
}

/// The shape a = df / 2 above which the log of the lower tail is taken in
/// parts (log_lower_tail) even where the tail is a normal double: Boost's
/// lower tail there carries an error of about a ε, its log in parts none of
/// it (Boost's lgamma_p switches at the same shape). Measured against mpmath
/// for df from 1e3 to 1e7 below the mean: 65 ULPs at most in parts, 60085
/// for the log of the tail.
constexpr double large_shape = 1000;

/// Return the log of chi²'s lower tail at x: log1p of the upper tail where
/// the lower is above 1/2, so a log near 0 keeps its digits; the log of the
/// lower tail where that is a normal double and the shape a = df / 2 at most
/// large_shape; elsewhere, where the tail underflows or a is large, its log
/// in parts, never the log of an underflowed tail. With z = x / 2, the tail
/// is P(a, z) = z^a e^(−z) S / Γ(a + 1), S = Σ z^n / ((a + 1) ⋯ (a + n))
/// (Boost's lower_gamma_series, quick where the lower tail is below 1/2, z
/// then below a): a (log x − log 2) − z − log Γ(a + 1) + log S where its
/// terms do not cancel, log z from log x (z itself is 0 for x the smallest
/// double); where they do (z large, a log z near log Γ(a + 1)), Boost's log
/// of z^a e^(−z) / Γ(a) (log_regularised_gamma_prefix, its terms kept from
/// cancelling) − log a + log S. With a huge and z within some 1e-5 of a,
/// below it, the series does not converge in Boost's million terms: its
/// evaluation error is reported, never an answer.
/// @param x The value, finite and above 0.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The log of the lower tail.
double log_lower_tail(double x, double df) {
    constexpr double half = 0.5;
    const ChiSquared dist(df);
    const double lower = boost::math::cdf(dist, x);
    const double a = df / 2;
    const double z = x / 2;
    // At z ≥ a the lower tail is above 1/2 (the median lies below the mean
    // a), whatever Boost's rounding of it with a huge a.
    if (lower > half || z >= a) {
        return std::log1p(-boost::math::cdf(boost::math::complement(dist, x)));
    }
    if (lower >= std::numeric_limits<double>::min() && a <= large_shape) {
        return std::log(lower);
    }
    const double log_series = std::log(boost::math::detail::lower_gamma_series(a, z, Policy()));
    // The direct form, its log z from log x, while its terms do not cancel
    // (their sum's magnitude at most twice the answer's); else the prefix's
    // log in Boost's form, which keeps them from cancelling.
    const double log_z = std::log(x) - std::numbers::ln2;
    const double log_gamma = boost::math::lgamma(a + 1, Policy());
    const double direct = (a * log_z) - z - log_gamma + log_series;
    if (std::abs(a * log_z) + z + std::abs(log_gamma) <= 2 * std::abs(direct)) {
        return direct;
    }
    using Lanczos = boost::math::lanczos::lanczos<double, Policy>::type;
    return boost::math::detail::log_regularised_gamma_prefix(a, z, Policy(), Lanczos()) -
           std::log(a) + log_series;
}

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
        return logpdf(x, df);
    case Kind::cdf:
        return boost::math::cdf(dist, x);
    case Kind::logcdf:
        return log_lower_tail(x, df);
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
