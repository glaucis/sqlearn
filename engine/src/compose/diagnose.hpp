/// @file
/// The diagnosis (spec §4.4.1, ADR 0075): after DuckDB refused or failed a
/// statement sqlearn built, which step it was. Nothing here runs on the
/// normal path. The step is found by running the chain's own statement cut
/// short, one step longer at a time, each step's new stages read whole, until
/// one fails: that step is named, with DuckDB's first line, why and the fix.
/// DuckDB's error is read by its type and its extra facts, never its text.
/// Inside sq::compose alone.
#pragma once

#include "compose/compose.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <cstddef>
#include <functional>
#include <optional>
#include <vector>

namespace sq::compose {

/// Return whether DuckDB's error starts a diagnosis, by its type alone: not
/// an interrupt, which is the user's; not running out of memory, which has a
/// diagnosis of its own (Part 4's Task 3); and not an error no step's SQL
/// can cause (a file or folder, a permission, the network, the connection,
/// a transaction, a resource in use, corrupt or unusable storage), which
/// would cost a read of the data a step for nothing.
/// @param error DuckDB's error.
/// @return Whether a step is looked for.
[[nodiscard]] bool diagnosable(const duckdb::ErrorData &error);

/// The step a diagnosis found failing: its index in the chain, from 0,
/// DuckDB's error, and whether it failed while running (else DuckDB refused
/// to bind it).
struct Failure {
    std::size_t index = 0;
    duckdb::ErrorData error;
    bool running = false;
};

/// The statements that read what step `k` (from 0) adds to the chain cut
/// short after it, each whole: none for a step that adds nothing to read.
using Probes = std::function<std::vector<duckdb::unique_ptr<duckdb::SelectStatement>>(std::size_t)>;

/// Find the first step whose statements fail: for each step in order, each
/// of its statements bound, then run; the first refused or failing names it.
/// @param con The connection.
/// @param count The number of steps.
/// @param probes Each step's statements.
/// @return The step, or none when every statement runs (the failure is not
///     reproduced) or a rerun ran out of memory (the diagnosis abandoned).
/// @throws duckdb::InterruptException When the connection is interrupted
///     during a rerun: the diagnosis is abandoned.
/// @throws core::Stop When a step's method was stopped while a statement is
///     rebuilt (the user's interrupt in Python).
/// @throws std::bad_alloc When memory ran out.
[[nodiscard]] std::optional<Failure> first_failing(duckdb::Connection &con, std::size_t count,
                                                   const Probes &probes);

/// Return a statement reading every value of a query: its select list
/// replaced by `max(hash(<each item>))` (`count(*)` for none), so DuckDB
/// computes each column of each row, prunes none, and returns one row.
/// @param statement The query, a select.
/// @return It, reading every value.
[[nodiscard]] duckdb::unique_ptr<duckdb::SelectStatement>
every_value(duckdb::unique_ptr<duckdb::SelectStatement> statement);

/// Refuse the step DuckDB refused or failed (the old `_user`'s messages, in
/// the what/Why/Fix form): a column it reads that is not in the data reaching
/// it, SQL DuckDB refuses, or a failure while running, each with DuckDB's
/// first line. The one place a failing step is blamed.
/// @param placed The step.
/// @param error DuckDB's error.
/// @param running Whether it failed while running, else while binding.
/// @throws core::StepError Always, naming the step and its position.
[[noreturn]] void refuse_failed(const Placed &placed, const duckdb::ErrorData &error, bool running);

} // namespace sq::compose
