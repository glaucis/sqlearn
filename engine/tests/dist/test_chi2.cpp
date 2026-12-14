/// @file
/// The dist group's chi² distribution: values known from mpmath, within 4
/// ULPs where Boost missed, the edges answered first (below the support and at 0,
/// where the density has a pole, a limit or a zero by its degrees of
/// freedom), NaN in and NaN out, the refusals of impossible degrees of
/// freedom, degrees of freedom that are not whole, extreme ones answered and
/// never NaN, and the identities that tie the kinds together.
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

namespace {

using sq::dist::chi2;
using sq::dist::Kind;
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

/// Check that chi2(kind, first, df) refuses, naming `argument` and its
/// value, with a reason and a fix.
/// @param kind The kind.
/// @param first Its first argument, x or p.
/// @param df The degrees of freedom.
/// @param argument The argument's name the message must hold.
/// @param value The argument's value the message must hold.
void check_refused(Kind kind, double first, double df, std::string_view argument, double value) {
    sq::dist::testing::check_refused(
        "chi2", kind, [&] { return chi2(kind, first, df); }, argument, value);
}

} // namespace

TEST_CASE("chi²'s known values") {
    // With two degrees of freedom the upper tail is e^(−x/2):
    // mp.gammainc(1, 5, mp.inf, regularized=True) = mp.exp(-5), and at
    // x = 1400 mp.exp(-700), the far tail, near the doubles' underflow
    // (at 50 digits).
    constexpr double ten = 10;
    constexpr double tail_at_ten = 0.006737946999085467;
    CHECK(ulps(chi2(Kind::sf, ten, 2), tail_at_ten) <= 8);
    constexpr double far = 1400;
    constexpr double far_tail = 9.85967654375977e-305;
    CHECK(ulps(chi2(Kind::sf, far, 2), far_tail) <= 8);

    // The textbook critical value: the root of
    // mp.gammainc(1.5, x/2, mp.inf, regularized=True) = 0.05 at 50 digits.
    constexpr double level = 0.05;
    constexpr double critical = 7.81472790325118;
    CHECK(ulps(chi2(Kind::isf, level, 3), critical) <= 16);

    // Degrees of freedom that are not whole:
    // mp.gammainc(0.75, 0, 0.25, regularized=True) at 50 digits.
    constexpr double half = 0.5;
    constexpr double not_whole = 1.5;
    constexpr double cdf_at_half = 0.3465601971591895;
    CHECK(ulps(chi2(Kind::cdf, half, not_whole), cdf_at_half) <= 8);
}

TEST_CASE("chi²'s logcdf, finite where the lower tail underflows") {
    // mpmath at 50 digits on the same doubles:
    // mp.log(mp.gammainc(df/2, 0, x/2, regularized=True)). At x = 1e-300 with
    // df 3 the lower tail underflows (2.7e-451); at x = 40 it is near 1.
    struct Value {
        double x;
        double df;
        double answer;
    };
    constexpr std::array values = {
        Value{.x = 4, .df = 3, .answer = -0.303085606692779},
        Value{.x = 0.5, .df = 1.5, .answer = -1.0596987462661946},
        Value{.x = 40, .df = 3, .answer = -1.0655090391021336e-08},
        Value{.x = 1e-300, .df = 0.5, .answer = -172.7688969332716},
        Value{.x = 1e-300, .df = 3, .answer = -1037.4876954886333},
    };
    for (const Value &v : values) {
        INFO("logcdf(" << v.x << ", " << v.df << ")");
        const double answer = chi2(Kind::logcdf, v.x, v.df);
        CHECK(std::isfinite(answer));
        CHECK(ulps(answer, v.answer) <= 4);
    }
    constexpr double tiny = 1e-300;
    CHECK(chi2(Kind::cdf, tiny, 3) == 0);
}

