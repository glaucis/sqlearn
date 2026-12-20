/// @file
/// The compositor (spec §4.3 of docs/specs/native-engine-g3-steps.md, ADR
/// 0015): the one place sqlearn builds a run's SQL, as DuckDB's own trees.
/// A chain of steps over an input learns in runs (the planner's, plan.hpp),
/// each one statement, a CTE map of stages: `source`, the input's query; a
/// data stage `sNN_<name>` a step, its output; and a one-row learn stage
/// `lNN_<name>`, `MATERIALIZED`, for each step learning in the run,
/// cross-joined into its data stage. A learn statement runs as a tree
/// (`Connection::Query(unique_ptr<SQLStatement>)`), never as text, and returns one row holding
/// every learned value. The apply statement holds no learn stage: each learned value is written in
/// as a constant, and its text, printed once by DuckDB, is checked to read back; written to a file,
/// it runs as a tree inside DuckDB's `COPY ... TO`.
#pragma once

#include "core/error.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/client_context.hpp"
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
#include <utility>
#include <vector>

namespace sq::compose {

/// DuckDB refused or failed a statement sqlearn built and ran itself (a
/// learn run, an apply checked or written to a file): the error the user
/// reads when no step is found, with DuckDB's own, which a diagnosis reads
/// by its type and facts. Never an interrupt or running out of memory.
class Refused : public core::UserError {
public:
    /// Hold DuckDB's error under sqlearn's words.
    /// @param what What failed.
    /// @param error DuckDB's error, its message the why.
    /// @param fix The fix.
    Refused(std::string what, duckdb::ErrorData error, std::string fix)
        : core::UserError(std::move(what), error.Message(), std::move(fix)),
          error_(std::move(error)) {}

    /// Return DuckDB's error.
    /// @return It.
    [[nodiscard]] const duckdb::ErrorData &error() const noexcept { return error_; }

private:
    duckdb::ErrorData error_;
};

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

/// A step in a chain as a run builds it: its position, from 1, its name,
/// the columns reaching it and those it reads.
struct Placed {
    const step::Step *step;
    int position;
    std::string name;
    std::vector<std::string> columns;
    /// The columns reaching it: the input's for the first step, the step
    /// before's output for any other (passed on as it is, or as it will be
    /// once applied, for a step not applied in the run).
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

    /// Return the session this memory is in: it changes each time `clear`
    /// forgets the answers, so an inspection takes it before it starts.
    /// @return The generation.
    [[nodiscard]] std::size_t generation() const;

    /// Remember the answer of an inspection, unless the memory was cleared
    /// since the inspection began: an answer of a session that has ended is
    /// no answer of the new one.
    /// @param identity The step's identity.
    /// @param kind Its kind.
    /// @param generation The memory's generation when the inspection began.
    void remember(const std::string &identity, step::Kind kind, std::size_t generation);

    /// Forget every answer, as a new session starts.
    void clear();

