/// @file
/// The hand-overs: what a model is given of a prepared query's rows (spec
/// §4.2 to §4.4 of docs/specs/native-engine-g4-hand-overs.md). This file holds
/// the reader of a query's rows in batches, and the matrix a numpy array will
/// own, which is one batch of them all.
#pragma once

#include "query/query.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result_stream.hpp"

#include <cstddef>
#include <cstdint>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace sq::feed {

/// The name of the column numbering the rows set aside, unless a column asked
/// for has it (`Taken::row`).
inline constexpr std::string_view row_column = "__sqlearn_row";

/// What failed when DuckDB refuses the query before it runs.
inline constexpr std::string_view query_refused = "DuckDB refused the query that reads the data.";

/// What failed when DuckDB fails while the query runs.
inline constexpr std::string_view read_failed =
    "DuckDB failed while it read the data for the model.";

/// The features, row by row.
struct Matrix {
    /// Row-major: `rows * columns` values, a NULL as NaN.
    std::vector<double> values;
    /// The rows the query gave.
    std::size_t rows = 0;
    /// The columns asked for.
    std::size_t columns = 0;
};

/// The most rows a reader's matrix makes room for before they come, when it is
/// not told how many to expect.
inline constexpr std::uint64_t usual_rows = 65'536;

/// Where a reader puts the features.
enum class Features : std::uint8_t {
    /// In `Taken::features`, as DOUBLE; a column that is no number is refused.
    matrix,
    /// In `Taken::aside`, before the columns set aside, as DuckDB's own types
    /// (an ENUM stays an ENUM). No type is refused.
    held,
};

/// Rows a query gave: all of them, or a batch.
struct Taken {
    /// The features; only the rows are counted when they are held.
    Matrix features;
    /// The features when they are held, the columns set aside, each in the
    /// order asked, then the BIGINT `row` numbering the rows read, from 0 and
    /// on from batch to batch, in the matrix's order: DuckDB may shuffle a
    /// held collection it reads back, so it is read in that column's order.
    /// Null when it would hold the numbers alone. Its memory is its own: it
    /// outlives the connection.
    duckdb::unique_ptr<duckdb::ColumnDataCollection> aside;
    /// The name for the row numbers: `row_column`, lengthened with
    /// underscores while a column asked for has it, ignoring case.
    std::string row;
};

/// Refuse columns a matrix of numbers cannot hold: any that is neither
/// numeric (`select::is_numeric`) nor BOOLEAN. The query is bound, not run.
/// @param con The connection `sql` is computed in.
/// @param sql A query, as `relation.sql_query()` gives one.
/// @param columns The features' names.
/// @throws core::UserError For the first such column, naming its type, for a
///         column the query lacks, for a name that fits more than one of its
///         columns ignoring case, or when DuckDB refuses the query.
/// @throws core::Error When DuckDB fails with an internal error.
/// @throws duckdb::InterruptException When the connection is interrupted.
void refuse_not_numbers(duckdb::Connection &con, std::string_view sql,
                        std::span<const std::string> columns);

/// A query run once, its rows read in batches, in its order. It owns the open
/// result: the connection is busy until the rows come to their end or the reader
/// is dropped, half-way or not, which closes the result. It takes no lock of
/// its own.
///
/// Its functions, `next` above all, may throw `duckdb::InterruptException`:
/// the connection's interrupt flag is then left as it is (`query::refuse`). An
/// interrupt that comes between two batches may be seen by a later one only, so
/// a caller asks for the user's own between them.
class Reader {
public:
    /// Bind the query, refuse the columns it cannot give, and start it.
    /// @param con The connection `sql` is computed in. The reader keeps what it
    ///        needs of it: the connection may be dropped first.
    /// @param sql A query, as `relation.sql_query()` gives one.
    /// @param columns The features' names, in the order they are given.
    /// @param aside The names of the columns set aside; an ENUM is set aside as
    ///        VARCHAR, wherever the features go.
    /// @param features Where the features go.
    /// @param fixes What the user may do when DuckDB runs out of memory, as
    ///        `query::refuse` takes it; it outlives the reader.
    /// @throws core::UserError When a feature of a matrix is no number, a
    ///         column is not in the query or its name fits more than one, or
    ///         DuckDB refuses the query.
    /// @throws core::Error When DuckDB fails with an internal error.
    /// @throws duckdb::InterruptException When the connection is interrupted.
    Reader(duckdb::Connection &con, std::string_view sql, std::span<const std::string> columns,
           std::span<const std::string> aside, Features features,
           std::span<const std::string_view> fixes = query::memory_fixes);
    Reader(const Reader &) = delete;
    Reader &operator=(const Reader &) = delete;
    Reader(Reader &&) = delete;
    Reader &operator=(Reader &&) = delete;
    /// Close the result. A failure nobody read leaves no interrupt behind, as
    /// one read does not (`query::refuse`); an interrupt stays, unless it comes
    /// while the result is being closed: DuckDB clears its flag when a statement
    /// starts, not when a stream closes. The user's open transaction goes on
    /// after either. It looks at the query without DuckDB's own lock, so no
    /// other thread may run or close anything on the connection meanwhile: its
    /// owner drops the reader while it still holds the connection for itself.
    ~Reader();

