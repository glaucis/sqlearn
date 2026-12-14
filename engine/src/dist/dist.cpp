/// @file
/// The SQL names, the argument checks the four families share, and the
/// handlers of the Boost.Math policy's user errors (policy.hpp).
#include "dist/dist.hpp"

#include "core/error.hpp"
#include "dist/checks.hpp"
#include "dist/policy.hpp"

#include <cmath>
#include <cstddef>
#include <format>
#include <initializer_list> // IWYU pragma: keep (checked's arguments)
#include <source_location>
#include <string>
#include <string_view>

namespace sq::dist {

namespace {

/// Return the family's name as the SQL functions spell it.
/// @param family The distribution.
/// @return "norm", "t", "chi2" or "f".
std::string_view family_name(Family family) {
    switch (family) {
    case Family::norm:
        return "norm";
    case Family::t:
        return "t";
    case Family::chi2:
        return "chi2";
    case Family::f:
        return "f";
    }
    return "unknown";
}

/// Return the kind's name as the SQL functions spell it.
/// @param kind What it gives.
/// @return "pdf", "logpdf", "cdf", "logcdf", "sf", "logsf", "ppf" or "isf".
std::string_view kind_name(Kind kind) {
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
    return "unknown";
}

/// Throw the refusal of `argument` = `value` for sql_name(family, kind).
/// @param family The distribution.
/// @param kind What it gives.
/// @param argument The argument's SQL name.
/// @param value Its value.
/// @param why Why it is refused.
/// @param fix What the user can do about it.
/// @throws sq::core::Error always.
[[noreturn]] void refuse(Family family, Kind kind, std::string_view argument, double value,
                         std::string_view why, std::string_view fix) {
    throw core::Error(std::format("{}: {} is {}", sql_name(family, kind), argument, value),
                      std::string(why), std::string(fix));
}

/// Return `text` with each "%1%" (Boost's placeholder) replaced by `by`.
/// @param text Boost's text.
/// @param by What stands in for the placeholder.
/// @return The text filled in.
std::string fill(std::string_view text, std::string_view by) {
    constexpr std::string_view placeholder = "%1%";
    std::string out;
    std::size_t from = 0;
    for (auto at = text.find(placeholder); at != std::string_view::npos;
         at = text.find(placeholder, from)) {
        out.append(text.substr(from, at - from));
        out.append(by);
        from = at + placeholder.size();
    }
    out.append(text.substr(from));
    return out;
}

/// Throw the error of a Boost.Math error the policy hands to sqlearn: a
/// bug of sqlearn's, since every edge is answered before any computation
/// (Boost's or sqlearn's own) begins.
/// @param kind Boost's error: domain, pole, evaluation or rounding.
/// @param function Boost's function, with its "%1%" placeholders.
/// @param message Boost's message, with its "%1%" placeholder.
/// @param value The value Boost reports.
/// @param where Where the handler was called.
/// @throws sq::core::PreconditionError always.
[[noreturn]] void boost_error(std::string_view kind, const char *function, const char *message,
                              double value,
                              std::source_location where = std::source_location::current()) {
    const std::string shown = std::format("{}", value);
    throw core::PreconditionError(
        std::format("Boost.Math raised a {} error in {}: {}", kind,
                    fill(function != nullptr ? function : "an unnamed function", "double"),
                    fill(message != nullptr ? message : "no message", shown)),
        where);
}

} // namespace

std::string sql_name(Family family, Kind kind) {
    return std::format("sqlearn_{}_{}", family_name(family), kind_name(kind));
}

std::string_view first_argument(Kind kind) {
    return is_inverse(kind) ? "p" : "x";
}

void require_positive(Family family, Kind kind, std::string_view argument, double value,
                      std::string_view why, std::string_view fix) {
    if (value > 0 && std::isfinite(value)) {
        return;
    }
    refuse(family, kind, argument, value, why, fix);
}

void require_finite(Family family, Kind kind, std::string_view argument, double value,
                    std::string_view why, std::string_view fix) {
    if (std::isfinite(value)) {
        return;
    }
    refuse(family, kind, argument, value, why, fix);
}

void require_probability(Family family, Kind kind, double p) {
    if (!is_inverse(kind) || (p >= 0 && p <= 1)) {
        return;
    }
    refuse(family, kind, first_argument(kind), p,
           std::format("{} answers the x at which the {} tail holds a probability p, and a "
                       "probability lies between 0 and 1",
                       kind_name(kind), kind == Kind::ppf ? "lower" : "upper"),
           "pass p between 0 and 1: a p outside it comes of the query that computes it (a "
           "percentage not divided by 100, a sum of probabilities past 1)");
}

double checked(Family family, Kind kind, double answer, double lowest,
               std::initializer_list<double> arguments, std::source_location where) {
    bool possible = !std::isnan(answer);
    switch (kind) {
    case Kind::pdf:
        possible = possible && answer >= 0;
        break;
    case Kind::logpdf:
        break;
    case Kind::cdf:
    case Kind::sf:
        possible = possible && answer >= 0 && answer <= 1;
        break;
    case Kind::logcdf:
    case Kind::logsf:
        possible = possible && answer <= 0;
        break;
    case Kind::ppf:
    case Kind::isf:
        possible = possible && answer >= lowest;
        break;
    }
    if (possible) {
        return answer;
    }
    std::string shown;
    for (const double argument : arguments) {
        shown += std::format("{}{}", shown.empty() ? "" : ", ", argument);
    }
    throw core::PreconditionError(
        std::format("sqlearn computed the impossible answer {} for {}({})", answer,
                    sql_name(family, kind), shown),
        where);
}

void unreachable_kind(Family family, Kind kind, std::source_location where) {
    throw core::PreconditionError(
        std::format("{} reached a forward function's switch, which answers no inverse",
                    sql_name(family, kind)),
        where);
}

} // namespace sq::dist

namespace boost::math::policies {

template <class T> T user_domain_error(const char *function, const char *message, const T &val) {
    sq::dist::boost_error("domain", function, message, val);
}

template <class T> T user_pole_error(const char *function, const char *message, const T &val) {
    sq::dist::boost_error("pole", function, message, val);
}

template <class T>
T user_evaluation_error(const char *function, const char *message, const T &val) {
    sq::dist::boost_error("evaluation", function, message, val);
}

template <class T, class TargetType>
TargetType user_rounding_error(const char *function, const char *message, const T &val,
                               const TargetType & /*t*/) {
    sq::dist::boost_error("rounding", function, message, val);
}

template double user_domain_error<double>(const char *function, const char *message,
                                          const double &val);
template double user_pole_error<double>(const char *function, const char *message,
                                        const double &val);
template double user_evaluation_error<double>(const char *function, const char *message,
                                              const double &val);
template double user_rounding_error<double, double>(const char *function, const char *message,
                                                    const double &val, const double &t);
template int user_rounding_error<double, int>(const char *function, const char *message,
                                              const double &val, const int &t);
template long user_rounding_error<double, long>(const char *function, const char *message,
                                                const double &val, const long &t);
template long long user_rounding_error<double, long long>(const char *function, const char *message,
                                                          const double &val, const long long &t);

} // namespace boost::math::policies
