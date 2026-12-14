/// @file
/// What the dist group's tests share: the constants, the distance between two
/// doubles in ULPs, the kinds' SQL names, the check of a refusal, and the
/// table of calls Boost.Math is known to fail. The group's tests' own.
#pragma once

#include "core/error.hpp"
#include "dist/dist.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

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

namespace sq::dist::testing {

/// The machine epsilon of a double.
inline constexpr double eps = std::numeric_limits<double>::epsilon();

/// Infinity.
inline constexpr double inf = std::numeric_limits<double>::infinity();

/// A quiet NaN.
inline constexpr double not_a_number = std::numeric_limits<double>::quiet_NaN();

/// The largest double.
inline constexpr double most = std::numeric_limits<double>::max();

/// The smallest positive double, subnormal.
inline constexpr double least = std::numeric_limits<double>::denorm_min();

/// Every kind, in the order of the enumeration.
inline constexpr std::array kinds = {Kind::pdf, Kind::logpdf, Kind::cdf, Kind::logcdf,
                                     Kind::sf,  Kind::logsf,  Kind::ppf, Kind::isf};

/// Return whether the kind's first argument is a probability: ppf and isf.
/// @param kind The kind.
/// @return Whether it is.
[[nodiscard]] constexpr bool is_inverse(Kind kind) noexcept {
    return kind == Kind::ppf || kind == Kind::isf;
}

/// Return how many doubles lie between `a` and `b`, both finite: 0 when equal.
/// @param a One double.
/// @param b The other.
/// @return The distance in units in the last place.
[[nodiscard]] inline std::uint64_t ulps(double a, double b) {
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
[[nodiscard]] inline std::string_view kind_name(Kind kind) {
    switch (kind) {
    case Kind::pdf:
        return "pdf";
    case Kind::logpdf:
        return "logpdf";
    case Kind::cdf:
        return "cdf";
    case Kind::logcdf:
        return "logcdf";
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

/// Check that `call` refuses with sqlearn's error: its message starting with
/// sqlearn_<family>_<kind> and naming `argument` and its value, with a reason
/// and a fix, the fix holding `in_fix`.
/// @param family The distribution's SQL name: "norm", "t", "chi2" or "f".
/// @param kind The kind.
/// @param call What makes the call.
/// @param argument The argument's name the message must hold.
/// @param value The argument's value the message must hold.
/// @param in_fix What the fix must hold, or nothing.
template <class Call>
void check_refused(std::string_view family, Kind kind, Call call, std::string_view argument,
                   double value, std::string_view in_fix = "") {
    const std::string name = std::format("sqlearn_{}_{}", family, kind_name(kind));
    INFO(name << " with " << argument << " = " << value);
    try {
        (void)call();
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

/// A call of a family's function: its kind, its first argument and up to
/// two parameters (the second 0 for a family with one).
struct Call {
    Kind kind;         ///< What it gives.
    double first;      ///< x, or p for ppf and isf.
    double parameter;  ///< df, or F's dfn.
    double second = 0; ///< F's dfd; 0 for t and chi².
};

/// Return whether `call` is one of `known`.
/// @param known The calls Boost.Math is known to fail.
/// @param call The call.
/// @return Whether it is.
[[nodiscard]] inline bool is_known_limit(std::span<const Call> known, const Call &call) {
    return std::ranges::any_of(known, [&](const Call &limit) {
        return limit.kind == call.kind && limit.first == call.first &&
               limit.parameter == call.parameter && limit.second == call.second;
    });
}

/// Check a density and its log at an x inside the support: the density
/// finite where it has no pole; the log finite (finite where the density
/// underflows too) where the log itself lies within the doubles; and where
/// the density is a finite normal double, the log within 4ε of its log.
/// @param pdf The density.
/// @param logpdf Its log, as the function answers it.
/// @param without_pole Whether the density can have no pole at this x.
/// @param log_within Whether the log lies within the doubles: with a degree
/// of freedom of the largest double it can be below −1.8e308 (chi²'s at
/// x = 1 is −6e310), and −∞ is then its honest answer.
inline void check_density(double pdf, double logpdf, bool without_pole, bool log_within) {
    INFO("pdf " << pdf << ", logpdf " << logpdf);
    if (without_pole) {
        CHECK(std::isfinite(pdf));
    }
    if (log_within) {
        CHECK(std::isfinite(logpdf));
    }
    if (pdf >= std::numeric_limits<double>::min() && std::isfinite(pdf)) {
        CHECK(std::abs(logpdf - std::log(pdf)) <= 4 * eps * std::max(1.0, std::abs(logpdf)));
    }
}

} // namespace sq::dist::testing
