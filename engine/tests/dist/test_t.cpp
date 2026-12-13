/// @file
/// The dist group's Student's t distribution: values known from mpmath at 50
/// digits, the edges answered before Boost is called, NaN in and NaN out, the
/// refusals of impossible degrees of freedom, degrees of freedom that are not
/// whole, extreme ones answered and never NaN, and the identities that tie
/// the kinds together.
#include "core/error.hpp"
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

/// Check that t(kind, first, df) refuses, naming `argument` and its value,
/// with a reason and a fix, the fix holding `in_fix` too.
/// @param kind The kind.
/// @param first Its first argument, x or p.
/// @param df The degrees of freedom.
/// @param argument The argument's name the message must hold.
/// @param value The argument's value the message must hold.
/// @param in_fix What the fix must hold, or nothing.
void check_refused(Kind kind, double first, double df, std::string_view argument, double value,
                   std::string_view in_fix = "") {
    sq::dist::testing::check_refused(
        "t", kind, [&] { return sq::dist::t(kind, first, df); }, argument, value, in_fix);
}

} // namespace

TEST_CASE("t's known values") {
    // t with one degree of freedom is Cauchy's: 1/2 + atan(x)/π
    // (mp.mpf(1)/2 + mp.atan(3)/mp.pi at 50 digits).
    constexpr double three = 3;
    constexpr double cauchy_at_three = 0.8975836176504333;
    CHECK(ulps(sq::dist::t(Kind::cdf, three, 1), cauchy_at_three) <= 8);
    constexpr double half = 0.5;
    CHECK(sq::dist::t(Kind::cdf, 0, 1) == half);

    // Degrees of freedom that are not whole: 1 − I_{d/(d+x²)}(d/2, 1/2)/2
    // (1 - mp.betainc(1.25, 0.5, 0, 2.5/3.5, regularized=True)/2 at 50
    // digits).
    constexpr double not_whole = 2.5;
    constexpr double cdf_at_one = 0.7979694863608633;
    CHECK(ulps(sq::dist::t(Kind::cdf, 1, not_whole), cdf_at_one) <= 8);
}

TEST_CASE("t's far tails past x = 1e150, where Boost squares x, are answered") {
    // Each value is mpmath's at 60 digits: the tail
    // mp.betainc(df/2, 1/2, 0, df/(df + x²), regularized=True)/2, the density
    // exp(−(df + 1)/2 · log1p(x²/df) − log(df)/2 − log B(df/2, 1/2)); with
    // df = 1, Cauchy's tail 1/(π x) to 1e-600. 1.02849115631634e199 is
    // isf(1e-100, 0.5); below the doubles the answer is 0 (the density at
    // 1e300 with df 0.5 is 1.6e-451, the tail at 1e200 with df 3 1.1e-600).
    struct Value {
        Kind kind;
        double x;
        double df;
        double answer;
    };
    constexpr double x_half = 1.02849115631634e199;
    constexpr double x_one = 3.1830988618379066e299;
    constexpr std::array values = {
        Value{Kind::sf, x_half, 0.5, 1e-100},
        Value{Kind::cdf, -x_half, 0.5, 1e-100},
        Value{Kind::cdf, x_half, 0.5, 1},
        Value{Kind::sf, -x_half, 0.5, 1},
        Value{Kind::logsf, x_half, 0.5, -230.25850929940458}, // log(1e-100)
        Value{Kind::pdf, x_half, 0.5, 4.8614905138397863e-300},
        Value{Kind::pdf, -x_half, 0.5, 4.8614905138397863e-300},
        Value{Kind::sf, x_one, 1, 1e-300},
        Value{Kind::cdf, -x_one, 1, 1e-300},
        Value{Kind::sf, 1e300, 0.5, 3.207009754142229e-151},
        Value{Kind::pdf, 1e300, 0.5, 0},
        Value{Kind::sf, 1e200, 3, 0},
    };
    for (const Value &v : values) {
        INFO(kind_name(v.kind) << "(" << v.x << ", " << v.df << ")");
        CHECK(ulps(sq::dist::t(v.kind, v.x, v.df), v.answer) <= 16);
    }
}

