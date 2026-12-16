/// @file
/// `read` and `Source`: an in-memory input registered through duckdb-python's
/// own machinery, read in place and keyed by its content; a stream copied once
/// into sqlearn's private database.
#include "bindings/inputs.hpp"

#include "bindings/guard.hpp"
#include "bindings/session.hpp"
#include "bindings/warn.hpp"
#include "core/error.hpp"
#include "session/session.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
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

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <format>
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
            std::format("sqlearn cannot read the {} passed.",
                        nb::cast<std::string>(nb::type_name(data.type()))),
            error.RawMessage(),
            "Pass what DuckDB's Python reads: a pandas, Polars or Arrow object, a numpy array "
            "or a dict of them, a DuckDB relation, a table name or a file path.");
    }
}

/// Refuse a connection holding the user's unfinished `execute()` result, as
/// the old `_refuse_busy`: DuckDB refuses every other statement on it until
/// that result is fetched or ended, and keeps the result. Asked by running
/// `SELECT 1` through the Python connection, whose refusal
/// (`ResourceInUseException`) leaves the result alone; duckdb-python's own
/// check is defined in its sources, which do not all link under MSVC.
/// @param py_con The session's connection, as Python holds it.
/// @throws core::UserError When it is busy so.
void refuse_busy(const nb::object &py_con) {
    try {
        (void)py_con.attr("sql")("SELECT 1").attr("fetchall")();
    } catch (nb::python_error &e) {
        if (!e.matches(nb::module_::import_("_duckdb").attr("ResourceInUseException"))) {
            throw;
        }
        throw core::UserError(
            "sqlearn's connection has an unfinished result from execute(), so sqlearn cannot "
            "run its queries on it.",
            "DuckDB runs one statement at a time on a connection and refuses another while a "
            "result is still to be fetched; that result is kept.",
            "fetch the rest of it or call abort() on the connection first, or give sqlearn a "
            "connection of its own with sq.set_config(connection=con.cursor()).");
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
        return Text{nb::cast<std::string>(data), false};
    }
    const nb::module_ os = nb::module_::import_("os");
    const int path = PyObject_IsInstance(data.ptr(), os.attr("PathLike").ptr());
    if (path < 0) {
        throw nb::python_error();
    }
    if (path == 0) {
        return std::nullopt;
    }
    return Text{nb::cast<std::string>(os.attr("fsdecode")(data)), true};
}

/// What a string names, read and keyed on the connection, without Python.
struct Reading {
    /// What follows `FROM` to read it.
    std::string from;
    /// A local file's or glob's matches.
    std::vector<session::FileStat> files;
    /// A base table of a database file.
    std::optional<session::FileTable> table;
    /// Its row count and columns, for a table of a database file.
    std::int64_t rows = 0;
    session::Schema schema;
    /// Its storage, for a table of a database file.
    session::Storage storage{{}, {}, 0};
    /// The content's key, for anything else.
    session::ContentKey content{0, 0, {}};
    /// The changed-in-place warning, when one is due.
    std::optional<std::string> warning;
};

/// Run a query that must work on a connection, for a string's reading.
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

/// Read and key a base table of a database file, as the old `_read_table`:
/// its row count, columns and storage, and the warning when it changed in
/// place since sqlearn last learned from it.
/// @param con The connection.
/// @param table The table.
/// @param named Where its key goes.
/// @param learning Whether the read is for learning.
void key_file_table(duckdb::Connection &con, const session::FileTable &table, Reading &named,
                    bool learning) {
    const auto what = std::format("the table {}", table.qualified);
    const auto fix = std::string("Check that the table still exists.");
    const auto described = must_read(con, named.from + " LIMIT 0", what, fix);
    const auto &names = described->GetNames();
    const auto &types = described->GetTypes();
    for (std::size_t i = 0; i < names.size(); ++i) {
        named.schema.emplace_back(names.at(i).GetIdentifierName(), types.at(i).ToString());
    }
    named.rows = must_read(con, "SELECT count(*) FROM " + table.sql_name, what, fix)
                     ->Fetch()
                     ->GetValue(0, 0)
                     .GetValue<std::int64_t>();
    named.storage = session::storage(con, table.sql_name);
    if (learning) {
        named.warning = session::notice_edit(table, named.rows, named.schema, named.storage);
    }
}

