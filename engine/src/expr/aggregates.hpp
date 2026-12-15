/// @file
/// Each aggregate's expression, `sq.agg` given a column in Python: the
/// expression the old `agg/aggregates.py` built. Missing values (NULL, and
/// NaN in a float column) are left out of every one; the exact quantiles,
/// the mode, the standard deviation and the variance are markers the
/// compositor computes in stages of its own (helpers.hpp).
#pragma once

#include "agg/agg.hpp"
#include "expr/tree.hpp"

namespace sq::expr {

/// Return `x` as DOUBLE, or NULL where it is missing (NULL or NaN): an
/// aggregate skips NULL, so it runs over the present values alone.
/// @param x The column or expression.
/// @return `CASE WHEN is_missing(x) THEN NULL ELSE x::DOUBLE END`.
[[nodiscard]] Tree present(Tree x);

/// Return `x` in its own type, or NULL where it is NaN (NULL stays NULL),
/// for the aggregates taking any type: only FLOAT and DOUBLE hold NaN, and
/// text is never cast.
/// @param x The column or expression.
/// @return `CASE WHEN typeof(x) IN ('FLOAT', 'DOUBLE') AND
///     isnan(TRY_CAST(x AS DOUBLE)) THEN NULL ELSE x END`.
[[nodiscard]] Tree present_value(Tree x);

/// Return an aggregate's expression over a column.
/// @param aggregate The aggregate, with its params.
/// @param x The column or expression.
/// @return Its expression, such as `favg(present(x))` for the mean or
///     `__sqlearn_quantile(present(x), q, method)` for a quantile.
/// @throws core::UserError When a param with no default was not given.
[[nodiscard]] Tree build(const agg::Aggregate &aggregate, Tree x);

} // namespace sq::expr
