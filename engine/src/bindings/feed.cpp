/// @file
/// The hand-over in Python: the prepared query run once on the session's
/// connection by the engine (`feed::take`), its matrix given to numpy with
/// the memory it is in, and its target turned into an array by DuckDB's own
/// conversion. Every rule is the engine's: the bindings read what Python
/// holds, keep the locks and convert.
#include "bindings/feed.hpp"

#include "session/session.hpp"

// After the session's own header, which declares DuckDB's classes ahead (as
// bindings/session.cpp).
#include "bindings/guard.hpp"
#include "bindings/session.hpp"
#include "bindings/sigint.hpp"
#include "compose/compose.hpp"
#include "core/error.hpp"
#include "feed/feed.hpp"
#include "query/query.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/optionally_owned_ptr.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/parser/tableref/column_data_ref.hpp"
#include "duckdb_python/pyconnection/pyconnection.hpp"
#include "duckdb_python/pyconnection/seam.hpp"

#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
// nanobind's caster for the connection, which the calls below use through
// templates, so no symbol of it is named here.
#include <nanobind/stl/shared_ptr.h> // IWYU pragma: keep

#include <format>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

using PyConnection = std::shared_ptr<duckdb::DuckDBPyConnection>;

/// Stop when a Ctrl-C came: DuckDB forgets one that arrives between two
/// statements, or before a bound one starts, so it is asked after each.
/// @throws duckdb::InterruptException When one did; `watching` raises it as
///         the user's.
void stop_if_interrupted() {
    if (compose::interrupt_requested()) {
        throw duckdb::InterruptException();
    }
}

/// Run the query and take its rows: refused first when a feature is no
/// number or the rows would not fit in memory. The GIL must be held; it is
/// let go while DuckDB runs, and the connection's lock is held no longer
/// than that.
/// @param con The session's connection.
/// @param sql The query.
/// @param columns The features' names.
/// @param aside The target's name, or nothing.
/// @param target What the refusal of a missing target calls it.
/// @param room The memory budget, and whose the connection is.
/// @return The matrix, and the target set aside.
/// @throws core::UserError When it is refused.
feed::Taken taken_from(const PyConnection &con, const std::string &sql,
                       std::span<const std::string> columns, std::span<const std::string> aside,
                       const std::string &target, const Room &room) {
    const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
    auto &connection = con->con.GetConnection();
    const RunConnection marked(*con);
    const nb::gil_scoped_release release;
    feed::refuse_not_numbers(connection, sql, columns);
    stop_if_interrupted();
    const auto size =
        session::check(connection, sql, columns, aside, "numpy", room.budget, room.users);
    stop_if_interrupted();
    auto taken = feed::take(connection, sql, columns, aside, size.rows);
    stop_if_interrupted();
    if (!aside.empty()) {
        feed::refuse_missing_target(taken, target);
    }
    return taken;
}

/// Give a matrix to numpy, which owns its memory from then on: no value is
/// copied. The GIL must be held.
/// @param matrix The matrix.
/// @return The array: float64, row-major, writable.
nb::object numpy_matrix(feed::Matrix matrix) {
    auto values = std::make_unique<std::vector<double>>(std::move(matrix.values));
    double *const data = values->data();
    const nb::capsule owner(values.get(), [](void *held) noexcept {
        const std::unique_ptr<std::vector<double>> dropped(
            static_cast<std::vector<double> *>(held));
    });
    // The capsule's now: until it was made, a failure freed it here.
    [[maybe_unused]] const auto *const handed = values.release();
    return nb::cast(nb::ndarray<nb::numpy, double, nb::ndim<2>, nb::c_contig>(
        data, {matrix.rows, matrix.columns}, owner));
}

/// Refuse DuckDB's Python error raised while the target is read back by the
/// rule of the matrix's (`query::refuse`): running out of memory, or DuckDB's
/// internal error; anything else returns. Read by its type; its text is only
/// shown. The GIL must be held and the connection's lock not.
/// @param con The session's connection.
/// @param error The error.
/// @throws core::UserError When DuckDB ran out of memory.
/// @throws core::Error When it is DuckDB's internal error.
void refuse_reading_back(const PyConnection &con, const nb::python_error &error) {
    const nb::module_ duckdb_module = nb::module_::import_("duckdb");
    auto type = duckdb::ExceptionType::INVALID;
    if (error.matches(duckdb_module.attr("OutOfMemoryException"))) {
        type = duckdb::ExceptionType::OUT_OF_MEMORY;
    } else if (error.matches(duckdb_module.attr("InternalException"))) {
        type = duckdb::ExceptionType::INTERNAL;
    } else {
        return;
    }
    // `ErrorData` writes the error's kind before its message again.
    const std::string kind = duckdb::Exception::ExceptionTypeToString(type) + " Error: ";
    std::string message = printable(nb::str(error.value()));
    if (message.starts_with(kind)) {
        message.erase(0, kind.size());
    }
    const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
    query::refuse(con->con.GetConnection(), duckdb::ErrorData(type, message), std::string(),
                  query::memory_fixes);
}

