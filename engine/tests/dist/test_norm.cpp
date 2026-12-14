/// @file
/// The dist group's normal distribution: values known from mpmath at 50
/// digits, the edges answered before any computation, NaN in and NaN out, the
/// refusals of impossible parameters, the far tail's logsf, and the identities
/// that tie the kinds together; and the group's SQL names and its handlers
/// of Boost's errors.
#include "core/error.hpp"
#include "dist/dist.hpp"
#include "dist/policy.hpp"
#include "dist_tests/support.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <format>
#include <limits>
#include <numbers>
#include <string>
#include <string_view>

namespace {

using sq::dist::Kind;
using sq::dist::norm;
using sq::dist::testing::eps;
using sq::dist::testing::inf;
using sq::dist::testing::is_inverse;
using sq::dist::testing::kind_name;
using sq::dist::testing::kinds;
using sq::dist::testing::least;
using sq::dist::testing::most;
using sq::dist::testing::not_a_number;
using sq::dist::testing::ulps;

/// Check that norm(kind, first, mean, sd) refuses, naming `argument` and
/// its value, with a reason and a fix.
/// @param kind The kind.
/// @param first Its first argument, x or p.
/// @param mean The mean.
/// @param sd The standard deviation.
/// @param argument The argument's name the message must hold.
/// @param value The argument's value the message must hold.
void check_refused(Kind kind, double first, double mean, double sd, std::string_view argument,
                   double value) {
    sq::dist::testing::check_refused(
        "norm", kind, [&] { return norm(kind, first, mean, sd); }, argument, value);
}

} // namespace

TEST_CASE("the normal's known values") {
    constexpr double half = 0.5;
    CHECK(norm(Kind::cdf, 0, 0, 1) == half);
    CHECK(ulps(norm(Kind::pdf, 0, 0, 1), 1 / std::sqrt(2 * std::numbers::pi)) <= 1);

    // mpmath's root of mp.ncdf(x) = 0.975 (the double) at 50 digits.
    constexpr double level = 0.975;
    constexpr double z_975 = 1.9599639845400538;
    CHECK(ulps(norm(Kind::ppf, level, 0, 1), z_975) <= 4);

    // A subnormal upper tail, still answered (mp.ncdf(-38) at 50 digits).
    constexpr double far_x = 38;
    constexpr double far_tail = 2.8854283600687843e-316;
    constexpr double far_within = 1e-320;
    CHECK(std::abs(norm(Kind::sf, far_x, 0, 1) - far_tail) <= far_within);

    // The upper tail itself, never 1 - cdf, which would give 0 (mpmath's
    // mp.ncdf(-10) at 50 digits, rounded to the nearest double), within 4
    // ULPs: z / √2 is formed in double-double and its low part carried into
    // erfc by erfc's derivative (Boost's normal alone: 47 ULPs, z / √2's
    // rounding magnified by erfc's condition number 2 (z / √2)² = 100).
    constexpr double ten = 10;
    constexpr double tail_at_ten = 7.619853024160525e-24;
    CHECK(ulps(norm(Kind::sf, ten, 0, 1), tail_at_ten) <= 4);

    // The mean shifts and the standard deviation scales: (7 - 5) / 2 = 1.
    constexpr double x = 7;
    constexpr double mean = 5;
    constexpr double sd = 2;
    CHECK(norm(Kind::cdf, x, mean, sd) == norm(Kind::cdf, 1, 0, 1));
}

TEST_CASE("the normal within 4 ULPs where a double argument misses") {
    // mpmath at 60 digits on exactly these doubles: z = (mp.mpf(x) − mean) /
    // sd, then mp.npdf(z) / sd, mp.ncdf(±z), their logs, and the quantiles
    // by mp.findroot of mp.log(mp.ncdf(±q)) against mp.log(p). The misses of part 1 (in ULPs): z
    // formed as a double, its rounding magnified by the tail's condition number z² (pdf 893, cdf
    // and sf 755), a tiny sd's remainder lost to the subnormals (pdf 2216, logpdf 67), logsf of a
    // lower tail near 1 taken as log(sf) (4e18), and the quantiles' cancellation in mean + sd · q
    // (ppf 12, isf 15).
    struct Known {
        Kind kind;
        double x;
        double mean;
        double sd;
        double answer;
    };
    constexpr double most_double = std::numeric_limits<double>::max();
    constexpr std::array known = {
        Known{.kind = Kind::pdf,
              .x = -367.970962993612,
              .mean = 2.5,
              .sd = 10,
              .answer = 3.707404977673737e-300},
        Known{.kind = Kind::pdf,
              .x = -37.0470962993612,
              .mean = 0,
              .sd = 1,
              .answer = 3.707404977673347e-299},
        Known{.kind = Kind::pdf,
              .x = 5.000000000000001e-299,
              .mean = 0,
              .sd = 1e-300,
              .answer = 5.4051492041913645e-244},
        Known{.kind = Kind::pdf,
              .x = 3.75e-299,
              .mean = 0,
              .sd = 1e-300,
              .answer = 1.7282337322842073e-06},
        Known{.kind = Kind::pdf,
              .x = 99999.9625,
              .mean = 100000.0,
              .sd = 0.001,
              .answer = 1.7282333550475355e-303},
        Known{.kind = Kind::logpdf,
              .x = 3.75e-299,
              .mean = 0,
              .sd = 1e-300,
              .answer = -13.268410634990909},
        Known{.kind = Kind::cdf,
              .x = -37.0470962993612,
              .mean = 0,
              .sd = 1,
              .answer = 9.999999999999524e-301},
        Known{.kind = Kind::sf,
              .x = 37.0470962993612,
              .mean = 0,
              .sd = 1,
              .answer = 9.999999999999524e-301},
        Known{.kind = Kind::cdf,
              .x = -1000.0370470962994,
              .mean = -1000,
              .sd = 0.001,
              .answer = 9.999999994894594e-301},
        Known{.kind = Kind::cdf,
              .x = 99999.963,
              .mean = 100000.0,
              .sd = 0.001,
              .answer = 5.725571938248395e-300},
        // x − mean past the largest double, z = 2 still.
        Known{.kind = Kind::cdf,
              .x = most_double,
              .mean = -most_double,
              .sd = most_double,
              .answer = 0.9772498680518208},
        Known{.kind = Kind::logsf, .x = -10, .mean = 0, .sd = 1, .answer = -7.619853024160525e-24},
        Known{.kind = Kind::logsf, .x = -2.5, .mean = 0, .sd = 1, .answer = -0.006229025485860002},
        Known{.kind = Kind::logcdf, .x = 10, .mean = 0, .sd = 1, .answer = -7.619853024160525e-24},
        Known{.kind = Kind::logsf, .x = 37.5, .mean = 0, .sd = 1, .answer = -707.6689893175072},
        Known{.kind = Kind::ppf, .x = 0.01, .mean = 5, .sd = 2, .answer = 0.3473042519183178},
        Known{
            .kind = Kind::isf, .x = 1e-50, .mean = -3.5, .sd = 0.25, .answer = 0.23333438369712226},
        Known{.kind = Kind::ppf,
              .x = 0.4999999990686774,
              .mean = 0,
              .sd = 1,
              .answer = -2.3344794983332983e-09},
        // sd · q past the largest double, the answer inside it (mean and sd
        // scaled by 1/4 first): once ±∞.
        Known{.kind = Kind::ppf,
              .x = 0.9772498680518208,
              .mean = -1.7e308,
              .sd = 1e308,
              .answer = 3.0000000000000003e+307},
        Known{.kind = Kind::ppf,
              .x = 0.02275,
              .mean = 1.7e308,
              .sd = 1e308,
              .answer = -3.00002443899604e+307},
        Known{.kind = Kind::isf,
              .x = 0.02275,
              .mean = -1.7e308,
              .sd = 1e308,
              .answer = 3.00002443899604e+307},
        // cdf with Boost's erfc carried by its slope at 4 ULPs (the review's
        // points); now Boost's rational with the exponential in
        // double-double.
        Known{.kind = Kind::cdf,
              .x = -10.682741215879595,
              .mean = 0,
              .sd = 1,
              .answer = 6.1298548859880616e-27},
        // Off the grid, from a sweep of random points: a density near 1,
        // its log near 0 (a double log sd cost 32 ULPs), and a quantile
        // whose mean and sd · q cancel to 1/8 (a double q cost 5).
        Known{.kind = Kind::logpdf,
              .x = 4.6906937646440425e-08,
              .mean = -3.4941198143642804e-168,
              .sd = 0.39830430774095327,
              .answer = 0.0016004403308614895},
        Known{.kind = Kind::ppf,
              .x = 0.09878123297328556,
              .mean = 345.29579942532314,
              .sd = 307.47696814685844,
              .answer = -50.896673491962794},
    };
    for (const Known &k : known) {
        const double answer = norm(k.kind, k.x, k.mean, k.sd);
        INFO(kind_name(k.kind) << "(" << k.x << ", " << k.mean << ", " << k.sd << ") = " << answer
                               << ", " << ulps(answer, k.answer) << " ULPs");
        CHECK(ulps(answer, k.answer) <= 4);
    }
}

