/// @file
/// The rows a model predicts for, by number (spec §4.4 of
/// docs/specs/native-engine-g4-hand-overs.md): that each has one, and one of
/// its own, and the columns handed back before the predictions (ADR 0050's
/// target), copied once beside the same numbers and joined to them in DuckDB.
#pragma once

#include "feed/tables.hpp"

#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/main/connection.hpp"

#include <cstdint>
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <string_view>

namespace sq::feed {

/// The check that the rows of a read are numbered apart, so that a prediction
/// is its row's alone. Numbers that rise from row to row need no memory; any
/// others are looked at in the table, once they are all there.
class RowNumbers {
public:
    /// Look at a batch's numbers.
    /// @param rows The batch's rows, in their order, the caller's number first.
    /// @throws core::Error When a row has none.
    void add(const duckdb::ColumnDataCollection &rows);

    /// Refuse a number two rows have, once every batch was added.
    /// @param con A connection that sees the table.
    /// @param table The predictions' table, its numbers in `row_column`.
    /// @throws core::Error When two rows have the same.
    void check(duckdb::Connection &con, const std::string &table) const;

private:
    bool rising_ = true;               ///< whether each was above the one before
    std::optional<std::int64_t> last_; ///< the last one, while they rise
};

/// Copy the columns to hand back into a table of the private database. They are
/// copied, not read again with the predictions: the data may have changed by
/// then, and its rows be numbered otherwise.
/// @param con The connection `sql` is computed in, in no transaction of the
///        user's.
/// @param sql A query that gives them, as `relation.sql_query()` gives one.
/// @param row Its column of the rows' numbers.
/// @param columns The names of the columns to hand back.
/// @return The copy: `row_column`, then `c0`, `c1` and on.
/// @throws core::UserError When a column is not in the query or its name fits
///         more than one, or DuckDB fails or runs out of memory.
/// @throws core::Error When DuckDB fails with an internal error.
/// @throws duckdb::InterruptException When the connection is interrupted.
[[nodiscard]] std::unique_ptr<FeedTable> copy_front(duckdb::Connection &con, std::string_view sql,
                                                    const std::string &row,
                                                    std::span<const std::string> columns);

/// Refuse columns that do not give each row predicted one value: a row they
/// lack, or have twice. Rows of theirs that were not predicted are left out.
/// @param con A connection that sees both tables.
/// @param front Their copy's name.
/// @param columns The names they are handed back under.
/// @param table The predictions' table; no number is in it twice.
/// @param outputs The predictions' columns.
/// @throws core::UserError When a row has none, or two, or a column has a
///         prediction's name, ignoring case as DuckDB does.
void check_front(duckdb::Connection &con, const std::string &front,
                 std::span<const std::string> columns, const std::string &table,
                 std::span<const std::string> outputs);

/// Write the query that hands predictions back, sorted by their rows' numbers
/// whatever the user's `default_order`.
/// @param table The predictions' table, or a name it is read by, quoted.
/// @param outputs Its columns.
/// @param front The name the columns to hand back first are read by, quoted;
///        empty for none.
/// @param columns The names they are handed back under.
/// @return The query.
[[nodiscard]] std::string predictions_query(std::string_view table,
                                            std::span<const std::string> outputs,
                                            std::string_view front,
                                            std::span<const std::string> columns);

} // namespace sq::feed
