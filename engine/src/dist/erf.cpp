/// @file
/// erf and erfc in double-double (erf.hpp).
#include "dist/erf.hpp"

#include "dist/double_double.hpp"

#include <array>
#include <cmath>
#include <cstdlib>
#include <ranges>

namespace sq::dist {

namespace {

/// 2/√π and 1/√π in double-double (mpmath at 60 digits).
constexpr DoubleDouble two_over_root_pi{.hi = 1.1283791670955126, .lo = 1.533545961316588e-17};
constexpr DoubleDouble inverse_root_pi{.hi = 0.5641895835477563, .lo = 7.66772980658294e-18};

/// Where erf's Taylor series gives way to 1 − erfc (erf is near 1 there,
/// so the subtraction keeps erf's relative digits).
constexpr double series_end = 2.5;

/// Where erfc's continued fraction starts: below it erfc is 1 − erf, whose
/// relative error is erf's absolute one (about 1e-32 e^(u²)) over erfc,
/// under 2e-31 below 1; above it that grew to 6e-28 at 2.49, so the
/// fraction, slower there (357 terms at 1, 100 at 2, 68 at 2.5), keeps
/// erfc's relative digits instead.
constexpr double fraction_start = 1.0;

/// The relative size of a term below which the series is done: under
/// 2^-110.
constexpr double done = 7.7e-34;

/// The most terms of the series: a guard; it needs about 60 at 2.5.
constexpr int most_terms = 200;

/// Return erf(u) for |u| below series_end: (2/√π) Σ (−1)ⁿ u^(2n+1) / (n!
/// (2n + 1)), in double-double.
/// @param u The argument, |u| < series_end.
/// @return erf(u).
DoubleDouble erf_series(double u) {
    const DoubleDouble minus_square = -two_prod(u, u);
    DoubleDouble power{.hi = u, .lo = 0}; // u^(2n+1) (−1)ⁿ / n!
    DoubleDouble sum = power;
    for (int n = 1; n < most_terms; ++n) {
        power = (power * minus_square) / static_cast<double>(n);
        const DoubleDouble term = power / static_cast<double>((2 * n) + 1);
        sum = sum + term;
        if (std::abs(term.hi) <= done * std::abs(sum.hi)) {
            break;
        }
    }
    return sum * two_over_root_pi;
}

/// Return erfc(u) for u at least fraction_start: e^(−x) √x / √π / F, x = u²,
/// F = b₀ + a₁ / (b₁ + a₂ / (b₂ + …)), bₙ = x + 2n + ½, aₙ = −n (n − ½),
/// Legendre's continued fraction for Γ(½, x), evaluated backward from a
/// fixed depth (one division a term, its roundings damped as it goes;
/// Lentz's forward product of hundreds of factors gathered 2e-29). The
/// depth, 440 / x + 16, is past where Lentz's method found the fraction
/// converged to 2^-110 (357 terms at 1, 100 at 2, 68 at 2.5, 20 at 6).
/// @param u The argument, at least fraction_start.
/// @return erfc(u).
DoubleDouble erfc_fraction(double u) {
    const DoubleDouble x = two_prod(u, u);
    constexpr double half = 0.5;
    const auto b = [&](int n) { return x + (static_cast<double>(n + n) + half); };
    constexpr double depth_scale = 440;
    constexpr int depth_floor = 16;
    const int depth = static_cast<int>(std::ceil(depth_scale / x.hi)) + depth_floor;
    DoubleDouble fraction = b(depth);
    for (int n = depth; n >= 1; --n) {
        const double a = -static_cast<double>(n) * (n - half);
        fraction = b(n - 1) + (DoubleDouble{.hi = a, .lo = 0} / fraction);
    }
    return ((exp_dd(-x) * u) * inverse_root_pi) / fraction;
}

/// Return the polynomial with `coefficients` (lowest first) at x, by
/// Horner's rule in double.
/// @param coefficients The coefficients, lowest degree first.
/// @param x Where.
/// @return Its value.
template <std::size_t N> double polynomial(const std::array<double, N> &coefficients, double x) {
    double sum = 0;
    for (const double c : std::views::reverse(coefficients)) {
        sum = (sum * x) + c;
    }
    return sum;
}

/// Return Boost.Math's rational approximation of erfc(z) z e^(z²) for 53
/// bits, z at least ½: Y + P(t) / Q(t), with t = z − ½, z − 1.5, z − 3.5 or
/// 1/z on [½, 1.5), [1.5, 2.5), [2.5, 4.5) and from 4.5 (erf.hpp's erf_imp,
/// Boost.Math, BSL-1.0, its coefficients copied as they are; its maximum
/// errors found at double precision 4.8e-17, 6.6e-18, 2.1e-17 and
/// 3.0e-17), the sum Y + P/Q two-summed so its rounding is kept.
/// @param z The argument, at least ½.
/// @return Y + P/Q, hi + lo.
DoubleDouble erfc_rational(double z) {
    // NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): Boost's coefficients.
    double y = 0;
    double ratio = 0;
    if (z < 1.5) {
        constexpr std::array<double, 6> p = {
            -0.098090592216281240205, 0.178114665841120341155,  0.191003695796775433986,
            0.0888900368967884466578, 0.0195049001251218801359, 0.00180424538297014223957,
        };
        constexpr std::array<double, 7> q = {
            1.0,
            1.84759070983002217845,
            1.42628004845511324508,
            0.578052804889902404909,
            0.12385097467900864233,
            0.0113385233577001411017,
            0.337511472483094676155e-5,
        };
        y = 0.405935764312744140625;
        ratio = polynomial(p, z - 0.5) / polynomial(q, z - 0.5);
    } else if (z < 2.5) {
        constexpr std::array<double, 6> p = {
            -0.0243500476207698441272, 0.0386540375035707201728,  0.04394818964209516296,
            0.0175679436311802092299,  0.00323962406290842133584, 0.000235839115596880717416,
        };
        constexpr std::array<double, 6> q = {
            1.0,
            1.53991494948552447182,
            0.982403709157920235114,
            0.325732924782444448493,
            0.0563921837420478160373,
            0.00410369723978904575884,
        };
        y = 0.50672817230224609375;
        ratio = polynomial(p, z - 1.5) / polynomial(q, z - 1.5);
    } else if (z < 4.5) {
        constexpr std::array<double, 6> p = {
            0.00295276716530971662634, 0.0137384425896355332126,   0.00840807615555585383007,
            0.00212825620914618649141, 0.000250269961544794627958, 0.113212406648847561139e-4,
        };
        constexpr std::array<double, 6> q = {
            1.0,
            1.04217814166938418171,
            0.442597659481563127003,
            0.0958492726301061423444,
            0.0105982906484876531489,
            0.000479411269521714493907,
        };
        y = 0.5405750274658203125;
        ratio = polynomial(p, z - 3.5) / polynomial(q, z - 3.5);
    } else {
        constexpr std::array<double, 7> p = {
            0.00628057170626964891937, 0.0175389834052493308818, -0.212652252872804219852,
            -0.687717681153649930619,  -2.5518551727311523996,   -3.22729451764143718517,
            -2.8175401114513378771,
        };
        constexpr std::array<double, 7> q = {
            1.0,
            2.79257750980575282228,
            11.0567237927800161565,
            15.930646027911794143,
            22.9367376522880577224,
            13.5064170191802889145,
            5.48409182238641741584,
        };
        y = 0.5579090118408203125;
        ratio = polynomial(p, 1 / z) / polynomial(q, 1 / z);
    }
    // NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
    return two_sum(y, ratio);
}

} // namespace

double erfc_rounded(DoubleDouble u) {
    const DoubleDouble at = u.hi < 0 ? -u : u;
    const DoubleDouble tail = (exp_extended(-square(at)) / at) * erfc_rational(at.hi);
    return to_double(u.hi < 0 ? DoubleDouble{.hi = 2, .lo = 0} - tail : tail);
}

DoubleDouble erfc_scaled(DoubleDouble u) {
    // From 10, the asymptotic series 1/(u √π) Σ (−1)^n (2n − 1)!! t^n, t =
    // 1/(2u²), to n = 18 (its next term below 1e-21 at 10); the rational's
    // limit at ∞ is 1.2e-12 from 1/√π, so it ends there.
    constexpr double asymptotic_from = 10;
    if (u.hi < asymptotic_from) {
        return erfc_rational(u.hi) / u;
    }
    constexpr int terms = 18;
    const DoubleDouble one{.hi = 1, .lo = 0};
    constexpr double two = 2;
    const DoubleDouble t = one / (square(u) * two);
    double inner = 1;
    for (int n = terms; n >= 2; --n) {
        inner = 1 - (((two * n) - 1) * t.hi * inner);
    }
    return ((one - (t * inner)) * inverse_root_pi) / u;
}

DoubleDouble erf_dd(double u) {
    if (std::abs(u) < series_end) {
        return erf_series(u);
    }
    const DoubleDouble complement = erfc_fraction(std::abs(u));
    const DoubleDouble one{.hi = 1, .lo = 0};
    return u > 0 ? one - complement : complement - one;
}

DoubleDouble erfc_dd(double u) {
    if (u >= fraction_start) {
        return erfc_fraction(u);
    }
    if (u <= -fraction_start) {
        return DoubleDouble{.hi = 2, .lo = 0} - erfc_fraction(-u);
    }
    return DoubleDouble{.hi = 1, .lo = 0} - erf_series(u);
}

} // namespace sq::dist
