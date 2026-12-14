/// @file
/// Didonato and Morris's continued fraction for the regularised incomplete
/// beta function I_x(a, b) (BRATIO; Boost's ibeta_fraction2), evaluated in
/// double-double where its top levels carry the answer, for the families
/// whose tails are the incomplete beta, t and F
/// (docs/specs/native-engine-phase-3b.md §4.3). The dist group's own.
#pragma once

#include "dist/double_double.hpp"

#include <cstdint>

namespace sq::dist {

/// Didonato and Morris's continued fraction for I_x(a, b) (BRATIO; Boost's
/// ibeta_fraction2): I_x(a, b) = x^a y^b / (B(a, b) F), F = b_0 + a_1/(b_1 +
/// a_2/(b_2 + …)). It converges where x < (a + 1)/(a + b + 2); its terms
/// use y = 1 − x as given, so x near 1 costs no digits when y is formed
/// well. Its terms are at most about a y + 2m (b_m) and m² (a_m), so none
/// overflows for any a and b below the largest double.
struct Fraction {
    double a;       ///< The incomplete beta's a.
    double b;       ///< Its b.
    DoubleDouble x; ///< Its x.
    DoubleDouble y; ///< 1 − x, formed apart.
};

/// How F is evaluated: the everyday form, or the inverses' last residual.
enum class Precision : std::uint8_t {
    everyday, ///< Within about 0.1ε: two levels in double-double over Lentz's tail.
    precise,  ///< Within about 1e-24: backward, the top twelve levels in double-double.
    adaptive, ///< Four levels in double-double over Lentz's tail, or precise where that
              ///< tail takes more than 16 levels (near the fraction's region's edge,
              ///< where its forward error grows).
};

/// Return F in double-double.
/// - Everyday: the top two levels in double-double over the rest by
///   Lentz's method in double. Measured against mpmath on t's tails: within
///   about 0.1ε (Lentz's 12ε damped by the two levels; with the whole
///   fraction in double, backward, 2ε; forward, 12ε).
/// - Precise: backward from twice the level Lentz converges at, plus 10,
///   the top twelve levels in double-double, the rest in double.
/// @param f The fraction.
/// @param precision Which.
/// @return F.
[[nodiscard]] DoubleDouble fraction(const Fraction &f, Precision precision);

} // namespace sq::dist
