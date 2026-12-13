/// @file
/// erf and erfc in double-double at a double, for where a double's error
/// costs the 4-ULP bar after a cancellation: the normal's quantile, whose
/// mean + sd · q needs q to more than a double's digits when the two
/// nearly cancel (docs/specs/native-engine-phase-3b.md §4.3). Boost's own
/// erf and erfc, a double each, stay the everyday path; these are slower
/// (tens to about a hundred double-double operations). The dist group's own.
#pragma once

#include "dist/double_double.hpp"

namespace sq::dist {

/// Return erf(u) in double-double, within 1e-31 of it relative
/// (measured against mpmath at 60 digits): below |u| = 2.5 by its Taylor
/// series in double-double (the terms grow to about e^(u²) ≈ 520 times the
/// sum before they shrink, so about 3 of the 32 digits are lost), above it
/// 1 − erfc(u).
/// @param u The argument, finite.
/// @return erf(u).
[[nodiscard]] DoubleDouble erf_dd(double u);

/// Return erfc(u) in double-double, within 1e-28 of it relative (measured
/// against mpmath at 60 digits: 4.5e-29 just below 2.5, 1e-31 above) where
/// it is a normal double: below u = 2.5, 1 − erf(u) (erf's error over
/// erfc's 4e-4 there); from 2.5, Legendre's continued fraction for Γ(1/2, u²) / √π
/// by Lentz's method in double-double (about 50 terms at 2.5, fewer
/// beyond), times e^(−u²) in double-double (exp_dd of the exact square).
/// @param u The argument, finite.
/// @return erfc(u).
[[nodiscard]] DoubleDouble erfc_dd(double u);

/// Return erfc(u) at a double-double u with |u| at least ½, rounded to a
/// double, within about 1 ULP (measured against mpmath on a sweep: at most
/// 1 where Boost's erfc, carried by its slope, reached 4): Boost.Math's own
/// rational approximation of erfc(z) z e^(z²) for 53 bits (erf.hpp, BSL-1.0,
/// its coefficients copied: (Y + P/Q) at u's high part, its error below
/// 0.5 ULP, its sum two-summed), times e^(−u²) / u from the double-double
/// u, the exponential by exp_extended, so Boost's roundings of exp, of z²
/// and of the products are gone; one rounding at the end. Below −½ it is 2
/// − erfc(−u). The rational's change over u's low part, a relative
/// u.lo · O(1/u³), is below 2^-60 and left out. About 50 ns, against
/// Boost's 16.
/// @param u The argument, |u.hi| ≥ ½, finite.
/// @return erfc(u).
[[nodiscard]] double erfc_rounded(DoubleDouble u);

} // namespace sq::dist
