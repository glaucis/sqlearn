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

} // namespace sq::dist
