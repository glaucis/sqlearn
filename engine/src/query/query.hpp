/// @file
/// What the hand-over's two users of a query share (spec §4 of
/// docs/specs/native-engine-g4-hand-overs.md): the session's estimate and the
/// matrix of `feed` both look columns up in the bound query by the same rule,
/// and both tell a failure of DuckDB's by whose it is by the same rule.
#pragma once

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"

#include <string>

namespace sq::query {

/// Raise what DuckDB failed with as whose it is: the user's interrupt, too
/// little memory, a bug, or the data's.
/// @param con The connection it ran on. The task that finds an error stops
///        the others by the connection's interrupt flag, which a stream does
///        not clear, so it is cleared here, or the next read would take it
///        for the user's interrupt.
/// @param error DuckDB's error.
/// @param what What failed, for the data's error: the sentence that is the
///        error's message when it is neither of the others.
/// @throws duckdb::InterruptException When it is an interrupt.
/// @throws core::Error When it is DuckDB's internal error.
/// @throws core::UserError Otherwise, always.
[[noreturn]] void refuse(duckdb::Connection &con, const duckdb::ErrorData &error, std::string what);

/// A query's columns: their names and types, in order.
struct Columns {
    duckdb::vector<duckdb::Identifier> names;
    duckdb::vector<duckdb::LogicalType> types;

    /// Return the type of a column. It is looked up here, not by asking DuckDB
    /// for the name: a name the data lacks, DuckDB may find elsewhere (`t`,
    /// the query's alias, is the whole row; `t.user` a field of a STRUCT
    /// column `t`; `user` SQL's own).
    /// @param name Its name, matched ignoring case, as DuckDB does; the first
    ///        match.
    /// @return Its type.
    /// @throws core::UserError When the query has no such column.
    [[nodiscard]] const duckdb::LogicalType &type_of(const std::string &name) const;
};

} // namespace sq::query
