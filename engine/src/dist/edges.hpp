/// @file
/// The edges the families share, answered by sqlearn before Boost is called,
/// so Boost sees only a finite x inside the support and a p strictly inside
/// (0, 1) (docs/specs/native-engine-phase-3b.md §4.2, §4.3). The dist
/// group's own.
#pragma once

#include "dist/dist.hpp"

#include <optional>

namespace sq::dist {

/// Answer the edges of a distribution on the whole line (the normal, t):
/// x = ±∞, and p of 0 or 1 to ppf and isf.
/// @param kind What it gives.
/// @param x The value, not NaN, or for ppf and isf a probability in [0, 1].
/// @return The answer at an edge; nothing inside them.
[[nodiscard]] std::optional<double> line_edge(Kind kind, double x);

/// Answer the edges of a distribution on [0, ∞) (chi², F): x at 0 or
/// below, x = +∞, and p of 0 or 1 to ppf and isf. At 0 the density has a
/// pole when `shape` is below 2, is `limit` when it is 2, and is 0 above.
/// @param kind What it gives.
/// @param x The value, not NaN, or for ppf and isf a probability in [0, 1].
/// @param shape The parameter that shapes the density at 0: chi²'s df, F's
/// dfn.
/// @param limit The density's limit at 0 when shape is 2.
/// @return The answer at an edge; nothing inside them.
[[nodiscard]] std::optional<double> half_line_edge(Kind kind, double x, double shape, double limit);

} // namespace sq::dist