    /// Return how many answers are remembered.
    /// @return Their count.
    [[nodiscard]] std::size_t size() const;

private:
    mutable std::mutex mutex_;
    std::unordered_map<std::string, step::Kind> kinds_;
    std::size_t generation_ = 0;
};

/// Return whether a step is static or dynamic (spec §4.2, ADR 0075, ADR
/// 0028; #126 G5, G7). A declared dynamic step, and a built-in step's
/// declaration, are trusted. Else the answer remembered for its identity;
/// else the inspection, remembered when the step has an identity:
/// `to_learn` on the first column it reads (a column named `x` of no type
/// when it reads none), then `to_apply` asked with two sets of stand-ins for
/// its learned values: references into a learn stage (stage `learn`, slots
/// `v0`, `v1`, ...), then typed constants of the types `to_learn`'s
/// aggregates bind to on that column (bound, no data read). The step is
/// static only when both answers are one expression and the same tree once
/// the references are read as the constants (`detail::same_output`); a step
/// learning nothing is asked once. Outputs back, different answers, anything
/// thrown (caught and never shown, as a value only learning knows may be
/// needed), or aggregates DuckDB does not bind, make it dynamic. A user's
/// declared static step is checked by the same two sets once per identity:
/// different answers are a lie, refused; a failure leaves the declaration
/// trusted, for learning to raise. On doubt (a failure, a learned value read
/// through `step::Learned`, the two sets answered otherwise), the stronger
/// test (#126): the references asked again, a different answer or a failure
/// once only refused; then, when the two sets agreed, one set an extreme
/// constant the learned types take (NULL, 0, NaN, the infinities, the
/// largest finite value, the empty text), a different answer or a failure
/// making an undeclared step dynamic and a declared one's different answer
/// a lie. The extremes expose a branch on the answer's tree or a value's
/// text; a Python step reading a constant's `.value` sees it only where the
/// bridge hands the constant over as a literal (NaN crosses as a cast, the
/// infinities as written SQL, the zeros of HUGEINT, UHUGEINT, DECIMAL and
/// FLOAT as casts).
/// A step declaring both kinds is refused by the planner and `learn_chain`,
/// not here.
/// @param step The step.
/// @param reaching The columns reaching it.
/// @param memory The session's inspections.
/// @param context The connection's context, to bind the aggregates' types.
/// @return Its kind.
/// @throws step::NeedsLearned For a user's step declared static whose two
///     answers differ, naming the first learned value whose constant changes
///     its answer; the caller refuses it with the step's position.
/// @throws step::Nondeterministic When the same references gave two
///     answers; never remembered, the caller refuses it with the step's
///     position (`step::refuse_nondeterministic`).
/// @throws core::StepError From the step's `inputs`, which an inspection does
///     not catch.
/// @throws duckdb::InterruptException When the connection is interrupted
///     during the inspection.
/// @throws core::Stop When the step's method was stopped (the user's
///     interrupt in Python); nothing is remembered.
/// @throws std::bad_alloc When memory ran out; nothing is remembered.
[[nodiscard]] step::Kind kind_of(const step::Step &step, const step::Schema &reaching,
                                 Inspections &memory, duckdb::ClientContext &context);

/// Ask a user's step declared dynamic its typed stand-ins twice, as values,
/// once per class and settings (#126): nondeterminism the stand-ins show is
/// refused, as an undeclared step's is. Learning calls it before the step's
/// first answer to its real values, the columns reaching it known.
/// Nondeterminism only the real values show is not seen: learn keeps the
/// first real answer (KNOWN).
/// @param step The step.
/// @param reaching The columns reaching it.
/// @param memory The session's inspections, where a step asked is
///     remembered by its identity; one that could not be asked (no column,
///     `to_learn` failed, its aggregates do not bind) is not.
/// @param context The connection's context.
/// @throws step::Nondeterministic When the same stand-ins gave two answers;
///     the caller refuses it with the step's position.
/// @throws duckdb::InterruptException, core::Stop, std::bad_alloc As
///     `kind_of`.
void check_dynamic(const step::Step &step, const step::Schema &reaching, Inspections &memory,
                   duckdb::ClientContext &context);

/// When one step of a chain learns, and what it reads from.
struct StepRuns {
    /// The run it learns in, from 0 (a static step that learns nothing gets
    /// the run its inputs allow).
    int learn_run;
    /// The run from which its outputs reach later steps: its learn run for a
    /// static step, the run after for a dynamic one.
    int apply_run;
    /// The earlier steps whose outputs or removals decide what it reads,
    /// followed back through the graph of columns, as their indices in the
    /// chain from 0, ascending; not an ordering of runs (a step it depends
    /// on may apply in a run after this one learns).
    std::vector<int> depends_on;
    /// Its kind, declared or inspected.
    step::Kind kind;
};

/// The runs of a chain.
struct Runs {
    /// Each step's runs, in chain order.
    std::vector<StepRuns> steps;
    /// The run that produces the chain's output, every column of it ready.
    int feed_run = 0;
    /// The number of runs: `feed_run + 1`, since the output needs every
    /// column. The planner's count, which learning raises, never lowers,
    /// when a step learned or applied in a later run than planned; a step
    /// planned static that its real values showed dynamic learns again in a
    /// run of its own, so each relearn costs a statement and a run.
    int count = 1;
};

/// The reason of the exact quantiles' one sort (`Pass::reason`): the read a
/// diagnosis of running out of memory looks for to blame the median, by
/// sqlearn's own label, never DuckDB's text.
inline constexpr std::string_view quantiles_sort = "the exact quantiles' sort";

/// One read of the data inside a run (spec §4.4, ADR 0078), one a stage that
/// reads it, as DuckDB's plan does: the run, the step's position (from 1)
/// and name, the stage reading, and why the read is needed, one of `"the
/// learn stage"` (a step's own aggregates, read with its standard
/// deviations' first pass where it has one), `"level <k> of nested
/// aggregates"` (a read the values of a lower level must be complete for),
/// `"the standard deviation's first pass"` (one no other aggregate shares),
/// `"the standard deviation's second pass"`, `"the exact quantiles'
/// counts"`, `"the exact quantiles' sort"` and `"the mode's counts"`.
struct Pass {
    int run;
    int position;
    std::string step;
    std::string stage;
    std::string reason;
};

/// What a chain learned: its runs as they ran (the planner's, a step
/// deferred to a later run where the data showed its plan unsafe, a run
/// more for each step its real values showed dynamic), every
/// pass of every run, and each step's values, in chain order (empty for a
/// step that learns nothing).
/// A user's step's answers of `to_apply` with its real values, by column,
/// in the order given (#126): each made by one call, then used for every
/// purpose, never asked again: the check of a static step, every run that
/// applies the step, and the copy `apply` builds from.
using Answers = std::vector<std::pair<std::string, step::Applied>>;

/// The columns a step created (those with a label of their own, never a
/// column written back under its own name), each as `<column>_<label>`
/// before numbering and the name it took, in the stage's order.
using CreatedNames = std::vector<std::pair<std::string, std::string>>;

/// The names of the columns each step creates (#126, #128): given by the
/// naming rule over the data learned on, then kept. Applied, a step's
/// created output keeps the name it learned, matched by what it stands for
/// (`<column>_<label>`, in order among equal ones), never numbered again,
/// and data reaching the step that holds a column of that name is refused:
/// it would stand where the output should.
struct Created {
    /// Each step's names given at learn, in chain order; empty, or empty
    /// for a step, to name as the naming rule does.
    std::span<const CreatedNames> learned;
    /// Where to write each step's names given here, in chain order; none
    /// to keep nothing.
    std::vector<CreatedNames> *given = nullptr;
};

struct Learning {
    Runs runs;
    /// Every read of the data a run made, in the order they ran. The passes of
    /// learning a plan the data showed unsafe, and so discarded for another,
    /// stay: they are reads that happened, and the count reports what was read,
    /// not what the final plan would have read. So do those of a run learned
    /// again because a step's real values showed it dynamic, under that run's
    /// number; the relearn has a number of its own.
    std::vector<Pass> passes;
    std::vector<step::Values> values;
    /// The kind each step learned as: dynamic where the data showed it so
    /// (a step inspected static whose `to_apply` needed its values on the
    /// real columns), which the inspection's memory, keyed by class and
    /// settings, does not hold; none for a step that learned nothing.
    /// `apply_chain` applies a step as it learned.
    std::vector<std::optional<step::Kind>> kinds;
    /// Each user's step's answers with its real values, those learning
    /// made (`Answers`); empty for a built-in step and for a column no run
    /// applied with its real values.
    std::vector<Answers> answers;
};

/// Learn a chain in runs (spec §4.4, ADR 0074): the planner's runs
/// (`plan_runs`), then one statement a run, run *r* learning the steps the
/// planner put in it over the input with every step of an earlier run
/// applied with its real values (a dynamic step's `to_apply` is called with
/// them alone), each step's `to_learn` and `to_apply` called once a run, and
/// each step's output bound alone over a stand-in of its input, never the
/// chain so far again. Where the data shows the plan unsafe (a step not
/// applied in the run writes a column a step learning in it reads, a step's
/// kind differs from its inspection, or a step learned past an unapplied one
/// would read other columns once the chain applies whole), the step waits
/// for a later run: a wrong guess costs a run, never a wrong result. Every
/// step is then told by `after_learn`, the last step first, and what it
/// keeps to itself is dropped.
/// @param con The connection the input runs on.
/// @param input The chain's input.
/// @param steps The steps, in order; each must outlive the call.
/// @param memory The session's inspections, for an undeclared step's kind.
/// @return Its runs, passes and values.
/// @throws core::StepError For a step that learned from no rows, a column a
///     step reads that does not reach it, a step declaring both kinds or a
///     suffix without keep, or from a step's own method, naming the step and
///     its position.
/// @throws core::UserError When DuckDB refuses a statement.
/// @throws duckdb::InterruptException When the connection is interrupted.
/// @throws core::Stop When a step's method was stopped (the user's interrupt
///     in Python).
[[nodiscard]] Learning learn_chain(duckdb::Connection &con, const Input &input,
                                   std::span<const step::Step *const> steps, Inspections &memory);

/// Return the statement of a chain's first run, as `learn_chain` would run
/// it: the CTE map of spec §4.3 up to the last step learning in it, and a
/// select of one row, each learn stage's row count `n`, then its values
/// `v0`, `v1`, …, in chain order. Aggregates nest at any depth, learned in
/// levels before their learn stage (ADR 0078): level 1's one-row stages named
/// after it, level `k`'s after `lNN_<name>_l<k>`. A level's standard
/// deviations and variances are learned in `<level>_mean` and `<level>_var`;
/// its exact quantiles by one sort, in `<level>_quantile` and the stages
/// before it, `<level>_quantile_values`, `_tally` and `_counts`; its modes in
/// `<level>_mode`; and each aggregate inside another in `<level>_plain`.
/// @param con The connection the input runs on.
/// @param input The chain's input.
/// @param steps The steps, in order.
/// @param memory The session's inspections.
/// @return The statement; null when no step learns in the first run.
/// @throws core::StepError As `learn_chain`.
[[nodiscard]] duckdb::unique_ptr<duckdb::SelectStatement>
learn_statement(duckdb::Connection &con, const Input &input,
                std::span<const step::Step *const> steps, Inspections &memory);

/// Return the statement that applies a chain: each step's `to_apply` with
/// its learned values written in as constants (`Learned::constants`), its
/// outputs named `<column>_<label>` (ADR 0035), the columns it does not touch
/// passed through in their order; no learn stage. Each step's output is
/// bound alone, over a stand-in of its input, for the columns the next step
/// sees.
/// @param con The connection the input runs on.
/// @param input The chain's input.
/// @param steps The steps, in order.
/// @param values What each step learned, in chain order, as `learn_chain`
///     gives it.
/// @param bind_every Bind the last step's stage too, as every other step's
///     is: the diagnosis after DuckDB refused the statement (`apply_sql`,
///     or `write` for a file), so the step it refuses is named. Off on the normal path, where the
///     statement is prepared whole once.
/// @param memory The session's inspections, for an undeclared step's kind:
///     a dynamic step's `to_apply` takes its values as values, a static
///     step's as exact-typed constants (spec §4.2). None counts an
///     undeclared step static.
/// @param kinds The kind each step learned as (`Learning::kinds`), in
///     chain order, used before its declaration and the inspection; empty,
///     or none for a step, when not known.
/// @param answers Each step's answers with its real values (`Answers`), in
///     chain order: a user's step's column found there is not asked again,
///     and one asked is added; on return each user's step's entry holds the
///     answers of the columns it applied to, in order. None asks every step.
/// @param created The names the steps created at learn, to refuse a column
///     of the data that takes one, and where to keep those created here
///     (`Created`); none for neither.
/// @return The CTE map of the source and a data stage a step, and a select of
///     the last stage's columns under their names.
/// @throws core::StepError From a step's own method, for a column a step
///     reads that does not reach it, a step declaring both kinds or a suffix
///     without keep, naming the step and its position; when DuckDB refuses a
///     step's output, naming the column it lacks when it lacks one.
/// @throws core::Error For values not one entry a step, or a marker in what
///     `to_apply` gives (a bug).
[[nodiscard]] duckdb::unique_ptr<duckdb::SelectStatement>
apply_chain(duckdb::Connection &con, const Input &input, std::span<const step::Step *const> steps,
            std::span<const step::Values> values, bool bind_every = false,
            Inspections *memory = nullptr, std::span<const std::optional<step::Kind>> kinds = {},
            std::vector<Answers> *answers = nullptr, Created *created = nullptr);

// The stack DuckDB takes to bind and plan a chain, by recursion one stage
// within the other, from which every bound of sqlearn's on the stack follows
// (#132; ADR 0103): `stack_per_level` a level of the statement's depth
// (`depth_of`), `stack_reserve` for the rest (the caller's frames, DuckDB's
// planning and execution, a learn statement's own). Measured 2026-12-18 with
// `memory::deepest_on_a_stack`, the deepest a thread of a 16 MiB stack went,
// at two chain lengths (`test_contract_chains.py` and `test_apply.cpp` print
// them on each place):
//
//   place, build                   a level    fixed
//   macOS arm64, release (C++)     3,232 B    the apply statement's bind,
//                                             about 10 KB
//   macOS arm64, dev (Python)      3,232 B    13.5 KB static steps' learn;
//                                             264 to 335 KB a learn of
//                                             steps learning in a row (0.8
//                                             to 1.1 KB a level); 208 to 270
//                                             KB a lazy relation's read
//                                             (DuckDB's execution); the
//                                             read 3,458 B a step at 30 and
//                                             90 steps
//   macOS arm64, AddressSanitizer  13,344 B   38 KB the apply statement's
//   (C++)                                     bind
//   Linux arm64, release (C++)     3,344 B    the apply statement's bind
//   Linux arm64, dev (Python)      3,344 B    21 KB static steps' learn;
//                                             407 KB a learn of steps
//                                             learning in a row (2.3 KB a
//                                             step, 0.8 a level); 248 KB a
//                                             lazy relation's read
//   Windows arm64, dev (Python,    4,506 B    20 KB static steps' learn;
//   MSVC)                                     375 KB a learn of steps
//                                             learning in a row (3.9 KB a
//                                             step, 1.3 a level); 122 KB a
//                                             lazy relation's read, 5,079 B
//                                             a step at 30 and 80 steps;
//                                             the main thread 1,975 KiB
//                                             left
//
// Steps learning a median, an interquartile range and a mode (stages whose
// subqueries DuckDB binds one within the other, each counted a level by
// `depth_of`, #126's Task 13), measured 2026-12-19 by `test_runs.cpp`'s
// printed test, between chains of 97 and 289 levels learned and 103 and 303
// read: macOS release 495 B a level learned (289 KB fixed), 2,816 B read
// (135 KB); AddressSanitizer 4,998 B learned (1.52 MB fixed), 16,263 B read
// (852 KB); every total under the bound. The Python test prints the same
// for each place (33 KB a step of about 12 levels learned on macOS, dev).
//
// A lazy relation's read is not linear in its depth: on macOS it grows 6,496
// B a step from 20 to 55 steps and then stays at 423 KB from 70 to 90, a
// fixed cost of DuckDB's that saturates (the reserve's), past which the
// binder's level takes over; a slope of two lengths depends on the lengths.
// Every total measured, at every length and place, is under `stack_per_level`
// times its depth plus `stack_reserve`, with a third of a level's room or
// more to spare.
//
// Windows arm64 (dev, Python, MSVC) at #126 Task 13's round 2 (9624b716):
// the main thread 1,976 KiB left; static steps learned 4,506 B a step (one
// level each); steps learning in a row 4,045 B a step (three levels, so
// 1,348 B a level), 367 KB fixed; a lazy relation's read 7,958 B a step
// (one level each) at 20 and 55 steps, 33 KB fixed; sorting steps learned
// 40,960 B a step (about 12 levels, so 3,413 B a level), 45 KB fixed, and
// their lazy read 7,958 B a step.
//
// The constants: the largest cost a level measured (7,958 B, Windows' read)
// times about 1.5 (12 KiB), and a reserve about 1.25 times the largest fixed
// cost measured (407 KB, Linux; Windows 375 KB); AddressSanitizer's own, its
// largest cost a level (16,263 B, macOS's read of sorting steps) times about
// 1.5 (24 KiB), found by the compiler's own feature test, not a flag (only
// the C++ tests run sanitized: a constant covering both would refuse a 1 MiB
// thread's chain at a handful of levels in release). MSVC's dev build
// is AddressSanitizer too (`flags.bzl`), so its 2 MiB reserve refuses any
// chain learned on a C++ test's main thread there (1 MiB on Windows); no
// compose test runs on Windows today, and one that does runs on a larger
// thread.
#if defined(__SANITIZE_ADDRESS__)
#define SQ_STACK_ADDRESS_SANITIZER 1
#elif defined(__has_feature)
#if __has_feature(address_sanitizer)
#define SQ_STACK_ADDRESS_SANITIZER 1
#endif
#endif
#if defined(SQ_STACK_ADDRESS_SANITIZER)
/// The stack a level of a chain takes to bind, with room.
inline constexpr std::size_t stack_per_level = std::size_t{24} * 1024U;
/// The stack kept beside the levels.
inline constexpr std::size_t stack_reserve = std::size_t{2048} * 1024U;
#else
/// The stack a level of a chain takes to bind, with room.
inline constexpr std::size_t stack_per_level = std::size_t{12} * 1024U;
/// The stack kept beside the levels.
inline constexpr std::size_t stack_reserve = std::size_t{512} * 1024U;
#endif
#undef SQ_STACK_ADDRESS_SANITIZER

/// A thread of a 1 MiB stack (a program's main thread on Windows).
inline constexpr std::size_t small_stack = std::size_t{1} << 20U;

/// What such a thread spends before a learn reads the stack left: its guard
/// page where the system takes it from the size asked (pages are 16 KiB on
/// macOS arm64, 4 KiB elsewhere) and the frames from its start to the check
/// (under 1 KiB on the seam's thread on macOS). An empirical margin, not a
/// bound: a 1 MiB reader that spends more than this before the check sees
/// the warning start a level or so later than the bound's refusal.
inline constexpr std::size_t small_stack_spent = std::size_t{32} * 1024U;

/// The depth of a statement a thread of a 1 MiB stack binds, its read
/// included, under the bound above: the bound's own answer on such a thread
/// (`(left - stack_reserve) / stack_per_level`, its stack left at most
/// `small_stack - small_stack_spent`), so the warning of a lazy relation
/// deeper (ADR 0046) is never more generous than the bound at learn and
/// apply.
inline constexpr std::size_t small_stack_levels =
    stack_reserve + small_stack_spent >= small_stack
        ? 0
        : (small_stack - small_stack_spent - stack_reserve) / stack_per_level;

/// Return a statement's depth as the compositor counts it (`count_depths`):
/// its deepest stage, the select over it, and DuckDB's levels beyond.
/// @param statement The statement `apply_chain` built.
/// @return The depth.
[[nodiscard]] std::size_t depth_of(const duckdb::SelectStatement &statement);

/// Say whether a run is watched for a Ctrl-C (the bindings' watcher, for
/// the run it watches); either way a request to stop is forgotten.
/// @param watched True when the run starts, false when it ends.
void watch_runs(bool watched) noexcept;

/// Ask the watched run to stop before its next statement: set by a SIGINT
/// seen while sqlearn runs (the bindings' watcher), lock-free, so a signal
/// handler may set it. DuckDB forgets an interrupt at the start of each
/// statement, so the runs check this before each (#126, #130). With no run
/// watched it does nothing, so no later run, unwatched, reads it.
void request_interrupt() noexcept;

/// Return whether the watched run was asked to stop.
/// @return True when a run is watched and `request_interrupt` was called
///     since it began.
[[nodiscard]] bool interrupt_requested() noexcept;

/// Bind an apply statement whole, reading no data: a chain each of whose
/// stages binds alone may still fail together, and learn refuses it then,
/// so a chain that learns applies (#126).
/// @param con The connection.
/// @param statement The statement `apply_chain` built.
/// @throws duckdb::InterruptException When the connection was interrupted.
/// @throws Refused When DuckDB refuses it.
void bind_whole(duckdb::Connection &con, const duckdb::SelectStatement &statement);

/// Return an apply statement as the text duckdb-python reads, checked to
/// read back: DuckDB's `ToString`, then the text bound on the connection
/// gives the names and types the tree gives.
/// @param statement The apply statement.
/// @param con The connection it runs on.
/// @return Its text.
/// @throws Refused When DuckDB refuses the statement itself.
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
/// @throws Refused When DuckDB cannot write it (its folder missing, or not
///     writable, or a step failing while it runs), naming the path, with
///     DuckDB's reason; a diagnosis may name the step (`diagnose_apply`).
/// @throws core::UserError When DuckDB failed for a reason no step's SQL
///     causes (`diagnosable`), naming the path.
/// @throws OutOfMemory When DuckDB ran out of memory (`applying()`), the
///     message the bindings'.
/// @throws duckdb::InterruptException When the connection is interrupted.
void write(duckdb::Connection &con, const duckdb::SelectStatement &statement,
           const std::string &path, FileFormat format);

/// Find the step that made an apply fail, after DuckDB refused or failed what
/// sqlearn ran itself (a file written, a frame handed over): each step's
/// stage bound alone, then the chain cut short after each step run in
/// order, every value of its last stage read, until one fails (ADR 0075).
/// Nothing on the normal path calls it. It returns when no step fails, so
/// the caller raises its own error.
/// @param con The connection the input runs on.
/// @param input The chain's input.
/// @param steps The steps, in order.
/// @param values What each step learned, as `apply_chain` takes them.
/// @param memory The session's inspections, as `apply_chain` takes them.
/// @param kinds The kind each step learned as, as `apply_chain` takes them.
/// @param run Whether to run the chain cut short (a file written, a frame
///     handed over), else only bind each step's stage (a relation handed
///     back, which stays lazy).
/// @throws core::StepError Naming the first step refused or failing, with
///     DuckDB's first line, why and the fix.
/// @throws duckdb::InterruptException When the connection is interrupted
///     during a rerun.
void diagnose_apply(duckdb::Connection &con, const Input &input,
                    std::span<const step::Step *const> steps, std::span<const step::Values> values,
                    Inspections *memory, std::span<const std::optional<step::Kind>> kinds,
                    bool run);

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