TEST_CASE("the normal's logpdf within 4 ULPs at and around its zeros") {
    // Where z² = −log(2π sd²), −z²/2, log √(2π) and log sd cancel to a
    // log near 0, below double-double's floor of about 1e-32 absolute: the
    // first point was 145 ULPs off before the triple-double path. mpmath
    // at 600 bits on exactly these doubles, −z²/2 − log sd − log(2π)/2; each
    // zero's nearest double and 4 ULPs of x either side, for sd from 1e-300
    // to near 1/√(2π), where the zero is at z = 0. Measured on 10,241 such
    // points (±16 and ±8 ULPs around 182 zeros): within 0.5 ULP.
    struct Known {
        double x;      ///< The value.
        double mean;   ///< The mean.
        double sd;     ///< The standard deviation.
        double answer; ///< mpmath's log density, rounded.
    };
    const std::array zeros = {
        Known{.x = 0.22650865061146647, .mean = 0.0, .sd = 0.3, .answer = -5.893645638679744e-19},
        Known{.x = 0.22650865061146636, .mean = 0.0, .sd = 0.3, .answer = 2.78827434531271e-16},
        Known{.x = 0.22650865061146638, .mean = 0.0, .sd = 0.3, .answer = 2.0897323475748627e-16},
        Known{.x = 0.2265086506114664, .mean = 0.0, .sd = 0.3, .answer = 1.3911903498370152e-16},
        Known{.x = 0.22650865061146644, .mean = 0.0, .sd = 0.3, .answer = 6.926483520991678e-17},
        Known{.x = 0.22650865061146647, .mean = 0.0, .sd = 0.3, .answer = -5.893645638679744e-19},
        Known{.x = 0.2265086506114665, .mean = 0.0, .sd = 0.3, .answer = -7.044356433765274e-17},
        Known{.x = 0.22650865061146652, .mean = 0.0, .sd = 0.3, .answer = -1.4029776411143752e-16},
        Known{.x = 0.22650865061146655, .mean = 0.0, .sd = 0.3, .answer = -2.1015196388522229e-16},
        Known{.x = 0.22650865061146658, .mean = 0.0, .sd = 0.3, .answer = -2.800061636590071e-16},
        Known{.x = 1.3336481704465268, .mean = 1.5, .sd = 0.1, .answer = -1.631845737331105e-14},
        Known{.x = 1.333648170446527, .mean = 1.5, .sd = 0.1, .answer = -1.2624704746135343e-14},
        Known{.x = 1.3336481704465273, .mean = 1.5, .sd = 0.1, .answer = -8.930952118959641e-15},
        Known{.x = 1.3336481704465275, .mean = 1.5, .sd = 0.1, .answer = -5.2371994917839435e-15},
        Known{.x = 1.3336481704465277, .mean = 1.5, .sd = 0.1, .answer = -1.543446864608252e-15},
        Known{.x = 1.333648170446528, .mean = 1.5, .sd = 0.1, .answer = 2.150305762567435e-15},
        Known{.x = 1.3336481704465282, .mean = 1.5, .sd = 0.1, .answer = 5.844058389743117e-15},
        Known{.x = 1.3336481704465284, .mean = 1.5, .sd = 0.1, .answer = 9.537811016918794e-15},
        Known{.x = 1.3336481704465286, .mean = 1.5, .sd = 0.1, .answer = 1.3231563644094466e-14},
        Known{.x = 0.08304345864712936, .mean = 0.0, .sd = 0.39, .answer = 2.6722342723396247e-17},
        Known{.x = 0.08304345864712938, .mean = 0.0, .sd = 0.39, .answer = 1.9145357201161692e-17},
        Known{.x = 0.08304345864712939, .mean = 0.0, .sd = 0.39, .answer = 1.1568371678927135e-17},
        Known{.x = 0.0830434586471294, .mean = 0.0, .sd = 0.39, .answer = 3.991386156692576e-18},
        Known{.x = 0.08304345864712942, .mean = 0.0, .sd = 0.39, .answer = -3.5855993655419835e-18},
        Known{.x = 0.08304345864712943, .mean = 0.0, .sd = 0.39, .answer = -1.1162584887776545e-17},
        Known{.x = 0.08304345864712945, .mean = 0.0, .sd = 0.39, .answer = -1.8739570410011106e-17},
        Known{.x = 0.08304345864712946, .mean = 0.0, .sd = 0.39, .answer = -2.631655593224567e-17},
        Known{.x = 0.08304345864712948, .mean = 0.0, .sd = 0.39, .answer = -3.389354145448023e-17},
        Known{.x = -1.9965391282179847, .mean = -2.0, .sd = 0.001, .answer = 2.715724608641124e-12},
        Known{.x = -1.9965391282179845, .mean = -2.0, .sd = 0.001, .answer = 1.947256701107331e-12},
        Known{
            .x = -1.9965391282179843, .mean = -2.0, .sd = 0.001, .answer = 1.1787887935734894e-12},
        Known{.x = -1.996539128217984, .mean = -2.0, .sd = 0.001, .answer = 4.1032088603959816e-13},
        Known{
            .x = -1.9965391282179838, .mean = -2.0, .sd = 0.001, .answer = -3.5814702149434237e-13},
        Known{
            .x = -1.9965391282179836, .mean = -2.0, .sd = 0.001, .answer = -1.1266149290283322e-12},
        Known{
            .x = -1.9965391282179834, .mean = -2.0, .sd = 0.001, .answer = -1.8950828365623715e-12},
        Known{.x = -1.9965391282179832, .mean = -2.0, .sd = 0.001, .answer = -2.66355074409646e-12},
        Known{
            .x = -1.996539128217983, .mean = -2.0, .sd = 0.001, .answer = -3.4320186516305977e-12},
        Known{.x = -3.714449055687828e-299,
              .mean = 0.0,
              .sd = 1e-300,
              .answer = -6.939130138779828e-13},
        Known{.x = -3.714449055687827e-299,
              .mean = 0.0,
              .sd = 1e-300,
              .answer = -4.968618823298703e-13},
        Known{.x = -3.7144490556878267e-299,
              .mean = 0.0,
              .sd = 1e-300,
              .answer = -2.998107507817578e-13},
        Known{.x = -3.714449055687826e-299,
              .mean = 0.0,
              .sd = 1e-300,
              .answer = -1.0275961923364539e-13},
        Known{.x = -3.7144490556878256e-299,
              .mean = 0.0,
              .sd = 1e-300,
              .answer = 9.429151231446703e-14},
        Known{.x = -3.714449055687825e-299,
              .mean = 0.0,
              .sd = 1e-300,
              .answer = 2.913426438625794e-13},
        Known{.x = -3.7144490556878246e-299,
              .mean = 0.0,
              .sd = 1e-300,
              .answer = 4.883937754106918e-13},
        Known{.x = -3.714449055687824e-299,
              .mean = 0.0,
              .sd = 1e-300,
              .answer = 6.854449069588041e-13},
        Known{.x = -3.7144490556878235e-299,
              .mean = 0.0,
              .sd = 1e-300,
              .answer = 8.824960385069164e-13},
        Known{.x = 4.940202077663377e-09,
              .mean = 0.0,
              .sd = 0.39894228040143265,
              .answer = 9.939162241356021e-32},
        Known{.x = 4.940202077663378e-09,
              .mean = 0.0,
              .sd = 0.39894228040143265,
              .answer = 7.371576653783136e-32},
        Known{.x = 4.940202077663379e-09,
              .mean = 0.0,
              .sd = 0.39894228040143265,
              .answer = 4.8039910662102494e-32},
        Known{.x = 4.9402020776633795e-09,
              .mean = 0.0,
              .sd = 0.39894228040143265,
              .answer = 2.2364054786373627e-32},
        Known{.x = 4.94020207766338e-09,
              .mean = 0.0,
              .sd = 0.39894228040143265,
              .answer = -3.311801089355246e-33},
        Known{.x = 4.940202077663381e-09,
              .mean = 0.0,
              .sd = 0.39894228040143265,
              .answer = -2.8987656965084124e-32},
        Known{.x = 4.940202077663382e-09,
              .mean = 0.0,
              .sd = 0.39894228040143265,
              .answer = -5.4663512840813e-32},
        Known{.x = 4.940202077663383e-09,
              .mean = 0.0,
              .sd = 0.39894228040143265,
              .answer = -8.033936871654189e-32},
        Known{.x = 4.940202077663384e-09,
              .mean = 0.0,
              .sd = 0.39894228040143265,
              .answer = -1.0601522459227077e-31},
        Known{.x = 1.4999999999999991,
              .mean = 1.5,
              .sd = 0.3989422804014327,
              .answer = -6.247337834861583e-17},
        Known{.x = 1.4999999999999993,
              .mean = 1.5,
              .sd = 0.3989422804014327,
              .answer = -6.247337834861474e-17},
        Known{.x = 1.4999999999999996,
              .mean = 1.5,
              .sd = 0.3989422804014327,
              .answer = -6.247337834861397e-17},
        Known{.x = 1.4999999999999998,
              .mean = 1.5,
              .sd = 0.3989422804014327,
              .answer = -6.24733783486135e-17},
        Known{.x = 1.5, .mean = 1.5, .sd = 0.3989422804014327, .answer = -6.247337834861335e-17},
        Known{.x = 1.5000000000000002,
              .mean = 1.5,
              .sd = 0.3989422804014327,
              .answer = -6.24733783486135e-17},
        Known{.x = 1.5000000000000004,
              .mean = 1.5,
              .sd = 0.3989422804014327,
              .answer = -6.247337834861397e-17},
        Known{.x = 1.5000000000000007,
              .mean = 1.5,
              .sd = 0.3989422804014327,
              .answer = -6.247337834861474e-17},
        Known{.x = 1.5000000000000009,
              .mean = 1.5,
              .sd = 0.3989422804014327,
              .answer = -6.247337834861583e-17},
    };
    for (const Known &k : zeros) {
        const double answer = norm(Kind::logpdf, k.x, k.mean, k.sd);
        INFO(
            std::format("logpdf({}, {}, {}) = {} against {}", k.x, k.mean, k.sd, answer, k.answer));
        CHECK(ulps(answer, k.answer) <= 4);
    }
}

