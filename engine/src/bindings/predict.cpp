/// @file
/// Predicting in batches: the rows read on the session's connection
/// (`OpenRead`), each batch's answers read (`answers_of`) and kept
/// (`feed::Predictions`) before the next, on a connection of their own.
#include "bindings/predict.hpp"

#include "bindings/answers.hpp"
#include "bindings/feed.hpp"
#include "bindings/frames.hpp"
#include "bindings/guard.hpp"
#include "bindings/owned_table.hpp"
#include "bindings/reading.hpp"
#include "bindings/session.hpp"
#include "bindings/sigint.hpp"
#include "bindings/turn.hpp"
#include "core/error.hpp"
#include "feed/front.hpp"
#include "feed/predictions.hpp"
#include "feed/tables.hpp"
#include "query/query.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp" // IWYU pragma: keep
#include "duckdb/main/external_dependencies.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/qualified_name.hpp"
#include "duckdb/parser/tableref/basetableref.hpp"
#include "duckdb/transaction/transaction_context.hpp"
#include "duckdb_python/pyconnection/pyconnection.hpp"
#include "duckdb_python/pyconnection/seam.hpp"

#include <nanobind/nanobind.h>
// nanobind's type casters, which the bindings below use through templates, so
// no symbol of theirs is named here.
#include <nanobind/stl/shared_ptr.h> // IWYU pragma: keep
#include <nanobind/stl/string.h>     // IWYU pragma: keep
#include <nanobind/stl/unique_ptr.h> // IWYU pragma: keep
#include <nanobind/stl/vector.h>     // IWYU pragma: keep

#include <atomic>
#include <cstddef>
#include <format>
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <string_view> // IWYU pragma: keep
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

using PyConnection = std::shared_ptr<duckdb::DuckDBPyConnection>;

/// How many predictions are alive, for the test that none leaks.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::size_t> live_predictions{0};

/// The rows of a batch.
constexpr std::size_t batch_rows = 65'536;

/// What keeps a table while anything reads it by its registered name: DuckDB
/// copies the reference holding this into every query and view.
class KeptTable : public duckdb::DependencyItem {
public:
    /// Keep a table.
    /// @param table It.
    explicit KeptTable(std::shared_ptr<OwnedTable> table) : table_(std::move(table)) {}

private:
    std::shared_ptr<OwnedTable> table_;
};

/// Predictions being made, worked on and dropped without the GIL, as DuckDB
/// works.
class Keeping {
public:
    /// Make them.
    /// @param database The user's instance.
    /// @param method The model's method, as a refusal names it.
    Keeping(duckdb::DatabaseInstance &database, const std::string &method) {
        const nb::gil_scoped_release release;
        kept_ = std::make_unique<feed::Predictions>(database, method);
        // Every object of a batch is looked at for its type, not DuckDB's
        // thousand: a value the sample missed would fail to convert.
        const auto set = kept_->connection().Query(
            std::format("SET SESSION pandas_analyze_sample = {}", batch_rows));
        if (set->HasError()) {
            query::refuse_apart_from_data(set->GetErrorObject(), query::memory_fixes);
            set->GetErrorObject().Throw();
        }
    }
    Keeping(const Keeping &) = delete;
    Keeping(Keeping &&) = delete;
    Keeping &operator=(const Keeping &) = delete;
    Keeping &operator=(Keeping &&) = delete;
    ~Keeping() {
        const nb::gil_scoped_release release;
        kept_.reset();
    }

    /// Run work on them as the user may stop it: a Ctrl-C interrupts their
    /// connection, and is raised as theirs.
    /// @param work Given the predictions, without the GIL.
    /// @return What it returns.
    template <typename Work> auto run(const Work &work) {
        feed::Predictions &kept = *kept_;
        return interruptibly(*kept.connection().context, [&] {
            const nb::gil_scoped_release release;
            return work(kept);
        });
    }

