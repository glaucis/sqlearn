/// @file
/// Student's t distribution, sqlearn's own within 4 ULPs of the exact
/// answer (docs/specs/native-engine-phase-3b.md §2, §4.3): the density from
/// its log in double-double, the tails from the incomplete beta's continued
/// fraction with its power terms in logs, the inverses refined against the
/// tails; every edge answered first.
///
/// With w = x²/ν, a = ν/2 and f the density:
/// - log f(x) = log C(ν) − (ν + 1)/2 · log1p(w), C(ν) = Γ(a + ½) / (√(νπ)
///   Γ(a)); log C from Γ's ratio's asymptotic series, raised to a ≥ 10 by
///   its recurrence (log_density_constant), never from log Γ's difference,
///   which cancels at large ν, nor Boost's beta of a, which overflows when ν
///   is below 2.2e-308.
/// - P = P(T > |x|) = ½ I_y(a, ½), y = 1/(1 + w): where w > 1.5/(a + 1),
///   P = f(x) |x| / (2 F_far); nearer 0, P = ½ − Q with Q = ½ I_z(½, a) =
///   f(x) |x| / (2 F_near), z = w/(1 + w). F is Didonato and Morris's
///   continued fraction (BRATIO; Boost's ibeta_fraction2) for I_x(a, b) =
///   x^a y^b / (B(a, b) F), whose terms take y = 1 − x as given, so formed
///   in double-double they lose nothing where x is near 1; its power terms
///   x^a y^b / B(a, b) are f(x) |x|, so log P is log f + log |x| − log 2F
///   in double-double and never underflows: logsf and logcdf are finite
///   wherever their true value is a finite double.
/// - The inverses: Newton's method in log |x|, on log P against log p
///   below a tail of ¼, and on log Q against log(½ − r) from ¼ (Q = ½ −
///   P; near ½ at small ν, P moves by only ν/(4x) of x's change and log P
///   would leave x ill-conditioned by about 1/ν). On the far side at ν ≤
///   0.1, Q comes from I_y(a, ½)'s small-a series, not ½ − P. Started from
///   Boost's quantile or the tail's asymptote (never at 0), the last step's
///   residual from the precise form (every level of F in double-double,
///   exp_dd).
///
/// Measured against mpmath on macOS arm64 (references.py's expressions, 200
/// to 400 bits):
/// - the gate's 11,796 points within 1 ULP;
/// - 20,400 more off its grid, random and dense where the forward kinds are
///   hardest (the fraction's region edge, ν from 1e3 to 1e12 with x to 45, ν
///   from 1e-30 to 0.5 with x to 1e300), within 2 ULPs;
/// - 2,400 inverses near p = ½ and from tails of ¼ (ν from 2^-80 to 1e10;
///   800 of them with ν from 1e-19 to 1e-6 and |p − ½| within the finite
///   answers' band, 367ν), all at 0 ULPs;
/// - ν of 1e14, 1e20 and 1e28 (mpmath at 900 bits) and from 1e32 to the
///   largest double against the normal's limit, within 1 ULP.
/// Its answers use no libm function but frexp, ldexp and nearbyint
/// (exact): libm's exp and log give only the inverses' start and slope,
/// whose last-bit rounding the last step does not carry into the answer;
/// so every place should compute the same. Its cost, an Apple M-series
/// core under load: pdf 0.35 µs, cdf 0.8 µs, ppf 3 µs (Boost's: 0.08, 0.18,
/// 0.36).
#include "dist/policy.hpp" // first: the policy before any distribution

#include "dist/checks.hpp"
#include "dist/dist.hpp"
#include "dist/double_double.hpp"
#include "dist/edges.hpp"

#include <boost/math/distributions/students_t.hpp>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <iterator>
#include <limits>
#include <optional>
#include <string_view>

