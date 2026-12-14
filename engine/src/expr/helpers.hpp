/// @file
/// The helpers steps build their SQL from beside the trees of tree.hpp: the
/// missing-value test, the markers' names, the grouped marker and the
/// identifier quoting. The markers are function calls of those names that
/// DuckDB never runs: the compositor finds them in a learned value and
/// computes each its own way.
#pragma once

#include "expr/tree.hpp"

#include <string>
#include <string_view>

namespace sq::expr {

/// The quantile marker's name: `__sqlearn_quantile(x, q, method)`. Not a
/// DuckDB function: the compositor computes the quantile by sorting, because
/// DuckDB's own `quantile_cont` keeps a column's values in memory and so
/// cannot learn from data larger than memory.
inline constexpr std::string_view quantile_marker = "__sqlearn_quantile";

/// The mode marker's name: `__sqlearn_mode(x)`. Not a DuckDB function: the
/// compositor counts each value in a GROUP BY, which spills to disk, and
/// breaks a tie to the smallest value, which DuckDB's `mode` does not
/// promise.
inline constexpr std::string_view mode_marker = "__sqlearn_mode";

/// The standard deviation marker's name: `__sqlearn_std(x)`. Not a DuckDB
/// function: the compositor computes the population standard deviation of
/// `x` (its present values, as DOUBLE) in two passes, the mean with the
/// compensated `favg`, then `sqrt(favg((x - mean) ^ 2))` beside that mean.
inline constexpr std::string_view std_marker = "__sqlearn_std";

/// The variance marker's name: `__sqlearn_var(x)`. Not a DuckDB function:
/// the population variance of `x`, from the same two passes as the standard
/// deviation's (`favg((x - mean) ^ 2)`).
inline constexpr std::string_view var_marker = "__sqlearn_var";

/// The grouped marker's name: `__sqlearn_target_stats(x, y, fold)`. Not a
/// DuckDB function: the compositor computes it in a `GROUP BY fold, x` stage
/// of its own (NULL is a category, as is NaN), returning per inner fold and
/// category the count, and the sum and the sum of squares of `y - min(y)`,
/// what a step learning from the target needs to learn on every inner
/// fold's complement at once.
inline constexpr std::string_view target_stats_marker = "__sqlearn_target_stats";

/// Return whether `x` is NULL or NaN.
/// @param x The column or expression to test.
/// @return `x IS NULL OR isnan(x::DOUBLE)`.
[[nodiscard]] Tree is_missing(Tree x);

/// Return the grouped marker counting and summing `y` per fold and category.
/// @param x The column whose values are the categories.
/// @param y The target, as a number.
/// @param fold Each row's inner fold.
/// @return `__sqlearn_target_stats(x, y, fold)`.
[[nodiscard]] Tree target_stats(Tree x, Tree y, Tree fold);

/// Return a name as a SQL identifier.
/// @param name Any column or table name.
/// @return The name in double quotes, each inner `"` doubled.
[[nodiscard]] std::string quote(std::string_view name);

} // namespace sq::expr
