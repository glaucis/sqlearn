/// @file
/// The chi² distribution, sqlearn's own within 4 ULPs of the exact answer
/// (docs/specs/native-engine-phase-3b.md §2, §4.3): the regularised
/// incomplete gamma P(a, z) and Q(a, z) at a = df/2 and z = x/2 (exact
/// halvings), in double-double, its prefix D = z^a e^(−z) / Γ(a) in logs;
/// the inverses by Newton's method on the tails' logs; every edge answered
/// first. Of Boost only its first guess of the inverse incomplete gamma
/// starts the inverses: Boost's chi² lost about df·ε at large df (2.9e8
/// ULPs at df = 1e9), its log tails went to −∞ past the tails' underflow,
/// and its inverse missed by up to 1.8e12 ULPs at the least p.
///
/// One tail is computed by the method of its region, the other from it
/// (Tail):
/// - a below 2^-80: Q = a E1(z), log a from df (tiny_tail).
/// - a below 1, z to 1.5: log P = a log z − log Γ(1 + a) + log1p(a T), T
///   the alternating series (DLMF 8.7.1), each term relative to a, so Q =
///   −expm1(log P) keeps its digits however small a is.
/// - a from 1 to 20, z below a + 1, and from 20 with λ = z/a below about
///   0.57: P = D S / a, S the positive series (DLMF 8.7.1).
/// - Elsewhere below 20 and past λ ≈ 1.6: Q = D / F, Legendre's continued
///   fraction (DLMF 8.9.2), its top four levels in double-double over
///   Lentz's method in double.
/// - From a = 20 with φ = λ − 1 − log λ ≤ 1/8: Temme's uniform expansion
///   (DLMF 8.12), its coefficients C_k(η) exact rationals rounded to
///   doubles, the erfc part scaled (erfc_scaled) so its e^(−aφ) stays in
///   logs; where Boost's tails lost df·ε near the mean of a large df.
/// - log D: a log z − z − log Γ(a) below a = 10; from 10, −aφ + ½ log(a/2π)
///   − log Γ*(a), aφ by log(1 + μ) − μ (μ = (z − a)/a) without
///   cancellation, Γ* by Stirling's series.
///
/// Measured against mpmath on macOS arm64 (references.py's expressions;
/// for df of 2000 and more near the mean, Temme's expansion at full
/// precision with 18 exact terms, which agrees with them to 1e-58 at df =
/// 2000): the gate's 9,612 calls within 1 ULP; 8,163 to 8,663 more points
/// a forward kind off its grid (random and dense: df from the least double
/// to 1e300, the regions' edges, z near a for df to 1e12, the tails to the
/// subnormals), within 1 ULP; 10,556 inverses (df from 2^-80 to 1e300, p
/// from the least double to 1 − 2^-53, near ½, ill-conditioned small df),
/// within 1 ULP. Its answers use no libm function but frexp, ldexp,
/// nearbyint and sqrt (exact or correctly rounded); libm's exp and log give
/// only the inverses' start and slope and a correction below 2^-60. Its
/// cost, an Apple M-series core at load 4: pdf 0.45 to 1 µs, cdf 0.6 to 1.2
/// µs, ppf 1.1 to 2.9 µs (Boost's: 0.03 to 0.05, 0.02 to 0.14, 0.1 to 0.3;
/// Boost's cdf near the mean of df = 1e9, 134 µs).
#include "dist/policy.hpp" // first: the policy before any Boost header

#include "dist/checks.hpp"
#include "dist/dist.hpp"
#include "dist/double_double.hpp"
#include "dist/edges.hpp"
#include "dist/erf.hpp"

#include <boost/math/distributions/normal.hpp> // IWYU pragma: keep (gamma.hpp's parts, engine/iwyu.imp)
#include <boost/math/special_functions/gamma.hpp> // IWYU pragma: keep (find_inverse_gamma)

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdlib>
#include <iterator>
#include <limits>
#include <numbers>
#include <optional>
#include <string_view>