TEST_CASE("the normal's quantiles where the mean and sd · q cancel") {
    // The hardest inputs of the inverse: mean = −(sd · q) rounded, q exact,
    // so the answer is the rounding's remainder, below half an ULP of sd ·
    // q, and within 4 ULPs of it needs q to about 2^-104. mpmath at 80 digits
    // (q by mp.findroot of mp.log(mp.ncdf(−q)) against mp.log(p); the answer
    // mean + sd · q), sd from 0.01 to 1000: 90 points (seed 7), three in
    // four with u = q / √2 uniform on [0, 6] (p = erfc(u) / 2), one in four
    // with p log-uniform from 1e-15 down to the subnormals; and 15 (seed 8)
    // with u in [1.4, 2.5], where erfc as 1 − erf once lost its relative
    // digits (up to 1541 · 2^-106 of sd · q, 4054 ULPs). sqlearn carries q
    // and mean + sd · q in double-double: on 4000 such points (seeds 41 to
    // 44) its error is within 10.3 · 2^-106 of sd · q, the floor of
    // erfc_dd's 2e-31 and of the double-double products, so where the
    // remainder is far below an ULP of sd · q the ULPs of the answer are
    // many. Those points are the named corner below, ruled on by Tomas
    // (2026-12-13, "Accept the corner"; ADR 0096), each with its measured
    // ULPs (open_ulps), held there; the rest within 4. Past them only a wider
    // arithmetic (triple-double) would go.
    struct Cancelling {
        Kind kind;
        double p;
        double mean;
        double sd;
        double answer;
        std::uint64_t open_ulps; ///< 0: within 4; else the ruled corner's ULPs.
    };
    constexpr std::array cancelling = {
        Cancelling{.kind = Kind::ppf,
                   .p = 0.002999718744133507,
                   .mean = 2.5888358743098463,
                   .sd = 0.9421444239624774,
                   .answer = -2.086623352468947e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.3410042512107973,
                   .mean = 0.2760170265232851,
                   .sd = 0.6736659310492216,
                   .answer = 1.4543038655794545e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.31131117936875136,
                   .mean = 0.007578172430512274,
                   .sd = 0.015398495562435645,
                   .answer = 3.095217377792137e-19,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 2.471520818979629e-190,
                   .mean = 4.695860044613718,
                   .sd = 0.15970370834279318,
                   .answer = -4.23203476318782e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.4641135938696525e-06,
                   .mean = 636.965212086611,
                   .sd = 136.22619407786834,
                   .answer = -3.7959506802399895e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.14674541490424936,
                   .mean = 14.945944020253409,
                   .sd = 14.22753224829935,
                   .answer = 5.137449406749247e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 3.7703743110992295e-07,
                   .mean = 38.00556909989473,
                   .sd = 7.6827153591443444,
                   .answer = -1.9364030207563243e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 9.921796947705953e-202,
                   .mean = 0.5177219669271578,
                   .sd = 0.017096743775743054,
                   .answer = -3.206228992700063e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.6161672360254245e-13,
                   .mean = -9.07999918351646,
                   .sd = 1.246508424034545,
                   .answer = 5.205937320733127e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 2.238936546556601e-06,
                   .mean = -29.03338451291883,
                   .sd = 6.328290177107201,
                   .answer = 3.088012669091171e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 3.5830538029577794e-09,
                   .mean = 46.82234462797641,
                   .sd = 8.090974237056392,
                   .answer = -1.1051498675899399e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 4.753598199267588e-127,
                   .mean = -0.7352531012569297,
                   .sd = 0.030701025330729294,
                   .answer = -1.3170513520398758e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 7.5890891093578e-10,
                   .mean = 75.20760619319002,
                   .sd = 12.446520703908085,
                   .answer = 1.4516854359796147e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.2643840194227997e-05,
                   .mean = -324.0817515281525,
                   .sd = 76.93852832667555,
                   .answer = 1.1066822194404425e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.8951245530239986e-05,
                   .mean = -2.5385910230205857,
                   .sd = 0.6425571784024533,
                   .answer = -9.72063632460073e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.9494680037195505e-247,
                   .mean = 1049.5111381808024,
                   .sd = 31.258790416958703,
                   .answer = 1.0378112640447747e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.019168766867846163,
                   .mean = -8.754076522982299,
                   .sd = 4.226516016222158,
                   .answer = 2.4900889417237203e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 5.6055267042919445e-14,
                   .mean = -2.043766914995566,
                   .sd = 0.27522559827606313,
                   .answer = -2.6235323294482066e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 4.508629222307123e-17,
                   .mean = 30.174074288344986,
                   .sd = 3.627973893279767,
                   .answer = -9.737913092870427e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.6125723477081357e-273,
                   .mean = -2.0306036894668376,
                   .sd = 0.05753374886285585,
                   .answer = -1.2784495517513042e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.6697307105887087e-05,
                   .mean = 2679.401225492235,
                   .sd = 645.796098663159,
                   .answer = 6.560776054682947e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.2550661727115585,
                   .mean = -0.33056311734622335,
                   .sd = 0.5018937770858772,
                   .answer = 1.588376046585662e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.001482409693963027,
                   .mean = -23.57390931029385,
                   .sd = 7.933704514127851,
                   .answer = 9.474460642688046e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 2.2289670074706408e-183,
                   .mean = 15262.230594794399,
                   .sd = 528.9388608128606,
                   .answer = 8.018792125726685e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 2.874810752904396e-05,
                   .mean = 0.08088757556141822,
                   .sd = 0.020106993521118156,
                   .answer = -6.903477574651794e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.3215387540177593e-09,
                   .mean = -1.5764007922613494,
                   .sd = 0.2648363906793724,
                   .answer = 1.0108633623561613e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.0005310299843906933,
                   .mean = -0.042445678327921794,
                   .sd = 0.012966257445295781,
                   .answer = -4.900324540189694e-19,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.0981376107897342e-181,
                   .mean = 325.6643644380746,
                   .sd = 11.33959953413898,
                   .answer = -1.2144773940196104e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.4001669684897538e-05,
                   .mean = 290.5950118662825,
                   .sd = 69.36892148733847,
                   .answer = 2.494991279275535e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.13621402317810682,
                   .mean = 1.0712436067596662,
                   .sd = 0.9760866944817195,
                   .answer = 1.0826886511887574e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.642209216874118e-15,
                   .mean = -0.19672295765163356,
                   .sd = 0.02528753553118002,
                   .answer = -1.1109362006752543e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.8030173353191222e-12,
                   .mean = -236.63667961879884,
                   .sd = 34.03952941523684,
                   .answer = -6.672624827210139e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 2.869912442017586e-17,
                   .mean = -5145.230853108741,
                   .sd = 614.6898186930074,
                   .answer = 2.834322733438779e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.10016598408144306,
                   .mean = 0.07309834879405859,
                   .sd = 0.05708104504019767,
                   .answer = 6.275763234726092e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 2.883233219969369e-07,
                   .mean = -1.283885250362685,
                   .sd = 0.2568346481525542,
                   .answer = 1.199733870097216e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.10820973491308666,
                   .mean = -13.839410853687895,
                   .sd = 11.19598160593306,
                   .answer = 2.732816616804453e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.0034305716153829975,
                   .mean = 76.62954166811967,
                   .sd = 28.344466406907166,
                   .answer = 5.478242580360254e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 4.2267719408078335e-165,
                   .mean = 52.519172159566374,
                   .sd = 1.9196347849610418,
                   .answer = 1.5041157688781556e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 7.313547340771816e-14,
                   .mean = -7.22806975055629,
                   .sd = 0.9780209386316898,
                   .answer = -1.3108963783170101e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.0004125725209431563,
                   .mean = -49.6298049482742,
                   .sd = 14.840475914864472,
                   .answer = -5.742885205691541e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.2986836370545599,
                   .mean = 442.71925376786317,
                   .sd = 838.1813702085776,
                   .answer = -1.7133488658005938e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 3.5096475427424373e-188,
                   .mean = 14.66113189443314,
                   .sd = 0.5014969096832385,
                   .answer = 3.128993027501731e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.32775571940966847,
                   .mean = 3.0434667303888006,
                   .sd = 6.822099364644579,
                   .answer = -2.2098194984055323e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 2.639783554740838e-06,
                   .mean = -53.33574382491766,
                   .sd = 11.713490101325661,
                   .answer = 5.356078792337544e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.2753713925923044,
                   .mean = 7.015566195936838,
                   .sd = 11.758310894922651,
                   .answer = 1.80927530735693e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.1485792391987784e-278,
                   .mean = -21333.580204814098,
                   .sd = 598.8804272567634,
                   .answer = 5.902039458504745e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.6064652602218805e-07,
                   .mean = -0.21022059401563148,
                   .sd = 0.041134967054538195,
                   .answer = -6.874731206063359e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 2.9349882683490045e-13,
                   .mean = -18.17679025857775,
                   .sd = 2.523338552619558,
                   .answer = 7.944091479200343e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.004070629559580509,
                   .mean = 0.08581304310338063,
                   .sd = 0.03242933803714568,
                   .answer = 4.510203663209731e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 2.1608714440080127e-218,
                   .mean = -77.93370125342858,
                   .sd = 2.4723486654455713,
                   .answer = 2.5994873967234288e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.287413885975207e-16,
                   .mean = -0.43684306632934017,
                   .sd = 0.05407701295098083,
                   .answer = 1.2401249583317373e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 2.0233351119779984e-06,
                   .mean = 284.6549633881673,
                   .sd = 61.761068038784536,
                   .answer = 4.376734639647379e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 3.990722538108117e-232,
                   .mean = 983.9799253803925,
                   .sd = 30.268014234680294,
                   .answer = 1.5057024209350044e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.9151211191710317e-11,
                   .mean = -100.56432283657864,
                   .sd = 15.21281649808468,
                   .answer = 5.867448374618824e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.9086528488725096e-12,
                   .mean = 0.6937231699922249,
                   .sd = 0.09990561946062147,
                   .answer = -1.7287715365536984e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.4486455336078302e-05,
                   .mean = 3709.7007609464413,
                   .sd = 887.1926465224257,
                   .answer = -1.552709339672649e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.0115881678345569e-11,
                   .mean = -1.32503666803663,
                   .sd = 0.19763862161389736,
                   .answer = -8.031894589342868e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.6014545811441983e-110,
                   .mean = -38.42092208699869,
                   .sd = 1.7224173393914548,
                   .answer = -2.4282297528317287e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 9.25892446954346e-16,
                   .mean = -4736.077737913565,
                   .sd = 595.6664730289343,
                   .answer = 2.508209997488605e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.0009872606846099943,
                   .mean = 0.10030241564787279,
                   .sd = 0.03241796411216116,
                   .answer = 6.0709398500629984e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.320966044445581e-05,
                   .mean = -0.4194737826046784,
                   .sd = 0.10516393216962808,
                   .answer = -1.9904165159213026e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.257970132888724e-131,
                   .mean = 60.88013949403585,
                   .sd = 2.4967044268731273,
                   .answer = -3.426369226122088e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.506303865673474e-08,
                   .mean = 825.6744865784549,
                   .sd = 149.01982154768598,
                   .answer = -1.9450193266852628e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.15447777606544277,
                   .mean = -82.98756140438513,
                   .sd = 81.56698705169639,
                   .answer = 2.132366917270247e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 9.754766234559401e-11,
                   .mean = -1773.6334083458682,
                   .sd = 278.6474172814307,
                   .answer = 1.1297858548723173e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.0137057944972115e-190,
                   .mean = -0.798086372381715,
                   .sd = 0.02714871562003796,
                   .answer = 3.146799483316992e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 4.934417690113338e-16,
                   .mean = -16.61253796514006,
                   .sd = 2.06920110123177,
                   .answer = 4.599548425318933e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.4173717907314303e-10,
                   .mean = 265.3716384800423,
                   .sd = 42.07201650406899,
                   .answer = 8.705395437497841e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.07457661386922768,
                   .mean = 0.01980928375725581,
                   .sd = 0.013732330701507405,
                   .answer = -1.157792916229317e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.10742665449248943,
                   .mean = -23.981633448157698,
                   .sd = 19.33487922837317,
                   .answer = -1.195715041267856e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.00147305128225211,
                   .mean = 0.03803846892641421,
                   .sd = 0.012793323197806399,
                   .answer = 1.2870369507883157e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 5.894696611112375e-12,
                   .mean = 29.128107753504537,
                   .sd = 4.294427107086184,
                   .answer = -1.6905918261501866e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.439754117609284e-36,
                   .mean = -10712.298051194002,
                   .sd = 856.5389287322763,
                   .answer = -3.729406871736356e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.049167569937912325,
                   .mean = 0.0228158136632259,
                   .sd = 0.013802845542209514,
                   .answer = -1.704450856043496e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.035498518486718714,
                   .mean = 118.84900525549243,
                   .sd = 65.82622079767599,
                   .answer = -3.32470998213183e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.002836461054376731,
                   .mean = -410.0573363960491,
                   .sd = 148.24326862330668,
                   .answer = -1.067218948910314e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 2.9982298163534395e-305,
                   .mean = -11495.891471041927,
                   .sd = 307.9782210150893,
                   .answer = -1.3123805225213868e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 9.477095555557389e-09,
                   .mean = -768.3056785730738,
                   .sd = 136.67793614563595,
                   .answer = -3.508470693478969e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 4.613922966568106e-14,
                   .mean = 33.99140013446397,
                   .sd = 4.561679955381531,
                   .answer = 2.763848545826938e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 4.454242822557255e-06,
                   .mean = 1027.1086600242622,
                   .sd = 231.22138240916033,
                   .answer = -3.4782015746984124e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.2498221924471414e-84,
                   .mean = 1476.6926129257724,
                   .sd = 75.89179551738559,
                   .answer = 7.278230271414998e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 3.790311185865583e-10,
                   .mean = 2.624404469990615,
                   .sd = 0.4264918684279003,
                   .answer = -6.345072426514382e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.009835348360908571,
                   .mean = -0.09988247131252136,
                   .sd = 0.04282077204824411,
                   .answer = -1.4120125014218722e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.0010478049207019355,
                   .mean = 0.14867876478083727,
                   .sd = 0.04832980725604719,
                   .answer = 1.2901832369026648e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.0005936165968924238,
                   .mean = 3.268547307073014,
                   .sd = 1.0082104317685703,
                   .answer = 2.0605436658459286e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.02132992956400071,
                   .mean = -3.7369841361906513,
                   .sd = 1.8435807116237386,
                   .answer = 7.894860321938809e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.004575939933742501,
                   .mean = -0.386317029338731,
                   .sd = 0.14822272641961742,
                   .answer = 1.6460215158083447e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.02216282546324558,
                   .mean = -8.022334804383346,
                   .sd = 3.9892303029181853,
                   .answer = 3.6809465634233403e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.003286151040041269,
                   .mean = -115.93718788359276,
                   .sd = 42.658901744232146,
                   .answer = 1.3680708983488934e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.0013009750352993366,
                   .mean = 2733.7283389070203,
                   .sd = 907.8455839198988,
                   .answer = -7.941168392629288e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.01921633100141343,
                   .mean = 59.22666896422833,
                   .sd = 28.609011877467335,
                   .answer = -2.367092101279159e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.0029440143708076307,
                   .mean = 22.265845558302253,
                   .sd = 8.085050271274994,
                   .answer = -9.898180862592795e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.013867523781585823,
                   .mean = 10.995172398316308,
                   .sd = 4.995503637702671,
                   .answer = -6.688378382590895e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.020765938122018282,
                   .mean = 0.11227462531564306,
                   .sd = 0.055085710293000766,
                   .answer = 2.956346290752804e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.0004529472911008283,
                   .mean = -146.42456596903304,
                   .sd = 44.12729430336367,
                   .answer = 3.1020874933690075e-15,
                   .open_ulps = 0},
        // The ruled corner: the remainder far below an ULP of sd · q.
        Cancelling{.kind = Kind::isf,
                   .p = 1.5292402233723193e-185,
                   .mean = -7580.745094085407,
                   .sd = 261.1675002245771,
                   .answer = 8.161509466343154e-14,
                   .open_ulps = 14},
        Cancelling{.kind = Kind::ppf,
                   .p = 5.2564375681354695e-121,
                   .mean = 62.13205051809308,
                   .sd = 2.6595836333353686,
                   .answer = -2.427652392897176e-16,
                   .open_ulps = 16},
        Cancelling{.kind = Kind::ppf,
                   .p = 2.1489968702775032e-09,
                   .mean = 0.6235668259492629,
                   .sd = 0.10618790032870196,
                   .answer = 3.8376652522555694e-18,
                   .open_ulps = 5},
        Cancelling{.kind = Kind::isf,
                   .p = 0.013358223389945321,
                   .mean = -770.5327735567348,
                   .sd = 347.77048284290004,
                   .answer = 8.922856067560847e-15,
                   .open_ulps = 5},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.0012714803062546876,
                   .mean = 13.890165628331436,
                   .sd = 4.602162904221723,
                   .answer = -9.489243059917782e-17,
                   .open_ulps = 15},
        Cancelling{.kind = Kind::ppf,
                   .p = 5.731404936530486e-135,
                   .mean = 2648.7476657645716,
                   .sd = 107.24891911311886,
                   .answer = -2.4520174932325796e-14,
                   .open_ulps = 11},
        Cancelling{.kind = Kind::isf,
                   .p = 7.037733790021264e-142,
                   .mean = -2730.139762618306,
                   .sd = 107.77298461191756,
                   .answer = 4.9853651197135314e-14,
                   .open_ulps = 5},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.10184365023376611,
                   .mean = 2.962442488893694,
                   .sd = 2.3305834725610843,
                   .answer = 2.8657191115388455e-17,
                   .open_ulps = 47},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.0029805694772393285,
                   .mean = 843.3636642623028,
                   .sd = 306.68758258289034,
                   .answer = -1.2632911186929074e-14,
                   .open_ulps = 5},
        Cancelling{.kind = Kind::isf,
                   .p = 0.018852748137746414,
                   .mean = -0.07182884789866924,
                   .sd = 0.03456563914673568,
                   .answer = 7.993881444827161e-20,
                   .open_ulps = 13},
    };
    std::size_t open = 0;
    for (const Cancelling &c : cancelling) {
        const double answer = norm(c.kind, c.p, c.mean, c.sd);
        INFO(kind_name(c.kind) << "(" << c.p << ", " << c.mean << ", " << c.sd << ") = " << answer
                               << ", " << ulps(answer, c.answer) << " ULPs");
        CHECK(ulps(answer, c.answer) <= std::max<std::uint64_t>(4, c.open_ulps));
        open += c.open_ulps > 0 ? 1 : 0;
    }
    constexpr std::size_t open_corner = 10;
    CHECK(open == open_corner);
}

