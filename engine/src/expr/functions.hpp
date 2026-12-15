/// @file
/// The column functions steps build their SQL from, `sq.fn` in Python: each
/// the DuckDB call the old Python function made.
#pragma once

#include "expr/tree.hpp"

#include <vector>

namespace sq::expr {

/// Return the natural logarithm of `x`.
/// @param x The column or expression.
/// @return `ln(x)`.
[[nodiscard]] Tree ln(Tree x);

/// Return the base-10 logarithm of `x`.
/// @param x The column or expression.
/// @return `log10(x)`.
[[nodiscard]] Tree log10(Tree x);

/// Return e raised to `x`.
/// @param x The column or expression.
/// @return `exp(x)`.
[[nodiscard]] Tree exp(Tree x);

/// Return the square root of `x`.
/// @param x The column or expression.
/// @return `sqrt(x)`.
[[nodiscard]] Tree sqrt(Tree x);

/// Return the absolute value of `x`.
/// @param x The column or expression.
/// @return `abs(x)`.
[[nodiscard]] Tree abs(Tree x);

/// Return `x` in lower case.
/// @param x The text column or expression.
/// @return `lower(x)`.
[[nodiscard]] Tree lower(Tree x);

/// Return `x` in upper case.
/// @param x The text column or expression.
/// @return `upper(x)`.
[[nodiscard]] Tree upper(Tree x);

/// Return the smallest of the values in each row.
/// @param xs Any number of columns or expressions: one call, never a nest.
/// @return `least(x, ...)`.
[[nodiscard]] Tree least(std::vector<Tree> xs);

/// Return the largest of the values in each row.
/// @param xs Any number of columns or expressions: one call, never a nest.
/// @return `greatest(x, ...)`.
[[nodiscard]] Tree greatest(std::vector<Tree> xs);

/// Return the first value in each row that is not NULL.
/// @param xs Any number of columns or expressions, in order of preference:
///     one operator, never a nest.
/// @return DuckDB's `COALESCE(x, ...)` operator, as its parser reads the
///     keyword (not a call named coalesce).
[[nodiscard]] Tree coalesce(std::vector<Tree> xs);

} // namespace sq::expr