TEST_CASE("chi² within 4 ULPs where Boost misses") {
    // mpmath on the same doubles (references.py's expressions, a = df/2 and
    // z = x/2: below the mean a·log(z) − z − mp.loggamma(a + 1) +
    // mp.log(mp.hyp1f1(1, a + 1, z)), above it mp.gammainc(a, z, mp.inf,
    // regularized=True), each tail's log near 0 the log1p of the other; for
    // df of 2000 and more near the mean Temme's expansion at full precision,
    // its 18 coefficients exact rationals, agreeing with those at df = 2000
    // to 1e-58; the inverses by mp.findroot on the tails' logs), at 200 bits
    // plus twice |log2 df|, and at 160 more,
    // agreeing. Beside each, what Boost's chi² answered (ULPs, or what it
    // gave).
    struct Known {
        Kind kind;
        double first;
        double df;
        double answer;
    };
    constexpr std::array points = {
        // A large df: Boost loses about df·ε: 286673683, 139578, 95718222,
        // 93300409, 3341392, 1499 and 3094 ULPs.
        Known{.kind = Kind::pdf,
              .first = 1000512773.722767,
              .df = 1e9,
              .answer = 2.581770327090339e-34},
        Known{.kind = Kind::logpdf,
              .first = 998344117.6852958,
              .df = 1e9,
              .answer = -697.8697122363003},
        Known{.kind = Kind::cdf,
              .first = 998344117.6852958,
              .df = 1e9,
              .answer = 9.999999999544486e-301},
        Known{.kind = Kind::sf,
              .first = 1001657710.9644405,
              .df = 1e9,
              .answer = 1.0000000000304142e-300},
        Known{.kind = Kind::logsf,
              .first = 1000512773.722767,
              .df = 1e9,
              .answer = -69.0775527898353},
        Known{.kind = Kind::logcdf,
              .first = 999926441.0465885,
              .df = 1e9,
              .answer = -2.995732273552504},
        Known{
            .kind = Kind::cdf, .first = 999999999.3333334, .df = 1e9, .answer = 0.5000000000003537},
        // Moderate df, Boost's own error: 475, 156, 214, 319 and 7 ULPs.
        Known{.kind = Kind::pdf, .first = 1e-300, .df = 2.5, .answer = 4.638648042895004e-76},
        Known{
            .kind = Kind::sf, .first = 453.943082238799, .df = 1, .answer = 9.999999999999955e-101},
        Known{.kind = Kind::cdf,
              .first = 570.4494208964034,
              .df = 1000,
              .answer = 9.999999999999985e-31},
        Known{.kind = Kind::pdf,
              .first = 570.4494208964034,
              .df = 1000,
              .answer = 3.787916838238961e-31},
        Known{.kind = Kind::cdf, .first = 0.0075, .df = 7.5, .answer = 4.803795742390535e-11},
        // logsf past sf's underflow: Boost's log of 0, −∞.
        Known{.kind = Kind::logsf, .first = 1e6, .df = 7.5, .answer = -499965.40031079075},
        Known{.kind = Kind::logsf, .first = 1500, .df = 3, .answer = -746.5685151578195},
        Known{.kind = Kind::logsf, .first = 1e300, .df = 2.5, .answer = -5e299},
        // The least x with a small df: Boost answered 0 for cdf and logsf.
        Known{.kind = Kind::cdf, .first = least, .df = 1e-3, .answer = 0.689162485827154},
        Known{.kind = Kind::logsf, .first = least, .df = 1e-3, .answer = -1.1684849658007077},
        // The inverses: 129, 1298, 165, 17, 58 and 286 ULPs; at the least p
        // 1.8e12 and 1.3e10, and with df = 1e10 Boost found no root.
        Known{.kind = Kind::ppf, .first = 0.75, .df = 0.01, .answer = 1.1597989856543723e-25},
        Known{.kind = Kind::ppf, .first = 1e-100, .df = 1e9, .answer = 999048923.2507614},
        Known{.kind = Kind::ppf, .first = least, .df = 3, .answer = 7.014185276908186e-216},
        Known{.kind = Kind::isf, .first = 0.1, .df = 1e-3, .answer = 3.431988699168138e-92},
        Known{.kind = Kind::ppf, .first = 1e-300, .df = 1e9, .answer = 998344117.6852958},
        Known{.kind = Kind::isf, .first = 1e-300, .df = 1e9, .answer = 1001657710.9644405},
        Known{.kind = Kind::isf, .first = least, .df = 1.5, .answer = 1485.16784168784},
        Known{.kind = Kind::isf, .first = least, .df = 1e10, .answer = 10005441098.545345},
        Known{.kind = Kind::ppf, .first = least, .df = 1e10, .answer = 9994560873.109709},
        Known{.kind = Kind::isf, .first = 1e-300, .df = 1e-300, .answer = 0.1647440592414405},
        // The extremes, where Boost refused: the largest df; the least df,
        // whose half rounds to 0 (Q = a E1(z), a = 2.5e-324).
        Known{.kind = Kind::pdf, .first = 1e10, .df = most, .answer = 0},
        Known{.kind = Kind::logpdf, .first = 1e300, .df = most, .answer = -inf},
        Known{.kind = Kind::sf, .first = 0.5, .df = least, .answer = least},
        Known{.kind = Kind::logsf, .first = 0.5, .df = least, .answer = -745.0898889264722},
        Known{.kind = Kind::pdf, .first = 0.5, .df = least, .answer = least},
        // At the largest df the inverses' roots lie within a few sd (2e154) of
        // the mean, far below half an ULP of the largest double (2^970): they
        // round to it, never to ∞.
        Known{.kind = Kind::isf, .first = 0.3, .df = most, .answer = most},
        Known{.kind = Kind::isf, .first = 1e-300, .df = most, .answer = most},
        Known{.kind = Kind::ppf, .first = 0.7, .df = most, .answer = most},
        // The logcdf points Task 1 found: sqlearn's earlier log of the lower
        // tail, 17, 9, 8, 9, 9, 39, 15, 65, 17, 11, 19 and 15 ULPs (mpmath at
        // 50 digits, agreeing at 70).
        Known{.kind = Kind::logcdf,
              .first = 88.08364359156484,
              .df = 1198.3150198079354,
              .answer = -1012.956627310912},
        Known{.kind = Kind::logcdf,
              .first = 20.33248226257436,
              .df = 709.9803351004412,
              .answer = -920.2886177545098},
        Known{.kind = Kind::logcdf,
              .first = 9.665682347678546,
              .df = 500,
              .answer = -744.9999999992644},
        Known{.kind = Kind::logcdf,
              .first = 313.4221517335596,
              .df = 1963.1002604767464,
              .answer = -980.2295635464728},
        Known{.kind = Kind::logcdf,
              .first = 434.3659999524565,
              .df = 2289.81839412269,
              .answer = -979.7329525341263},
        Known{.kind = Kind::logcdf,
              .first = 9998.122944082967,
              .df = 1e4,
              .answer = -0.699999999999995},
        Known{.kind = Kind::logcdf,
              .first = 462.7097242725658,
              .df = 2001,
              .answer = -699.9999999976916},
        Known{.kind = Kind::logcdf,
              .first = 588913.8392949575,
              .df = 589671.5660585676,
              .answer = -1.415645180116379},
        Known{.kind = Kind::logcdf,
              .first = 26.70607864644633,
              .df = 29.852720693429657,
              .answer = -0.9977714429086946},
        Known{.kind = Kind::logcdf,
              .first = 18.19943466836602,
              .df = 24.977278158014254,
              .answer = -1.7894829844117772},
        Known{.kind = Kind::logcdf,
              .first = 28.756103565308038,
              .df = 29.187367436715807,
              .answer = -0.6688916000749288},
        Known{.kind = Kind::logcdf,
              .first = 0.0711166608310321,
              .df = 0.27614682725998474,
              .answer = -0.3999916409217383},
    };
    for (const Known &k : points) {
        INFO(kind_name(k.kind) << "(" << k.first << ", " << k.df << ")");
        const double answer = chi2(k.kind, k.first, k.df);
        // Exact at 0 and the largest double: ∞ is only 1 ULP from it.
        if (std::isinf(k.answer) || k.answer == 0 || k.answer == most) {
            CHECK(answer == k.answer);
        } else {
            CHECK(ulps(answer, k.answer) <= 4);
        }
    }
}

