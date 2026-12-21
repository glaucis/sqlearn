/// @file
/// A model's predictions kept in DuckDB (spec §4.4 of
/// docs/specs/native-engine-g4-hand-overs.md): a table of the private database,
/// filled batch by batch, each answer beside its row's number, its columns
/// widened when a later batch needs a wider type.
#pragma once

#include "feed/tables.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/sql_statement.hpp"

#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace sq::feed {

/// The column a model's `predict` fills.
inline constexpr std::string_view prediction = "prediction";

/// The prefix of the columns `predict_proba` fills, one a class, from 0.
inline constexpr std::string_view proba_prefix = "__sqlearn_proba_";

/// What the user may do about answers DuckDB cannot read or convert.
inline constexpr std::string_view answers_fix =
    "make the model return one kind of value, one DuckDB can hold.";

/// Refuse columns that cannot be handed back before a model's predictions:
/// asked twice, or of a name the predictions have, ignoring case as DuckDB
/// does.
/// @param front The columns' names.
/// @param probabilities Whether the predictions are `predict_proba`'s.
/// @throws core::Error For one asked twice.
/// @throws core::UserError For one of a prediction's name.
void refuse_front(std::span<const std::string> front, bool probabilities);

/// Write the query that hands predictions back, sorted by their rows' numbers
/// whatever the user's `default_order`.
/// @param table The predictions' table, or a name it is read by, quoted.
/// @param outputs Its outputs.
/// @param front The names its columns kept beside the rows are handed back
///        under, before the outputs, in their order.
/// @return The query.
[[nodiscard]] std::string predictions_query(std::string_view table,
                                            std::span<const std::string> outputs,
                                            std::span<const std::string> front);

/// The table a model's predictions are kept in: `row_column`, the caller's
/// row number, then the columns kept beside it, `__sqlearn_front_0` and on, of
/// the types they came with, then the outputs. It works on a connection of its own to the
/// user's instance, so it neither waits for the user's transaction, nor is seen
/// by it, nor changes a setting. DuckDB spills the table as any other.
///
/// It is used on one thread at a time, without the GIL when what it reads may
/// need it, and may be dropped on another. The table is dropped with it, unless
/// `release` gave it away.
class Predictions {
public:
    /// Connect to the instance, and attach the private database.
    /// @param database The user's instance.
    /// @param method The model's method, as a refusal names it:
    ///        `LogisticRegression.predict`.
    /// @throws core::UserError When DuckDB cannot attach the database.
    Predictions(duckdb::DatabaseInstance &database, std::string method);
    Predictions(const Predictions &) = delete;
    Predictions(Predictions &&) = delete;
    Predictions &operator=(const Predictions &) = delete;
    Predictions &operator=(Predictions &&) = delete;
    ~Predictions();

    /// Return its own connection, for the caller to interrupt an `append`.
    /// @return The connection, open as long as this object is.
    [[nodiscard]] duckdb::Connection &connection() noexcept { return con_; }

    /// Keep a batch's answers, each beside its row, all of them or none. The
    /// first answer read from `source` is the row's with the lowest count, and
    /// so on: the source is read by one thread in its own order, whatever the
    /// user's `threads` and `preserve_insertion_order`, so an order it lacks (a
    /// view's that groups its rows) is the caller's to give it.
    ///
    /// A column whose rows so far are of a narrower type is widened, as DuckDB's
    /// UNION ALL would, to DOUBLE where that would round them to a FLOAT or a
    /// shorter DECIMAL; one of missing values alone, in the table or in the
    /// batch, fits any type. An ENUM is kept as text. A DOUBLE holds a whole
    /// number, or a DECIMAL, to the nearest it has: whole numbers exactly up to
    /// 2^53.
    /// @param rows The batch's rows: the caller's row number, then any columns
    ///        kept beside it, the same for every batch, then a BIGINT that
    ///        counts the rows in the answers' order. Only read.
    /// @param source The answers, as SQL names them after FROM, quoted where it
    ///        must be; a table or a view, read more than once.
    /// @param outputs The answers' columns, the same for every batch.
    /// @throws core::UserError When a column's values share no type but text with
    ///         the earlier ones', times with a zone and without among them, or
    ///         DuckDB cannot convert or keep them, or runs
    ///         out of memory or disk.
    /// @throws core::Error When there is not one answer a row, or DuckDB fails
    ///         with an internal error.
    /// @throws core::PreconditionError After a failure, which drops the table,
    ///         or after `release`.
    /// @throws duckdb::InterruptException When its connection is interrupted,
    ///         but not always: DuckDB forgets an interrupt when a statement
    ///         starts, and this runs several, so it may end as if none came. A
    ///         caller asks for the user's own interrupt after each batch.
    void append(duckdb::ColumnDataCollection &rows, std::string_view source,
                std::span<const std::string> outputs);

    /// Return the table's name; it is there once a batch was kept.
    /// @return Its qualified name, each part quoted.
    [[nodiscard]] const std::string &table() const noexcept { return name_; }

    /// Return the answers' columns.
    /// @return Their names, in order; none before the first batch.
    [[nodiscard]] const std::vector<std::string> &outputs() const noexcept { return outputs_; }

    /// Give the table away: it is dropped with what is returned.
    /// @return The table's hold.
    /// @throws core::PreconditionError When there is no table to give.
    [[nodiscard]] std::unique_ptr<FeedTable> release();

private:
    /// A batch's column.
    struct Answers {
        std::string item;         ///< as a query selects it
        duckdb::LogicalType type; ///< its type
        bool missing;             ///< whether every value is missing
    };

    /// A column of the table.
    struct Kept {
        duckdb::LogicalType type;
        bool missing; ///< whether every value so far is missing
    };

    /// Write a batch, in a transaction of its own.
    void write(duckdb::ColumnDataCollection &rows, std::string_view source,
               std::span<const std::string> outputs);

    /// Make the table for the first batch, of no rows.
    void make(duckdb::ColumnDataCollection &rows, const std::string &from,
              std::span<const std::string> outputs, const std::vector<Answers> &batch);

    /// Make a column wide enough for a batch's values.
    void widen(const std::string &output, Kept &kept, const Answers &answers);

    /// Run a statement of its own.
    duckdb::unique_ptr<duckdb::QueryResult> run(const std::string &sql);
    duckdb::unique_ptr<duckdb::QueryResult> run(duckdb::unique_ptr<duckdb::SQLStatement> statement);

    /// Raise what DuckDB failed with.
    [[noreturn]] void fail(const duckdb::ErrorData &error) const;

    /// End what its connection is in the middle of, and drop the table.
    void abandon() noexcept;

    std::string method_;
    duckdb::Connection con_;
    std::string name_;
    std::unique_ptr<FeedTable> table_; ///< null after a failure or `release`
    bool made_ = false;                ///< whether the table is there
    std::vector<std::string> outputs_;
    std::vector<Kept> kept_;
};

} // namespace sq::feed
