/// @file
/// `read` and `Source`: an in-memory input registered through duckdb-python's
/// own machinery, read in place and keyed by its content; a stream copied once
/// into sqlearn's private database.
#include "bindings/inputs.hpp"

#include "bindings/guard.hpp"
#include "bindings/session.hpp"
#include "core/error.hpp"
#include "session/session.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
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

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <format>
#include <memory>
#include <mutex>
#include <string>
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

/// Register `data` in duckdb-python's source registry, through its own
/// replacement scan: every kind DuckDB's Python reads, and nothing else.
/// @param con The session's connection.
/// @param data The user's object.
/// @return The registration, which unregisters the name when dropped.
/// @throws core::UserError When DuckDB cannot read the object, with its reason.
std::shared_ptr<duckdb::SourceHandle> register_source(duckdb::DuckDBPyConnection &con,
                                                      const nb::object &data) {
    try {
        return duckdb::DuckDBPySeam::RegisterSource(con, data, std::string());
    } catch (const duckdb::Exception &e) {
        const duckdb::ErrorData error(e);
        if (error.Type() != duckdb::ExceptionType::INVALID_INPUT) {
            throw;
        }
        throw core::UserError(
            std::format("sqlearn cannot read the {} passed.",
                        nb::cast<std::string>(nb::type_name(data.type()))),
            error.RawMessage(),
            "Pass what DuckDB's Python reads: a pandas, Polars or Arrow object, a numpy array "
            "or a dict of them, a DuckDB relation, a table name or a file path.");
    }
}

/// Read `data` in place and key it by its content.
/// @param data The user's object.
/// @param learning Whether the read is for learning, which later kinds use.
/// @return The source.
std::unique_ptr<Source> read(const nb::object &data, bool learning) {
    return guarded([&]() -> std::unique_ptr<Source> {
        (void)learning; // the tables of database files use it (spec §4.3)
        drop_pending();
        const auto con = session().connection();
        auto handle = register_source(*con, data);
        // Asked before the lock, so no Python object is let go while it is held.
        const bool stream = is_stream(data);
        const auto kind =
            stream ? nb::cast<std::string>(nb::type_name(data.type())) : std::string();
        std::unique_ptr<StreamCopy> copy;
        session::ContentKey content{0, 0, {}};
        {
            const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
            auto &connection = con->con.GetConnection();
            if (stream) {
                copy = copy_stream(connection, handle->Name(), kind);
            }
            const auto from =
                "SELECT * FROM " +
                (copy ? copy->table() : duckdb::SQLIdentifier::ToString(handle->Name()));
            // The hash reads every row: no Python object is touched meanwhile.
            const nb::gil_scoped_release release;
            content = session::content_key(connection, from);
        }
        if (copy) {
            handle.reset(); // copied: the stream is the user's again
        }
        const auto name = copy ? copy->table() : handle->Name();
        const nb::object py_con = nb::cast(con);
        nb::object relation = py_con.attr("table")(nb::str(name.c_str(), name.size()));

        // The relation's own names and DuckDBPyTypes, paired as the old
        // `zip(relation.columns, relation.types)`.
        const nb::module_ builtins = nb::module_::import_("builtins");
        nb::object schema = builtins.attr("list")(
            builtins.attr("zip")(relation.attr("columns"), relation.attr("types")));
        nb::list described;
        for (const auto &[column, type] : content.schema) {
            described.append(nb::make_tuple(nb::str(column.c_str(), column.size()),
                                            nb::str(type.c_str(), type.size())));
        }
        // Every part is the content, so the key is the same in any process.
        nb::object key =
            nb::make_tuple("frame", content.rows, nb::int_(content.hash), nb::tuple(described));
        return std::make_unique<Source>(std::move(relation), key, std::move(schema), key,
                                        nb::object(), std::move(handle), std::move(copy));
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
          "a stream, which can be read only once, copied once.");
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
