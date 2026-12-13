/// @file
/// The dist group's Student's t distribution: values known from mpmath at 50
/// digits, the edges answered before Boost is called, NaN in and NaN out, the
/// refusals of impossible degrees of freedom, degrees of freedom that are not
/// whole, extreme ones answered and never NaN, and the identities that tie
/// the kinds together.
#include "core/error.hpp"
#include "dist/dist.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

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

/// Check that t(kind, first, df) refuses, naming `argument` and its value,
/// with a reason and a fix; the fix holding `in_fix` too.
/// @param kind The kind.
/// @param first Its first argument, x or p.
/// @param df The degrees of freedom.
/// @param argument The argument's name the message must hold.
/// @param value The argument's value the message must hold.
/// @param in_fix What the fix must hold, or nothing.
void check_refused(Kind kind, double first, double df, std::string_view argument, double value,
                   std::string_view in_fix = "") {
    const std::string name = std::format("sqlearn_t_{}", kind_name(kind));
    INFO(name << " with " << argument << " = " << value);
    try {
        (void)sq::dist::t(kind, first, df);
        FAIL("no refusal");
    } catch (const sq::core::Error &error) {
        const std::string what = error.what();
        INFO(what);
        CHECK(what.starts_with(name));
        CHECK(what.find(argument) != std::string::npos);
        CHECK(what.find(std::format("{}", value)) != std::string::npos);
        CHECK_FALSE(error.why().empty());
        CHECK_FALSE(error.fix().empty());
        CHECK(error.fix().find(in_fix) != std::string::npos);
    }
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

TEST_CASE("t with extreme degrees of freedom or x answers, never NaN") {
    constexpr double most = std::numeric_limits<double>::max();
    constexpr double least = std::numeric_limits<double>::denorm_min();
    constexpr std::array dfs = {1e-300, 1e-10, 1.0, 1e10, 1e300, most};
    constexpr std::array xs = {-most, -1e300, -1.0, -1e-300, 0.0, 1e-300, 1.0, 1e300, most};
    constexpr std::array ps = {0.0, least, 1e-300, 0.5, 1 - eps, 1.0};
    for (const double df : dfs) {
        for (const Kind kind : kinds) {
            const bool inverse = kind == Kind::ppf || kind == Kind::isf;
            for (const double first :
                 inverse ? std::span<const double>(ps) : std::span<const double>(xs)) {
                INFO(kind_name(kind) << "(" << first << ", df = " << df << ")");
                CHECK(!std::isnan(sq::dist::t(kind, first, df)));
            }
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
    constexpr double least = std::numeric_limits<double>::denorm_min();
    for (const Kind kind : {Kind::pdf, Kind::logpdf, Kind::ppf, Kind::isf}) {
        INFO(kind_name(kind));
        const double first = 0.25;
        CHECK_THROWS_AS(sq::dist::t(kind, first, least), sq::core::PreconditionError);
    }
}

TEST_CASE("t: cdf + sf = 1, cdf rises, logsf is log(sf), isf inverts sf") {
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
