/// @file
/// The dist group's double-double arithmetic (dist/double_double.hpp): the
/// error-free sum and product exact, checked against Dekker's product by
/// splitting, which uses no fused operation; the operations within their
/// bounds against values known exactly; an overflow ±∞, never NaN.
#include "dist/double_double.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <array>
#include <cmath>
#include <cstdlib>
#include <limits>
#include <string>

namespace {

using sq::dist::DoubleDouble;
using sq::dist::fast_two_sum;
using sq::dist::two_prod;
using sq::dist::two_sum;

/// u, half the machine epsilon: the unit roundoff.
constexpr double u = std::numeric_limits<double>::epsilon() / 2;

/// The double 2^e.
/// @param e The exponent.
/// @return 2^e.
double power_of_two(int e) {
    return std::ldexp(1.0, e);
}

/// Return Dekker's exact product of a and b without std::fma: each split
/// into two halves of 26 bits (Veltkamp's split), the four partial products
/// exact, their sum's error kept. Within range (no overflow, no underflow).
/// @param a One double.
/// @param b The other.
/// @return a · b as hi + lo.
DoubleDouble dekker_product(double a, double b) {
    constexpr double splitter = 134217729.0; // 2^27 + 1
    const auto split = [](double v) {
        const double scaled = splitter * v;
        const double high = scaled - (scaled - v);
        return DoubleDouble{.hi = high, .lo = v - high};
    };
    const DoubleDouble sa = split(a);
    const DoubleDouble sb = split(b);
    const double hi = a * b;
    const double lo =
        (((sa.hi * sb.hi - hi) + (sa.hi * sb.lo)) + (sa.lo * sb.hi)) + (sa.lo * sb.lo);
    return {.hi = hi, .lo = lo};
}

/// A double of moderate exponent drawn from its mantissa and exponent.
/// @return The double.
double moderate_double() {
    constexpr int bits = 30;
    constexpr int mantissa_range = 1'073'741'824; // 2^30
    constexpr int widest_exponent = 200;
    const int mantissa = *rc::gen::inRange(-mantissa_range, mantissa_range);
    const int low = *rc::gen::inRange(0, mantissa_range);
    const int exponent = *rc::gen::inRange(-widest_exponent, widest_exponent);
    return std::ldexp(static_cast<double>(mantissa) + std::ldexp(low, -bits), exponent);
}

} // namespace

TEST_CASE("two_sum is exact") {
    // 1 + 2^-60: the sum rounds to 1, its error is 2^-60 exactly.
    constexpr int tiny = -60;
    const DoubleDouble sum = two_sum(1, power_of_two(tiny));
    CHECK(sum.hi == 1);
    CHECK(sum.lo == power_of_two(tiny));
    // Either order, and the smaller first.
    const DoubleDouble reversed = two_sum(power_of_two(tiny), 1);
    CHECK(reversed.hi == 1);
    CHECK(reversed.lo == power_of_two(tiny));
    rc::prop("hi is the rounded sum and hi + lo, two-summed again, is itself", [] {
        const double a = moderate_double();
        const double b = moderate_double();
        const DoubleDouble s = two_sum(a, b);
        RC_ASSERT(s.hi == a + b);
        // The error-free sum: (a − hi) + b is exact when the error is
        // representable, and it is (Knuth): checked by fast_two_sum from the
        // larger, an independent algorithm.
        const DoubleDouble other =
            std::abs(a) >= std::abs(b) ? fast_two_sum(a, b) : fast_two_sum(b, a);
        RC_ASSERT(other.hi == s.hi);
        RC_ASSERT(other.lo == s.lo);
    });
}

TEST_CASE("two_prod is exact") {
    // (1 + 2^-30)² = 1 + 2^-29 + 2^-60: hi 1 + 2^-29, lo 2^-60.
    constexpr int half = -30;
    constexpr int whole = -29;
    constexpr int tail = -60;
    const double a = 1 + power_of_two(half);
    const DoubleDouble product = two_prod(a, a);
    CHECK(product.hi == 1 + power_of_two(whole));
    CHECK(product.lo == power_of_two(tail));
    rc::prop("two_prod agrees with Dekker's product by splitting", [] {
        const double a = moderate_double();
        const double b = moderate_double();
        const DoubleDouble fused = two_prod(a, b);
        const DoubleDouble split = dekker_product(a, b);
        RC_ASSERT(fused.hi == split.hi);
        RC_ASSERT(fused.lo == split.lo);
    });
}

