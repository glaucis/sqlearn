/// @file
/// The string rule: a string names a table if one exists, else what DuckDB
/// reads with `FROM '<string>'`.
#include "core/expects.hpp"
#include "session/internal.hpp"
#include "session/session.hpp"

#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"

#include <cstddef>
#include <cstdint>
// std::default_delete, the deleter of a query result: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <tuple> // IWYU pragma: keep
#include <vector>

namespace sq::session {

namespace {

/// Say whether a table or view is called `table` in one place.
/// @param con The connection.
/// @param where The database, schema and table, compared without the
///        case of ASCII letters, as DuckDB's binder compares them.
/// @return True when one exists (a temporary one, which lives in the
///         `temp` database, included).
bool exists_at(duckdb::Connection &con, const detail::Candidate &where) {
    const auto &[d, s, t] = where;
    std::string sql("SELECT count(*) FROM (SELECT database_name, schema_name, table_name "
                    "AS n FROM duckdb_tables() UNION ALL SELECT database_name, "
                    "schema_name, view_name AS n FROM duckdb_views() WHERE NOT internal)");
    sql += " WHERE " + detail::same_name("database_name", d) + " AND " +
           detail::same_name("schema_name", s) + " AND " + detail::same_name("n", t);
    return detail::run(con, sql, "the tables")->Fetch()->GetValue(0, 0).GetValue<std::int64_t>() !=
           0;
}

/// Say whether a temporary table or view has this name.
/// @param con The connection.
/// @param name The name, compared as `exists_at` compares.
/// @return True when one does.
bool temporary_called(duckdb::Connection &con, const std::string &name) {
    const std::string sql = "SELECT count(*) FROM (SELECT table_name AS n FROM duckdb_tables() "
                            "WHERE temporary AND NOT internal UNION "
                            "ALL SELECT view_name AS n FROM duckdb_views() WHERE temporary AND NOT "
                            "internal) WHERE " +
                            detail::same_name("n", name);
    return detail::run(con, sql, "the tables")->Fetch()->GetValue(0, 0).GetValue<std::int64_t>() !=
           0;
}

/// Say whether a table or view is called exactly `name`, as one name.
/// @param con The connection.
/// @param name Any text.
/// @return True when one is, in the current schema or as a temporary one.
bool called(duckdb::Connection &con, const std::string &name) {
    if (temporary_called(con, name)) {
        return true;
    }
    for (const auto &candidate : detail::candidates_of(con, {name})) {
        if (exists_at(con, candidate)) {
            return true;
        }
    }
    return false;
}

/// Say whether a table or view is called `text`, as a qualified name or as
/// one.
/// @param con The connection.
/// @param text Any text.
/// @return True when one is.
bool names_table(duckdb::Connection &con, const std::string &text) {
    if (const auto parts = detail::split_name(text)) {
        if (parts->size() == 1 && temporary_called(con, parts->at(0))) {
            return true;
        }
        for (const auto &candidate : detail::candidates_of(con, *parts)) {
            if (exists_at(con, candidate)) {
                return true;
            }
        }
        if (parts->size() == 1) {
            return false;
        }
    }
    return called(con, text);
}

/// Say whether the text starts with a scheme other than `file`.
/// @param text Any text.
/// @return True for `<scheme>://`, `file://` excepted.
bool remote(std::string_view text) {
    const auto colon = text.find("://");
    // A one-letter scheme is a Windows drive (`C://x`), far more likely
    // than a URL.
    if (colon == std::string_view::npos || colon < 2) {
        return false;
    }
    // RFC 3986: a letter, then letters, digits, plus, minus and dot.
    for (std::size_t i = 0; i < colon; ++i) {
        const auto c = text.at(i);
        const bool letter = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
        const bool more = (c >= '0' && c <= '9') || c == '+' || c == '-' || c == '.';
        if (!letter && !(i > 0 && more)) {
            return false;
        }
    }
    std::string scheme(text.substr(0, colon));
    for (auto &c : scheme) {
        if (c >= 'A' && c <= 'Z') {
            c = static_cast<char>(c - 'A' + 'a');
        }
    }
    return scheme != "file";
}

} // namespace

Named classify(duckdb::Connection &con, std::string_view text, bool is_path) {
    if (!is_path && !text.empty() && names_table(con, std::string(text))) {
        return Named::table;
    }
    return remote(text) ? Named::remote_file : Named::file;
}

std::string from_sql(Named kind, std::string_view text) {
    SQ_EXPECTS(kind != Named::table);
    return detail::literal(text);
}

namespace {

/// Write a table's name, each dot-separated part quoted when DuckDB needs it.
/// @param text The name.
/// @return What follows `FROM`.
std::string table_sql(std::string_view text) {
    std::string out;
    if (const auto parts = detail::split_name(text)) {
        for (const auto &part : *parts) {
            out += out.empty() ? "" : ".";
            out += duckdb::SQLIdentifier::ToString(part);
        }
        return out;
    }
    return duckdb::SQLIdentifier::ToString(std::string(text));
}

/// Write a file's path so DuckDB's `FROM '...'`, which takes a table of
/// that name first, reads the file: `./` put before its last part, which
/// names the same file and no table, as often as a table has the name.
/// @param con The connection.
/// @param text The path.
/// @return It, or the same path that names no table.
std::string unshadowed(duckdb::Connection &con, std::string_view text) {
    std::string path(text);
    while (names_table(con, path)) {
        const auto separator = path.find_last_of("/\\");
        if (separator == std::string::npos) {
            path.insert(0, "./");
        } else {
            path.insert(separator + 1, std::string(".") + path.at(separator));
        }
    }
    return path;
}

} // namespace

std::string from_sql(duckdb::Connection &con, Named kind, std::string_view text) {
    if (kind == Named::table && text.find('.') != std::string_view::npos) {
        const std::string whole(text);
        const auto parts = detail::split_name(text);
        // A qualified reading wins, as in classify; the whole name only when
        // no table is qualified so.
        bool qualified = false;
        if (parts) {
            for (const auto &candidate : detail::candidates_of(con, *parts)) {
                qualified = qualified || exists_at(con, candidate);
            }
        }
        if (!qualified && called(con, whole)) {
            return duckdb::SQLIdentifier::ToString(whole);
        }
    }
    if (kind == Named::table) {
        return table_sql(text);
    }
    return from_sql(kind, kind == Named::file ? unshadowed(con, text) : std::string(text));
}

} // namespace sq::session
