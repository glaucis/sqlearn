/// @file
/// The read held open: the engine's reader (`feed::Reader`) kept on a
/// connection claimed from duckdb-python, each batch made numpy's matrix as it
/// is, or a data frame by DuckDB's converter on a cursor of the read's own.
#include "bindings/reading.hpp"

#include "bindings/feed.hpp"
#include "bindings/frames.hpp"
#include "bindings/guard.hpp"
#include "bindings/held.hpp"
#include "bindings/session.hpp"
#include "bindings/sigint.hpp"
#include "core/expects.hpp"
#include "feed/feed.hpp"
#include "query/query.hpp"

#include "duckdb/common/allocator.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/typedefs.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/column/column_data_collection_iterators.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_config.hpp"
#include "duckdb/main/connection.hpp"    // IWYU pragma: keep
#include "duckdb/main/user_settings.hpp" // IWYU pragma: keep
#include "duckdb_python/engine/connection.hpp"
#include "duckdb_python/pyconnection/pyconnection.hpp"
#include "duckdb_python/pyconnection/seam.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>
// nanobind's caster for the connection, which the calls below use through
// templates, so no symbol of it is named here.
#include <nanobind/stl/shared_ptr.h> // IWYU pragma: keep

#include <cstddef>
#include <cstdint>
#include <format>
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

using Rows = duckdb::ColumnDataCollection;

/// What the user may do when DuckDB runs out of memory while it computes a
/// batch: all but streaming, which it does already.
constexpr auto batch_fixes = std::span(query::memory_fixes).first<2>();

/// Copy the columns held after the features: the caller's row, what is kept
/// beside it, and the reader's count.
/// @param rows The batch held.
/// @param features How many features it holds.
/// @return They alone, in memory of their own.
duckdb::shared_ptr<Rows> aside_of(const Rows &rows, std::size_t features) {
    duckdb::vector<duckdb::LogicalType> types;
    duckdb::vector<duckdb::column_t> places;
    for (std::size_t at = features; at < rows.ColumnCount(); ++at) {
        types.push_back(rows.Types().at(at));
        places.push_back(at);
    }
    auto aside = duckdb::make_shared_ptr<Rows>(duckdb::Allocator::DefaultAllocator(), types);
    for (auto &chunk : rows.Chunks(places)) {
        aside->Append(chunk);
    }
    return aside;
}

} // namespace

OpenRead::OpenRead(const std::shared_ptr<duckdb::DuckDBPyConnection> &con, const std::string &sql,
                   Reading reading)
    : reading_(std::move(reading)) {
    SQ_EXPECTS(reading_.rows > 0);
    need_library(reading_.form);
    const RunLock run;
    refuse_busy(nb::cast(con));
    context_ = con->con.GetConnection().context;
    try {
        const InterruptWatch watch(*context_);
        watching(watch, [&] { open(*con, sql); });
        if (watch.tripped()) {
            watch.raise();
        }
    } catch (...) {
        // No destructor runs for a read never made.
        close();
        throw;
    }
}

OpenRead::~OpenRead() {
    close();
}

void OpenRead::close() noexcept {
    if (context_) {
        // DuckDB's threads may want the GIL while the query is closed.
        const nb::gil_scoped_release release;
        // In this order: the claim keeps every other call off the connection
        // until its query is closed, and holds a state of the context's.
        reader_.reset();
        claim_.reset();
        context_.reset();
    }
    converter_.reset();
}

void OpenRead::open(duckdb::DuckDBPyConnection &con, const std::string &sql) {
    // Waited for, unlike the claim, and held until the claim is.
    const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(con);
    auto &connection = con.con.GetConnection();
    const bool matrix = reading_.form == "numpy";
    if (!matrix) {
        converter_ = nb::cast(con.shared_from_this()).attr("cursor")();
        // The session's own settings, which a cursor does not take: `TimeZone`
        // is in the type a TIMESTAMPTZ is converted to.
        auto &own = *nb::cast<duckdb::DuckDBPyConnection &>(converter_).con.GetConnection().context;
        duckdb::ClientConfig::GetConfig(own).user_settings =
            duckdb::ClientConfig::GetConfig(*context_).user_settings;
    }
    claim_.emplace(*context_);
    // Not on `con`, which a claim refuses to its holder too.
    const RunConnection marked(scope());
    const nb::gil_scoped_release release;
    stop_if_interrupted();
    std::vector<std::string> aside{reading_.row};
    aside.insert(aside.end(), reading_.beside.begin(), reading_.beside.end());
    reader_ = std::make_unique<feed::Reader>(connection, sql, reading_.features, aside,
                                             matrix ? feed::Features::matrix : feed::Features::held,
                                             batch_fixes);
}

std::optional<feed::Taken> OpenRead::fetch() {
    const RunLock run;
    const InterruptWatch watch(*context_);
    auto taken = watching(watch, [&] {
        const RunConnection marked(scope());
        const nb::gil_scoped_release release;
        // One that came since the watch began, before DuckDB computes.
        stop_if_interrupted();
        return reader_->next(reading_.rows);
    });
    if (watch.tripped()) {
        watch.raise();
    }
    return taken;
}