TEST_CASE("an overflow is infinite, never NaN") {
    constexpr double huge = 1e300;
    const DoubleDouble product = two_prod(huge, huge);
    CHECK(std::isinf(product.hi));
    CHECK(product.lo == 0);
    const DoubleDouble sum =
        two_sum(std::numeric_limits<double>::max(), std::numeric_limits<double>::max());
    CHECK(std::isinf(sum.hi));
    CHECK(sum.lo == 0);
    const DoubleDouble quotient = DoubleDouble{.hi = huge, .lo = 0} / (1 / huge);
    CHECK(std::isinf(quotient.hi));
    CHECK(quotient.lo == 0);
    CHECK(std::isinf(sq::dist::to_double(sq::dist::square({.hi = huge, .lo = 0}))));
    CHECK(std::isinf(sq::dist::to_double(DoubleDouble{.hi = huge, .lo = 1} * huge)));
}

TEST_CASE("the operations hold their bounds") {
    // 1/3 to double-double, times 3, is 1 within 4u².
    const DoubleDouble third = DoubleDouble{.hi = 1, .lo = 0} / 3.0;
    const DoubleDouble one = third * 3.0;
    CHECK(std::abs((one.hi - 1) + one.lo) <= 4 * u * u);
    // The quotient's low part is what a double alone loses: 1/3 − hi.
    CHECK(third.hi == 1.0 / 3);
    CHECK(third.lo != 0);
    // √2 squared is 2 within 8u², and its parts normalised.
    constexpr double two = 2;
    const DoubleDouble root = sq::dist::sqrt({.hi = two, .lo = 0});
    const DoubleDouble squared = sq::dist::square(root);
    CHECK(std::abs((squared.hi - two) + squared.lo) <= 8 * u * u * two);
    CHECK(root.hi == std::sqrt(two));
    CHECK(std::abs(root.lo) <= u * root.hi);
    // Division by a double-double: (1/3) / (1/3) is 1 within 8u².
    const DoubleDouble ratio = third / third;
    CHECK(std::abs((ratio.hi - 1) + ratio.lo) <= 8 * u * u);
    // A sum that cancels keeps the low parts: (1 + 2^-60) − 1 = 2^-60.
    constexpr int tiny = -60;
    const DoubleDouble wide = two_sum(1, power_of_two(tiny));
    const DoubleDouble left = wide - 1.0;
    CHECK(left.hi == power_of_two(tiny));
    CHECK(left.lo == 0);
    const DoubleDouble cancelled = wide - DoubleDouble{.hi = 1, .lo = 0};
    CHECK(cancelled.hi == power_of_two(tiny));
    // Negation and the product of two double-doubles.
    const DoubleDouble negated = -wide;
    CHECK(negated.hi == -1);
    CHECK(negated.lo == -power_of_two(tiny));
    const DoubleDouble product = wide * wide; // 1 + 2^-59 + 2^-120
    constexpr int doubled = -59;
    CHECK(product.hi == 1);
    CHECK(product.lo == power_of_two(doubled));
}

