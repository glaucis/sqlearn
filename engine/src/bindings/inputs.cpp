/// @file
/// `read` and `Source`: an in-memory input registered through duckdb-python's
/// own machinery, read in place and keyed by its content; a stream copied once
/// into sqlearn's private database.
#include "bindings/inputs.hpp"

#include "bindings/guard.hpp"
#include "bindings/session.hpp"
#include "bindings/warn.hpp"
#include "core/error.hpp"
#include "session/facts.hpp"
#include "session/session.hpp"
#include "session/signs.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/weak_ptr_ipp.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/transaction/transaction_context.hpp"
#include "duckdb_python/pyconnection/pyconnection.hpp"
#include "duckdb_python/pyconnection/seam.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>
// nanobind's type casters, which the bindings below use through templates,
// so no symbol of theirs is named here.
#include <nanobind/stl/string.h>     // IWYU pragma: keep
#include <nanobind/stl/unique_ptr.h> // IWYU pragma: keep

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <format>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// How many sources are alive, for the test that none leaks.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::size_t> live_sources{0};

/// The private in-memory database a stream is copied into, attached to the
/// session's connection on first need (spec §4.2; G4's feed shares it).
constexpr const char *feed_database = "__sqlearn_feed";

/// How many streams were copied, which names each copy.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::uint64_t> copies_made{0};

/// A copy whose drop failed, dropped at the next `read` (the old `_drop_later`).
struct PendingDrop {
    /// The database the copy is in; expired once it is closed, with the copy.
    duckdb::weak_ptr<duckdb::DatabaseInstance> database;
    /// The copy's qualified name, each part quoted.
    std::string table;
};

/// The copies to drop at the next `read`, under their own lock, which guards
/// no Python object.
struct PendingDrops {
    std::mutex lock;
    std::vector<PendingDrop> drops;
};

/// @return The process's one queue of copies to drop.
PendingDrops &pending_drops() {
    static PendingDrops instance;
    return instance;
}

/// Drop a copy, on a connection of its own to the copy's database, so the
/// drop never touches the session's connection, whatever query that
/// connection is in the middle of. Called without the GIL.
/// @param database The copy's database.
/// @param table The copy's qualified name.
/// @return Whether the copy is gone.
bool drop_copy(duckdb::DatabaseInstance &database, const std::string &table) noexcept {
    try {
        duckdb::Connection con(database);
        // Without IF EXISTS: a copy this connection cannot see is not gone.
        return !con.Query("DROP TABLE " + table)->HasError();
    } catch (...) {
        return false;
    }
}

/// Drop the copies whose drop failed, each tried once more, as the old
/// `_release_pending`. Called with the GIL held and no lock.
void drop_pending() {
    std::vector<PendingDrop> drops;
    {
        auto &queue = pending_drops();
        const std::lock_guard lock(queue.lock);
        drops.swap(queue.drops);
    }
    for (const auto &drop : drops) {
        const auto database = drop.database.lock();
        if (!database) {
            continue; // closed, and the copy with it
        }
        const nb::gil_scoped_release release;
        (void)drop_copy(*database, drop.table);
    }
}

} // namespace

/// A stream's copy: a table of sqlearn's private database, dropped when the
/// source holding it is, or queued for the next `read` when the drop fails.
class StreamCopy {
public:
    /// Hold a copy made.
    /// @param database The database it is in.
    /// @param table Its qualified name, each part quoted.
    StreamCopy(duckdb::weak_ptr<duckdb::DatabaseInstance> database, std::string table)
        : database_(std::move(database)), table_(std::move(table)) {}
    StreamCopy(const StreamCopy &) = delete;
    StreamCopy(StreamCopy &&) = delete;
    StreamCopy &operator=(const StreamCopy &) = delete;
    StreamCopy &operator=(StreamCopy &&) = delete;

    /// Drop the copy, with the GIL held, as Python drops its source.
    ~StreamCopy() {
        const auto database = database_.lock();
        // A closed database took the copy with it; a finished interpreter
        // leaves the in-memory copy to the process's end.
        if (!database || Py_IsInitialized() == 0) {
            return;
        }
        bool dropped = false;
        {
            const nb::gil_scoped_release release;
            dropped = drop_copy(*database, table_);
        }
        if (!dropped) {
            try {
                auto &queue = pending_drops();
                const std::lock_guard lock(queue.lock);
                queue.drops.push_back({database_, table_});
            } catch (...) { // NOLINT(bugprone-empty-catch): a destructor throws nothing
            }
        }
    }

    /// @return The copy's qualified name, each part quoted.
    [[nodiscard]] const std::string &table() const noexcept { return table_; }

private:
    duckdb::weak_ptr<duckdb::DatabaseInstance> database_;
    std::string table_;
};

