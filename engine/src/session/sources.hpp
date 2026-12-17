/// @file
/// What a query reads, and its sign (#115, spec 4.2): the tables and databases
/// DuckDB's binder resolves a query to, and the write count of each, so a read
/// whose sources nobody wrote to since its last key is keyed without reading
/// its data. Anything sqlearn cannot name is a doubt, and a doubt is hashed.
#pragma once

#include "session/signs.hpp"
#include "session/writes.hpp"

// std::strong_ordering, the result of the defaulted <=>: include-what-you-use
// takes it from another header.
#include <chrono>
#include <compare> // IWYU pragma: keep
#include <cstdint>
#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

// IWYU pragma: begin_keep
namespace duckdb {
class ClientContext;
} // namespace duckdb
// IWYU pragma: end_keep

namespace sq::session {

/// A table a query reads, as the binder resolved it.
struct TableRef {
    /// Its database.
    DatabaseId db{};
    /// Its schema's name.
    std::string schema;
    /// Its name.
    std::string table;
    auto operator<=>(const TableRef &) const = default;
};

/// What a query names when it is exactly `SELECT * FROM <name>`.
enum class Kind : std::uint8_t {
    /// Any other query, or a name that is neither a table nor a view (a
    /// replacement scan, a frame): its sign is never filed.
    query,
    /// A table: filed by its identity, hashed by its qualified name.
    table,
    /// A view: filed by the query's text, the view's identity and the
    /// connection's settings and variables (ruling 4).
    view,
};

/// What a query reads, from its bound plan (never the optimized one, which
/// folds `now()` into a constant: the trial's T8).
struct Resolved {
    /// Each DuckDB table a plan node reads, in the order the walk met them.
    std::vector<TableRef> tables;
    /// Each database the binder records the query reading
    /// (`StatementProperties::read_databases`): the tables', the views' and
    /// the macros' on the way.
    std::vector<DatabaseId> read_databases;
    /// Each node, expression or function outside the allowed list
    /// (`kAllowed` in sources.cpp), by name; any one makes the query's sign
    /// untrusted.
    std::vector<std::string> doubts;
    /// What the query names, as the binder resolves its one name.
    Kind kind = Kind::query;
    /// The table or view named, when `kind` is not `query`.
    TableRef named;
    /// Whether the plan is a bare scan of one table: a projection of column
    /// references over a table scan, nothing else, of a table whose catalog
    /// entry holds no generated column; false when the entry cannot be read.
    bool bare = false;
    /// The name of its database now, when `kind` is not `query`: a table is
    /// hashed by `qualified_sql`, and checked still attached under it after.
    std::string named_catalog;
};

/// Resolve what a query reads, binding it in a transaction of its own (no
/// row is read). A query DuckDB refuses to bind is a doubt, not an error: the
/// read that follows names the refusal.
/// @param context The connection the query runs on.
/// @param sql One `SELECT` statement.
/// @return Its tables, databases and doubts.
[[nodiscard]] Resolved resolve(duckdb::ClientContext &context, std::string_view sql);

/// The sign of what a query reads, read now, sorted: `"db:<instance>:<oid>:<count>"`
/// for a table's own database alone when its plan is a bare scan, or for
/// every database attached to the connection for any other query, a table
/// with a generated column among them (rulings 9, narrowed, and 7),
/// `"settings-generation:<n>"` (ruling 8), `"settings-version:<n>"`
/// (DuckDB's own, ruling 12), `source_of` of each table, and
/// `"setting:<name>=<value>"` for each of the connection's settings, and
/// `variable_part` of each of its variables (`getvariable` is folded into a
/// constant at bind, T8; a table's generated column may read one). Read before the
/// data, so a write in between costs a needless hash later, never a stale
/// answer.
/// @param context The connection the query runs on.
/// @param resolved What `resolve` gave for it.
/// @return The sign; `std::nullopt` in doubt (spec 4.2), when nothing may be
///         remembered: any of `resolved.doubts`, a transaction left open on
///         the connection, a database whose catalog is not DuckDB's own, the
///         write count not installed on its instance, a database detached
///         since `resolve`, or, on Windows, a file attached read-only.
[[nodiscard]] std::optional<Sign> sign_of(duckdb::ClientContext &context, const Resolved &resolved);

/// Say whether an attached database's path is remote: a URL scheme other
/// than `file://` (`s3://`, `https://`, ...), or a prefix DuckDB's file
/// system takes as remote. Another program can write there without
/// DuckDB's commit, so such a database is always in doubt.
/// @param path The path it was attached from.
/// @return True when it is not a local file.
[[nodiscard]] bool remote_database_path(std::string_view path);

/// Say whether the connection's settings now are those a sign holds.
/// @param context The connection.
/// @param sign A sign `sign_of` gave on it.
/// @return True when `duckdb_settings()` gives exactly the sign's
///         `"setting:..."` parts and the settings generation and version,
///         read after them, are the sign's; false when any differs or DuckDB refuses the
///         query.
[[nodiscard]] bool settings_unchanged(duckdb::ClientContext &context, const Sign &sign);

/// Say whether the connection's variables now are those a sign holds.
/// @param context The connection.
/// @param sign A sign `sign_of` gave on it.
/// @return True when `duckdb_variables()` gives exactly the sign's
///         `"variable:..."` parts; false when any differs or DuckDB refuses the
///         query.
[[nodiscard]] bool variables_unchanged(duckdb::ClientContext &context, const Sign &sign);

/// A variable as a part of a sign: `"variable:<name>=<value>"`, the name
/// and the type length-prefixed so no two variables give one text (the same
/// text of another type is another constant, another column):
/// `"variable:<length>:<name>=<length>:<type>:<value>"`.
/// @param name Its name.
/// @param type Its type's name.
/// @param value Its value's text.
/// @return The part.
[[nodiscard]] std::string variable_part(std::string_view name, std::string_view type,
                                        std::string_view value);

/// The name a read whose sign counts every database (a view, a table that is
/// not a bare scan) is filed under in the memory of signs: the source's
/// identity, the connection's temporary database (whose count the sign
/// holds), a digest of the sign's settings and variables, so two connections
/// keep two entries (ruling 4), and the query's text; the sign itself holds
/// them whole.
/// @param context The connection.
/// @param sql The query.
/// @param resolved What `resolve` gave for it, `kind` not `query`.
/// @param sign Its sign.
/// @return Its filing.
[[nodiscard]] std::string rebound_source_of(duckdb::ClientContext &context, std::string_view sql,
                                            const Resolved &resolved, const Sign &sign);

/// The query a table is hashed by: `SELECT * FROM "<db>"."<schema>"."<table>"`,
/// its name as it resolved, so the hash reads that table whatever the name
/// the user gave means meanwhile (ruling 9); a generated column's
/// expression is still bound again, which a bare scan's sign alone ignores.
/// @param resolved What `resolve` gave, `kind` a table.
/// @return The query.
[[nodiscard]] std::string qualified_sql(const Resolved &resolved);

/// Say whether the database a table was resolved in is still attached under
/// the name it had: checked after the hash, since `qualified_sql` names it by
/// that name and an `oid` is never given twice.
/// @param context The connection.
/// @param resolved What `resolve` gave, `kind` a table.
/// @return True when it is.
[[nodiscard]] bool still_attached(duckdb::ClientContext &context, const Resolved &resolved);

/// A bare table of a database file as the memory of signs knows it across
/// attachments (spec 4.2, A2): attached again, the file is another database
/// (a new `oid`), so its count says nothing of what happened while it was
/// detached; the file's own facts do.
struct Across {
    /// Its filing: the file's real path, the schema and the table; no
    /// `oid`, no address.
    std::string source;
    /// The table's sign without its attachment's parts (`"db:..."`,
    /// `"table:..."`), with the file's facts, read through the file system
    /// (`"file-facts:<file>:<size>:<modified>"`, or `":missing"`, for the
    /// file and each of its write-ahead logs) and, from the attachment's
    /// block manager, `"checkpoint-iteration:<n>"` and `"db-identifier:<hex>"`.
    Sign sign;
    /// Whether the file or a log was modified within `kTooFresh` of the
    /// moment its facts were read (spec 4.3): a coarse clock may stamp a
    /// later write with the same time, so nothing is remembered then.
    bool fresh = true;
};

/// How recent a modification makes a file "too fresh" (spec 4.3).
inline constexpr std::chrono::seconds kTooFresh{10};

/// A bare table's filing and sign across attachments of its database file,
/// its facts read now, never its data; read after `sign_of`, before the data
/// and again after the hash.
/// @param context The connection.
/// @param resolved What `resolve` gave, `kind` a table and `bare`.
/// @param sign Its sign, from `sign_of`.
/// @return None, the read going by its attachment's count alone, unless the
///         table's database is a local DuckDB file with an absolute path, a
///         single-file storage, still attached, and written by no commit
///         since its attachment (a write in it is not trusted to show in the
///         file's facts yet).
[[nodiscard]] std::optional<Across> across_attachments(duckdb::ClientContext &context,
                                                       const Resolved &resolved, const Sign &sign);

/// For the tests alone: run `hook` on this thread in each read of a table by
/// its sign that hashes, after the sign is read and before the content is
/// hashed (so before the settings are read again); an empty function removes
/// it.
/// @param hook What to run.
void set_before_hash_hook(std::function<void()> hook);

/// For the tests alone: run `hook` on this thread in each read by a sign
/// that hashes, after the hash and before the settings are read again; an
/// empty function removes it.
/// @param hook What to run.
void set_after_hash_hook(std::function<void()> hook);

/// The name a table is filed under in the memory of signs: its database's
/// identity, its schema and its name, never the text the user typed.
/// @param table The table.
/// @return Its filing.
[[nodiscard]] std::string source_of(const TableRef &table);

} // namespace sq::session
