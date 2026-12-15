/// @file
/// sqlearn's DuckDB session in C++ (the old `_session.py`, `_memory.py`):
/// what reads and sets a connection. This file holds the memory sizes and
/// the memory limit; the rest of the session joins it.
#pragma once

#include <cstdint>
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

} // namespace sq::session
