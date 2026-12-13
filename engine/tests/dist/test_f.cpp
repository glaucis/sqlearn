/// @file
/// The dist group's Fisher's F distribution: values known from mpmath at 50
/// digits and F(1, d)'s tie to t(d), the edges answered before Boost is
/// called (below the support and at 0, where the density has a pole, a limit
/// or a zero by its numerator's degrees of freedom), NaN in and NaN out, the
/// refusals of impossible degrees of freedom, extreme ones answered and never
/// NaN, and the identities that tie the kinds together.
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

using sq::dist::f;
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
    CHECK(ulps(f(Kind::sf, x, 2, 97), tail) <= 8);

    // At 0 the whole distribution lies above, whatever dfd.
    constexpr double huge_dfd = 1e9;
    CHECK(f(Kind::sf, 0, 1, huge_dfd) == 1);

    // Far in the tail with a huge dfd: mpmath's log of the upper tail at
    // (1e6; 3, 1e9) is −1497747.26 (by quadrature at 50 digits, below),
    // far below the smallest double, so the honest answer is 0 and its log
    // −∞, never NaN. Nearer, at (100; 3, 1e9), it is tiny and positive:
    // log I^c_u(3/2, 5e8), u = 3x/(1e9 + 3x), by mp.quad of the integrand
    // t^(1/2)(1 − t)^(5e8 − 1) / B(3/2, 5e8) from u to 1, factored at u, at
    // 50 digits, checked against mp.betainc at (4.2; 2, 97).
    constexpr double far = 1e6;
    constexpr double three = 3;
    CHECK(f(Kind::sf, far, three, huge_dfd) == 0);
    CHECK(f(Kind::logsf, far, three, huge_dfd) == -inf);
    CHECK(f(Kind::cdf, far, three, huge_dfd) == 1);
    constexpr double near = 100;
    // Not within 8 ULPs: the tail's condition number there, x · pdf / sf, is
    // about dfn · x / 2 = 150, so the rounding of the incomplete beta's
    // argument dfd / (dfd + dfn x) alone costs some 75 ULPs (measured 92
    // ULPs, 2026-12-13; the reference the same at 50 and 70 digits).
    constexpr double near_tail = 9.948980710913312e-65;
    constexpr std::uint64_t near_ulps = 128;
    CHECK(ulps(f(Kind::sf, near, three, huge_dfd), near_tail) <= near_ulps);

    // The textbook critical value: the root of
    // mp.betainc(48.5, 1, 0, 97/(97 + 2*x), regularized=True) = 0.05 at 50
    // digits.
    constexpr double level = 0.05;
    constexpr double critical = 3.0901866751548606;
    CHECK(ulps(f(Kind::isf, level, 2, 97), critical) <= 16);
}

TEST_CASE("F's density, never NaN where Boost's overflows") {
    // n^(n/2) d^(d/2) x^(n/2 − 1) / ((d + n x)^((n + d)/2) B(n/2, d/2)), by
    // its log in mpmath at 400 digits (the huge terms cancel at d = 1e300).
    constexpr double x = 4.2;
    constexpr double density = 0.01639043982883686;
    CHECK(ulps(f(Kind::pdf, x, 2, 97), density) <= 8);
    CHECK(ulps(f(Kind::logpdf, x, 2, 97), std::log(density)) <= 8);
    // Boost's own F density gives NaN here ((d + n x)² overflows); the
    // limit of F(1, d) as d grows is chi²(1), the same to the double.
    constexpr double huge_dfd = 1e300;
    constexpr double at_one = 0.24197072451914334;
    CHECK(ulps(f(Kind::pdf, 1, 1, huge_dfd), at_one) <= 8);
    // A subnormal x, where z = x / (1 + x) is subnormal too: F(1, 1)'s
    // density is 1 / (π √x (1 + x)) (1/(mp.pi*mp.sqrt(x)*(1+x)) at 50
    // digits, x the double 1e-310). Not within 8 ULPs: z keeps some 50 bits
    // and the prefix 1 / x is not a double, so the terms are divided by x
    // (measured 11 ULPs, 2026-12-13).
    constexpr double tiny = 1e-310;
    constexpr double near_pole = 3.1830988618379116e+154;
    constexpr std::uint64_t subnormal_ulps = 16;
    CHECK(ulps(f(Kind::pdf, tiny, 1, 1), near_pole) <= subnormal_ulps);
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
        CHECK(ulps(f(Kind::pdf, k.x, most, k.dfd), k.density) <= 8);
    }
    // Both 1e300 at x = 1e-300: the density is e^(−3.446946167685469e302),
    // 0; Boost's power terms answer ∞ there, so its log comes of the
    // formula, whose terms of 1e302 cancel to within ε of themselves.
    constexpr double tiny = 1e-300;
    constexpr double huge = 1e300;
    constexpr double log_density = -3.446946167685469e+302;
    constexpr double relative = 1e-12;
    CHECK(f(Kind::pdf, tiny, huge, huge) == 0);
    CHECK(std::abs(f(Kind::logpdf, tiny, huge, huge) / log_density - 1) <= relative);
}

TEST_CASE("the log densities stay finite where the densities underflow") {
    // mpmath at 800 digits: log Γ((d+1)/2) − log Γ(d/2) − log(dπ)/2 −
    // (d+1)/2 · log(1 + x²/d) for t; (k/2 − 1) log x − x/2 − (k/2) log 2 −
    // log Γ(k/2) for chi²; F's formula above.
    constexpr double far = 1e200;
    constexpr double t_log = -1840.871738667524;
    CHECK(sq::dist::t(Kind::pdf, far, 3) == 0);
    CHECK(ulps(sq::dist::t(Kind::logpdf, far, 3), t_log) <= 8);
    constexpr double chi2_x = 2000;
    constexpr double chi2_log = -997.1184873034337;
    CHECK(sq::dist::chi2(Kind::pdf, chi2_x, 3) == 0);
    CHECK(ulps(sq::dist::chi2(Kind::logpdf, chi2_x, 3), chi2_log) <= 8);
    constexpr double f_log = -1608.9046422000267;
    CHECK(f(Kind::pdf, far, 3, 5) == 0);
    CHECK(ulps(f(Kind::logpdf, far, 3, 5), f_log) <= 8);
}

