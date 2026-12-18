/// @file
/// What the built-in steps share (the old `preprocessing/_missing.py` and
/// the trees each step builds): DuckDB's trees for a cast, a number, a CASE
/// and the infinity check, a column's learned value by name, and the two
/// refusals at learn, an all-missing column and infinity (ADR 0030), in the
/// what/Why/Fix form Part 1 gave the old words.
#pragma once

#include "expr/tree.hpp"
#include "step/step.hpp"
#include "steps/scale.hpp"

#include "duckdb/common/types/value.hpp"

#include <string_view>

namespace sq::steps::detail {

/// Return `x` cast to DOUBLE.
/// @param x The expression.
/// @return `CAST(x AS DOUBLE)`.
[[nodiscard]] expr::Tree as_double(expr::Tree x);

/// Return a DOUBLE constant.
/// @param value The number.
/// @return Its tree.
[[nodiscard]] expr::Tree number(double value);

/// Return `CASE WHEN when THEN then ELSE otherwise END`.
/// @param when The condition.
/// @param then The value where it holds.
/// @param otherwise The value elsewhere.
/// @return The CASE.
[[nodiscard]] expr::Tree when(expr::Tree when, expr::Tree then, expr::Tree otherwise);

/// Return a 0/1 INTEGER that is 1 where a test holds: an encoder's
/// category column, the imputer's `missing` column.
/// @param test The test.
/// @return `CAST(CASE WHEN test THEN 1 ELSE 0 END AS INTEGER)`.
[[nodiscard]] expr::Tree flag(expr::Tree test);

/// Return the aggregate saying whether a column holds infinity (the old
/// `infinite`).
/// @param x The column.
/// @return `max(CASE WHEN isinf(x::DOUBLE) THEN 'inf'::DOUBLE ELSE 0.0 END)`.
[[nodiscard]] expr::Tree infinite(const expr::Tree &x);

/// Return an aggregate's expression over a column.
/// @param part The aggregate, with the user's build for one of the user's
///     own.
/// @param x The column.
/// @return The user's build of it, or expr::build's.
[[nodiscard]] expr::Tree built(const Part &part, const expr::Tree &x);

/// Return a column's learned value.
/// @param values The column's values.
/// @param name The learned name.
/// @return The value; NULL when it learned no such name.
[[nodiscard]] duckdb::Value learned_value(const step::ColumnValues &values, std::string_view name);

/// Refuse a column every value of which is missing (the old
/// `refuse_all_missing`).
/// @param step The step's name.
/// @param column The column.
/// @throws core::StepError Always (no position: the compositor names it).
[[noreturn]] void refuse_all_missing(std::string_view step, std::string_view column);

/// Refuse a column holding infinity, when its learned `infinite` says so
/// (the old `refuse_infinite`, ADR 0030).
/// @param step The step's name.
/// @param values The column's values.
/// @throws core::StepError When `infinite` is learned and infinite (no
///     position: the compositor names it).
void refuse_infinite(std::string_view step, const step::ColumnValues &values);

} // namespace sq::steps::detail
