/// @file
/// The dist group's chi² distribution: values known from mpmath at 50 digits,
/// the edges answered before Boost is called (below the support and at 0,
/// where the density has a pole, a limit or a zero by its degrees of
/// freedom), NaN in and NaN out, the refusals of impossible degrees of
/// freedom, degrees of freedom that are not whole, extreme ones answered and
/// never NaN, and the identities that tie the kinds together.
#include "core/error.hpp"
#include "dist/dist.hpp"
#include "dist_tests/support.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <array>
#include <cmath>
#include <cstdint>
#include <limits>
#include <span>
#include <string>
#include <string_view>

namespace {

using sq::dist::chi2;
using sq::dist::Kind;
using sq::dist::testing::Call;
using sq::dist::testing::check_density;
using sq::dist::testing::eps;
using sq::dist::testing::inf;
using sq::dist::testing::is_inverse;
using sq::dist::testing::is_known_limit;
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

TEST_CASE("chi²'s logcdf where it misses 4 ULPs, each pinned to its measured bound") {
    // The open list until Task 3's gate holds it (Task 7 brings chi² to the
    // bar). Each answer is mpmath's at 50 digits, agreeing at 70, on the same
    // doubles: with a = df/2 and z = x/2, the log of the lower tail
    // a·log(z) − z − mp.loggamma(a + 1) + mp.log(mp.hyp1f1(1, a + 1, z)), or
    // mp.log1p(−mp.gammainc(a, z, mp.inf, regularized=True)) above 1/2. Each
    // bound is the measured error (macOS, 2026-12-13) rounded up to a power
    // of two, its cause beside it.
    struct Miss {
        double x;
        double df;
        double answer;
        std::uint64_t bound;
    };
    constexpr std::array misses = {
        // sqlearn's log_lower_tail where cdf underflows, the prefix branch
        // (log_regularised_gamma_prefix + log S, its terms' rounding): 17,
        // 9, 8, 9 and 9 ULPs.
        Miss{.x = 88.08364359156484,
             .df = 1198.3150198079354,
             .answer = -1012.956627310912,
             .bound = 32},
        Miss{.x = 20.33248226257436,
             .df = 709.9803351004412,
             .answer = -920.2886177545098,
             .bound = 16},
        Miss{.x = 9.665682347678546, .df = 500, .answer = -744.9999999992644, .bound = 8},
        Miss{.x = 313.4221517335596,
             .df = 1963.1002604767464,
             .answer = -980.2295635464728,
             .bound = 16},
        Miss{.x = 434.3659999524565,
             .df = 2289.81839412269,
             .answer = -979.7329525341263,
             .bound = 16},
        // The parts form for a shape above 1000 where cdf is a normal double
        // (the prefix's and the series' rounding, the series over many
        // terms near the mean): 39, 15 and 65 ULPs.
        Miss{.x = 9998.122944082967, .df = 1e4, .answer = -0.699999999999995, .bound = 64},
        Miss{.x = 462.7097242725658, .df = 2001, .answer = -699.9999999976916, .bound = 16},
        Miss{.x = 588913.8392949575,
             .df = 589671.5660585676,
             .answer = -1.415645180116379,
             .bound = 128},
        // The bulk, Boost's tails' own error: log(cdf), cdf 13 and 14 ULPs
        // off, gives 17 and 11; log1p(−sf), sf 20 and 10 ULPs off, gives 19
        // and 15.
        Miss{.x = 26.70607864644633,
             .df = 29.852720693429657,
             .answer = -0.9977714429086946,
             .bound = 32},
        Miss{.x = 18.19943466836602,
             .df = 24.977278158014254,
             .answer = -1.7894829844117772,
             .bound = 16},
        Miss{.x = 28.756103565308038,
             .df = 29.187367436715807,
             .answer = -0.6688916000749288,
             .bound = 32},
        Miss{.x = 0.0711166608310321,
             .df = 0.27614682725998474,
             .answer = -0.3999916409217383,
             .bound = 16},
    };
    for (const Miss &m : misses) {
        INFO("logcdf(" << m.x << ", " << m.df << ")");
        CHECK(ulps(chi2(Kind::logcdf, m.x, m.df), m.answer) <= m.bound);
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

/// The calls of the extremes' grid Boost.Math fails, each reported as
/// sqlearn's bug (a precondition error), never answered NaN: its gamma_p_inv
/// finds no root for the smallest p with 1e10 degrees of freedom, and its
/// gamma_p_derivative answers NaN for the largest df (Boost 1.93.0, found
/// 2026-12-13).
constexpr std::array known_limits = {
    Call{.kind = Kind::ppf, .first = least, .parameter = 1e10},
    Call{.kind = Kind::pdf, .first = 1e10, .parameter = most},
    Call{.kind = Kind::pdf, .first = 1e300, .parameter = most},
    Call{.kind = Kind::pdf, .first = most, .parameter = most},
    Call{.kind = Kind::logpdf, .first = 1e10, .parameter = most},
    Call{.kind = Kind::logpdf, .first = 1e300, .parameter = most},
    Call{.kind = Kind::logpdf, .first = most, .parameter = most},
};

/// Check that chi² with these degrees of freedom answers each kind at each
/// extreme x (p for ppf and isf), never NaN, the known limits aside; and its
/// density and log density inside the support (check_density).
/// @param df The degrees of freedom.
void check_extremes(double df) {
    constexpr std::array xs = {-most, -1.0, 0.0, least, 1e-300, 1.0, 1e10, 1e300, most};
    constexpr std::array ps = {0.0, least, 1e-300, 0.5, 1 - eps, 1.0};
    for (const Kind kind : kinds) {
        for (const double first :
             is_inverse(kind) ? std::span<const double>(ps) : std::span<const double>(xs)) {
            if (is_known_limit(known_limits, {.kind = kind, .first = first, .parameter = df})) {
                continue;
            }
            INFO(kind_name(kind) << "(" << first << ", df = " << df << ")");
            CHECK(!std::isnan(chi2(kind, first, df)));
        }
    }
    for (const double x : xs) {
        const bool known =
            is_known_limit(known_limits, {.kind = Kind::pdf, .first = x, .parameter = df}) ||
            is_known_limit(known_limits, {.kind = Kind::logpdf, .first = x, .parameter = df});
        if (x <= 0 || std::isinf(x) || known) {
            continue;
        }
        INFO("density at " << x << ", df = " << df);
        check_density(chi2(Kind::pdf, x, df), chi2(Kind::logpdf, x, df), df >= 2, df != most);
    }
}

} // namespace

TEST_CASE("chi² with extreme degrees of freedom or x answers, never NaN, its density finite") {
    constexpr std::array dfs = {1e-300, 1e-10, 1.0, 2.0, 1e10, 1e300, most};
    for (const double df : dfs) {
        check_extremes(df);
    }
}

TEST_CASE("chi²'s known limits of Boost.Math are reported, never NaN") {
    for (const Call &call : known_limits) {
        INFO(kind_name(call.kind) << "(" << call.first << ", df = " << call.parameter << ")");
        CHECK_THROWS_AS(chi2(call.kind, call.first, call.parameter), sq::core::PreconditionError);
    }
    // The smallest degrees of freedom, whose half (Boost's parameter) is 0.
    for (const Kind kind : {Kind::pdf, Kind::cdf, Kind::sf, Kind::ppf}) {
        INFO(kind_name(kind));
        constexpr double first = 0.5;
        CHECK_THROWS_AS(chi2(kind, first, least), sq::core::PreconditionError);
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

        // Within 8ε, not 4ε: Boost computes each tail on its own (gamma_p and gamma_q),
        // each a few ULPs off, and their sum strays from 1 by up to 6ε
        // (measured over 3 million draws of this property's ranges,
        // 2026-12-13; RapidCheck found 5ε).
        constexpr double smallest_both = 1e-3;
        constexpr double sum_within = 8 * eps;
        if (cdf >= smallest_both && sf >= smallest_both) {
            RC_ASSERT(std::abs(cdf + sf - 1) <= sum_within);
        }
        RC_ASSERT(chi2(Kind::cdf, x + step, df) >= cdf);

        // logcdf is log(cdf) where cdf is a normal double at most 1/2, within
        // 2ε of it (the log's own rounding); above 1/2 logcdf is log1p(−sf),
        // and log(cdf) differs from it by cdf + sf's distance from 1 (up to
        // 8ε) over cdf, up to 16ε. With df above 2000 (a shape above 1000)
        // logcdf below 1/2 is the tail's log in parts, free of the error of
        // about a ε cdf carries there (6384ε measured at df 2048), so the two
        // are not compared.
        constexpr double half = 0.5;
        constexpr double largest_compared_df = 2000;
        if (cdf >= std::numeric_limits<double>::min() &&
            (cdf > half || df <= largest_compared_df)) {
            const double log_cdf = std::log(cdf);
            const double within = cdf <= half ? 2 * eps * std::abs(log_cdf) : 16 * eps;
            RC_ASSERT(std::abs(chi2(Kind::logcdf, x, df) - log_cdf) <= within);
        }

        constexpr double smallest_tail = 1e-300;
        if (sf >= smallest_tail) {
            const double log_sf = std::log(sf);
            RC_ASSERT(std::abs(chi2(Kind::logsf, x, df) - log_sf) <= 2 * eps * std::abs(log_sf));
        }
        constexpr double largest_tail = 0.999;
        constexpr double within = 1e-10;
        RC_PRE(sf >= smallest_tail && sf <= largest_tail);
        RC_ASSERT(std::abs(chi2(Kind::isf, sf, df) - x) <= within * x);
    });
}
