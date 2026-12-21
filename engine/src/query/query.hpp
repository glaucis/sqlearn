/// @file
/// What the hand-over's two users of a query share (spec §4 of
/// docs/specs/native-engine-g4-hand-overs.md): the session's estimate and
/// `feed` both look columns up in the bound query by the same rule, and both
/// tell a failure of DuckDB's by whose it is by the same rule. The compositor
/// takes the first line of DuckDB's message from here too.
#pragma once

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"

#include <array>
#include <cstddef>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace sq::query {

/// What the user may do when the rows handed over whole do not fit: what the
/// size check and the matrix give `refuse`.
inline constexpr std::array<std::string_view, 3> memory_fixes{
    "give DuckDB more memory with sq.set_config(memory=...), or with SET memory_limit = '...' on "
    "the connection passed to sq.set_config(connection=...)",
    "hand over fewer rows or columns",
    "use feed=\"stream\" on a model with partial_fit",
};

/// What the user may do when a batch does not fit: all but streaming, which a
/// read in batches does already.
inline constexpr auto batch_fixes = std::span(memory_fixes).first<2>();

/// The words of a refusal that say what DuckDB was doing.
struct Doing {
    /// After "while": `reading the data for the model`.
    std::string_view doing;
    /// Why it ran out of memory, a sentence.
    std::string_view too_small;
};

/// What the hand-over's queries do.
inline constexpr Doing reading{
    .doing = "reading the data for the model",
    .too_small = "DuckDB's memory_limit is too small for the data and the query that makes it.",
};

/// What the user may do about any other failure of a query over their data.
inline constexpr std::string_view data_fix =
    "check the columns asked for, the data, and the query, view or file it comes from.";

/// Return the line of DuckDB's error that says what failed, its first: an
/// internal one carries a stack trace after it, one of memory pages of advice,
/// and one of the data a piece of the query. Of a Python exception DuckDB met,
/// which it gives as a traceback, it is the last: `ValueError: broken`.
/// @param error DuckDB's error.
/// @return The line.
[[nodiscard]] std::string first_line(const duckdb::ErrorData &error);

/// Raise what DuckDB failed with when it is not the data's: the user's
/// interrupt, too little memory, or a bug. Any other error is the caller's to
/// raise.
/// @param error DuckDB's error.
/// @param fixes What the user may do when DuckDB ran out of memory, at least
///        one.
/// @param words What DuckDB was doing.
/// @throws duckdb::InterruptException When it is an interrupt.
/// @throws core::Error When it is DuckDB's internal error.
/// @throws core::UserError When DuckDB ran out of memory.
void refuse_apart_from_data(const duckdb::ErrorData &error, std::span<const std::string_view> fixes,
                            const Doing &words = reading);

/// Raise what DuckDB failed with as whose it is: the user's interrupt, too
/// little memory, a bug, or the data's.
/// @param context The connection it ran on. The task that finds an error stops
///        the others by the connection's interrupt flag, which a stream does
///        not clear, so it is cleared here, or the next read would take it
///        for the user's interrupt. An interrupt leaves the flag set: a
///        caller reading in batches asks for the user's interrupt itself,
///        between them, and clears the flag when it is done.
/// @param error DuckDB's error.
/// @param what What failed, for the data's error: the sentence that is the
///        error's message when it is neither of the others.
/// @param fixes What the user may do when DuckDB ran out of memory, at least
///        one, the caller's own: one already streaming is not told to stream.
/// @param mend What the user may do otherwise.
/// @throws duckdb::InterruptException When it is an interrupt.
/// @throws core::Error When it is DuckDB's internal error.
/// @throws core::UserError Otherwise, always.
[[noreturn]] void refuse(duckdb::ClientContext &context, const duckdb::ErrorData &error,
                         std::string what, std::span<const std::string_view> fixes,
                         std::string_view mend = data_fix);