std::optional<Batch> OpenRead::next() {
    SQ_EXPECTS(!failed_);
    if (!context_) {
        return std::nullopt;
    }
    try {
        auto taken = fetch();
        if (!taken) {
            close();
            return std::nullopt;
        }
        duckdb::shared_ptr<Rows> held(std::move(taken->aside));
        if (reading_.form == "numpy") {
            return Batch{.features = numpy_matrix(std::move(taken->features)),
                         .rows = std::move(held)};
        }
        return framed(std::move(held));
    } catch (...) {
        failed_ = true;
        close();
        throw;
    }
}

Batch OpenRead::framed(duckdb::shared_ptr<Rows> rows) const {
    // Named by place, as `frame_query` names them, so no name of the user's
    // meets another.
    FrameQuery query;
    query.features = reading_.features;
    duckdb::vector<duckdb::Identifier> names;
    std::string items;
    const auto &types = reader_->types();
    for (std::size_t at = 0; at < reading_.features.size(); ++at) {
        const auto name = std::format("x{}", at);
        auto text = text_of(reading_.features.at(at), types.at(at).second);
        items += at == 0 ? "" : ", ";
        // Plain text, as `frame_query` makes it.
        items += text && !text->declared ? std::format("CAST({0} AS VARCHAR) AS {0}", name) : name;
        if (text) {
            query.texts.push_back(*std::move(text));
        }
        names.emplace_back(name);
    }
    names.emplace_back("row");
    for (std::size_t at = 0; at < reading_.beside.size(); ++at) {
        names.emplace_back(std::format("beside{}", at));
    }
    names.emplace_back("count");
    Batch batch{.features = nb::object(), .rows = aside_of(*rows, reading_.features.size())};
    nb::object held;
    {
        // Kept until the rows are read; dropped, the name is forgotten.
        const auto handle = held_source(*context_, std::move(rows), std::move(names));
        query.sql = std::format("SELECT {} FROM {} ORDER BY \"count\" ASC",
                                items.empty() ? "0 AS nothing" : items,
                                duckdb::SQLQuotedIdentifier::ToString(handle->Name()));
        held = frame_rows(converter_, query, reading_.form, batch_fixes);
    }
    // A batch's own lists: what it adds is not kept for the next.
    const auto categories = nb::steal<nb::dict>(PyDict_Copy(reading_.categories.ptr()));
    if (!categories.is_valid()) {
        throw nb::python_error();
    }
    try {
        batch.features =
            frame_of(std::move(held), query, reading_.form, std::string(), categories).features;
    } catch (const nb::python_error &error) {
        refuse_duckdbs(error, batch_fixes);
        throw;
    }
    return batch;
}

std::unique_ptr<duckdb::engine::CallbackScope> OpenRead::scope() const {
    SQ_EXPECTS(context_ != nullptr);
    return std::make_unique<duckdb::engine::CallbackScope>(*context_);
}

namespace {

/// Return a batch's own row numbers, for the tests.
/// @param rows The batch's rows.
/// @return A list of int.
nb::list listed(const Rows &rows) {
    nb::list numbers;
    for (auto &chunk : rows.Chunks()) {
        for (std::size_t at = 0; at < chunk.size(); ++at) {
            numbers.append(chunk.GetValue(0, at).GetValue<std::int64_t>());
        }
    }
    return numbers;
}

/// Read a relation in batches, giving each to a function as a model's method:
/// the tests' seam.
/// @param relation A `duckdb.DuckDBPyRelation` of the session's connection.
/// @param form The form.
/// @param columns The features' names, a list of str.
/// @param row The column numbering the rows, integers.
/// @param rows A batch's rows.
/// @param call Given the features and the list of row numbers; refusals name it
///        `Model.predict`.
/// @param categories Lists of categories known, or None.
/// @param after Called with nothing after `call`, by a method around it that
///        refusals name `Model.partial_fit`, or None.
void read_batches(const nb::object &relation, const std::string &form, const nb::list &columns,
                  const std::string &row, std::size_t rows, const nb::object &call,
                  const nb::object &categories, const nb::object &after) {
    guarded([&] {
        Reading reading{.features = {},
                        .row = row,
                        .beside = {},
                        .form = form,
                        .categories = known_categories(categories),
                        .rows = rows};
        for (const nb::handle column : columns) {
            reading.features.push_back(utf8(column, "column name"));
        }
        const auto sql = utf8(relation.attr("sql_query")(), "query");
        OpenRead read(session().connection(), sql, std::move(reading));
        while (const auto batch = read.next()) {
            const auto run = [&] {
                return read.model_runs("Model.predict",
                                       [&] { return call(batch->features, listed(*batch->rows)); });
            };
            if (after.is_none()) {
                (void)run();
                continue;
            }
            (void)read.model_runs("Model.partial_fit", [&] {
                (void)run();
                return after();
            });
        }
    });
}

} // namespace

void add_reading(nb::module_ &m) {
    m.def("_read_batches_for_test", &read_batches, nb::arg("relation"), nb::arg("feed"),
          nb::arg("columns"), nb::arg("row"), nb::arg("rows"), nb::arg("call"),
          nb::arg("categories").none() = nb::none(), nb::arg("after").none() = nb::none(),
          "Read a relation in batches, call given each one's features and row numbers.");
}

} // namespace sq::bindings