TEST_CASE("exp_dd and log_dd agree with mpmath") {
    // mpmath at 60 digits, each value and its remainder rounded to doubles.
    struct Known {
        double at;
        DoubleDouble answer;
    };
    const auto relative = [](DoubleDouble answer, DoubleDouble exact) {
        return std::abs((answer.hi - exact.hi) + (answer.lo - exact.lo)) / std::abs(exact.hi);
    };
    // Within 1e-31, and |a| · 2e-32 for exp (log 2's double-double error,
    // times k = a / log 2: measured 1e-29 at 700).
    constexpr double within = 1e-31;
    constexpr double scaled_within = 2e-32;
    constexpr std::array exps = {
        Known{.at = 1e-20, .answer = {.hi = 1.0, .lo = 1e-20}},
        Known{.at = 0.3, .answer = {.hi = 1.3498588075760032, .lo = -9.447314673432387e-17}},
        Known{.at = -0.3, .answer = {.hi = 0.7408182206817179, .lo = -1.805530505953e-18}},
        Known{.at = 1.0, .answer = {.hi = 2.718281828459045, .lo = 1.4456468917292502e-16}},
        Known{.at = -1.0, .answer = {.hi = 0.36787944117144233, .lo = -1.2428753672788363e-17}},
        Known{.at = 10.5, .answer = {.hi = 36315.502674246636, .lo = 1.577797006387782e-12}},
        Known{.at = 700.0,
              .answer = {.hi = 1.0142320547350045e+304, .lo = 1.6666571920734673e+287}},
    };
    for (const Known &k : exps) {
        INFO("exp(" << k.at << ")");
        CHECK(relative(sq::dist::exp_dd({.hi = k.at, .lo = 0}), k.answer) <=
              within + (scaled_within * std::abs(k.at)));
    }
    // Near the bottom only the high part is held: its low part is subnormal.
    constexpr double low_exponent = -700.25;
    constexpr double low_exp = 7.678723813110872e-305;
    CHECK(sq::dist::exp_dd({.hi = low_exponent, .lo = 0}).hi == low_exp);
    constexpr double past_top = 710;
    constexpr double past_bottom = -746;
    CHECK(std::isinf(sq::dist::exp_dd({.hi = past_top, .lo = 0}).hi));
    CHECK(sq::dist::exp_dd({.hi = past_bottom, .lo = 0}).hi == 0);
    CHECK(sq::dist::exp_dd({.hi = 0, .lo = 0}).hi == 1);

    constexpr std::array logs = {
        Known{.at = 1e-300, .answer = {.hi = -690.7755278982137, .lo = -2.3670096176709832e-14}},
        Known{.at = 0.75, .answer = {.hi = -0.2876820724517809, .lo = -2.607160616442564e-17}},
        Known{.at = 1.0000000000000002,
              .answer = {.hi = 2.2204460492503128e-16, .lo = 3.649214750845877e-48}},
        Known{.at = 2.0, .answer = {.hi = 0.6931471805599453, .lo = 2.3190468138462996e-17}},
        Known{.at = 3.0, .answer = {.hi = 1.0986122886681098, .lo = -9.07129723500153e-17}},
        Known{.at = 1e300, .answer = {.hi = 690.7755278982137, .lo = 2.3747660028800243e-14}},
        Known{.at = 5e-324, .answer = {.hi = -744.4400719213812, .lo = -4.422444340918698e-14}},
    };
    for (const Known &k : logs) {
        INFO("log(" << k.at << ")");
        CHECK(relative(sq::dist::log_dd({.hi = k.at, .lo = 0}), k.answer) <= within);
    }
    CHECK(sq::dist::log_dd({.hi = 1, .lo = 0}).hi == 0);
    // The low part counts: log(1 + 2^-60) = 2^-60 to double-double.
    constexpr int tiny = -60;
    const DoubleDouble near_one = two_sum(1, power_of_two(tiny));
    CHECK(std::abs(sq::dist::to_double(sq::dist::log_dd(near_one)) - power_of_two(tiny)) <=
          4 * u * power_of_two(tiny));
}

TEST_CASE("exp_extended is within 5e-19 of mpmath") {
    // mpmath at 50 digits, the value and its remainder rounded to doubles.
    struct Known {
        double at;
        DoubleDouble answer;
    };
    constexpr std::array known = {
        Known{.at = 0.3, .answer = {.hi = 1.3498588075760032, .lo = -9.447314673432387e-17}},
        Known{.at = -1.0, .answer = {.hi = 0.36787944117144233, .lo = -1.2428753672788363e-17}},
        Known{.at = 10.5, .answer = {.hi = 36315.502674246636, .lo = 1.577797006387782e-12}},
        Known{.at = 700.0,
              .answer = {.hi = 1.0142320547350045e+304, .lo = 1.6666571920734673e+287}},
    };
    constexpr double within = 5e-19;
    for (const Known &k : known) {
        INFO("exp(" << k.at << ")");
        const DoubleDouble answer = sq::dist::exp_extended({.hi = k.at, .lo = 0});
        CHECK(std::abs((answer.hi - k.answer.hi) + (answer.lo - k.answer.lo)) <=
              within * k.answer.hi);
    }
    // The exponent's low part counts: e^(1 + 2^-60) = e (1 + 2^-60).
    constexpr int tiny = -60;
    const DoubleDouble shifted = sq::dist::exp_extended(two_sum(1, power_of_two(tiny)));
    const DoubleDouble e = sq::dist::exp_extended({.hi = 1, .lo = 0});
    CHECK(std::abs(sq::dist::to_double((shifted / e) - 1.0) - power_of_two(tiny)) <= within);
    constexpr double past_top = 710;
    constexpr double past_bottom = -746;
    CHECK(std::isinf(sq::dist::exp_extended({.hi = past_top, .lo = 0}).hi));
    CHECK(sq::dist::exp_extended({.hi = past_bottom, .lo = 0}).hi == 0);
}

