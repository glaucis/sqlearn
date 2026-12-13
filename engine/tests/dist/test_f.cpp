/// @file
/// The dist group's Fisher's F distribution: values known from mpmath at 50
/// digits and F(1, d)'s tie to t(d), the edges answered before Boost is
/// called (below the support and at 0, where the density has a pole, a limit
/// or a zero by its numerator's degrees of freedom), NaN in and NaN out, the
/// refusals of impossible degrees of freedom, extreme ones answered and never
/// NaN, and the identities that tie the kinds together.
#include "core/error.hpp"
#include "dist/dist.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstdint>
#include <format>
#include <limits>
#include <span>
#include <string>
#include <string_view>

namespace {

using sq::dist::f;
using sq::dist::Kind;

/// The machine epsilon of a double.
constexpr double eps = std::numeric_limits<double>::epsilon();

/// Infinity.
constexpr double inf = std::numeric_limits<double>::infinity();

/// A quiet NaN.
constexpr double not_a_number = std::numeric_limits<double>::quiet_NaN();

/// Every kind, in the order of the enumeration.
constexpr std::array kinds = {Kind::pdf,   Kind::logpdf, Kind::cdf, Kind::sf,
                              Kind::logsf, Kind::ppf,    Kind::isf};

/// Return how many doubles lie between `a` and `b`, both finite: 0 when equal.
/// @param a One double.
/// @param b The other.
/// @return The distance in units in the last place.
std::uint64_t ulps(double a, double b) {
    // Map each double onto a line of integers in the doubles' own order.
    const auto line = [](double v) {
        const auto bits = std::bit_cast<std::int64_t>(v);
        return bits < 0 ? std::numeric_limits<std::int64_t>::min() - bits : bits;
    };
    const auto la = line(a);
    const auto lb = line(b);
    return la > lb ? static_cast<std::uint64_t>(la) - static_cast<std::uint64_t>(lb)
                   : static_cast<std::uint64_t>(lb) - static_cast<std::uint64_t>(la);
}

/// Return the kind's name as its SQL function spells it.
/// @param kind The kind.
/// @return "pdf", "logpdf" and so on.
std::string_view kind_name(Kind kind) {
    switch (kind) {
    case Kind::pdf:
        return "pdf";
    case Kind::logpdf:
        return "logpdf";
    case Kind::cdf:
        return "cdf";
    case Kind::sf:
        return "sf";
    case Kind::logsf:
        return "logsf";
    case Kind::ppf:
        return "ppf";
    case Kind::isf:
        return "isf";
    }
    return "";
}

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
    const std::string name = std::format("sqlearn_f_{}", kind_name(kind));
    INFO(name << " with " << argument << " = " << value);
    try {
        (void)f(kind, first, dfn, dfd);
        FAIL("no refusal");
    } catch (const sq::core::Error &error) {
        const std::string what = error.what();
        INFO(what);
        CHECK(what.starts_with(name));
        CHECK(what.find(argument) != std::string::npos);
        CHECK(what.find(std::format("{}", value)) != std::string::npos);
        CHECK_FALSE(error.why().empty());
        CHECK_FALSE(error.fix().empty());
    }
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
    // A subnormal x, where z = x / (1 + x) is below the normal doubles and
    // the density is taken by its log: F(1, 1)'s is 1 / (π √x (1 + x))
    // (1/(mp.pi*mp.sqrt(x)*(1+x)) at 50 digits, x the double 1e-310). Not
    // within 8 ULPs: e^(log) turns the log's rounding, relative to the log's
    // size 355, into the density's (measured 102 ULPs, 2026-12-13).
    constexpr double tiny = 1e-310;
    constexpr double near_pole = 3.1830988618379116e+154;
    constexpr std::uint64_t log_route_ulps = 128;
    CHECK(ulps(f(Kind::pdf, tiny, 1, 1), near_pole) <= log_route_ulps);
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

TEST_CASE("F answers its edges") {
    constexpr double dfn = 3;
    constexpr double dfd = 7;
    for (const double below : {-1.0, -inf}) {
        INFO("x = " << below);
        CHECK(f(Kind::cdf, below, dfn, dfd) == 0);
        CHECK(f(Kind::sf, below, dfn, dfd) == 1);
        CHECK(f(Kind::logsf, below, dfn, dfd) == 0);
        CHECK(f(Kind::pdf, below, dfn, dfd) == 0);
        CHECK(f(Kind::logpdf, below, dfn, dfd) == -inf);
    }
    CHECK(f(Kind::cdf, inf, dfn, dfd) == 1);
    CHECK(f(Kind::sf, inf, dfn, dfd) == 0);
    CHECK(f(Kind::logsf, inf, dfn, dfd) == -inf);
    CHECK(f(Kind::pdf, inf, dfn, dfd) == 0);
    CHECK(f(Kind::logpdf, inf, dfn, dfd) == -inf);

    // At 0, the support's lower end: a pole below 2 numerator degrees of
    // freedom, the limit 1 at 2, 0 above, whatever dfd.
    CHECK(f(Kind::cdf, 0, dfn, dfd) == 0);
    CHECK(f(Kind::sf, 0, dfn, dfd) == 1);
    CHECK(f(Kind::logsf, 0, dfn, dfd) == 0);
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

/// A call of f's.
struct Call {
    Kind kind;
    double first;
    double dfn;
    double dfd;
};

/// The calls of the extremes' grid Boost.Math fails, each reported as
/// sqlearn's bug (a precondition error), never answered NaN (Boost 1.93.0,
/// found 2026-12-13): its incomplete beta answers ±28209 at x = 1 when one
/// df is 1e10 and the other 1e300 or more; its power terms answer NaN at a
/// tiny x when both are 1e300 or more; and its ibeta_inv finds no root for
/// p ≤ 1e-300 with one df 1e-300.
constexpr double most = std::numeric_limits<double>::max();
constexpr double least = std::numeric_limits<double>::denorm_min();
constexpr std::array known_limits = {
    Call{.kind = Kind::cdf, .first = 1, .dfn = 1e10, .dfd = 1e300},
    Call{.kind = Kind::cdf, .first = 1, .dfn = 1e10, .dfd = most},
    Call{.kind = Kind::cdf, .first = 1, .dfn = 1e300, .dfd = 1e10},
    Call{.kind = Kind::cdf, .first = 1, .dfn = most, .dfd = 1e10},
    Call{.kind = Kind::sf, .first = 1, .dfn = 1e10, .dfd = 1e300},
    Call{.kind = Kind::sf, .first = 1, .dfn = 1e10, .dfd = most},
    Call{.kind = Kind::sf, .first = 1, .dfn = 1e300, .dfd = 1e10},
    Call{.kind = Kind::sf, .first = 1, .dfn = most, .dfd = 1e10},
    Call{.kind = Kind::logsf, .first = 1, .dfn = 1e10, .dfd = 1e300},
    Call{.kind = Kind::logsf, .first = 1, .dfn = 1e10, .dfd = most},
    Call{.kind = Kind::logsf, .first = 1, .dfn = 1e300, .dfd = 1e10},
    Call{.kind = Kind::logsf, .first = 1, .dfn = most, .dfd = 1e10},
    Call{.kind = Kind::pdf, .first = 1e-300, .dfn = most, .dfd = 1e300},
    Call{.kind = Kind::pdf, .first = 1e-300, .dfn = most, .dfd = most},
    Call{.kind = Kind::logpdf, .first = 1e-300, .dfn = most, .dfd = 1e300},
    Call{.kind = Kind::logpdf, .first = 1e-300, .dfn = most, .dfd = most},
    Call{.kind = Kind::ppf, .first = 1e-300, .dfn = 1, .dfd = 1e-300},
    Call{.kind = Kind::ppf, .first = 1e-300, .dfn = 1e10, .dfd = 1e-300},
    Call{.kind = Kind::ppf, .first = least, .dfn = 1e10, .dfd = 1e-300},
    Call{.kind = Kind::isf, .first = 1e-300, .dfn = 1e-300, .dfd = 1e10},
    Call{.kind = Kind::isf, .first = least, .dfn = 1e-300, .dfd = 1e10},
};

/// Return whether the call is one of the known limits.
/// @param call The call.
/// @return Whether it is.
bool is_known_limit(const Call &call) {
    return std::ranges::any_of(known_limits, [&](const Call &known) {
        return known.kind == call.kind && known.first == call.first && known.dfn == call.dfn &&
               known.dfd == call.dfd;
    });
}

/// Check that F with these degrees of freedom answers each kind at each
/// extreme x (p for ppf and isf), never NaN, the known limits aside.
/// @param dfn The numerator's degrees of freedom.
/// @param dfd The denominator's degrees of freedom.
void check_extremes(double dfn, double dfd) {
    constexpr std::array xs = {-most, -1.0, 0.0, least, 1e-300, 1.0, 1e10, 1e300, most};
    constexpr std::array ps = {0.0, least, 1e-300, 0.5, 1 - eps, 1.0};
    for (const Kind kind : kinds) {
        const bool inverse = kind == Kind::ppf || kind == Kind::isf;
        for (const double first :
             inverse ? std::span<const double>(ps) : std::span<const double>(xs)) {
            if (is_known_limit({.kind = kind, .first = first, .dfn = dfn, .dfd = dfd})) {
                continue;
            }
            INFO(kind_name(kind) << "(" << first << ", dfn = " << dfn << ", dfd = " << dfd << ")");
            CHECK(!std::isnan(f(kind, first, dfn, dfd)));
        }
    }
}

} // namespace

TEST_CASE("F with extreme degrees of freedom or x answers, never NaN") {
    constexpr std::array dfs = {1e-300, 1e-10, 1.0, 2.0, 1e10, 1e300, most};
    for (const double dfn : dfs) {
        for (const double dfd : dfs) {
            check_extremes(dfn, dfd);
        }
    }
}

TEST_CASE("F's known limits of Boost.Math are reported, never NaN") {
    for (const Call &call : known_limits) {
        INFO(kind_name(call.kind) << "(" << call.first << ", dfn = " << call.dfn
                                  << ", dfd = " << call.dfd << ")");
        CHECK_THROWS_AS(f(call.kind, call.first, call.dfn, call.dfd), sq::core::PreconditionError);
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

TEST_CASE("F: cdf + sf = 1, cdf rises, logsf is log(sf), isf inverts sf") {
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
