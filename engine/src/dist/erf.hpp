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

/// Return erfc(u) in double-double, within 2e-31 of it relative where its
/// low part is a normal double, below u ≈ 25.75 (measured against mpmath at
/// 60 digits from 0 to 25.75 in steps of 1/32: worst 1.1e-31, at 0.84).
/// Below u = 1, 1 − erf(u), erf's error over erfc's 0.16 at most there;
/// from 1, Legendre's continued fraction for Γ(1/2, u²) / √π in
/// double-double, evaluated backward from a depth of 440 / u² + 16 terms,
/// times e^(−u²) in double-double (exp_dd of the exact square). (1 − erf up
/// to 2.5 lost erfc's digits where it is small: 6e-28 at 2.49.) Its cost
/// falls with u: about 0.4 µs below 1, 12 µs at 1, 3.8 µs at 2, 1.3 µs at 5,
/// 0.8 µs at 20. Below −1, 2 − erfc(−u).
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

/// Return e^(u²) erfc(u), the scaled erfc, at a double-double u ≥ ½, for
/// chi²'s uniform expansion, whose e^(−u²) is kept in logs. Below 10,
/// Boost.Math's rational approximation of erfc(z) z e^(z²) (the one
/// erfc_rounded() uses) at u's high part, its sum two-summed, over u in
/// double-double: within 1.8e-16 of it relative (measured against mpmath
/// over 2,700 points: 1.77e-16 near 0.55, under 1.3e-16 from 0.6, under
/// 6e-17 from 1.5; the rounding of its P/Q in double, about a quarter of
/// the sum below 1.5); its change over u's low part is below 2^-60 and left
/// out. From 10, the asymptotic series in double-double, within 3e-19
/// (measured, 300 points to 1e8; the rational strays to 1.2e-12 as u grows,
/// its limit not quite 1/√π).
/// @param u The argument, u.hi ≥ ½, finite.
/// @return e^(u²) erfc(u), hi + lo.
[[nodiscard]] DoubleDouble erfc_scaled(DoubleDouble u);

} // namespace sq::dist
