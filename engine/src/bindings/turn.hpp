/// @file
/// A run of sqlearn's on the session's connection: its turn, the connection
/// free, and the user's Ctrl-C theirs.
#pragma once

#include "bindings/session.hpp"
#include "bindings/sigint.hpp"

#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb_python/pyconnection/pyconnection.hpp"

#include <nanobind/nanobind.h>
// nanobind's caster for the connection, which the call below uses through a
// template, so no symbol of it is named here.
#include <nanobind/stl/shared_ptr.h> // IWYU pragma: keep

#include <memory>

namespace sq::bindings {

/// Run `work` on the session's connection as a run of sqlearn's: with its
/// turn, refused first when the connection is busy, and a Ctrl-C raised as the
/// user's, whatever DuckDB's error then says (#126, #130). The GIL must be
/// held.
/// @param con The connection.
/// @param work The run.
/// @return What `work` returns.
template <typename Work>
auto on_its_turn(const std::shared_ptr<duckdb::DuckDBPyConnection> &con, const Work &work) {
    const RunLock run;
    refuse_busy(nanobind::cast(con));
    return interruptibly(*con->con.GetConnection().context, work);
}

} // namespace sq::bindings
