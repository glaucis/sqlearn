/// @file
/// log Γ and its neighbours in double-double, for the families whose tails
/// are the incomplete gamma and beta functions (chi², F): Stirling's series
/// and its remainder Γ*, log Γ(1 + a) with its digits relative to a, log Γ
/// at any positive argument, the ratio log Γ(q + p) − log Γ(q) with its
/// digits relative to p, ψ, log(1 + m) − m without cancellation, and e^v − 1
/// for a small v (docs/specs/native-engine-phase-3b.md §4.3). No libm call
/// in any of them but frexp, ldexp and nearbyint (exact), so every place
/// computes the same. The dist group's own.
#pragma once

#include "dist/double_double.hpp"

namespace sq::dist {

/// From this argument on, log Γ is Stirling's series alone.
inline constexpr double stirling_from = 10;

/// Euler's γ and ½ log(2π) in double-double (mpmath at 60 digits).
inline constexpr DoubleDouble euler_gamma{.hi = 0.5772156649015329, .lo = -4.942915152430645e-18};
inline constexpr DoubleDouble half_log_two_pi{.hi = 0.9189385332046728,
                                              .lo = -3.8782941580672414e-17};

/// Return log Γ*(b) = log Γ(b) − (b − ½) log b + b − ½ log(2π), b ≥ 10, in
/// double-double: Stirling's series Σ B_2j / (2j (2j − 1) b^(2j − 1)) to j
/// = 16, its first two coefficients in double-double; the truncation below
/// 1.5e-24 at b = 10, less above (the next term's size).
/// @param b The argument, at least 10.
/// @return log Γ*(b).
[[nodiscard]] DoubleDouble log_gamma_star(DoubleDouble b);

/// Return log Γ*(q + p) − log Γ*(q), q ≥ 10 and p ≥ 0, in double-double
/// with its digits relative to the difference: the two series' difference
/// where p/q is past 2^-20 (within 1.3e-22 of it, measured against mpmath
/// at q from 10 to 1e12), else Taylor's series in p to its third term, its
/// derivatives by Stirling's series to j = 16 in double (within 1.2e-16 of
/// the difference, measured; with 8 terms, 3.3e-15 at q = 10). The
/// difference is about p/(12 q²), a small part of what it enters.
/// @param q The argument, at least 10.
/// @param p The step, at least 0.
/// @return The difference.
[[nodiscard]] DoubleDouble log_gamma_star_step(DoubleDouble q, double p);

/// Return log Γ(b), b ≥ 10 in double-double: (b − ½) log b − b + ½ log(2π)
/// + log Γ*(b), within about 2e-30 (its terms' roundings).
/// @param b The argument, at least 10.
/// @return log Γ(b).
[[nodiscard]] DoubleDouble log_gamma_large(DoubleDouble b);

/// Return log Γ(1 + a), 0 < a < 10, in double-double.
/// - a ≤ 0.2: its Taylor series −γ a + Σ_{k≥2} (−1)^k ζ(k) a^k / k to k =
///   31 (the next term below 1e-23 of the first), the first three
///   coefficients in double-double, so its digits are relative to itself
///   (about −γ a) however small a is.
/// - Above: log Γ(a + n) − log((a + 1) ⋯ (a + n − 1)), a + n in [10, 11),
///   each factor exact by two_sum; within about 4e-30 absolute.
/// @param a The argument, above 0 and below 10.
/// @return log Γ(1 + a).
[[nodiscard]] DoubleDouble log_gamma_1p(double a);

/// Return log Γ(a), 0 < a < 10, in double-double: log_gamma_1p(a) − log a
/// to a = 0.2; above, log Γ(a + n) − log(a (a + 1) ⋯ (a + n − 1)), one log
/// fewer.
/// @param a The argument, above 0 and below 10.
/// @return log Γ(a).
[[nodiscard]] DoubleDouble log_gamma(double a);

/// Return log Γ(z) for any z above 0 and finite, in double-double, within
/// about 4e-30 absolute: log_gamma_large from 10; below, log Γ(z + n) −
/// log z − log((z + 1) ⋯ (z + n − 1)), z + n in [10, 11), the factors
/// exact by two_sum, log z given (from the degrees of freedom themselves,
/// where z, their half, is rounded in the subnormals).
/// @param z The argument, above 0.
/// @param log_z log z.
/// @return log Γ(z).
[[nodiscard]] DoubleDouble log_gamma_any(double z, DoubleDouble log_z);

/// Return ψ(q), the digamma function, q above 0, in double-double within
/// about 1e-30 absolute: from 10 its asymptotic series log q − 1/(2q) −
/// Σ B_2k / (2k q^(2k)) to k = 12; below, ψ(q + n) − Σ_{k<n} 1/(q + k).
/// @param q The argument, above 0 (at least the least normal double).
/// @return ψ(q).
[[nodiscard]] DoubleDouble digamma(double q);

/// Return log(1 + m) − m, |m| ≤ ½ a double-double, within about 1e-30 of
/// it relative: below |m| = 1/64 as −m s + 2 s³ (1/3 + s²/5 + … + s^16/19),
/// s = m / (2 + m), in double-double (2 atanh s − m, its leading terms
/// cancelled by hand, so nothing cancels: the next term below 1e-34 of
/// it); above, log1p_dd(m) − m (which keeps all but 7 bits).
/// @param m The argument, |m| ≤ ½.
/// @return log(1 + m) − m.
[[nodiscard]] DoubleDouble log1p_minus(DoubleDouble m);

/// Return e^v − 1 in double-double for |v| < ¼: Taylor's series to v^20/20!
/// (the next term below 1e-34), keeping a small v's digits.
/// @param v The exponent, |v| < ¼.
/// @return e^v − 1.
[[nodiscard]] DoubleDouble expm1_small(DoubleDouble v);

} // namespace sq::dist
