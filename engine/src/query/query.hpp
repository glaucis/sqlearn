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

#include <cstddef>
#include <string>
#include <string_view>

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

/// A query's columns: their names and types, in order, as the query itself
/// gives them. Inside another query DuckDB renames a name that is there twice
/// (`v` to `v_1`, `A` beside `a` to `A_1`), so a column is read there by its
/// place, never by its name: `from` names them all anew, `item` is one.
struct Columns {
    duckdb::vector<duckdb::Identifier> names;
    duckdb::vector<duckdb::LogicalType> types;

    /// Return the place of a column. It is looked up here, not by asking
    /// DuckDB for the name: a name the data lacks, DuckDB may find elsewhere
    /// (`t`, the query's alias, is the whole row; `user` SQL's own).
    /// @param name Its name, matched ignoring case, as DuckDB does.
    /// @return Its place, from 0.
    /// @throws core::UserError When the query has no such column, or more than
    ///         one.
    [[nodiscard]] std::size_t place_of(const std::string &name) const;

    /// Return the type of a column.
    /// @param name Its name, as `place_of` takes it.
    /// @return Its type.
    /// @throws core::UserError When `place_of` refuses the name.
    [[nodiscard]] const duckdb::LogicalType &type_of(const std::string &name) const;

    /// Write a column as an item of a query selecting from `from`.
    /// @param name Its name, as `place_of` takes it.
    /// @return For example `t.c2`.
    /// @throws core::UserError When `place_of` refuses the name.
    [[nodiscard]] std::string item(const std::string &name) const;

    /// Write the query as the source of another, its columns named by their
    /// places.
    /// @param sql The query these are the columns of.
    /// @return For example `(SELECT ...) AS t(c0, c1)`.
    [[nodiscard]] std::string from(std::string_view sql) const;
};

/// Bind a query, without running it.
/// @param con The connection.
/// @param sql The query, as `relation.sql_query()` gives one.
/// @param what What failed when DuckDB refuses it, as `refuse` takes it.
/// @return Its columns.
/// @throws core::UserError When DuckDB refuses the query.
/// @throws core::Error When DuckDB fails with an internal error.
/// @throws duckdb::InterruptException When the connection is interrupted.
[[nodiscard]] Columns columns_of(duckdb::Connection &con, std::string_view sql, std::string what);

} // namespace sq::query