TEST_CASE("the normal answers its edges") {
    CHECK(norm(Kind::cdf, -inf, 0, 1) == 0);
    CHECK(norm(Kind::cdf, inf, 0, 1) == 1);
    CHECK(norm(Kind::sf, inf, 0, 1) == 0);
    CHECK(norm(Kind::sf, -inf, 0, 1) == 1);
    CHECK(norm(Kind::pdf, inf, 0, 1) == 0);
    CHECK(norm(Kind::pdf, -inf, 0, 1) == 0);
    CHECK(norm(Kind::logpdf, inf, 0, 1) == -inf);
    CHECK(norm(Kind::logpdf, -inf, 0, 1) == -inf);
    CHECK(norm(Kind::logsf, inf, 0, 1) == -inf);
    CHECK(norm(Kind::logsf, -inf, 0, 1) == 0);
    CHECK(norm(Kind::logcdf, -inf, 0, 1) == -inf);
    CHECK(norm(Kind::logcdf, inf, 0, 1) == 0);
    CHECK(norm(Kind::ppf, 0, 0, 1) == -inf);
    CHECK(norm(Kind::ppf, 1, 0, 1) == inf);
    CHECK(norm(Kind::isf, 0, 0, 1) == inf);
    CHECK(norm(Kind::isf, 1, 0, 1) == -inf);
}

