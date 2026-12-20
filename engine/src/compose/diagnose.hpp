/// @file
/// The diagnosis (spec §4.4.1, ADR 0075): after DuckDB refused or failed a
/// statement sqlearn built, which step it was. Nothing here runs on the
/// normal path. The input is read alone first, so a failure of the data
/// itself is the data's (`input_reads`); then the step is found by running
/// the chain's own statement cut short, one step longer at a time, each step's new stages read
/// whole, until one fails: that step is named, with DuckDB's first line, why and the fix. DuckDB's
/// error is read by its type and its extra facts, never its text. Inside sq::compose alone.
#pragma once

#include "compose/compose.hpp"
#include "step/step.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <cstddef>
#include <exception>
#include <functional>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace sq::compose {

/// DuckDB ran out of memory in a statement sqlearn ran itself: a learn run,
/// or a file or frame the steps are applied into. It carries the facts the
/// bindings' message needs (ADR 0078): the steps learning in the failed run,
/// whether one of them sorts for an exact quantile, and DuckDB's first line;
/// DuckDB's text names no stage, so the steps are those of the run, never one
/// found by running anything again. Never a diagnosis's own failure: a rerun
/// that runs out of memory abandons the diagnosis (`first_failing`).
class OutOfMemory : public std::exception {
public:
    /// Hold the facts.
    /// @param learning The indices (from 0) of the steps learning in the
    ///     failed run, in chain order; empty while applying.
    /// @param sorts Whether one of them holds a pass whose reason is
    ///     `quantiles_sort`.
    /// @param applying Whether a file or frame was written, not a learn run.
    /// @param duckdb DuckDB's first line.
    OutOfMemory(std::vector<std::size_t> learning, bool sorts, bool applying, std::string duckdb)
        : learning_(std::move(learning)), sorts_(sorts), applying_(applying),
          duckdb_(std::move(duckdb)) {}

    /// @return The indices (from 0) of the steps learning in the failed run.
    [[nodiscard]] const std::vector<std::size_t> &learning() const noexcept { return learning_; }
    /// @return Whether one of them sorts for an exact quantile.
    [[nodiscard]] bool sorts() const noexcept { return sorts_; }
    /// @return Whether a file or frame was written.
    [[nodiscard]] bool applying() const noexcept { return applying_; }
    /// @return DuckDB's first line.
    [[nodiscard]] const std::string &duckdb() const noexcept { return duckdb_; }
    /// @return DuckDB's first line.
    [[nodiscard]] const char *what() const noexcept override { return duckdb_.c_str(); }

private:
    std::vector<std::size_t> learning_;
    bool sorts_;
    bool applying_;
    std::string duckdb_;
};

/// Return the first line of DuckDB's message.
/// @param error DuckDB's error.
/// @return Its first line.
[[nodiscard]] std::string first_line(const duckdb::ErrorData &error);

/// The versions a report of sqlearn's bug names: sqlearn's, DuckDB's and
/// Python's. Never the data, nor anything learned from it.
struct Versions {
    std::string sqlearn;
    std::string duckdb;
    std::string python;
};

/// Keep the versions a report of sqlearn's bug names, for the process: the
/// bindings give them once, when the module loads.
/// @param versions The versions.
void set_versions(Versions versions);

/// Return the versions a report of sqlearn's bug names.
/// @return Those `set_versions` kept; until then "unknown" for sqlearn and
///     Python, and the DuckDB this library runs.
[[nodiscard]] Versions versions();

/// Return whether DuckDB's error starts a diagnosis, by its type alone: not
/// an interrupt, which is the user's; not running out of memory, which has a
/// diagnosis of its own (`OutOfMemory`); and not an error no step's SQL
/// can cause (a file or folder, a permission, the network, the connection,
/// a transaction, a resource in use, corrupt or unusable storage), which
/// would cost a read of the data a step for nothing.
/// @param error DuckDB's error.
/// @return Whether a step is looked for.
[[nodiscard]] bool diagnosable(const duckdb::ErrorData &error);

/// Return whether DuckDB's error, raised while running, is one of the
/// data's values, by its type alone: a value that does not convert, is out
/// of range, divides by zero, overflows a decimal, is too large, or is
/// refused as input. A built-in step failing so is the user's data not
/// suiting it, never sqlearn's bug.
/// @param error DuckDB's error.
/// @return Whether it is.
[[nodiscard]] bool of_the_data(const duckdb::ErrorData &error);

