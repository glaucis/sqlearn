/// @file
/// `read` and `Source`: an in-memory input registered through duckdb-python's
/// own machinery, read in place and keyed by its content.
#include "bindings/inputs.hpp"

#include "bindings/guard.hpp"
#include "bindings/session.hpp"
#include "core/error.hpp"
#include "session/session.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb_python/pyconnection/pyconnection.hpp"
#include "duckdb_python/pyconnection/seam.hpp"

#include <nanobind/nanobind.h>
// nanobind's type casters, which the bindings below use through templates,
// so no symbol of theirs is named here.
#include <nanobind/stl/string.h>     // IWYU pragma: keep
#include <nanobind/stl/unique_ptr.h> // IWYU pragma: keep

#include <atomic>
#include <cstddef>
#include <format>
#include <memory>
#include <string>
#include <utility>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// How many sources are alive, for the test that none leaks.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::size_t> live_sources{0};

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
        const auto con = session().connection();
        auto handle = register_source(*con, data);
        const auto &name = handle->Name();
        const nb::object py_con = nb::cast(con);
        nb::object relation = py_con.attr("table")(nb::str(name.c_str(), name.size()));

        session::ContentKey content{0, 0, {}};
        {
            const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
            auto &connection = con->con.GetConnection();
            const auto from = "SELECT * FROM " + duckdb::SQLIdentifier::ToString(name);
            // The hash reads every row: no Python object is touched meanwhile.
            const nb::gil_scoped_release release;
            content = session::content_key(connection, from);
        }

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
                                        nb::object(), std::move(handle));
    });
}

} // namespace

Source::Source(nb::object relation, nb::object key, nb::object schema, nb::object stable,
               nb::object origin, std::shared_ptr<duckdb::SourceHandle> handle)
    : relation_(std::move(relation)), key_(std::move(key)), schema_(std::move(schema)),
      stable_(std::move(stable)), origin_(std::move(origin)), handle_(std::move(handle)) {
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
          "Read an input as DuckDB's Python reads it, in place, with its key.");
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
                       "never kept alive by sqlearn.")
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
