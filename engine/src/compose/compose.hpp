/// @file
/// The compositor (spec §4.3 of docs/specs/native-engine-g3-steps.md, ADR
/// 0015): the one place sqlearn builds a run's SQL, as DuckDB's own trees.
/// A chain of steps over an input is one statement, a CTE map of stages:
/// `source`, the input's query; a data stage `sNN_<name>` a step, its
/// output; and a one-row learn stage `lNN_<name>`, `MATERIALIZED`, for each
/// step that learns, cross-joined into its data stage. The learn statement
/// runs as a tree (`Connection::Query(unique_ptr<SQLStatement>)`), never as
/// text, and returns one row holding every learned value. The apply
/// statement holds no learn stage: each learned value is written in as a
/// constant, and its text, printed once by DuckDB, is checked to read back;
/// written to a file, it runs as a tree inside DuckDB's `COPY ... TO`.
#pragma once

#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/statement/copy_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <cstddef>
#include <cstdint>

// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <mutex>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace sq::compose {

/// The data a chain reads: its query, parsed once, and its columns.
struct Input {
    duckdb::unique_ptr<duckdb::QueryNode> query;
    step::Schema schema;
};

/// Return the data a SQL query reads, as a chain's input.
/// @param con The connection the query runs on.
/// @param sql The query, as a relation's `sql_query()` gives it.
/// @return Its query node, parsed once by DuckDB's parser with the
///     connection's options, and its columns, bound once.
/// @throws core::UserError When DuckDB does not read the query, or it is
///     not one SELECT.
[[nodiscard]] Input input(duckdb::Connection &con, std::string_view sql);

/// A step in a chain: its position, from 1, its name, the columns reaching
/// it and those it reads.
struct Placed {
    const step::Step *step;
    int position;
    std::string name;
    std::vector<std::string> columns;
    /// The columns reaching it: the input's for the first step, the step
    /// before's output for any other.
    step::Schema schema;
};

/// The answers of the inspections a session made: each undeclared step's
/// kind, by its identity (`step::Step::identity`), so a step of one class and
/// settings is inspected once a session. Safe to share between threads.
class Inspections {
public:
    Inspections() = default;
    Inspections(const Inspections &) = delete;
    Inspections(Inspections &&) = delete;
    Inspections &operator=(const Inspections &) = delete;
    Inspections &operator=(Inspections &&) = delete;
    ~Inspections() = default;

    /// Return the answer remembered for an identity.
    /// @param identity The step's identity.
    /// @return Its kind, or nothing when none is remembered.
    [[nodiscard]] std::optional<step::Kind> recall(const std::string &identity) const;

    /// Remember the answer of an inspection.
    /// @param identity The step's identity.
    /// @param kind Its kind.
    void remember(const std::string &identity, step::Kind kind);

    /// Forget every answer, as a new session starts.
    void clear();

    /// Return how many answers are remembered.
    /// @return Their count.
    [[nodiscard]] std::size_t size() const;

private:
    mutable std::mutex mutex_;
    std::unordered_map<std::string, step::Kind> kinds_;
};

/// Return whether a step is static or dynamic (spec §4.2, ADR 0075, ADR
/// 0028): its declaration when it has one, trusted; else the answer
/// remembered for its identity; else the inspection, remembered when the step
/// has an identity: `to_learn` on the first column it reads (a column named
/// `x` of no type when it reads none), then `to_apply` with references in
/// place of its learned values (`step::Learned::references`, stage `learn`,
/// slots `v0`, `v1`, ...). One expression back is static; outputs back, or
/// anything else thrown (caught and never shown, as a value only learning
/// knows may be needed), is dynamic. A step declaring both kinds is refused by
/// `place`, not here.
/// @param step The step.
/// @param reaching The columns reaching it.
/// @param memory The session's inspections.
/// @return Its kind.
/// @throws core::StepError From the step's `inputs`, which an inspection does
///     not catch.
/// @throws duckdb::InterruptException When the connection is interrupted
///     during the inspection.
/// @throws core::Stop When the step's method was stopped (the user's
///     interrupt in Python); nothing is remembered.
/// @throws std::bad_alloc When memory ran out; nothing is remembered.
[[nodiscard]] step::Kind kind_of(const step::Step &step, const step::Schema &reaching,
                                 Inspections &memory);

/// Place steps in a chain over an input.
/// @param con The connection the input runs on: each step's output is bound
///     there once, for the schema the next step sees (a column graph will
///     replace it, spec §4.4).
/// @param input The chain's input.
/// @param steps The steps, in their order; each must outlive the result.
/// @return Each step placed, in order.
/// @throws core::StepError From a step's own method, for a step declaring
///     both kinds, or for a column it reads that does not reach it, naming
///     the step and its position.
/// @throws core::UserError When DuckDB refuses a step's output.
[[nodiscard]] std::vector<Placed> place(duckdb::Connection &con, const Input &input,
                                        std::span<const step::Step *const> steps);

