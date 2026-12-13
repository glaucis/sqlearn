/// @file
/// The dist group's chi² distribution: values known from mpmath at 50 digits,
/// the edges answered before Boost is called (below the support and at 0,
/// where the density has a pole, a limit or a zero by its degrees of
/// freedom), NaN in and NaN out, the refusals of impossible degrees of
/// freedom, degrees of freedom that are not whole, extreme ones answered and
/// never NaN, and the identities that tie the kinds together.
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

using sq::dist::chi2;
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

/// Check that chi2(kind, first, df) refuses, naming `argument` and its
/// value, with a reason and a fix.
/// @param kind The kind.
/// @param first Its first argument, x or p.
/// @param df The degrees of freedom.
/// @param argument The argument's name the message must hold.
/// @param value The argument's value the message must hold.
void check_refused(Kind kind, double first, double df, std::string_view argument, double value) {
    const std::string name = std::format("sqlearn_chi2_{}", kind_name(kind));
    INFO(name << " with " << argument << " = " << value);
    try {
        (void)chi2(kind, first, df);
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

TEST_CASE("chi² answers its edges") {
    constexpr double df = 3;
    // Below the support, and either infinity.
    for (const double below : {-1.0, -inf}) {
        INFO("x = " << below);
        CHECK(chi2(Kind::cdf, below, df) == 0);
        CHECK(chi2(Kind::sf, below, df) == 1);
        CHECK(chi2(Kind::logsf, below, df) == 0);
        CHECK(chi2(Kind::pdf, below, df) == 0);
        CHECK(chi2(Kind::logpdf, below, df) == -inf);
    }
    CHECK(chi2(Kind::cdf, inf, df) == 1);
    CHECK(chi2(Kind::sf, inf, df) == 0);
    CHECK(chi2(Kind::logsf, inf, df) == -inf);
    CHECK(chi2(Kind::pdf, inf, df) == 0);
    CHECK(chi2(Kind::logpdf, inf, df) == -inf);

    // At 0, the support's lower end: a pole below 2 degrees of freedom, the
    // limit 1/2 at 2, 0 above.
    CHECK(chi2(Kind::cdf, 0, df) == 0);
    CHECK(chi2(Kind::sf, 0, df) == 1);
    CHECK(chi2(Kind::logsf, 0, df) == 0);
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

/// A call of chi2's.
struct Call {
    Kind kind;
    double first;
    double df;
};

/// The calls of the extremes' grid Boost.Math fails, each reported as
/// sqlearn's bug (a precondition error), never answered NaN: its gamma_p_inv
/// finds no root for the smallest p with 1e10 degrees of freedom, and its
/// gamma_p_derivative answers NaN for the largest df (Boost 1.93.0, found
/// 2026-12-13).
constexpr double most = std::numeric_limits<double>::max();
constexpr double least = std::numeric_limits<double>::denorm_min();
constexpr std::array known_limits = {
    Call{.kind = Kind::ppf, .first = least, .df = 1e10},
    Call{.kind = Kind::pdf, .first = 1e10, .df = most},
    Call{.kind = Kind::pdf, .first = 1e300, .df = most},
    Call{.kind = Kind::pdf, .first = most, .df = most},
    Call{.kind = Kind::logpdf, .first = 1e10, .df = most},
    Call{.kind = Kind::logpdf, .first = 1e300, .df = most},
    Call{.kind = Kind::logpdf, .first = most, .df = most},
};

/// Return whether the call is one of the known limits.
/// @param call The call.
/// @return Whether it is.
bool is_known_limit(const Call &call) {
    return std::ranges::any_of(known_limits, [&](const Call &known) {
        return known.kind == call.kind && known.first == call.first && known.df == call.df;
    });
}

} // namespace

TEST_CASE("chi² with extreme degrees of freedom or x answers, never NaN") {
    constexpr std::array dfs = {1e-300, 1e-10, 1.0, 2.0, 1e10, 1e300, most};
    constexpr std::array xs = {-most, -1.0, 0.0, least, 1e-300, 1.0, 1e10, 1e300, most};
    constexpr std::array ps = {0.0, least, 1e-300, 0.5, 1 - eps, 1.0};
    for (const double df : dfs) {
        for (const Kind kind : kinds) {
            const bool inverse = kind == Kind::ppf || kind == Kind::isf;
            for (const double first :
                 inverse ? std::span<const double>(ps) : std::span<const double>(xs)) {
                if (is_known_limit({.kind = kind, .first = first, .df = df})) {
                    continue;
                }
                INFO(kind_name(kind) << "(" << first << ", df = " << df << ")");
                CHECK(!std::isnan(chi2(kind, first, df)));
            }
        }
    }
}

TEST_CASE("chi²'s known limits of Boost.Math are reported, never NaN") {
    for (const Call &call : known_limits) {
        INFO(kind_name(call.kind) << "(" << call.first << ", df = " << call.df << ")");
        CHECK_THROWS_AS(chi2(call.kind, call.first, call.df), sq::core::PreconditionError);
    }
    // The smallest degrees of freedom, whose half (Boost's parameter) is 0.
    for (const Kind kind : {Kind::pdf, Kind::cdf, Kind::sf, Kind::ppf}) {
        INFO(kind_name(kind));
        constexpr double first = 0.5;
        CHECK_THROWS_AS(chi2(kind, first, least), sq::core::PreconditionError);
    }
}

TEST_CASE("chi²: cdf + sf = 1, cdf rises, logsf is log(sf), isf inverts sf") {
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
