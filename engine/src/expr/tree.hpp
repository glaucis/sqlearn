/// @file
/// sqlearn's expressions: DuckDB's own parsed expression trees, built from a
/// column's name, a constant, a function call or SQL text, and printed back
/// as SQL. The steps build their SQL from these trees; the bindings convert
/// them to Python and back.
#pragma once

#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/parser_options.hpp"

// std::default_delete, the deleter of Tree's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <vector>

namespace sq::expr {

/// An expression: the root of DuckDB's parsed expression tree, which owns
/// its children.
using Tree = duckdb::unique_ptr<duckdb::ParsedExpression>;

/// Return the tree of a column, by its name alone.
/// @param name The column's name, as the data has it (any case, any
///     character).
/// @return The column's reference.
[[nodiscard]] Tree column(std::string_view name);

/// Return the tree of a constant.
/// @param value The constant, with its type.
/// @return The tree DuckDB gives the value: a literal when it reads back as
///     the same value, else the constructor or cast that keeps its type.
[[nodiscard]] Tree constant(const duckdb::Value &value);

/// Return the tree of a call to a function, by its name alone (no schema).
/// @param function The function's name.
/// @param args Its arguments, in their order.
/// @return The call.
[[nodiscard]] Tree call(std::string_view function, std::vector<Tree> args);

/// Return the tree of one SQL expression.
/// @param sql The expression's SQL text.
/// @return Its tree, as DuckDB's parser reads it.
/// @throws sq::core::Error When the text is no expression DuckDB reads, or
///     more than one.
[[nodiscard]] Tree parse(std::string_view sql);

/// Return the tree of one SQL expression, parsed with a connection's options
/// (its `max_expression_depth`, ADR 0098).
/// @param sql The expression's SQL text.
/// @param options The parser's options, as a client context gives them.
/// @return Its tree.
/// @throws sq::core::Error As the overload above.
[[nodiscard]] Tree parse(std::string_view sql, const duckdb::ParserOptions &options);

/// Return a tree's SQL text, as DuckDB prints it.
/// @param tree The tree.
/// @return Its SQL, names quoted where SQL needs it.
[[nodiscard]] std::string to_sql(const duckdb::ParsedExpression &tree);

} // namespace sq::expr
