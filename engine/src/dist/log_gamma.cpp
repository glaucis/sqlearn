/// @file
/// log Γ and its neighbours in double-double (log_gamma.hpp).
#include "dist/log_gamma.hpp"

#include "dist/double_double.hpp"

#include <array>
#include <cmath>
#include <cstdlib>
#include <iterator>

namespace sq::dist {

namespace {

constexpr double half = 0.5;
constexpr DoubleDouble one{.hi = 1, .lo = 0};
constexpr double two = 2;

/// At most this a, log Γ(1 + a) is its Taylor series (log_gamma_1p).
constexpr double taylor_end = 0.2;

/// Above this p/q, log_gamma_star_step takes the two series' difference.
constexpr double step_series = 0x1p-20;

} // namespace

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

DoubleDouble log_gamma_star_step(DoubleDouble q, double p) {
    if (p > step_series * q.hi) {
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
    return ((b - half) * fast_log_dd(b)) - b + half_log_two_pi + log_gamma_star(b);
}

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

DoubleDouble log_gamma_any(double z, DoubleDouble log_z) {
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