namespace sq::dist {

namespace {

/// The SQL refusal's reason and fix of t's degrees of freedom.
constexpr auto df_why = "Student's t distribution's degrees of freedom are a positive finite "
                        "number: at 0 or below it has no density, and as they grow without "
                        "bound t becomes the standard normal";
constexpr auto df_fix = "pass degrees of freedom above 0 and finite (a sample of n rows gives "
                        "n - 1, so it needs at least 2 rows); for infinite degrees of freedom, "
                        "t's limit, call sqlearn_norm_* with mean 0 and sd 1";

/// Student's t, with sqlearn's policy: its quantile starts the inverses.
using StudentsT = boost::math::students_t_distribution<double, Policy>;

constexpr double half = 0.5;

/// ½ log(2π) and ½ log π in double-double (mpmath at 50 digits).
constexpr DoubleDouble half_log_two_pi{.hi = 0.9189385332046728, .lo = -3.8782941580672414e-17};
constexpr DoubleDouble half_log_pi{.hi = 0.5723649429247001, .lo = 5.132975581353913e-18};

/// Below these degrees of freedom every tail is ½ to the double: the mass
/// between 0 and any finite x, about ν/4 · log(4(1 + x²/ν)), is below
/// 2^-61 (at most ν · 367 for x up to the largest double), so ½ ± it
/// rounds to ½, and an inverse other than at ½ is infinite.
constexpr double tiny_df = 0x1p-80;

/// From these degrees of freedom on, t's tails at x with x²/ν below 2^-900
/// are the standard normal's (norm()), and so are its inverses (whose |x| is
/// at most 38.5): the two differ by a relative x⁴/(4ν) + O(1/ν), below
/// 2^-776 there (x² < 2^124). There z = x²/(ν + x²) may be subnormal, and
/// the fraction's terms a z would lose its digits.
constexpr double normal_df = 0x1p960;

/// x²/ν below this, at ν from normal_df, is the normal's.
constexpr int normal_w_exponent = -900;

/// From this a = ν/2 on, Γ's ratio is its asymptotic series alone.
constexpr double series_from = 10;

/// Return S(b) = log G(b) + ½ log b, G(b) = Γ(b + ½) / Γ(b + 1), b ≥ 10, in
/// double-double, within 1e-24 (measured against mpmath at 60 digits: the
/// series' truncation, 6e-25 at b = 10, less above): the asymptotic series
/// Σ c_j / b^(2j − 1), c_j = (2^(1 − 2j) − 2) B_2j / (2j (2j − 1)) from
/// Stirling's series with Bernoulli's polynomials (B_k(½) = (2^(1 − k) − 1)
/// B_k), to j = 16; c_1 = −1/8 and c_2 = 1/192 in double-double, the rest
/// in double (their terms below 1.6e-6 of the first).
/// @param b The argument, at least 10.
/// @return S(b).
DoubleDouble gamma_ratio_series(DoubleDouble b) {
    // c_3 to c_16 (mpmath at 60 digits).
    constexpr std::array<double, 14> rest = {
        -0.0015625,
        0.0011858258928571428,
        -0.001681857638888889,
        0.0038341175426136365,
        -0.012819730318509616,
        0.059100405375162764,
        -0.359287374159869,
        2.784861777958117,
        -26.80572169735318,
        313.69655055423146,
        -4386.206601307094,
        72217.54223841867,
        -1382944.5364146587,
        30476443.071718983,
    };
    constexpr DoubleDouble c2{.hi = 0.005208333333333333, .lo = 2.8912057932946783e-19};
    constexpr double c1 = -0.125;
    const DoubleDouble inverse = DoubleDouble{.hi = 1, .lo = 0} / b;
    const DoubleDouble inverse_square = square(inverse);
    double tail = 0;
    for (auto c = rest.rbegin(); c != rest.rend(); ++c) {
        tail = (tail * inverse_square.hi) + *c;
    }
    const DoubleDouble inner = (inverse_square * tail) + c2;
    return inverse * ((inverse_square * inner) + c1);
}

/// Return log C(ν), C(ν) = Γ((ν + 1)/2) / (√(νπ) Γ(ν/2)) the density at 0,
/// in double-double, within about 1e-24 (the series'). With a = ν/2 and
/// G(a) = Γ(a + ½) / Γ(a + 1), C = √ν G(a) / (2√π):
/// - a ≥ 10: log G = −½ log a + S(a), so log C = S(a) − ½ log(2π).
/// - a < 10: G(a) = G(a + n) ∏_{k<n} (a + k + 1)/(a + k + ½), a + n in
///   [10, 11), each factor exact in double-double; log C = ½ log(ν R² /
///   (a + n)) + S(a + n) − log 2 − ½ log π, R the product, ν scaled by
///   2^1000 below 2^-900 so the quotient keeps its digits.
/// For ν below 2^-1021, a = ν/2 rounds in the subnormals; it enters only
/// the factors, each 1 + O(a), which that moves by under 2^-1074.
/// @param nu The degrees of freedom, above 0 and finite.
/// @return log C(ν).
DoubleDouble log_density_constant(double nu) {
    const double a = nu / 2;
    if (a >= series_from) {
        return gamma_ratio_series({.hi = a, .lo = 0}) - half_log_two_pi;
    }
    const int n = static_cast<int>(std::ceil(series_from - a));
    DoubleDouble numerator{.hi = 1, .lo = 0};
    DoubleDouble denominator{.hi = 1, .lo = 0};
    for (int k = 0; k < n; ++k) {
        numerator = numerator * two_sum(a, k + 1.0);
        denominator = denominator * two_sum(a, k + half);
    }
    const DoubleDouble raised = two_sum(a, n);
    constexpr double small = 0x1p-900;
    constexpr int lift = 1000;
    const bool lifted = nu < small;
    const double nu_lifted = lifted ? std::ldexp(nu, lift) : nu;
    const DoubleDouble ratio = numerator / denominator;
    DoubleDouble log_quotient = fast_log_dd((square(ratio) * nu_lifted) / raised);
    if (lifted) {
        log_quotient = log_quotient - (log_two * static_cast<double>(lift));
    }
    return (log_quotient * half) + gamma_ratio_series(raised) - log_two - half_log_pi;
}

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
/// @return The fraction below `from`.
double lentz_tail(const Fraction &f, int from) {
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
            return value;
        }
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

/// How F is evaluated: the everyday form, or the inverses' last residual.
enum class Precision : std::uint8_t {
    everyday, ///< Within about 0.1ε: two levels in double-double over Lentz's tail.
    precise,  ///< Within about 1e-24: backward, the top twelve levels in double-double.
};

/// The fraction's levels in double-double, everyday.
constexpr int everyday_levels = 2;
/// The fraction's levels in double-double, precise.
constexpr int precise_levels = 12;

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
DoubleDouble fraction(const Fraction &f, Precision precision) {
    if (precision == Precision::everyday) {
        DoubleDouble value{.hi = lentz_tail(f, everyday_levels), .lo = 0};
        for (int m = everyday_levels; m > 0; --m) {
            value = beta_dd(f, m - 1) + (alpha_dd(f, m) / value);
        }
        return value;
    }
    constexpr int margin = 10;
    const int depth = (2 * converged_level(f)) + margin;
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

/// t at |x| > 0 and ν: the log density and the incomplete beta's arguments.
struct Point {
    DoubleDouble log_density; ///< log f(x).
    DoubleDouble y;           ///< ν / (ν + x²) = 1/(1 + w).
    DoubleDouble z;           ///< x² / (ν + x²) = w/(1 + w).
    DoubleDouble log1p_w;     ///< log(1 + w) = −log y.
    bool far;                 ///< Whether the far tail's fraction converges.
    bool normal;              ///< Whether the tails are the normal's (normal_df).
};

/// Return t's log density and the incomplete beta's arguments at |x| and ν,
/// all in double-double. w = x²/ν is formed from the mantissas, so neither
/// x² nor the quotient overflows or underflows first: w = m 2^k, m =
/// m_x²/m_ν. Past w = 2^1000, log1p(w) is log m + k log 2 (the 1/w left
/// out, below 2^-1000); below 2^-1000, (ν + 1)/2 · log1p(w) is (x²/2)(1 +
/// 1/ν) for ν ≥ 1 (else ((ν + 1)/2) w, below 2^-999), so a subnormal w loses
/// nothing; between, log1p_dd(w).
/// @param ax |x|, above 0 and finite.
/// @param nu The degrees of freedom, above 0 and finite.
/// @param log_c log C(ν).
/// @return The point.
Point point(double ax, double nu, DoubleDouble log_c) {
    const double a = nu / 2;
    int x_exponent = 0;
    int nu_exponent = 0;
    const double x_mantissa = std::frexp(ax, &x_exponent);
    const double nu_mantissa = std::frexp(nu, &nu_exponent);
    const DoubleDouble w_mantissa = two_prod(x_mantissa, x_mantissa) / nu_mantissa;
    const int k = (2 * x_exponent) - nu_exponent;
    const DoubleDouble half_df_plus = two_sum(nu, 1) * half;
    const DoubleDouble one{.hi = 1, .lo = 0};
    constexpr double far_edge = 1.5;
    constexpr int outside = 1000;
    Point p{};
    p.normal = nu >= normal_df && k < normal_w_exponent;
    DoubleDouble exponent{};
    if (k > outside) {
        p.log1p_w = fast_log_dd(w_mantissa) + (log_two * static_cast<double>(k));
        exponent = half_df_plus * p.log1p_w;
        p.y = scaled(one / w_mantissa, -k);
        p.z = one - p.y;
        p.far = true; // w > 2^1000 > 1.5/(a + 1) for every a.
    } else if (k < -outside) {
        const DoubleDouble w = scaled(w_mantissa, k);
        p.log1p_w = w;
        exponent = nu >= 1 ? (two_prod(ax, ax) * half) * (1 + (1 / nu)) : half_df_plus * w;
        p.z = w;
        p.y = one - w;
        p.far = (k + std::log2(w_mantissa.hi) + std::log2(a + 1)) > std::log2(far_edge);
    } else {
        const DoubleDouble w = scaled(w_mantissa, k);
        p.log1p_w = log1p_dd(w);
        exponent = half_df_plus * p.log1p_w;
        const DoubleDouble one_plus = w + 1.0;
        p.y = one / one_plus;
        p.z = w / one_plus;
        p.far = w.hi * (a + 1) > far_edge;
    }
    p.log_density = log_c - exponent;
    return p;
}

/// The tails at |x| > 0.
struct Tails {
    DoubleDouble upper;       ///< P = P(T > |x|).
    DoubleDouble log_upper;   ///< log P.
    DoubleDouble lower;       ///< 1 − P.
    double ratio;             ///< P / (|x| f(x)): the inverses' slope's reciprocal.
    DoubleDouble log_central; ///< log Q, Q = ½ − P = P(0 < T < |x|) (central_tails()).
    double central_ratio;     ///< Q / (|x| f(x)).
};

/// Up to this a = ν/2, Q on the far side comes from small_a_central().
constexpr double small_a = 0.05;

/// Return log(G(a)/√π), G(a) = Γ(a + ½)/Γ(a + 1), a ≤ 0.05, in
/// double-double with its digits relative to itself (about −2a log 2):
/// its Taylor series Σ d_k a^k, d_1 = −2 log 2, d_k = (−1)^k (2^k − 2)
/// ζ(k)/k from ψ^(k−1)(½) − ψ^(k−1)(1), to k = 25 (the next term below
/// 1e-26 of it at a = 0.05; measured against mpmath: 5e-27); d_1 to d_3 in
/// double-double.
/// @param a The argument, at most 0.05.
/// @return log(G(a)/√π).
DoubleDouble log_small_gamma_ratio(double a) {
    // d_4 to d_25 (mpmath at 50 digits).
    constexpr std::array<double, 22> rest = {
        3.7881313179889835, -6.22156653086022,   10.512544973839308, -18.150286992874612,
        31.87945605928473,  -56.780475593477995, 102.301645578063,   -186.0919190803662,
        341.2506231957703,  -630.0773094089744,  1170.2145262106094, -2184.466816943389,
        4095.9375942242555, -7710.058882793788,  14563.500037382837, -27594.0526552217,
        52428.75001498929,  -99864.33334285778,  190650.13636970092, -364722.0434821298,
        699050.6250024727,  -1342177.240001583,
    };
    constexpr DoubleDouble d1{.hi = -1.3862943611198906, .lo = -4.638093627692599e-17};
    constexpr DoubleDouble d2{.hi = 1.6449340668482264, .lo = 3.040672350398476e-17};
    constexpr DoubleDouble d3{.hi = -2.4041138063191885, .lo = -9.751782020759064e-17};
    double tail = 0;
    for (auto d = rest.rbegin(); d != rest.rend(); ++d) {
        tail = (tail + *d) * a;
    }
    const DoubleDouble a_dd{.hi = a, .lo = 0};
    return ((((DoubleDouble{.hi = tail, .lo = 0} + d3) * a_dd + d2) * a_dd) + d1) * a_dd;
}

/// Return e^v − 1 in double-double for |v| < ¼: Taylor's series to v^20/20!
/// (the next term below 1e-34), keeping a small v's digits.
/// @param v The exponent, |v| < ¼.
/// @return e^v − 1.
DoubleDouble expm1_small(DoubleDouble v) {
    constexpr int terms = 20;
    DoubleDouble sum{.hi = 1, .lo = 0};
    for (int n = terms; n > 1; --n) {
        sum = ((sum * v) / static_cast<double>(n)) + 1.0;
    }
    return sum * v;
}

/// Return log Q on the far side for a ≤ 0.05, where ½ − P would lose Q's
/// digits (Q is about (ν/4) log(4(1 + w)), P about ½): Q = (1 − I_y(a,
/// ½))/2 with I_y(a, ½) = y^a G(a)/√π · (1 + a S), S = Σ_{n≥1} (½)_n/n! ·
/// y^n/(a + n) (DLMF 8.17.7), y below 0.42 there; log I = −a log1p(w) +
/// log(G(a)/√π) + log1p(a S), each with its digits, and 1 − I = −expm1(log
/// I). S's first 12 terms in double-double, the rest in double (each below
/// 2e-5 of the sum), to a term below 1e-24 of it.
/// @param a ν/2, at most 0.05.
/// @param p The point.
/// @return log Q.
DoubleDouble small_a_central(double a, const Point &p) {
    constexpr int exact_terms = 12;
    constexpr int most_terms = 400;
    constexpr double negligible = 1e-24;
    DoubleDouble power{.hi = 1, .lo = 0}; // (½)_n/n! · y^n
    DoubleDouble sum{.hi = 0, .lo = 0};
    double tail = 0;
    double power_double = 0;
    for (int n = 1; n < most_terms; ++n) {
        const double level = n;
        if (n <= exact_terms) {
            power = (power * p.y) * ((level - half) / level);
            sum = sum + (power / two_sum(a, level));
            power_double = to_double(power);
        } else {
            power_double *= p.y.hi * ((level - half) / level);
            const double term = power_double / (a + level);
            tail += term;
            if (term < negligible * sum.hi) {
                break;
            }
        }
    }
    sum = sum + tail;
    const DoubleDouble log_i = log_small_gamma_ratio(a) - (p.log1p_w * a) + log1p_dd(sum * a);
    constexpr double small_exponent = 0.25;
    const DoubleDouble complement = std::abs(log_i.hi) < small_exponent
                                        ? -expm1_small(log_i)
                                        : DoubleDouble{.hi = 1, .lo = 0} - exp_dd(log_i);
    return fast_log_dd(complement * half);
}

/// Return the tails at |x| > 0 (point() at it), ν at least tiny_df.
/// @param ax |x|.
/// @param nu The degrees of freedom.
/// @param p The point.
/// @param precision How the fraction is evaluated, and the exponential
/// (exp_extended everyday, within 5e-19; exp_dd precise, 1e-31).
/// @param central Whether log Q is wanted too (the inverses near ½).
/// @return The tails.
Tails tails(double ax, double nu, const Point &p, Precision precision, bool central = false) {
    const double a = nu / 2;
    const auto exp = [precision](DoubleDouble v) {
        return precision == Precision::precise ? exp_dd(v) : exp_extended(v);
    };
    const DoubleDouble log_power_terms = p.log_density + fast_log_dd({.hi = ax, .lo = 0}) - log_two;
    Tails t{};
    if (p.far) {
        const Fraction f{.a = a, .b = half, .x = p.y, .y = p.z};
        const DoubleDouble fract = fraction(f, precision);
        t.log_upper = log_power_terms - fast_log_dd(fract);
        t.upper = exp(t.log_upper);
        t.lower = DoubleDouble{.hi = 1, .lo = 0} - t.upper;
        t.ratio = 1 / (2 * to_double(fract));
        if (central) {
            t.log_central = a <= small_a ? small_a_central(a, p)
                                         : fast_log_dd(DoubleDouble{.hi = half, .lo = 0} - t.upper);
        }
    } else {
        const Fraction f{.a = half, .b = a, .x = p.z, .y = p.y};
        t.log_central = log_power_terms - fast_log_dd(fraction(f, precision));
        const DoubleDouble q = exp(t.log_central);
        t.upper = DoubleDouble{.hi = half, .lo = 0} - q;
        t.lower = q + half;
        t.log_upper = fast_log_dd(t.upper);
        t.ratio = std::exp(to_double(t.log_upper - p.log_density) - std::log(ax));
    }
    if (central) {
        t.central_ratio = std::exp(to_double(t.log_central - p.log_density) - std::log(ax));
    }
    return t;
}

/// Answer cdf, logcdf, sf or logsf at a finite x.
/// @param kind What it gives.
/// @param x The value, finite.
/// @param nu The degrees of freedom, above 0 and finite.
/// @param log_c log C(ν).
/// @return The answer.
double tail_answer(Kind kind, double x, double nu, DoubleDouble log_c) {
    const double ax = std::abs(x);
    const bool logged = kind == Kind::logcdf || kind == Kind::logsf;
    if (ax == 0 || nu < tiny_df) {
        return logged ? -to_double(log_two) : half;
    }
    const Point p = point(ax, nu, log_c);
    if (p.normal) {
        return norm(kind, x, 0, 1);
    }
    const Tails t = tails(ax, nu, p, Precision::everyday);
    // The upper tail P: sf above 0, cdf below.
    const bool upper = (kind == Kind::sf || kind == Kind::logsf) == (x > 0);
    if (!logged) {
        return to_double(upper ? t.upper : t.lower);
    }
    return to_double(upper ? t.log_upper : log1p_dd(-t.upper));
}

/// Answer pdf, logpdf, cdf, logcdf, sf or logsf at a finite x.
/// @param kind What it gives.
/// @param x The value, finite.
/// @param nu The degrees of freedom, above 0 and finite.
/// @return The answer.
double forward(Kind kind, double x, double nu) {
    const DoubleDouble log_c = log_density_constant(nu);
    if (kind != Kind::pdf && kind != Kind::logpdf) {
        return tail_answer(kind, x, nu, log_c);
    }
    const double ax = std::abs(x);
    const DoubleDouble log_f = ax == 0 ? log_c : point(ax, nu, log_c).log_density;
    return kind == Kind::pdf ? to_double(exp_extended(log_f)) : to_double(log_f);
}

/// Return where the inverses' Newton steps start, for the upper tail r
/// below ½: the tail's asymptote where x² is past e^40 times ν and 1
/// (P ≈ C ν^((ν+1)/2) |x|^(−ν) / ν, so log |x| = (log C + ((ν − 1)/2) log ν
/// − log r) / ν; the largest double past it), else Boost's quantile.
/// @param r The upper tail, inside (0, ½).
/// @param nu The degrees of freedom, at least tiny_df.
/// @param log_c log C(ν).
/// @return The start, above 0.
double start(double r, double nu, DoubleDouble log_c) {
    constexpr double far = 40;
    const double log_nu = std::log(nu);
    const double log_x = (to_double(log_c) + (((nu - 1) / 2) * log_nu) - std::log(r)) / nu;
    if (std::isfinite(log_x) && (2 * log_x) - log_nu > far && 2 * log_x > far) {
        const double top = std::log(std::numeric_limits<double>::max());
        return log_x >= top ? std::numeric_limits<double>::max() : std::exp(log_x);
    }
    return -boost::math::quantile(StudentsT(nu), r);
}

/// Which tail the inverses solve for.
enum class Target : std::uint8_t {
    upper,   ///< log P = log r, for r below ¼: P moves with x by its own size.
    central, ///< log Q = log(½ − r), for r from ¼: near ½, P = ½ − Q moves by
             ///< only Q's change, ν/(4x) for small ν, so log P would leave
             ///< x ill-conditioned by about 1/ν; log Q's condition is O(1).
};

/// The inverses' residual at x: the log miss and the step in u = log x.
struct Step {
    double miss; ///< log P − log r, or log Q − log q.
    double du;   ///< Newton's step in u.
};

/// Return Newton's step in u = log x toward the target at x.
/// @param x The point, above 0.
/// @param nu The degrees of freedom.
/// @param log_c log C(ν).
/// @param target Which tail.
/// @param log_goal log r, or log(½ − r).
/// @param precision How the tails are evaluated.
/// @return The miss and the step (∓ the largest step where the miss is
/// infinite).
Step step_at(double x, double nu, DoubleDouble log_c, Target target, DoubleDouble log_goal,
             Precision precision) {
    constexpr double largest_step = 40;
    const bool central = target == Target::central;
    const Tails t = tails(x, nu, point(x, nu, log_c), precision, central);
    // P falls as x grows, Q rises.
    const double miss = to_double((central ? t.log_central : t.log_upper) - log_goal);
    double du = central ? -miss * t.central_ratio : miss * t.ratio;
    if (!std::isfinite(du)) {
        du = central ? -std::copysign(largest_step, miss) : std::copysign(largest_step, miss);
    }
    return {.miss = miss, .du = du};
}

/// Return the x where the target's tail meets its goal, by Newton's method
/// in u = log x from `x`: a step of under ¼ taken as x + x du, larger ones
/// as x e^du (at most e^40); at most 100 steps, to |du| below 1e-15, the
/// best kept; ∞ when even the largest double falls short.
/// @param x The start, above 0.
/// @param nu The degrees of freedom, at least tiny_df.
/// @param log_c log C(ν).
/// @param target Which tail.
/// @param log_goal log r, or log(½ − r).
/// @return The best x, or ∞.
double newton(double x, double nu, DoubleDouble log_c, Target target, DoubleDouble log_goal) {
    constexpr double most = std::numeric_limits<double>::max();
    double best = x;
    double best_miss = std::numeric_limits<double>::infinity();
    constexpr int most_steps = 100;
    constexpr double converged = 1e-15;
    constexpr double small_step = 0.25;
    constexpr double largest_step = 40;
    for (int step = 0; step < most_steps; ++step) {
        const Step s = step_at(x, nu, log_c, target, log_goal, Precision::everyday);
        if (std::abs(s.miss) < best_miss) {
            best_miss = std::abs(s.miss);
            best = x;
        }
        if (x == most && s.du > 0) {
            return std::numeric_limits<double>::infinity();
        }
        if (std::abs(s.du) < converged) {
            break;
        }
        const double next = std::abs(s.du) < small_step
                                ? std::fma(x, s.du, x)
                                : x * std::exp(std::clamp(s.du, -largest_step, largest_step));
        if (next == x || !(next > 0)) {
            break;
        }
        x = std::min(next, most);
    }
    return best;
}

/// Return where the central target's Newton steps start, q = ½ − r in
/// (0, ¼]: for a ≤ 0.05 and 4q/ν past 2, Q's small-ν form (ν/4) log(4(1 +
/// x²/ν)) solved, log x = (log ν + 4q/ν − log 4)/2 (the largest double past
/// it); else Boost's quantile where it is above 0; else q/C(ν), the density
/// at 0's line (Boost answers −0 within about 1e-5 of ½).
/// @param q ½ − r.
/// @param r The upper tail.
/// @param nu The degrees of freedom.
/// @param log_c log C(ν).
/// @return The start, above 0.
double central_start(double q, double r, double nu, DoubleDouble log_c) {
    const double a = nu / 2;
    constexpr double four = 4;
    constexpr double steep = 2;
    if (a <= small_a && four * q / nu > steep) {
        const double log_x = (std::log(nu) + (four * q / nu) - std::log(four)) / 2;
        const double top = std::log(std::numeric_limits<double>::max());
        return log_x >= top ? std::numeric_limits<double>::max() : std::exp(log_x);
    }
    const double boost = -boost::math::quantile(StudentsT(nu), r);
    return boost > 0 ? boost : q / std::exp(to_double(log_c));
}

/// Answer ppf or isf at p inside (0, 1): x with P(T > x) = r, the tail p
/// (or 1 − p, exact, above ½). Below r = ¼, newton() on log P from start();
/// from ¼, on log Q against log(½ − r) (exact by Sterbenz) from
/// central_start(). Then one step with the precise residual, which carries
/// the answer past the everyday form's 0.1ε where x's condition is large.
/// @param kind ppf or isf.
/// @param p The probability, inside (0, 1).
/// @param nu The degrees of freedom, above 0 and finite.
/// @return The answer.
double inverse(Kind kind, double p, double nu) {
    if (p == half) {
        return 0;
    }
    // ppf below ½ and isf above it are in the lower tail.
    const double sign = (kind == Kind::ppf) == (p < half) ? -1 : 1;
    if (nu < tiny_df) {
        return sign * std::numeric_limits<double>::infinity();
    }
    if (nu >= normal_df) {
        return norm(kind, p, 0, 1);
    }
    const double r = p < half ? p : 1 - p;
    const DoubleDouble log_c = log_density_constant(nu);
    constexpr double quarter = 0.25;
    const Target target = r < quarter ? Target::upper : Target::central;
    const double goal = target == Target::upper ? r : half - r;
    const DoubleDouble log_goal = fast_log_dd({.hi = goal, .lo = 0});
    double x0 = target == Target::upper ? start(r, nu, log_c) : central_start(goal, r, nu, log_c);
    if (!(x0 > 0)) {
        x0 = 1;
    }
    const double x = newton(x0, nu, log_c, target, log_goal);
    if (std::isinf(x)) {
        return sign * x;
    }
    const Step last = step_at(x, nu, log_c, target, log_goal, Precision::precise);
    return sign * std::fma(x, last.du, x);
}

} // namespace

double t(Kind kind, double x, double df) {
    if (std::isnan(x) || std::isnan(df)) {
        return std::numeric_limits<double>::quiet_NaN();
    }
    require_positive(Family::t, kind, "df", df, df_why, df_fix);
    require_probability(Family::t, kind, x);
    if (const auto answer = line_edge(kind, x)) {
        return *answer;
    }
    const double answer = is_inverse(kind) ? inverse(kind, x, df) : forward(kind, x, df);
    return checked(Family::t, kind, answer, -std::numeric_limits<double>::infinity(), {x, df});
}

} // namespace sq::dist