TEST_CASE("F(1, d) at x is t(d)'s two tails at √x") {
    constexpr std::array ds = {1.0, 7.0, 97.0, 2.5};
    constexpr std::array xs = {0.25, 4.0, 25.0, 400.0};
    for (const double d : ds) {
        for (const double x : xs) {
            INFO("x = " << x << ", d = " << d);
            const double two_tails = 2 * sq::dist::t(Kind::sf, std::sqrt(x), d);
            CHECK(ulps(f(Kind::sf, x, 1, d), two_tails) <= 8);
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
        CHECK(ulps(f(v.kind, v.p, v.dfn, v.dfd), v.answer) <= 64);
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

/// The calls of the extremes' grid Boost.Math fails, each reported as
/// sqlearn's bug (a precondition error), never answered NaN (Boost 1.93.0,
/// found 2026-12-13): its incomplete beta answers ±28209 at x = 1 when one
/// df is 1e10 and the other 1e300 or more; its power terms answer NaN at a
/// tiny x when both are 1e300 or more; its log of the incomplete beta
/// (libeta, behind logcdf where the lower tail underflows) answers NaN at
/// x = 1e-300 and the smallest double when dfn is 1e300 or more, and +10.2
/// where its incomplete beta answers ±28209; and its ibeta_inv finds no root
/// for p ≤ 1e-300 with one df 1e-300.
constexpr std::array known_limits = {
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
/// extreme x (p for ppf and isf), never NaN, the known limits aside; and
/// its density and log density inside the support (check_density).
/// @param dfn The numerator's degrees of freedom.
/// @param dfd The denominator's degrees of freedom.
void check_extremes(double dfn, double dfd) {
    constexpr std::array xs = {-most, -1.0, 0.0, least, 1e-300, 1.0, 1e10, 1e300, most};
    constexpr std::array ps = {0.0, least, 1e-300, 0.5, 1 - eps, 1.0};
    for (const Kind kind : kinds) {
        const bool inverse = is_inverse(kind);
        for (const double first :
             inverse ? std::span<const double>(ps) : std::span<const double>(xs)) {
            if (is_known_limit(known_limits,
                               {.kind = kind, .first = first, .parameter = dfn, .second = dfd})) {
                continue;
            }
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
    constexpr std::array dfs = {1e-300, 1e-10, 1.0, 2.0, 1e10, 1e300, most};
    for (const double dfn : dfs) {
        for (const double dfd : dfs) {
            check_extremes(dfn, dfd);
        }
    }
}

TEST_CASE("F's known limits of Boost.Math are reported, never NaN") {
    for (const Call &call : known_limits) {
        INFO(kind_name(call.kind) << "(" << call.first << ", dfn = " << call.parameter
                                  << ", dfd = " << call.second << ")");
        CHECK_THROWS_AS(f(call.kind, call.first, call.parameter, call.second),
                        sq::core::PreconditionError);
    }
    // The smallest degrees of freedom, whose half (Boost's parameter) is 0:
    // the density and the inverses (the tails take a parameter of 0 as its
    // limit, and answer).
    for (const Kind kind : {Kind::pdf, Kind::ppf}) {
        INFO(kind_name(kind));
        constexpr double first = 0.5;
        CHECK_THROWS_AS(f(kind, first, least, 1), sq::core::PreconditionError);
        CHECK_THROWS_AS(f(kind, first, 1, least), sq::core::PreconditionError);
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

        // Within 8ε, not 4ε: Boost computes each tail on its own (ibeta and ibetac),
        // each a few ULPs off, and their sum strays from 1 by up to 6ε
        // (measured over 3 million draws of this property's ranges,
        // 2026-12-13; RapidCheck found 5ε).
        constexpr double smallest_both = 1e-3;
        constexpr double sum_within = 8 * eps;
        if (cdf >= smallest_both && sf >= smallest_both) {
            RC_ASSERT(std::abs(cdf + sf - 1) <= sum_within);
        }
        RC_ASSERT(f(Kind::cdf, x + step, dfn, dfd) >= cdf);

        // logcdf is log(cdf) where cdf is a normal double at most 1/2, within
        // 2ε of it (the log's own rounding); above 1/2 logcdf is log1p(−sf),
        // and log(cdf) differs from it by cdf + sf's distance from 1 (up to
        // 8ε) over cdf, up to 16ε.
        constexpr double half = 0.5;
        if (cdf >= std::numeric_limits<double>::min()) {
            const double log_cdf = std::log(cdf);
            const double within = cdf <= half ? 2 * eps * std::abs(log_cdf) : 16 * eps;
            RC_ASSERT(std::abs(f(Kind::logcdf, x, dfn, dfd) - log_cdf) <= within);
        }

        constexpr double smallest_tail = 1e-300;
        if (sf >= smallest_tail) {
            const double log_sf = std::log(sf);
            RC_ASSERT(std::abs(f(Kind::logsf, x, dfn, dfd) - log_sf) <= 2 * eps * std::abs(log_sf));
        }
        constexpr double largest_tail = 0.999;
        constexpr double within = 1e-10;
        RC_PRE(sf >= smallest_tail && sf <= largest_tail);
        RC_ASSERT(std::abs(f(Kind::isf, sf, dfn, dfd) - x) <= within * x);
    });
}
