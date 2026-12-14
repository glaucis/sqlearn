/// @file
/// The dist group's Fisher's F distribution: values known from mpmath and
/// F(1, d)'s tie to t(d), within 4 ULPs; the log density where it is near 0
/// (dfn next to 2, and the band of doubles around each zero, a corner held
/// to 2e-30 absolute); the edges (below the support and at 0, where the
/// density has a pole, a limit or a zero by its numerator's degrees of
/// freedom), NaN in and NaN out, the refusals of impossible degrees of
/// freedom, extreme ones answered and never NaN, and the identities that tie
/// the kinds together.
#include "dist/dist.hpp"
#include "dist_tests/support.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <array>
#include <cmath>
#include <limits>
#include <span>
#include <string>
#include <string_view>
#include <utility>

namespace {

using sq::dist::f;
using sq::dist::Kind;
using sq::dist::testing::Call;
using sq::dist::testing::check_density;
using sq::dist::testing::eps;
using sq::dist::testing::inf;
using sq::dist::testing::is_inverse;
using sq::dist::testing::kind_name;
using sq::dist::testing::kinds;
using sq::dist::testing::least;
using sq::dist::testing::most;
using sq::dist::testing::not_a_number;
using sq::dist::testing::ulps;

/// Check that f(kind, first, dfn, dfd) refuses, naming `argument` and its
/// value, with a reason and a fix.
/// @param kind The kind.
/// @param first Its first argument, x or p.
/// @param dfn The numerator's degrees of freedom.
/// @param dfd The denominator's degrees of freedom.
/// @param argument The argument's name the message must hold.
/// @param value The argument's value the message must hold.
void check_refused(Kind kind, double first, double dfn, double dfd, std::string_view argument,
                   double value) {
    sq::dist::testing::check_refused(
        "f", kind, [&] { return f(kind, first, dfn, dfd); }, argument, value);
}

} // namespace

TEST_CASE("F's known values") {
    // The upper tail I_{d/(d+n x)}(d/2, n/2):
    // mp.betainc(48.5, 1, 0, 97/(97 + 2*4.2), regularized=True) at 50 digits.
    constexpr double x = 4.2;
    constexpr double tail = 0.017809818123292832;
    CHECK(ulps(f(Kind::sf, x, 2, 97), tail) <= 4);

    // At 0 the whole distribution lies above, whatever dfd.
    constexpr double huge_dfd = 1e9;
    CHECK(f(Kind::sf, 0, 1, huge_dfd) == 1);

    // Far in the tail with a huge dfd: mpmath's log of the upper tail at
    // (1e6; 3, 1e9) is −1497747.26 (by quadrature at 50 digits, below; the
    // writer's continued fraction gives −1497747.260126589), far below the
    // smallest double, so the tail is 0 and its log that finite number
    // (spec §2), never −∞ or NaN. Nearer, at (100; 3, 1e9), it is tiny and
    // positive:
    // log I^c_u(3/2, 5e8), u = 3x/(1e9 + 3x), by mp.quad of the integrand
    // t^(1/2)(1 − t)^(5e8 − 1) / B(3/2, 5e8) from u to 1, factored at u, at
    // 50 digits, checked against mp.betainc at (4.2; 2, 97).
    constexpr double far = 1e6;
    constexpr double three = 3;
    CHECK(f(Kind::sf, far, three, huge_dfd) == 0);
    constexpr double far_log_tail = -1497747.260126589;
    CHECK(ulps(f(Kind::logsf, far, three, huge_dfd), far_log_tail) <= 4);
    CHECK(f(Kind::cdf, far, three, huge_dfd) == 1);
    constexpr double near = 100;
    // The tail's condition number there, x · pdf / sf, is about dfn · x / 2
    // = 150: w = dfd / (dfd + dfn x) is formed in double-double, so its
    // rounding is not carried into the tail (Boost's measured 92 ULPs).
    constexpr double near_tail = 9.948980710913312e-65;
    CHECK(ulps(f(Kind::sf, near, three, huge_dfd), near_tail) <= 4);

    // The textbook critical value: the root of
    // mp.betainc(48.5, 1, 0, 97/(97 + 2*x), regularized=True) = 0.05 at 50
    // digits.
    constexpr double level = 0.05;
    constexpr double critical = 3.0901866751548606;
    CHECK(ulps(f(Kind::isf, level, 2, 97), critical) <= 4);
}

TEST_CASE("F's density, never NaN where Boost's overflows") {
    // n^(n/2) d^(d/2) x^(n/2 − 1) / ((d + n x)^((n + d)/2) B(n/2, d/2)), by
    // its log in mpmath at 400 digits (the huge terms cancel at d = 1e300).
    constexpr double x = 4.2;
    constexpr double density = 0.01639043982883686;
    CHECK(ulps(f(Kind::pdf, x, 2, 97), density) <= 4);
    CHECK(ulps(f(Kind::logpdf, x, 2, 97), std::log(density)) <= 4);
    // Boost's own F density gives NaN here ((d + n x)² overflows); the
    // limit of F(1, d) as d grows is chi²(1), the same to the double.
    constexpr double huge_dfd = 1e300;
    constexpr double at_one = 0.24197072451914334;
    CHECK(ulps(f(Kind::pdf, 1, 1, huge_dfd), at_one) <= 4);
    // A subnormal x, where y = x / (1 + x) is subnormal too: F(1, 1)'s
    // density is 1 / (π √x (1 + x)) (1/(mp.pi*mp.sqrt(x)*(1+x)) at 50
    // digits, x the double 1e-310); its log comes of log ρ, never of the
    // subnormal y (Boost's power terms: 11 ULPs).
    constexpr double tiny = 1e-310;
    constexpr double near_pole = 3.1830988618379116e+154;
    CHECK(ulps(f(Kind::pdf, tiny, 1, 1), near_pole) <= 4);
}