TEST_CASE("chi²'s log density around its zeros") {
    // mpmath at 700 bits on the same doubles: (k/2 − 1) log x − x/2 − (k/2)
    // log 2 − ln Γ(k/2). log f is formed as (a − 1) log z − z − log Γ(a) −
    // log 2 with a − 1 exact and log Γ within about 1e-30 (before: 2.3e7
    // ULPs at df = 1's zero, 1.3e7 at df = 0.5's).
    struct Known {
        double x;
        double df;
        double answer;
    };
    constexpr std::array within = {
        Known{.x = 0.13856179721077178, .df = 1, .answer = -3.5189356284627635e-16},
        Known{.x = 0.1385617972107716, .df = 1, .answer = 3.323088369135888e-16},
        Known{.x = 0.13856179721077252, .df = 1, .answer = -3.4308043617656605e-15},
        Known{.x = 0.13856179721074394, .df = 1, .answer = 1.1402394093035456e-13},
        Known{.x = 0.13061645638817515, .df = 0.5, .answer = -2.1618035657407996e-16},
        Known{.x = 0.1306164563881751, .df = 0.5, .answer = 1.3032038006256475e-16},
        Known{.x = 0.1306164563881752, .df = 0.5, .answer = -5.626810932107245e-16},
        Known{.x = 0.13061645638820288, .df = 0.5, .answer = -1.732932983065612e-13},
    };
    for (const Known &k : within) {
        INFO("logpdf(" << k.x << ", " << k.df << ")");
        CHECK(ulps(chi2(Kind::logpdf, k.x, k.df), k.answer) <= 4);
    }
    // The corner (test_f.cpp's, the band around each zero of log f, ruled on
    // by Tomas, 2026-12-14; ADR 0096): the doubles nearest the zeros, held to
    // their absolute error.
    constexpr std::array corner = {
        Known{.x = 0.1385617972107717, .df = 1, .answer = -9.79236296634387e-18},
        Known{.x = 0.13856179721077172, .df = 1, .answer = -1.2382609625965472e-16},
        Known{.x = 0.13856179721077166, .df = 1, .answer = 1.04241370326967e-16},
        Known{.x = 0.13061645638817512, .df = 0.5, .answer = -4.2929988255757625e-17},
    };
    constexpr double absolute = 2e-30;
    for (const Known &k : corner) {
        INFO("logpdf(" << k.x << ", " << k.df << ")");
        CHECK(std::abs(chi2(Kind::logpdf, k.x, k.df) - k.answer) <= absolute);
    }
}

