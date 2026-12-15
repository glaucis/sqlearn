/// @file
/// sqlearn's DuckDB session in C++ (the old `_session.py`, `_memory.py`):
/// what reads and sets a connection. This file holds the memory sizes and
/// the memory limit; the rest of the session joins it.
#pragma once

#include <cstdint>
#include <span>
#include <string>
#include <string_view>

namespace duckdb {
class ClientContext;
class Connection;
} // namespace duckdb

namespace sq::session {

/// Read a memory size as DuckDB reads one.
/// @param text A number and a unit, as DuckDB's `memory_limit` takes them:
///        `"8GB"`, `"61.0 MiB"`; KB, MB, GB and TB are powers of 1000, KiB,
///        MiB, GiB and TiB powers of 1024.
/// @return The size in bytes, over 0.
/// @throws core::UserError When DuckDB's parser refuses `text`, or reads it
///         as 0, a negative size or no limit.
[[nodiscard]] std::uint64_t parse_size(std::string_view text);

/// Read a connection's `memory_limit`.
/// @param context The connection's context.
/// @return The limit in bytes, exactly as DuckDB holds it; `memory::unlimited`
///         when it has none.
[[nodiscard]] std::uint64_t memory_limit(duckdb::ClientContext &context);

/// Set a connection's `memory_limit`.
/// @param con The connection.
/// @param bytes The limit, over 0.
/// @throws core::PreconditionError When `bytes` is 0.
/// @throws core::UserError When DuckDB refuses the limit.
void set_memory_limit(duckdb::Connection &con, std::uint64_t bytes);

/// Estimate the bytes a fetch of `columns` of a query takes at its peak, by
/// the rules of `memory::estimate`: one aggregate query over `from_sql` reads
/// the row count and, for each column held as text (a list, array, struct,
/// map, union, varchar, blob, bit, bignum or variant), the average length of
/// its text, so a fetch of numbers alone needs only `count(*)`.
/// @param con The connection `from_sql` is computed in.
/// @param from_sql A query, as `relation.sql_query()` gives one.
/// @param columns The columns that will be fetched.
/// @param feed The form fetched into; a mask is counted only for `"numpy"`
///        and `"stream"`.
/// @return The estimate in bytes; 0 for no columns.
/// @throws core::UserError When a column is not in the query, or DuckDB
///         refuses the query.
[[nodiscard]] std::uint64_t estimate(duckdb::Connection &con, std::string_view from_sql,
                                     std::span<const std::string> columns, std::string_view feed);

/// Refuse a fetch that would not fit in memory.
/// @param con The connection `from_sql` is computed in.
/// @param from_sql A query, as `relation.sql_query()` gives one.
/// @param columns The columns that will be fetched.
/// @param feed The form fetched into.
/// @param budget The memory budget, in bytes.
/// @param user_connection Whether the user passed `con`.
/// @throws core::UserError When the estimate is over the allowance (the budget
///         less `con`'s share, `memory::allowance`), or `estimate` refuses.
void check(duckdb::Connection &con, std::string_view from_sql, std::span<const std::string> columns,
           std::string_view feed, std::uint64_t budget, bool user_connection);

} // namespace sq::session
