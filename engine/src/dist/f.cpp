/// @file
/// Fisher's F distribution over Boost.Math's, every edge answered before
/// Boost is called; logcdf the log of the lower tail, finite past the tail's
/// underflow (docs/specs/native-engine-phase-3b.md §4.2).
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

/// Return a / (b · c) without an intermediate overflow or underflow: past
/// the doubles the answer itself is ∞ or 0, honest.
/// @param a A positive finite number.
/// @param b Another.
/// @param c A third.
/// @return a / (b · c).
double divided_by_product(double a, double b, double c) {
    int ea = 0;
    int eb = 0;
    int ec = 0;
    const double ma = std::frexp(a, &ea);
    const double mb = std::frexp(b, &eb);
    const double mc = std::frexp(c, &ec);
    return std::ldexp(ma / (mb * mc), ea - eb - ec);
}

/// Return the log of F's density at x, by its formula in logs:
/// (dfn/2) log z + (dfd/2) log y − log B(dfn/2, dfd/2) − log x, each log
/// from log ρ = log dfn + log x − log dfd, which never overflows, and log B
/// by Boost's lbeta. log z and log y come without a subtraction that
/// cancels: the smaller of ρ and 1 / ρ, computed directly, enters through
/// log1p, so a log of z or y near 0 keeps its digits even when dfn / 2 or
/// dfd / 2 multiplies it by 1e308. With huge degrees of freedom its terms cancel, and it is good to
/// ε times the largest of them, so it is taken only where density() cannot
/// be: z or y 0, the power terms not finite, or the density itself below
/// the normal doubles (logpdf).
/// @param x The value, finite and above 0.
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The log of the density.
double log_density(double x, double dfn, double dfd) {
    const double log_rho = std::log(dfn) + std::log(x) - std::log(dfd);
    // The smaller of ρ and 1 / ρ, as a double (s): its log1p is exact to ε
    // where a log1p of e^(±log ρ) would carry log ρ's rounding, some 700ε,
    // into it; its own log from s while s is a normal double, else from log
    // ρ.
    const bool above_one = log_rho > 0;
    const double s = above_one ? divided_by_product(dfd, dfn, x) : product_ratio(dfn, x, dfd);
    const double log_s = s >= std::numeric_limits<double>::min() ? std::log(s)
                         : above_one                             ? -log_rho
                                                                 : log_rho;
    const double log_one_plus_s = std::log1p(s);
    // ρ ≤ 1: z = s / (1 + s), y = 1 / (1 + s); ρ > 1: z = 1 / (1 + s),
    // y = s / (1 + s).
    const double log_z = above_one ? -log_one_plus_s : log_s - log_one_plus_s;
    const double log_y = above_one ? log_s - log_one_plus_s : -log_one_plus_s;
    return ((dfn / 2) * log_z) + ((dfd / 2) * log_y) -
           boost::math::lbeta(dfn / 2, dfd / 2, Policy()) - std::log(x);
}

/// Return F's density at x, by Boost's power terms of the incomplete beta
/// function rather than Boost's F density, which overflows inside
/// ((dfd + dfn x)², the derivative's 1 / (z (1 − z))) and answers NaN or ∞
/// for finite arguments: with ρ = dfn x / dfd, z = ρ / (1 + ρ) and
/// y = 1 − z = 1 / (1 + ρ), each to full precision, the density is
/// z^(dfn/2) y^(dfd/2) / (B(dfn/2, dfd/2) x), the terms Boost combines in
/// one pass, the 1 / x folded in as their prefix. A subnormal z or y keeps
/// some 50 bits, and its power's error is that times its exponent, small
/// while the power is not itself 0. By its log (an exponential of a log of
/// size L loses some L ULPs) where z or y underflows to 0, or where the
/// power terms are not finite, which they
/// are only by failing inside (∞ at x = 1e-300 with both degrees of freedom
/// 1e300, where the density is e^(−3.4e302)): an answer past the largest
/// double is then the log's, honest.
/// @param x The value, finite and above 0.
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The density.
double density(double x, double dfn, double dfd) {
    const double rho = product_ratio(dfn, x, dfd);
    const double y = 1 / (1 + rho);
    const double z = rho <= 1 ? rho * y : 1 / (1 + (1 / rho));
    if (z == 0 || y == 0) {
        return std::exp(log_density(x, dfn, dfd));
    }
    using Lanczos = boost::math::lanczos::lanczos<double, Policy>::type;
    const double prefix = 1 / x;
    const double terms = std::isinf(prefix) // x below 1 / the largest double
                             ? boost::math::detail::ibeta_power_terms(dfn / 2, dfd / 2, z, y,
                                                                      Lanczos(), true, Policy()) /
                                   x
                             : boost::math::detail::ibeta_power_terms(
                                   dfn / 2, dfd / 2, z, y, Lanczos(), true, Policy(), prefix);
    if (!std::isfinite(terms)) {
        return std::exp(log_density(x, dfn, dfd));
    }
    return terms;
}