TEST_CASE("chi² answers its edges") {
    constexpr double df = 3;
    // Below the support, and either infinity.
    for (const double below : {-1.0, -inf}) {
        INFO("x = " << below);
        CHECK(chi2(Kind::cdf, below, df) == 0);
        CHECK(chi2(Kind::sf, below, df) == 1);
        CHECK(chi2(Kind::logsf, below, df) == 0);
        CHECK(chi2(Kind::logcdf, below, df) == -inf);
        CHECK(chi2(Kind::pdf, below, df) == 0);
        CHECK(chi2(Kind::logpdf, below, df) == -inf);
    }
    CHECK(chi2(Kind::cdf, inf, df) == 1);
    CHECK(chi2(Kind::sf, inf, df) == 0);
    CHECK(chi2(Kind::logsf, inf, df) == -inf);
    CHECK(chi2(Kind::logcdf, inf, df) == 0);
    CHECK(chi2(Kind::pdf, inf, df) == 0);
    CHECK(chi2(Kind::logpdf, inf, df) == -inf);

    // At 0, the support's lower end: a pole below 2 degrees of freedom, the
    // limit 1/2 at 2, 0 above.
    CHECK(chi2(Kind::cdf, 0, df) == 0);
    CHECK(chi2(Kind::sf, 0, df) == 1);
    CHECK(chi2(Kind::logsf, 0, df) == 0);
    CHECK(chi2(Kind::logcdf, 0, df) == -inf);
    CHECK(chi2(Kind::pdf, 0, 1) == inf);
    constexpr double limit = 0.5;
    CHECK(chi2(Kind::pdf, 0, 2) == limit);
    CHECK(chi2(Kind::pdf, 0, 3) == 0);
    CHECK(chi2(Kind::logpdf, 0, 1) == inf);
    CHECK(chi2(Kind::logpdf, 0, 2) == std::log(limit));
    CHECK(chi2(Kind::logpdf, 0, 3) == -inf);

    CHECK(chi2(Kind::ppf, 0, df) == 0);
    CHECK(chi2(Kind::ppf, 1, df) == inf);
    CHECK(chi2(Kind::isf, 0, df) == inf);
    CHECK(chi2(Kind::isf, 1, df) == 0);
}