/// Raise what DuckDB failed with as the other does, touching no connection:
/// for a failure of a query that has ended, whose connection may be running
/// another's by now, and whose interrupt flag is then that one's.
/// @param error DuckDB's error.
/// @param what What failed, as the other takes it.
/// @param fixes What the user may do when DuckDB ran out of memory.
/// @param mend What the user may do otherwise.
/// @throws duckdb::InterruptException When it is an interrupt.
/// @throws core::Error When it is DuckDB's internal error.
/// @throws core::UserError Otherwise, always.
[[noreturn]] void refuse(const duckdb::ErrorData &error, std::string what,
                         std::span<const std::string_view> fixes, std::string_view mend = data_fix);

/// A query's columns, as the query itself gives them, and how a query wrapped
/// around it reads them. The query is bound here and run by a later statement,
/// and what it reads may change between the two (another connection's `CREATE
/// OR REPLACE TABLE`, a file replaced), so a column is read by its name, which
/// that statement resolves itself: moved, it is still found, and gone, it is
/// refused, never another in its place.
///
/// Inside another query DuckDB renames a name that is there twice (`v` to
/// `v_1`, `A` beside `a` to `A_1`). Only then is the name inside not the
/// column's own, and only then is the query bound a second time, wrapped, and
/// the names inside taken from there, place by place. A change between those
/// two binds that keeps the number of columns goes unseen: that small window is
/// left, for a query with repeated names alone. In any query, a second
/// column that arrives after the bind with a name asked for, ahead of the
/// first, is read for it: DuckDB renames the later one, and nothing looks
/// again. So is one that DuckDB renames to a name asked for: `v_1` is asked
/// for, and a second `v` arrives ahead of it, which becomes `v_1`.
class Columns {
public:
    /// Bind a query, without running it.
    /// @param con The connection.
    /// @param sql The query, as `relation.sql_query()` gives one.
    /// @param what What failed when DuckDB refuses it, as `refuse` takes it.
    /// @param fixes What the user may do when it runs out of memory, as `refuse`
    ///        takes it.
    /// @param mend What the user may do otherwise, as `refuse` takes it.
    /// @throws core::UserError When DuckDB refuses the query, or the data
    ///         changed between the two binds of one with repeated names.
    /// @throws core::Error When DuckDB fails with an internal error.
    /// @throws duckdb::InterruptException When the connection is interrupted.
    Columns(duckdb::Connection &con, std::string_view sql, const std::string &what,
            std::span<const std::string_view> fixes, std::string_view mend = data_fix);

    /// Return the type of a column. It is looked up here, not by asking DuckDB
    /// for the name: a name the data lacks, DuckDB may find elsewhere (the
    /// query's alias is the whole row; `user` is SQL's own).
    /// @param name Its name, matched ignoring case, as DuckDB does.
    /// @return Its type.
    /// @throws core::UserError When the query has no such column, or more than
    ///         one.
    [[nodiscard]] const duckdb::LogicalType &type_of(const std::string &name) const;

    /// Write a column as an item of a query selecting from `from`.
    /// @param name Its name, as `type_of` takes it.
    /// @return For example `__sqlearn_data."price"`.
    /// @throws core::UserError As `type_of`.
    [[nodiscard]] std::string item(const std::string &name) const;

    /// Write the query as the source of another.
    /// @return `(SELECT ...) AS __sqlearn_data`, on two lines, so that a comment
    ///         ending the query ends with it.
    [[nodiscard]] std::string from() const;

private:
    /// Return the place of a column, from 0, or refuse as `type_of`.
    [[nodiscard]] std::size_t place_of(const std::string &name) const;

    std::string sql_;
    duckdb::vector<duckdb::Identifier> names_; ///< as the query gives them
    duckdb::vector<duckdb::LogicalType> types_;
    /// As a query around it sees them; empty when they are the same.
    duckdb::vector<duckdb::Identifier> inside_;
    /// The places of each name, ignoring case as DuckDB does.
    duckdb::identifier_map_t<std::vector<std::size_t>> places_;
    /// The query's name in the one around it, which no column has: DuckDB
    /// would read `t."x"`, once `x` is gone, as the field of a STRUCT `t`.
    duckdb::Identifier alias_;
};

} // namespace sq::query
