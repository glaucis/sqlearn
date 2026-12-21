/// @file
/// The hand-over in Python: the prepared query run once on the session's
/// connection by the engine (`feed::take`), its matrix given to numpy with
/// the memory it is in, and its target turned into an array by DuckDB's own
/// conversion; or the query run by duckdb-python and made a frame
/// (`frames.hpp`). Every rule is the engine's: the bindings read what Python
/// holds, keep the locks and convert.
#include "bindings/feed.hpp"

#include "session/session.hpp"

// After the session's own header, which declares DuckDB's classes ahead (as
// bindings/session.cpp).
#include "bindings/frames.hpp"
#include "bindings/guard.hpp"
#include "bindings/session.hpp"
#include "bindings/sigint.hpp"
#include "compose/compose.hpp"
#include "core/error.hpp"
#include "feed/feed.hpp"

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
#include <unordered_set>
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

/// The feature and target columns asked for.
struct Asked {
    std::vector<std::string> features;
    std::vector<std::string> target; ///< its name, or nothing
    std::string shown;               ///< what a refusal calls the target
};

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
        refuse_duckdbs(nb::cast(con), error);
        throw;
    }
}

/// Refuse a form whose library is missing, before anything runs.
/// @param form The form.
/// @throws core::Error When it is no form handed over whole.
/// @throws core::UserError Naming the library and how to install it.
void need_library(const std::string &form) {
    const auto need = [&form](std::string_view module, std::string why) {
        need_module(module, std::format("feed='{}'", form), std::move(why), "feed");
    };
    if (form == "numpy") {
        need("numpy", "the model is given its rows as numpy arrays.");
    } else if (form == "pandas") {
        need("pandas", "the model is given its rows as a pandas DataFrame.");
    } else if (form == "polars") {
        need("polars", "the model is given its rows as a Polars DataFrame.");
        need("pyarrow", "DuckDB makes a Polars DataFrame through pyarrow.");
    } else if (form == "arrow") {
        need("pyarrow", "the model is given its rows as a pyarrow Table.");
    } else {
        throw core::Error(std::format("the hand-over was asked for '{}'", form),
                          "it gives every row at once, as numpy, pandas, polars or arrow; the "
                          "stream is read in batches",
                          core::report_line());
    }
}

/// Read the columns a hand-over is asked for.
/// @param form The form.
/// @param columns The features' names, a list of str.
/// @param target The target's name, or None.
/// @param named What a refusal calls the target; None for its name.
/// @return Them.
/// @throws core::Error When a frame is asked for a feature twice: it holds a
///         name once.
Asked asked_for(const std::string &form, const nb::list &columns, const nb::object &target,
                const nb::object &named) {
    Asked asked;
    asked.features.reserve(columns.size());
    std::unordered_set<std::string> seen;
    for (const nb::handle column : columns) {
        asked.features.push_back(utf8(column, "column name"));
        if (!seen.insert(asked.features.back()).second && form != "numpy") {
            throw core::Error(std::format("the hand-over was asked for the feature '{}' twice",
                                          asked.features.back()),
                              "a data frame holds each name once", core::report_line());
        }
    }
    if (!target.is_none()) {
        asked.target.push_back(utf8(target, "column name"));
        asked.shown = asked.target.front();
    }
    if (!named.is_none()) {
        asked.shown = utf8(named, "target's name");
    }
    return asked;
}

/// Check that a frame's rows fit in memory and write its query. The GIL must
/// be held; it is let go while DuckDB runs, and the connection's lock is held
/// no longer than that.
/// @param con The session's connection.
/// @param sql The query.
/// @param form "pandas", "polars" or "arrow".
/// @param asked The columns.
/// @param room The memory budget, and whose the connection is.
/// @return The query that gives the rows.
/// @throws core::UserError When it is refused.
FrameQuery checked_query(const PyConnection &con, const std::string &sql, const std::string &form,
                         const Asked &asked, const Room &room) {
    const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
    auto &connection = con->con.GetConnection();
    const RunConnection marked(*con);
    const nb::gil_scoped_release release;
    // Only the refusal: the frame makes its own room.
    [[maybe_unused]] const auto size = session::check(connection, sql, asked.features, asked.target,
                                                      form, room.budget, room.users);
    stop_if_interrupted();
    auto query = frame_query(connection, sql, form, asked.features, asked.target);
    stop_if_interrupted();
    return query;
}