TEST_CASE("fast_log_dd and log1p_dd agree with mpmath") {
    // mpmath at 60 digits, each value and its remainder rounded to doubles.
    struct Known {
        double at;
        DoubleDouble answer;
    };
    const auto relative = [](DoubleDouble answer, DoubleDouble exact) {
        return std::abs((answer.hi - exact.hi) + (answer.lo - exact.lo)) / std::abs(exact.hi);
    };
    // Within 1e-30 of the answer (two_atanh's series in double-double to
    // s^10, then in double; the division and the sum, a few u² each).
    constexpr double within = 1e-30;
    constexpr std::array logs = {
        Known{.at = 1e-300, .answer = {.hi = -690.7755278982137, .lo = -2.3670096176709832e-14}},
        Known{.at = 0.75, .answer = {.hi = -0.2876820724517809, .lo = -2.607160616442564e-17}},
        Known{.at = 1.0000000000000002,
              .answer = {.hi = 2.2204460492503128e-16, .lo = 3.649214750845877e-48}},
        Known{.at = 3.0, .answer = {.hi = 1.0986122886681098, .lo = -9.07129723500153e-17}},
        Known{.at = 1e300, .answer = {.hi = 690.7755278982137, .lo = 2.3747660028800243e-14}},
        Known{.at = 5e-324, .answer = {.hi = -744.4400719213812, .lo = -4.422444340918698e-14}},
        Known{.at = std::numeric_limits<double>::max(),
              .answer = {.hi = 709.782712893384, .lo = 2.3636017071323592e-14}},
        // Both ends of the reduced range, √½ and √2.
        Known{.at = 0.7071067811865476,
              .answer = {.hi = -0.3465735902799726, .lo = 1.2517012761299022e-18}},
        Known{.at = 1.4142135623730951,
              .answer = {.hi = 0.3465735902799727, .lo = 2.4442169414592898e-17}},
    };
    for (const Known &k : logs) {
        INFO("log(" << k.at << ")");
        CHECK(relative(sq::dist::fast_log_dd({.hi = k.at, .lo = 0}), k.answer) <= within);
    }
    CHECK(sq::dist::fast_log_dd({.hi = 1, .lo = 0}).hi == 0);

    constexpr std::array log1ps = {
        Known{.at = 1e-300, .answer = {.hi = 1e-300, .lo = 0.0}},
        Known{.at = 1e-20, .answer = {.hi = 1e-20, .lo = -5e-41}},
        Known{.at = -1e-20, .answer = {.hi = -1e-20, .lo = -5e-41}},
        Known{.at = 0.1, .answer = {.hi = 0.09531017980432487, .lo = -3.808451650416249e-19}},
        Known{.at = -0.25, .answer = {.hi = -0.2876820724517809, .lo = -2.607160616442564e-17}},
        Known{.at = 0.4, .answer = {.hi = 0.33647223662121295, .lo = -3.704625908593426e-18}},
        Known{.at = 0.5, .answer = {.hi = 0.4054651081081644, .lo = -2.8811380259626426e-18}},
        Known{.at = -0.5, .answer = {.hi = -0.6931471805599453, .lo = -2.3190468138462996e-17}},
        Known{.at = 3.0, .answer = {.hi = 1.3862943611198906, .lo = 4.638093627692599e-17}},
        Known{.at = 1e10, .answer = {.hi = 23.025850930040455, .lo = 1.3736784183183428e-15}},
        Known{.at = 1e300, .answer = {.hi = 690.7755278982137, .lo = 2.3747660028800243e-14}},
    };
    for (const Known &k : log1ps) {
        INFO("log1p(" << k.at << ")");
        CHECK(relative(sq::dist::log1p_dd({.hi = k.at, .lo = 0}), k.answer) <= within);
    }
    // The low part counts: log1p(2^-60 + 2^-120).
    constexpr int tiny = -60;
    constexpr int tinier = -120;
    const DoubleDouble small = two_sum(power_of_two(tiny), power_of_two(tinier));
    constexpr DoubleDouble small_log{.hi = 8.673617379884035e-19, .lo = 3.76158192263132e-37};
    CHECK(relative(sq::dist::log1p_dd(small), small_log) <= within);
}