namespace {

/// Say whether `data` is an instance of a class of a module already loaded,
/// looked up through `sys.modules` alone: nothing is imported, so a module the
/// user never loaded classifies nothing.
/// @param data The user's object.
/// @param module The module's name.
/// @param name The class's name in it.
/// @return Whether `data` is an instance of it.
bool is_instance_of_loaded(const nb::handle &data, const char *module, const char *name) {
    const nb::dict modules = nb::borrow<nb::dict>(nb::module_::import_("sys").attr("modules"));
    if (!modules.contains(module)) {
        return false;
    }
    const nb::object type = nb::getattr(modules[module], name, nb::none());
    if (type.is_none()) {
        return false;
    }
    const int found = PyObject_IsInstance(data.ptr(), type.ptr());
    if (found < 0) {
        throw nb::python_error();
    }
    return found == 1;
}

/// Say whether `data` can be read only once, by what duckdb-python's
/// classification names (`ClassifyArrowObject` and the scan's single-use
/// check): an Arrow stream capsule, a pyarrow `RecordBatchReader` and a
/// pyarrow `Scanner`; and a Polars `LazyFrame`, which runs its plan on every
/// read, so two reads may see different data and only a copy keeps its key
/// and its rows the same. A pyarrow `MessageReader` is read by DuckDB through
/// `from_arrow` alone, so registering it was refused already. Asked through
/// Python alone, as duckdb-python's statics do not all link under MSVC.
/// @param data The user's object, registered.
/// @return Whether it is copied.
bool is_stream(const nb::handle &data) {
    return nb::isinstance<nb::capsule>(data) ||
           is_instance_of_loaded(data, "pyarrow", "RecordBatchReader") ||
           is_instance_of_loaded(data, "pyarrow.dataset", "Scanner") ||
           is_instance_of_loaded(data, "polars", "LazyFrame");
}

/// Copy a registered stream into a new table of sqlearn's private database,
/// attached first if it is not. Called with the connection's lock held.
/// @param con The session's connection.
/// @param registered The stream's name in the source registry.
/// @param kind The stream's type, for the message.
/// @return The copy.
/// @throws core::UserError When DuckDB cannot read the stream, as when it was
///         read already, with its reason.
std::unique_ptr<StreamCopy> copy_stream(duckdb::Connection &con, const std::string &registered,
                                        const std::string &kind) {
    const auto table = duckdb::SQLIdentifier::ToString(feed_database) + ".main." +
                       duckdb::SQLIdentifier::ToString(std::format("stream_{}", ++copies_made));
    auto &context = *con.context;
    // A copy made inside the user's transaction is seen by it alone, so the
    // drop, on a connection of its own, could never reach it.
    if (!context.transaction.IsAutoCommit()) {
        throw core::UserError(
            std::format("sqlearn cannot copy the {} passed inside an open transaction.", kind),
            "A stream is read once, into a copy sqlearn drops later; a copy made inside the "
            "transaction is seen by it alone, so it could not be dropped.",
            "Commit or roll back the transaction first, or pass the data as a table (a "
            "pyarrow Table, say), which is read in place.");
    }
    duckdb::ErrorData error;
    {
        // The copy reads every row: no Python object is touched meanwhile.
        const nb::gil_scoped_release release;
        // READ_WRITE: a database opened read-only would attach it read-only.
        auto result = con.Query(std::format("ATTACH IF NOT EXISTS ':memory:' AS {} (READ_WRITE)",
                                            duckdb::SQLIdentifier::ToString(feed_database)));
        if (!result->HasError()) {
            result = con.Query("CREATE TABLE " + table + " AS SELECT * FROM " +
                               duckdb::SQLIdentifier::ToString(registered));
        }
        if (result->HasError()) {
            error = result->GetErrorObject();
        }
    }
    if (error.HasError()) {
        if (error.Type() != duckdb::ExceptionType::INVALID_INPUT) {
            error.Throw();
        }
        throw core::UserError(std::format("sqlearn cannot read the {} passed.", kind),
                              error.RawMessage(),
                              "Pass a stream sqlearn has not read yet: a stream is read once, "
                              "into sqlearn's own copy.");
    }
    return std::make_unique<StreamCopy>(context.db, table);
}

/// Say whether `data` is a DuckDB relation, asked through Python alone.
/// @param data The user's object.
/// @return Whether it is a `duckdb.DuckDBPyRelation`.
bool is_relation(const nb::handle &data) {
    return is_instance_of_loaded(data, "duckdb._relation", "DuckDBPyRelation");
}

/// Say whether a relation's connection is closed, read from the relation's own
/// `_con` (the attribute duckdb-python's scan reads); `ConnectionIsClosed` is
/// defined in duckdb-python's header, so it links under MSVC.
/// @param relation A relation.
/// @return Whether its connection is closed.
bool connection_closed(const nb::handle &relation) {
    const nb::object owner = nb::getattr(relation, "_con", nb::none());
    if (!nb::isinstance<duckdb::DuckDBPyConnection>(owner)) {
        return false;
    }
    return nb::cast<duckdb::DuckDBPyConnection &>(owner).con.ConnectionIsClosed();
}

/// Take DuckDB's reason from a replacement scan's refusal, without its first
/// line, which names the scan's internal "source" object.
/// @param raw The refusal's message.
/// @return The reason.
std::string scan_reason(const std::string &raw) {
    const auto line = raw.find('\n');
    return line == std::string::npos ? raw : raw.substr(line + 1);
}

/// Return the name of an object's type, for a message or a stream's kind:
/// its UTF-8, a lone surrogate (a user's `__module__` may hold one) written
/// as an escape. Not `nb::cast<std::string>`, which MSVC leaves out of line
/// in `read_object` and warns of (C4714), an error under warnings as errors.
/// @param object The object.
/// @return Its type's name.
std::string type_name_of(const nb::handle &object) {
    return printable(nb::type_name(object.type()));
}

/// Register `data` in duckdb-python's source registry, through its own
/// replacement scan: every kind DuckDB's Python reads, and nothing else.
/// @param con The session's connection.
/// @param data The user's object.
/// @return The registration, which unregisters the name when dropped.
/// @throws core::UserError When DuckDB cannot read the object, with its reason:
///         a relation of another database or of a closed connection as the
///         old refusal of another connection's said it.
std::shared_ptr<duckdb::SourceHandle> register_source(duckdb::DuckDBPyConnection &con,
                                                      const nb::object &data) {
    try {
        return duckdb::DuckDBPySeam::RegisterSource(con, data, std::string());
    } catch (const duckdb::Exception &e) {
        const duckdb::ErrorData error(e);
        if (error.Type() != duckdb::ExceptionType::INVALID_INPUT) {
            throw;
        }
        if (is_relation(data)) {
            if (connection_closed(data)) {
                throw core::UserError(
                    "The relation passed was built on a connection that is closed.",
                    scan_reason(error.RawMessage()),
                    "build the relation again on an open connection to the database sqlearn "
                    "computes in, or pass a table name, a file or a pandas frame.");
            }
            throw core::UserError(
                "The relation passed belongs to another DuckDB database than the one sqlearn "
                "computes in.",
                scan_reason(error.RawMessage()),
                "call sq.set_config(connection=con) with the relation's connection, or pass a "
                "table name, a file or a pandas frame.");
        }
        throw core::UserError(
            std::format("sqlearn cannot read the {} passed.", type_name_of(data)),
            error.RawMessage(),
            "Pass what DuckDB's Python reads: a pandas, Polars or Arrow object, a numpy array "
            "or a dict of them, a DuckDB relation, a table name or a file path.");
    }
}

/// Refuse a connection DuckDB refuses to run sqlearn's queries on, as the
/// old `_refuse_busy`: above all one holding the user's unfinished
/// `execute()` result, which DuckDB keeps and which blocks every other
/// statement until it is fetched or ended. Asked by running `SELECT 1`
/// through the Python connection, whose refusal (`ResourceInUseException`)
/// leaves the result alone; duckdb-python's own check is defined in its
/// sources, which do not all link under MSVC. The same exception says the
/// connection is busy on another thread, or used from inside its own query:
/// told apart by its message, as duckdb-python names them. A connection whose
/// transaction failed refuses every statement until it is rolled back
/// (`TransactionException`): that one's fix is the rollback.
/// @param py_con The session's connection, as Python holds it.
/// @throws core::UserError When it is refused so.
void refuse_busy(const nb::object &py_con) {
    try {
        (void)py_con.attr("sql")("SELECT 1").attr("fetchall")();
    } catch (nb::python_error &e) {
        const nb::module_ duckdb_module = nb::module_::import_("_duckdb");
        if (e.matches(duckdb_module.attr("TransactionException"))) {
            throw core::UserError(
                "sqlearn's connection is in a transaction DuckDB will not go on with, so sqlearn "
                "cannot run its queries on it.",
                printable(nb::str(e.value())),
                "roll the transaction back with con.rollback() (or ROLLBACK) first, or give "
                "sqlearn a connection of its own with sq.set_config(connection=con.cursor()).");
        }
        if (!e.matches(duckdb_module.attr("ResourceInUseException"))) {
            throw;
        }
        const auto reason = printable(nb::str(e.value()));
        if (reason.find("unfinished result from execute()") != std::string::npos) {
            throw core::UserError(
                "sqlearn's connection has an unfinished result from execute(), so sqlearn "
                "cannot run its queries on it.",
                "DuckDB runs one statement at a time on a connection and refuses another while a "
                "result is still to be fetched; that result is kept.",
                "fetch the rest of it or call abort() on the connection first, or give sqlearn a "
                "connection of its own with sq.set_config(connection=con.cursor()).");
        }
        // DuckDB's refusal is its cause: a model that lets this out is told by it.
        std::throw_with_nested(core::UserError(
            "sqlearn's connection is in use, so sqlearn cannot run its queries on it.", reason,
            "give sqlearn a connection of its own with sq.set_config(connection=con.cursor()), "
            "and call sqlearn outside the connection's own queries."));
    }
}

/// The text of a string or a path the user passed.
struct Text {
    /// The text, UTF-8.
    std::string text;
    /// Whether it came as a path (`os.PathLike`), which is never a table.
    bool is_path;
};

/// Read a string or a path the user passed, as `os.fsdecode` reads a path.
/// @param data The user's object.
/// @return Its text, or nothing for any other object.
std::optional<Text> text_of(const nb::handle &data) {
    if (nb::isinstance<nb::str>(data)) {
        return Text{utf8(data, "table name or path"), false};
    }
    const nb::module_ os = nb::module_::import_("os");
    const int path = PyObject_IsInstance(data.ptr(), os.attr("PathLike").ptr());
    if (path < 0) {
        throw nb::python_error();
    }
    if (path == 0) {
        return std::nullopt;
    }
    // A path's undecodable bytes come back as lone surrogates, which UTF-8,
    // and so DuckDB, cannot hold: refused as any text holding one.
    return Text{utf8(os.attr("fsdecode")(data), "path"), true};
}

/// Turn a schema into a key's part: a tuple of (name, type text) pairs.
/// @param schema The columns.
/// @return The tuple.
nb::tuple schema_tuple(const session::Schema &schema) {
    nb::list described;
    for (const auto &[column, type] : schema) {
        described.append(nb::make_tuple(nb::str(column.c_str(), column.size()),
                                        nb::str(type.c_str(), type.size())));
    }
    return nb::tuple(described);
}

/// The scheme of the content key: raised whenever sqlearn hashes the content
/// another way (or DuckDB's hash changes under it), so a key of the old
/// scheme reads as sqlearn's change, not the data's.
constexpr int content_scheme = 2;

/// Turn a content key into the key: every part is the content, so the key
/// is the same in any process.
/// @param content The content's key.
/// @return `("content", scheme, rows, hash, schema)`.
nb::object content_tuple(const session::ContentKey &content) {
    return nb::make_tuple("content", content_scheme, content.rows, nb::int_(content.hash),
                          schema_tuple(content.schema));
}

/// The key of one local file: every fact, and its bytes' hash when it has one.
/// @param file A match of `file_key`.
/// @return `(path, size, mtime_ns, ctime_ns, birth_ns, identity, identity_high,
///         device, bytes, footer)`, None for a missing birth time, bytes or footer;
///         a Parquet file's footer is `(rows, digest)`, its row count and the
///         lowercase hex SHA-256 of its text, never the text.
nb::object file_tuple(const session::FileStat &file) {
    const auto &facts = file.facts;
    const nb::object birth = facts.birth_ns ? nb::object(nb::int_(*facts.birth_ns)) : nb::none();
    const nb::object bytes =
        file.bytes ? nb::object(nb::str(file.bytes->c_str(), file.bytes->size())) : nb::none();
    const nb::object footer = file.footer
                                  ? nb::object(nb::make_tuple(nb::int_(file.footer->rows),
                                                              nb::str(file.footer->digest.c_str(),
                                                                      file.footer->digest.size())))
                                  : nb::none();
    return nb::make_tuple(nb::str(facts.path.c_str(), facts.path.size()), nb::int_(facts.size),
                          nb::int_(facts.mtime_ns), nb::int_(facts.ctime_ns), birth,
                          nb::int_(facts.identity), nb::int_(facts.identity_high),
                          nb::int_(facts.device), bytes, footer);
}

/// The key of what a string names.
/// @param named What `key_named` read.
/// @return `("file", ((path, size, mtime_ns, ctime_ns, birth_ns, identity,
///         identity_high, device, bytes, footer), ...))`, or the content's key.
nb::object text_key(const session::NamedData &named) {
    if (named.content) {
        return content_tuple(*named.content);
    }
    nb::list files;
    for (const auto &file : named.files) {
        files.append(file_tuple(file));
    }
    return nb::make_tuple("file", nb::tuple(files));
}

/// Return a relation's schema: its own names and DuckDBPyTypes, paired as
/// the old `zip(relation.columns, relation.types)`.
/// @param relation The relation.
/// @return The list of pairs.
nb::object schema_of(const nb::object &relation) {
    const nb::module_ builtins = nb::module_::import_("builtins");
    return builtins.attr("list")(
        builtins.attr("zip")(relation.attr("columns"), relation.attr("types")));
}

/// Where a string's input comes from, as the old `Source.origin`.
/// @param named What `key_named` read.
/// @param text The string or path the user passed.
/// @return `("file", real folder, pattern)` for a local file or glob,
///         `("table", real database file, "schema.table")` for a table of a
///         database file, else None.
nb::object origin_of(const session::NamedData &named, const std::string &text) {
    if (named.table) {
        const auto &file = named.table->file;
        const auto &qualified = named.table->qualified;
        return nb::make_tuple("table", nb::str(file.c_str(), file.size()),
                              nb::str(qualified.c_str(), qualified.size()));
    }
    if (named.files.empty()) {
        return nb::none();
    }
    const nb::module_ path = nb::module_::import_("os").attr("path");
    nb::object folder;
    nb::object pattern;
    if (text.starts_with("file:")) {
        // A URL names no folder: the one match does.
        const auto &first = named.files.front().facts.path;
        const nb::str match(first.c_str(), first.size());
        folder = path.attr("dirname")(match);
        pattern = path.attr("basename")(match);
    } else {
        const nb::str given(text.c_str(), text.size());
        const nb::object parent = path.attr("dirname")(given);
        folder = path.attr("realpath")(nb::len(parent) > 0 ? parent : nb::object(nb::str(".")));
        pattern = path.attr("basename")(given);
    }
    return nb::make_tuple("file", folder, pattern);
}

/// Read a key's or an origin's fields.
/// @param value A tuple.
/// @param count How many fields it must hold at least.
/// @return Its fields.
/// @throws nb::type_error When it holds fewer.
std::vector<nb::object> fields(const nb::handle &value, std::size_t count) {
    std::vector<nb::object> parts;
    for (const nb::handle part : nb::cast<nb::sequence>(value)) {
        parts.push_back(nb::borrow(part));
    }
    if (parts.size() < count) {
        throw nb::type_error("a key or an origin of this input has fewer fields than expected");
    }
    return parts;
}

/// Say a source as the user would name it, for a message.
/// @param origin A source's origin.
/// @return The table and its file, the path relative to the working folder,
///         or the path when that leaves it.
std::string named_origin(const nb::handle &origin) {
    const nb::module_ path = nb::module_::import_("os").attr("path");
    const auto parts = fields(origin, 3);
    if (nb::cast<std::string>(parts.at(0)) == "table") {
        return std::format("the table {} in {}", nb::cast<std::string>(parts.at(2)),
                           nb::cast<std::string>(path.attr("basename")(parts.at(1))));
    }
    const nb::object full = path.attr("join")(parts.at(1), parts.at(2));
    try {
        const nb::object relative = path.attr("relpath")(full);
        return nb::cast<std::string>(nb::cast<bool>(relative.attr("startswith")("..")) ? full
                                                                                       : relative);
    } catch (nb::python_error &e) {
        // Another drive (Windows): there is no relative path.
        if (!e.matches(PyExc_ValueError)) {
            throw;
        }
        return nb::cast<std::string>(full);
    }
}

/// A file key's matches: real path to its fields, as the key holds them.
using Stats = std::map<std::string, std::vector<nb::object>>;

/// Read a file key's matches: at least the first three fields of each (path,
/// size, modification time), all a saved key and today's share.
/// @param key `("file", ((path, size, mtime_ns, ...), ...))`.
/// @return The matches.
Stats file_stats(const nb::handle &key) {
    Stats files;
    for (const nb::handle entry : nb::cast<nb::sequence>(fields(key, 2).at(1))) {
        auto stat = fields(entry, 3);
        auto path = nb::cast<std::string>(stat.at(0));
        files[std::move(path)] = std::move(stat);
    }
    return files;
}

/// Say which files are in `from` and not in `to`, as "it <verb> a, b".
/// @param verb What they do.
/// @param from The matches that hold them.
/// @param to The matches that do not.
/// @return The clause, or nothing when there is none.
std::optional<std::string> matches_clause(std::string_view verb, const Stats &from,
                                          const Stats &to) {
    const nb::module_ path = nb::module_::import_("os").attr("path");
    std::string names;
    for (const auto &entry : from) {
        if (!to.contains(entry.first)) {
            const nb::str file(entry.first.c_str(), entry.first.size());
            names +=
                (names.empty() ? "" : ", ") + nb::cast<std::string>(path.attr("basename")(file));
        }
    }
    if (names.empty()) {
        return std::nullopt;
    }
    return std::format("it {} {}", verb, names);
}

/// Say whether two matches of one path differ in the fields `[first, last)`
/// both hold; a field one key's form lacks is no fact that changed.
/// @param a One match's fields.
/// @param b The other's.
/// @param first The first field compared.
/// @param last One past the last.
/// @return True when any of them differs.
bool fields_differ(const std::vector<nb::object> &a, const std::vector<nb::object> &b,
                   std::size_t first, std::size_t last) {
    const auto end = std::min({last, a.size(), b.size()});
    for (std::size_t i = first; i < end; ++i) {
        if (!a.at(i).equal(b.at(i))) {
            return true;
        }
    }
    return false;
}

/// Say how the bytes' hashes of two keys differ: that the bytes differ only
/// when both keys hold a hash, else which key alone took one (a key saved
/// while its file was too fresh, the same file not fresh now).
/// @param before The saved key's matches.
/// @param after Today's.
/// @param bytes The field of the bytes' hash.
/// @return The clause.
std::string bytes_clause(const Stats &before, const Stats &after, std::size_t bytes) {
    bool saved_alone = false;
    for (const auto &entry : before) {
        const auto found = after.find(entry.first);
        if (found == after.end() || entry.second.size() <= bytes || found->second.size() <= bytes) {
            continue;
        }
        const bool was = !entry.second.at(bytes).is_none();
        const bool is = !found->second.at(bytes).is_none();
        if (was && is && !entry.second.at(bytes).equal(found->second.at(bytes))) {
            return "its bytes differ";
        }
        saved_alone = saved_alone || (was && !is);
    }
    // The last fallback is unreachable: the caller asks only when a bytes
    // field differs.
    return saved_alone ? "its bytes were hashed when saved and are not now"
                       : "its bytes are hashed now and were not when saved";
}

/// Say what differs between two file keys of the same source.
/// @param saved The key the saved file holds.
/// @param now The key now.
/// @return The reasons, as the old `_why_changed`.
std::string why_files_changed(const nb::handle &saved, const nb::handle &now) {
    // A match's fields: path, size and modification time, the other facts
    // (change time, birth time, identity, identity's high half, device),
    // then the bytes' hash and the footer.
    constexpr std::size_t kOtherFacts = 3;
    constexpr std::size_t kBytes = 8;
    constexpr std::size_t kFooter = 9;
    const auto before = file_stats(saved);
    const auto after = file_stats(now);
    std::vector<std::string> said;
    for (auto clause : {matches_clause("now matches", after, before),
                        matches_clause("no longer matches", before, after)}) {
        if (clause) {
            said.push_back(std::move(*clause));
        }
    }
    const auto any_differ = [&before, &after](std::size_t first, std::size_t last) {
        return std::ranges::any_of(before, [&](const auto &entry) {
            const auto found = after.find(entry.first);
            return found != after.end() && fields_differ(entry.second, found->second, first, last);
        });
    };
    // The plainest reason alone: a rewrite moves the change time with the
    // size or time, and the bytes and footer with any fact.
    if (any_differ(1, kOtherFacts)) {
        said.emplace_back("its size or modification time differs");
    } else if (any_differ(kOtherFacts, kBytes)) {
        said.emplace_back("its file system's facts differ: its change time, identity or device");
    } else if (any_differ(kBytes, kFooter)) {
        said.emplace_back(bytes_clause(before, after, kBytes));
    } else if (any_differ(kFooter, kFooter + 1)) {
        said.emplace_back("its Parquet footer differs");
    }
    if (said.empty()) {
        // Equal in every field both hold: a key of another form (one saved
        // before sqlearn read every fact).
        said.emplace_back("sqlearn now keys its files another way");
    }
    std::string text;
    for (const auto &one : said) {
        text += (text.empty() ? "" : "; ") + one;
    }
    return text;
}

/// Say what differs between two stable keys of the same source.
/// @param saved The key the saved file holds.
/// @param now The key now.
/// @return The reasons, as the old `_why_changed`.
std::string why_changed(const nb::handle &saved, const nb::handle &now) {
    if (nb::cast<std::string>(fields(saved, 1).at(0)) == "file") {
        return why_files_changed(saved, now);
    }
    // A content key: ("content", scheme, rows, hash, schema).
    const auto after = fields(now, 5);
    const auto before = fields(saved, 2);
    if (before.size() != after.size() || !before.at(1).equal(after.at(1))) {
        return "sqlearn now keys its content another way";
    }
    if (!before.at(2).equal(after.at(2))) {
        return "its row count differs";
    }
    if (!before.at(4).equal(after.at(4))) {
        return "its columns differ";
    }
    return "its values differ";
}

/// Warn that a source changed since the values of a saved file were learned.
/// @param origin The source's `origin`.
/// @param now Its stable key now.
/// @param file The saved file, as `load` was given it.
/// @param saved The stable key the file holds.
void warn_changed_since_saved(const nb::handle &origin, const nb::handle &now,
                              const std::string &file, const nb::handle &saved) {
    guarded([&] {
        warn(core::WarningKind::general,
             std::format("{} changed since the values in {} were learned ({}), so sqlearn "
                         "learned them again. Fix: save the pipeline again to keep the new "
                         "values.",
                         named_origin(origin), file, why_changed(saved, now)));
    });
}

/// Read a string or a path without a key: what it names, checked and read
/// where it is, as `read_text` reads it.
/// @param con The session's connection.
/// @param text The string.
/// @param learning Whether the read is for learning.
/// @return The source, its key and stable key None.
std::unique_ptr<Source> read_text_unkeyed(const std::shared_ptr<duckdb::DuckDBPyConnection> &con,
                                          const Text &text, bool learning) {
    session::NamedData named;
    {
        const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
        auto &connection = con->con.GetConnection();
        // The check reads the catalogue and the glob: no Python object is
        // touched meanwhile.
        const nb::gil_scoped_release release;
        const auto kind = session::classify(connection, text.text, text.is_path);
        named = session::check_named(connection, kind, text.text, text.is_path, learning);
    }
    const nb::object py_con = nb::cast(con);
    nb::object relation = py_con.attr("sql")(nb::str(named.from.c_str(), named.from.size()));
    nb::object schema = schema_of(relation);
    if (named.warning) {
        warn(core::WarningKind::general, *named.warning);
    }
    return std::make_unique<Source>(std::move(relation), nb::none(), std::move(schema),
                                    nb::object(), origin_of(named, text.text), nullptr, nullptr);
}

/// Read a string or a path: what it names, read where it is.
/// @param con The session's connection.
/// @param text The string.
/// @param learning Whether the read is for learning.
/// @return The source.
std::unique_ptr<Source> read_text(const std::shared_ptr<duckdb::DuckDBPyConnection> &con,
                                  const Text &text, bool learning) {
    session::NamedData named;
    {
        const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
        auto &connection = con->con.GetConnection();
        // The keys read the catalogue, the files and every row of what is
        // hashed: no Python object is touched meanwhile.
        const nb::gil_scoped_release release;
        const auto kind = session::classify(connection, text.text, text.is_path);
        named = session::key_named(connection, kind, text.text, text.is_path, learning);
    }
    const nb::object py_con = nb::cast(con);
    nb::object relation = py_con.attr("sql")(nb::str(named.from.c_str(), named.from.size()));
    nb::object key = text_key(named);
    nb::object schema = schema_of(relation);
    if (named.warning) {
        warn(core::WarningKind::general, *named.warning);
    }
    return std::make_unique<Source>(std::move(relation), key, std::move(schema), key,
                                    origin_of(named, text.text), nullptr, nullptr);
}

/// Hash a registered object, or a stream's copy made first. Called with the
/// GIL held.
/// @param con The session's connection.
/// @param handle The object's registration.
/// @param stream The object's type when it is a stream, else empty.
/// @param relation Whether it is a relation, for the message.
/// @param copy Set to the stream's copy.
/// @return The content's key.
session::ContentKey hash_object(duckdb::DuckDBPyConnection &con, const duckdb::SourceHandle &handle,
                                const std::string &stream, bool relation,
                                std::unique_ptr<StreamCopy> &copy) {
    const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(con);
    auto &connection = con.con.GetConnection();
    auto made = stream.empty() ? nullptr : copy_stream(connection, handle.Name(), stream);
    const auto from =
        "SELECT * FROM " + (made ? made->table() : duckdb::SQLIdentifier::ToString(handle.Name()));
    copy = std::move(made);
    // The hash reads every row: no Python object is touched meanwhile.
    const nb::gil_scoped_release release;
    try {
        return session::content_key(connection, from);
    } catch (const core::UserError &error) {
        if (!relation) {
            throw;
        }
        throw core::UserError("DuckDB cannot read the relation passed.", error.why(),
                              "check that the tables and files it reads still exist.");
    }
}

/// Copy a registered stream, which can be read only once, without hashing it.
/// Called with the GIL held.
/// @param con The session's connection.
/// @param handle The stream's registration.
/// @param stream The stream's type.
/// @return The copy.
std::unique_ptr<StreamCopy> copy_object(duckdb::DuckDBPyConnection &con,
                                        const duckdb::SourceHandle &handle,
                                        const std::string &stream) {
    const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(con);
    return copy_stream(con.con.GetConnection(), handle.Name(), stream);
}

/// Key a relation by its sign when nothing it reads changed since its last
/// key (spec 4.5, E1): its text, read through Python (`sql_query()`), bound
/// again on the session's connection, where its replacement scan binds it,
/// and `key_relation` decides. Called with the GIL held.
/// @param con The session's connection.
/// @param relation The relation, registered already (so it is of this
///        database and its connection is open).
/// @return Its key; `std::nullopt` in doubt (its text unreadable, or
///         `key_relation`'s doubt), for `hash_object` to key it as before.
std::optional<session::ContentKey> key_relation_of(duckdb::DuckDBPyConnection &con,
                                                   const nb::object &relation) {
    std::string sql;
    try {
        sql = utf8(relation.attr("sql_query")(), "relation's query");
    } catch (const core::UserError &) {
        return std::nullopt; // a lone surrogate in its text: hashed as before
    } catch (const nb::python_error &) {
        return std::nullopt; // no text to bind: hashed as before
    }
    const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(con);
    auto &connection = con.con.GetConnection();
    // The sign reads the catalogue and the files' facts, and the hash every
    // row: no Python object is touched meanwhile.
    const nb::gil_scoped_release release;
    try {
        return session::key_relation(connection, sql);
    } catch (const core::UserError &error) {
        throw core::UserError("DuckDB cannot read the relation passed.", error.why(),
                              "check that the tables and files it reads still exist.");
    }
}

/// Read an object in place through duckdb-python's source registry, a stream
/// copied first, and key it, when asked: a relation by its sign when nothing
/// it reads changed, anything else by its content.
/// @param con The session's connection.
/// @param data The user's object.
/// @param keyed Whether to key it; else its key and stable key are None.
/// @return The source.
std::unique_ptr<Source> read_object(const std::shared_ptr<duckdb::DuckDBPyConnection> &con,
                                    const nb::object &data, bool keyed) {
    auto handle = register_source(*con, data);
    // Asked before the lock, so no Python object is let go while it is held.
    const bool stream = is_stream(data);
    const bool relation_passed = !stream && is_relation(data);
    const auto kind = stream ? type_name_of(data) : std::string();
    std::unique_ptr<StreamCopy> copy;
    std::optional<session::ContentKey> content;
    if (keyed) {
        content = relation_passed ? key_relation_of(*con, data) : std::nullopt;
        if (!content) {
            content = hash_object(*con, *handle, kind, relation_passed, copy);
        }
    } else if (stream) {
        copy = copy_object(*con, *handle, kind);
    }
    if (copy) {
        handle.reset(); // copied: the stream is the user's again
    }
    const auto name = copy ? copy->table() : handle->Name();
    const nb::object py_con = nb::cast(con);
    nb::object relation = py_con.attr("table")(nb::str(name.c_str(), name.size()));
    nb::object key = content ? content_tuple(*content) : nb::none();
    nb::object schema = schema_of(relation);
    nb::object stable = content ? key : nb::object();
    return std::make_unique<Source>(std::move(relation), std::move(key), std::move(schema),
                                    std::move(stable), nb::object(), std::move(handle),
                                    std::move(copy));
}

} // namespace