/// Return the log of F's density at x: the log of density() where that is
/// a finite normal double, its formula in logs where the density underflows
/// or overflows, so the log stays finite there.
/// @param x The value, finite and above 0.
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The log of the density.
double logpdf(double x, double dfn, double dfd) {
    const double value = density(x, dfn, dfd);
    if (value >= std::numeric_limits<double>::min() && std::isfinite(value)) {
        return std::log(value);
    }
    return log_density(x, dfn, dfd);
}

/// Below this x, F's lower quantile is sqlearn's (lower_far_inverse):
/// Boost's root finder stops near the smallest normal double and answers a
/// finite x where the answer lies below the doubles (ppf(1e-300, 0.5, 10)
/// gave 4.5e-307 for 2.9e-1200).
constexpr double near_zero = 1e-250;

/// The largest log of (1 + a + b) ρ at which F's lower tail is its leading
/// asymptote: the next terms are about that times it, below e^(−40) =
/// 4e-18, under half an ULP.
constexpr double asymptote_log = -40;

/// Return the x whose lower tail under F(dfn, dfd) is r, where that x is
/// below near_zero and the tail its leading asymptote: with a = dfn / 2,
/// b = dfd / 2 and ρ = dfn x / dfd, the tail I_z(a, b), z = ρ / (1 + ρ), is
/// ρ^a / (a B(a, b)) to within (1 + a + b) ρ of itself, so
/// ρ = (r a B(a, b))^(1/a) and x = ρ dfd / dfn: by pow while that is a
/// normal double (its error an ULP, r's and B's divided by a), else by its
/// log; 0 below the doubles, honest. Nothing where the x is nearer, Boost's.
/// @param r The lower tail's probability, inside (0, 1/2).
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The x, or nothing.
std::optional<double> lower_far_inverse(double r, double dfn, double dfd) {
    const double a = dfn / 2;
    const double b = dfd / 2;
    const double log_scale = std::log(a) + boost::math::lbeta(a, b, Policy());
    const double log_rho = (std::log(r) + log_scale) / a;
    const double log_x = log_rho + std::log(dfd) - std::log(dfn);
    if (log_x >= std::log(near_zero) || log_rho + std::log1p(a + b) >= asymptote_log) {
        return std::nullopt;
    }
    const double scale = a * boost::math::beta(a, b, Policy());
    if (std::isfinite(scale) && scale >= std::numeric_limits<double>::min()) {
        const double x = power_of_product(r, scale, 1, a) * (dfd / dfn);
        if (x >= std::numeric_limits<double>::min()) {
            return x;
        }
    }
    return std::exp(log_x);
}

/// Return F's ppf or isf where its answer lies past the doubles' reach of
/// Boost's root finder: the lower tail's x below near_zero
/// (lower_far_inverse), and the upper tail's x above 1 / near_zero, by
/// F(dfn, dfd)'s upper tail at x being F(dfd, dfn)'s lower tail at 1 / x
/// (∞ where 1 / x passes the largest double). The tail's probability is p,
/// or 1 − p, exact, for p above 1/2. Nothing elsewhere, Boost's.
/// @param kind ppf or isf.
/// @param p The probability, inside (0, 1).
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The answer, or nothing.
std::optional<double> far_inverse(Kind kind, double p, double dfn, double dfd) {
    constexpr double half = 0.5;
    if (p == half) {
        return std::nullopt;
    }
    const double r = p < half ? p : 1 - p;
    // ppf below 1/2 and isf above it are in the lower tail.
    if ((kind == Kind::ppf) == (p < half)) {
        return lower_far_inverse(r, dfn, dfd);
    }
    if (const auto reciprocal = lower_far_inverse(r, dfd, dfn)) {
        return 1 / *reciprocal;
    }
    return std::nullopt;
}

/// Return the log of F's lower tail at x: log1p of the upper tail where the
/// lower is above 1/2, so a log near 0 keeps its digits; the log of the
/// lower tail where that is a normal double; and where it underflows, Boost's
/// own log of it (boost::math::logcdf, its libeta: the log of the incomplete
/// beta's power terms less the log of its continued fraction), never the log
/// of an underflowed tail.
/// @param x The value, finite and above 0.
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The log of the lower tail.
double log_lower_tail(double x, double dfn, double dfd) {
    constexpr double half = 0.5;
    const FisherF dist(dfn, dfd);
    const double lower = boost::math::cdf(dist, x);
    if (lower > half) {
        return std::log1p(-boost::math::cdf(boost::math::complement(dist, x)));
    }
    if (lower >= std::numeric_limits<double>::min()) {
        return std::log(lower);
    }
    return boost::math::logcdf(dist, x);
}

/// Answer `kind` inside the edges: x finite and above 0, p inside (0, 1).
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The answer.
double inside(Kind kind, double x, double dfn, double dfd) {
    if (is_inverse(kind)) {
        if (const auto answer = far_inverse(kind, x, dfn, dfd)) {
            return *answer;
        }
    }
    const FisherF dist(dfn, dfd);
    switch (kind) {
    case Kind::pdf:
        return density(x, dfn, dfd);
    case Kind::logpdf:
        return logpdf(x, dfn, dfd);
    case Kind::cdf:
        return boost::math::cdf(dist, x);
    case Kind::logcdf:
        return log_lower_tail(x, dfn, dfd);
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