TEST_CASE("NaN in, NaN out") {
    // The first argument a valid one of every kind: x, or p strictly inside.
    constexpr double first = 0.5;
    for (const Kind kind : kinds) {
        INFO(kind_name(kind));
        CHECK(std::isnan(norm(kind, not_a_number, 0, 1)));
        CHECK(std::isnan(norm(kind, first, not_a_number, 1)));
        CHECK(std::isnan(norm(kind, first, 0, not_a_number)));
    }
}

TEST_CASE("the normal's refusals") {
    constexpr double first = 0.5;
    constexpr std::array bad_sds = {0.0, -1.0, inf};
    constexpr std::array bad_means = {-inf, inf};
    constexpr std::array bad_ps = {-0.1, 1.1};
    for (const Kind kind : kinds) {
        for (const double sd : bad_sds) {
            check_refused(kind, first, 0, sd, "sd", sd);
        }
        for (const double mean : bad_means) {
            check_refused(kind, first, mean, 1, "mean", mean);
        }
    }
    for (const Kind kind : {Kind::ppf, Kind::isf}) {
        for (const double p : bad_ps) {
            check_refused(kind, p, 0, 1, "p", p);
        }
    }
}

TEST_CASE("the normal's far-tail logsf stays finite") {
    // mp.log(mp.ncdf(-40)) and mp.log(mp.ncdf(-1e10)) at 50 digits: the upper
    // tail itself underflows below the smallest double.
    constexpr double x_40 = 40;
    constexpr double log_tail_40 = -804.6084420137538;
    constexpr double x_huge = 1e10;
    constexpr double log_tail_huge = -5.0000000000000000024e19;
    CHECK(ulps(norm(Kind::logsf, x_40, 0, 1), log_tail_40) <= 4);
    CHECK(ulps(norm(Kind::logsf, x_huge, 0, 1), log_tail_huge) <= 4);
}