TEST_CASE("t's inverses past x = 1e150 are answered, ±∞ past the doubles") {
    // mpmath's roots of the tail at 60 digits; p = 1e-300 with df 0.5 is
    // about 1e600, past the largest double.
    struct Value {
        Kind kind;
        double p;
        double df;
        double answer;
    };
    constexpr std::array values = {
        Value{Kind::isf, 1e-100, 0.5, 1.02849115631634e199},
        Value{Kind::ppf, 1e-100, 0.5, -1.02849115631634e199},
        Value{Kind::isf, 1e-200, 1, 3.183098861837907e199},
        // A subnormal p keeps its digits: mpmath's root of
        // mp.betainc(df/2, 1/2, 0, df/(df + x²), regularized=True)/2 = p at 80
        // digits, p the double's exact value.
        Value{Kind::ppf, 3e-321, 1.9, -3.3368195326300795e168},
        Value{Kind::ppf, 1e-320, 1.9, -1.7703456919764462e168},
        Value{Kind::ppf, 1e-320, 1.5, -1.1245089457671423e213},
        Value{Kind::isf, 3e-321, 1.9, 3.3368195326300795e168},
    };
    for (const Value &v : values) {
        INFO(kind_name(v.kind) << "(" << v.p << ", " << v.df << ")");
        CHECK(ulps(sq::dist::t(v.kind, v.p, v.df), v.answer) <= 16);
    }
    constexpr double p_far = 1e-300;
    constexpr double df_half = 0.5;
    CHECK(sq::dist::t(Kind::ppf, p_far, df_half) == -inf);
    CHECK(sq::dist::t(Kind::isf, p_far, df_half) == inf);
}

TEST_CASE("t's logcdf, finite where the lower tail underflows") {
    // mpmath at 50 digits on the same doubles: the log of the lower tail,
    // mp.log(mp.betainc(df/2, 1/2, 0, df/(df + x²), regularized=True)/2) for
    // x below 0 and the log of 1 less it above. At x = −1e40 with df 10 and
    // at −1e200 with df 3 (past x = 1e150, where Boost squares x) the lower
    // tail underflows (1.2e-396, 1.1e-600); at x = 10 it is near 1.
    struct Value {
        double x;
        double df;
        double answer;
    };
    constexpr std::array values = {
        Value{.x = 2, .df = 3, .answer = -0.07220837598426774},
        Value{.x = -2, .df = 3, .answer = -2.6640861743156115},
        Value{.x = 10, .df = 3, .answer = -0.0010647661915896246},
        Value{.x = -50, .df = 1000, .answer = -630.586713106949},
        Value{.x = -1e40, .df = 10, .answer = -911.616301631296},
        Value{.x = -1e200, .df = 3, .answer = -1381.4533323573828},
    };
    for (const Value &v : values) {
        INFO("logcdf(" << v.x << ", " << v.df << ")");
        const double answer = sq::dist::t(Kind::logcdf, v.x, v.df);
        CHECK(std::isfinite(answer));
        CHECK(ulps(answer, v.answer) <= 4);
    }
}

TEST_CASE("t answers its edges") {
    constexpr double df = 3;
    CHECK(sq::dist::t(Kind::cdf, -inf, df) == 0);
    CHECK(sq::dist::t(Kind::cdf, inf, df) == 1);
    CHECK(sq::dist::t(Kind::sf, inf, df) == 0);
    CHECK(sq::dist::t(Kind::sf, -inf, df) == 1);
    CHECK(sq::dist::t(Kind::pdf, inf, df) == 0);
    CHECK(sq::dist::t(Kind::pdf, -inf, df) == 0);
    CHECK(sq::dist::t(Kind::logpdf, inf, df) == -inf);
    CHECK(sq::dist::t(Kind::logpdf, -inf, df) == -inf);
    CHECK(sq::dist::t(Kind::logsf, inf, df) == -inf);
    CHECK(sq::dist::t(Kind::logsf, -inf, df) == 0);
    CHECK(sq::dist::t(Kind::logcdf, -inf, df) == -inf);
    CHECK(sq::dist::t(Kind::logcdf, inf, df) == 0);
    CHECK(sq::dist::t(Kind::ppf, 0, df) == -inf);
    CHECK(sq::dist::t(Kind::ppf, 1, df) == inf);
    CHECK(sq::dist::t(Kind::isf, 0, df) == inf);
    CHECK(sq::dist::t(Kind::isf, 1, df) == -inf);
}

TEST_CASE("t: NaN in, NaN out") {
    constexpr double first = 0.5;
    for (const Kind kind : kinds) {
        INFO(kind_name(kind));
        CHECK(std::isnan(sq::dist::t(kind, not_a_number, 1)));
        CHECK(std::isnan(sq::dist::t(kind, first, not_a_number)));
    }
}

TEST_CASE("t's refusals") {
    constexpr double first = 0.5;
    constexpr std::array bad_dfs = {0.0, -1.0, inf};
    constexpr std::array bad_ps = {-0.1, 1.1};
    for (const Kind kind : kinds) {
        for (const double df : bad_dfs) {
            // t's limit as df grows is the standard normal: the fix names it.
            check_refused(kind, first, df, "df", df, "sqlearn_norm_");
        }
    }
    for (const Kind kind : {Kind::ppf, Kind::isf}) {
        for (const double p : bad_ps) {
            check_refused(kind, p, 1, "p", p);
        }
    }
}

