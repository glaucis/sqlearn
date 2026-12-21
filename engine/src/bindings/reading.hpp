/// @file
/// The read held open (spec §4.4 and §4.7 of
/// docs/specs/native-engine-g4-hand-overs.md): a query's rows read in batches
/// on the session's connection, each in the form the model takes, the model's
/// own Python run between two of them.
#pragma once

#include "bindings/session.hpp"
#include "feed/feed.hpp"

#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb_python/engine/connection.hpp"
#include "duckdb_python/pyconnection/pyconnection.hpp"

#include <nanobind/nanobind.h>

#include <cstddef>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
// Batch's move: include-what-you-use wants it in one unit, not in another.
#include <utility> // IWYU pragma: keep
#include <vector>

namespace sq::bindings {

/// Rows of a read, in the model's form.
struct Batch {
    /// The features: a numpy matrix, or a frame, its own memory.
    nanobind::object features;
    /// The caller's row column and those kept beside it (`Reading::beside`), as
    /// the query gives them, then a BIGINT counting the rows of the whole read from 0, in the
    /// features' order. DuckDB may shuffle a held collection it reads back, so it is read in the
    /// count's order.
    duckdb::shared_ptr<duckdb::ColumnDataCollection> rows;
};

/// What a read gives a model.
struct Reading {
    std::vector<std::string> features; ///< their names, for a frame each once
    std::string row;                   ///< the column numbering the rows
    std::vector<std::string> beside;   ///< columns read with the rows, no part of the features
    std::string form;                  ///< "numpy", "pandas", "polars" or "arrow"
    /// Lists of categories known, as `known_categories` gives them; no batch
    /// changes them, so what one adds is not in the next.
    nanobind::dict categories;
    std::size_t rows = 0; ///< a batch's rows, at least 1
};

/// A query run once, its rows read in batches, while a model's Python runs
/// between them. Who holds what:
///
/// - From its making to its end it holds duckdb-python's claim of the
///   connection, never the connection's lock: another call on it is refused at
///   once, on any thread, `close()` too, so nothing waits for the read that
///   the read may wait for. `interrupt()`, `query_progress()` and `cursor()`
///   are not refused.
/// - While DuckDB works for it (`next`, and its making) it has sqlearn's turn
///   (`RunLock`) and a Ctrl-C is the user's (`InterruptWatch`); the GIL is let
///   go.
/// - While a batch is put in the model's form, on a connection of the read's
///   own, and while the model runs (`model_runs`), it holds no lock at all.
///
/// Whatever ends it, the rows' end, an error or its destructor, closes the
/// query first and gives the claim up after, so no thread meets the connection
/// with the query open. It is made, used and dropped on one thread, with the
/// GIL held. What the query reads (its relation, a frame registered) is the
/// caller's to keep.
class OpenRead {
public:
    /// Wait for sqlearn's turn, bind the query and start it.
    /// @param con The session's connection.
    /// @param sql The query, as `relation.sql_query()` gives one.
    /// @param reading What it gives.
    /// @throws core::UserError When the form's library is missing, a column is
    ///         not in the data, is no number for a matrix or its name fits more
    ///         than one, DuckDB refuses the query, the connection is busy or
    ///         holds an unfinished `execute()`, or the thread is inside a run.
    /// @throws core::Error When DuckDB fails with an internal error.
    /// @throws nanobind::python_error The user's interrupt.
    /// @throws duckdb::ResourceInUseException When another thread takes the
    ///         connection just as it opens.
    OpenRead(const std::shared_ptr<duckdb::DuckDBPyConnection> &con, const std::string &sql,
             Reading reading);
    OpenRead(const OpenRead &) = delete;
    OpenRead(OpenRead &&) = delete;
    OpenRead &operator=(const OpenRead &) = delete;
    OpenRead &operator=(OpenRead &&) = delete;
    ~OpenRead();

    /// Read the next batch. An error ends the read.
    /// @return It, full but for the last; nothing at the end, when the
    ///         connection is free. A query of no rows gives one empty batch
    ///         first.
    /// @throws core::UserError When DuckDB fails or runs out of memory.
    /// @throws core::Error When DuckDB fails with an internal error.
    /// @throws core::PreconditionError After an error ended it.
    /// @throws nanobind::python_error The user's interrupt, or what the form's
    ///         library raises.
    /// @throws duckdb::InterruptException When the user's own `interrupt()`
    ///         stopped it.
    [[nodiscard]] std::optional<Batch> next();

    /// Run the model's own code on a batch, before the read's end. A call of
    /// sqlearn, or one on the connection, made from it on this thread is
    /// refused; when the refusal comes out of it, or sqlearn refused one it
    /// hid, the run is refused naming the method. Its other errors pass
    /// unchanged.
    /// @param method The method, as a refusal names it:
    ///        `LogisticRegression.predict`.
    /// @param work The code; it returns a value.
    /// @return What it returns.
    /// @throws core::UserError When it used sqlearn or a busy connection.
    template <typename Work> auto model_runs(std::string_view method, const Work &work) {
        const InsideRun inside(method);
        const RunConnection marked(scope());
        try {
            auto done = work();
            refuse_models_reentry(method, nullptr);
            return done;
        } catch (const nanobind::python_error &error) {
            refuse_models_reentry(method, &error);
            throw;
        } catch (...) {
            // DuckDB reading what the method returned met its objects' own code.
            refuse_models_reentry(method, nullptr);
            throw;
        }
    }

private:
    /// Claim the connection and start the query, with sqlearn's turn.
    void open(duckdb::DuckDBPyConnection &con, const std::string &sql);

    /// Read the next rows, with sqlearn's turn.
    [[nodiscard]] std::optional<feed::Taken> fetch();

    /// Put rows held into a data frame, and their numbers apart.
    [[nodiscard]] Batch framed(duckdb::shared_ptr<duckdb::ColumnDataCollection> rows) const;

    /// Return the scope that marks this thread as inside the open read.
    [[nodiscard]] std::unique_ptr<duckdb::engine::CallbackScope> scope() const;

    /// Close the query, then give the connection up; again, nothing.
    void close() noexcept;

    Reading reading_;
    duckdb::shared_ptr<duckdb::ClientContext> context_; ///< null once closed
    std::optional<duckdb::engine::ConnectionClaim> claim_;
    std::unique_ptr<feed::Reader> reader_;
    /// A cursor to convert batches on, for a data frame: the connection read
    /// is busy.
    nanobind::object converter_;
    bool failed_ = false; ///< whether an error ended it
};

/// Add `_read_batches_for_test`, the tests' seam, to the module.
/// @param m The _native module.
void add_reading(nanobind::module_ &m);

} // namespace sq::bindings
