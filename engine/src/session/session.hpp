/// @file
/// sqlearn's DuckDB session in C++ (the old `_session.py`, `_memory.py`):
/// what reads and sets a connection. This file holds the memory sizes and
/// the memory limit, the estimate of a fetch, the data keys and the string rule; the rest of
/// the session joins it.
#pragma once

#include "session/facts.hpp"

#include <chrono>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

// IWYU pragma: begin_keep
namespace duckdb {
class ClientContext;
class Connection;
} // namespace duckdb
// IWYU pragma: end_keep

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

/// What the estimate read of a query: the size of a fetch and the rows it
/// counted on the way.
struct Size {
    /// The bytes the fetch takes at its peak.
    std::uint64_t bytes = 0;
    /// The rows the query gives, the hint `feed::take` makes room from; 0
    /// when no column was asked, as then nothing is read.
    std::uint64_t rows = 0;
};

/// Estimate the bytes a fetch takes at its peak, by the rules of
/// `memory::estimate`: one aggregate query over `from_sql` reads the row count
/// and, for each column held as text (a list, array, struct, map, union,
/// varchar, blob, bit, bignum or variant), the average length of its text, so
/// a fetch of numbers alone needs only `count(*)`. Names are matched to the
/// query's columns ignoring case, as DuckDB does.
/// @param con The connection `from_sql` is computed in.
/// @param from_sql A query, as `relation.sql_query()` gives one.
/// @param features The columns that will be fetched as the model's features.
/// @param aside The columns set aside beside them, such as the target.
/// @param feed The form fetched into. For `"numpy"` and `"stream"` a feature
///        held as a number is one 8-byte value, as the matrix holds it
///        (`feed::take`); everything else, and every column set aside, is
///        counted twice with a mask byte, an ENUM among them as the text it
///        becomes (`feed::take` sets it aside as VARCHAR), and the rows'
///        numbers kept beside them are 8 bytes a row more. For the other
///        forms the columns set aside count as features.
/// @return The estimate and the rows; 0 bytes for no columns.
/// @throws core::UserError When a column is not in the query, its name fits
///         more than one there, or DuckDB refuses the query.
/// @throws core::Error When DuckDB fails with an internal error.
/// @throws duckdb::InterruptException When the connection is interrupted.
[[nodiscard]] Size estimate(duckdb::Connection &con, std::string_view from_sql,
                            std::span<const std::string> features,
                            std::span<const std::string> aside, std::string_view feed);

