/// @file
/// Reading what a string names: the choice of its key, and the key.
#include "core/error.hpp"
#include "session/session.hpp"

#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"

#include <format>
// std::default_delete, the deleter of a query result: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::session {

namespace {

/// Run a query that must work, for a string's reading.
/// @param con The connection.
/// @param sql The query.
/// @param what What it reads, for the message.
/// @param fix The fix.
/// @return Its result.
/// @throws core::UserError When DuckDB refuses it, with its reason.
duckdb::unique_ptr<duckdb::QueryResult> must_read(duckdb::Connection &con, const std::string &sql,
                                                  const std::string &what, const std::string &fix) {
    auto result = con.Query(sql);
    if (result->HasError()) {
        throw core::UserError(std::format("DuckDB cannot read {}.", what), result->GetError(), fix);
    }
    return result;
}

/// Key a base table of a database file by its content, as every table (its
/// block list is no key: DuckDB reuses block ids), and say when it changed in
/// place since sqlearn last learned from it.
/// @param con The connection.
/// @param table The table.
/// @param named Where its key goes.
/// @param learning Whether the read is for learning.
void key_file_table(duckdb::Connection &con, const FileTable &table, NamedData &named,
                    bool learning) {
    (void)must_read(con, named.from + " LIMIT 0", std::format("the table {}", table.qualified),
                    "Check that the table still exists.");
    named.content = content_key(con, named.from);
    if (learning) {
        named.warning = notice_edit(table, named.content->rows, named.content->schema,
                                    storage(con, table.sql_name));
    }
}

} // namespace

NamedData key_named(duckdb::Connection &con, Named kind, std::string_view text, bool is_path,
                    bool learning) {
    NamedData named;
    named.from = "SELECT * FROM " + from_sql(con, kind, text);
    if (kind == Named::table) {
        if (auto table = file_table(con, text)) {
            named.from = "SELECT * FROM " + table->sql_name;
            key_file_table(con, *table, named, learning);
            named.table = std::move(table);
            return named;
        }
        named.content = content_key(con, named.from);
        return named;
    }
    if (kind == Named::remote_file) {
        // No size and time without a request a file: the content is the key.
        named.content = content_key(con, named.from);
        return named;
    }
    try {
        named.files = file_key(con, text);
    } catch (const core::UserError &error) {
        // A string matching no file may have meant a table: the old message.
        if (is_path || !std::string_view(error.what()).starts_with("No file matches")) {
            throw;
        }
        throw core::UserError(
            std::format("'{}' is not a file or a table on the connection.", text),
            "No table or view of the connection has that name, and no file matches it as a path "
            "or glob.",
            "Check the name, path or glob; or pass a DuckDB relation or a data frame.");
    }
    (void)must_read(con, named.from + " LIMIT 0", std::format("'{}'", text),
                    "Pass a file in a format DuckDB reads (Parquet, CSV or JSON, or one an "
                    "extension you installed reads), named with its suffix.");
    return named;
}

} // namespace sq::session
