/// @file
/// Didonato and Morris's continued fraction for I_x(a, b) (beta_fraction.hpp).
#include "dist/beta_fraction.hpp"

#include "dist/double_double.hpp"

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <limits>

namespace sq::dist {

namespace {

/// One level of the fraction in double.
struct Term {
    double alpha; ///< a_m.
    double beta;  ///< b_m.
};

/// Return the fraction's m-th terms in double (Boost's ibeta_fraction2_t's,
/// its products reordered so none overflows when a or b is huge).
/// @param f The fraction.
/// @param m The level, at least 0 (a_0 is not used).
/// @return a_m and b_m.
Term term(const Fraction &f, int m) {
    const double a = f.a;
    const double b = f.b;
    const double x = f.x.hi;
    const double y = f.y.hi;
    const double level = m;
    const double denominator = a + (2 * level) - 1;
    // Each factor bounded: with a or b huge, a x or b x is about x²/2.
    const double alpha = (level * ((a + level - 1) / denominator)) *
                         ((a + b + level - 1) * x / denominator) * ((b - level) * x);
    const double beta =
        level + (level * ((b - level) * x) / denominator) +
        (((a + level) / (a + (2 * level) + 1)) * ((a * y) - (b * x) + 1 + (level * (2 - x))));
    return {.alpha = alpha, .beta = beta};
}

/// Return a_m, m ≥ 1, in double-double, each sum of a and a whole number
/// exact by two_sum.
/// @param f The fraction.
/// @param m The level, at least 1.
/// @return a_m.
DoubleDouble alpha_dd(const Fraction &f, int m) {
    const double a = f.a;
    const double b = f.b;
    const double level = m;
    const DoubleDouble denominator = two_sum(a, (2 * level) - 1);
    const DoubleDouble first = (two_sum(a, level - 1) / denominator) * level;
    const DoubleDouble second = ((two_sum(a, b) + (level - 1)) * f.x) / denominator;
    return (first * second) * (f.x * two_sum(b, -level));
}

/// Return b_m in double-double.
/// @param f The fraction.
/// @param m The level, at least 0.
/// @return b_m.
DoubleDouble beta_dd(const Fraction &f, int m) {
    const double a = f.a;
    const double b = f.b;
    const double level = m;
    const DoubleDouble two{.hi = 2, .lo = 0};
    const DoubleDouble inner = (f.y * a) - (f.x * b) + 1.0 + ((two - f.x) * level);
    DoubleDouble beta = (two_sum(a, level) / two_sum(a, (2 * level) + 1)) * inner;
    if (m > 0) {
        beta = beta + (((f.x * two_sum(b, -level)) * level) / two_sum(a, (2 * level) - 1)) + level;
    }
    return beta;
}

/// The most levels the fraction is evaluated to: it needed at most 64 in
/// double on mpmath's checks (near its region's edge); far more means
/// arguments outside it, and the evaluation stops there.
constexpr int most_levels = 10000;

/// Return b_from + a_(from+1)/(b_(from+1) + …), the fraction below level
/// `from`, by Lentz's method forward in double, to its convergence (a step
/// within ε of 1): its error up to about 12ε, which the levels above damp.
/// @param f The fraction.
/// @param from The first level.
/// @param levels Where to put the count of levels it took, when given.
/// @return The fraction below `from`.
double lentz_tail(const Fraction &f, int from, int *levels = nullptr) {
    constexpr double tiny = 1e-300;
    double value = term(f, from).beta;
    if (value == 0) {
        value = tiny;
    }
    double c = value;
    double d = 0;
    for (int m = from + 1; m < from + most_levels; ++m) {
        const Term t = term(f, m);
        d = t.beta + (t.alpha * d);
        d = d == 0 ? tiny : d;
        c = t.beta + (t.alpha / c);
        c = c == 0 ? tiny : c;
        d = 1 / d;
        const double delta = c * d;
        value *= delta;
        if (std::abs(delta - 1) <= std::numeric_limits<double>::epsilon()) {
            if (levels != nullptr) {
                *levels = m - from;
            }
            return value;
        }
    }
    if (levels != nullptr) {
        *levels = most_levels;
    }
    return value;
}

/// Return the level at which Lentz's method converges in double.
/// @param f The fraction.
/// @return The level.
int converged_level(const Fraction &f) {
    constexpr double tiny = 1e-300;
    double c = term(f, 0).beta;
    c = c == 0 ? tiny : c;
    double d = 0;
    for (int m = 1; m < most_levels; ++m) {
        const Term t = term(f, m);
        d = t.beta + (t.alpha * d);
        d = d == 0 ? tiny : d;
        c = t.beta + (t.alpha / c);
        c = c == 0 ? tiny : c;
        d = 1 / d;
        if (std::abs((c * d) - 1) <= std::numeric_limits<double>::epsilon()) {
            return m;
        }
    }
    return most_levels;
}

/// The fraction's levels in double-double, everyday.
constexpr int everyday_levels = 2;
/// The fraction's levels in double-double, precise.
constexpr int precise_levels = 12;

/// Past this many levels of Lentz's tail, the adaptive form is the precise:
/// near the fraction's region's edge Lentz's forward error grows past what
/// four levels damp (F near the mean at min(a, b) about 100: 2 ULPs with 32
/// or 64 here, within 1 with 16, measured against mpmath).
constexpr int adaptive_levels = 16;

/// The adaptive form's levels in double-double over Lentz's tail: with two
/// (the everyday form's), F near the mean at min(a, b) of 14 was 5 ULPs off;
/// with four, within the bar (measured against mpmath).
constexpr int adaptive_top = 4;

/// Return the fraction backward from `depth`, its top twelve levels in
/// double-double.
/// @param f The fraction.
/// @param depth The level it starts from.
/// @return F.
DoubleDouble backward(const Fraction &f, int depth) {
    double value = term(f, depth).beta;
    for (int m = depth; m > precise_levels; --m) {
        value = term(f, m - 1).beta + (term(f, m).alpha / value);
    }
    DoubleDouble exact{.hi = value, .lo = 0};
    for (int m = std::min(precise_levels, depth); m > 0; --m) {
        exact = beta_dd(f, m - 1) + (alpha_dd(f, m) / exact);
    }
    return exact;
}

} // namespace

DoubleDouble fraction(const Fraction &f, Precision precision) {
    constexpr int margin = 10;
    if (precision != Precision::precise) {
        const int top = precision == Precision::everyday ? everyday_levels : adaptive_top;
        int levels = 0;
        const double tail = lentz_tail(f, top, &levels);
        if (precision == Precision::everyday || levels <= adaptive_levels) {
            DoubleDouble value{.hi = tail, .lo = 0};
            for (int m = top; m > 0; --m) {
                value = beta_dd(f, m - 1) + (alpha_dd(f, m) / value);
            }
            return value;
        }
        return backward(f, (2 * (levels + top)) + margin);
    }
    return backward(f, (2 * converged_level(f)) + margin);
}

} // namespace sq::dist