/// The step a diagnosis found failing: its index in the chain, from 0,
/// DuckDB's error, whether it failed while running (else DuckDB refused to
/// bind it), and the columns reaching it, when its probe knew them.
struct Failure {
    std::size_t index = 0;
    duckdb::ErrorData error;
    bool running = false;
    step::Schema schema;
    /// The statement that failed, as built, for `refuse_failed` to bind
    /// again; none from `attempt` itself.
    duckdb::unique_ptr<duckdb::SelectStatement> statement;
};

/// What step `k` (from 0) adds to the chain cut short after it: the
/// statements that read it, each whole (none for a step that adds nothing to
/// read), and the columns reaching the step, empty when not known.
struct Probe {
    std::vector<duckdb::unique_ptr<duckdb::SelectStatement>> statements;
    step::Schema schema;
};

/// Each step's probe, by its index.
using Probes = std::function<Probe(std::size_t)>;

/// Find the first step whose statements fail: for each step in order, each
/// of its statements bound, then run; the first refused or failing names it.
/// @param con The connection.
/// @param count The number of steps.
/// @param probes Each step's statements.
/// @return The step, or none when every statement runs (the failure is not
///     reproduced) or a rerun ran out of memory (the diagnosis abandoned).
/// @throws duckdb::InterruptException When the connection is interrupted
///     during a rerun, or a stop was asked for before one
///     (`interrupt_requested`): the diagnosis is abandoned.
/// @throws core::Stop When a step's method was stopped while a statement is
///     rebuilt (the user's interrupt in Python).
/// @throws std::bad_alloc When memory ran out.
[[nodiscard]] std::optional<Failure> first_failing(duckdb::Connection &con, std::size_t count,
                                                   const Probes &probes);

/// Read a chain's input alone, every value of the columns the failed
/// statement reads, as a diagnosis's first rerun, after DuckDB failed a
/// statement of the chain: when the data itself cannot be read (a view,
/// relation or file whose own query fails while it is read, or that DuckDB
/// now refuses), the error is the data's, never a step's, and no step is
/// looked for. A column no step reads is not read, so a broken one never
/// hides a step's own error. Nothing on the normal path calls it.
/// @param con The connection.
/// @param input The chain's input.
/// @param columns The input's columns the failed statement reads; every
///     column when none is given (an apply hands every column over).
/// @return True when the input reads whole, so the steps are looked for;
///     false when the rerun failed for a reason no step's SQL causes
///     (`diagnosable`), which abandons the diagnosis.
/// @throws core::UserError When the input fails while it is read, or DuckDB
///     refuses it, with DuckDB's first line, naming no step.
/// @throws duckdb::InterruptException When the connection is interrupted,
///     or a stop was asked for before the rerun (`interrupt_requested`).
/// @throws std::bad_alloc When memory ran out.
[[nodiscard]] bool input_reads(duckdb::Connection &con, const Input &input,
                               const std::optional<std::vector<std::string>> &columns = {});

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
/// first line. The one place a failing step is blamed. A built-in step
/// failing while running on the data's values (`of_the_data`) is the user's
/// data not suiting it, a `core::StepError`; any other failure of a
/// built-in step is sqlearn's bug, never the user's mistake: its error asks
/// for a report naming the step's call, the columns it reads with their
/// types and the versions, never the data nor anything learned from it.
/// @param placed The step; the columns it reads are asked of it, from the
///     columns reaching it, when none are given.
/// @param error DuckDB's error.
/// @param running Whether it failed while running, else while binding (or
///     planning, which `BindStatement` does too).
/// @throws core::StepError For a user's step, or a built-in step's failure
///     on the data's values, naming it and its position.
/// @throws core::Error For any other failure of a built-in step
///     (`step::Step::built_in`).
/// @param context The connection the statement was bound on, if known.
/// @param statement The statement DuckDB refused, if known: when DuckDB
///     refused it while binding (a binder's error, or its logical planner's
///     as a parser's) at a `max_expression_depth` lowered from DuckDB's
///     default, it is bound again, at the default, on `context` (the
///     setting put back after, on every way out; never run): when it binds
///     there, the refusal names the setting, never a step's SQL nor
///     sqlearn's bug; when it fails there too, the step is blamed for that
///     failure (`refuse_lowered_depth`).
/// @throws core::UserError For that refusal.
/// @throws duckdb::InterruptException When the connection is interrupted
///     while the statement is bound again.
[[noreturn]] void refuse_failed(const Placed &placed, const duckdb::ErrorData &error, bool running,
                                duckdb::ClientContext *context = nullptr,
                                const duckdb::SelectStatement *statement = nullptr);

} // namespace sq::compose