TEST_CASE("F's density with the largest dfn or both dfs huge") {
    // By its log in mpmath at 800 digits on the same doubles (the formula of
    // the density test above). With dfn the largest double, ρ = dfn x / dfd
    // passes 1 / DBL_MIN and y = 1 / (1 + ρ) is subnormal; the density is
    // still the power terms' (measured 0 to 2 ULPs, 2026-12-13). Its log
    // route once lost log z = −log1p(1/ρ) to 0 there, and answered 0.399,
    // 1 and 0.5.
    struct Known {
        double x;
        double dfd;
        double density;
    };
    constexpr std::array known = {
        Known{.x = 1, .dfd = 1, .density = 0.24197072451914334},
        Known{.x = 1, .dfd = 2, .density = 0.36787944117144233},
        Known{.x = 1e-300, .dfd = 1e-300, .density = 0.3032653298563167},
    };
    for (const Known &k : known) {
        INFO("x = " << k.x << ", dfd = " << k.dfd);
        CHECK(ulps(f(Kind::pdf, k.x, most, k.dfd), k.density) <= 4);
    }
    // Both 1e300 at x = 1e-300: the density is e^(−3.4469461676854693e302),
    // 0, its log within 4 ULPs (mpmath at 3000 bits: its terms of 1e302
    // cancel; here a log1p(·) − (·) form of each keeps the difference).
    constexpr double tiny = 1e-300;
    constexpr double huge = 1e300;
    constexpr double log_density = -3.4469461676854693e+302;
    CHECK(f(Kind::pdf, tiny, huge, huge) == 0);
    CHECK(ulps(f(Kind::logpdf, tiny, huge, huge), log_density) <= 4);
}

TEST_CASE("the log densities stay finite where the densities underflow") {
    // mpmath at 800 digits: log Γ((d+1)/2) − log Γ(d/2) − log(dπ)/2 −
    // (d+1)/2 · log(1 + x²/d) for t; (k/2 − 1) log x − x/2 − (k/2) log 2 −
    // log Γ(k/2) for chi²; F's formula above.
    constexpr double far = 1e200;
    constexpr double t_log = -1840.871738667524;
    CHECK(sq::dist::t(Kind::pdf, far, 3) == 0);
    CHECK(ulps(sq::dist::t(Kind::logpdf, far, 3), t_log) <= 4);
    constexpr double chi2_x = 2000;
    constexpr double chi2_log = -997.1184873034337;
    CHECK(sq::dist::chi2(Kind::pdf, chi2_x, 3) == 0);
    CHECK(ulps(sq::dist::chi2(Kind::logpdf, chi2_x, 3), chi2_log) <= 4);
    constexpr double f_log = -1608.9046422000267;
    CHECK(f(Kind::pdf, far, 3, 5) == 0);
    CHECK(ulps(f(Kind::logpdf, far, 3, 5), f_log) <= 4);
}

TEST_CASE("F(1, d) at x is t(d)'s two tails at √x") {
    constexpr std::array ds = {1.0, 7.0, 97.0, 2.5};
    constexpr std::array xs = {0.25, 4.0, 25.0, 400.0};
    for (const double d : ds) {
        for (const double x : xs) {
            INFO("x = " << x << ", d = " << d);
            const double two_tails = 2 * sq::dist::t(Kind::sf, std::sqrt(x), d);
            CHECK(ulps(f(Kind::sf, x, 1, d), two_tails) <= 4);
        }
    }
}

TEST_CASE("F's inverses past the doubles are their edges, 0 and ∞") {
    // mpmath's roots of the tails at 60 digits: ppf(1e-300, 0.5, 10) is
    // 2.9e-1200 and ppf(1e-300, 1.5, 10) 1.2e-400, below the doubles; by
    // F(a, b)'s upper tail at x being F(b, a)'s lower tail at 1 / x, isf
    // mirrors them past the largest double. Inside the doubles they stay
    // answers: ppf(1e-300, 2, 1) is 1e-300.
    struct Value {
        Kind kind;
        double p;
        double dfn;
        double dfd;
        double answer;
    };
    constexpr std::array values = {
        Value{Kind::ppf, 1e-300, 0.5, 10, 0},
        Value{Kind::ppf, 1e-300, 1.5, 10, 0},
        Value{Kind::ppf, 1e-300, 1, 1e9, 0},
        Value{Kind::isf, 1e-300, 10, 0.5, inf},
        Value{Kind::isf, 1e-300, 10, 1.5, inf},
        Value{Kind::isf, 1e-300, 1e9, 1, inf},
        Value{Kind::ppf, 1e-300, 2, 1, 1e-300},
        Value{Kind::isf, 1e-300, 1, 2, 1e300},
        // A subnormal p keeps its digits: mpmath's root of
        // mp.betainc(dfn/2, dfd/2, 0, dfn x/(dfd + dfn x), regularized=True) = p
        // (the upper tail's for isf) at 80 digits, p the double's exact value.
        Value{Kind::ppf, 3e-321, 2.4, 10, 6.999840948777584e-268},
        Value{Kind::ppf, 1e-320, 2.4, 10, 1.9095880413851218e-267},
        Value{Kind::ppf, 1e-315, 2.4, 10, 2.8029179287270518e-263},
        Value{Kind::isf, 3e-321, 10, 2.4, 1.4286038887421218e267},
    };
    for (const Value &v : values) {
        INFO(kind_name(v.kind) << "(" << v.p << ", " << v.dfn << ", " << v.dfd << ")");
        CHECK(ulps(f(v.kind, v.p, v.dfn, v.dfd), v.answer) <= 4);
    }
}

