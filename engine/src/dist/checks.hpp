/// @file
/// The argument checks the four families share, each refusal in sqlearn's
/// form (what, Why: and Fix:), its message starting with the SQL function's
/// name and naming the argument and its value
/// (docs/specs/native-engine-phase-3b.md §4.2). The dist group's own.
#pragma once

#include "dist/dist.hpp"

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

} // namespace sq::dist