    /// Give the table away, with no query.
    /// @return Its hold.
    std::shared_ptr<OwnedTable> release() { return std::make_shared<OwnedTable>(kept_->release()); }

private:
    std::unique_ptr<feed::Predictions> kept_; ///< never null, till it is dropped
};

/// Refuse to predict inside the user's transaction.
/// @param context The connection, held by the caller.
/// @throws core::UserError When it is in one.
void refuse_transaction(duckdb::ClientContext &context) {
    if (!context.transaction.IsAutoCommit()) {
        throw core::UserError(
            "sqlearn cannot predict inside an open transaction.",
            "The predictions are kept on another connection, so the transaction might not see "
            "them.",
            "commit the transaction first (con.commit()), or roll it back, then predict.");
    }
}

/// What predicting is asked for.
struct Asked {
    std::string sql;                   ///< the prepared rows
    std::vector<std::string> features; ///< their features' names
    std::string row;                   ///< the column numbering them
    nb::object front;                  ///< the relation of the columns handed back, or None
    nb::object estimator;              ///< the user's model
    std::string form;                  ///< the form it takes
    nb::dict categories;               ///< the lists of categories known
    std::size_t rows = 0;              ///< a batch's rows
    Method method;
};

/// Read what predicting is asked for, and refuse what sqlearn never asks.
Asked asked_for(const nb::object &relation, const nb::list &columns, const std::string &row,
                const nb::object &model, const std::string &method, const nb::object &categories,
                const nb::object &front, std::size_t rows) {
    if (method != "predict" && method != "predict_proba") {
        throw core::Error(std::format("sqlearn was asked to predict with '{}'", method),
                          "it reads what predict and predict_proba return", core::report_line());
    }
    Asked asked;
    for (const nb::handle column : columns) {
        asked.features.push_back(utf8(column, "column name"));
    }
    asked.row = row;
    asked.estimator = model.attr("estimator");
    asked.form = nb::cast<std::string>(model.attr("feed"));
    if (asked.form == "stream") {
        asked.form = "numpy"; // what its batches are trained on
    }
    need_library(asked.form);
    asked.categories = known_categories(categories);
    asked.method = {.name = method,
                    .shown = std::format("{}.{}", type_kind(asked.estimator), method),
                    .probabilities = method == "predict_proba"};
    asked.sql = utf8(relation.attr("sql_query")(), "query");
    asked.front = front;
    asked.rows = rows;
    return asked;
}

/// Read a model's method, which may be a property: the model's own code, run
/// before anything is read, with no lock held.
nb::object method_of(const Asked &asked) {
    const InsideRun inside(asked.method.shown);
    try {
        nb::object call = asked.estimator.attr(asked.method.name.c_str());
        refuse_models_reentry(asked.method.shown, nullptr);
        return call;
    } catch (const nb::python_error &error) {
        refuse_models_reentry(asked.method.shown, &error);
        throw;
    }
}

/// Give a model every batch of the rows and keep its answers. The read ends
/// here, whatever ends it, before the predictions are dropped or handed on.
/// @param con The session's connection.
/// @param context Its context.
/// @param asked What is asked.
/// @param call The model's method.
/// @param keeping The predictions.
/// @return The rows' numbers, looked at.
feed::RowNumbers predict_batches(const PyConnection &con, duckdb::ClientContext &context,
                                 const Asked &asked, const nb::object &call, Keeping &keeping) {
    feed::RowNumbers numbers;
    std::optional<std::size_t> classes;
    // What the model returns is registered on it: `con` is busy with the read.
    const nb::object cursor = nb::cast(con).attr("cursor")();
    auto &registrar = nb::cast<duckdb::DuckDBPyConnection &>(cursor);
    OpenRead read(con, asked.sql,
                  {.features = asked.features,
                   .row = asked.row,
                   .form = asked.form,
                   .categories = asked.categories,
                   .rows = asked.rows});
    // Again: another thread may have begun one before the read claimed it.
    refuse_transaction(context);
    while (auto batch = read.next()) {
        numbers.add(*batch->rows);
        // All of it as the model's: DuckDB may run its objects' own code while
        // it reads the answers, which are gone before the next batch.
        (void)read.model_runs(asked.method.shown, [&] {
            const nb::object returned = call(std::move(batch->features));
            const Answers answers =
                answers_of(returned, batch->rows->Count(), asked.method, registrar);
            check_classes(asked.method, classes.value_or(answers.outputs.size()),
                          answers.outputs.size());
            classes = answers.outputs.size();
            keeping.run([&](feed::Predictions &kept) {
                kept.append(*batch->rows, answers.from, answers.outputs);
            });
            return true;
        });
    }
    return numbers;
}