    /// Read the next rows.
    /// @param rows How many, at least 1.
    /// @param expected_rows The rows a matrix makes room for before they come,
    ///        a hint, as `take` takes it: no more than `rows`. The default is
    ///        small, so asking for more rows than there are costs no memory.
    /// @return Exactly as many, or those left in the last batch; nothing at the
    ///         end. A query of no rows gives one batch of none first.
    /// @throws core::UserError When DuckDB fails while it runs the query or
    ///         runs out of memory, or the result was closed under the reader,
    ///         as its connection's closing does; asked again, it is refused again.
    ///         A failure read aborts the user's open transaction, as DuckDB's
    ///         own reads do.
    /// @throws core::Error When DuckDB fails with an internal error.
    /// @throws core::PreconditionError When `rows` is 0, or an earlier call was
    ///         ended part-way by an exception not of the query's (no memory
    ///         left for the batch): the rows it had read are lost.
    /// @throws duckdb::InterruptException When the connection is interrupted.
    [[nodiscard]] std::optional<Taken> next(std::size_t rows,
                                            std::uint64_t expected_rows = usual_rows);

    /// Return the columns of every batch, known before the first: the features
    /// (DOUBLE in a matrix), then the columns set aside.
    /// @return Their names, as they were asked for, and their types; the row
    ///         numbers are not among them.
    [[nodiscard]] const duckdb::child_list_t<duckdb::LogicalType> &types() const;

private:
    /// Have a chunk with rows not yet given, fetching the next when there is
    /// none.
    /// @return False at the end.
    bool fetch();

    /// Refuse what DuckDB failed with, as `query::refuse`.
    /// @param error DuckDB's error.
    [[noreturn]] void fail(const duckdb::ErrorData &error);

    duckdb::shared_ptr<duckdb::ClientContext> context_;
    std::span<const std::string_view> fixes_;
    duckdb::child_list_t<duckdb::LogicalType> types_;
    std::size_t matrix_columns_;                      ///< 0 when they are held
    duckdb::vector<duckdb::LogicalType> aside_types_; ///< empty when nothing is set aside
    std::string row_;
    duckdb::QueryResultStream<> stream_;
    duckdb::unique_ptr<duckdb::DataChunk> chunk_; ///< the last one fetched
    std::size_t given_ = 0;                       ///< its rows given already
    std::uint64_t rows_ = 0;                      ///< the rows given in all
    bool started_ = false;                        ///< whether a batch was given
    bool broken_ = false; ///< whether a batch is being read, or was left part-way
};

/// Run a query once and take its rows, in its order: the features as DuckDB's
/// `CAST(column AS DOUBLE)`, bit for bit, and other columns as they are. One
/// batch of a `Reader`'s.
/// @param con The connection `sql` is computed in.
/// @param sql A query, as `relation.sql_query()` gives one.
/// @param columns The features' names, in the matrix's order.
/// @param aside The names of the columns set aside, such as the target; an
///        ENUM is set aside as VARCHAR.
/// @param expected_rows The rows counted before, a hint: room is made for as
///        many, up to the machine's memory, and the matrix holds those the
///        query gives, fewer or more.
/// @return The matrix and what was set aside.
/// @throws core::UserError When `refuse_not_numbers` refuses, a column set
///         aside is not in the query or its name fits more than one, or
///         DuckDB refuses the query, fails while it runs or runs out of
///         memory.
/// @throws core::Error When DuckDB fails with an internal error.
/// @throws duckdb::InterruptException When the connection is interrupted.
[[nodiscard]] Taken take(duckdb::Connection &con, std::string_view sql,
                         std::span<const std::string> columns, std::span<const std::string> aside,
                         std::uint64_t expected_rows);

/// Refuse a target with missing values, counted as SQL NULLs: a NaN is a
/// value.
/// @param taken What `take` gave, the target the first column set aside.
/// @param target The target's name, as the refusal says it.
/// @throws core::UserError When a row has no target, saying how many.
void refuse_missing_target(const Taken &taken, std::string_view target);

/// Refuse a target with missing values, counted by the caller.
/// @param missing The rows whose target is a SQL NULL.
/// @param target The target's name, as the refusal says it.
/// @throws core::UserError When there is one, saying how many.
void refuse_missing_target(std::uint64_t missing, std::string_view target);

} // namespace sq::feed
