/// @file
/// Fisher's F distribution, sqlearn's own within 4 ULPs of the exact answer
/// (docs/specs/native-engine-phase-3b.md §2, §4.3): the regularised
/// incomplete beta I_y(a, b) at a = dfn/2, b = dfd/2 and y = ρ/(1 + ρ), ρ =
/// dfn x / dfd, with y and w = 1 − y = 1/(1 + ρ) each formed apart in
/// double-double (from ρ's mantissa and exponent, so neither overflows nor
/// underflows first), and the power terms D = y^a w^b / B(a, b) = x f(x) in
/// logs; the inverses by Newton's method on the tails' logs; every edge
/// answered first. No Boost: Boost's F rounded y to a double (sf 7.2e6 ULPs
/// at (142.78; 10, 1e9)), lost its power terms at large degrees of freedom
/// (5.5e5 ULPs near the mean of (1e9, 1e9)), let its log tails go to −∞,
/// and answered NaN or ±28209 with a degrees of freedom of 1e300.
///
/// One tail is computed by the method of its side (tail()), the other from
/// it (tail.hpp); the side is the lower, I_y(a, b), where y < (a + 1)/(a +
/// b + 2), else the upper, I_w(b, a), with p its own parameter:
/// - p at most 1: I_z(p, q)'s power series in logs, each term relative to
///   p, so the complement keeps its digits (series_log); p below 2^-1000 (a
///   subnormal degrees of freedom's half), first order in p, or the two
///   point masses where q is tiny too (first_order_tail).
/// - a and b both from 100, within |λ| ≤ 0.03 min(a, b) of the mean:
///   Didonato and Morris's asymptotic expansion (basym_log), where the
///   fraction would need thousands of levels.
/// - Elsewhere: Didonato and Morris's continued fraction, log T = log D −
///   log F, its top four levels in double-double over Lentz's method, or
///   backward with twelve where Lentz takes more than 16 levels
///   (Precision::adaptive; with t's two levels, 5 ULPs near the mean at
///   min(a, b) of 14; with a switch at 64 levels, 2 at min(a, b) of 100).
/// log D (point()): for a and b both from 10, Stirling's form with a L(μ1)
/// + b L(μ2), μ1 = (x − 1) w, so x near 1 at huge degrees of freedom loses
/// nothing; else a log y + b log w − log Γ(a) + log Γ(b + a) − log Γ(b),
/// the ratio's digits relative to a (log_gamma_ratio). At dfn = 2 the log
/// density is −(b + 1) log1p(ρ) itself, its digits kept where the density
/// is near 1.
/// The inverses: Newton's method in log x on the target tail's log
/// (refine.hpp's NewtonSearch, bracketed), from the tail's leading term or
/// Paulson's normal approximation of F^(1/3) (start()), settled where the
/// step and the miss times the step are both small (the slope is 1e10 and
/// more at huge degrees of freedom); the last step's residual from the
/// precise fraction where the tail came of it.
///
/// Measured against mpmath on macOS arm64 (references.py's expressions, at
/// 200 bits plus log2 of the larger degrees of freedom and again 128 bits
/// higher; near the mean of degrees of freedom from 1e10 to 1e154, where the
/// writer's fraction needs too many terms, by quadrature of the beta
/// density): the gate's 36,968 F points within 1 ULP; 39,828 more off its
/// grid, random and dense where each method is hardest (the selectors'
/// (k − 1, n − k) with n to 1e9 and x from 1e-6 to 1e6, the side switch,
/// the methods' edges at a or b = 1, 10 and 100 and |λ| = 0.03 min(a, b),
/// the mean for degrees of freedom from 100 to 1e154, the tails to the
/// subnormals, degrees of freedom from 1e-300, and inverses at p from the
/// least double to 1 − 2^-53 and near ½), within 1 ULP, 99.9% of them at 0;
/// inverses with degrees of freedom from 1e10 to 1e30, by the quadrature's
/// tail at their neighbours, within 1 ULP. Its answers use no libm function
/// but frexp, ldexp, nearbyint and sqrt (exact or correctly rounded);
/// libm's exp, log and log1p give only the inverses' start and slope and
/// erf's slope over a double-double argument's low part (below 2^-60 of the
/// answer), so every place should compute the same. Its cost, an Apple
/// M-series core under a load of about 140 (t's own pdf took 0.73 µs there,
/// 0.35 at a load of 4): pdf 1.7 to 2.3 µs, cdf 2.2 to 3.8 µs, ppf 7 to 45
/// µs (3.5 Newton steps on average, and a precise last one); Boost's F,
/// beside it: 0.08 to 0.15, 0.2 to 6 and 1.2 to 110 µs (the larger at
/// degrees of freedom from 1e5 near the mean, where sqlearn's is faster).
#include "dist/beta_fraction.hpp"
#include "dist/checks.hpp"
#include "dist/dist.hpp"
#include "dist/double_double.hpp"
#include "dist/edges.hpp"
#include "dist/erf.hpp"
#include "dist/log_gamma.hpp"
#include "dist/refine.hpp"
#include "dist/tail.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdlib>
#include <limits>
#include <numbers>
#include <optional>
#include <string_view>