/// Copy the columns to hand back first. Called with sqlearn's turn and the GIL.
/// @param con The session's connection.
/// @param asked What is asked.
/// @return Their copy.
FrontColumns front_columns(duckdb::DuckDBPyConnection &con, const Asked &asked) {
    FrontColumns front;
    const nb::object columns = asked.front.attr("columns");
    for (const nb::handle column : columns) {
        auto name = utf8(column, "column name");
        if (!duckdb::StringUtil::CIEquals(name, asked.row)) {
            front.names.push_back(std::move(name));
        }
    }
    const auto sql = utf8(asked.front.attr("sql_query")(), "query");
    std::unique_ptr<feed::FeedTable> table;
    {
        const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(con);
        auto &connection = con.con.GetConnection();
        const RunConnection marked(con);
        const nb::gil_scoped_release release;
        table = feed::copy_front(connection, sql, asked.row, front.names);
    }
    front.table = std::make_shared<OwnedTable>(std::move(table));
    return front;
}

/// Predict a relation's rows in batches.
/// @param asked What is asked.
/// @return The predictions.
std::unique_ptr<Predicted> predicted(const Asked &asked) {
    {
        // The tables whose drop failed, each tried once more.
        const nb::gil_scoped_release release;
        feed::drop_pending();
    }
    PyConnection con;
    {
        // Another run may have the connection: waited for.
        const RunLock reading;
        con = session().connection();
    }
    duckdb::shared_ptr<duckdb::ClientContext> context;
    const FrontColumns front = on_its_turn(con, [&] {
        context = con->con.GetConnection().context;
        refuse_transaction(*context);
        return asked.front.is_none() ? FrontColumns() : front_columns(*con, asked);
    });
    const nb::object call = method_of(asked);
    Keeping keeping(*context->db, asked.method.shown);
    const feed::RowNumbers numbers = predict_batches(con, *context, asked, call, keeping);
    std::vector<std::string> outputs;
    keeping.run([&](feed::Predictions &kept) {
        numbers.check(kept.connection(), kept.table());
        outputs = kept.outputs();
        if (front.table) {
            feed::check_front(kept.connection(), front.table->name(), front.names, kept.table(),
                              outputs);
        }
    });
    return std::make_unique<Predicted>(nb::cast(con), keeping.release(), std::move(outputs), front);
}

/// Register a table under a name that keeps it, for a relation to read.
/// @param context The connection's.
/// @param table The table.
/// @return The registration, which the relation holds.
std::shared_ptr<duckdb::SourceHandle> kept_source(duckdb::ClientContext &context,
                                                  const std::shared_ptr<OwnedTable> &table) {
    // Not a subquery: duckdb-python then refuses to write a view over it into
    // a database file, which would outlive the table.
    auto reference = duckdb::make_uniq<duckdb::BaseTableRef>();
    reference->SetQualifiedName(duckdb::QualifiedName::Parse(table->name()));
    reference->external_dependency = duckdb::make_shared_ptr<duckdb::ExternalDependency>();
    reference->external_dependency->AddDependency("sqlearn",
                                                  duckdb::make_shared_ptr<KeptTable>(table));
    return duckdb::DuckDBPySeam::RegisterTableRef(context, std::move(reference), std::string());
}

} // namespace