TEST_CASE("the normal's logcdf, finite where the lower tail underflows") {
    // mpmath at 50 digits on the same doubles: mp.log(mp.ncdf((x - mean) /
    // sd)). At z = 1 and z = 5 the lower tail is near 1, its log tiny; at
    // x = −40 and −1e10 the lower tail underflows, and its log is logsf's at
    // +40 and +1e10, the normal's symmetry.
    struct Value {
        double x;
        double mean;
        double sd;
        double answer;
    };
    constexpr std::array values = {
        Value{.x = 7, .mean = 5, .sd = 2, .answer = -0.17275377902344988},
        Value{.x = 3, .mean = 5, .sd = 2, .answer = -1.8410216450092636},
        Value{.x = 5, .mean = 0, .sd = 1, .answer = -2.866516129637636e-07},
        Value{.x = -37, .mean = 0, .sd = 1, .answer = -689.0305855768906},
        Value{.x = -37.1, .mean = 0, .sd = 1, .answer = -692.7382807156233},
        Value{.x = -40, .mean = 0, .sd = 1, .answer = -804.6084420137538},
        Value{.x = -1e10, .mean = 0, .sd = 1, .answer = -5.0000000000000000024e19},
    };
    for (const Value &v : values) {
        INFO("logcdf(" << v.x << ", " << v.mean << ", " << v.sd << ")");
        const double answer = norm(Kind::logcdf, v.x, v.mean, v.sd);
        CHECK(std::isfinite(answer));
        CHECK(ulps(answer, v.answer) <= 4);
    }
    constexpr double far = 40;
    CHECK(norm(Kind::logcdf, -far, 0, 1) == norm(Kind::logsf, far, 0, 1));
    CHECK(norm(Kind::cdf, -far, 0, 1) == 0);
}

