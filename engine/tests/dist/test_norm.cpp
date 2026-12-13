/// @file
/// The dist group's normal distribution: values known from mpmath at 50
/// digits, the edges answered before Boost is called, NaN in and NaN out, the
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

TEST_CASE("the normal's quantiles where the mean and sd · q cancel") {
    // The hardest inputs of the inverse: mean = −(sd · q) rounded, q exact,
    // so the answer is the rounding's remainder, below half an ULP of sd ·
    // q, and within 4 ULPs of it needs q to about 2^-104. mpmath at 80 digits
    // (q by mp.findroot of mp.log(mp.ncdf(−q)) against mp.log(p); the answer
    // mean + sd · q), 30 points in each range of p (≥ 1/4, the erf branch;
    // 1e-300 to 1/4, erfc and from 1e-280 the far series; below 1e-300,
    // subnormals included), sd from 0.01 to 1000 (seed 7). sqlearn carries
    // q and mean + sd · q in double-double: its error is within 7 · 2^-106
    // of sd · q (measured on 900 such points), the double-double's floor, so
    // where the remainder is far below an ULP of sd · q the ULPs of the
    // answer are many. Those points are the named open corner below, each
    // with its measured ULPs (open_ulps), held there; the rest within 4.
    // Past them only a wider arithmetic (triple-double) would go.
    struct Cancelling {
        Kind kind;
        double p;
        double mean;
        double sd;
        double answer;
        std::uint64_t open_ulps; ///< 0: within 4; else the open corner's ULPs.
    };
    constexpr std::array cancelling = {
        Cancelling{.kind = Kind::ppf,
                   .p = 0.3309581912082906,
                   .mean = 0.411970409876565,
                   .sd = 0.9421444239624774,
                   .answer = -1.343234316713212e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 2.8632268911555144e-286,
                   .mean = 24.344991900029697,
                   .sd = 0.6736659310492216,
                   .answer = -1.480420825861615e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.14e-322,
                   .mean = 0.591084554408489,
                   .sd = 0.015398495562435645,
                   .answer = 1.3900625998852396e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.35841142091559647,
                   .mean = 0.05792585137206156,
                   .sd = 0.15970370834279318,
                   .answer = -3.2777700714028404e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 9.603126119759543e-136,
                   .mean = 3374.228599261937,
                   .sd = 136.22619407786834,
                   .answer = -1.049299304820536e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 3.844e-321,
                   .mean = 544.8303135360175,
                   .sd = 14.22753224829935,
                   .answer = -2.728522235968902e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.3957492261151018,
                   .mean = 2.0310433006929363,
                   .sd = 7.6827153591443444,
                   .answer = 6.894278923897209e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 5.8252819710914095e-182,
                   .mean = 0.491381831549521,
                   .sd = 0.017096743775743054,
                   .answer = 1.2420534965126446e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 5.038660486410712e-304,
                   .mean = -46.434116349521425,
                   .sd = 1.246508424034545,
                   .answer = -3.3682568631551015e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.38517147138303565,
                   .mean = -1.8473945987091862,
                   .sd = 6.328290177107201,
                   .answer = -7.876667548780218e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.5495367896393917e-96,
                   .mean = 168.42184759884603,
                   .sd = 8.090974237056392,
                   .answer = -8.947109795906175e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.860857974647315e-309,
                   .mean = -1.15331470207391,
                   .sd = 0.030701025330729294,
                   .answer = 7.351811784177699e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.4280276914365384,
                   .mean = 2.2577708819416764,
                   .sd = 12.446520703908085,
                   .answer = -9.936043677235784e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.53609133523e-313,
                   .mean = -24.296714663303323,
                   .sd = 0.6425571784024533,
                   .answer = -7.222165608373036e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.2077929034312566e-227,
                   .mean = -136.05265428841273,
                   .sd = 4.226516016222158,
                   .answer = 5.501548038271865e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.2322636762502793e-303,
                   .mean = -10.245919186859298,
                   .sd = 0.27522559827606313,
                   .answer = -1.380322455853338e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.49504371187314555,
                   .mean = 0.0450735542311042,
                   .sd = 3.627973893279767,
                   .answer = 9.94035933493834e-19,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.23834096849e-312,
                   .mean = 24397.786436979524,
                   .sd = 645.796098663159,
                   .answer = -1.153302742679765e-12,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 6.961261024333121e-196,
                   .mean = -236.69861152503418,
                   .sd = 7.933704514127851,
                   .answer = 1.1623851798422988e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 2.13591624735e-313,
                   .mean = 20007.564039029443,
                   .sd = 528.9388608128606,
                   .answer = 1.450042722557845e-12,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.3685245843549111,
                   .mean = 0.006751195795735955,
                   .sd = 0.020106993521118156,
                   .answer = -1.9480122569008627e-19,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.0599029747648691e-90,
                   .mean = -5.339581198601586,
                   .sd = 0.2648363906793724,
                   .answer = 4.833424440057919e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 4.885855394e-315,
                   .mean = -0.49175211396712776,
                   .sd = 0.012966257445295781,
                   .answer = -2.0424718858872966e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.36542382157494147,
                   .mean = 3.900801777544527,
                   .sd = 11.33959953413898,
                   .answer = -1.4092157105075685e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 5.173e-321,
                   .mean = 37.37078093134512,
                   .sd = 0.9760866944817195,
                   .answer = -1.3358676062159033e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.47920405654501536,
                   .mean = -0.0013187786124401108,
                   .sd = 0.02528753553118002,
                   .answer = -1.5514268925874334e-20,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.4966167702502965,
                   .mean = -5.21293909359277,
                   .sd = 614.6898186930074,
                   .answer = -3.5787192591836044e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.532527576813578e-255,
                   .mean = 1.9479318453002739,
                   .sd = 0.05708104504019767,
                   .answer = 9.307455601974554e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.1051941398382997e-308,
                   .mean = 99.83548334506344,
                   .sd = 2.6595836333353686,
                   .answer = -5.3493216832086346e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.39728087593306394,
                   .mean = -0.06687757494489377,
                   .sd = 0.2568346481525542,
                   .answer = -4.990553570713284e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 4.122985522471253e-257,
                   .mean = -383.25428320845225,
                   .sd = 11.19598160593306,
                   .answer = -1.945174787401399e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.37887285826769457,
                   .mean = 0.5920967765837926,
                   .sd = 1.9196347849610418,
                   .answer = -3.760327115102795e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 5.881233690570274e-40,
                   .mean = -12.888258836399098,
                   .sd = 0.9780209386316898,
                   .answer = -7.873642137357226e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 7.63829403e-315,
                   .mean = -562.658079491824,
                   .sd = 14.840475914864472,
                   .answer = 2.5784269409153355e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.26556195540467187,
                   .mean = 524.9456755847061,
                   .sd = 838.1813702085776,
                   .answer = -5.446934200766657e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 8.3709874129702e-169,
                   .mean = 13.875642403060757,
                   .sd = 0.5014969096832385,
                   .answer = -4.0099460777071773e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 8.4e-323,
                   .mean = 261.9258582597364,
                   .sd = 6.822099364644579,
                   .answer = 4.757753274780478e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.3841546719921089,
                   .mean = -3.4506426784344635,
                   .sd = 11.713490101325661,
                   .answer = 1.8043325420565462e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.4496e-320,
                   .mean = -22912.82296225515,
                   .sd = 598.8804272567634,
                   .answer = 4.1558717939423386e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.40056979724050207,
                   .mean = -0.010360768148933976,
                   .sd = 0.041134967054538195,
                   .answer = -6.709513429284186e-19,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.4789959569350551e-46,
                   .mean = -36.030761039480346,
                   .sd = 2.523338552619558,
                   .answer = 3.056839360997385e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 9.250366e-317,
                   .mean = 1.2332846214339706,
                   .sd = 0.03242933803714568,
                   .answer = 2.532627992134421e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.3356589595607504,
                   .mean = -1.049116271089898,
                   .sd = 2.4723486654455713,
                   .answer = -1.9504522452546037e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 7.622335622001931e-302,
                   .mean = -2.0071474193530134,
                   .sd = 0.05407701295098083,
                   .answer = 8.625068115911527e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.38579310647052856,
                   .mean = 17.929280511898625,
                   .sd = 61.761068038784536,
                   .answer = 7.250793943275533e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.7678248218838387e-211,
                   .mean = 938.7197069477327,
                   .sd = 30.268014234680294,
                   .answer = 3.13986580798717e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 6.08113e-318,
                   .mean = -13250.529972072576,
                   .sd = 347.77048284290004,
                   .answer = -2.870726494908797e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.3389240424557364,
                   .mean = 1.9117448949352605,
                   .sd = 4.602162904221723,
                   .answer = -1.0481220167950285e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 1.7677857156901307e-67,
                   .mean = -263.43184506779,
                   .sd = 15.21281649808468,
                   .answer = -1.9505612363901556e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 9.73234714691247e-310,
                   .mean = 4032.842317569175,
                   .sd = 107.24891911311886,
                   .answer = 1.2884790919028698e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.4545832358313433,
                   .mean = 0.011398229306668487,
                   .sd = 0.09990561946062147,
                   .answer = -1.760662423877629e-19,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 3.4503936200940926e-153,
                   .mean = 23367.57017635559,
                   .sd = 887.1926465224257,
                   .answer = 8.513998995717409e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.42313048542503084,
                   .mean = -0.3339617924575359,
                   .sd = 1.7224173393914548,
                   .answer = -1.4850643749313443e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.485117353392759e-20,
                   .mean = -5437.31203738222,
                   .sd = 595.6664730289343,
                   .answer = -1.4815716266958957e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.57042113e-315,
                   .mean = 1.2304374118356591,
                   .sd = 0.03241796411216116,
                   .answer = 8.807449229423071e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 6.985440881348586e-114,
                   .mean = 56.55019951678459,
                   .sd = 2.4967044268731273,
                   .answer = 2.680944953696079e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 8.2108552919663e-309,
                   .mean = 5595.08657963543,
                   .sd = 149.01982154768598,
                   .answer = 2.509646296884486e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.2799759077090344,
                   .mean = -47.54646358613932,
                   .sd = 81.56698705169639,
                   .answer = -1.4254595958477324e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.895008326326629e-76,
                   .mean = -5134.996714748093,
                   .sd = 278.6474172814307,
                   .answer = -2.9355270122759155e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 6.4632992614e-314,
                   .mean = -1.0277803244555228,
                   .sd = 0.02714871562003796,
                   .answer = 3.025815464915077e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.4865413363495046,
                   .mean = -0.06981953929558078,
                   .sd = 2.06920110123177,
                   .answer = 5.505279311179868e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 3.61634882306728e-78,
                   .mean = 785.8956893040151,
                   .sd = 42.07201650406899,
                   .answer = -4.7460240689299075e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 4.5825e-320,
                   .mean = 0.5249781370721809,
                   .sd = 0.013732330701507405,
                   .answer = -2.1197085267443592e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 0.3977030756042378,
                   .mean = -27.945203589610554,
                   .sd = 107.77298461191756,
                   .answer = -6.858449649966502e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 5.8114823092885104e-257,
                   .mean = -661.6665132207069,
                   .sd = 19.33487922837317,
                   .answer = -1.4989742495520176e-14,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 7.31972953e-316,
                   .mean = 0.485832994543748,
                   .sd = 0.012793323197806399,
                   .answer = 1.790280334135324e-18,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.449839252924342,
                   .mean = 0.5413876219000813,
                   .sd = 4.294427107086184,
                   .answer = -3.343416678668948e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.352303845082286e-21,
                   .mean = -8032.8775229971,
                   .sd = 856.5389287322763,
                   .answer = -3.788803054448272e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.7337e-319,
                   .mean = 0.5271935680705068,
                   .sd = 0.013802845542209514,
                   .answer = -4.2290510060056936e-17,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.303194948086453,
                   .mean = 33.915870929141505,
                   .sd = 65.82622079767599,
                   .answer = 1.9377989055159326e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::isf,
                   .p = 3.985907828911229e-203,
                   .mean = -4504.780729281176,
                   .sd = 148.24326862330668,
                   .answer = 3.723197617658958e-13,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 8.354564617710892e-38,
                   .mean = 58.3827825663396,
                   .sd = 4.561679955381531,
                   .answer = 1.282346738659928e-15,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.44412653927338847,
                   .mean = 10.66393787906305,
                   .sd = 75.89179551738559,
                   .answer = -5.277627170717472e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 7.088517044066452e-256,
                   .mean = 79.58543660235689,
                   .sd = 2.3305834725610843,
                   .answer = 7.304535931317467e-16,
                   .open_ulps = 0},
        Cancelling{.kind = Kind::ppf,
                   .p = 3.953695345440424e-307,
                   .mean = 15.96899136187103,
                   .sd = 0.4264918684279003,
                   .answer = 8.862815544907857e-16,
                   .open_ulps = 0},
        // The open corner: the remainder far below an ULP of sd · q.
        Cancelling{.kind = Kind::isf,
                   .p = 4.221601421689089e-152,
                   .mean = -2019.148768042423,
                   .sd = 76.93852832667555,
                   .answer = -4.304726219231764e-14,
                   .open_ulps = 7},
        Cancelling{.kind = Kind::ppf,
                   .p = 0.31210664621438733,
                   .mean = 15.31330024843693,
                   .sd = 31.258790416958703,
                   .answer = -1.1312889833888078e-16,
                   .open_ulps = 14},
        Cancelling{.kind = Kind::isf,
                   .p = 2.4508346421360383e-251,
                   .mean = -1.9470069100770524,
                   .sd = 0.05753374886285585,
                   .answer = -2.6402016860313778e-17,
                   .open_ulps = 8},
        Cancelling{.kind = Kind::isf,
                   .p = 0.2694051205451989,
                   .mean = -0.30847050536338216,
                   .sd = 0.5018937770858772,
                   .answer = 6.796634274448962e-18,
                   .open_ulps = 5},
        Cancelling{.kind = Kind::ppf,
                   .p = 6.466444687555788e-153,
                   .mean = 1825.439914656482,
                   .sd = 69.36892148733847,
                   .answer = 8.369259539981521e-15,
                   .open_ulps = 23},
        Cancelling{.kind = Kind::isf,
                   .p = 3.060430504385454e-166,
                   .mean = -7170.251576153526,
                   .sd = 261.1675002245771,
                   .answer = 1.9545081539537848e-13,
                   .open_ulps = 6},
        Cancelling{.kind = Kind::isf,
                   .p = 6.154888950315704e-305,
                   .mean = -1269.936653272948,
                   .sd = 34.03952941523684,
                   .answer = 3.547836523968571e-15,
                   .open_ulps = 28},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.32938925e-316,
                   .mean = 1077.6672128129733,
                   .sd = 28.344466406907166,
                   .answer = 1.1737450631647697e-14,
                   .open_ulps = 5},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.1280767564945316e-279,
                   .mean = 419.95623935921816,
                   .sd = 11.758310894922651,
                   .answer = 1.1271054120861286e-14,
                   .open_ulps = 6},
        Cancelling{.kind = Kind::ppf,
                   .p = 1.5862475391120553e-93,
                   .mean = 2.1748476067561433,
                   .sd = 0.10618790032870196,
                   .answer = 7.131443498308596e-18,
                   .open_ulps = 17},
        Cancelling{.kind = Kind::isf,
                   .p = 1.2872395757177768e-305,
                   .mean = -7.3817217005517595,
                   .sd = 0.19763862161389736,
                   .answer = -5.838797486742993e-17,
                   .open_ulps = 11},
        Cancelling{.kind = Kind::isf,
                   .p = 0.3675199955640476,
                   .mean = -0.0355905149228751,
                   .sd = 0.10516393216962808,
                   .answer = -6.3368755941811145e-19,
                   .open_ulps = 8},
        Cancelling{.kind = Kind::isf,
                   .p = 1.33e-322,
                   .mean = -11820.724402910308,
                   .sd = 307.9782210150893,
                   .answer = -1.7151799093820657e-15,
                   .open_ulps = 289},
        Cancelling{.kind = Kind::isf,
                   .p = 0.4156187075811415,
                   .mean = -29.128092062245212,
                   .sd = 136.67793614563595,
                   .answer = -1.3638645264092204e-16,
                   .open_ulps = 10},
        Cancelling{.kind = Kind::ppf,
                   .p = 7.901389013416e-312,
                   .mean = 8724.06215672218,
                   .sd = 231.22138240916033,
                   .answer = 4.630731506011787e-14,
                   .open_ulps = 6},
    };
    std::size_t open = 0;
    for (const Cancelling &c : cancelling) {
        const double answer = norm(c.kind, c.p, c.mean, c.sd);
        INFO(kind_name(c.kind) << "(" << c.p << ", " << c.mean << ", " << c.sd << ") = " << answer
                               << ", " << ulps(answer, c.answer) << " ULPs");
        CHECK(ulps(answer, c.answer) <= std::max<std::uint64_t>(4, c.open_ulps));
        open += c.open_ulps > 0 ? 1 : 0;
    }
    constexpr std::size_t open_corner = 15;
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