/// Run `work` on the session's connection as a run of sqlearn's: with its
/// turn, the budget read anew and a Ctrl-C raised as the user's.
/// @param con The connection.
/// @param work Given the budget read.
/// @return What `work` returns.
template <typename Work> auto on_its_turn(const PyConnection &con, const Work &work) {
    const RunLock run;
    // Read once this has its turn: the budget or the limit may have changed
    // while it waited, by the user's hook or another thread. Warned of before,
    // not again.
    const Room room = room_of(con);
    // A Ctrl-C while DuckDB runs is the user's interrupt, whatever
    // DuckDB's error then says (#126, #130).
    const InterruptWatch watch(*con->con.GetConnection().context);
    auto done = watching(watch, [&] { return work(room); });
    if (watch.tripped()) {
        // A Ctrl-C after the last statement: the user's interrupt all
        // the same.
        watch.raise();
    }
    return done;
}

/// Hand a query's rows over as numpy.
/// @param con The session's connection.
/// @param sql The query.
/// @param asked The columns.
/// @return `(X, y, {})`: a matrix has no categories.
nb::tuple as_numpy(const PyConnection &con, const std::string &sql, const Asked &asked) {
    return on_its_turn(con, [&](const Room &room) {
        auto taken = taken_from(con, sql, asked.features, asked.target, asked.shown, room);
        nb::object y = asked.target.empty() ? nb::none() : numpy_target(con, taken);
        return nb::make_tuple(numpy_matrix(std::move(taken.features)), y, nb::dict());
    });
}

/// Hand a query's rows over as pandas, Polars or Arrow.
/// @param con The session's connection.
/// @param sql The query.
/// @param form The form.
/// @param asked The columns.
/// @param known The lists of categories known.
/// @return `(X, y, categories)`, the last each text feature's list.
nb::tuple as_frame(const PyConnection &con, const std::string &sql, const std::string &form,
                   const Asked &asked, const nb::dict &known) {
    FrameQuery query;
    nb::object rows = on_its_turn(con, [&](const Room &room) {
        query = checked_query(con, sql, form, asked, room);
        return frame_rows(nb::cast(con), query, form);
    });
    nb::dict categories;
    for (const Text &feature : query.texts) {
        const nb::str name(feature.name.data(), feature.name.size());
        if (known.contains(name)) {
            categories[name] = known[name];
        }
    }
    // The turn is over: the libraries' own Python runs from here.
    try {
        Framed made = frame_of(std::move(rows), query, form, asked.shown, categories);
        return nb::make_tuple(made.features, made.target.is_valid() ? made.target : nb::none(),
                              categories);
    } catch (const nb::python_error &error) {
        if (error.matches(nb::module_::import_("duckdb").attr("Error"))) {
            const RunLock run;
            refuse_duckdbs(nb::cast(con), error);
        }
        throw;
    }
}

/// Hand a relation's rows to a model: its features and its target, from one
/// run of its query. A private seam for the pipeline and the tests.
/// @param relation A `duckdb.DuckDBPyRelation` of the session's connection.
/// @param form The form: "numpy", "pandas", "polars" or "arrow".
/// @param columns The features' names, a list of str.
/// @param target The target's name, or None.
/// @param named What a refusal calls the target, and what its series is
///        called; None for its name.
/// @param categories Lists of categories known, by text feature, as an earlier
///        hand-over gave them; None for none. Not changed.
/// @return `(X, y, categories)`, y None without a target; the last a dict of
///         each text feature's list, the known values first, empty for numpy.
nb::tuple hand_over(const nb::object &relation, const std::string &form, const nb::list &columns,
                    const nb::object &target, const nb::object &named,
                    const nb::object &categories) {
    return guarded([&] {
        need_library(form);
        const Asked asked = asked_for(form, columns, target, named);
        const nb::dict known = known_categories(categories);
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
        // Between the two turns: the user's own hook may run sqlearn, here or
        // on a thread it waits for.
        warn_if_over_half(room);
        return form == "numpy" ? as_numpy(con, sql, asked) : as_frame(con, sql, form, asked, known);
    });
}

} // namespace

void add_feed(nb::module_ &m) {
    m.def("_hand_over", &hand_over, nb::arg("relation"), nb::arg("feed"), nb::arg("columns"),
          nb::arg("target").none(), nb::arg("named").none() = nb::none(),
          nb::arg("categories").none() = nb::none(),
          "Hand a relation's features and target to a model, as (X, y, categories).");
}

} // namespace sq::bindings
