/// @file
/// The bridge between the engine's expression trees and DuckDB's Python
/// expressions, which are Python objects of their own: a tree goes to Python
/// node by node, through DuckDB's Python constructors, and comes back as its
/// SQL text, parsed. A node no Python builder can make goes as
/// `duckdb.SQLExpression` of its SQL (the controller's ruling, Part 1's fix
/// wave): the old sq.fn passed a user's expression through untouched. The
/// GIL must be held for each.
#pragma once

#include "expr/tree.hpp"

#include "duckdb/common/types/value.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <nanobind/nanobind.h>

#include <optional>

namespace sq::bindings {

/// Return the Python expression of a tree, built by DuckDB's Python
/// constructors, so its text is what those constructors print.
/// @param tree The tree.
/// @return A duckdb.Expression: a constant (or a constant list, or a cast of
///     one) as `duckdb.ConstantExpression` of its Python value whenever that
///     prints back as the same tree; a column, a call (DISTINCT for count,
///     ORDER BY, FILTER and named arguments with it), a cast or TRY_CAST,
///     CASE, COALESCE, IN, BETWEEN, LIKE and ILIKE (with ESCAPE), `||`,
///     COLLATE, an index, a lambda, the comparison, conjunction and
///     arithmetic operators by their constructors, methods and Python's
///     operators; any other node as `duckdb.SQLExpression` of its SQL.
/// @throws sq::core::Error When a node no builder makes has SQL that cannot
///     be printed or does not parse back to it.
[[nodiscard]] nanobind::object to_python(const duckdb::ParsedExpression &tree);

/// Return the tree of a Python expression.
/// @param expression A duckdb.Expression.
/// @return Its tree: its text, as `str()` gives it, parsed.
/// @throws sq::core::Error When `expression` is no duckdb.Expression: a
///     bug of sqlearn's, as only its own code hands the bridge a value.
/// @throws sq::core::UserError When its text nests past DuckDB's limit (1000
///     levels) or holds a lone surrogate: the user's expression, so the
///     user's mistake.
/// @throws sq::core::Error When the text DuckDB's printer wrote does not
///     parse for any other reason: a bug.
[[nodiscard]] expr::Tree from_python(nanobind::handle expression);

/// Return `duckdb.Expression`, the type every DuckDB expression is: looked
/// up once by a binding's call and handed to is_expression for each
/// argument.
/// @return The type.
[[nodiscard]] nanobind::object expression_type();

/// Return whether a value is a duckdb.Expression.
/// @param value Any Python value.
/// @param type `duckdb.Expression`, from expression_type().
/// @return True when it is one.
[[nodiscard]] bool is_expression(nanobind::handle value, nanobind::handle type);

/// Refuse a value that is no expression where the old code called
/// `x.isnull()` on it, in the AttributeError that call raised.
/// @param value The value.
/// @throws nanobind::attribute_error Always: "'int' object has no attribute
///     'isnull'".
[[noreturn]] void refuse_not_expression(nanobind::handle value);

/// Return the value a node holds, when it is a constant: a literal, a cast
/// of a constant to a built-in type, a negative float, or a list or struct
/// of constants.
/// @param node The node.
/// @return Its value, or nothing when the node is no constant.
[[nodiscard]] std::optional<duckdb::Value> constant_of(const duckdb::ParsedExpression &node);

/// Return the tree of a Python value as a constant.
/// @param value Any value `duckdb.ConstantExpression` takes.
/// @return The tree of `duckdb.ConstantExpression(value)`.
[[nodiscard]] expr::Tree constant_from_python(nanobind::handle value);

/// Add `_round_trip`, the bridge's test hook, to the module.
/// @param m The _native module.
void add_expressions(nanobind::module_ &m);

} // namespace sq::bindings
