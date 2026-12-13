/// @file
/// Student's t distribution over Boost.Math's, every edge answered before
/// Boost is called; logcdf the log of the lower tail, finite past the tail's
/// underflow (docs/specs/native-engine-phase-3b.md §4.2).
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

/// From this |x| on, Boost's double path squares x (x² overflows past
/// 1.34e154), and t's tails and density are sqlearn's (far_tail).
constexpr double far_x = 1e150;

/// The largest log of (df + 1) / q², q = |x| / √df, at which t's far tail
/// is its leading asymptote: the next term is about (df + 1) / q² of it,
/// below e^(−40) = 4e-18, under half an ULP.
constexpr double asymptote_log = -40;

/// Return whether, with log q = `log_q`, t's tails and density are their
/// leading asymptotes to within half an ULP.
/// @param log_q The log of |x| / √df.
/// @param df The degrees of freedom, above 0 and finite.
/// @return Whether they are.
bool is_asymptotic(double log_q, double df) {
    return std::log1p(df) - (2 * log_q) < asymptote_log;
}

/// Return |q|^(−power) / divisor, q = |x| / √df: by pow while q is a finite
/// double and the answer a normal double (pow's error about an ULP, q's
/// rounding times `power`), else by its log, so no intermediate overflows
/// or underflows; an answer past the doubles is 0, honest.
/// @param x The value, finite.
/// @param df The degrees of freedom, above 0 and finite.
/// @param power The power of 1 / q.
/// @param divisor The divisor, positive and finite.
/// @return The value.
double inverse_power(double x, double df, double power, double divisor) {
    const double q = std::abs(x) / std::sqrt(df);
    if (std::isfinite(q)) {
        const double value = std::pow(q, -power) / divisor;
        if (value >= std::numeric_limits<double>::min()) {
            return value;
        }
    }
    const double log_q = std::log(std::abs(x)) - (std::log(df) / 2);
    return std::exp((-power * log_q) - std::log(divisor));
}

/// Answer t's pdf, cdf, sf or logsf past |x| = far_x, where Boost's double
/// path squares x. Where the tail is its leading asymptote (is_asymptotic),
/// with w = df / (df + x²) ≈ 1 / q²: the tail
/// I_w(df/2, 1/2) / 2 ≈ q^(−df) / (df B(df/2, 1/2)), the density
/// q^(−(df + 1)) / (√df B(df/2, 1/2)). Elsewhere (df above about 1e282)
/// the tail is Boost's incomplete beta at w = v / (1 + v), v = df / x²
/// computed as (√df / |x|)², and the density the exponential of its log.
/// @param kind pdf, cdf, sf or logsf.
/// @param x The value, |x| at least far_x and finite.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The answer.
double far_tail(Kind kind, double x, double df) {
    constexpr double half = 0.5;
    const double log_q = std::log(std::abs(x)) - (std::log(df) / 2);
    const double beta = boost::math::beta(df / 2, half, Policy());
    double tail = 0;
    if (is_asymptotic(log_q, df)) {
        if (kind == Kind::pdf) {
            return inverse_power(x, df, df + 1, std::sqrt(df) * beta);
        }
        tail = inverse_power(x, df, df, df * beta);
    } else {
        if (kind == Kind::pdf) {
            return std::exp(logpdf(x, df));
        }
        const double root = std::sqrt(df) / std::abs(x);
        const double v = root * root;
        tail = boost::math::ibeta(df / 2, half, v / (1 + v), Policy()) / 2;
    }
    // tail is below 1/2: the far side's 1 − tail keeps its digits.
    const bool upper = (kind == Kind::cdf) == (x < 0);
    const double answer = upper ? tail : 1 - tail;
    return kind == Kind::logsf ? std::log(answer) : answer;
}

/// Return t's ppf or isf where the answer lies past |x| = far_x and the
/// tail is its leading asymptote (far_tail): with the tail's probability
/// r (p, or 1 − p, exact, for p above 1/2), |x| = √df · (r df B(df/2,
/// 1/2))^(−1/df), ±∞ past the largest double; nothing where the answer is
/// nearer, Boost's.
/// @param kind ppf or isf.
/// @param p The probability, inside (0, 1).
/// @param df The degrees of freedom, above 0 and finite.
/// @return The answer, or nothing.
std::optional<double> far_inverse(Kind kind, double p, double df) {
    constexpr double half = 0.5;
    if (p == half) {
        return std::nullopt;
    }
    const double r = p < half ? p : 1 - p;
    const double divisor = df * boost::math::beta(df / 2, half, Policy());
    const double log_q = -(std::log(r) + std::log(divisor)) / df;
    const double log_x = log_q + (std::log(df) / 2);
    if (log_x < std::log(far_x) || !is_asymptotic(log_q, df)) {
        return std::nullopt;
    }
    const double x = std::sqrt(df) * power_of_product(r, divisor, -1, df);
    // ppf below 1/2 and isf above it are in the lower tail.
    const bool lower = (kind == Kind::ppf) == (p < half);
    return lower ? -x : x;
}

/// Return t's lower tail (cdf) or upper tail (sf) at x: sqlearn's own past
/// |x| = far_x (far_tail), Boost's nearer.
/// @param kind cdf or sf.
/// @param x The value, finite.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The tail.
double tail(Kind kind, double x, double df) {
    if (std::abs(x) >= far_x) {
        return far_tail(kind, x, df);
    }
    const StudentsT dist(df);
    return kind == Kind::cdf ? boost::math::cdf(dist, x)
                             : boost::math::cdf(boost::math::complement(dist, x));
}

/// Return the log of t's lower tail at x: log1p of the upper tail where the
/// lower is above 1/2, so a log near 0 keeps its digits; the log of the
/// lower tail where that is a normal double; and where it underflows, Boost's
/// own log of it (boost::math::logcdf), from the incomplete beta's logs (the
/// log of its power terms less the log of its continued fraction), x² never
/// formed past its overflow, never the log of an underflowed tail. Boost's
/// log is not taken where the tail is a normal double: it uses another form
/// of the incomplete beta there, a few ULPs further from the exact value
/// (9 ULPs at x = −3.5, df = 0.27, against 3 for the log of the tail).
/// @param x The value, finite.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The log of the lower tail.
double log_lower_tail(double x, double df) {
    constexpr double half = 0.5;
    const double lower = tail(Kind::cdf, x, df);
    if (lower > half) {
        return std::log1p(-tail(Kind::sf, x, df));
    }
    if (lower >= std::numeric_limits<double>::min()) {
        return std::log(lower);
    }
    return boost::math::logcdf(StudentsT(df), x);
}

/// Answer `kind` inside the edges: x finite, p inside (0, 1).
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The answer.
double inside(Kind kind, double x, double df) {
    if (is_inverse(kind)) {
        if (const auto answer = far_inverse(kind, x, df)) {
            return *answer;
        }
    } else if (kind == Kind::logcdf) {
        return log_lower_tail(x, df);
    } else if (kind != Kind::logpdf && std::abs(x) >= far_x) {
        return far_tail(kind, x, df);
    }
    const StudentsT dist(df);
    switch (kind) {
    case Kind::pdf:
        return boost::math::pdf(dist, x);
    case Kind::logpdf:
        return logpdf(x, df);
    case Kind::cdf:
        return boost::math::cdf(dist, x);
    case Kind::logcdf:
        break; // log_lower_tail()'s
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