TEST_CASE("F's logcdf, finite where the lower tail underflows") {
    // mpmath at 50 digits on the same doubles:
    // mp.log(mp.betainc(dfn/2, dfd/2, 0, dfn x/(dfn x + dfd),
    // regularized=True)). At x = 1e-300 with (3, 5) the lower tail
    // underflows (1.6e-450); at x = 100 it is near 1.
    struct Value {
        double x;
        double dfn;
        double dfd;
        double answer;
    };
    constexpr std::array values = {
        Value{.x = 4.2, .dfn = 2, .dfd = 97, .answer = -0.01797032147999059},
        Value{.x = 0.5, .dfn = 2, .dfd = 97, .answer = -0.9367108363568132},
        Value{.x = 100, .dfn = 3, .dfd = 5, .answer = -6.968868310313974e-05},
        Value{.x = 1e-300, .dfn = 3, .dfd = 5, .answer = -1035.7071365546874},
    };
    for (const Value &v : values) {
        INFO("logcdf(" << v.x << ", " << v.dfn << ", " << v.dfd << ")");
        const double answer = f(Kind::logcdf, v.x, v.dfn, v.dfd);
        CHECK(std::isfinite(answer));
        CHECK(ulps(answer, v.answer) <= 4);
    }
    constexpr double tiny = 1e-300;
    CHECK(f(Kind::cdf, tiny, 3, 5) == 0);
}

TEST_CASE("F within 4 ULPs where a double argument or Boost misses") {
    // mpmath on the same doubles (references.py's expressions, at 200 bits
    // plus log2 of the larger degrees of freedom, checked 128 bits higher).
    // Boost.Math, behind F before, missed each: dfn x / (dfn x + dfd)
    // rounded to a double (sf 7.2e6 ULPs at (142.78; 10, 1e9)), its power
    // terms at large degrees of freedom (5.5e5 near the mean of (1e9, 1e9),
    // 1.6e3 to 1.9e3 at moderate ones), its log tails gone to −∞, its
    // inverses at 1e-300 (130 to 220 ULPs) and its root finder ("no root"
    // at ppf(1e-10; 1, 4), refusals at the least p).
    struct Known {
        Kind kind;
        double x;
        double dfn;
        double dfd;
        double answer;
    };
    constexpr std::array known = {
        Known{Kind::sf, 142.7772969685658, 10, 1e9, 9.999999999999322e-301},
        Known{Kind::cdf, 0.007003914636513693, 1e9, 10, 1.000000000000022e-300},
        Known{Kind::pdf, 1.0023458114890615, 1e9, 1e9, 5.848201178641163e-295},
        Known{Kind::sf, 1.0023458114890615, 1e9, 1e9, 9.99999999987654e-301},
        Known{Kind::cdf, 0.9, 1e5, 1e10, 7.073187789512596e-119},
        Known{Kind::cdf, 0.3, 1e5, 1e3, 2.639326509723944e-242},
        Known{Kind::logcdf, 1.1, 1e5, 1e7, -3.084470511151967e-103},
        Known{Kind::logsf, 0.1, 10, 989, -0.00017493828004720878},
        Known{Kind::logsf, 0.01, 5.5, 1, -9.83289619428151e-05},
        Known{Kind::pdf, 0.9, 1e5, 1e7, 4.6512433367568026e-114},
        Known{Kind::logpdf, 1e-30, 2, 999999997, -1.0000000020000002e-30},
        Known{Kind::logpdf, 1e-300, 2, 2, -2e-300},
        Known{Kind::logsf, 1e300, 0.001, 5.5, -1884.560122912981},
        Known{Kind::logcdf, least, 0.001, 0.001, -1.0653668055873968},
        Known{Kind::sf, 1, 1e10, 1e7, 0.5000593816497296},
        Known{Kind::cdf, 1, 1e10, 1e7, 0.49994061835027037},
        Known{Kind::cdf, 0.9011539625970385, 1e3, 1e3, 0.049999999999999906},
        Known{Kind::sf, 30, 50, 9949, 2.511161367294371e-260},
        Known{Kind::pdf, 1e-300, 2.5, 1000, 1.4586533096122968e-75},
        Known{Kind::isf, 0.75, 1e5, 0.001, 6.713390432834903e+246},
        Known{Kind::ppf, 1e-300, 4, 99999995, 7.071067741154795e-151},
        Known{Kind::ppf, 1e-300, 10, 89, 4.988549823270863e-61},
        Known{Kind::ppf, 1e-10, 1, 4, 1.7777777777777778e-20},
        Known{Kind::ppf, least, 4, 5, 1.3283524245164524e-162},
        Known{Kind::isf, least, 1, 5.5, 1.3453934686536243e+118},
        Known{Kind::ppf, 0.5, 0.5, 1000, 0.1748339421264142},
        // Both 1e10 and 1e300 (the writer at 1157 bits): the tails ½ ± 1.9e-6,
        // where Boost answered ±28209 and 0.
        Known{Kind::pdf, 1, 1e10, 1e300, 28209.479176917655},
        Known{Kind::cdf, 1, 1e10, 1e300, 0.5000018806319452},
        Known{Kind::logsf, 1, 1e10, 1e300, -0.6931509418309092},
        Known{Kind::cdf, 1, 1e300, 1e10, 0.4999981193680548},
    };
    for (const Known &k : known) {
        INFO(kind_name(k.kind) << "(" << k.x << ", " << k.dfn << ", " << k.dfd << ")");
        CHECK(ulps(f(k.kind, k.x, k.dfn, k.dfd), k.answer) <= 4);
    }
    // ppf(0.25; 0.001, 5.5) lies below the least double: 0 (Boost: 1650 ULPs
    // off a subnormal).
    constexpr double quarter = 0.25;
    constexpr double small_dfn = 0.001;
    constexpr double dfd = 5.5;
    CHECK(f(Kind::ppf, quarter, small_dfn, dfd) == 0);
}

