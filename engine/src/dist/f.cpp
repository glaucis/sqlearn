/// @file
/// Fisher's F distribution over Boost.Math's, every edge answered before
/// Boost is called (docs/specs/native-engine-phase-3b.md §4.2).
#include "dist/policy.hpp" // first: the policy before any distribution

#include "dist/checks.hpp"
#include "dist/dist.hpp"
#include "dist/edges.hpp"

#include <boost/math/distributions/complement.hpp>
#include <boost/math/distributions/fisher_f.hpp>
#include <boost/math/special_functions/beta.hpp>    // IWYU pragma: keep (lbeta, ibeta_power_terms)
#include <boost/math/special_functions/lanczos.hpp> // IWYU pragma: keep (lanczos)

#include <cmath>
#include <limits>
#include <optional>
#include <string_view>

namespace sq::dist {

namespace {

/// The SQL refusals' reasons and fixes of F's degrees of freedom.
constexpr auto dfn_why = "an F distribution's numerator degrees of freedom are a positive finite "
                         "number: at 0 or below it has no density, and infinite ones spread it "
                         "to nothing";
constexpr auto dfd_why = "an F distribution's denominator degrees of freedom are a positive "
                         "finite number: at 0 or below it has no density, and infinite ones "
                         "spread it to nothing";
constexpr auto df_fix = "pass degrees of freedom above 0 and finite: in an F test, dfn is the "
                        "number of groups less 1 and dfd the number of rows less the number of "
                        "groups, so each needs more groups or more rows; leave out the rows of "
                        "a test that has none (WHERE dfn > 0 AND dfd > 0)";

/// The F density's limit at 0 with 2 numerator degrees of freedom.
constexpr double limit_at_zero = 1;

/// Fisher's F, with sqlearn's policy.
using FisherF = boost::math::fisher_f_distribution<double, Policy>;

/// Return a · b / c without an intermediate overflow or underflow: past the
/// doubles the answer itself is ∞ or 0, honest.
/// @param a A positive finite number.
/// @param b Another.
/// @param c A third.
/// @return a · b / c.
double product_ratio(double a, double b, double c) {
    int ea = 0;
    int eb = 0;
    int ec = 0;
    const double ma = std::frexp(a, &ea);
    const double mb = std::frexp(b, &eb);
    const double mc = std::frexp(c, &ec);
    return std::ldexp(ma * mb / mc, ea + eb - ec);
}

/// Return the log of F's density at x where z or y (density()'s) is below
/// the normal doubles, which the power terms would take to 0 or lose
/// digits of: each log from log ρ = log dfn + log x − log dfd, which never
/// overflows, and log B by Boost's lbeta. Its terms are modest there (a
/// tiny z or y leaves no huge term to cancel), so the log is good to a few
/// ULPs of its own size, and the density, its exponential, to that size
/// times as many (some hundred ULPs at a log of 355).
/// @param x The value, finite and above 0.
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The log of the density.
double log_density_far(double x, double dfn, double dfd) {
    const double log_rho = std::log(dfn) + std::log(x) - std::log(dfd);
    // log(1 + ρ), from whichever of ρ and 1 / ρ is at most 1.
    const double log_one_plus_rho =
        log_rho <= 0 ? std::log1p(std::exp(log_rho)) : log_rho + std::log1p(std::exp(-log_rho));
    const double log_z = log_rho - log_one_plus_rho;
    const double log_y = -log_one_plus_rho;
    return ((dfn / 2) * log_z) + ((dfd / 2) * log_y) -
           boost::math::lbeta(dfn / 2, dfd / 2, Policy()) - std::log(x);
}

/// Return F's density at x, by Boost's power terms of the incomplete beta
/// function rather than Boost's F density, which overflows inside
/// ((dfd + dfn x)², the derivative's 1 / (z (1 − z))) and answers NaN or ∞
/// for finite arguments: with ρ = dfn x / dfd, z = ρ / (1 + ρ) and
/// y = 1 − z = 1 / (1 + ρ), each to full precision, the density is
/// z^(dfn/2) y^(dfd/2) / (B(dfn/2, dfd/2) x), the terms Boost combines in
/// one pass, the 1 / x folded in as their prefix; by its log where z or y
/// is below the normal doubles.
/// @param x The value, finite and above 0.
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The density.
double density(double x, double dfn, double dfd) {
    const double rho = product_ratio(dfn, x, dfd);
    const double y = 1 / (1 + rho);
    const double z = rho <= 1 ? rho * y : 1 / (1 + (1 / rho));
    if (z < std::numeric_limits<double>::min() || y < std::numeric_limits<double>::min()) {
        return std::exp(log_density_far(x, dfn, dfd));
    }
    using Lanczos = boost::math::lanczos::lanczos<double, Policy>::type;
    const double prefix = 1 / x;
    if (std::isinf(prefix)) { // x below 1 / the largest double
        return boost::math::detail::ibeta_power_terms(dfn / 2, dfd / 2, z, y, Lanczos(), true,
                                                      Policy()) /
               x;
    }
    return boost::math::detail::ibeta_power_terms(dfn / 2, dfd / 2, z, y, Lanczos(), true, Policy(),
                                                  prefix);
}

/// Answer `kind` inside the edges: x finite and above 0, p inside (0, 1).
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The answer.
double inside(Kind kind, double x, double dfn, double dfd) {
    const FisherF dist(dfn, dfd);
    switch (kind) {
    case Kind::pdf:
        return density(x, dfn, dfd);
    case Kind::logpdf:
        return std::log(density(x, dfn, dfd));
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

double f(Kind kind, double x, double dfn, double dfd) {
    if (std::isnan(x) || std::isnan(dfn) || std::isnan(dfd)) {
        return std::numeric_limits<double>::quiet_NaN();
    }
    require_positive(Family::f, kind, "dfn", dfn, dfn_why, df_fix);
    require_positive(Family::f, kind, "dfd", dfd, dfd_why, df_fix);
    require_probability(Family::f, kind, x);
    if (const auto answer = half_line_edge(kind, x, dfn, limit_at_zero)) {
        return *answer;
    }
    return checked(Family::f, kind, inside(kind, x, dfn, dfd), 0, {x, dfn, dfd});
}

} // namespace sq::dist
