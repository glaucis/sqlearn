/// @file
/// What the session's files share and the public header does not offer: the
/// quoting of names and text, the running of a query that must work, and the
/// reading of a table's name.
#pragma once

// What the public header declares comes first, so each translation unit sees
// it as include-what-you-use wants (this file adds to it).
#include "session/session.hpp" // IWYU pragma: keep

#include <optional>
#include <string>
#include <string_view>
#include <tuple>
#include <vector>

#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"

namespace sq::session::detail {

/// A (database, schema, table) to look for.
using Candidate = std::tuple<std::string, std::string, std::string>;

/// Run a query, or refuse it.
/// @param con The connection.
/// @param sql The query.
/// @param what What the query reads, for the message.
/// @return Its result.
/// @throws core::UserError When DuckDB refuses it.
duckdb::unique_ptr<duckdb::QueryResult> run(duckdb::Connection &con, const std::string &sql,
                                            const std::string &what);

/// Quote text as a string literal.
/// @param text Any text.
/// @return It in single quotes, each quote inside doubled.
std::string literal(std::string_view text);

/// Quote a name as a DuckDB identifier, always.
/// @param name Any text.
/// @return It in double quotes, each quote inside doubled.
std::string identifier(const std::string &name);

/// Compare a column of names with a name as DuckDB's binder does: without
/// the case of ASCII letters, every other character exact (SQL's `lower()`
/// folds É to é, which the binder does not).
/// @param column The column's SQL.
/// @param name The name.
/// @return A SQL condition.
std::string same_name(std::string_view column, std::string_view name);

/// Split a name at its dots.
/// @param name `table`, `schema.table` or the like.
/// @return Its parts, or none when it has more than three or an empty one.
std::optional<std::vector<std::string>> split_name(std::string_view name);

/// List the places a name may mean, in the order they are tried.
/// @param con The connection, for its current database and schema.
/// @param parts The name's one to three parts.
/// @return The candidates.
std::vector<Candidate> candidates_of(duckdb::Connection &con,
                                     const std::vector<std::string> &parts);

/// Say whether a temporary table has this name.
/// @param con The connection.
/// @param table The table's name.
/// @return True when one exists, which shadows a database's.
bool shadowed(duckdb::Connection &con, const std::string &table);

/// Say whether the text starts with a scheme other than `file`.
/// @param text Any text.
/// @return True for `<scheme>://`, `file://` excepted; a one-letter scheme is
///         a Windows drive, not a URL.
[[nodiscard]] bool remote(std::string_view text);

} // namespace sq::session::detail