std::unique_ptr<Source> read(const nb::object &data, bool learning, bool keyed) {
    return guarded([&]() -> std::unique_ptr<Source> {
        const auto con = session().connection();
        refuse_busy(nb::cast(con));
        drop_pending();
        if (const auto text = text_of(data)) {
            return keyed ? read_text(con, *text, learning)
                         : read_text_unkeyed(con, *text, learning);
        }
        return read_object(con, data, keyed);
    });
}

Source::Source(nb::object relation, nb::object key, nb::object schema, nb::object stable,
               nb::object origin, std::shared_ptr<duckdb::SourceHandle> handle,
               std::unique_ptr<StreamCopy> copy)
    : relation_(std::move(relation)), key_(std::move(key)), schema_(std::move(schema)),
      stable_(std::move(stable)), origin_(std::move(origin)), handle_(std::move(handle)),
      copy_(std::move(copy)) {
    ++live_sources;
}

Source::~Source() {
    --live_sources;
}

nb::object Source::none_if_null(const nb::object &value) {
    return value.is_valid() ? value : nb::none();
}

void add_inputs(nb::module_ &m) {
    m.def(
        "read",
        [](const nb::object &data, bool learning, bool keyed) {
            // A step's method reading data in the middle of a run is refused.
            guarded([] { refuse_inside_run(); });
            return read(data, learning, keyed);
        },
        nb::arg("data"), nb::kw_only(), nb::arg("learning") = false, nb::arg("keyed") = true,
        nb::sig("def read(data: object, *, learning: bool = False, keyed: bool = True) -> "
                "Source"),
        "Read an input as DuckDB's Python reads it, in place, with its key;\n"
        "a string or a path as the table or file it names; a stream, which\n"
        "can be read only once, copied once. With keyed=False the key and the\n"
        "stable key are None, and nothing is read for them.");
    m.def("warn_changed_since_saved", &warn_changed_since_saved, nb::arg("origin"), nb::arg("now"),
          nb::arg("file"), nb::arg("saved"),
          nb::sig("def warn_changed_since_saved(origin: tuple[str, str, str], now: "
                  "tuple[object, ...], file: str, saved: tuple[object, ...]) -> None"),
          "Warn that a source changed since the values in a saved file were learned,\n"
          "naming it as the user would and what differs.");
    m.def(
        "_full_reads", [] { return session::full_reads(); },
        "Return how many content hashes this process has computed, for the tests\n"
        "that count full reads.");
    m.def(
        "_set_fresh_margin",
        [](double seconds) {
            session::set_fresh_margin(std::chrono::duration_cast<std::chrono::nanoseconds>(
                std::chrono::duration<double>(seconds)));
        },
        nb::arg("seconds"), nb::sig("def _set_fresh_margin(seconds: float) -> None"),
        "Set the margin of the too-fresh rule, for the tests that key files by\n"
        "their facts alone (0); 10 puts the default back.");
    m.def(
        "_byte_reads", [] { return session::byte_reads(); },
        "Return how many files' bytes this process has hashed (files too fresh\n"
        "to be known by their facts alone), for the tests that count them.");
    m.def(
        "_fresh_key",
        [](const nb::object &data) {
            // The source is dropped on return: the oracle leaks nothing. The
            // memory of signs is bypassed, so the key is a full read.
            const session::SignBypass bypass;
            const auto source = read(data, false, true);
            return source->key();
        },
        nb::arg("data"), nb::sig("def _fresh_key(data: object) -> tuple[object, ...]"),
        "Return the key `read` gives `data`, from a full read; the oracle the tests\n"
        "compare every shortcut with.");
    m.def(
        "_forget_signs", [] { session::forget_all_signs(); },
        "Forget every sign the memory holds, for the tests that start from an empty\n"
        "memory.");
    m.def(
        "_live_sources", [] { return live_sources.load(); },
        "Return how many sources are alive, for the test that none leaks.");
    // A module loaded again (sqlearn._native.load) finds the type bound.
    if (nb::type<Source>().is_valid()) {
        m.attr("Source") = nb::type<Source>();
        return;
    }
    nb::class_<Source>(m, "Source",
                       "An input read as a DuckDB relation, with its key and schema.\n\n"
                       "Dropping it releases what it registered, so the user's data is\n"
                       "never kept alive by sqlearn, and drops a stream's copy.")
        .def_prop_ro("relation", &Source::relation,
                     nb::sig("def relation(self) -> duckdb.DuckDBPyRelation"),
                     "The data as a relation on the session's connection.")
        .def_prop_ro("key", &Source::key, nb::sig("def key(self) -> tuple[object, ...]"),
                     "A key that changes whenever the data changes.")
        .def_prop_ro("schema", &Source::schema,
                     nb::sig("def schema(self) -> list[tuple[str, "
                             "duckdb.sqltypes.DuckDBPyType]]"),
                     "The ordered (name, type) pairs of the relation.")
        .def_prop_ro("stable", &Source::stable,
                     nb::sig("def stable(self) -> tuple[object, ...] | None"),
                     "A key naming the same data in any process, or None.")
        .def_prop_ro("origin", &Source::origin,
                     nb::sig("def origin(self) -> tuple[str, str, str] | None"),
                     "Where the input comes from, as the user named it, or None.")
        .def("stable_key", &Source::stable,
             nb::sig("def stable_key(self) -> tuple[object, ...] | None"),
             "Return a key naming the same data in any process, or None.");
}

} // namespace sq::bindings
