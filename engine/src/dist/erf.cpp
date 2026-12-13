/// @file
/// erf and erfc in double-double (erf.hpp).
#include "dist/erf.hpp"

#include "dist/double_double.hpp"

#include <cmath>

namespace sq::dist {

namespace {

/// 2/√π and 1/√π in double-double (mpmath at 60 digits).
constexpr DoubleDouble two_over_root_pi{.hi = 1.1283791670955126, .lo = 1.533545961316588e-17};
constexpr DoubleDouble inverse_root_pi{.hi = 0.5641895835477563, .lo = 7.66772980658294e-18};

/// Where the Taylor series gives way to the continued fraction.
constexpr double series_end = 2.5;

/// The relative size of a term, or of a continued fraction's step from 1,
/// below which the sum is done: under 2^-110.
constexpr double done = 7.7e-34;

/// The most terms or steps: a guard; the series needs about 60 at 2.5, the
/// continued fraction about 50 there.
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

/// Return erfc(u) for u at least series_end: e^(−x) √x / √π / F, x = u²,
/// F = b₀ + a₁ / (b₁ + a₂ / (b₂ + …)), bₙ = x + 2n + ½, aₙ = −n (n − ½),
/// Legendre's continued fraction for Γ(½, x), by Lentz's method.
/// @param u The argument, at least series_end.
/// @return erfc(u).
DoubleDouble erfc_fraction(double u) {
    const DoubleDouble x = two_prod(u, u);
    constexpr double half = 0.5;
    const auto b = [&](int n) { return x + (static_cast<double>(n + n) + half); };
    DoubleDouble fraction = b(0);
    DoubleDouble c = fraction;
    DoubleDouble d{.hi = 0, .lo = 0};
    for (int n = 1; n < most_terms; ++n) {
        const double a = -static_cast<double>(n) * (n - half);
        d = DoubleDouble{.hi = 1, .lo = 0} / (b(n) + (d * a));
        c = b(n) + (DoubleDouble{.hi = a, .lo = 0} / c);
        const DoubleDouble delta = c * d;
        fraction = fraction * delta;
        if (std::abs((delta.hi - 1) + delta.lo) <= done) {
            break;
        }
    }
    return ((exp_dd(-x) * u) * inverse_root_pi) / fraction;
}

} // namespace

DoubleDouble erf_dd(double u) {
    if (std::abs(u) < series_end) {
        return erf_series(u);
    }
    const DoubleDouble complement = erfc_fraction(std::abs(u));
    const DoubleDouble one{.hi = 1, .lo = 0};
    return u > 0 ? one - complement : complement - one;
}

DoubleDouble erfc_dd(double u) {
    if (u >= series_end) {
        return erfc_fraction(u);
    }
    if (u <= -series_end) {
        return DoubleDouble{.hi = 2, .lo = 0} - erfc_fraction(-u);
    }
    return DoubleDouble{.hi = 1, .lo = 0} - erf_series(u);
}

} // namespace sq::dist