TEST_CASE("F's log density near 0: dfn next to 2, and around its zeros") {
    // mpmath at 700 bits on the same doubles: ((a − 1) log x + (a log(d1/d2)
    // − ln B(a, b))) − (a + b) log1p(d1 x/d2). Where log f is near 0 its
    // terms (about 690 at x = 1e-300, a few near a zero) cancel; they are
    // formed with (a − 1) exact and log Γ within about 1e-30 (Stirling's
    // series in double-double from 20). Before: 117,330 ULPs at dfn one ULP
    // below 2, 1.2e8 at F(1, 5)'s zero.
    struct Known {
        double x;
        double dfn;
        double dfd;
        double answer;
    };
    constexpr double below_two = 1.9999999999999998;
    constexpr double above_two = 2.0000000000000004;
    constexpr std::array within = {
        Known{.x = 1e-300, .dfn = below_two, .dfd = 0.4715, .answer = 7.638311988612224e-14},
        Known{.x = 1e-300, .dfn = below_two, .dfd = 0.5, .answer = 7.638772630053842e-14},
        Known{.x = 1e-20, .dfn = below_two, .dfd = 0.4715, .answer = 4.804343849088644e-15},
        Known{.x = 1e-20, .dfn = below_two, .dfd = 0.5, .answer = 4.808952681320313e-15},
        Known{.x = 1e-300, .dfn = above_two, .dfd = 0.4715, .answer = -1.5276623977224448e-13},
        Known{.x = 1e-300, .dfn = above_two, .dfd = 0.5, .answer = -1.5277545260107684e-13},
        Known{.x = 1e-20, .dfn = above_two, .dfd = 0.4715, .answer = -9.608844951623735e-15},
        Known{.x = 1e-20, .dfn = above_two, .dfd = 0.5, .answer = -9.618055362640626e-15},
        // Around zeros of log f, 30 and more ULPs out (and each double of
        // F(30, 1e4)'s and F(0.5, 2)'s but their zero's own).
        Known{.x = 0.12435230976048262, .dfn = 1, .dfd = 5, .answer = -1.930959356100839e-15},
        Known{.x = 0.12435230976048178, .dfn = 1, .dfd = 5, .answer = 1.904534133723053e-15},
        Known{.x = 0.12435230976049608, .dfn = 1, .dfd = 5, .answer = -6.393810410825064e-14},
        Known{.x = 0.12435230976186998, .dfn = 1, .dfd = 5, .answer = -6.392502362286429e-12},
        Known{.x = 0.09539106607178865, .dfn = 0.5, .dfd = 2, .answer = -1.1444932232768947e-16},
        Known{.x = 0.09539106607178863, .dfn = 0.5, .dfd = 2, .answer = 1.1224691348622975e-16},
        Known{.x = 0.0953910660717886, .dfn = 0.5, .dfd = 2, .answer = 3.38943149300149e-16},
        Known{.x = 0.09539106607180252, .dfn = 0.5, .dfd = 2, .answer = -1.1334921911137239e-13},
        Known{.x = 0.713205898291791, .dfn = 30, .dfd = 1e4, .answer = -1.7645097185790078e-16},
        Known{.x = 0.7132058982917912, .dfn = 30, .dfd = 1e4, .answer = 3.3611644239374953e-16},
        Known{.x = 0.7132058982917909, .dfn = 30, .dfd = 1e4, .answer = -6.890183861095514e-16},
        Known{.x = 0.7132058982917944, .dfn = 30, .dfd = 1e4, .answer = 1.520057145569146e-14},
        Known{.x = 0.0859217631992127, .dfn = 1, .dfd = 1, .answer = -2.7727459514646444e-15},
        Known{.x = 0.08592176319921187, .dfn = 1, .dfd = 1, .answer = 2.8395347619733846e-15},
        Known{.x = 0.08592176319922616, .dfn = 1, .dfd = 1, .answer = -9.350461748537285e-14},
        // Zeros as dfn → 2 from below, where log f's slope in log x, a − 1,
        // is tiny and its constant c(a) is formed relative to a − 1 (the
        // band was ±3.2e14 ULPs at dfn = 2(1 − 2^-53), ±1e6 at 1.999999).
        Known{.x = 2.1256200563976623e-15,
              .dfn = below_two,
              .dfd = 3,
              .answer = -1.0620705936684555e-31},
        Known{.x = 2.1256200563976627e-15,
              .dfn = below_two,
              .dfd = 3,
              .answer = -7.8419246612417815e-31},
        Known{.x = 2.125620056397662e-15,
              .dfn = below_two,
              .dfd = 3,
              .answer = 5.717783473904871e-31},
        Known{.x = 2.1256200563976663e-15,
              .dfn = below_two,
              .dfd = 3,
              .answer = -6.886061126940172e-30},
        Known{.x = 1.3875295428073602e-11,
              .dfn = 1.999999999998,
              .dfd = 3,
              .answer = -1.0922558708164846e-27},
        Known{.x = 1.38752954280736e-11,
              .dfn = 1.999999999998,
              .dfd = 3,
              .answer = 1.7168230097186028e-27},
        Known{.x = 3.2304045252540246e-06,
              .dfn = 1.999999,
              .dfd = 3,
              .answer = -1.0174209841782736e-21},
        Known{
            .x = 3.2304045252540237e-06, .dfn = 1.999999, .dfd = 3, .answer = 5.25399797992288e-22},
        Known{
            .x = 0.0003230405081869857, .dfn = 1.9999, .dfd = 1e6, .answer = 2.417145003596388e-20},
        Known{.x = 0.00032304050818698574,
              .dfn = 1.9999,
              .dfd = 1e6,
              .answer = -3.842666185352332e-20},
        Known{
            .x = 0.0004895325848289539, .dfn = 1.999, .dfd = 0.5, .answer = 5.760356049143445e-20},
        Known{.x = 0.000489532584828954, .dfn = 1.999, .dfd = 0.5, .answer = -5.93690303741897e-19},
        Known{.x = 0.010967108405439371, .dfn = 1.99, .dfd = 7, .answer = 3.61163020766053e-19},
        Known{.x = 0.010967108405439373, .dfn = 1.99, .dfd = 7, .answer = -2.6395638007672955e-18},
    };
    for (const Known &k : within) {
        INFO("logpdf(" << k.x << ", " << k.dfn << ", " << k.dfd << ")");
        CHECK(ulps(f(Kind::logpdf, k.x, k.dfn, k.dfd), k.answer) <= 4);
    }
    // The corner Tomas ruled on (2026-12-14, "Accept both corners"; ADR
    // 0096): the doubles nearest each zero of log f, where its value (1e-17
    // here) is below its terms' double-double rounding (up to about 2e-30)
    // times 4 ULPs of it. Measured by the
    // re-review over all dfn (each double near the zero, then out to ±1e15):
    // within 0.05 of dfn = 2, at most 2 doubles past 4 ULPs a zero, band ±1,
    // worst 118 ULPs (dfn 1.9000000000000001, dfd 1e6); generic zeros (dfn
    // below 1.9 or above 2.05, dfd down to 1e-8), about 13 doubles a zero at
    // the median, up to 237 (F(1.9, 1e-5): band ±118, worst 3,049), about
    // 3.0e5 ULPs at worst right at an exact zero; and tangent zeros (dfn
    // above 2 where F's peak density passes 1: dfn about 10.5971 at dfd 1e6,
    // 13.4563 at 50, 30 at 16.659, 1000 at 11.008), where the two zeros merge
    // into a double root and the band grows without bound near that curve
    // (±1.0e8 to 1.8e8 ULPs at the double next to it, worst 3.5e10 with a
    // below 10 and 1.6e11 in the Stirling branch; ±7.5e4 to 1.3e6 at dfn (1
    // + 1e-10); ±18 to 56 at dfn (1 + 1e-3)), inherent to the double root.
    // The absolute error is at most about 2e-30 everywhere measured (1.8 to
    // 1.9e-30 at the tangent zeros near dfn 10.597, dfd 1e6). Each is held to
    // its absolute error.
    constexpr std::array corner = {
        Known{.x = 0.1243523097604822, .dfn = 1, .dfd = 5, .answer = -1.3212611188895888e-17},
        Known{.x = 0.12435230976048221, .dfn = 1, .dfd = 5, .answer = -7.713750268596076e-17},
        Known{.x = 0.12435230976048219, .dfn = 1, .dfd = 5, .answer = 5.071228030816898e-17},
        Known{.x = 0.12435230976048224, .dfn = 1, .dfd = 5, .answer = -2.0498728568009047e-16},
        Known{.x = 0.12435230976048216, .dfn = 1, .dfd = 5, .answer = 1.7856206330229874e-16},
        Known{.x = 0.09539106607178864, .dfn = 0.5, .dfd = 2, .answer = -1.1012044207298716e-18},
        Known{.x = 0.08592176319921228, .dfn = 1, .dfd = 1, .answer = 3.339440525436416e-17},
        Known{.x = 0.0859217631992123, .dfn = 1, .dfd = 1, .answer = -6.014360663626964e-17},
        Known{.x = 0.08592176319921227, .dfn = 1, .dfd = 1, .answer = 1.2693241714499798e-16},
        Known{.x = 3.230404525254024e-06,
              .dfn = 1.999999,
              .dfd = 3,
              .answer = -2.460105930929928e-22},
        // A tangent zero: dfn 1e-6 above 10.597111481261781, where F(dfn,
        // 1e6)'s peak density is 1; its two zeros are 0.0007 apart.
        Known{.x = 0.8109147148826347,
              .dfn = 10.597122078373262,
              .dfd = 1e6,
              .answer = -8.634469882001898e-21},
    };
    constexpr double absolute = 2e-30;
    for (const Known &k : corner) {
        INFO("logpdf(" << k.x << ", " << k.dfn << ", " << k.dfd << ")");
        CHECK(std::abs(f(Kind::logpdf, k.x, k.dfn, k.dfd) - k.answer) <= absolute);
    }
}

