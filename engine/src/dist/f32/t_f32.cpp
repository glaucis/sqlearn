/// @file
/// Student's t distribution's float32 kernel
/// (docs/specs/native-engine-phase-3b.md §4.1): Boost.Math's students_t in
/// double at FloatPolicy's 36 bits (kernel.hpp), with sqlearn's own log
/// density and log tails; the edges, the refusals, degrees of freedom
/// outside [smallest_df, largest_df], a tail near the doubles' underflow
/// and an error Boost reports go to the float64 function.
///
/// - pdf, cdf, sf, ppf and isf: Boost's, in double (its incomplete beta and
///   its inverse, within a few hundred double ULPs by its own tables against
///   a float's 2^29; the kernel hands on the degrees of freedom where Task 1
///   of part 2 measured Boost's error growing with them).
/// - logpdf: log f(0) − (ν + 1)/2 · log1p(x²/ν), f(0) Boost's density at 0;
///   both terms at most 0 (f(0) < 1/√(2π)), so nothing cancels, and t's log
///   density has no zero to lose digits at.
/// - logcdf and logsf: kernel.hpp's log_of_tail of Boost's two tails, the
///   one on x's side of 0 (the smaller) computed first, mostly alone.
///
/// Measured on macOS arm64 (part 2's Task 9): within 0 float ULPs of
/// mpmath's value at the 424 forward and 152 inverse float points, 53 and 19 handed on (ν = 1e10)
/// plus 20 far log tails; within 1 float ULP of mpmath's at 3,600 off-grid groups (every kind,
/// dense in the tails and at each switch above); within 1 float ULP of the float64 function rounded
/// to float over 40,000 random calls a kind and test_f32.cpp's sweeps. Its cost, a timing smoke
/// check of single calls under load, not a benchmark: pdf 330 ns against 1,700, cdf 700 against
/// 4,200, logcdf 1,900 against 3,100, ppf 2,100 against 20,600 (the float64 function's).
#include "dist/dist.hpp"
#include "dist/f32/kernel.hpp" // first of Boost: its policy (dist/policy.hpp)

#include <boost/math/distributions/complement.hpp>
#include <boost/math/distributions/students_t.hpp>

#include <cmath>
#include <optional>

namespace sq::dist::f32 {

namespace {

/// The degrees of freedom the kernel answers itself; outside, the float64
/// function answers.
constexpr double smallest_df = 1e-3;
constexpr double largest_df = 1e7;

/// Return whether the tail beyond v is far past the doubles' normal range,
/// by the density's shape −(ν + 1)/2 · log1p(x²/ν) (kernel.hpp's
/// hopeless_log): no Boost call is spent on a tail the float64 function
/// answers.
/// @param v The value, finite.
/// @param df The degrees of freedom.
/// @return Whether it is.
bool far(double v, double df) {
    return -((df + 1) / 2 * std::log1p(v * v / df)) < hopeless_log;
}

/// Answer `kind` at v inside the support and df inside the kernel's range.
/// @param kind What it gives.
/// @param v The value, finite, or the probability, inside (0, 1).
/// @param df The degrees of freedom.
/// @return The answer, or nothing where the float64 function answers.
std::optional<double> inside(Kind kind, double v, double df) {
    const boost::math::students_t_distribution<double, FloatPolicy> d(df);
    const auto lower = [&] { return boost::math::cdf(d, v); };
    const auto upper = [&] { return boost::math::cdf(boost::math::complement(d, v)); };
    switch (kind) {
    case Kind::pdf:
        return boost::math::pdf(d, v);
    case Kind::logpdf:
        return std::log(boost::math::pdf(d, 0.0)) - ((df + 1) / 2 * std::log1p(v * v / df));
    case Kind::cdf:
        return lower();
    case Kind::sf:
        return upper();
    case Kind::logcdf:
        if (v < 0 && far(v, df)) {
            return std::nullopt;
        }
        return log_of_tail(v < 0, lower, upper);
    case Kind::logsf:
        if (v > 0 && far(v, df)) {
            return std::nullopt;
        }
        return log_of_tail(v > 0, upper, lower);
    case Kind::ppf:
        return finite(boost::math::quantile(d, v));
    case Kind::isf:
        return finite(boost::math::quantile(boost::math::complement(d, v)));
    }
    return std::nullopt;
}

} // namespace

float t(Kind kind, float x, double df) {
    const auto v = static_cast<double>(x);
    const auto float64 = [&] { return dist::t(kind, v, df); };
    const bool inverse = kind == Kind::ppf || kind == Kind::isf;
    if (!(df >= smallest_df && df <= largest_df &&
          (inverse ? (v > 0 && v < 1) : std::isfinite(v)))) {
        return static_cast<float>(float64());
    }
    return answered([&] { return inside(kind, v, df); }, float64);
}

} // namespace sq::dist::f32
