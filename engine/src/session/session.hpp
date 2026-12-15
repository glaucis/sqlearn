/// @file
/// sqlearn's DuckDB session in C++ (the old `_session.py`, `_memory.py`):
/// what reads and sets a connection. This file holds the memory sizes and
/// the memory limit, the estimate of a fetch and the data keys; the rest of
/// the session joins it.
#pragma once

#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace duckdb {
class ClientContext;
class Connection;
} // namespace duckdb

namespace sq::session {

/// Read a memory size as DuckDB reads one.
/// @param text A number and a unit, as DuckDB's `memory_limit` takes them:
///        `"8GB"`, `"61.0 MiB"`; KB, MB, GB and TB are powers of 1000, KiB,
///        MiB, GiB and TiB powers of 1024.
/// @return The size in bytes, over 0.
/// @throws core::UserError When DuckDB's parser refuses `text`, or reads it
///         as 0, a negative size or no limit.
[[nodiscard]] std::uint64_t parse_size(std::string_view text);

/// Read a connection's `memory_limit`.
/// @param context The connection's context.
/// @return The limit in bytes, exactly as DuckDB holds it; `memory::unlimited`
///         when it has none.
[[nodiscard]] std::uint64_t memory_limit(duckdb::ClientContext &context);

/// Set a connection's `memory_limit`.
/// @param con The connection.
/// @param bytes The limit, over 0.
/// @throws core::PreconditionError When `bytes` is 0.
/// @throws core::UserError When DuckDB refuses the limit.
void set_memory_limit(duckdb::Connection &con, std::uint64_t bytes);

/// Estimate the bytes a fetch of `columns` of a query takes at its peak, by
/// the rules of `memory::estimate`: one aggregate query over `from_sql` reads
/// the row count and, for each column held as text (a list, array, struct,
/// map, union, varchar, blob, bit, bignum or variant), the average length of
/// its text, so a fetch of numbers alone needs only `count(*)`.
/// @param con The connection `from_sql` is computed in.
/// @param from_sql A query, as `relation.sql_query()` gives one.
/// @param columns The columns that will be fetched.
/// @param feed The form fetched into; a mask is counted only for `"numpy"`
///        and `"stream"`.
/// @return The estimate in bytes; 0 for no columns.
/// @throws core::UserError When a column is not in the query, or DuckDB
///         refuses the query.
[[nodiscard]] std::uint64_t estimate(duckdb::Connection &con, std::string_view from_sql,
                                     std::span<const std::string> columns, std::string_view feed);

/// Refuse a fetch that would not fit in memory.
/// @param con The connection `from_sql` is computed in.
/// @param from_sql A query, as `relation.sql_query()` gives one.
/// @param columns The columns that will be fetched.
/// @param feed The form fetched into.
/// @param budget The memory budget, in bytes.
/// @param user_connection Whether the user passed `con`.
/// @throws core::UserError When the estimate is over the allowance (the budget
///         less `con`'s share, `memory::allowance`), or `estimate` refuses.
void check(duckdb::Connection &con, std::string_view from_sql, std::span<const std::string> columns,
           std::string_view feed, std::uint64_t budget, bool user_connection);

/// A query's columns: names and DuckDB's type text, in order.
using Schema = std::vector<std::pair<std::string, std::string>>;

/// The key of data that is hashed: what a copy, a frame or a relation is known
/// by (spec 4.3).
struct ContentKey {
    /// The number of rows.
    std::int64_t rows;
    /// The XOR of DuckDB's hash of each row with its row number: a changed
    /// value or a moved row changes it.
    std::uint64_t hash;
    /// The columns, since the row hash does not cover their names.
    Schema schema;
};

/// Hash a query's rows.
/// @param con The connection `from_sql` is computed in.
/// @param from_sql A query, as `relation.sql_query()` gives one.
/// @return The row count, the content hash and the schema.
/// @throws core::UserError When DuckDB refuses the query.
[[nodiscard]] ContentKey content_key(duckdb::Connection &con, std::string_view from_sql);

/// What one local file is known by.
struct FileStat {
    /// The file's real path (links resolved).
    std::string path;
    /// Its size in bytes.
    std::uint64_t size;
    /// Its modification time, in nanoseconds since the Unix epoch.
    std::int64_t mtime_ns;
};

/// Key the files a path or glob names.
/// @param con The connection whose `glob` finds them.
/// @param pattern A path or glob.
/// @return Each match, sorted by the path DuckDB gave.
/// @throws core::UserError When nothing matches.
[[nodiscard]] std::vector<FileStat> file_key(duckdb::Connection &con, std::string_view pattern);

/// A table's storage, read from metadata: no row is scanned.
struct Storage {
    /// The sorted distinct ids of the blocks written to the file.
    std::vector<std::int64_t> blocks;
    /// The row groups edited since the last checkpoint.
    std::vector<std::int64_t> edited_groups;
    /// The segments not yet written to the file.
    std::int64_t unwritten;

    /// Compare two storages.
    /// @return True when blocks, edited groups and unwritten segments all equal.
    friend bool operator==(const Storage &, const Storage &) = default;
};

/// A base table of a database file.
struct FileTable {
    /// The database file's real path.
    std::string file;
    /// `schema.table`, for the key.
    std::string qualified;
    /// `"database"."schema"."table"`, quoted, for SQL.
    std::string sql_name;
};

/// Find the database file and names of a base table.
/// @param con The connection.
/// @param name `table`, `schema.table`, `database.table` or
///        `database.schema.table`, unquoted.
/// @return The table; none for a view, a temporary table (which shadows a
///         one-part name) or a table of an in-memory database.
[[nodiscard]] std::optional<FileTable> file_table(duckdb::Connection &con, std::string_view name);

/// Read a table's storage.
/// @param con The connection.
/// @param sql_name The table's `FileTable::sql_name`.
/// @return Its blocks, edited row groups and unwritten segments.
/// @throws core::UserError When DuckDB refuses the query.
[[nodiscard]] Storage storage(duckdb::Connection &con, std::string_view sql_name);

/// Say whether a table learned from changed in place since sqlearn last did,
/// and remember what was read, in a process-wide memory kept under a lock.
/// No warning when the rows or columns changed too (the key differed anyway),
/// nor when the last read held data not yet written and this one holds none
/// (a checkpoint wrote it).
/// @param table The table.
/// @param rows Its row count.
/// @param schema Its columns.
/// @param storage Its storage now.
/// @return The warning's text, with its `Fix:` line, when one is due.
[[nodiscard]] std::optional<std::string> notice_edit(const FileTable &table, std::int64_t rows,
                                                     const Schema &schema, const Storage &storage);

} // namespace sq::session