TEST_CASE("F answers its edges") {
    constexpr double dfn = 3;
    constexpr double dfd = 7;
    for (const double below : {-1.0, -inf}) {
        INFO("x = " << below);
        CHECK(f(Kind::cdf, below, dfn, dfd) == 0);
        CHECK(f(Kind::sf, below, dfn, dfd) == 1);
        CHECK(f(Kind::logsf, below, dfn, dfd) == 0);
        CHECK(f(Kind::logcdf, below, dfn, dfd) == -inf);
        CHECK(f(Kind::pdf, below, dfn, dfd) == 0);
        CHECK(f(Kind::logpdf, below, dfn, dfd) == -inf);
    }
    CHECK(f(Kind::cdf, inf, dfn, dfd) == 1);
    CHECK(f(Kind::sf, inf, dfn, dfd) == 0);
    CHECK(f(Kind::logsf, inf, dfn, dfd) == -inf);
    CHECK(f(Kind::logcdf, inf, dfn, dfd) == 0);
    CHECK(f(Kind::pdf, inf, dfn, dfd) == 0);
    CHECK(f(Kind::logpdf, inf, dfn, dfd) == -inf);

    // At 0, the support's lower end: a pole below 2 numerator degrees of
    // freedom, the limit 1 at 2, 0 above, whatever dfd.
    CHECK(f(Kind::cdf, 0, dfn, dfd) == 0);
    CHECK(f(Kind::sf, 0, dfn, dfd) == 1);
    CHECK(f(Kind::logsf, 0, dfn, dfd) == 0);
    CHECK(f(Kind::logcdf, 0, dfn, dfd) == -inf);
    CHECK(f(Kind::pdf, 0, 1, dfd) == inf);
    CHECK(f(Kind::pdf, 0, 2, dfd) == 1);
    CHECK(f(Kind::pdf, 0, 3, dfd) == 0);
    CHECK(f(Kind::logpdf, 0, 1, dfd) == inf);
    CHECK(f(Kind::logpdf, 0, 2, dfd) == 0);
    CHECK(f(Kind::logpdf, 0, 3, dfd) == -inf);

    CHECK(f(Kind::ppf, 0, dfn, dfd) == 0);
    CHECK(f(Kind::ppf, 1, dfn, dfd) == inf);
    CHECK(f(Kind::isf, 0, dfn, dfd) == inf);
    CHECK(f(Kind::isf, 1, dfn, dfd) == 0);
}

