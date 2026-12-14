/// @file
/// Fisher's F distribution's float32 kernel
/// (docs/specs/native-engine-phase-3b.md §4.1): Boost.Math's fisher_f in
/// double at FloatPolicy's 36 bits (kernel.hpp), with sqlearn's own log
/// density, log tails and large quantiles; the edges, the refusals, degrees
/// of freedom outside [smallest_df, largest_df], a log density near 0 or
/// cancelling, a tail near the doubles' underflow and an error Boost
/// reports go to the float64 function.
///
/// - pdf, cdf and sf: Boost's, in double (its incomplete beta and its
///   derivative).
/// - logpdf: (a − 1) log x + a log(d₁/d₂) − log B(a, b) − (a + b)
///   log1p(d₁x/d₂), a = d₁/2, b = d₂/2, log B by Boost's three log Γ, where
///   its terms do not cancel past 1e4 times; else the log of Boost's density
///   (kernel.hpp's log_of_density).
/// - logcdf and logsf: kernel.hpp's log_of_tail of Boost's two tails, the
///   one on x's side of a guessed median computed first, mostly alone.
/// - ppf and isf: Boost's quantile where it is at most 1; above, 1 over the
///   other quantile of F with the degrees of freedom swapped (quantile()).
///
/// Measured on macOS arm64 (part 2's Task 9): within 0 float ULPs of
/// mpmath's value at the 1,085 forward and 665 inverse float points, 341 and 209 handed on (a ν of
/// 1e10) plus 26 to 55 far log tails; within 1 float ULP of mpmath's at 5,400 off-grid groups
/// (every kind, dense in the tails and at each switch above); within 1 float ULP of the float64
/// function rounded to float over 40,000 random calls a kind and test_f32.cpp's sweeps. Its cost, a
/// timing smoke check of single calls under load, not a benchmark: pdf 360 ns against 7,900, cdf
/// 1,000 against 9,000, ppf 8,100 against 74,600 (the float64 function's).
#include "dist/dist.hpp"
#include "dist/f32/kernel.hpp" // first of Boost: its policy (dist/policy.hpp)

#include <boost/math/distributions/complement.hpp>
#include <boost/math/distributions/fisher_f.hpp>
#include <boost/math/special_functions/gamma.hpp> // IWYU pragma: keep (lgamma)

#include <cmath>
#include <cstdlib>
#include <optional>

