/// @file
/// log Γ and its neighbours in double-double (log_gamma.hpp).
#include "dist/log_gamma.hpp"

#include "dist/double_double.hpp"

#include <array>
#include <cmath>
#include <cstdlib>
#include <iterator>
#include <optional>

namespace sq::dist {

namespace {

constexpr double half = 0.5;
constexpr DoubleDouble one{.hi = 1, .lo = 0};
constexpr double two = 2;

/// At most this a, log Γ(1 + a) is its Taylor series (log_gamma_1p).
constexpr double taylor_end = 0.05;

/// Above this p/q, log_gamma_star_step takes the two series' difference.
constexpr double step_series = 0x1p-20;

} // namespace

namespace {

/// From this argument on, Stirling's series is evaluated as it is; below,
/// the argument is raised to it by Γ's recurrence: at 20 the series'
/// first term left out (j = 17) is below 5e-35, at 10 it was 1.5e-24.
constexpr double series_from = 20;

/// Return log Γ*(b) for b ≥ series_from by Stirling's series to j = 16:
/// its first six coefficients in double-double (each term from the seventh
/// on is below 8e-20 at 20, so a double's rounding of them is below 1e-35),
/// the rest by Horner's rule in double.
/// @param b The argument, at least series_from.
/// @return log Γ*(b).
DoubleDouble stirling_series(DoubleDouble b) {
    // B_2j / (2j (2j − 1)) for j = 1 to 6 in double-double, j = 7 to 16 in
    // double (mpmath at 60 digits).
    constexpr std::array<DoubleDouble, 6> exact = {{
        {.hi = 0.08333333333333333, .lo = 4.625929269271485e-18},
        {.hi = -0.002777777777777778, .lo = 1.0601087908747154e-19},
        {.hi = 0.0007936507936507937, .lo = 6.883823317368282e-22},
        {.hi = -0.0005952380952380953, .lo = 5.36938218754726e-20},
        {.hi = 0.0008417508417508417, .lo = 3.6870174889237694e-20},
        {.hi = -0.0019175269175269176, .lo = 1.0675702776872475e-19},
    }};
    constexpr std::array<double, 10> rest = {
        0.00641025641025641, -0.029550653594771242, 0.17964437236883057, -1.3924322169059011,
        13.402864044168393,  -156.84828462600203,   2193.1033333333335,  -36108.77125372499,
        691472.268851313,    -15238221.539407415,
    };
    const DoubleDouble inverse = one / b;
    const DoubleDouble inverse_square = square(inverse);
    double tail = 0;
    for (auto c = rest.rbegin(); c != rest.rend(); ++c) {
        tail = (tail * inverse_square.hi) + *c;
    }
    DoubleDouble sum = DoubleDouble{.hi = tail, .lo = 0} * inverse_square;
    for (auto c = exact.rbegin(); c != exact.rend(); ++c) {
        sum = sum + *c;
        if (c + 1 != exact.rend()) {
            sum = sum * inverse_square;
        }
    }
    return inverse * sum;
}

/// Return how many steps of Γ's recurrence raise b to series_from, and
/// the log of their product b (b + 1) ⋯ (b + n − 1), each factor exact in
/// double-double.
struct Raised {
    int steps;                ///< n.
    DoubleDouble log_product; ///< log(b (b + 1) ⋯ (b + n − 1)).
};

/// Return b's raising to series_from (Raised).
/// @param b The argument, above 0.
/// @return n and the log of the product.
Raised raise(DoubleDouble b) {
    const int n = b.hi >= series_from ? 0 : static_cast<int>(std::ceil(series_from - b.hi));
    DoubleDouble product = one;
    for (int k = 0; k < n; ++k) {
        product = product * (b + static_cast<double>(k));
    }
    return {.steps = n,
            .log_product = n == 0 ? DoubleDouble{.hi = 0, .lo = 0} : fast_log_dd(product)};
}

} // namespace

DoubleDouble log_gamma_star_shift(DoubleDouble q, double d) {
    // Σ_j c_j q^(1 − 2j) e_j, e_j = (1 + r)^(−(2j − 1)) − 1 relative to r:
    // e_1 = −r/(1 + r), e_j = e_(j−1) + g (1 + e_(j−1)), g = (1 + r)^(−2) − 1
    // = expm1(−2 log1p(r)), |2 log1p(r)| ≤ 0.026 here.
    constexpr std::array<DoubleDouble, 16> c = {{
        {.hi = 0.08333333333333333, .lo = 4.625929269271485e-18},
        {.hi = -0.002777777777777778, .lo = 1.0601087908747154e-19},
        {.hi = 0.0007936507936507937, .lo = 6.883823317368282e-22},
        {.hi = -0.0005952380952380953, .lo = 5.36938218754726e-20},
        {.hi = 0.0008417508417508417, .lo = 3.6870174889237694e-20},
        {.hi = -0.0019175269175269176, .lo = 1.0675702776872475e-19},
        {.hi = 0.00641025641025641, .lo = 2.2240044563805217e-19},
        {.hi = -0.029550653594771242, .lo = 4.861760957508855e-19},
        {.hi = 0.17964437236883057, .lo = -6.401600482710946e-19},
        {.hi = -1.3924322169059011, .lo = 1.5837056989230303e-17},
        {.hi = 13.402864044168393, .lo = -6.154114101993966e-16},
        {.hi = -156.84828462600203, .lo = 9.391823141715389e-15},
        {.hi = 2193.1033333333335, .lo = -1.3339255626002948e-13},
        {.hi = -36108.77125372499, .lo = 5.897583353514365e-13},
        {.hi = 691472.268851313, .lo = 2.5585296305158e-11},
        {.hi = -15238221.539407415, .lo = -8.76774522490625e-10},
    }};
    const DoubleDouble r = DoubleDouble{.hi = d, .lo = 0} / q;
    const DoubleDouble g = expm1_small(log1p_dd(r) * -2.0);
    const DoubleDouble inverse = one / q;
    const DoubleDouble inverse_square = square(inverse);
    DoubleDouble e = -(r / (r + 1.0));
    DoubleDouble power = inverse;
    DoubleDouble sum = c.at(0) * power * e;
    for (std::size_t j = 1; j < c.size(); ++j) {
        e = e + (g * (e + 1.0));
        power = power * inverse_square;
        sum = sum + (c.at(j) * power * e);
    }
    return sum;
}

DoubleDouble log_gamma_star(DoubleDouble b) {
    if (b.hi >= series_from) {
        return stirling_series(b);
    }
    // Γ*(b) = Γ*(b + n) + (b + n − ½) log(b + n) − (b − ½) log b − n − log(b
    // ⋯ (b + n − 1)).
    const Raised r = raise(b);
    const DoubleDouble raised = b + static_cast<double>(r.steps);
    return stirling_series(raised) + ((raised - half) * fast_log_dd(raised)) -
           ((b - half) * fast_log_dd(b)) - static_cast<double>(r.steps) - r.log_product;
}

DoubleDouble log_gamma_star_step(DoubleDouble q, double p) {
    if (std::abs(p) > step_series * q.hi) {
        return log_gamma_star(q + p) - log_gamma_star(q);
    }
    // c_j = B_2j / (2j (2j − 1)), j = 1 to 16 (mpmath at 60 digits, as
    // log_gamma_star's): log Γ*(z) = Σ c_j z^(1 − 2j), and its first three
    // derivatives term by term.
    constexpr std::array<double, 16> c = {
        0.08333333333333333,    -0.002777777777777778, 0.0007936507936507937,
        -0.0005952380952380953, 0.0008417508417508417, -0.0019175269175269176,
        0.00641025641025641,    -0.029550653594771242, 0.17964437236883057,
        -1.3924322169059011,    13.402864044168393,    -156.84828462600203,
        2193.1033333333335,     -36108.77125372499,    691472.268851313,
        -15238221.539407415,
    };
    const double z = q.hi;
    const double inverse = 1 / z;
    const double inverse_square = inverse * inverse;
    double power = inverse_square; // z^(−2j)
    double first = 0;
    double second = 0;
    double third = 0;
    for (std::size_t j = 1; j <= c.size(); ++j) {
        const double k = (2.0 * static_cast<double>(j)) - 1; // 2j − 1
        const double term = c.at(j - 1) * power;
        first += -k * term;
        second += k * (k + 1) * term * inverse;
        third += -k * (k + 1) * (k + 2) * term * inverse_square;
        power *= inverse_square;
    }
    constexpr double sixth = 1.0 / 6;
    return two_prod(p, first) + (p * p * ((second * half) + (p * third * sixth)));
}

DoubleDouble log_gamma_large(DoubleDouble b) {
    const Raised r = raise(b);
    const DoubleDouble raised = b + static_cast<double>(r.steps);
    return ((raised - half) * fast_log_dd(raised)) - raised + half_log_two_pi +
           stirling_series(raised) - r.log_product;
}

DoubleDouble log_gamma_1p(double a) {
    if (std::abs(a) <= taylor_end) {
        // (−1)^k ζ(k) / k for k = 2 to 12 in double-double (each term from
        // the 13th on is below 1e-18 at a = 0.05, so a double's rounding of
        // them is below 1e-34), 13 to 31 in double (mpmath at 60 digits).
        constexpr std::array<DoubleDouble, 11> exact = {{
            {.hi = 0.8224670334241132, .lo = 1.520336175199238e-17},
            {.hi = -0.40068563438653143, .lo = 2.250747042487504e-18},
            {.hi = 0.27058080842778454, .lo = 1.1871280107138412e-17},
            {.hi = -0.20738555102867398, .lo = -4.099767328621813e-18},
            {.hi = 0.1695571769974082, .lo = 2.2393851330167238e-18},
            {.hi = -0.1440498967688461, .lo = -9.623140085232555e-18},
            {.hi = 0.12550966952474304, .lo = -2.5214685384672305e-18},
            {.hi = -0.11133426586956469, .lo = -4.643990572582924e-18},
            {.hi = 0.1000994575127818, .lo = 2.6102404859583283e-18},
            {.hi = -0.09095401714582904, .lo = -8.306705457691885e-19},
            {.hi = 0.083353840546109, .lo = 2.963832603652642e-19},
        }};
        constexpr std::array<double, 19> rest = {
            -0.0769325164113522,  0.07143294629536133,   -0.06666870588242046,
            0.06250095514121304,  -0.058823978658684585, 0.055555767627403614,
            -0.05263167937961666, 0.05000004769810169,   -0.047619070330142226,
            0.04545455629320467,  -0.04347826605304026,  0.04166666915034121,
            -0.04000000119214014, 0.03846153903467518,   -0.037037037312989324,
            0.035714285847333355, -0.034482758684919304, 0.03333333336437758,
            -0.03225806453115042,
        };
        double tail = 0;
        for (auto c = rest.rbegin(); c != rest.rend(); ++c) {
            tail = (tail + *c) * a;
        }
        DoubleDouble inner{.hi = tail, .lo = 0};
        for (auto c = exact.rbegin(); c != exact.rend(); ++c) {
            inner = (inner + *c) * a;
        }
        return (inner - euler_gamma) * a;
    }
    const int n = static_cast<int>(std::ceil(stirling_from - a));
    DoubleDouble product = one;
    for (int k = 1; k < n; ++k) {
        product = product * two_sum(a, k);
    }
    return log_gamma_large(two_sum(a, n)) - fast_log_dd(product);
}

namespace {

/// Return log Γ(z) by Taylor's series about 1 or 2 where z is within
/// taylor_end of either (z − 1 and z − 2 exact by Sterbenz): log Γ(1 + δ) =
/// log_gamma_1p(δ), log Γ(2 + δ) = log1p(δ) + log_gamma_1p(δ), with digits
/// relative to the value, which is 0 at both; nothing elsewhere.
/// @param z The argument.
/// @return log Γ(z), or nothing.
std::optional<DoubleDouble> log_gamma_near_one_or_two(double z) {
    if (std::abs(z - 1) <= taylor_end) {
        return log_gamma_1p(z - 1);
    }
    if (std::abs(z - 2) <= taylor_end) {
        const double delta = z - 2;
        return log1p_dd({.hi = delta, .lo = 0}) + log_gamma_1p(delta);
    }
    return std::nullopt;
}

} // namespace

DoubleDouble log_gamma(double a) {
    if (const auto near = log_gamma_near_one_or_two(a)) {
        return *near;
    }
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

DoubleDouble log_gamma_any(double z, DoubleDouble log_z) {
    if (const auto near = log_gamma_near_one_or_two(z)) {
        return *near;
    }
    if (z >= stirling_from) {
        return log_gamma_large({.hi = z, .lo = 0});
    }
    const int n = static_cast<int>(std::ceil(stirling_from - z));
    DoubleDouble product = one;
    for (int k = 1; k < n; ++k) {
        product = product * two_sum(z, k);
    }
    return log_gamma_large(two_sum(z, n)) - log_z - fast_log_dd(product);
}

DoubleDouble digamma(double q) {
    // B_2k / (2k) for k = 2 to 12 (mpmath at 40 digits); k = 1's, 1/12, in
    // double-double.
    constexpr std::array<double, 11> rest = {
        -0.008333333333333333, 0.003968253968253968, -0.004166666666666667, 0.007575757575757576,
        -0.021092796092796094, 0.08333333333333333,  -0.4432598039215686,   3.0539543302701198,
        -26.456212121212122,   281.4601449275362,    -3607.510546398046,
    };
    constexpr DoubleDouble twelfth{.hi = 0.08333333333333333, .lo = 4.625929269271485e-18};
    DoubleDouble shift{.hi = 0, .lo = 0};
    DoubleDouble z{.hi = q, .lo = 0};
    if (q < stirling_from) {
        const int n = static_cast<int>(std::ceil(stirling_from - q));
        for (int k = 0; k < n; ++k) {
            shift = shift + (one / two_sum(q, k));
        }
        z = two_sum(q, n);
    }
    const DoubleDouble inverse = one / z;
    const DoubleDouble inverse_square = square(inverse);
    double tail = 0;
    for (auto c = rest.rbegin(); c != rest.rend(); ++c) {
        tail = (tail * inverse_square.hi) + *c;
    }
    const DoubleDouble series = inverse_square * (twelfth + (inverse_square * tail));
    return fast_log_dd(z) - (inverse * half) - series - shift;
}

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

DoubleDouble expm1_small(DoubleDouble v) {
    constexpr int terms = 20;
    DoubleDouble sum = one;
    for (int n = terms; n > 1; --n) {
        sum = ((sum * v) / static_cast<double>(n)) + 1.0;
    }
    return sum * v;
}

} // namespace sq::dist