TEST_CASE("the normal's far-tail logpdf stays finite") {
    // mp.log(mp.npdf(40)) at 50 digits: the density itself underflows.
    constexpr double x_40 = 40;
    constexpr double log_density_40 = -800.9189385332047;
    CHECK(ulps(norm(Kind::logpdf, x_40, 0, 1), log_density_40) <= 4);
}

TEST_CASE("the normal's logsf agrees on either side of its switch to the series") {
    // sf is 5.7e-300 at 37 (log taken directly) and 1.4e-301 at 37.1 (the
    // series); mp.log(mp.ncdf(-x)) at 50 digits.
    constexpr double before = 37.0;
    constexpr double log_tail_before = -689.0305855768906;
    constexpr double after = 37.1;
    constexpr double log_tail_after = -692.7382807156233;
    constexpr double switch_tail = 1e-300;
    CHECK(norm(Kind::sf, before, 0, 1) >= switch_tail);
    CHECK(norm(Kind::sf, after, 0, 1) < switch_tail);
    CHECK(ulps(norm(Kind::logsf, before, 0, 1), log_tail_before) <= 4);
    CHECK(ulps(norm(Kind::logsf, after, 0, 1), log_tail_after) <= 4);
}

TEST_CASE("the normal with a huge standard deviation answers, never NaN") {
    // At x = sd, z = 1; mpmath at 50 digits on the same doubles. Boost's
    // normal(mean, sd) itself gives NaN here (sd · √2 and (x − mean)² / sd²
    // overflow), so sqlearn standardises first.
    struct Huge {
        double sd;
        double pdf;
        double logpdf;
        double ppf_quarter;
    };
    constexpr std::array huge = {
        Huge{.sd = 1e200,
             .pdf = 2.4197072451914336e-201,
             .logpdf = -461.9359571320138,
             .ppf_quarter = -6.744897501960817e+199},
        Huge{.sd = 1.5e308,
             .pdf = 1.613138163460955e-309,
             .logpdf = -711.020612283479,
             .ppf_quarter = -1.0117346252941227e+308},
    };
    constexpr double cdf_at_one = 0.8413447460685429;
    constexpr double sf_at_one = 0.15865525393145705;
    constexpr double logsf_at_one = -1.8410216450092636;
    constexpr double quarter = 0.25;
    constexpr double half = 0.5;
    constexpr double far_level = 0.975;
    for (const Huge &h : huge) {
        INFO("sd = " << h.sd);
        CHECK(ulps(norm(Kind::pdf, h.sd, 0, h.sd), h.pdf) <= 4);
        CHECK(ulps(norm(Kind::logpdf, h.sd, 0, h.sd), h.logpdf) <= 4);
        CHECK(ulps(norm(Kind::cdf, h.sd, 0, h.sd), cdf_at_one) <= 4);
        CHECK(ulps(norm(Kind::sf, h.sd, 0, h.sd), sf_at_one) <= 4);
        CHECK(ulps(norm(Kind::logsf, h.sd, 0, h.sd), logsf_at_one) <= 4);
        CHECK(ulps(norm(Kind::ppf, quarter, 0, h.sd), h.ppf_quarter) <= 4);
        CHECK(ulps(norm(Kind::isf, quarter, 0, h.sd), -h.ppf_quarter) <= 4);
        CHECK(norm(Kind::ppf, half, 0, h.sd) == 0);
        CHECK(norm(Kind::isf, half, 0, h.sd) == 0);
        // The middle of a huge normal.
        CHECK(norm(Kind::cdf, 0, 0, h.sd) == half);
        CHECK(!std::isnan(norm(Kind::pdf, 0, 0, h.sd)));
    }
    // An answer past the largest double is infinite, not NaN: 1.96 · 1.5e308.
    constexpr double widest = 1.5e308;
    CHECK(norm(Kind::ppf, far_level, 0, widest) == inf);
    CHECK(norm(Kind::isf, far_level, 0, widest) == -inf);
    // x − mean past the largest double: an infinite z, an edge.
    CHECK(norm(Kind::cdf, most, -most, 1) == 1);
    CHECK(norm(Kind::sf, most, -most, 1) == 0);
    CHECK(norm(Kind::pdf, most, -most, 1) == 0);
    CHECK(norm(Kind::logpdf, most, -most, 1) == -inf);
}

