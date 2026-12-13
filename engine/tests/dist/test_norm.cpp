/// @file
/// The dist group's normal distribution: values known from mpmath at 50
/// digits, the edges answered before Boost is called, NaN in and NaN out, the
/// refusals of impossible parameters, the far tail's logsf, and the identities
/// that tie the kinds together; and the group's SQL names and its handlers
/// of Boost's errors.
#include "core/error.hpp"
#include "dist/dist.hpp"
#include "dist/policy.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <array>
#include <bit>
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
    const std::string name = std::format("sqlearn_norm_{}", kind_name(kind));
    INFO(name << " with " << argument << " = " << value);
    try {
        (void)norm(kind, first, mean, sd);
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
    // mp.ncdf(-10) at 50 digits, rounded to the nearest double). Not within
    // 4 ULPs: Boost computes erfc(x / √2), and the rounding of x / √2 alone,
    // magnified by erfc's condition number 2 (x / √2)² = 100 there, costs
    // tens of ULPs (Boost 47, scipy's norm.sf 35, measured 2026-12-13).
    constexpr double ten = 10;
    constexpr double tail_at_ten = 7.619853024160525e-24;
    constexpr std::uint64_t tail_ulps = 64;
    CHECK(ulps(norm(Kind::sf, ten, 0, 1), tail_at_ten) <= tail_ulps);

    // The mean shifts and the standard deviation scales: (7 - 5) / 2 = 1.
    constexpr double x = 7;
    constexpr double mean = 5;
    constexpr double sd = 2;
    CHECK(norm(Kind::cdf, x, mean, sd) == norm(Kind::cdf, 1, 0, 1));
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
    constexpr double most = std::numeric_limits<double>::max();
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
