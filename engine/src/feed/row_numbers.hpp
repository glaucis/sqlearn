/// @file
/// The numbers of the rows a model predicts for (spec §4.4 of
/// docs/specs/native-engine-g4-hand-overs.md): each row has one, and one of its
/// own.
#pragma once

#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/main/connection.hpp"

#include <cstdint>
#include <optional>
#include <string>

namespace sq::feed {

/// The check that the rows of a read are numbered apart, so that a prediction
/// is its row's alone. Numbers that rise from row to row need no memory; any
/// others are looked at in the table, once they are all there.
class RowNumbers {
public:
    /// Look at a batch's numbers.
    /// @param rows The batch's rows, in their order, the caller's number first:
    ///        a BIGINT, as another type may give two rows one number.
    /// @throws core::Error When a row has none.
    /// @throws core::PreconditionError When they are no BIGINT.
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

} // namespace sq::feed
