/// @file
/// The data keys: the content hash, the keys of local files, and the tables
/// of a database file with the memory that notices an edit in place.
#include "core/error.hpp"
#include "session/internal.hpp"
#include "session/session.hpp"

#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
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

using detail::Candidate;
using detail::candidates_of;
using detail::identifier;
using detail::literal;
using detail::run;
using detail::same_name;
using detail::shadowed;
using detail::split_name;

namespace {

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

/// What a column adds to its row's hash beside DuckDB's own.
enum class Hashing : std::uint8_t {
    plain, ///< Nothing: DuckDB's hash tells its values apart.
    sign,  ///< A float: the sign of a zero, which DuckDB's hash drops.
    text,  ///< Its text: DuckDB's hash folds some of its values together.
};

/// The children of a nested type, for `hashing_of`.
/// @param type The type; one that is not nested has none.
/// @return Its children's types, or nothing for a nested layout this walk
/// does not know, whose text is then read instead.
std::optional<std::vector<const duckdb::LogicalType *>>
children_of(const duckdb::LogicalType &type) {
    const auto id = type.id();
    const auto stored = type.InternalType();
    std::vector<const duckdb::LogicalType *> children;
    if (stored == duckdb::PhysicalType::STRUCT) {
        if (id != duckdb::LogicalTypeId::STRUCT && id != duckdb::LogicalTypeId::UNION) {
            return std::nullopt;
        }
        for (const auto &child : duckdb::StructType::GetChildTypes(type)) {
            children.push_back(&child.second);
        }
    } else if (stored == duckdb::PhysicalType::LIST) {
        if (id != duckdb::LogicalTypeId::LIST && id != duckdb::LogicalTypeId::MAP) {
            return std::nullopt;
        }
        children.push_back(&duckdb::ListType::GetChildType(type));
    } else if (stored == duckdb::PhysicalType::ARRAY) {
        children.push_back(&duckdb::ArrayType::GetChildType(type));
    }
    return children;
}

/// Say what a column of this type adds to its row's hash. DuckDB hashes an
/// INTERVAL as the XOR of its three parts' hashes and a 128-bit value
/// (HUGEINT, UHUGEINT, UUID, a DECIMAL past 18 digits) as the XOR of its
/// halves': a permutation of the parts, or two equal halves, gives one hash
/// (duckdb/src/common/types/hash.cpp). Strings, lists, arrays and structs
/// combine their parts in order, so they need nothing of their own. The type
/// is walked by its storage, so a type of the user's own over one of these
/// is seen; with an explicit stack, as every tree (ADR 0098).
/// @param type The column's type.
/// @return What the column adds.
Hashing hashing_of(const duckdb::LogicalType &type) {
    bool floats = false;
    std::vector<const duckdb::LogicalType *> stack{&type};
    while (!stack.empty()) {
        const auto *current = stack.back();
        stack.pop_back();
        const auto stored = current->InternalType();
        if (stored == duckdb::PhysicalType::FLOAT || stored == duckdb::PhysicalType::DOUBLE) {
            floats = true;
        } else if (stored == duckdb::PhysicalType::INT128 ||
                   stored == duckdb::PhysicalType::UINT128 ||
                   stored == duckdb::PhysicalType::INTERVAL) {
            return Hashing::text;
        } else {
            const auto children = children_of(*current);
            if (!children) {
                return Hashing::text;
            }
            stack.insert(stack.end(), children->begin(), children->end());
        }
    }
    if (!floats) {
        return Hashing::plain;
    }
    return type.IsNested() ? Hashing::text : Hashing::sign;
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
    // The columns are renamed by position, so a source with two columns of one
    // name still has names to refer to. DuckDB's `hash` folds some different
    // values into one (see `hashing_of`): a float column adds the sign of its
    // zero to the row's hash, and a column holding a value whose hash is
    // symmetric, or a nested column holding floats, adds its text. Every NaN
    // stays one value, as in DuckDB's own comparisons.
    std::string aliases;
    std::string extras;
    for (std::size_t i = 0; i < names.size(); ++i) {
        const auto column = "c" + std::to_string(i);
        if (i != 0) {
            aliases += ", ";
        }
        aliases += column;
        switch (hashing_of(types.at(i))) {
        case Hashing::sign:
            extras += std::format(", (t.{0} = 0 AND signbit(t.{0}))", column);
            break;
        case Hashing::text:
            extras += std::format(", CAST(t.{} AS VARCHAR)", column);
            break;
        case Hashing::plain:
            break;
        }
    }
    const auto hashed = run(con,
                            std::format("SELECT count(*), coalesce(bit_xor(hash(t, rn{})), 0) FROM "
                                        "(SELECT *, row_number() OVER () AS rn FROM ({}) AS s({})) "
                                        "AS t",
                                        extras, source, aliases),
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
    sql += "d.database_name WHERE " + same_name("t.database_name", d) + " AND ";
    sql += same_name("t.schema_name", s) + " AND " + same_name("t.table_name", t);
    sql += " AND NOT t.temporary";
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