Predicted::Predicted(nb::object con, std::shared_ptr<OwnedTable> table,
                     std::vector<std::string> outputs, FrontColumns front)
    : con_(std::move(con)), table_(std::move(table)), outputs_(std::move(outputs)),
      front_(std::move(front)) {
    ++live_predictions;
}

Predicted::~Predicted() {
    --live_predictions;
}

nb::object Predicted::relation() const {
    const auto con = nb::cast<PyConnection>(con_);
    const auto quoted = [](const duckdb::SourceHandle &source) {
        return duckdb::SQLQuotedIdentifier::ToString(source.Name());
    };
    return on_its_turn(con, [&] {
        nb::list sources;
        std::string sql;
        {
            const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
            auto &context = *con->con.GetConnection().context;
            const auto answers = kept_source(context, table_);
            sources.append(nb::cast(answers));
            std::string beside;
            if (front_.table) {
                const auto front = kept_source(context, front_.table);
                sources.append(nb::cast(front));
                beside = quoted(*front);
            }
            sql = feed::predictions_query(quoted(*answers), outputs_, beside, front_.names);
        }
        // As duckdb-python makes a relation over a source of its own, which
        // it, and whatever is derived from it, holds.
        const nb::module_ made = nb::module_::import_("duckdb._relation");
        return nb::object(made.attr("DuckDBPyRelation")
                              .attr("_make")(con_,
                                             made.attr("Sql")(nb::str(sql.data(), sql.size())),
                                             nb::arg("alias") = made.attr("_unnamed")(),
                                             nb::arg("handles") = nb::tuple(sources)));
    });
}

void add_predict(nb::module_ &m) {
    m.def(
        "_predict_into",
        [](const nb::object &relation, const nb::list &columns, const std::string &row,
           const nb::object &model, const std::string &method, const nb::object &categories,
           std::size_t rows) {
            return guarded([&] {
                return predicted(
                    asked_for(relation, columns, row, model, method, categories, nb::none(), rows));
            });
        },
        nb::arg("relation"), nb::arg("columns"), nb::arg("row"), nb::arg("model"),
        nb::arg("method") = "predict", nb::arg("categories").none() = nb::none(),
        nb::arg("rows") = batch_rows,
        "Predict a relation's rows in batches into a table, kept while it is read.");
    m.def(
        "_predict",
        [](const nb::object &relation, const nb::list &columns, const std::string &row,
           const nb::object &model, const std::string &method, const nb::object &categories,
           const nb::object &front, std::size_t rows) {
            return guarded([&] {
                return predicted(asked_for(relation, columns, row, model, method, categories, front,
                                           rows))
                    ->relation();
            });
        },
        nb::arg("relation"), nb::arg("columns"), nb::arg("row"), nb::arg("model"),
        nb::arg("method") = "predict", nb::arg("categories").none() = nb::none(),
        nb::arg("front").none() = nb::none(), nb::arg("rows") = batch_rows,
        "Predict a relation's rows in batches, as a lazy relation in their order.");
    m.def(
        "_live_predictions", [] { return live_predictions.load(); },
        "Return how many predictions are alive, for the test that none leaks.");
    // A module loaded again (sqlearn._native.load) finds the type bound.
    if (nb::type<Predicted>().is_valid()) {
        m.attr("_Predicted") = nb::type<Predicted>();
        return;
    }
    nb::class_<Predicted>(m, "_Predicted",
                          "A model's predictions in a table, dropped once this and every\n"
                          "relation of it are gone.")
        .def_prop_ro("table", &Predicted::table, "The table's name, ready for SQL text.")
        .def_prop_ro("outputs", &Predicted::outputs, "The predictions' columns.")
        .def(
            "relation",
            [](const Predicted &made) { return guarded([&] { return made.relation(); }); },
            "Return the predictions as a lazy relation, in the rows' order.");
}

} // namespace sq::bindings