/// Return the target as DuckDB's `fetchnumpy` gives it, its rows in the
/// matrix's order: read in the order of their numbers, since DuckDB may
/// shuffle rows held (`feed::Taken::aside`), ascending whatever the user's
/// `default_order`. The GIL must be held and the connection's lock not:
/// duckdb-python runs the query and takes both itself.
/// @param con The session's connection.
/// @param taken What was taken, the target alone set aside; its rows are
///        moved out.
/// @return The array, never masked: no value is missing.
/// @throws core::UserError When DuckDB runs out of memory putting them in
///         order.
/// @throws core::Error When DuckDB fails with an internal error.
nb::object numpy_target(const PyConnection &con, feed::Taken &taken) {
    // Shared, as DuckDB copies rows it owns alone at each lookup.
    const duckdb::shared_ptr<duckdb::ColumnDataCollection> rows(std::move(taken.aside));
    const duckdb::vector<duckdb::Identifier> names{duckdb::Identifier("target"),
                                                   duckdb::Identifier(taken.row)};
    // Kept until the rows are read; dropped, the name is forgotten.
    std::shared_ptr<duckdb::SourceHandle> handle;
    {
        const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
        handle = duckdb::DuckDBPySeam::RegisterTableRef(
            *con->con.GetConnection().context,
            duckdb::make_uniq<duckdb::ColumnDataRef>(
                duckdb::optionally_owned_ptr<duckdb::ColumnDataCollection>(rows), names),
            std::string());
    }
    const auto sql = std::format("SELECT target FROM {} ORDER BY {} ASC",
                                 duckdb::SQLQuotedIdentifier::ToString(handle->Name()),
                                 duckdb::SQLQuotedIdentifier::ToString(taken.row));
    try {
        const nb::object relation = nb::cast(con).attr("sql")(nb::str(sql.c_str(), sql.size()));
        return relation.attr("fetchnumpy")().attr("get")("target");
    } catch (const nb::python_error &error) {
        refuse_reading_back(con, error);
        throw;
    }
}

/// Hand a relation's rows to a model: its features and its target, from one
/// run of its query. A private seam for the pipeline and the tests.
/// @param relation A `duckdb.DuckDBPyRelation` of the session's connection.
/// @param form The form: "numpy".
/// @param columns The features' names, a list of str.
/// @param target The target's name, or None.
/// @param named What a refusal calls the target; None for its name.
/// @return `(X, y)`, y None without a target.
nb::tuple hand_over(const nb::object &relation, const std::string &form, const nb::list &columns,
                    const nb::object &target, const nb::object &named) {
    return guarded([&] {
        if (form != "numpy") {
            throw core::Error(std::format("the hand-over was asked for '{}'", form),
                              "only numpy's form is built so far, so its caller must not ask for "
                              "another",
                              core::report_line());
        }
        need_module("numpy", "feed='numpy'", "the model is given its rows as numpy arrays.",
                    "feed");
        std::vector<std::string> features;
        features.reserve(columns.size());
        for (const nb::handle column : columns) {
            features.push_back(utf8(column, "column name"));
        }
        std::vector<std::string> aside;
        if (!target.is_none()) {
            aside.push_back(utf8(target, "column name"));
        }
        std::string shown;
        if (!named.is_none()) {
            shown = utf8(named, "target's name");
        } else if (!aside.empty()) {
            shown = aside.front();
        }

        // Written by duckdb's Python, which does not touch the connection.
        const auto sql = utf8(relation.attr("sql_query")(), "query");
        PyConnection con;
        Room room;
        {
            // Another run may have the connection: waited for.
            const RunLock reading;
            con = session().connection();
            room = room_of(con);
        }
        // Between the two: the user's own hook may run sqlearn, here or on a
        // thread it waits for.
        warn_if_over_half(room);
        const RunLock run;
        // Read again: the budget or the limit may have changed while this
        // waited, by the hook or another thread. Warned of above, not again.
        room = room_of(con);
        // A Ctrl-C while DuckDB runs is the user's interrupt, whatever
        // DuckDB's error then says (#126, #130).
        const InterruptWatch watch(*con->con.GetConnection().context);
        nb::tuple handed = watching(watch, [&] {
            auto taken = taken_from(con, sql, features, aside, shown, room);
            nb::object y = aside.empty() ? nb::none() : numpy_target(con, taken);
            return nb::make_tuple(numpy_matrix(std::move(taken.features)), y);
        });
        if (watch.tripped()) {
            // A Ctrl-C after the last statement: the user's interrupt all
            // the same.
            watch.raise();
        }
        return handed;
    });
}

} // namespace

void add_feed(nb::module_ &m) {
    m.def("_hand_over", &hand_over, nb::arg("relation"), nb::arg("feed"), nb::arg("columns"),
          nb::arg("target").none(), nb::arg("named").none() = nb::none(),
          "Hand a relation's features and target to a model, as (X, y).");
}

} // namespace sq::bindings