/// Read and key what a string names (spec §4.2, §4.3): a table of a database
/// file by its file, name, rows, columns and storage; a local file or glob by
/// each match's real path, size and modification time; any other table or
/// view, and a remote file, by the content hash. Called with the connection's
/// lock held and without the GIL.
/// @param con The session's connection.
/// @param text The string.
/// @param learning Whether the read is for learning.
/// @return What it names, keyed.
/// @throws core::UserError When it names nothing, or DuckDB cannot read it.
Reading name_text(duckdb::Connection &con, const Text &text, bool learning) {
    Reading named;
    const auto kind = session::classify(con, text.text, text.is_path);
    if (kind == session::Named::table) {
        if (auto table = session::file_table(con, text.text)) {
            named.from = "SELECT * FROM " + table->sql_name;
            key_file_table(con, *table, named, learning);
            named.table = std::move(table);
            return named;
        }
        named.from = "SELECT * FROM " + session::from_sql(con, kind, text.text);
        named.content = session::content_key(con, named.from);
        return named;
    }
    named.from = "SELECT * FROM " + session::from_sql(con, kind, text.text);
    if (kind == session::Named::remote_file) {
        // No size and time without a request a file: the content is the key.
        named.content = session::content_key(con, named.from);
        return named;
    }
    try {
        named.files = session::file_key(con, text.text);
    } catch (const core::UserError &error) {
        // A string matching no file may have meant a table: the old message.
        if (text.is_path || !std::string_view(error.what()).starts_with("No file matches")) {
            throw;
        }
        throw core::UserError(
            std::format("'{}' is not a file or a table on the connection.", text.text),
            "No table or view of the connection has that name, and no file matches it as a path "
            "or glob.",
            "Check the name, path or glob; or pass a DuckDB relation or a data frame.");
    }
    (void)must_read(con, named.from + " LIMIT 0", std::format("'{}'", text.text),
                    "Pass a file in a format DuckDB reads (Parquet, CSV or JSON, or one an "
                    "extension you installed reads), named with its suffix.");
    return named;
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

/// Turn a content key into the key: every part is the content, so the key
/// is the same in any process.
/// @param content The content's key.
/// @return `("frame", rows, hash, schema)`.
nb::object content_tuple(const session::ContentKey &content) {
    return nb::make_tuple("frame", content.rows, nb::int_(content.hash),
                          schema_tuple(content.schema));
}

/// Turn a list of integers into a tuple.
/// @param values The integers.
/// @return The tuple.
nb::tuple int_tuple(const std::vector<std::int64_t> &values) {
    nb::list out;
    for (const auto value : values) {
        out.append(value);
    }
    return nb::tuple(out);
}

/// The key of what a string names.
/// @param named What `name_text` read.
/// @return `("file", ((path, size, mtime_ns), ...))`, `("table", file,
///         "schema.table", rows, schema, (blocks, edited row groups,
///         unwritten segments))`, or the content's key.
nb::object text_key(const Reading &named) {
    if (named.table) {
        const auto &table = *named.table;
        return nb::make_tuple("table", nb::str(table.file.c_str(), table.file.size()),
                              nb::str(table.qualified.c_str(), table.qualified.size()), named.rows,
                              schema_tuple(named.schema),
                              nb::make_tuple(int_tuple(named.storage.blocks),
                                             int_tuple(named.storage.edited_groups),
                                             named.storage.unwritten));
    }
    if (!named.files.empty()) {
        nb::list files;
        for (const auto &file : named.files) {
            files.append(nb::make_tuple(nb::str(file.path.c_str(), file.path.size()), file.size,
                                        file.mtime_ns));
        }
        return nb::make_tuple("file", nb::tuple(files));
    }
    return content_tuple(named.content);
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

/// Read a string or a path: what it names, read where it is.
/// @param con The session's connection.
/// @param text The string.
/// @param learning Whether the read is for learning.
/// @return The source.
std::unique_ptr<Source> read_text(const std::shared_ptr<duckdb::DuckDBPyConnection> &con,
                                  const Text &text, bool learning) {
    Reading named;
    {
        const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
        auto &connection = con->con.GetConnection();
        // The keys read the catalogue, the files and every row of what is
        // hashed: no Python object is touched meanwhile.
        const nb::gil_scoped_release release;
        named = name_text(connection, text, learning);
    }
    const nb::object py_con = nb::cast(con);
    nb::object relation = py_con.attr("sql")(nb::str(named.from.c_str(), named.from.size()));
    nb::object key = text_key(named);
    nb::object schema = schema_of(relation);
    if (named.warning) {
        warn(core::WarningKind::general, *named.warning);
    }
    return std::make_unique<Source>(std::move(relation), key, std::move(schema), key, nb::object(),
                                    nullptr, nullptr);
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
    if (!stream.empty()) {
        copy = copy_stream(connection, handle.Name(), stream);
    }
    const auto from =
        "SELECT * FROM " + (copy ? copy->table() : duckdb::SQLIdentifier::ToString(handle.Name()));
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

/// Read an object in place through duckdb-python's source registry, a stream
/// copied first, and key it by its content.
/// @param con The session's connection.
/// @param data The user's object.
/// @return The source.
std::unique_ptr<Source> read_object(const std::shared_ptr<duckdb::DuckDBPyConnection> &con,
                                    const nb::object &data) {
    auto handle = register_source(*con, data);
    // Asked before the lock, so no Python object is let go while it is held.
    const bool stream = is_stream(data);
    const bool relation_passed = !stream && is_relation(data);
    const auto kind = stream ? nb::cast<std::string>(nb::type_name(data.type())) : std::string();
    std::unique_ptr<StreamCopy> copy;
    const auto content = hash_object(*con, *handle, kind, relation_passed, copy);
    if (copy) {
        handle.reset(); // copied: the stream is the user's again
    }
    const auto name = copy ? copy->table() : handle->Name();
    const nb::object py_con = nb::cast(con);
    nb::object relation = py_con.attr("table")(nb::str(name.c_str(), name.size()));
    nb::object key = content_tuple(content);
    nb::object schema = schema_of(relation);
    return std::make_unique<Source>(std::move(relation), key, std::move(schema), key, nb::object(),
                                    std::move(handle), std::move(copy));
}

/// Read `data` in place and key it: a string or a path by what it names,
/// anything else by its content.
/// @param data The user's object.
/// @param learning Whether the read is for learning, which a table of a
///        database file edited in place warns of.
/// @return The source.
std::unique_ptr<Source> read(const nb::object &data, bool learning) {
    return guarded([&]() -> std::unique_ptr<Source> {
        const auto con = session().connection();
        refuse_busy(nb::cast(con));
        drop_pending();
        if (const auto text = text_of(data)) {
            return read_text(con, *text, learning);
        }
        return read_object(con, data);
    });
}

} // namespace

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
    m.def("read", &read, nb::arg("data"), nb::kw_only(), nb::arg("learning") = false,
          nb::sig("def read(data: object, *, learning: bool = False) -> Source"),
          "Read an input as DuckDB's Python reads it, in place, with its key;\n"
          "a string or a path as the table or file it names; a stream, which\n"
          "can be read only once, copied once.");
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