TEST_CASE("F: NaN in, NaN out") {
    constexpr double first = 0.5;
    for (const Kind kind : kinds) {
        INFO(kind_name(kind));
        CHECK(std::isnan(f(kind, not_a_number, 1, 1)));
        CHECK(std::isnan(f(kind, first, not_a_number, 1)));
        CHECK(std::isnan(f(kind, first, 1, not_a_number)));
    }
}

TEST_CASE("F's refusals") {
    constexpr double first = 0.5;
    constexpr std::array bad_dfs = {0.0, -1.0, inf};
    constexpr std::array bad_ps = {-0.1, 1.1};
    for (const Kind kind : kinds) {
        for (const double df : bad_dfs) {
            check_refused(kind, first, df, 1, "dfn", df);
            check_refused(kind, first, 1, df, "dfd", df);
        }
    }
    for (const Kind kind : {Kind::ppf, Kind::isf}) {
        for (const double p : bad_ps) {
            check_refused(kind, p, 1, 1, "p", p);
        }
    }
}

namespace {

/// The calls of the extremes' grid Boost.Math failed (Boost 1.93.0, found
/// 2026-12-13), each reported then as sqlearn's bug: its incomplete beta
/// answered ±28209 at x = 1 when one df is 1e10 and the other 1e300 or
/// more; its log of the incomplete beta (libeta) NaN at x = 1e-300 and the
/// smallest double when dfn is 1e300 or more; and its ibeta_inv found no
/// root for p ≤ 1e-300 with one df 1e-300. sqlearn's own F answers them.
constexpr std::array former_limits = {
    Call{.kind = Kind::cdf, .first = 1, .parameter = 1e10, .second = 1e300},
    Call{.kind = Kind::cdf, .first = 1, .parameter = 1e10, .second = most},
    Call{.kind = Kind::cdf, .first = 1, .parameter = 1e300, .second = 1e10},
    Call{.kind = Kind::cdf, .first = 1, .parameter = most, .second = 1e10},
    Call{.kind = Kind::sf, .first = 1, .parameter = 1e10, .second = 1e300},
    Call{.kind = Kind::sf, .first = 1, .parameter = 1e10, .second = most},
    Call{.kind = Kind::sf, .first = 1, .parameter = 1e300, .second = 1e10},
    Call{.kind = Kind::sf, .first = 1, .parameter = most, .second = 1e10},
    Call{.kind = Kind::logsf, .first = 1, .parameter = 1e10, .second = 1e300},
    Call{.kind = Kind::logsf, .first = 1, .parameter = 1e10, .second = most},
    Call{.kind = Kind::logsf, .first = 1, .parameter = 1e300, .second = 1e10},
    Call{.kind = Kind::logsf, .first = 1, .parameter = most, .second = 1e10},
    Call{.kind = Kind::logcdf, .first = 1, .parameter = 1e10, .second = 1e300},
    Call{.kind = Kind::logcdf, .first = 1, .parameter = 1e10, .second = most},
    Call{.kind = Kind::logcdf, .first = least, .parameter = 1e300, .second = 1e-300},
    Call{.kind = Kind::logcdf, .first = least, .parameter = 1e300, .second = 1e-10},
    Call{.kind = Kind::logcdf, .first = least, .parameter = 1e300, .second = 1},
    Call{.kind = Kind::logcdf, .first = least, .parameter = 1e300, .second = 2},
    Call{.kind = Kind::logcdf, .first = least, .parameter = 1e300, .second = 1e10},
    Call{.kind = Kind::logcdf, .first = least, .parameter = 1e300, .second = 1e300},
    Call{.kind = Kind::logcdf, .first = least, .parameter = most, .second = 1e-300},
    Call{.kind = Kind::logcdf, .first = least, .parameter = most, .second = 1e-10},
    Call{.kind = Kind::logcdf, .first = least, .parameter = most, .second = 1},
    Call{.kind = Kind::logcdf, .first = least, .parameter = most, .second = 2},
    Call{.kind = Kind::logcdf, .first = least, .parameter = most, .second = 1e10},
    Call{.kind = Kind::logcdf, .first = least, .parameter = most, .second = 1e300},
    Call{.kind = Kind::logcdf, .first = least, .parameter = most, .second = most},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = 1e300, .second = 1e-10},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = 1e300, .second = 1},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = 1e300, .second = 2},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = 1e300, .second = 1e10},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = 1e300, .second = 1e300},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = 1e300, .second = most},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = most, .second = 1e-10},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = most, .second = 1},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = most, .second = 2},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = most, .second = 1e10},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = most, .second = 1e300},
    Call{.kind = Kind::logcdf, .first = 1e-300, .parameter = most, .second = most},
    Call{.kind = Kind::ppf, .first = 1e-300, .parameter = 1, .second = 1e-300},
    Call{.kind = Kind::ppf, .first = 1e-300, .parameter = 1e10, .second = 1e-300},
    Call{.kind = Kind::ppf, .first = least, .parameter = 1e10, .second = 1e-300},
    Call{.kind = Kind::isf, .first = 1e-300, .parameter = 1e-300, .second = 1e10},
    Call{.kind = Kind::isf, .first = least, .parameter = 1e-300, .second = 1e10},
};

