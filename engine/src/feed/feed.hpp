/// @file
/// The hand-overs: what a model is given of a prepared query's rows (spec
/// §4.2 of docs/specs/native-engine-g4-hand-overs.md). This file holds the
/// matrix a numpy array will own; the other forms join it.
#pragma once

#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"

#include <cstddef>
#include <cstdint>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace sq::feed {

/// The name of the column numbering the rows set aside, unless a column asked
/// for has it (`Taken::row`).
inline constexpr std::string_view row_column = "__sqlearn_row";

/// The features, row by row.
struct Matrix {
    /// Row-major: `rows * columns` values, a NULL as NaN.
    std::vector<double> values;
    /// The rows the query gave.
    std::size_t rows = 0;
    /// The columns asked for.
    std::size_t columns = 0;
};

/// What one run of a query gave.
struct Taken {
    /// The features.
    Matrix features;
    /// The columns set aside, in the order asked, then the BIGINT `row`
    /// numbering the rows from 0 in the matrix's order: DuckDB may shuffle a
    /// held collection it reads back, so it is read in that column's order.
    /// Null when no column was asked aside. Its memory is its own: it outlives
    /// the connection.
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

/// Run a query once and take its rows, in its order: the features as DuckDB's
/// `CAST(column AS DOUBLE)`, bit for bit, and other columns as they are.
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

} // namespace sq::feed