TEST_CASE("t with extreme degrees of freedom or x answers, never NaN, its density finite") {
    constexpr std::array dfs = {1e-300, 1e-10, 1.0, 1e10, 1e300, most};
    constexpr std::array xs = {-most, -1e300, -1.0, -1e-300, 0.0, 1e-300, 1.0, 1e300, most};
    constexpr std::array ps = {0.0, least, 1e-300, 0.5, 1 - eps, 1.0};
    for (const double df : dfs) {
        for (const Kind kind : kinds) {
            const bool inverse = is_inverse(kind);
            for (const double first :
                 inverse ? std::span<const double>(ps) : std::span<const double>(xs)) {
                INFO(kind_name(kind) << "(" << first << ", df = " << df << ")");
                CHECK(!std::isnan(sq::dist::t(kind, first, df)));
            }
        }
        for (const double x : xs) {
            INFO("density at " << x << ", df = " << df);
            check_density(sq::dist::t(Kind::pdf, x, df), sq::dist::t(Kind::logpdf, x, df), true,
                          df != most);
        }
    }
    // Huge degrees of freedom: the standard normal (mp.ncdf(1) at 50 digits).
    constexpr double huge = 1e300;
    constexpr double normal_cdf_at_one = 0.8413447460685429;
    CHECK(ulps(sq::dist::t(Kind::cdf, 1, huge), normal_cdf_at_one) <= 8);
}

TEST_CASE("t's smallest degrees of freedom are reported, never NaN") {
    // Their half, Boost's parameter, is 0: Boost.Math's domain error,
    // reported as sqlearn's bug (a precondition error).
    for (const Kind kind : {Kind::pdf, Kind::logpdf, Kind::ppf, Kind::isf}) {
        INFO(kind_name(kind));
        const double first = 0.25;
        CHECK_THROWS_AS(sq::dist::t(kind, first, least), sq::core::PreconditionError);
    }
}

TEST_CASE("t: cdf + sf = 1, cdf rises, logcdf and logsf are their logs, isf inverts sf") {
    rc::prop("t's identities", [] {
        // Each drawn in thousandths: x in ±50 and df's log10 in [−2, 4].
        constexpr double thousandth = 1e-3;
        constexpr int most_x = 50'000;
        constexpr int least_log_df = -2'000;
        constexpr int most_log_df = 4'000;
        constexpr double base = 10;
        const auto scaled = [](int i) { return i * thousandth; };
        const double x = *rc::gen::map(rc::gen::inRange(-most_x, most_x + 1), scaled);
        const double step = *rc::gen::map(rc::gen::inRange(1, most_x + 1), scaled);
        const double df =
            std::pow(base, *rc::gen::map(rc::gen::inRange(least_log_df, most_log_df + 1), scaled));
        const double cdf = sq::dist::t(Kind::cdf, x, df);
        const double sf = sq::dist::t(Kind::sf, x, df);

        constexpr double smallest_both = 1e-3;
        if (cdf >= smallest_both && sf >= smallest_both) {
            RC_ASSERT(std::abs(cdf + sf - 1) <= 4 * eps);
        }
        RC_ASSERT(sq::dist::t(Kind::cdf, x + step, df) >= cdf);

        // logcdf is log(cdf) where cdf is a normal double at most 1/2, within
        // 2ε of it (the log's own rounding); above 1/2 logcdf is log1p(−sf),
        // and log(cdf) differs from it by cdf + sf's distance from 1 (up to
        // 8ε) over cdf, up to 16ε.
        constexpr double half = 0.5;
        if (cdf >= std::numeric_limits<double>::min()) {
            const double log_cdf = std::log(cdf);
            const double within = cdf <= half ? 2 * eps * std::abs(log_cdf) : 16 * eps;
            RC_ASSERT(std::abs(sq::dist::t(Kind::logcdf, x, df) - log_cdf) <= within);
        }

        constexpr double smallest_tail = 1e-300;
        if (sf >= smallest_tail) {
            const double log_sf = std::log(sf);
            RC_ASSERT(std::abs(sq::dist::t(Kind::logsf, x, df) - log_sf) <=
                      2 * eps * std::abs(log_sf));
        }
        constexpr double largest_tail = 0.999;
        constexpr double within = 1e-10;
        RC_PRE(sf >= smallest_tail && sf <= largest_tail);
        RC_ASSERT(std::abs(sq::dist::t(Kind::isf, sf, df) - x) <= within * std::abs(x));
    });
}