/// Check that F with these degrees of freedom answers each kind at each
/// extreme x (p for ppf and isf), never NaN; and its density and log
/// density inside the support (check_density).
/// @param dfn The numerator's degrees of freedom.
/// @param dfd The denominator's degrees of freedom.
void check_extremes(double dfn, double dfd) {
    constexpr std::array xs = {-most, -1.0, 0.0, least, 1e-300, 1.0, 1e10, 1e300, most};
    constexpr std::array ps = {0.0, least, 1e-300, 0.5, 1 - eps, 1.0};
    for (const Kind kind : kinds) {
        const bool inverse = is_inverse(kind);
        for (const double first :
             inverse ? std::span<const double>(ps) : std::span<const double>(xs)) {
            INFO(kind_name(kind) << "(" << first << ", dfn = " << dfn << ", dfd = " << dfd << ")");
            CHECK(!std::isnan(f(kind, first, dfn, dfd)));
        }
    }
    for (const double x : xs) {
        if (x <= 0 || std::isinf(x)) {
            continue;
        }
        INFO("density at " << x << ", dfn = " << dfn << ", dfd = " << dfd);
        check_density(f(Kind::pdf, x, dfn, dfd), f(Kind::logpdf, x, dfn, dfd), dfn >= 2,
                      dfn != most && dfd != most);
    }
}

} // namespace

TEST_CASE("F with extreme degrees of freedom or x answers, never NaN, its density finite") {
    constexpr std::array dfs = {least, 1e-310, 1e-300, 1e-10, 1.0, 2.0, 1e10, 1e300, most};
    for (const double dfn : dfs) {
        for (const double dfd : dfs) {
            check_extremes(dfn, dfd);
        }
    }
}

TEST_CASE("F answers the calls Boost.Math failed, and the least degrees of freedom") {
    for (const Call &call : former_limits) {
        INFO(kind_name(call.kind) << "(" << call.first << ", dfn = " << call.parameter
                                  << ", dfd = " << call.second << ")");
        double answer = not_a_number;
        CHECK_NOTHROW(answer = f(call.kind, call.first, call.parameter, call.second));
        CHECK(!std::isnan(answer));
    }
    // The least degrees of freedom, whose half is 0: the tails to first
    // order in it (a two-point limit with both least), the density and the
    // inverses answered.
    constexpr double half = 0.5;
    CHECK(f(Kind::cdf, 1, least, least) == half);
    CHECK(f(Kind::ppf, half, least, 1) == 0);
    for (const Kind kind : kinds) {
        INFO(kind_name(kind));
        CHECK(!std::isnan(f(kind, half, least, 1)));
        CHECK(!std::isnan(f(kind, half, 1, least)));
    }
}