namespace sq::dist {

namespace {

/// The SQL refusals' reasons and fixes of F's degrees of freedom.
constexpr auto dfn_why = "an F distribution's numerator degrees of freedom are a positive finite "
                         "number: at 0 or below it has no density, and infinite ones spread it "
                         "to nothing";
constexpr auto dfd_why = "an F distribution's denominator degrees of freedom are a positive "
                         "finite number: at 0 or below it has no density, and infinite ones "
                         "spread it to nothing";
constexpr auto df_fix = "pass degrees of freedom above 0 and finite: in an F test, dfn is the "
                        "number of groups less 1 and dfd the number of rows less the number of "
                        "groups, so each needs more groups or more rows; leave out the rows of "
                        "a test that has none (WHERE dfn > 0 AND dfd > 0)";

/// The F density's limit at 0 with 2 numerator degrees of freedom.
constexpr double limit_at_zero = 1;

constexpr double half = 0.5;
constexpr DoubleDouble one{.hi = 1, .lo = 0};

/// Half of a degrees of freedom: the incomplete beta's a = dfn/2 or b =
/// dfd/2, with its log taken from the degrees of freedom themselves (their
/// half rounds in the subnormals) and the degrees of freedom kept for its
/// exact ratios.
struct Half {
    double value;     ///< df/2.
    double df;        ///< df.
    DoubleDouble log; ///< log(df/2), from df.
};

/// Return df's half.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The half.
Half half_of(double df) {
    return {.value = df * half, .df = df, .log = fast_log_dd({.hi = df, .lo = 0}) - log_two};
}

/// Up to this p, the side's tail comes from its power series.
constexpr double series_end = 1;

/// Return log Γ(z) at a double-double z, above 0 and a normal double:
/// log_gamma_large from 10, else log Γ(z + n) − log(z (z + 1) ⋯ (z + n −
/// 1)), each factor in double-double.
/// @param z The argument.
/// @return log Γ(z).
DoubleDouble log_gamma_dd(DoubleDouble z) {
    if (z.hi >= stirling_from) {
        return log_gamma_large(z);
    }
    const int n = static_cast<int>(std::ceil(stirling_from - z.hi));
    DoubleDouble product = z;
    for (int k = 1; k < n; ++k) {
        product = product * (z + static_cast<double>(k));
    }
    return log_gamma_large(z + static_cast<double>(n)) - fast_log_dd(product);
}

/// Return log Γ(q + p) − log Γ(q) in double-double with its digits relative
/// to the difference, however small p is beside q: where p is below q/4,
/// raised to q + n ≥ 10 by the recurrence (each step's log1p(p/(q + k))
/// relative to p), then p log(q + n + p) + (q + n) (log1p(r) − r) − ½
/// log1p(r) + Γ*(q + n + p) − Γ*(q + n), r = p/(q + n), each term relative
/// to p; else the two log Γ's difference, whose error, about 3e-30, is
/// small beside it then.
/// @param q The argument.
/// @param p The step.
/// @return The difference.
DoubleDouble log_gamma_ratio(const Half &q, const Half &p) {
    constexpr double near = 0.25;
    constexpr double tiny = 0x1p-900;
    if (p.value + q.value < tiny) {
        // Γ(z) = 1/z (1 + O(z)) for both arguments: log(q / (q + p)).
        return -log1p_dd(DoubleDouble{.hi = p.df, .lo = 0} / q.df);
    }
    if (p.value >= near * q.value) {
        return log_gamma_dd(two_sum(q.value, p.value)) - log_gamma_any(q.value, q.log);
    }
    const int n =
        q.value < stirling_from ? static_cast<int>(std::ceil(stirling_from - q.value)) : 0;
    // Σ_{k<n} log1p(p/(q + k)): one log of the product of the 1 + p/(q + k)
    // where p is past 1e-10 (q + 10), its error about 1e-31 beside a sum of
    // at least 1e-11; each log1p apart below that.
    constexpr double product_from = 1e-10;
    const bool product = p.value >= product_from * (q.value + stirling_from);
    DoubleDouble steps{.hi = 0, .lo = 0};
    DoubleDouble factors = one;
    for (int k = 0; k < n; ++k) {
        const DoubleDouble ratio = k == 0 ? DoubleDouble{.hi = p.df, .lo = 0} / q.df
                                          : DoubleDouble{.hi = p.value, .lo = 0} /
                                                two_sum(q.value, static_cast<double>(k));
        if (product) {
            factors = factors * (ratio + 1.0);
        } else {
            steps = steps + log1p_dd(ratio);
        }
    }
    if (product && n > 0) {
        steps = fast_log_dd(factors);
    }
    const DoubleDouble raised = two_sum(q.value, static_cast<double>(n));
    const DoubleDouble r = DoubleDouble{.hi = p.value, .lo = 0} / raised;
    const DoubleDouble large = (fast_log_dd(raised + p.value) * p.value) +
                               (raised * log1p_minus(r)) - (log1p_dd(r) * half) +
                               log_gamma_star_step(raised, p.value);
    return large - steps;
}

/// F at x: the incomplete beta's a, b, y = dfn x / (dfn x + dfd) and w = 1
/// − y, each formed apart, and the power terms' log.
struct Point {
    Half a;                 ///< dfn/2.
    Half b;                 ///< dfd/2.
    DoubleDouble y;         ///< ρ/(1 + ρ), ρ = dfn x / dfd.
    DoubleDouble w;         ///< 1/(1 + ρ).
    DoubleDouble log_y;     ///< log y = log ρ − log1p(ρ).
    DoubleDouble log_w;     ///< log w = −log1p(ρ).
    DoubleDouble a_log_y;   ///< a log y.
    DoubleDouble b_log_w;   ///< b log w.
    DoubleDouble log_power; ///< log D, D = y^a w^b / B(a, b) = x f(x) (stirling only).
    bool stirling;          ///< Whether a and b are both at least 10 (log D's Stirling form).
    DoubleDouble mu1;       ///< μ1 = y (a + b)/a − 1 (stirling only).
    DoubleDouble exponent;  ///< a L(μ1) + b L(μ2), at most 0 (stirling only).
};

/// Set the point's y, w, their logs and a log y, b log w: ρ = dfn x / dfd
/// from the three mantissas and exponents (ρ = m 2^e, m in [1, 2)), so it
/// neither overflows nor underflows; the smaller of ρ and 1/ρ, s, gives y
/// and w as s/(1 + s) and 1/(1 + s), log1p(s) by log1p_dd; below 2^-1000,
/// log1p(s) = s and b log1p(ρ) = a x (a log1p(1/ρ) = b/x), whose factors
/// do not underflow.
/// @param p The point, its a and b set.
/// @param x The value, above 0 and finite.
/// @return Whether ρ is at most 1.
bool set_arguments(Point &p, double x) {
    const Half &a = p.a;
    const Half &b = p.b;
    int dfn_exponent = 0;
    int x_exponent = 0;
    int dfd_exponent = 0;
    const double dfn_mantissa = std::frexp(a.df, &dfn_exponent);
    const double x_mantissa = std::frexp(x, &x_exponent);
    const double dfd_mantissa = std::frexp(b.df, &dfd_exponent);
    DoubleDouble rho_mantissa = two_prod(dfn_mantissa, x_mantissa) / dfd_mantissa;
    int e = dfn_exponent + x_exponent - dfd_exponent;
    while (rho_mantissa.hi < 1) {
        rho_mantissa = scaled(rho_mantissa, 1);
        --e;
    }
    const DoubleDouble log_rho = fast_log_dd(rho_mantissa) + (log_two * static_cast<double>(e));
    constexpr int far = -1000;
    const bool small = e < 0 || (e == 0 && rho_mantissa.hi == 1 && rho_mantissa.lo <= 0);
    if (small) {
        const DoubleDouble rho = scaled(rho_mantissa, e);
        DoubleDouble log1p_rho = rho;
        if (e >= far) {
            log1p_rho = log1p_dd(rho);
            const DoubleDouble one_plus = rho + 1.0;
            p.y = rho / one_plus;
            p.w = one / one_plus;
            p.b_log_w = -(log1p_rho * b.value);
        } else {
            p.y = rho;
            p.w = one - rho;
            p.b_log_w = -(two_prod(a.df, x) * half);
        }
        p.log_w = -log1p_rho;
        p.log_y = log_rho - log1p_rho;
        p.a_log_y = p.log_y * a.value;
        return true;
    }
    const DoubleDouble s = scaled(one / rho_mantissa, -e);
    DoubleDouble log1p_s = s;
    if (-e >= far) {
        log1p_s = log1p_dd(s);
        const DoubleDouble one_plus = s + 1.0;
        p.y = one / one_plus;
        p.w = s / one_plus;
        p.a_log_y = -(log1p_s * a.value);
    } else {
        p.y = one - s;
        p.w = s;
        p.a_log_y = -((DoubleDouble{.hi = b.df, .lo = 0} / x) * half);
    }
    p.log_y = -log1p_s;
    p.log_w = -log_rho - log1p_s;
    p.b_log_w = p.log_w * b.value;
    return false;
}

/// Set the point's log D for a and b both at least 10: ½ log(a b / (2π (a +
/// b))) + Γ*(a + b) − Γ*(a) − Γ*(b) + a L(μ1) + b L(μ2), L(μ) = log(1 +
/// μ) − μ, 1 + μ1 = y (a + b)/a, 1 + μ2 = w (a + b)/b (a μ1 + b μ2 = 0,
/// the linear parts cancelled exactly): μ1 = (x − 1) w and μ2 = −(a/b) μ1
/// where ρ ≤ 1, else μ2 = −(1 − 1/x) y and μ1 = −(b/a) μ2, so x near 1 at
/// huge degrees of freedom loses nothing; L by log1p_minus where |μ| ≤ ½,
/// else from a log y (b log w) directly.
/// @param p The point, its arguments set.
/// @param x The value.
/// @param small Whether ρ is at most 1.
void set_stirling_power(Point &p, double x, bool small) {
    const Half &a = p.a;
    const Half &b = p.b;
    const DoubleDouble n_over_d = DoubleDouble{.hi = a.df, .lo = 0} / b.df;
    const DoubleDouble d_over_n = DoubleDouble{.hi = b.df, .lo = 0} / a.df;
    DoubleDouble mu1{};
    DoubleDouble mu2{};
    if (small) {
        mu1 = two_sum(x, -1.0) * p.w;
        mu2 = -(mu1 * n_over_d);
    } else {
        mu2 = -((one - (one / x)) * p.y);
        mu1 = -(mu2 * d_over_n);
    }
    const DoubleDouble a_part = std::abs(mu1.hi) <= half
                                    ? log1p_minus(mu1) * a.value
                                    : p.a_log_y + (log1p_dd(d_over_n) * a.value) - (mu1 * a.value);
    const DoubleDouble b_part = std::abs(mu2.hi) <= half
                                    ? log1p_minus(mu2) * b.value
                                    : p.b_log_w + (log1p_dd(n_over_d) * b.value) - (mu2 * b.value);
    const DoubleDouble sum = two_sum(a.value, b.value);
    p.stirling = true;
    p.mu1 = mu1;
    p.exponent = a_part + b_part;
    p.log_power = ((a.log + b.log - fast_log_dd(sum)) * half) - half_log_two_pi +
                  log_gamma_star(sum) - log_gamma_star({.hi = a.value, .lo = 0}) -
                  log_gamma_star({.hi = b.value, .lo = 0}) + p.exponent;
}

/// Return F's point at x: its arguments (set_arguments), and log D where a
/// and b are both at least 10 (set_stirling_power; the other forms,
/// log_power(), only where they are needed).
/// @param x The value, above 0 and finite.
/// @param a dfn's half.
/// @param b dfd's half.
/// @return The point.
Point point(double x, const Half &a, const Half &b) {
    Point p{};
    p.a = a;
    p.b = b;
    const bool small = set_arguments(p, x);
    if (a.value >= stirling_from && b.value >= stirling_from) {
        set_stirling_power(p, x, small);
    }
    return p;
}

/// Return log D at the point: set_stirling_power's where a and b are both
/// at least 10; else a log y + b log w − log Γ(a) + (log Γ(b + a) − log
/// Γ(b)) where a < 10 (the ratio's digits relative to a, log_gamma_ratio),
/// the same with a and b swapped where b < 10 ≤ a; within about 3e-30 of
/// its largest term.
/// @param p The point.
/// @return log D.
DoubleDouble log_power(const Point &p) {
    if (p.stirling) {
        return p.log_power;
    }
    if (p.a.value < stirling_from) {
        return p.a_log_y + p.b_log_w - log_gamma_any(p.a.value, p.a.log) +
               log_gamma_ratio(p.b, p.a);
    }
    return p.a_log_y + p.b_log_w - log_gamma_any(p.b.value, p.b.log) + log_gamma_ratio(p.a, p.b);
}

/// Return log I_z(p, q) by its power series, p at most series_end: I =
/// z^p / (p B(p, q)) (1 + p S), S = Σ_{n≥1} (1 − q)_n z^n / (n! (p + n)),
/// so log I = p log z + log(Γ(p + q) / (Γ(1 + p) Γ(q))) + log1p(p S), each
/// term with its digits relative to p: I's complement, −expm1(log I),
/// keeps them where I is near 1. S's terms above 1e-4 of the sum in
/// double-double, the rest in double, to one below 1e-33 of it.
/// @param p The side's own parameter.
/// @param q The other.
/// @param z The side's argument, below (p + 1)/(p + q + 2).
/// @param p_log_z p log z.
/// @return log I.
DoubleDouble series_log(const Half &p, const Half &q, DoubleDouble z, DoubleDouble p_log_z) {
    constexpr int most_terms = 100000;
    constexpr double exact_part = 1e-4;
    constexpr double negligible = 1e-33;
    DoubleDouble c = one; // (1 − q)_n z^n / n!
    DoubleDouble sum{.hi = 0, .lo = 0};
    double c_double = 0;
    double tail = 0;
    bool exact = true;
    for (int n = 1; n < most_terms; ++n) {
        const double level = n;
        const double ratio = std::abs((level - q.value) * z.hi / level);
        if (exact) {
            c = c * ((two_sum(level, -q.value) * z) / level);
            const DoubleDouble term = c / two_sum(p.value, level);
            sum = sum + term;
            if (c.hi == 0) {
                break;
            }
            if (ratio < 1 && std::abs(term.hi) < exact_part * std::abs(sum.hi)) {
                exact = false;
                c_double = to_double(c);
            }
        } else {
            c_double *= (level - q.value) * z.hi / level;
            const double term = c_double / (p.value + level);
            tail += term;
            if (ratio < 1 && std::abs(term) <= negligible * std::abs(sum.hi)) {
                break;
            }
        }
    }
    const DoubleDouble s = sum + tail;
    return p_log_z + (log_gamma_ratio(q, p) - log_gamma_1p(p.value)) + log1p_dd(s * p.value);
}

/// Return erfc(u) for 0 ≤ u < 2.5 a double-double: 1 − erf(u), erf at u in
/// double-double (erf_dd at u's high part, within 1e-31, and its slope times
/// the low part); erfc is above 4e-4 there, so the difference keeps all but
/// 12 of its 106 bits.
/// @param u The argument, in [0, 2.5).
/// @return erfc(u).
DoubleDouble erfc_near(DoubleDouble u) {
    constexpr DoubleDouble two_over_root_pi{.hi = 1.1283791670955126, .lo = 1.533545961316588e-17};
    const DoubleDouble erf_u =
        erf_dd(u.hi) + (two_over_root_pi * (std::exp(-u.hi * u.hi) * u.lo)).hi;
    return one - erf_u;
}

/// Return erfc(u) for 2 ≤ u < 25 a double-double: erfc_dd at u's high part
/// (within 2e-31) less its slope, (2/√π) e^(−u²), times the low part.
/// @param u The argument, in [2, 25).
/// @return erfc(u).
DoubleDouble erfc_far(DoubleDouble u) {
    constexpr DoubleDouble two_over_root_pi{.hi = 1.1283791670955126, .lo = 1.533545961316588e-17};
    return erfc_dd(u.hi) - (two_over_root_pi * (std::exp(-u.hi * u.hi) * u.lo)).hi;
}

/// From these a and b on (both), near the mean the tails come from
/// basym_log().
constexpr double basym_from = 100;

/// basym_log() where |λ| = |a μ1| is at most this part of min(a, b).
constexpr double basym_width = 0.03;

/// The most terms of basym_log's expansion (TOMS 708's num, even).
constexpr int basym_most = 20;

/// basym_log's coefficients: TOMS 708's a0, b0, c and d (BASYM).
struct BasymCoefficients {
    std::array<double, basym_most + 1> a0{}; ///< a0.
    std::array<double, basym_most + 1> b0{}; ///< b0.
    std::array<double, basym_most + 1> c{};  ///< c.
    std::array<double, basym_most + 1> d{};  ///< d, the expansion's.