namespace sq::dist {

namespace {

/// The SQL refusal's reason and fix of chi²'s degrees of freedom.
constexpr auto df_why = "a chi² distribution's degrees of freedom are a positive finite number: "
                        "at 0 or below it has no density, and infinite ones spread it to nothing";
constexpr auto df_fix = "pass degrees of freedom above 0 and finite: a count of categories or "
                        "constraints that comes to 0 or less leaves no test to make, and its "
                        "rows can be left out (WHERE df > 0)";

/// The chi² density's limit at 0 with 2 degrees of freedom: e^0 / 2.
constexpr double limit_at_zero = 0.5;

constexpr double half = 0.5;
constexpr DoubleDouble one{.hi = 1, .lo = 0};
constexpr double two = 2;

/// Euler's γ, ½ log(2π) and 1/√(2π) in double-double (mpmath at 60 digits).
constexpr DoubleDouble euler_gamma{.hi = 0.5772156649015329, .lo = -4.942915152430645e-18};
constexpr DoubleDouble half_log_two_pi{.hi = 0.9189385332046728, .lo = -3.8782941580672414e-17};
constexpr DoubleDouble inverse_root_two_pi{.hi = 0.3989422804014327, .lo = -2.49232720227773e-17};

/// Below this shape a = df/2 every answer is first order in a: Q(a, z) =
/// a E1(z) (1 + O(a log² z)), the relative O(·) below 2^-60 for every z a
/// double reaches; the tails are taken from the exponential integral E1
/// with log a from df itself, so a df whose half rounds (a subnormal one)
/// loses nothing.
constexpr double tiny_shape = 0x1p-80;

/// From this shape on, log Γ is Stirling's series alone (log_gamma_star).
constexpr double stirling_from = 10;

/// Below this shape, and z at most alternating_end, the lower tail comes
/// from its alternating series (alternating_tail).
constexpr double small_shape = 1;

/// The largest z of the alternating series: its terms reach z^n/n!, about
/// e^z of the sum at most, so a fifth of a double-double's digits at most.
constexpr double alternating_end = 1.5;

/// At most this a, log Γ(1 + a) is its Taylor series (log_gamma_1p).
constexpr double taylor_end = 0.2;

/// From this shape on, Temme's uniform expansion near the mean.
constexpr double temme_from = 20;

/// Temme's expansion where φ = λ − 1 − log λ (λ = z/a) is at most this,
/// |η| ≤ ½: λ in about [0.57, 1.6].
constexpr double temme_phi = 0.125;

/// Return log Γ*(b) = log Γ(b) − (b − ½) log b + b − ½ log(2π), b ≥ 10, in
/// double-double: Stirling's series Σ B_2j / (2j (2j − 1) b^(2j − 1)) to j
/// = 16, its first two coefficients in double-double; the truncation below
/// 1.5e-24 at b = 10, less above (the next term's size).
/// @param b The argument, at least 10.
/// @return log Γ*(b).
DoubleDouble log_gamma_star(DoubleDouble b) {
    // B_2j / (2j (2j − 1)) for j = 3 to 16 (mpmath at 60 digits).
    constexpr std::array<double, 14> rest = {
        0.0007936507936507937,  -0.0005952380952380953, 0.0008417508417508417,
        -0.0019175269175269176, 0.00641025641025641,    -0.029550653594771242,
        0.17964437236883057,    -1.3924322169059011,    13.402864044168393,
        -156.84828462600203,    2193.1033333333335,     -36108.77125372499,
        691472.268851313,       -15238221.539407415,
    };
    constexpr DoubleDouble first{.hi = 0.08333333333333333, .lo = 4.625929269271485e-18};
    constexpr DoubleDouble second{.hi = -0.002777777777777778, .lo = 1.0601087908747154e-19};
    const DoubleDouble inverse = one / b;
    const DoubleDouble inverse_square = square(inverse);
    double tail = 0;
    for (auto c = rest.rbegin(); c != rest.rend(); ++c) {
        tail = (tail * inverse_square.hi) + *c;
    }
    return inverse * (first + (inverse_square * (second + (inverse_square * tail))));
}

/// Return log Γ(b), b ≥ 10 in double-double: (b − ½) log b − b + ½ log(2π)
/// + log Γ*(b), within about 2e-30 (its terms' roundings).
/// @param b The argument, at least 10.
/// @return log Γ(b).
DoubleDouble log_gamma_large(DoubleDouble b) {
    return ((b - half) * fast_log_dd(b)) - b + half_log_two_pi + log_gamma_star(b);
}

/// Return log Γ(1 + a), 0 < a < 10, in double-double.
/// - a ≤ 0.2: its Taylor series −γ a + Σ_{k≥2} (−1)^k ζ(k) a^k / k to k =
///   31 (the next term below 1e-23 of the first), the first three
///   coefficients in double-double, so its digits are relative to itself
///   (about −γ a) however small a is.
/// - Above: log Γ(a + n) − log((a + 1) ⋯ (a + n − 1)), a + n in [10, 11),
///   each factor exact by two_sum; within about 4e-30 absolute.
/// @param a The argument, above 0 and below 10.
/// @return log Γ(1 + a).
DoubleDouble log_gamma_1p(double a) {
    if (a <= taylor_end) {
        // (−1)^k ζ(k) / k for k = 4 to 31 (mpmath at 60 digits).
        constexpr std::array<double, 28> rest = {
            0.27058080842778454,  -0.20738555102867398,  0.1695571769974082,
            -0.1440498967688461,  0.12550966952474304,   -0.11133426586956469,
            0.1000994575127818,   -0.09095401714582904,  0.083353840546109,
            -0.0769325164113522,  0.07143294629536133,   -0.06666870588242046,
            0.06250095514121304,  -0.058823978658684585, 0.055555767627403614,
            -0.05263167937961666, 0.05000004769810169,   -0.047619070330142226,
            0.04545455629320467,  -0.04347826605304026,  0.04166666915034121,
            -0.04000000119214014, 0.03846153903467518,   -0.037037037312989324,
            0.035714285847333355, -0.034482758684919304, 0.03333333336437758,
            -0.03225806453115042,
        };
        constexpr DoubleDouble zeta2{.hi = 0.8224670334241132, .lo = 1.520336175199238e-17};
        constexpr DoubleDouble zeta3{.hi = -0.40068563438653143, .lo = 2.250747042487504e-18};
        double tail = 0;
        for (auto c = rest.rbegin(); c != rest.rend(); ++c) {
            tail = (tail + *c) * a;
        }
        const DoubleDouble inner = (((DoubleDouble{.hi = tail, .lo = 0} + zeta3) * a) + zeta2) * a;
        return (inner - euler_gamma) * a;
    }
    const int n = static_cast<int>(std::ceil(stirling_from - a));
    DoubleDouble product = one;
    for (int k = 1; k < n; ++k) {
        product = product * two_sum(a, k);
    }
    return log_gamma_large(two_sum(a, n)) - fast_log_dd(product);
}

/// Return log Γ(a), 0 < a < 10, in double-double: log_gamma_1p(a) − log a
/// to a = 0.2; above, log Γ(a + n) − log(a (a + 1) ⋯ (a + n − 1)), one log
/// fewer.
/// @param a The argument, above 0 and below 10.
/// @return log Γ(a).
DoubleDouble log_gamma(double a) {
    if (a <= taylor_end) {
        return log_gamma_1p(a) - fast_log_dd({.hi = a, .lo = 0});
    }
    const int n = static_cast<int>(std::ceil(stirling_from - a));
    DoubleDouble product{.hi = a, .lo = 0};
    for (int k = 1; k < n; ++k) {
        product = product * two_sum(a, k);
    }
    return log_gamma_large(two_sum(a, n)) - fast_log_dd(product);
}

/// Return log(1 + m) − m, |m| ≤ ½ a double-double, within about 1e-30 of
/// it relative: below |m| = 1/64 as −m s + 2 s³ (1/3 + s²/5 + … + s^16/19),
/// s = m / (2 + m), in double-double (2 atanh s − m, its leading terms
/// cancelled by hand, so nothing cancels: the next term below 1e-34 of
/// it); above, log1p_dd(m) − m (which keeps all but 7 bits).
/// @param m The argument, |m| ≤ ½.
/// @return log(1 + m) − m.
DoubleDouble log1p_minus(DoubleDouble m) {
    constexpr double small = 1.0 / 64;
    if (std::abs(m.hi) >= small) {
        return log1p_dd(m) - m;
    }
    const DoubleDouble s = m / (m + two);
    const DoubleDouble s_square = square(s);
    constexpr int last = 19;
    DoubleDouble sum = DoubleDouble{.hi = 1, .lo = 0} / static_cast<double>(last);
    for (int k = last - 2; k >= 3; k -= 2) {
        sum = (sum * s_square) + (one / static_cast<double>(k));
    }
    return ((s_square * s) * sum * two) - (m * s);
}

/// Chi² at a point: a = df/2, z = x/2, and what every tail is made of.
struct Point {
    double a;                ///< The shape, df/2 (0 where df is subnormal: tiny).
    double z;                ///< x/2 (rounded where x is subnormal, where it is negligible).
    DoubleDouble log_z;      ///< log z, from x.
    DoubleDouble log_prefix; ///< log D, D = z^a e^(−z) / Γ(a).
    DoubleDouble a_phi;      ///< a φ, φ = λ − 1 − log λ (a ≥ stirling_from).
    bool tiny;               ///< Whether a is below tiny_shape.
};

/// Return chi²'s point at x > 0 and df, its prefix D = z^a e^(−z) / Γ(a)
/// in logs, double-double:
/// - a < tiny_shape: log a − z + a log z (1/Γ(a) = a (1 + γ a + …)).
/// - a < 10: a log z − z − log Γ(a).
/// - a ≥ 10: −a φ + ½ log(a / 2π) − log Γ*(a), with a φ = −a (log(1 + μ)
///   − μ), μ = (z − a)/a, where |μ| ≤ ½ (log1p_minus: so z near a loses
///   nothing, a φ there about a μ²/2), else (z − a) − a (log z − log a).
/// @param x The value, above 0 and finite.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The point.
Point point(double x, double df) {
    Point p{};
    p.a = df * half;
    p.z = x * half;
    p.log_z = fast_log_dd({.hi = x, .lo = 0}) - log_two;
    p.tiny = p.a < tiny_shape;
    if (p.tiny) {
        const DoubleDouble log_a = fast_log_dd({.hi = df, .lo = 0}) - log_two;
        p.log_prefix = log_a - p.z + (p.log_z * p.a);
        return p;
    }
    if (p.a < stirling_from) {
        p.log_prefix = (p.log_z * p.a) - p.z - log_gamma(p.a);
        return p;
    }
    const DoubleDouble log_a = fast_log_dd({.hi = p.a, .lo = 0});
    const DoubleDouble difference = two_sum(p.z, -p.a);
    const DoubleDouble mu = difference / p.a;
    if (std::abs(mu.hi) <= half) {
        p.a_phi = -(log1p_minus(mu) * p.a);
    } else {
        p.a_phi = difference - ((p.log_z - log_a) * p.a);
    }
    p.log_prefix = -p.a_phi + ((log_a - (half_log_two_pi * two)) * half) -
                   log_gamma_star({.hi = p.a, .lo = 0});
    return p;
}

/// One tail's log at a point, in double-double; the other tail and the
/// values follow from it (Tail's functions), only those asked for.
struct Tail {
    DoubleDouble log; ///< log P or log Q.
    bool upper;       ///< Whether it is Q's.
};

/// Return e^v − 1 in double-double for |v| < ¼: Taylor's series to v^20/20!
/// (the next term below 1e-34), keeping a small v's digits.
/// @param v The exponent, |v| < ¼.
/// @return e^v − 1.
DoubleDouble expm1_small(DoubleDouble v) {
    constexpr int terms = 20;
    DoubleDouble sum = one;
    for (int n = terms; n > 1; --n) {
        sum = ((sum * v) / static_cast<double>(n)) + 1.0;
    }
    return sum * v;
}

/// Below this |log T|, the other tail is −expm1(log T), Taylor's.
constexpr double expm1_end = 0.25;

/// Return the other tail's value: −expm1(log T) where T is near 1, so a
/// small other tail keeps its digits; 1 − e^(log T) by exp_dd (within 1e-31)
/// while T is above ½, the other tail below it then and its relative error
/// that of e^(log T) times up to 3 (an inverse's condition can magnify
/// exp_extended's 5e-19 past the bar: 3 ULPs seen at ppf(0.75, 0.001)); else
/// by exp_extended.
/// @param t The tail.
/// @return The other tail.
DoubleDouble other_value(const Tail &t) {
    if (std::abs(t.log.hi) < expm1_end) {
        return -expm1_small(t.log);
    }
    return one - (t.log.hi > -std::numbers::ln2 ? exp_dd(t.log) : exp_extended(t.log));
}

/// Return the asked-for tail's value: P (cdf) or Q (sf).
/// @param t The tail known.
/// @param upper Whether Q is asked for.
/// @return Its value, within about 5e-19 of it relative (exp_extended).
DoubleDouble tail_value(const Tail &t, bool upper) {
    return t.upper == upper ? exp_extended(t.log) : other_value(t);
}

/// Return the asked-for tail's log: the known one's, or the other's, log1p(−T)
/// where T is at most ½ (so a log near 0 keeps its digits), else the log of
/// the other tail (at most ½).
/// @param t The tail known.
/// @param upper Whether log Q is asked for.
/// @return The log.
DoubleDouble tail_log(const Tail &t, bool upper) {
    if (t.upper == upper) {
        return t.log;
    }
    if (t.log.hi <= -std::numbers::ln2) {
        return log1p_dd(-exp_extended(t.log));
    }
    return fast_log_dd(other_value(t));
}

/// The terms of the alternating series in double-double; the rest, each
/// below 1.6e-5 there, in double.
constexpr int alternating_exact = 10;

/// Return T = Σ_{n≥1} (−z)^n / (n! (a + n)), z ≤ alternating_end, in
/// double-double, to a term below 1e-34 of z: P(a, z) = z^a / Γ(1 + a) · (1
/// + a T) (DLMF 8.7.1), and at a = 0, E1(z) = −γ − log z − T (DLMF 6.6.2).
/// @param a The shape, at least 0 (0 for E1).
/// @param z The argument, at most alternating_end.
/// @return T.
DoubleDouble alternating_sum(double a, double z) {
    constexpr int most_terms = 60;
    constexpr double negligible = 1e-34;
    DoubleDouble power = one; // (−z)^n / n!
    DoubleDouble sum{.hi = 0, .lo = 0};
    double power_double = 0;
    double tail = 0;
    for (int n = 1; n < most_terms; ++n) {
        const double level = n;
        if (n <= alternating_exact) {
            power = (power * -z) / level;
            sum = sum + (power / two_sum(a, level));
            power_double = to_double(power);
        } else {
            power_double *= -z / level;
            const double term = power_double / (a + level);
            tail += term;
            if (std::abs(term) <= negligible * z) {
                break;
            }
        }
    }
    return sum + tail;
}

/// Return the lower tail's log for a below small_shape and z at most
/// alternating_end:
/// log P = a log z − log Γ(1 + a) + log1p(a T) (alternating_sum), each term
/// with its digits relative to a, so log P and Q = −expm1(log P) keep them
/// however small a is (Q is about a E1(z) there).
/// @param p The point.
/// @return The tail.
Tail alternating_tail(const Point &p) {
    const DoubleDouble series = alternating_sum(p.a, p.z);
    return {.log = (p.log_z * p.a) - log_gamma_1p(p.a) + log1p_dd(series * p.a), .upper = false};
}

/// The terms of the lower series in double-double: those above this part
/// of the sum (with a ratio below 1 at most, the rest in double carry an
/// error below 2^-60 of the sum).
constexpr double series_exact = 1e-4;

/// Return S = Σ_{n≥0} z^n / ((a + 1) ⋯ (a + n)), P(a, z) = D S / a (DLMF
/// 8.7.1 times e^z), to a term below 2^-64 of the sum: the terms above
/// series_exact of the sum in double-double, the rest in double.
/// @param a The shape, at least small_shape.
/// @param z The argument, below a + 1.
/// @return S.
DoubleDouble lower_series(double a, double z) {
    constexpr int most_terms = 100000;
    constexpr double negligible = 0x1p-64;
    DoubleDouble term = one;
    DoubleDouble sum = one;
    int n = 1;
    for (; n < most_terms; ++n) {
        term = (term * z) / two_sum(a, n);
        sum = sum + term;
        if (term.hi < series_exact * sum.hi) {
            break;
        }
    }
    double term_double = to_double(term);
    double tail = 0;
    for (++n; n < most_terms; ++n) {
        term_double *= z / (a + n);
        tail += term_double;
        if (term_double < negligible * sum.hi) {
            break;
        }
    }
    return sum + tail;
}

/// Legendre's continued fraction for Q(a, z) = D / F (DLMF 8.9.2 as
/// Numerical Recipes' gcf has it): F = b_0 + α_1/(b_1 + α_2/(b_2 + …)),
/// b_n = z − a + 2n + 1, α_n = −n (n − a). It converges for every z > 0,
/// fast where z is past a + 1.
struct Fraction {
    double a;                ///< The shape (0 for E1).
    DoubleDouble difference; ///< z − a, exact by two_sum.
};

/// The most levels Lentz's method goes to: a guard.
constexpr int most_levels = 100000;

/// The fraction's top levels in double-double: with two, sf near z = 1.5
/// (the fraction's region's start) was 1 ULP off in 54 of 500 points and 2
/// in a few; with four, in 5 and none (measured against mpmath).
constexpr int exact_levels = 4;

/// Return b_from + α_(from+1)/(b_(from+1) + …), by Lentz's method forward
/// in double, to a step within ε of 1.
/// @param f The fraction.
/// @param from The first level.
/// @return The fraction below `from`.
double lentz_tail(const Fraction &f, int from) {
    constexpr double tiny = 1e-300;
    const double difference = f.difference.hi;
    const auto beta = [&](int n) { return difference + ((two * n) + 1); };
    const auto alpha = [&](int n) { return -n * (n - f.a); };
    double value = beta(from);
    value = value == 0 ? tiny : value;
    double c = value;
    double d = 0;
    for (int n = from + 1; n < from + most_levels; ++n) {
        const double an = alpha(n);
        const double bn = beta(n);
        d = bn + (an * d);
        d = d == 0 ? tiny : d;
        c = bn + (an / c);
        c = c == 0 ? tiny : c;
        d = 1 / d;
        const double delta = c * d;
        value *= delta;
        if (std::abs(delta - 1) <= std::numeric_limits<double>::epsilon()) {
            break;
        }
    }
    return value;
}

/// Return F in double-double: its top exact_levels levels in double-double
/// over the rest by Lentz's method in double.
/// @param f The fraction.
/// @return F.
DoubleDouble fraction(const Fraction &f) {
    DoubleDouble value{.hi = lentz_tail(f, exact_levels), .lo = 0};
    for (int n = exact_levels; n > 0; --n) {
        const double level = n;
        const DoubleDouble beta = f.difference + ((2 * (level - 1)) + 1);
        const DoubleDouble alpha = two_sum(level, -f.a) * -level;
        value = beta + (alpha / value);
    }
    return value;
}

/// Return the upper tail's log by the fraction: log Q = log D − log F.
/// @param p The point.
/// @return The tail.
Tail fraction_tail(const Point &p) {
    const Fraction f{.a = p.a, .difference = two_sum(p.z, -p.a)};
    return {.log = p.log_prefix - fast_log_dd(fraction(f)), .upper = true};
}

/// Return the lower tail's log by the series: log P = log D − log a + log S.
/// @param p The point.
/// @return The tail.
Tail series_tail(const Point &p) {
    const DoubleDouble series = lower_series(p.a, p.z);
    return {.log = p.log_prefix - fast_log_dd({.hi = p.a, .lo = 0}) + fast_log_dd(series),
            .upper = false};
}

// Temme's coefficients C_k(η), k = 0 to 14, each a polynomial in η
// lowest degree first, truncated where its terms at |η| = ½ fall below
// 1e-21 · 20^k (exact rationals from the recurrence of DLMF 8.12.10 with
// λ − 1 as a power series in η, rounded to doubles).
// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers)
constexpr std::array<double, 211> temme_coefficients = {
    // C_0
    -0.3333333333333333,
    0.08333333333333333,
    -0.014814814814814815,
    0.0011574074074074073,
    0.0003527336860670194,
    -0.0001787551440329218,
    3.919263178522438e-05,
    -2.185448510679992e-06,
    -1.85406221071516e-06,
    8.296711340953087e-07,
    -1.7665952736826078e-07,
    6.707853543401498e-09,
    1.0261809784240309e-08,
    -4.382036018453353e-09,
    9.14769958223679e-10,
    -2.5514193994946248e-11,
    -5.830772132550426e-11,
    2.4361948020667415e-11,
    -5.0276692801141755e-12,
    1.1004392031956135e-13,
    3.371763262400985e-13,
    -1.392388722418162e-13,
    2.8534893807047445e-14,
    // C_1
    -0.001851851851851852,
    -0.003472222222222222,
    0.0026455026455026454,
    -0.0009902263374485596,
    0.00020576131687242798,
    -4.018775720164609e-07,
    -1.8098550334489977e-05,
    7.64916091608111e-06,
    -1.6120900894563446e-06,
    4.647127802807434e-09,
    1.378633446915721e-07,
    -5.752545603517705e-08,
    1.1951628599778148e-08,
    -1.7543241719747647e-11,
    -1.0091543710600413e-09,
    4.162792991842583e-10,
    -8.56390702649298e-11,
    6.067215101604758e-14,
    7.1624989648114856e-12,
    -2.933186643771437e-12,
    5.996696365683689e-13,
    // C_2
    0.004133597883597883,
    -0.0026813271604938273,
    0.0007716049382716049,
    2.0093878600823047e-06,
    -0.0001073665322636516,
    5.2923448829120125e-05,
    -1.2760635188618728e-05,
    3.423578734096138e-08,
    1.3721957309062934e-06,
    -6.298992138380055e-07,
    1.4280614206064242e-07,
    -2.0477098421990866e-10,
    -1.409252991086752e-08,
    6.228974084922022e-09,
    -1.3670488396617114e-09,
    9.428356159014678e-13,
    1.2872252400089318e-10,
    -5.5645956134363323e-11,
    1.197593554636698e-11,
    -4.1689782251838634e-15,
    -1.0940640427884595e-12,
    // C_3
    0.0006494341563786008,
    0.00022947209362139917,
    -0.0004691894943952557,
    0.00026772063206283885,
    -7.561801671883977e-05,
    -2.396505113867297e-07,
    1.1082654115347302e-05,
    -5.6749528269915965e-06,
    1.4230900732435883e-06,
    -2.7861080291528143e-11,
    -1.6958404091930278e-07,
    8.099464905388083e-08,
    -1.9111168485973655e-08,
    2.3928620439808118e-12,
    2.0620131815488797e-09,
    -9.460496661855133e-10,
    2.1541049775774907e-10,
    -1.388823336813903e-14,
    -2.1894761681963938e-11,
    9.790998951171684e-12,
    // C_4
    -0.0008618882909167117,
    0.0007840392217200666,
    -0.0002990724803031902,
    -1.4638452578843418e-06,
    6.641498215465122e-05,
    -3.968365047179435e-05,
    1.1375726970678419e-05,
    2.507497226237533e-10,
    -1.6954149536558305e-06,
    8.907507532205309e-07,
    -2.292934834000805e-07,
    2.956794137544049e-11,
    2.8865829742708783e-08,
    -1.4189739437803219e-08,
    3.4463580499464896e-09,
    -2.3024517174528067e-13,
    -3.9409233028046403e-10,
    1.86023389685045e-10,
    -4.356323005056618e-11,
    // C_5
    -0.00033679855336635813,
    -6.972813758365857e-05,
    0.0002772753244959392,
    -0.00019932570516188847,
    6.797780477937208e-05,
    1.419062920643967e-07,
    -1.3594048189768693e-05,
    8.018470256334202e-06,
    -2.291481176508095e-06,
    -3.252473551298454e-10,
    3.4652846491085265e-07,
    -1.8447187191171344e-07,
    4.8240967037894184e-08,
    -1.7989466721743514e-14,
    -6.306194500013523e-09,
    3.162417628774568e-09,
    -7.840924253697429e-10,
    // C_6
    0.0005313079364639922,
    -0.0005921664373536939,
    0.0002708782096718045,
    7.902353232660328e-07,
    -8.153969367561969e-05,
    5.61168275310625e-05,
    -1.8329116582843375e-05,
    -3.0796134506033047e-09,
    3.465155368803609e-06,
    -2.0291327396058603e-06,
    5.788792863149004e-07,
    2.338630673826657e-13,
    -8.828600746330484e-08,
    4.7435958880408125e-08,
    -1.2545415020710383e-08,
    // C_7
    0.00034436760689237765,
    5.171790908260592e-05,
    -0.00033493161081142234,
    0.0002812695154763237,
    -0.00010976582244684731,
    -1.2741009095484485e-07,
    2.7744451511563645e-05,
    -1.8263488805711332e-05,
    5.7876949497350525e-06,
    4.93875893393627e-10,
    -1.0595367014026043e-06,
    6.166714376110408e-07,
    -1.7562973359060463e-07,
    -1.297447328701544e-12,
    2.695423606288966e-08,
    // C_8
    -0.0006526239185953094,
    0.0008394987206720873,
    -0.000438297098541721,
    -6.969091458420552e-07,
    0.00016644846642067547,
    -0.00012783517679769218,
    4.629953263691304e-05,
    4.557909867922708e-09,
    -1.0595271125805195e-05,
    6.783342904865167e-06,
    -2.1075476666258803e-06,
    -1.7213731432817144e-11,
    3.773587741611098e-07,
    -2.1867506700122867e-07,
    // C_9
    -0.0005967612901927463,
    -7.204895416020011e-05,
    0.0006782308837667328,
    -0.0006401475260262758,
    0.00027750107634328704,
    1.819700838046515e-07,
    -8.479507117068503e-05,
    6.105192082501531e-05,
    -2.1073920183404862e-05,
    -8.858589014125599e-10,
    4.5284535953805374e-06,
    -2.8427815022504407e-06,
    // C_10
    0.0013324454494800656,
    -0.0019144384985654776,
    0.0011089369134596636,
    9.9324041226423e-07,
    -0.0005087450129309319,
    0.00042735056665392886,
    -0.00016858853767910798,
    -8.1301893922785e-09,
    4.5284402370562144e-05,
    -3.127053674781734e-05,
    // C_11
    0.001579727660730835,
    0.00016251626278391583,
    -0.0020633421035543276,
    0.00213896861856891,
    -0.0010108559391263003,
    -3.99127055299192e-07,
    0.0003623502508476469,
    -0.00028143901463712157,
    0.00010449513336495887,
    // C_12
    -0.004072512119514016,
    0.00640336283380807,
    -0.004041016108167662,
    -2.1837328028662328e-06,
    0.002174044180125464,
    -0.001970044051841889,
    0.0008359546974796246,
    // C_13
    -0.0059475779383993,
    -0.0005401647678926045,
    0.00879104135507679,
    -0.009857631558785612,
    0.005013469503102154,
    // C_14
    0.01740202778752271,
    -0.02952788094569912,
    0.020045875571402798,
};
constexpr std::array<int, 16> temme_offsets = {0,   23,  44,  65,  85,  104, 121, 136,
                                               151, 165, 177, 187, 196, 203, 208, 211};
constexpr std::array<double, 15> temme_bounds = {0.379,   0.00439,  0.00568,  0.00092, 0.00133,
                                                 0.00047, 0.000902, 0.000497, 0.0012,  0.000902,
                                                 0.00262, 0.00252,  0.0085,   0.00996, 0.0372};
// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)

/// Return Σ_k C_k(η) a^(−k), a ≥ 20, |η| ≤ ½, in double-double: each C_k by
/// Horner's rule in double, C_0's two lowest steps in double-double (C_0
/// carries the sum; the rest are below 1/20 of it, η² c_2 below 1% of c_0),
/// so the sum's error is below 0.05ε of it; the terms to one whose bound
/// (temme_bounds) times a^(−k) is below 1e-21.
/// @param eta η.
/// @param a The shape, at least temme_from.
/// @return The sum.
DoubleDouble temme_sum(double eta, double a) {
    constexpr double negligible = 1e-21;
    const double inverse = 1 / a;
    double power = inverse;
    double rest = 0;
    for (std::size_t k = 1; k + 1 < temme_offsets.size(); ++k) {
        if (temme_bounds.at(k) * power < negligible) {
            break;
        }
        double c = 0;
        for (int i = temme_offsets.at(k + 1) - 1; i >= temme_offsets.at(k); --i) {
            c = (c * eta) + temme_coefficients.at(static_cast<std::size_t>(i));
        }
        rest += c * power;
        power *= inverse;
    }
    double high = 0;
    for (int i = temme_offsets.at(1) - 1; i >= 2; --i) {
        high = (high * eta) + temme_coefficients.at(static_cast<std::size_t>(i));
    }
    const DoubleDouble linear = two_sum(temme_coefficients.at(1), high * eta);
    return ((linear * eta) + temme_coefficients.at(0)) + rest;
}

/// Return the small tail's log by Temme's uniform expansion (DLMF 8.12.3, 8.12.8):
/// Q = ½ erfc(η √(a/2)) + R, P = ½ erfc(−η √(a/2)) − R, R = e^(−a η²/2) /
/// √(2πa) · Σ C_k(η) a^(−k), with ½ η² = φ and η of μ's sign. The tail on
/// η's side (Q for η ≥ 0) is the small one: with u = √(a φ) = |η| √(a/2),
/// from u = ½ it is e^(−u²) (½ e^(u²) erfc(u) ± Σ/√(2πa)) (erfc_scaled),
/// its log −a φ + log(·), finite however small; below ½, ½ erfc(u) ±
/// e^(−u²) Σ/√(2πa). The two parts share a sign where the tail is small, so
/// nothing cancels.
/// @param p The point, a ≥ temme_from, φ ≤ temme_phi.
/// @return The tail.
Tail temme_tail(const Point &p) {
    const bool upper = p.z >= p.a;
    const double phi = to_double(p.a_phi / p.a);
    const double eta = std::copysign(std::sqrt(2 * phi), upper ? 1.0 : -1.0);
    const DoubleDouble u = sqrt(p.a_phi);
    const double sign = upper ? 1 : -1;
    // Σ / √(2πa), in double-double.
    const DoubleDouble r =
        ((temme_sum(eta, p.a) * inverse_root_two_pi) / sqrt(DoubleDouble{.hi = p.a, .lo = 0})) *
        sign;
    if (u.hi >= half) {
        const DoubleDouble bracket = (erfc_scaled(u) * half) + r;
        return {.log = fast_log_dd(bracket) - p.a_phi, .upper = upper};
    }
    // erf at u in double-double: erf(u.hi) and its slope times u.lo.
    constexpr DoubleDouble two_over_root_pi{.hi = 1.1283791670955126, .lo = 1.533545961316588e-17};
    const DoubleDouble erf_u =
        erf_dd(u.hi) + (two_over_root_pi * (std::exp(-u.hi * u.hi) * u.lo)).hi;
    const DoubleDouble small = ((one - erf_u) * half) + (exp_extended(-p.a_phi) * r);
    return {.log = fast_log_dd(small), .upper = upper};
}

/// Return the upper tail's log for a below tiny_shape: Q = a E1(z), log a +
/// log E1(z); E1 from the alternating sum at a = 0 to z = alternating_end,
/// then e^(−z) / F with the fraction at a = 0.
/// @param p The point.
/// @param df The degrees of freedom.
/// @return The tail.
Tail tiny_tail(const Point &p, double df) {
    const DoubleDouble log_a = fast_log_dd({.hi = df, .lo = 0}) - log_two;
    DoubleDouble log_e1{};
    if (p.z <= alternating_end) {
        log_e1 = fast_log_dd(-(p.log_z + euler_gamma + alternating_sum(0, p.z)));
    } else {
        const Fraction f{.a = 0, .difference = {.hi = p.z, .lo = 0}};
        log_e1 = -fast_log_dd(fraction(f)) - p.z;
    }
    return {.log = log_a + log_e1, .upper = true};
}

/// Return one tail's log at x > 0 (finite) and df, by the method of its
/// region.
/// @param p The point.
/// @param df The degrees of freedom.
/// @return The tail.
Tail tail(const Point &p, double df) {
    if (p.tiny) {
        return tiny_tail(p, df);
    }
    if (p.a < small_shape) {
        return p.z <= alternating_end ? alternating_tail(p) : fraction_tail(p);
    }
    if (p.a < temme_from) {
        return p.z < p.a + 1 ? series_tail(p) : fraction_tail(p);
    }
    if (p.a_phi.hi <= temme_phi * p.a) {
        return temme_tail(p);
    }
    return p.z < p.a ? series_tail(p) : fraction_tail(p);
}

/// Answer a forward kind at x above 0 and finite.
/// @param kind What it gives.
/// @param x The value.
/// @param df The degrees of freedom.
/// @return The answer.
double forward(Kind kind, double x, double df) {
    const Point p = point(x, df);
    const auto log_density = [&] { return p.log_prefix - (p.log_z + log_two); };
    switch (kind) {
    case Kind::pdf:
        return to_double(exp_extended(log_density()));
    case Kind::logpdf:
        return to_double(log_density());
    case Kind::cdf:
        return to_double(tail_value(tail(p, df), false));
    case Kind::logcdf:
        return to_double(tail_log(tail(p, df), false));
    case Kind::sf:
        return to_double(tail_value(tail(p, df), true));
    case Kind::logsf:
        return to_double(tail_log(tail(p, df), true));
    case Kind::ppf:
    case Kind::isf:
        break; // inverse()'s
    }
    return std::numeric_limits<double>::quiet_NaN();
}

/// Return log Γ(a) in double, a > 0, for the inverses' start alone.
/// @param a The shape.
/// @return log Γ(a), roughly.
double rough_log_gamma(double a) {
    if (a < stirling_from) {
        return to_double(log_gamma_1p(a)) - std::log(a);
    }
    constexpr double twelve = 12; // Stirling's first term, 1/(12a)
    return ((a - half) * std::log(a)) - a + half_log_two_pi.hi + (1 / (twelve * a));
}

/// Return e^log_x within the doubles above 0.
/// @param log_x The log.
/// @return e^log_x, at least the least double and at most the largest.
double clamped_exp(double log_x) {
    const double most = std::numeric_limits<double>::max();
    return log_x >= std::log(most)
               ? most
               : std::max(std::exp(log_x), std::numeric_limits<double>::denorm_min());
}

/// Return Didonato and Morris's first approximation of the inverse
/// incomplete gamma (Boost's find_inverse_gamma, no root finding of its
/// own: often 10 digits, so one or two Newton steps follow), as x, where it
/// is above 0 and finite.
/// @param lower Whether the target is the lower tail.
/// @param r The target, in (0, ½].
/// @param a The shape, at least tiny_shape.
/// @return x, or nothing.
std::optional<double> first_guess(bool lower, double r, double a) {
    bool ten_digits = false;
    // NOLINTNEXTLINE(misc-include-cleaner): gamma.hpp's, from its detail header
    const double z = boost::math::detail::find_inverse_gamma<double>(
        a, lower ? r : 1 - r, lower ? 1 - r : r, Policy(), &ten_digits);
    if (z > 0 && z <= std::numeric_limits<double>::max() / 2) {
        return std::max(2 * z, std::numeric_limits<double>::denorm_min());
    }
    return std::nullopt;
}

/// Return Wilson and Hilferty's x = df (1 − c ± z √c)³, c = 2/(9 df), z
/// the normal's quantile of r, for a ≥ 1 where its base is past 0.05.
/// @param lower Whether the target is the lower tail.
/// @param r The target, in (0, ½].
/// @param df The degrees of freedom.
/// @return x, or nothing.
std::optional<double> cube_guess(bool lower, double r, double df) {
    if (df * half < small_shape) {
        return std::nullopt;
    }
    const double z = norm(Kind::isf, r, 0, 1);
    const double c = 2 / (9 * df);
    const double base = 1 - c + ((lower ? -z : z) * std::sqrt(c));
    constexpr double least_base = 0.05;
    if (base <= least_base) {
        return std::nullopt;
    }
    return clamped_exp(std::log(df) + (3 * std::log(base)));
}

/// Return x from the tail's leading term: the lower tail's z^a / Γ(1 + a)
/// solved; below tiny_shape the upper tail's a E1(z) (E1 about e^(−z)/z past
/// 1, −γ − log z below); else the upper tail's z^(a − 1) e^(−z) / Γ(a),
/// iterated four times.
/// @param lower Whether the target is the lower tail.
/// @param r The target, in (0, ½].
/// @param df The degrees of freedom.
/// @return x, above 0 and finite.
double tail_guess(bool lower, double r, double df) {
    const double a = df * half;
    const double least = std::numeric_limits<double>::denorm_min();
    const double log_r = std::log(r);
    if (lower) {
        const double log_z = (log_r + rough_log_gamma(a) + std::log(std::max(a, tiny_shape))) / a;
        return clamped_exp(log_z + std::numbers::ln2);
    }
    if (a < tiny_shape) {
        const double ratio = log_r - (std::log(df) - std::numbers::ln2);
        const double z = ratio < 0 ? -ratio : std::exp(-std::exp(ratio) - euler_gamma.hi);
        return std::max(2 * z, least);
    }
    double z = std::max(1.0, -log_r);
    constexpr int iterations = 4;
    for (int i = 0; i < iterations; ++i) {
        z = std::max(least, -log_r + ((a - 1) * std::log(z)) - rough_log_gamma(a));
    }
    return std::min(2 * z, std::numeric_limits<double>::max());
}

/// Return where the inverses' Newton steps start, x with the target tail
/// about r: first_guess() where it answers, else cube_guess(), else
/// tail_guess(); the bracketed Newton steps make up for any miss.
/// @param lower Whether the target is the lower tail.
/// @param r The target, in (0, ½].
/// @param df The degrees of freedom.
/// @return The start, above 0 and finite.
double start(bool lower, double r, double df) {
    if (df * half >= tiny_shape) {
        if (const auto x = first_guess(lower, r, df * half)) {
            return *x;
        }
    }
    if (const auto x = cube_guess(lower, r, df)) {
        return *x;
    }
    return tail_guess(lower, r, df);
}

/// The inverses' residual at x: the log miss and the step in u = log x.
struct Step {
    double miss; ///< log T − log r: rising with x for the lower tail, falling for the upper.
    double du;   ///< Newton's step in u.
};

/// Return the target tail's miss and Newton's step at x.
/// @param x The point, above 0 and finite.
/// @param df The degrees of freedom.
/// @param lower Whether the target is the lower tail.
/// @param log_r log r.
/// @return The step.
Step step_at(double x, double df, bool lower, DoubleDouble log_r) {
    const Point p = point(x, df);
    const DoubleDouble log_tail = tail_log(tail(p, df), !lower);
    const double miss = to_double(log_tail - log_r);
    // d log T / d log x = ± x f / T = ± D / T.
    const double slope = std::exp(to_double(p.log_prefix - log_tail));
    return {.miss = miss, .du = lower ? -miss / slope : miss / slope};
}

/// Newton's search for the root in x: the bracket the steps have found, and
/// the best iterate (its miss the smallest).
struct Search {
    double below = 0;                                       ///< The root lies above.
    double above = std::numeric_limits<double>::infinity(); ///< And below.
    double best = 0;                                        ///< The best iterate.
    Step best_step{.miss = std::numeric_limits<double>::infinity(), .du = 0}; ///< Its step.

