/// @file
/// The data keys: the content hash, the keys of local files, and the tables
/// of a database file with the memory that notices an edit in place.
#include "core/error.hpp"
#include "session/session.hpp"

#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"

#include <chrono>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <format>
#include <map>
#include <mutex>
// std::default_delete, the deleter of a query result: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <system_error>
#include <tuple>
#include <utility>
#include <vector>
#include <version> // IWYU pragma: keep

namespace sq::session {

namespace {

/// Run a query, or refuse it.
/// @param con The connection.
/// @param sql The query.
/// @param what What the query reads, for the message.
/// @return Its result.
/// @throws core::UserError When DuckDB refuses it.
duckdb::unique_ptr<duckdb::QueryResult> run(duckdb::Connection &con, const std::string &sql,
                                            const std::string &what) {
    auto result = con.Query(sql);
    if (result->HasError()) {
        throw core::UserError(std::format("DuckDB refused the query that reads {}.", what),
                              result->GetError(), "Fix the query the data comes from.");
    }
    return result;
}

/// Quote text as a string literal.
/// @param text Any text.
/// @return It in single quotes, each quote inside doubled.
std::string literal(std::string_view text) {
    return duckdb::SQLString::ToString(std::string(text));
}

/// Quote a name as a DuckDB identifier, always.
/// @param name Any text.
/// @return It in double quotes, each quote inside doubled.
std::string identifier(const std::string &name) {
    return duckdb::SQLQuotedIdentifier::ToString(name);
}

/// The sort of the memory of the last reads: a database file and a table.
using Place = std::pair<std::string, std::string>;
/// What a table had when it was last read.
using Seen = std::tuple<std::int64_t, Schema, Storage>;

/// The last read of each table, for `notice_edit`.
struct Memory {
    std::mutex lock;
    std::map<Place, Seen> last;
};

/// @return The process-wide memory of the last reads.
Memory &memory() {
    static Memory instance;
    return instance;
}

/// Say whether a storage holds edits or data not yet written.
/// @param s The storage.
/// @return True when a row group is edited or a segment unwritten.
bool pending(const Storage &s) {
    return !s.edited_groups.empty() || s.unwritten != 0;
}

/// Convert a file's time to nanoseconds since the Unix epoch.
/// @param time The file system's time.
/// @return The nanoseconds, as `st_mtime_ns`.
std::int64_t nanoseconds(std::filesystem::file_time_type time) {
#if defined(_LIBCPP_VERSION)
    // libc++ has no clock_cast, and its file clock counts from the Unix epoch.
    const auto system = std::chrono::file_clock::to_sys(time);
#else
    const auto system = std::chrono::clock_cast<std::chrono::system_clock>(time);
#endif
    return std::chrono::duration_cast<std::chrono::nanoseconds>(system.time_since_epoch()).count();
}

} // namespace

ContentKey content_key(duckdb::Connection &con, std::string_view from_sql) {
    const std::string source(from_sql);
    ContentKey key{0, 0, {}};
    const auto described = run(con, "SELECT * FROM (" + source + ") AS t LIMIT 0", "the data");
    const auto &names = described->GetNames();
    const auto &types = described->GetTypes();
    for (std::size_t i = 0; i < names.size(); ++i) {
        key.schema.emplace_back(names.at(i).GetIdentifierName(), types.at(i).ToString());
    }
    const auto hashed =
        run(con,
            "SELECT count(*), coalesce(bit_xor(hash(t, rn)), 0) FROM (SELECT *, row_number() "
            "OVER () AS rn FROM (" +
                source + ")) AS t",
            "the data");
    // One row, as an aggregate without a group by gives.
    const auto chunk = hashed->Fetch();
    key.rows = chunk->GetValue(0, 0).GetValue<std::int64_t>();
    key.hash = chunk->GetValue(1, 0).GetValue<std::uint64_t>();
    return key;
}

std::vector<FileStat> file_key(duckdb::Connection &con, std::string_view pattern) {
    const auto found =
        run(con, "SELECT file FROM glob(" + literal(pattern) + ") ORDER BY file", "the files");
    std::vector<FileStat> stats;
    while (const auto chunk = found->Fetch()) {
        for (std::size_t row = 0; row < chunk->size(); ++row) {
            const std::filesystem::path match(chunk->GetValue(0, row).ToString());
            std::error_code ec;
            auto real = std::filesystem::canonical(match, ec);
            if (ec) {
                real = match;
            }
            const auto size = std::filesystem::file_size(real, ec);
            if (ec) {
                continue; // gone since the glob: it matches nothing now
            }
            const auto time = std::filesystem::last_write_time(real, ec);
            if (ec) {
                continue;
            }
            stats.push_back({real.string(), size, nanoseconds(time)});
        }
    }
    if (stats.empty()) {
        throw core::UserError(std::format("No file matches '{}'.", pattern),
                              "The path or glob names no file that exists.",
                              "Check the path or glob; it must point at existing .parquet, .csv "
                              "or .json files.");
    }
    return stats;
}

namespace {

/// A (database, schema, table) to look for.
using Candidate = std::tuple<std::string, std::string, std::string>;

/// Split a name at its dots.
/// @param name `table`, `schema.table` or the like.
/// @return Its parts, or none when it has more than three or an empty one.
std::optional<std::vector<std::string>> split_name(std::string_view name) {
    std::vector<std::string> parts;
    std::size_t start = 0;
    while (true) {
        const auto dot = name.find('.', start);
        const auto length = dot == std::string_view::npos ? dot : dot - start;
        parts.emplace_back(name.substr(start, length));
        if (parts.back().empty()) {
            return std::nullopt;
        }
        if (dot == std::string_view::npos) {
            break;
        }
        start = dot + 1;
    }
    if (parts.size() > 3) {
        return std::nullopt;
    }
    return parts;
}

/// List the places a name may mean, in the order they are tried.
/// @param con The connection, for its current database and schema.
/// @param parts The name's one to three parts.
/// @return The candidates.
std::vector<Candidate> candidates_of(duckdb::Connection &con,
                                     const std::vector<std::string> &parts) {
    if (parts.size() == 3) {
        return {{parts.at(0), parts.at(1), parts.at(2)}};
    }
    const auto current = run(con, "SELECT current_database(), current_schema()", "the database");
    const auto here = current->Fetch();
    const std::string database = here->GetValue(0, 0).ToString();
    if (parts.size() == 2) {
        return {{database, parts.at(0), parts.at(1)}, {parts.at(0), "main", parts.at(1)}};
    }
    return {{database, here->GetValue(1, 0).ToString(), parts.at(0)}};
}

/// Say whether a temporary table has this name.
/// @param con The connection.
/// @param table The table's name.
/// @return True when one exists, which shadows a database's.
bool shadowed(duckdb::Connection &con, const std::string &table) {
    const auto shadow = run(con,
                            "SELECT count(*) FROM duckdb_tables() WHERE temporary AND "
                            "lower(table_name) = lower(" +
                                literal(table) + ")",
                            "the tables");
    return shadow->Fetch()->GetValue(0, 0).GetValue<std::int64_t>() != 0;
}

/// The outcome of looking in one place.
enum class Lookup : std::uint8_t { absent, in_memory, found };

/// Look for a base table in one place.
/// @param con The connection.
/// @param where The place.
/// @param table Set when found.
/// @return Whether it is absent, in an in-memory database or found.
Lookup look_in(duckdb::Connection &con, const Candidate &where, FileTable &table) {
    const auto &[d, s, t] = where;
    std::string sql = "SELECT d.path, t.database_name, t.schema_name, t.table_name FROM ";
    sql += "duckdb_tables() AS t JOIN duckdb_databases() AS d ON t.database_name = ";
    sql += "d.database_name WHERE lower(t.database_name) = lower(" + literal(d) + ") AND ";
    sql += "lower(t.schema_name) = lower(" + literal(s) + ") AND lower(t.table_name) = lower(";
    sql += literal(t) + ") AND NOT t.temporary";
    const auto found = run(con, sql, "the tables");
    const auto chunk = found->Fetch();
    if (!chunk || chunk->size() == 0) {
        return Lookup::absent;
    }
    const auto path = chunk->GetValue(0, 0);
    if (path.IsNull()) {
        return Lookup::in_memory;
    }
    const std::string schema_name = chunk->GetValue(2, 0).ToString();
    const std::string table_name = chunk->GetValue(3, 0).ToString();
    std::error_code ec;
    auto real = std::filesystem::canonical(path.ToString(), ec);
    if (ec) {
        real = path.ToString();
    }
    table.file = real.string();
    table.qualified = schema_name + "." + table_name;
    table.sql_name = identifier(chunk->GetValue(1, 0).ToString());
    table.sql_name += "." + identifier(schema_name);
    table.sql_name += "." + identifier(table_name);
    return Lookup::found;
}

} // namespace

std::optional<FileTable> file_table(duckdb::Connection &con, std::string_view name) {
    const auto parts = split_name(name);
    if (!parts) {
        return std::nullopt;
    }
    if (parts->size() == 1 && shadowed(con, parts->at(0))) {
        return std::nullopt; // a temporary table shadows the database's
    }
    FileTable table;
    for (const auto &candidate : candidates_of(con, *parts)) {
        switch (look_in(con, candidate, table)) {
        case Lookup::found:
            return table;
        case Lookup::in_memory:
            return std::nullopt;
        case Lookup::absent:
            break;
        }
    }
    return std::nullopt;
}

Storage storage(duckdb::Connection &con, std::string_view sql_name) {
    const auto result =
        run(con,
            "SELECT coalesce(list(DISTINCT block_id ORDER BY block_id) FILTER (WHERE persistent), "
            "[]::BIGINT[]), coalesce(list(DISTINCT row_group_id ORDER BY row_group_id) FILTER "
            "(WHERE has_updates), []::BIGINT[]), count(*) FILTER (WHERE NOT persistent) FROM "
            "pragma_storage_info(" +
                literal(sql_name) + ")",
            "the table's storage");
    const auto chunk = result->Fetch();
    Storage out{{}, {}, 0};
    for (const auto &child : duckdb::ListValue::GetChildren(chunk->GetValue(0, 0))) {
        out.blocks.push_back(child.GetValue<std::int64_t>());
    }
    for (const auto &child : duckdb::ListValue::GetChildren(chunk->GetValue(1, 0))) {
        out.edited_groups.push_back(child.GetValue<std::int64_t>());
    }
    out.unwritten = chunk->GetValue(2, 0).GetValue<std::int64_t>();
    return out;
}

std::optional<std::string> notice_edit(const FileTable &table, std::int64_t rows,
                                       const Schema &schema, const Storage &storage) {
    auto &mem = memory();
    std::optional<Seen> before;
    {
        const std::scoped_lock guard(mem.lock);
        const Place place{table.file, table.qualified};
        if (const auto it = mem.last.find(place); it != mem.last.end()) {
            before = it->second;
        }
        mem.last.insert_or_assign(place, Seen{rows, schema, storage});
    }
    if (!before || std::get<0>(*before) != rows || std::get<1>(*before) != schema ||
        std::get<2>(*before) == storage) {
        return std::nullopt;
    }
    if (pending(std::get<2>(*before)) && !pending(storage)) {
        return std::nullopt;
    }
    return std::format(
        "the table {} in {} changed since sqlearn last learned from it; what was learned or "
        "prepared from it before is not reused. Why: its storage differs from what was read "
        "then, so its values may differ though its rows and columns do not. Fix: nothing to do; "
        "to have every edit seen, run CHECKPOINT after editing the table.",
        table.qualified, std::filesystem::path(table.file).filename().string());
}

} // namespace sq::session