TEST_CASE("chi²: NaN in, NaN out") {
    constexpr double first = 0.5;
    for (const Kind kind : kinds) {
        INFO(kind_name(kind));
        CHECK(std::isnan(chi2(kind, not_a_number, 1)));
        CHECK(std::isnan(chi2(kind, first, not_a_number)));
    }
}

TEST_CASE("chi²'s refusals") {
    constexpr double first = 0.5;
    constexpr std::array bad_dfs = {0.0, -1.0, inf};
    constexpr std::array bad_ps = {-0.1, 1.1};
    for (const Kind kind : kinds) {
        for (const double df : bad_dfs) {
            check_refused(kind, first, df, "df", df);
        }
    }
    for (const Kind kind : {Kind::ppf, Kind::isf}) {
        for (const double p : bad_ps) {
            check_refused(kind, p, 1, "p", p);
        }
    }
}

namespace {

/// Check that chi² with these degrees of freedom answers each kind at each
/// extreme x (p for ppf and isf), never NaN; and its density and log density
/// inside the support (check_density).
/// @param df The degrees of freedom.
void check_extremes(double df) {
    constexpr std::array xs = {-most, -1.0, 0.0, least, 1e-300, 1.0, 1e10, 1e300, most};
    constexpr std::array ps = {0.0, least, 1e-300, 0.5, 1 - eps, 1.0};
    for (const Kind kind : kinds) {
        for (const double first :
             is_inverse(kind) ? std::span<const double>(ps) : std::span<const double>(xs)) {
            INFO(kind_name(kind) << "(" << first << ", df = " << df << ")");
            CHECK(!std::isnan(chi2(kind, first, df)));
        }
    }
    for (const double x : xs) {
        if (x <= 0 || std::isinf(x)) {
            continue;
        }
        INFO("density at " << x << ", df = " << df);
        check_density(chi2(Kind::pdf, x, df), chi2(Kind::logpdf, x, df), df >= 2, df != most);
    }
}

} // namespace

TEST_CASE("chi² at the largest degrees of freedom answers what the exact values round to") {
    // With df the largest double, a = df/2: below x = df every lower tail and
    // density lies below the least double and their logs below −1.8e308 (a φ
    // ≥ 1.6e309 up to x = 1e300); at x = df (λ = 1) each tail is ½ ∓
    // 1/(3√(2πa)), which rounds to ½, and the density is 1/(2√(2πa)) to
    // 1/(12a) (mpmath at 60 digits); every inverse inside (0, 1) rounds to
    // the largest double.
    constexpr std::array inside = {least, 1e-300, 1.0, 1e10, 1e300};
    for (const double x : inside) {
        INFO("x = " << x);
        CHECK(chi2(Kind::pdf, x, most) == 0);
        CHECK(chi2(Kind::logpdf, x, most) == -inf);
        CHECK(chi2(Kind::cdf, x, most) == 0);
        CHECK(chi2(Kind::logcdf, x, most) == -inf);
        CHECK(chi2(Kind::sf, x, most) == 1);
        CHECK(chi2(Kind::logsf, x, most) == 0);
    }
    constexpr double density_at_mean = 2.1039590755465564e-155;
    constexpr double log_density_at_mean = -356.15686857017664;
    constexpr double half = 0.5;
    constexpr double log_half = -0.6931471805599453;
    CHECK(ulps(chi2(Kind::pdf, most, most), density_at_mean) <= 4);
    CHECK(ulps(chi2(Kind::logpdf, most, most), log_density_at_mean) <= 4);
    CHECK(chi2(Kind::cdf, most, most) == half);
    CHECK(chi2(Kind::sf, most, most) == half);
    CHECK(chi2(Kind::logcdf, most, most) == log_half);
    CHECK(chi2(Kind::logsf, most, most) == log_half);
    constexpr std::array ps = {least, 1e-300, 0.3, 0.5, 0.7, 1 - eps};
    for (const double p : ps) {
        INFO("p = " << p);
        CHECK(chi2(Kind::ppf, p, most) == most);
        CHECK(chi2(Kind::isf, p, most) == most);
    }
}