namespace sq::dist::f32 {

namespace {

/// The degrees of freedom the kernel answers itself; outside, the float64
/// function answers.
constexpr double smallest_df = 1e-3;
constexpr double largest_df = 1e7;

/// F at a numerator's and a denominator's degrees of freedom, in Boost.
using Fisher = boost::math::fisher_f_distribution<double, FloatPolicy>;

/// Return the log density from its terms, or nothing where they cancel.
/// @param x The value, above 0 and finite.
/// @param dfn The numerator's degrees of freedom.
/// @param dfd The denominator's degrees of freedom.
/// @return The log, or nothing.
std::optional<double> log_density(double x, double dfn, double dfd) {
    const double a = dfn / 2;
    const double b = dfd / 2;
    const double power = (a - 1) * std::log(x);
    const double ratio = a * std::log(dfn / dfd);
    const double gamma_a = boost::math::lgamma(a, FloatPolicy());
    const double gamma_b = boost::math::lgamma(b, FloatPolicy());
    const double gamma_ab = boost::math::lgamma(a + b, FloatPolicy());
    const double spread = (a + b) * std::log1p(dfn * x / dfd);
    return without_cancellation(power + ratio - (gamma_a + gamma_b - gamma_ab) - spread,
                                std::abs(power) + std::abs(ratio) + std::abs(gamma_a) +
                                    std::abs(gamma_b) + std::abs(gamma_ab) + spread);
}

/// Return Boost's quantile, ppf's or isf's (upper). Where it is above 1,
/// Boost forms it as d₂x/(d₁y) from its incomplete beta's inverse x and
/// y = 1 − x, y losing its digits as x nears 1 (at both degrees of freedom
/// 2, isf(1e-16) was 7% off): there it is 1 over the other quantile of F
/// with the degrees of freedom swapped (X ~ F(d₁, d₂) is 1/Y, Y ~ F(d₂,
/// d₁)), which is below 1, its x small and its y near 1.
/// @param upper Whether isf's.
/// @param p The probability, inside (0, 1).
/// @param dfn The numerator's degrees of freedom.
/// @param dfd The denominator's degrees of freedom.
/// @return The quantile.
double quantile(bool upper, double p, double dfn, double dfd) {
    const Fisher d(dfn, dfd);
    const double direct =
        upper ? boost::math::quantile(boost::math::complement(d, p)) : boost::math::quantile(d, p);
    if (!(direct > 1)) {
        return direct;
    }
    const Fisher swapped(dfd, dfn);
    const double other = upper ? boost::math::quantile(swapped, p)
                               : boost::math::quantile(boost::math::complement(swapped, p));
    return 1 / other;
}

/// Return a guess of F's median, which side of it says which tail is the
/// smaller: the ratio of the two chi² medians by Wilson and Hilferty,
/// ((1 − 2/(9d₁)) / (1 − 2/(9d₂)))³, and 1 where a degree of freedom is
/// below 2/9. A wrong side near the median costs one more tail, not
/// accuracy.
/// @param dfn The numerator's degrees of freedom.
/// @param dfd The denominator's degrees of freedom.
/// @return The guess.
double median_guess(double dfn, double dfd) {
    constexpr double two_ninths = 2.0 / 9.0;
    const double n = 1 - (two_ninths / dfn);
    const double d = 1 - (two_ninths / dfd);
    if (!(n > 0 && d > 0)) {
        return 1;
    }
    const double r = n / d;
    return r * r * r;
}

/// Return whether the smaller tail at x is far past the doubles' normal
/// range, by its leading term's size, the log density plus log x
/// (kernel.hpp's hopeless_log): no Boost call is spent on a tail the
/// float64 function answers. Near the median, where the log density's
/// terms may cancel, the tail is not far.
/// @param x The value, above 0 and finite.
/// @param dfn The numerator's degrees of freedom.
/// @param dfd The denominator's degrees of freedom.
/// @return Whether it is.
bool far(double x, double dfn, double dfd) {
    const auto log_density_at = log_density(x, dfn, dfd);
    return log_density_at && *log_density_at + std::log(x) < hopeless_log;
}

/// Answer `kind` at v inside the support and the degrees of freedom inside
/// the kernel's range.
/// @param kind What it gives.
/// @param v The value, above 0 and finite, or the probability, inside (0, 1).
/// @param dfn The numerator's degrees of freedom.
/// @param dfd The denominator's degrees of freedom.
/// @return The answer, or nothing where the float64 function answers.
std::optional<double> inside(Kind kind, double v, double dfn, double dfd) {
    const Fisher d(dfn, dfd);
    const auto lower = [&] { return boost::math::cdf(d, v); };
    const auto upper = [&] { return boost::math::cdf(boost::math::complement(d, v)); };
    switch (kind) {
    case Kind::pdf:
        return boost::math::pdf(d, v);
    case Kind::logpdf:
        if (const auto answer = log_density(v, dfn, dfd)) {
            return answer;
        }
        return log_of_density(boost::math::pdf(d, v));
    case Kind::cdf:
        return lower();
    case Kind::sf:
        return upper();
    case Kind::logcdf:
    case Kind::logsf: {
        const bool lower_small = v < median_guess(dfn, dfd);
        if (lower_small == (kind == Kind::logcdf) && far(v, dfn, dfd)) {
            return std::nullopt;
        }
        return kind == Kind::logcdf ? log_of_tail(lower_small, lower, upper)
                                    : log_of_tail(!lower_small, upper, lower);
    }
    case Kind::ppf:
    case Kind::isf:
        return finite(quantile(kind == Kind::isf, v, dfn, dfd));
    }
    return std::nullopt;
}

} // namespace

float f(Kind kind, float x, double dfn, double dfd) {
    const auto v = static_cast<double>(x);
    const auto float64 = [&] { return dist::f(kind, v, dfn, dfd); };
    const bool inverse = kind == Kind::ppf || kind == Kind::isf;
    if (!(dfn >= smallest_df && dfn <= largest_df && dfd >= smallest_df && dfd <= largest_df &&
          (inverse ? (v > 0 && v < 1) : (v > 0 && std::isfinite(v))))) {
        return static_cast<float>(float64());
    }
    return answered([&] { return inside(kind, v, dfn, dfd); }, float64);
}

} // namespace sq::dist::f32