    /// Return v[i].
    /// @param v One of the arrays.
    /// @param i The index, in [0, basym_most].
    /// @return The element.
    static double &at(std::array<double, basym_most + 1> &v, int i) {
        return v.at(static_cast<std::size_t>(i));
    }

    /// Set d[i − 1] for i = n and n + 1 from a0 (BASYM's loop on i).
    /// @param n The step, even, at least 2.
    void step(int n) {
        for (int i = n; i <= n + 1; ++i) {
            const double r = -half * (i + 1.0);
            at(b0, 0) = r * at(a0, 0);
            for (int m = 2; m <= i; ++m) {
                double bsum = 0;
                for (int j = 1; j < m; ++j) {
                    bsum += ((j * r) - (m - j)) * at(a0, j - 1) * at(b0, m - j - 1);
                }
                at(b0, m - 1) = (r * at(a0, m - 1)) + (bsum / m);
            }
            at(c, i - 1) = at(b0, i - 1) / (i + 1.0);
            double dsum = 0;
            for (int j = 1; j < i; ++j) {
                dsum += at(d, i - j - 1) * at(c, j - 1);
            }
            at(d, i - 1) = -(dsum + at(c, i - 1));
        }
    }
};

/// Return log I_z(p, q) below the mean, λ = p − (p + q) z ≥ 0, p and q at
/// least basym_from, by Didonato and Morris's asymptotic expansion for large
/// p and q (BASYM of TOMS 708, as R's toms708.c has it): I = (2/√π) e^(−f)
/// e^(−(Γ*(p) + Γ*(q) − Γ*(p + q))) (J_0 + Σ_n d_n w0^n J_n), f = −(p L(μ1) +
/// q L(μ2)), J_0 = (√π/4) e^(z0²) erfc(z0), z0 = √f, the terms after J_0
/// in double (each below a tenth of it), to one below 1e-20 of the sum; in
/// logs, so a tail past the doubles keeps its log. Its erfc in
/// double-double: erfc_near below z0 = 2 (within 1e-28), erfc_far to 10
/// (2e-31), erfc_scaled's asymptotic series above (3e-19).
/// @param p The side's own parameter.
/// @param q The other.
/// @param f f, at least 0.
/// @return log I.
DoubleDouble basym_log(double p, double q, DoubleDouble f) {
    constexpr double negligible = 1e-20;
    // 2^(−3/2); log(2/√π) and √π/4 (mpmath at 40 digits).
    constexpr double e1 = 0.3535533905932738;
    constexpr DoubleDouble log_e0{.hi = 0.12078223763524522, .lo = 4.1797047492946264e-18};
    constexpr DoubleDouble root_pi_quarter{.hi = 0.443113462726379, .lo = -1.9166466249564497e-17};
    const DoubleDouble z0 = sqrt(f);
    const double z2 = 2 * f.hi;
    const double h = p < q ? p / q : q / p;
    const double r1 = (q - p) / std::max(p, q);
    const double w0 = 1 / std::sqrt(std::min(p, q) * (h + 1));
    const double r0 = 1 / (h + 1);
    BasymCoefficients k;
    constexpr double two_thirds = 2.0 / 3;
    k.a0.at(0) = r1 * two_thirds;
    k.c.at(0) = -half * k.a0.at(0);
    k.d.at(0) = -k.c.at(0);
    // J_0; below z0 = 10, e^(−f) J_0 from erfc in double-double: erfc_near
    // below 2, erfc_dd (its slope over z0's low part) from 2 (erfc_scaled's
    // rational is off by up to 1.8e-16 below 1.5 and 6e-17 above, a 1-ULP
    // answer in two of five near the mean, 2 in one of a hundred); from 10,
    // erfc_scaled's asymptotic series (3e-19).
    constexpr double erf_end = 2;
    constexpr double scaled_from = 10;
    const bool near = z0.hi < scaled_from;
    const DoubleDouble lead = (z0.hi < erf_end ? erfc_near(z0)
                               : near          ? erfc_far(z0)
                                               : erfc_scaled(z0)) *
                              root_pi_quarter;
    double j0 = near ? to_double(lead * exp_extended(f)) : to_double(lead);
    const double first = j0;
    // Each J_n is carried times w0^n (J_n's own w0^n beside d_n), so far from
    // the mean, where z0² is as large as 1e96, J_n (z0²)^n and w0^n do not
    // overflow and underflow apart (0 · inf, NaN, at degrees of freedom of
    // 1e100 and more): the products scale by z2 w0² a step, a few thousandths
    // at most.
    const double step_ratio = z2 * w0 * w0;
    double j1 = e1 * w0; // J_1 w0^1
    double rest = k.d.at(0) * j1;
    double s = 1;
    double hn = 1;
    double znm1 =
        z0.hi / e1 * half * w0 * w0; // z0^(n−1) w0^n at n = 2, as the loop's first uses it
    double zn = z2 * w0 * w0 * w0;   // z0^n w0^(n+1) at n = 2
    for (int n = 2; n <= basym_most; n += 2) {
        const double level = n;
        hn *= h * h;
        BasymCoefficients::at(k.a0, n - 1) = 2 * r0 * ((h * hn) + 1) / (level + 2);
        s += hn;
        BasymCoefficients::at(k.a0, n) = 2 * r1 * s / (level + 3);
        k.step(n);
        j0 = (e1 * znm1) + ((level - 1) * w0 * w0 * j0);
        j1 = (e1 * zn) + (level * w0 * w0 * j1);
        znm1 *= step_ratio;
        zn *= step_ratio;
        const double t0 = BasymCoefficients::at(k.d, n - 1) * j0;
        const double t1 = BasymCoefficients::at(k.d, n) * j1;
        rest += t0 + t1;
        if (std::abs(t0) + std::abs(t1) <= negligible * (first + rest)) {
            break;
        }
    }
    const DoubleDouble correction = log_gamma_star({.hi = p, .lo = 0}) +
                                    log_gamma_star({.hi = q, .lo = 0}) -
                                    log_gamma_star(two_sum(p, q));
    if (near) {
        return log_e0 - correction + fast_log_dd(lead + (exp_extended(-f) * rest));
    }
    return log_e0 - f - correction + fast_log_dd(lead + rest);
}

/// Below this half, a degrees of freedom's half may be rounded in the
/// subnormals (or be 0): its tails come from first_order_tail().
constexpr double subnormal_half = 0x1p-1000;

/// Return the tail of the side whose p is below subnormal_half, its
/// complement 1 − I_z(p, q) to first order in p: p K, K = −(log z + ψ(q) +
/// γ + S0), S0 = Σ_{n≥1} (1 − q)_n z^n / (n! n) (the series at p = 0; the
/// next order is relative p/q, below 2^-100), p K as df K / 2 so p's own
/// rounding is not in it; where q is below 2^-900 as well, the two point
/// masses' p/(p + q) (relative error O(max(p, q) log)).
/// @param p The side's own parameter, below subnormal_half.
/// @param q The other.
/// @param z The side's argument.
/// @param log_z Its log.
/// @param lower Whether the side is the lower tail's.
/// @return The other side's tail, the complement.
Tail first_order_tail(const Half &p, const Half &q, DoubleDouble z, DoubleDouble log_z,
                      bool lower) {
    constexpr double tiny = 0x1p-900;
    if (q.value < tiny) {
        const DoubleDouble share = DoubleDouble{.hi = p.df, .lo = 0} / two_sum(p.df, q.df);
        return {.log = fast_log_dd(share), .upper = lower};
    }
    constexpr int most_terms = 100000;
    constexpr double negligible = 1e-33;
    DoubleDouble c = one;
    DoubleDouble sum{.hi = 0, .lo = 0};
    for (int n = 1; n < most_terms; ++n) {
        const double level = n;
        c = c * ((two_sum(level, -q.value) * z) / level);
        const DoubleDouble term = c / level;
        sum = sum + term;
        const double ratio = std::abs((level - q.value) * z.hi / level);
        if (c.hi == 0 || (ratio < 1 && std::abs(term.hi) <= negligible * std::abs(sum.hi))) {
            break;
        }
    }
    const DoubleDouble k = -(log_z + digamma(q.value) + euler_gamma + sum);
    return {.log = p.log + fast_log_dd(k), .upper = lower};
}

/// Return the smaller tail by basym_log() where a and b are both at least
/// basym_from and |λ| = |a μ1| at most basym_width min(a, b); else nothing.
/// @param pt The point.
/// @return The tail, or nothing.
std::optional<Tail> basym_tail(const Point &pt) {
    const double a = pt.a.value;
    const double b = pt.b.value;
    if (!pt.stirling || std::min(a, b) < basym_from ||
        std::abs(pt.mu1.hi) * a > basym_width * std::min(a, b)) {
        return std::nullopt;
    }
    // λ = −a μ1 ≥ 0: the lower tail is the smaller.
    const bool below = pt.mu1.hi <= 0;
    return Tail{.log = below ? basym_log(a, b, -pt.exponent) : basym_log(b, a, -pt.exponent),
                .upper = !below};
}

/// Return the tail of the side whose method converges (Tail): the lower,
/// I_y(a, b), where y < (a + 1)/(a + b + 2), else the upper, I_w(b, a); by
/// its power series where the side's parameter is at most series_end, else
/// by Didonato and Morris's continued fraction, log D − log F.
/// @param pt The point.
/// @param precision How the fraction is evaluated.
/// @param by_fraction Set true when given and the fraction is used.
/// @return The tail.
Tail tail(const Point &pt, Precision precision, bool *by_fraction = nullptr) {
    if (const auto near_mean = basym_tail(pt)) {
        return *near_mean;
    }
    const double a = pt.a.value;
    const double b = pt.b.value;
    // y < (a + 1)/(a + b + 2), or the same of w where y is near 1 (a + b +
    // 2 and a + 1 may round alike there).
    const bool lower =
        pt.y.hi <= half ? pt.y.hi * (a + b + 2) < a + 1 : pt.w.hi * (a + b + 2) > b + 1;
    const Half &p = lower ? pt.a : pt.b;
    const Half &q = lower ? pt.b : pt.a;
    const DoubleDouble &z = lower ? pt.y : pt.w;
    const DoubleDouble &w = lower ? pt.w : pt.y;
    if (p.value < subnormal_half) {
        return first_order_tail(p, q, z, lower ? pt.log_y : pt.log_w, lower);
    }
    if (p.value <= series_end) {
        return {.log = series_log(p, q, z, lower ? pt.a_log_y : pt.b_log_w), .upper = !lower};
    }
    if (by_fraction != nullptr) {
        *by_fraction = true;
    }
    const Fraction f{.a = p.value, .b = q.value, .x = z, .y = w};
    return {.log = log_power(pt) - fast_log_dd(fraction(f, precision)), .upper = !lower};
}

/// Return log Γ(q + d) − log Γ(q), q ≥ 1 a double-double and |d| ≤ 0.05 of
/// either sign, with its digits relative to d: raised to q + n ≥ 20 by the
/// recurrence (each step's log1p(d/(q + k)) relative to d), then d log(Q +
/// d) + Q (log1p(r) − r) − ½ log1p(r) + Γ*(Q + d) − Γ*(Q), Q = q + n, r =
/// d/Q, each term relative to d (log_gamma_star_shift).
/// @param q The argument, at least 1.
/// @param d The step, |d| at most 0.05.
/// @return The difference.
DoubleDouble log_gamma_step(DoubleDouble q, double d) {
    constexpr double series_from = 20;
    const int n = q.hi < series_from ? static_cast<int>(std::ceil(series_from - q.hi)) : 0;
    DoubleDouble steps{.hi = 0, .lo = 0};
    for (int k = 0; k < n; ++k) {
        steps = steps + log1p_dd(DoubleDouble{.hi = d, .lo = 0} / (q + static_cast<double>(k)));
    }
    const DoubleDouble raised = q + static_cast<double>(n);
    const DoubleDouble r = DoubleDouble{.hi = d, .lo = 0} / raised;
    const DoubleDouble large = (fast_log_dd(raised + d) * d) + (raised * log1p_minus(r)) -
                               (log1p_dd(r) * half) + log_gamma_star_shift(raised, d);
    return large - steps;
}

/// Within this of 1, a's density constant is formed relative to a − 1:
/// log Γ(1 + δ)'s Taylor series keeps its digits relative to δ there
/// (log_gamma_1p); farther out the slope of log f in log x, a − 1, is at
/// least 0.05 and the terms' 1e-30 leaves a band like any zero's.
constexpr double near_one = 0.05;

/// Return c(a) = a log(dfn/dfd) − log B(a, b), a < 10, the constant of
/// log f = (a − 1) log x + c(a) + (a + b) log w. c(1) = 0 exactly (log(1/b) +
/// log Γ(b + 1) − log Γ(b)), so near dfn = 2 it is (a − 1) κ: it is formed
/// as (1 + δ) log1p(δ) − δ log b + (log Γ(b + 1 + δ) −
/// log Γ(b + 1)) − log Γ(1 + δ) within 0.05 of a = 1, δ = a − 1 exact,
/// every term relative to δ (log_gamma_step, log_gamma_1p); formed apart as
/// a log(a/b) and −log B, each a few, their roundings (1e-31) left the zero
/// of log f a band of up to 3e14 ULPs at dfn = 2(1 − 2^-53). Elsewhere a
/// log(a/b) + log Γ(b + a) − log Γ(b) − log Γ(a).
/// @param a dfn's half, below 10.
/// @param b dfd's half.
/// @return c(a).
DoubleDouble density_constant(const Half &a, const Half &b) {
    const double delta = a.value - 1; // exact by Sterbenz within ½ of 1
    if (std::abs(delta) <= near_one) {
        return (log1p_dd({.hi = delta, .lo = 0}) * a.value) - (b.log * delta) +
               log_gamma_step(two_sum(b.value, 1.0), delta) - log_gamma_1p(delta);
    }
    return ((a.log - b.log) * a.value) + log_gamma_ratio(b, a) - log_gamma_any(a.value, a.log);
}

/// Return log f(x) at the point, its digits kept where f is near 1:
/// - dfn = 2: f(x) = w^(b + 1), so −(b + 1) log1p(ρ) itself (f is 1 at 0).
/// - a < 10: (a − 1) log x + c(a) + (a + b) log w, c(a) = a log(dfn/dfd) −
///   log B(a, b) (density_constant, relative to a − 1 near 1), a − 1
///   exact by two_sum and log(dfn/dfd) from the two dfs' logs, so the
///   terms log D − log x left to cancel (about 690 at x = 1e-300) are never
///   formed apart: at dfn one ULP off 2 the log is (a − 1) log x, about
///   1e-13, with its own digits (117,330 ULPs before), and near a zero of
///   log f the terms are a few, within about 2e-30 of themselves (the
///   re-review's measurement over all dfn, 1.8 to 1.9e-30 at F's tangent
///   zeros near dfn 10.597, dfd 1e6).
/// - Else log D − log x (a ≥ 10 keeps a log y whole: a log(dfn/dfd) and
///   a log w would each pass 1e303 at a = 1e300).
/// @param p The point.
/// @param x The value.
/// @return log f(x).
DoubleDouble log_density_at(const Point &p, double x) {
    const Half &a = p.a;
    const Half &b = p.b;
    if (a.df == 2) {
        return p.b_log_w + p.log_w;
    }
    const DoubleDouble log_x = fast_log_dd({.hi = x, .lo = 0});
    if (a.value >= stirling_from) {
        return log_power(p) - log_x;
    }
    const DoubleDouble delta = two_sum(a.value, -1.0);
    return (delta * log_x) + density_constant(a, b) + (p.log_w * a.value) + p.b_log_w;
}

/// Answer a forward kind at x above 0 and finite.
/// @param kind What it gives.
/// @param x The value.
/// @param a dfn's half.
/// @param b dfd's half.
/// @return The answer.
double forward(Kind kind, double x, const Half &a, const Half &b) {
    const Point p = point(x, a, b);
    const auto log_density = [&] { return log_density_at(p, x); };
    switch (kind) {
    case Kind::pdf:
        return to_double(exp_extended(log_density()));
    case Kind::logpdf:
        return to_double(log_density());
    case Kind::cdf:
        return to_double(tail_value(tail(p, Precision::adaptive), false));
    case Kind::logcdf:
        return to_double(tail_log(tail(p, Precision::adaptive), false));
    case Kind::sf:
        return to_double(tail_value(tail(p, Precision::adaptive), true));
    case Kind::logsf:
        return to_double(tail_log(tail(p, Precision::adaptive), true));
    case Kind::ppf:
    case Kind::isf:
        break; // inverse()'s
    }
    return std::numeric_limits<double>::quiet_NaN();
}

/// Return log B(a, b) in double, for the inverses' start alone.
/// @param a dfn's half.
/// @param b dfd's half.
/// @return log B(a, b), roughly.
double rough_log_beta(const Half &a, const Half &b) {
    if (a.value < stirling_from) {
        return to_double(log_gamma_any(a.value, a.log) - log_gamma_ratio(b, a));
    }
    if (b.value < stirling_from) {
        return to_double(log_gamma_any(b.value, b.log) - log_gamma_ratio(a, b));
    }
    // log B = a log x0 + b log y0 − ½ log(a b / (2π (a + b))), x0 = a/(a +
    // b), y0 = b/(a + b), Γ*'s remainders left out.
    const double sum_log = std::log(a.value + b.value);
    return (a.value * (a.log.hi - sum_log)) + (b.value * (b.log.hi - sum_log)) -
           (half * (a.log.hi + b.log.hi - sum_log)) + half_log_two_pi.hi;
}

/// Return e^log_x within the doubles above 0.
/// @param log_x The log.
/// @return e^log_x, at least the least double and at most the largest.
double clamped_exp(double log_x) {
    const double most = std::numeric_limits<double>::max();
    if (!(log_x < std::log(most))) {
        return most;
    }
    return std::max(std::exp(log_x), std::numeric_limits<double>::denorm_min());
}

/// Return where the inverses' Newton steps start, x with the target tail
/// about r: the tail's leading term solved where it puts x far in that
/// tail (the lower tail's y^a / (a B), the upper's w^b / (b B)); else
/// Paulson's normal approximation of F^(1/3) where it has a root; else the
/// leading term's, its side's argument kept at most ½. The bracketed
/// Newton steps make up for any miss.
/// @param lower Whether the target is the lower tail.
/// @param r The target, in (0, ½].
/// @param a dfn's half.
/// @param b dfd's half.
/// @return The start, above 0 and finite.
double start(bool lower, double r, const Half &a, const Half &b) {
    const double log_ratio = b.log.hi - a.log.hi; // log(dfd / dfn)
    const double log_scale = std::log(r) + rough_log_beta(a, b);
    const Half &p = lower ? a : b;
    const Half &q = lower ? b : a;
    // The side's argument z (y or w) from z^p / (p B) = r.
    const double log_z = std::min((log_scale + p.log.hi) / p.value, -std::numbers::ln2);
    const double critical = (p.value + 1) / (p.value + q.value + 2);
    // x = y / w · dfd / dfn.
    const double log_other = std::log1p(-std::exp(log_z));
    const double log_x = lower ? log_z - log_other + log_ratio : log_other - log_z + log_ratio;
    constexpr double far_part = 0.25;
    if (std::exp(log_z) < far_part * critical) {
        return clamped_exp(log_x);
    }
    const double z = norm(lower ? Kind::ppf : Kind::isf, r, 0, 1);
    constexpr double nine = 9;
    const double c1 = 2 / (nine * a.df);
    const double c2 = 2 / (nine * b.df);
    const double big_a = 1 - c2;
    const double big_b = 1 - c1;
    const double denominator = (big_a * big_a) - (z * z * c2);
    const double discriminant =
        (big_a * big_a * big_b * big_b) - (denominator * ((big_b * big_b) - (z * z * c1)));
    if (denominator > 0 && discriminant >= 0) {
        const double u =
            ((big_a * big_b) + std::copysign(std::sqrt(discriminant), z)) / denominator;
        if (u > 0) {
            return clamped_exp(3 * std::log(u));
        }
    }
    return clamped_exp(log_x);
}

/// Return the target tail's miss and Newton's step at x.
/// @param x The point, above 0 and finite.
/// @param a dfn's half.
/// @param b dfd's half.
/// @param lower Whether the target is the lower tail.
/// @param log_r log r.
/// @param precision How the fraction is evaluated.
/// @param by_fraction Set true when given and the tail came of the fraction.
/// @return The step.
NewtonStep step_at(double x, const Half &a, const Half &b, bool lower, DoubleDouble log_r,
                   Precision precision, bool *by_fraction = nullptr) {
    const Point p = point(x, a, b);
    const DoubleDouble log_tail = tail_log(tail(p, precision, by_fraction), !lower);
    const double miss = to_double(log_tail - log_r);
    // d log T / d log x = ± x f / T = ± D / T.
    const double slope = std::exp(to_double(log_power(p) - log_tail));
    return {.miss = miss, .du = lower ? -miss / slope : miss / slope};
}

/// Answer ppf or isf at p inside (0, 1): the x where the tail below ½ (the
/// lower for ppf below ½ and isf above it) is r = min(p, 1 − p), 1 − p exact
/// above ½. Newton's method in u = log x on log T against log r from
/// start(), bracketed (NewtonSearch), at most 200 steps, until settled();
/// its last step's residual from the precise fraction where the tail came
/// of the fraction (the series and the expansion are precise everyday).
/// @param kind ppf or isf.
/// @param p The probability, inside (0, 1).
/// @param a dfn's half.
/// @param b dfd's half.
/// @return The answer.
double inverse(Kind kind, double p, const Half &a, const Half &b) {
    const bool lower = (kind == Kind::ppf) == (p <= half);
    const double r = p <= half ? p : 1 - p;
    const DoubleDouble log_r = fast_log_dd({.hi = r, .lo = 0});
    constexpr int most_steps = 200;
    double x = start(lower, r, a, b);
    NewtonSearch search{.best = x};
    for (int i = 0; i < most_steps; ++i) {
        bool by_fraction = false;
        const NewtonStep s = step_at(x, a, b, lower, log_r, Precision::everyday, &by_fraction);
        search.see(x, s);
        const bool edge = x == std::numeric_limits<double>::max() ||
                          x == std::numeric_limits<double>::denorm_min();
        // A step below 2^-40 settles x only where the miss is small too: the
        // step after it is about miss · du / 2 in u, and at huge degrees of
        // freedom the slope D/T is 1e10 or more, so du is tiny while log T
        // still misses by 2% (25 ULPs at (0.23; 1.6e21, 1.4e27) before).
        constexpr double settles = 0x1p-60;
        const auto answer = settled(x, s);
        if (answer && (edge || std::abs(s.miss * s.du) < settles)) {
            // The series and the expansion are as precise everyday.
            if (s.miss == 0 || edge || !by_fraction) {
                return *answer;
            }
            const NewtonStep last = step_at(x, a, b, lower, log_r, Precision::precise);
            return std::fma(x, last.du, x);
        }
        const double next = search.next(x, s);
        if (next == x) {
            break;
        }
        x = next;
    }
    const NewtonStep &last = search.best_step;
    constexpr double small_step = 0.25;
    return std::isfinite(last.du) && std::abs(last.du) < small_step
               ? std::fma(search.best, last.du, search.best)
               : search.best;
}

} // namespace

double f(Kind kind, double x, double dfn, double dfd) {
    if (std::isnan(x) || std::isnan(dfn) || std::isnan(dfd)) {
        return std::numeric_limits<double>::quiet_NaN();
    }
    require_positive(Family::f, kind, "dfn", dfn, dfn_why, df_fix);
    require_positive(Family::f, kind, "dfd", dfd, dfd_why, df_fix);
    require_probability(Family::f, kind, x);
    if (const auto answer = half_line_edge(kind, x, dfn, limit_at_zero)) {
        return *answer;
    }
    const Half a = half_of(dfn);
    const Half b = half_of(dfd);
    const double answer = is_inverse(kind) ? inverse(kind, x, a, b) : forward(kind, x, a, b);
    return checked(Family::f, kind, answer, 0, {x, dfn, dfd});
}

} // namespace sq::dist
