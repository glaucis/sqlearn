/// @file
/// The chi² distribution's float32 kernel
/// (docs/specs/native-engine-phase-3b.md §4.1): Boost.Math's chi_squared in
/// double at FloatPolicy's 36 bits (kernel.hpp), with sqlearn's own log
/// density and log tails; the edges, the refusals, degrees of freedom
/// outside [smallest_df, largest_df], a log density near 0 or cancelling,
/// a tail near the doubles' underflow and an error Boost reports go to the
/// float64 function.
///
/// - pdf, cdf, sf, ppf and isf: Boost's, in double (its incomplete gamma,
///   its derivative and its inverse).
/// - logpdf: (a − 1) log x − x/2 − a log 2 − log Γ(a), a = ν/2, Boost's
///   log Γ, where its terms do not cancel past 1e4 times; else the log of
///   Boost's density (kernel.hpp's log_of_density).
/// - logcdf and logsf: kernel.hpp's log_of_tail of Boost's two tails, the
///   one on x's side of Wilson and Hilferty's median computed first, mostly
///   alone.
///
/// Measured on macOS arm64 (part 2's Task 9): within 0 float ULPs of
/// mpmath's value at the 380 forward and 152 inverse float points, 54 and 19 handed on (ν = 1e10)
/// plus 46 to 76 far log tails; within 1 float ULP of mpmath's at 5,250 (799 of them past mpmath's
/// reach at ν near 1e7) off-grid groups (every kind, dense in the tails and at each switch above);
/// within 1 float ULP of the float64 function rounded to float over 40,000 random calls a kind and
/// test_f32.cpp's sweeps. Its cost, a timing smoke check of single calls under load, not a
/// benchmark: pdf 210 ns against 3,600, cdf 1,900 against 4,300, ppf 3,700 against 13,400; logcdf
/// about even (4,300 against 3,500 over random x, which reaches far tails the kernel hands on;
/// 1,040 against 2,190 on the grid) (the float64 function's).
#include "dist/dist.hpp"
#include "dist/f32/kernel.hpp" // first of Boost: its policy (dist/policy.hpp)

#include <boost/math/distributions/chi_squared.hpp>
#include <boost/math/distributions/complement.hpp>
#include <boost/math/special_functions/gamma.hpp> // IWYU pragma: keep (lgamma)

#include <cmath>
#include <cstdlib>
#include <numbers>
#include <optional>

namespace sq::dist::f32 {

namespace {

/// The degrees of freedom the kernel answers itself; outside, the float64
/// function answers.
constexpr double smallest_df = 1e-3;
constexpr double largest_df = 1e7;

/// Return the log density from its terms, or nothing where they cancel.
/// @param x The value, above 0 and finite.
/// @param df The degrees of freedom.
/// @return The log, or nothing.
std::optional<double> log_density(double x, double df) {
    const double a = df / 2;
    const double power = (a - 1) * std::log(x);
    const double half_x = x / 2;
    const double scale = a * std::numbers::ln2;
    const double log_gamma = boost::math::lgamma(a, FloatPolicy());
    return without_cancellation(power - half_x - scale - log_gamma,
                                std::abs(power) + half_x + scale + std::abs(log_gamma));
}

/// Return a guess of chi²'s median, which side of it says which tail is
/// the smaller: Wilson and Hilferty's ν(1 − 2/(9ν))³, 0 where ν is below
/// 2/9 (the median is then far below 1). A wrong side near the median costs
/// one more tail, not accuracy.
/// @param df The degrees of freedom.
/// @return The guess.
double median_guess(double df) {
    constexpr double two_ninths = 2.0 / 9.0;
    const double c = 1 - (two_ninths / df);
    return c > 0 ? df * c * c * c : 0;
}

/// Return whether the smaller tail at x is far past the doubles' normal
/// range, by its leading term's size, the log density plus log x
/// (kernel.hpp's hopeless_log): no Boost call is spent on a tail the
/// float64 function answers. Near the median, where the log density's
/// terms may cancel, the tail is not far.
/// @param x The value, above 0 and finite.
/// @param df The degrees of freedom.
/// @return Whether it is.
bool far(double x, double df) {
    const auto log_density_at = log_density(x, df);
    return log_density_at && *log_density_at + std::log(x) < hopeless_log;
}

/// Answer `kind` at v inside the support and df inside the kernel's range.
/// @param kind What it gives.
/// @param v The value, above 0 and finite, or the probability, inside (0, 1).
/// @param df The degrees of freedom.
/// @return The answer, or nothing where the float64 function answers.
std::optional<double> inside(Kind kind, double v, double df) {
    const boost::math::chi_squared_distribution<double, FloatPolicy> d(df);
    const auto lower = [&] { return boost::math::cdf(d, v); };
    const auto upper = [&] { return boost::math::cdf(boost::math::complement(d, v)); };
    switch (kind) {
    case Kind::pdf:
        return boost::math::pdf(d, v);
    case Kind::logpdf:
        if (const auto answer = log_density(v, df)) {
            return answer;
        }
        return log_of_density(boost::math::pdf(d, v));
    case Kind::cdf:
        return lower();
    case Kind::sf:
        return upper();
    case Kind::logcdf:
    case Kind::logsf: {
        const bool lower_small = v < median_guess(df);
        if (lower_small == (kind == Kind::logcdf) && far(v, df)) {
            return std::nullopt;
        }
        return kind == Kind::logcdf ? log_of_tail(lower_small, lower, upper)
                                    : log_of_tail(!lower_small, upper, lower);
    }
    case Kind::ppf:
        return finite(boost::math::quantile(d, v));
    case Kind::isf:
        return finite(boost::math::quantile(boost::math::complement(d, v)));
    }
    return std::nullopt;
}

} // namespace

float chi2(Kind kind, float x, double df) {
    const auto v = static_cast<double>(x);
    const auto float64 = [&] { return dist::chi2(kind, v, df); };
    const bool inverse = kind == Kind::ppf || kind == Kind::isf;
    if (!(df >= smallest_df && df <= largest_df &&
          (inverse ? (v > 0 && v < 1) : (v > 0 && std::isfinite(v))))) {
        return static_cast<float>(float64());
    }
    return answered([&] { return inside(kind, v, df); }, float64);
}

} // namespace sq::dist::f32