/// Refuse a fetch that would not fit in memory.
/// @param con The connection `from_sql` is computed in.
/// @param from_sql A query, as `relation.sql_query()` gives one.
/// @param features The columns that will be fetched as features.
/// @param aside The columns set aside beside them.
/// @param feed The form fetched into.
/// @param budget The memory budget, in bytes.
/// @param user_connection Whether the user passed `con`.
/// @return What the estimate read, so the data is counted once.
/// @throws core::UserError When the estimate is over the allowance (the budget
///         less `con`'s share, `memory::allowance`), or `estimate` refuses.
Size check(duckdb::Connection &con, std::string_view from_sql,
           std::span<const std::string> features, std::span<const std::string> aside,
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

/// Count the content hashes computed in this process.
/// @return The number of `content_key` calls that ran their hashing query, an
///         atomic count never reset; a test takes two readings and compares.
[[nodiscard]] std::uint64_t full_reads() noexcept;

/// Count the hashes of a file's bytes made in this process.
/// @return The number of files whose bytes `file_key` hashed (one a file a
///         read), an atomic count never reset; a test takes two readings.
[[nodiscard]] std::uint64_t byte_reads() noexcept;

/// Count the Parquet footers read in this process.
/// @return The number of footers `file_key` read (one query a file), an
///         atomic count never reset; a test takes two readings.
[[nodiscard]] std::uint64_t footer_reads() noexcept;

/// A Parquet file's footer as a key holds it, never its text, which grows
/// with the row groups and columns (megabytes for a large file).
struct Footer {
    /// Its row count, the row groups' sum.
    std::int64_t rows;
    /// The lowercase hex SHA-256 of the footer's text: each row group's rows
    /// and bytes and, per column, offset, path, minimum, maximum and null
    /// count, every part length-prefixed (a NULL is its own mark), so equal
    /// footers alone give equal digests.
    std::string digest;
    auto operator<=>(const Footer &) const = default;
};

/// What one local file is known by (spec 4.3, B1): every fact its file
/// system keeps, and the hash of its bytes when its facts alone may not
/// follow its data.
struct FileStat {
    /// The file's facts: real path, size, times, identity and device.
    FileFacts facts;
    /// The lowercase hex SHA-256 of its bytes, or nothing when the facts
    /// alone key it.
    std::optional<std::string> bytes;
    /// A Parquet file's footer, read from the file's end alone, as its row
    /// count and digest; nothing for a file DuckDB does not read as Parquet.
    /// It is read when the key is computed, and recalled with the key.
    std::optional<Footer> footer;
};

/// How close to the moment sqlearn looks a file's modification or change
/// time makes it too fresh to be known by its facts alone (spec 4.3): a
/// rewrite within one clock tick can leave every fact the same (Windows'
/// ticks, the trial's T13). DuckDB's own margin for its file cache.
inline constexpr std::chrono::seconds kFreshMargin{10};

/// Key the files a path or glob names by their facts, and by their bytes'
/// hash too when too fresh (spec 4.3). Each match's facts are read before
/// any byte. A match whose modification or change time is within
/// `kFreshMargin` (the tests' `set_fresh_margin`) of `now`, or after it, is
/// hashed, its facts read again
/// after: equal, it is remembered fresh (the memory of files, `file_signs`);
/// different, the key is given and nothing remembered. A match remembered
/// fresh under equal facts, no longer fresh, is hashed once more: the same
/// bytes and facts are remembered as no longer fresh, and from then on its
/// key, bytes' hash included, comes from the memory with no read. Any other
/// match is keyed by its facts alone, with no byte read: a Parquet file's
/// footer is read, and the match remembered (its facts read again after the
/// footer, and equal), so a later read recalls it with no read at all;
/// unless the glob has more matches than the memory holds, when none of its
/// matches not fresh is remembered and each read reads their footers again.
/// A match gone since the glob, or whose facts or bytes cannot be read,
/// keys the whole input by its content.
/// @param con The connection whose `glob` finds them.
/// @param pattern A path or glob.
/// @param now The moment sqlearn looks: the clock, or a moment a test
///        gives.
/// @return Each match, sorted by the path DuckDB gave; empty when the facts or
///         the bytes of a regular file it matches cannot be read (a name the
///         system refuses, no permission), so the caller keys the whole input
///         by its content.
/// @throws core::UserError When nothing matches; a folder, FIFO, device or
///         socket matches nothing.
[[nodiscard]] std::vector<FileStat>
file_key(duckdb::Connection &con, std::string_view pattern,
         std::chrono::sys_time<std::chrono::nanoseconds> now = std::chrono::system_clock::now());

/// Refuse a path or glob that matches no file, reading no file: what
/// `file_key` refuses, without the facts.
/// @param con The connection.
/// @param pattern The path or glob.
/// @throws core::UserError When nothing matches; a folder, FIFO, device or
///         socket matches nothing.
void check_files(duckdb::Connection &con, std::string_view pattern);

/// Key one local file a query reads through DuckDB's file readers (spec 4.5,
/// E1): as `file_key` keys one match, its path never expanded as a glob, but a
/// file too fresh now gives nothing, not its bytes' hash, so the query is in
/// doubt and hashed whole. A file not fresh is known by its facts, its bytes'
/// hash when it was learned fresh, and a Parquet file's footer; each is
/// recalled from the memory of files with no read when its facts did not move.
/// @param con The connection, which reads a Parquet footer.
/// @param file The file, as DuckDB's file list names it.
/// @param remember_old Whether a file not fresh, keyed by its facts, is
///        remembered: false for a list of more files than the memory of files
///        holds, which would only push every entry out on every read (as
///        `file_key` does for such a glob).
/// @param now The moment sqlearn looks.
/// @return Its key; `std::nullopt` when it is too fresh.
/// @throws core::UserError When its facts, bytes or footer cannot be read, or
///         it is no regular file.
[[nodiscard]] std::optional<FileStat>
file_stat(duckdb::Connection &con, const std::filesystem::path &file, bool remember_old,
          std::chrono::sys_time<std::chrono::nanoseconds> now = std::chrono::system_clock::now());

/// The tests' seam: set the margin of the "too fresh" rule (0 makes no file
/// written in the past fresh, so the facts alone decide); `kFreshMargin`
/// puts it back. Process-wide.
/// @param margin The margin.
void set_fresh_margin(std::chrono::nanoseconds margin) noexcept;

/// The tests' seam: run after a file's bytes are hashed, before its facts
/// are read again, on this thread; an empty function clears it.
/// @param hook What to run.
void set_after_bytes_hook(std::function<void()> hook);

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

/// What a string names.
enum class Named : std::uint8_t {
    /// A table or view of the connection.
    table,
    /// A local file or a glob.
    file,
    /// A file at a URL (`s3://`, `https://`, ...), which is never read here.
    remote_file
};

/// Say what a string names: a table if one exists, else what DuckDB reads
/// with `FROM '<text>'` (spec 4.2).
/// @param con The connection.
/// @param text The string.
/// @param is_path Whether it came as a `pathlib.Path`, which is a file even
///        when a table has its name.
/// @return `table` when a table or view of that name exists on `con` (a
///         qualified name resolved as `file_table` does, a temporary table
///         included); else `remote_file` when the text has a scheme
///         (`<scheme>://`) of two letters or more other than `file://` (one
///         letter is a Windows drive, `C://x`); else `file`. Names are
///         compared as DuckDB's binder compares them, without the case of
///         ASCII letters alone.
/// @throws core::UserError When DuckDB refuses the lookup.
[[nodiscard]] Named classify(duckdb::Connection &con, std::string_view text, bool is_path);

/// Write what follows `FROM` to read a file a string names.
/// @param kind What `classify` answered: `file` or `remote_file`. A table
///        goes through the form with a connection, which alone can tell
///        `main.t` from a table named `main.t`.
/// @param text The string.
/// @return The string literal DuckDB reads, quotes doubled.
/// @throws core::PreconditionError When `kind` is `table`, sqlearn's bug.
[[nodiscard]] std::string from_sql(Named kind, std::string_view text);

/// Write what follows `FROM` to read what a string names. For a table, a
/// table named exactly `text` on `con` (a temporary one included) is quoted
/// whole, as `classify` took it; any other name is read as qualified, each
/// dot-separated part quoted by DuckDB's `KeywordHelper` rules (so `main.t`
/// and `it's` reach DuckDB unchanged). For a local file, as the form without
/// a connection, the path written so no table of its name is read instead
/// (`./` put before its last part, which names the same file).
/// @param con The connection `classify` ran on.
/// @param kind What `classify` answered.
/// @param text The string.
/// @return What follows `FROM`.
/// @throws core::UserError When DuckDB refuses the lookup.
[[nodiscard]] std::string from_sql(duckdb::Connection &con, Named kind, std::string_view text);

/// What a string names, read and keyed (spec 4.3). Exactly one key is set:
/// `content` for a table or view, for a remote file and for a local file or
/// glob a regular file of which has no facts, else `files` for a local file
/// or glob.
struct NamedData {
    /// A query reading it.
    std::string from;
    /// A local file's or glob's matches.
    std::vector<FileStat> files;
    /// A base table of a database file, which is also keyed by `content`.
    std::optional<FileTable> table;
    /// The content's key, for anything hashed.
    std::optional<ContentKey> content;
    /// The changed-in-place warning, when one is due.
    std::optional<std::string> warning;
};

/// Check what a string names and write the query reading it, keying
/// nothing: a table or view, a base table of a database file (its changed-in-
/// place warning when `learning`, from its row count, columns and storage),
/// a remote file, or a local file or glob that matches a file DuckDB reads.
/// `key_named` checks so first, then keys.
/// @param con The connection `classify` ran on.
/// @param kind What `classify` answered.
/// @param text The string.
/// @param is_path Whether it came as a path, for the message when nothing
///        matches.
/// @param learning Whether the read is for learning, which a table of a
///        database file edited in place warns of.
/// @return `from`, and `table` and `warning` when they apply; no key.
/// @throws core::UserError When it names nothing, or DuckDB cannot read it.
[[nodiscard]] NamedData check_named(duckdb::Connection &con, Named kind, std::string_view text,
                                    bool is_path, bool learning);

/// Read and key what a string names: a local file or glob by each match's
/// facts (`file_key`), or by the content hash when a match has none; any
/// table or view, a table of a database file included (with `notice_edit`'s
/// warning when `learning`), and a remote file, by the content hash.
/// @param con The connection `classify` ran on.
/// @param kind What `classify` answered.
/// @param text The string.
/// @param is_path Whether it came as a path, for the message when nothing
///        matches.
/// @param learning Whether the read is for learning.
/// @return What it names, keyed.
/// @throws core::UserError When it names nothing, or DuckDB cannot read it.
[[nodiscard]] NamedData key_named(duckdb::Connection &con, Named kind, std::string_view text,
                                  bool is_path, bool learning);

/// Key a DuckDB relation's query by its sign when nothing it reads changed
/// since its last key (spec 4.5, E1): filed as a view is, by its text, the
/// connection's settings and variables and its temporary database; its sign
/// counts every attached database, the settings and variables, and each local
/// file a DuckDB file reader reads, by its facts. The sign is read first; an
/// equal sign gives the remembered key with no read; else the query is hashed
/// (`content_key`), and the key remembered when the settings, variables and
/// files read again after the hash are those of the sign.
/// @param con The connection the relation is read on: its text is bound there
///        again on every read, so a name means what it means now.
/// @param sql The relation's query.
/// @return The key; `std::nullopt` in doubt (a transaction left open, a query
///         that does not bind, anything outside the allowed list, a frame, a
///         remote file, a file too fresh), when nothing was read, for the
///         caller to hash the relation as before.
/// @throws core::UserError When DuckDB refuses the hash.
[[nodiscard]] std::optional<ContentKey> key_relation(duckdb::Connection &con, std::string_view sql);

} // namespace sq::session