    /// Take in the step at x: the best iterate, and the bracket's side.
    /// @param x The iterate.
    /// @param s Its step.
    void see(double x, const Step &s) {
        if (std::abs(s.miss) < std::abs(best_step.miss) || std::isnan(best_step.miss)) {
            best = x;
            best_step = s;
        }
        // The root is above x where the step goes up.
        if (s.du > 0) {
            below = x;
        } else {
            above = x;
        }
    }

    /// Return the next iterate from x: Newton's step, as x + x du under ¼
    /// and x e^du above (at most e^40); outside the bracket, its halving in u
    /// where both ends are known, else the largest step toward the root;
    /// kept inside the doubles above 0.
    /// @param x The iterate.
    /// @param s Its step.
    /// @return The next iterate.
    [[nodiscard]] double next(double x, const Step &s) const {
        constexpr double small_step = 0.25;
        constexpr double largest_step = 40;
        double to = std::abs(s.du) < small_step
                        ? std::fma(x, s.du, x)
                        : x * std::exp(std::clamp(s.du, -largest_step, largest_step));
        if (to < below || to > above) {
            to = below > 0 && std::isfinite(above)
                     ? std::sqrt(below) * std::sqrt(above)
                     : x * std::exp(s.du > 0 ? largest_step : -largest_step);
        }
        return std::clamp(to, std::numeric_limits<double>::denorm_min(),
                          std::numeric_limits<double>::max());
    }
};

/// Return the answer where the step at x settles it: x itself at no miss;
/// where x is the largest double and the root lies above, ∞ from half an
/// ULP past it and the largest double below that; 0 or the least
/// double where x is the least and the root lies below, as the root rounds;
/// x + x du where du is below 2^-40 (Newton's next error, about du², is
/// beneath the doubles). Else nothing.
/// @param x The iterate.
/// @param s Its step.
/// @return The answer, or nothing.
std::optional<double> settled(double x, const Step &s) {
    constexpr double converged = 0x1p-40;
    if (s.miss == 0) {
        return x;
    }
    if (x == std::numeric_limits<double>::max() && s.du > 0) {
        // The root is about x e^du: ∞ only from half an ULP of the largest
        // double past it (relative 2^-54), as it rounds; else the largest
        // (at df = the largest double, the mean plus a few sd rounds there).
        constexpr double half_ulp = 0x1p-54;
        return s.du < half_ulp ? x : std::numeric_limits<double>::infinity();
    }
    const double least = std::numeric_limits<double>::denorm_min();
    if (x == least && s.du < 0) {
        return s.du < -std::numbers::ln2 ? 0 : least;
    }
    if (std::abs(s.du) < converged) {
        return std::fma(x, s.du, x);
    }
    return std::nullopt;
}

/// Answer ppf or isf at p inside (0, 1): the x where the tail below ½ (the
/// lower for ppf below ½ and isf above it) is r = min(p, 1 − p), 1 − p exact
/// above ½. Newton's method in u = log x on log T against log r from
/// start(), bracketed (Search), at most 200 steps, until settled(): d log T
/// / du is ±D/T, so where it is small (a small shape, the lower tail) the
/// miss's digits, relative to a, carry the answer. Without convergence, the
/// best iterate and its step.
/// @param kind ppf or isf.
/// @param p The probability, inside (0, 1).
/// @param df The degrees of freedom.
/// @return The answer.
double inverse(Kind kind, double p, double df) {
    const bool lower = (kind == Kind::ppf) == (p <= half);
    const double r = p <= half ? p : 1 - p;
    if (lower && df * half < tiny_shape) {
        // P = 1 − a E1(z) ≥ 1 − 2^-70 for every x a double reaches.
        return 0;
    }
    const DoubleDouble log_r = fast_log_dd({.hi = r, .lo = 0});
    constexpr int most_steps = 200;
    double x = start(lower, r, df);
    Search search{.best = x};
    for (int i = 0; i < most_steps; ++i) {
        const Step s = step_at(x, df, lower, log_r);
        search.see(x, s);
        if (const auto answer = settled(x, s)) {
            return *answer;
        }
        const double next = search.next(x, s);
        if (next == x) {
            break;
        }
        x = next;
    }
    const Step &last = search.best_step;
    constexpr double small_step = 0.25;
    return std::isfinite(last.du) && std::abs(last.du) < small_step
               ? std::fma(search.best, last.du, search.best)
               : search.best;
}

} // namespace

double chi2(Kind kind, double x, double df) {
    if (std::isnan(x) || std::isnan(df)) {
        return std::numeric_limits<double>::quiet_NaN();
    }
    require_positive(Family::chi2, kind, "df", df, df_why, df_fix);
    require_probability(Family::chi2, kind, x);
    if (const auto answer = half_line_edge(kind, x, df, limit_at_zero)) {
        return *answer;
    }
    const double answer = is_inverse(kind) ? inverse(kind, x, df) : forward(kind, x, df);
    return checked(Family::chi2, kind, answer, 0, {x, df});
}

} // namespace sq::dist