TEST_CASE("F near the mean at huge degrees of freedom answers, its tails summing to 1") {
    // The fuzzer's input: logcdf(0.96875; 3.7e270, 3.7e270) was NaN, the
    // asymptotic expansion's powers of w0 underflowing as its powers of z0²
    // overflowed (from degrees of freedom of 1e100: cdf(0.96875; 1e100,
    // 1e100) too).
    constexpr double fuzzed = 3.6958690892803925e+270;
    constexpr std::array dfs = {1e100, 1e150, 1e200, fuzzed, 1e300, most};
    constexpr std::array xs = {0.5, 0.96875, 0.99999, 1.0, 1.03125, 2.0};
    constexpr double sum_within = 1e-12;
    for (const double df : dfs) {
        for (const double x : xs) {
            INFO("x = " << x << ", dfn = dfd = " << df);
            const double cdf = f(Kind::cdf, x, df, df);
            const double sf = f(Kind::sf, x, df, df);
            CHECK(std::abs(cdf + sf - 1) <= sum_within);
            for (const Kind kind : kinds) {
                if (!is_inverse(kind)) {
                    INFO(kind_name(kind));
                    CHECK(!std::isnan(f(kind, x, df, df)));
                }
            }
        }
    }
    // The fuzzed call's exact value, mpmath's at 200 bits (0 ULPs).
    constexpr double fuzzed_x = 0.96875;
    constexpr double fuzzed_logcdf = -4.656506373738827e266;
    CHECK(ulps(f(Kind::logcdf, fuzzed_x, fuzzed, fuzzed), fuzzed_logcdf) <= 4);
    // With equal degrees of freedom F(x) and 1/F are tails of each other:
    // cdf(x) = sf(1/x), logcdf(x) = logsf(1/x), at x with an exact 1/x.
    constexpr std::array<std::pair<double, double>, 3> inverses = {
        std::pair{0.5, 2.0}, std::pair{0.25, 4.0}, std::pair{1.0, 1.0}};
    for (const auto &[x, inverse] : inverses) {
        for (const double df : dfs) {
            INFO("x = " << x << ", dfn = dfd = " << df);
            CHECK(ulps(f(Kind::cdf, x, df, df), f(Kind::sf, inverse, df, df)) <= 4);
            CHECK(ulps(f(Kind::logcdf, x, df, df), f(Kind::logsf, inverse, df, df)) <= 4);
        }
    }
}

TEST_CASE("F: cdf + sf = 1, cdf rises, logcdf and logsf are their logs, isf inverts sf") {
    rc::prop("F's identities", [] {
        // Each drawn in thousandths: each df's log10 in [−2, 4], and x's
        // log10 in [−4, 4].
        constexpr double thousandth = 1e-3;
        constexpr int least_log_df = -2'000;
        constexpr int most_log_df = 4'000;
        constexpr int most_log_x = 4'000;
        constexpr double base = 10;
        const auto scaled = [](int i) { return i * thousandth; };
        const auto log_df = rc::gen::map(rc::gen::inRange(least_log_df, most_log_df + 1), scaled);
        const double dfn = std::pow(base, *log_df);
        const double dfd = std::pow(base, *log_df);
        const double x =
            std::pow(base, *rc::gen::map(rc::gen::inRange(-most_log_x, most_log_x + 1), scaled));
        const double step = x * *rc::gen::map(rc::gen::inRange(1, most_log_x + 1), scaled);
        const double cdf = f(Kind::cdf, x, dfn, dfd);
        const double sf = f(Kind::sf, x, dfn, dfd);

        // Within 2ε: both tails come from one, the other its complement in
        // double-double, so each is within an ULP of a pair summing to 1.
        constexpr double smallest_both = 1e-3;
        constexpr double sum_within = 2 * eps;
        if (cdf >= smallest_both && sf >= smallest_both) {
            RC_ASSERT(std::abs(cdf + sf - 1) <= sum_within);
        }
        RC_ASSERT(f(Kind::cdf, x + step, dfn, dfd) >= cdf);

        // logcdf and logsf are within an ULP of the logs of the exact tails,
        // and cdf and sf within an ULP of those tails: the log of either
        // rounded tail differs by up to its relative rounding (2ε) beside
        // the log's own ε|log|.
        const auto log_within = [](double log_tail) { return 3 * eps * (1 + std::abs(log_tail)); };
        if (cdf >= std::numeric_limits<double>::min()) {
            const double log_cdf = std::log(cdf);
            RC_ASSERT(std::abs(f(Kind::logcdf, x, dfn, dfd) - log_cdf) <= log_within(log_cdf));
        }
        constexpr double smallest_tail = 1e-300;
        if (sf >= smallest_tail) {
            const double log_sf = std::log(sf);
            RC_ASSERT(std::abs(f(Kind::logsf, x, dfn, dfd) - log_sf) <= log_within(log_sf));
        }
        constexpr double largest_tail = 0.999;
        constexpr double within = 1e-10;
        RC_PRE(sf >= smallest_tail && sf <= largest_tail);
        RC_ASSERT(std::abs(f(Kind::isf, sf, dfn, dfd) - x) <= within * x);
    });
}