/// Return the statement that learns a chain.
/// @param con The connection the input runs on: its catalogue tells which
///     functions are aggregates.
/// @param input The chain's input.
/// @param chain The chain, as `place` gives it.
/// @return The CTE map of spec §4.3 up to the last step that learns, and a
///     select of one row: each learn stage's row count, `n`, then its values,
///     `v0`, `v1`, …, in chain order; null when no step learns anything.
///     Aggregates nest at any depth, learned in levels before their learn
///     stage (ADR 0078): level 1's one-row stages named after it, level
///     `k`'s after `lNN_<name>_l<k>`. A level's standard deviations and
///     variances are learned in two one-row stages, `<level>_mean` and
///     `<level>_var`; its exact quantiles by one sort, in the one-row stage
///     `<level>_quantile` and the stages before it, `<level>_quantile_values`,
///     `_tally` and `_counts`; its modes in the one-row stage `<level>_mode`;
///     and each aggregate inside another in the one-row stage
///     `<level>_plain`.
/// @throws core::StepError For a marker not learned yet (the target's
///     statistics), an aggregate inside it, or a marker not as sq.agg builds
///     it.
/// @throws duckdb::InterruptException When the connection is interrupted
///     while the catalogue tells the aggregates.
/// @throws core::Error For a marker in what `to_apply` gives (a bug).
[[nodiscard]] duckdb::unique_ptr<duckdb::SelectStatement>
learn_statement(duckdb::Connection &con, const Input &input, std::span<const Placed> chain);

/// Learn a chain: run its learn statement as a tree and unpack its row.
/// @param con The connection the input runs on.
/// @param input The chain's input.
/// @param chain The chain, as `place` gives it.
/// @return What each step learned, in chain order (empty for a step that
///     learns nothing), after each step that learns was told by
///     `after_learn`.
/// @throws core::StepError For a step that learned from no rows, or from
///     a step's own method, naming the step and its position.
/// @throws core::UserError When DuckDB refuses the statement.
[[nodiscard]] std::vector<step::Values> learn(duckdb::Connection &con, const Input &input,
                                              std::span<const Placed> chain);

/// Return the statement that applies a chain: each step's `to_apply` with its
/// learned values written in as constants (`Learned::constants`), its outputs
/// named `<column>_<label>` (ADR 0035), the columns it does not touch passed
/// through in their order; no learn stage.
/// @param input The chain's input.
/// @param chain The chain, as `place` gives it.
/// @param values What each step learned, in chain order, as `learn` gives it.
/// @return The CTE map of the source and a data stage a step, and a select of
///     the last stage's columns under their names.
/// @throws core::StepError From a step's own method, naming the step and its
///     position.
/// @throws core::Error For a marker in what `to_apply` gives (a bug).
[[nodiscard]] duckdb::unique_ptr<duckdb::SelectStatement>
apply_statement(const Input &input, std::span<const Placed> chain,
                std::span<const step::Values> values);

/// Return an apply statement as the text duckdb-python reads, checked to
/// read back: DuckDB's `ToString`, then the text bound on the connection
/// gives the names and types the tree gives.
/// @param statement The apply statement.
/// @param con The connection it runs on.
/// @return Its text.
/// @throws core::UserError When DuckDB refuses the statement itself.
/// @throws core::Error When the text does not read back as the tree, naming
///     the column and both types (a bug).
[[nodiscard]] std::string apply_sql(const duckdb::SelectStatement &statement,
                                    duckdb::Connection &con);

/// A file format DuckDB's `COPY ... TO` writes that sqlearn names (spec
/// §4.5, ADR 0100): the formats of the extensions the module links. Excel,
/// Delta, Iceberg and the rest are extensions it does not, and DuckDB's own
/// `COPY` names more formats only for reading back what it wrote.
enum class FileFormat : std::uint8_t {
    parquet, ///< Parquet.
    csv,     ///< CSV, with a header row.
    json,    ///< JSON, one object a line.
};

/// Return DuckDB's name for a file format, as `COPY`'s `FORMAT` takes it.
/// @param format The format.
/// @return `parquet`, `csv` or `json`.
[[nodiscard]] std::string_view format_name(FileFormat format);

/// Return the statement that writes an apply statement's rows to a file:
/// `COPY (<query>) TO '<path>' (FORMAT <format>)` as DuckDB's tree, never as
/// text, so the path is a string of the tree, never quoted into SQL. A CSV
/// file is given its header row, a JSON file one object a line, each said
/// in the options rather than left to DuckDB's defaults.
/// @param statement The apply statement, as `apply_statement` gives it;
///     copied.
/// @param path The file to write, UTF-8.
/// @param format Its format.
/// @return The statement.
[[nodiscard]] duckdb::unique_ptr<duckdb::CopyStatement>
copy_statement(const duckdb::SelectStatement &statement, std::string path, FileFormat format);

/// Write an apply statement's rows to a file: DuckDB runs `copy_statement`'s
/// tree on the connection, streaming, never through memory of sqlearn's.
/// @param con The connection the statement runs on.
/// @param statement The apply statement.
/// @param path The file to write, UTF-8; written over when it exists.
/// @param format Its format.
/// @throws core::UserError When DuckDB cannot write it (its folder missing,
///     or not writable), naming the path, with DuckDB's reason.
void write(duckdb::Connection &con, const duckdb::SelectStatement &statement,
           const std::string &path, FileFormat format);

/// Return the expression that computes an aggregate a step learns: the one
/// place an aggregate is rendered (#99's seam, where a mean may become
/// `sqlearn_avg` once it exists).
/// @param aggregate The aggregate, as `to_learn` gave it.
/// @return Its expression in the learn stage, a copy.
[[nodiscard]] expr::Tree render(const duckdb::ParsedExpression &aggregate);

/// Return a stage's name, so a failure is traced back to its step.
/// @param position The step's position in the chain.
/// @param name The step's name.
/// @param learn Whether to name the learn stage (`l`) or the data stage
///     (`s`).
/// @return `s03_scale` or `l03_scale`.
[[nodiscard]] std::string stage_name(int position, std::string_view name, bool learn);

} // namespace sq::compose