TEST_CASE("cdf + sf = 1 and ppf inverts cdf") {
    rc::prop("cdf + sf = 1 and ppf inverts cdf", [] {
        // Each drawn in thousandths: z in ±30, the mean in ±1e3, and the
        // standard deviation's log10 in ±3 (sd from 1e-3 to 1e3).
        constexpr double thousandth = 1e-3;
        constexpr int most_z = 30'000;
        constexpr int most_mean = 1'000'000;
        constexpr int most_log_sd = 3'000;
        constexpr double base = 10;
        const auto scaled = [](int i) { return i * thousandth; };
        const double z = *rc::gen::map(rc::gen::inRange(-most_z, most_z + 1), scaled);
        const double mean = *rc::gen::map(rc::gen::inRange(-most_mean, most_mean + 1), scaled);
        const double sd =
            std::pow(base, *rc::gen::map(rc::gen::inRange(-most_log_sd, most_log_sd + 1), scaled));
        const double x = mean + (z * sd);
        const double cdf = norm(Kind::cdf, x, mean, sd);
        const double sf = norm(Kind::sf, x, mean, sd);
        RC_ASSERT(std::abs(cdf + sf - 1) <= 4 * eps);

        // logcdf is log(cdf) where cdf is a normal double at most 1/2, within
        // 2ε of it (the log's own rounding); above 1/2 logcdf is log1p(−sf),
        // and log(cdf) differs from it by cdf + sf's distance from 1 (up to
        // 8ε) over cdf, up to 16ε.
        constexpr double half = 0.5;
        if (cdf >= std::numeric_limits<double>::min()) {
            const double log_cdf = std::log(cdf);
            const double within = cdf <= half ? 2 * eps * std::abs(log_cdf) : 16 * eps;
            RC_ASSERT(std::abs(norm(Kind::logcdf, x, mean, sd) - log_cdf) <= within);
        }

        // Each tail inverted where it is well conditioned: the lower tail
        // by ppf, the upper by isf. The bound is the inverse's error in z,
        // scaled by sd, and the rounding of the answer to x's own magnitude.
        constexpr double smallest_tail = 1e-300;
        constexpr double within = 64 * eps;
        const double bound = within * ((std::max(1.0, std::abs(z)) * sd) + std::abs(x));
        if (x <= mean) {
            RC_PRE(cdf >= smallest_tail);
            RC_ASSERT(std::abs(norm(Kind::ppf, cdf, mean, sd) - x) <= bound);
        } else {
            RC_PRE(sf >= smallest_tail);
            RC_ASSERT(std::abs(norm(Kind::isf, sf, mean, sd) - x) <= bound);
        }
    });
}

TEST_CASE("the SQL names") {
    CHECK(sq::dist::sql_name(sq::dist::Family::norm, Kind::logpdf) == "sqlearn_norm_logpdf");
    CHECK(sq::dist::sql_name(sq::dist::Family::norm, Kind::logcdf) == "sqlearn_norm_logcdf");
    CHECK(sq::dist::sql_name(sq::dist::Family::t, Kind::logcdf) == "sqlearn_t_logcdf");
    CHECK(sq::dist::sql_name(sq::dist::Family::chi2, Kind::logcdf) == "sqlearn_chi2_logcdf");
    CHECK(sq::dist::sql_name(sq::dist::Family::f, Kind::logcdf) == "sqlearn_f_logcdf");
    CHECK(std::string(sq::dist::first_argument(Kind::logcdf)) == "x");
    CHECK(sq::dist::sql_name(sq::dist::Family::f, Kind::sf) == "sqlearn_f_sf");
    CHECK(sq::dist::sql_name(sq::dist::Family::chi2, Kind::isf) == "sqlearn_chi2_isf");
    CHECK(sq::dist::sql_name(sq::dist::Family::t, Kind::ppf) == "sqlearn_t_ppf");
    CHECK(std::string(sq::dist::first_argument(Kind::ppf)) == "p");
    CHECK(std::string(sq::dist::first_argument(Kind::isf)) == "p");
    CHECK(std::string(sq::dist::first_argument(Kind::cdf)) == "x");
}

TEST_CASE("an error Boost reports is sqlearn's bug, never a crash") {
    // No input reaches them (every edge is answered before Boost); called
    // here as Boost's policy calls them, each throws the precondition error
    // the extension's guard turns into DuckDB's, Boost's text filled in.
    using boost::math::policies::user_domain_error;
    using boost::math::policies::user_evaluation_error;
    using boost::math::policies::user_pole_error;
    const auto check = [](auto handler, std::string_view kind) {
        INFO(kind);
        const double value = -2;
        try {
            (void)handler("boost::math::cdf(%1%)", "Bad value %1%.", value);
            FAIL("no error");
        } catch (const sq::core::PreconditionError &error) {
            const std::string &condition = error.condition();
            INFO(condition);
            CHECK(condition.find(std::format("a {} error", kind)) != std::string::npos);
            CHECK(condition.find("boost::math::cdf(double)") != std::string::npos);
            CHECK(condition.find("Bad value -2.") != std::string::npos);
        }
    };
    check(user_domain_error<double>, "domain");
    check(user_pole_error<double>, "pole");
    check(user_evaluation_error<double>, "evaluation");
    // The rounding error's handler, for each type Boost rounds a double to
    // (trunc's double, itrunc's int, ltrunc's long, lltrunc's long long):
    // never Boost's own exception.
    using boost::math::policies::user_rounding_error;
    const auto rounding = [](auto target) {
        return [](const char *function, const char *message, const double &val) {
            return static_cast<double>(user_rounding_error<double, decltype(target)>(
                function, message, val, decltype(target){}));
        };
    };
    check(rounding(0.0), "rounding");
    check(rounding(0), "rounding");
    check(rounding(0L), "rounding");
    check(rounding(0LL), "rounding");
}

TEST_CASE("Boost's default policy reports through sqlearn's handlers too") {
    // Boost's root finders, behind the t, chi² and F quantiles, raise their
    // errors through Boost's default policy, not the caller's: policy.hpp
    // sets that default to sqlearn's handlers, so no Boost exception escapes.
    const boost::math::policies::policy<> fallback;
    constexpr double value = 1;
    CHECK_THROWS_AS(
        boost::math::policies::raise_evaluation_error<double>(
            "boost::math::tools::halley_iterate<%1%>", "No root near %1%", value, fallback),
        sq::core::PreconditionError);
    CHECK_THROWS_AS(boost::math::policies::raise_domain_error<double>(
                        "boost::math::ibeta<%1%>", "Bad argument %1%", value, fallback),
                    sq::core::PreconditionError);
    CHECK(std::isinf(boost::math::policies::raise_overflow_error<double>("boost::math::tgamma<%1%>",
                                                                         "Overflow", fallback)));
}
