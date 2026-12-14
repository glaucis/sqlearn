/// @file
/// The argument checks the four families share, each refusal in sqlearn's
/// form (what, Why: and Fix:), its message starting with the SQL function's
/// name and naming the argument and its value
/// (docs/specs/native-engine-phase-3b.md §4.2); and the check of Boost's
/// answer, which no impossible value passes. The dist group's own.
#pragma once

#include "dist/dist.hpp"

#include <initializer_list>
#include <source_location>
#include <string_view>

namespace sq::dist {

/// Return whether the kind's first argument is a probability: ppf and isf.
/// @param kind What it gives.
/// @return Whether it is.
[[nodiscard]] constexpr bool is_inverse(Kind kind) noexcept {
    return kind == Kind::ppf || kind == Kind::isf;
}

/// Refuse a parameter that is not above 0 or is infinite: a standard
/// deviation, degrees of freedom.
/// @param family The distribution.
/// @param kind What it gives.
/// @param argument The parameter's SQL name.
/// @param value Its value, not NaN.
/// @param why Why the distribution has no such parameter.
/// @param fix What the user can do about it.
/// @throws sq::core::Error when value is not above 0 or is infinite.
void require_positive(Family family, Kind kind, std::string_view argument, double value,
                      std::string_view why, std::string_view fix);

/// Refuse a parameter that is infinite: a mean.
/// @param family The distribution.
/// @param kind What it gives.
/// @param argument The parameter's SQL name.
/// @param value Its value, not NaN.
/// @param why Why the distribution has no such parameter.
/// @param fix What the user can do about it.
/// @throws sq::core::Error when value is infinite.
void require_finite(Family family, Kind kind, std::string_view argument, double value,
                    std::string_view why, std::string_view fix);

/// Refuse a probability outside [0, 1], for ppf and isf; any other kind's
/// first argument passes.
/// @param family The distribution.
/// @param kind What it gives.
/// @param p The first argument, not NaN.
/// @throws sq::core::Error when kind is ppf or isf and p is outside [0, 1].
void require_probability(Family family, Kind kind, double p);

/// Return the family's answer, sqlearn's own computation (Boost.Math under
/// a few of its steps), or throw when no answer of the kind can be it:
/// NaN, a cdf or sf outside [0, 1], a density below 0, a logcdf or logsf
/// above 0, an inverse below the support's lower end. Such an answer comes
/// only of an algorithm failing at extreme parameters: sqlearn's bug to
/// report, never an answer to give.
/// @param family The distribution.
/// @param kind What it gives.
/// @param answer The family's answer.
/// @param lowest The support's lower end: −∞ or 0.
/// @param arguments The call's arguments, in the SQL function's order.
/// @param where Where it was called.
/// @return The answer.
/// @throws sq::core::PreconditionError when the answer is impossible.
[[nodiscard]] double checked(Family family, Kind kind, double answer, double lowest,
                             std::initializer_list<double> arguments,
                             std::source_location where = std::source_location::current());

/// Throw for a kind a family's forward switch never receives: ppf and isf,
/// which its caller answers by the inverse first. Reaching it is sqlearn's
/// bug, reported as core::PreconditionError, never undefined behaviour.
/// @param family The distribution.
/// @param kind The kind that should not have arrived.
/// @param where Where it was reached.
/// @throws sq::core::PreconditionError always.
[[noreturn]] void unreachable_kind(Family family, Kind kind,
                                   std::source_location where = std::source_location::current());

} // namespace sq::dist