TEST_CASE("chi² with extreme degrees of freedom or x answers, never NaN, its density finite") {
    // The least df too, whose half rounds to 0 (Boost refused it), and the
    // largest, where Boost's density answered NaN and its ppf at the least p
    // with 1e10 found no root: sqlearn's own incomplete gamma answers them.
    constexpr std::array dfs = {least, 1e-300, 1e-10, 1.0, 2.0, 1e10, 1e300, most};
    for (const double df : dfs) {
        check_extremes(df);
    }
}

TEST_CASE("chi²: cdf + sf = 1, cdf rises, logcdf and logsf are their logs, isf inverts sf") {
    rc::prop("chi²'s identities", [] {
        // Each drawn in thousandths: df's log10 in [−2, 4], and x = df ·
        // 10^u, u in [−3, 2].
        constexpr double thousandth = 1e-3;
        constexpr int least_log_df = -2'000;
        constexpr int most_log_df = 4'000;
        constexpr int least_u = -3'000;
        constexpr int most_u = 2'000;
        constexpr double base = 10;
        const auto scaled = [](int i) { return i * thousandth; };
        const double df =
            std::pow(base, *rc::gen::map(rc::gen::inRange(least_log_df, most_log_df + 1), scaled));
        const double x =
            df * std::pow(base, *rc::gen::map(rc::gen::inRange(least_u, most_u + 1), scaled));
        const double step = x * *rc::gen::map(rc::gen::inRange(1, most_u + 1), scaled);
        const double cdf = chi2(Kind::cdf, x, df);
        const double sf = chi2(Kind::sf, x, df);

        // Within 2ε: both tails come from one, the other its complement in
        // double-double, so each is within an ULP of a pair summing to 1.
        constexpr double smallest_both = 1e-3;
        constexpr double sum_within = 2 * eps;
        if (cdf >= smallest_both && sf >= smallest_both) {
            RC_ASSERT(std::abs(cdf + sf - 1) <= sum_within);
        }
        RC_ASSERT(chi2(Kind::cdf, x + step, df) >= cdf);

        // logcdf and logsf are within an ULP of the logs of the exact tails,
        // and cdf and sf within an ULP of those tails: the log of either
        // rounded tail differs by up to its relative rounding (2ε) beside
        // the log's own ε|log|.
        const auto log_within = [](double log_tail) { return 3 * eps * (1 + std::abs(log_tail)); };
        if (cdf >= std::numeric_limits<double>::min()) {
            const double log_cdf = std::log(cdf);
            RC_ASSERT(std::abs(chi2(Kind::logcdf, x, df) - log_cdf) <= log_within(log_cdf));
        }
        constexpr double smallest_tail = 1e-300;
        if (sf >= smallest_tail) {
            const double log_sf = std::log(sf);
            RC_ASSERT(std::abs(chi2(Kind::logsf, x, df) - log_sf) <= log_within(log_sf));
        }
        constexpr double largest_tail = 0.999;
        constexpr double within = 1e-10;
        RC_PRE(sf >= smallest_tail && sf <= largest_tail);
        RC_ASSERT(std::abs(chi2(Kind::isf, sf, df) - x) <= within * x);
    });
}
