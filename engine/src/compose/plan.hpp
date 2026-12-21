/// @file
/// The planner (spec §4.4 of docs/specs/archived/native-engine-g3-steps.md, ADR 0074):
/// the run each step of a chain learns in, from a graph of columns, before
/// any SQL is built or run. Each step goes in the earliest run its own inputs
/// allow; a run is split only where a dynamic step's learned values decide
/// the columns a later step reads, or the output needs them.
#pragma once

#include "compose/compose.hpp"
#include "step/step.hpp"

#include "duckdb/main/client_context.hpp"

#include <optional>
#include <span>
#include <string>

namespace sq::compose {

/// Plan the runs of a chain (ADR 0074, the old `_plan.py`'s meaning). A
/// column is ready in run 0 when it is the input's, in a step's learn run
/// when a static step writes it, and in the run after when a dynamic step
/// writes it. A dynamic step's created columns are one group of unknown names,
/// of the type it `creates` (any type when it declares none). A step with no
/// `cols` reads every column reaching it, the unknown groups included, and
/// depends on every step before it; a selector reads an unknown group only
/// when it may: a list of names when a name it asks is not known, any other
/// rule when it may match the group's type. `keeps_inputs` writes each input
/// back under its own name, ready the run after; `copies_inputs` with `keep`
/// adds an unknown copy of each input, of its type. A static step's created
/// columns are named by the compositor's one naming (ADR 0035), from its
/// `to_apply` called once a column with references in place of its learned
/// values. A column the step returns unchanged keeps its type; any other
/// output of one expression, and any unknown group a static step writes, is
/// of a type not known (a cast changes it), which any selector may match; a
/// labelled output has the type the step `creates`, any when it declares
/// none. The schema reaching each step is computed here, never by preparing
/// SQL.
/// @param input The columns of the chain's input.
/// @param chain The steps, in order.
/// @param memory The session's inspections, for an undeclared step's kind.
/// @param context The connection's context, for the inspections' binding.
/// @return Each step's runs, the run feeding the output, and the count.
/// @throws core::StepError For a step declaring both kinds, from a step's
///     `inputs` (the known columns' types are exact, so its refusal repeats
///     on the real schema), from a declared static step's `to_learn` or
///     `to_apply` on a column of a known type, or for a step giving one
///     column itself twice, naming the step and its position.
/// @throws core::Error From a step's `inputs`, a bug.
/// @throws duckdb::InterruptException When the connection is interrupted
///     during a step's method.
/// @throws core::Stop When a step's method was stopped (the user's
///     interrupt in Python).
/// @throws std::bad_alloc When memory ran out.
[[nodiscard]] Runs plan_runs(const step::Schema &input, std::span<const step::Step *const> chain,
                             Inspections &memory, duckdb::ClientContext &context);

/// Refuse a dynamic step whose declarations, which `plan_runs` trusted, do
/// not describe the columns it made (#126 G3, G4): called once its outputs
/// are bound, before any later step learns on them. Its created columns
/// (those whose names did not reach it) are each of the type it `creates`,
/// when it declares one; without `keep`, `keeps_inputs` true writes each
/// column it reads back under its own name, of its own type, and stated
/// false writes none back (unset, a column written back is one it creates);
/// with `keep`, `copies_inputs` makes one new column of each read column's
/// type, the rest of the type it creates. Types are compared as DuckDB's
/// types, never as their names.
/// A built-in step's declarations are sqlearn's own, checked only while
/// `checks_built_ins` is on (a build without NDEBUG, or sqlearn's own tests):
/// a wrong one is then raised as sqlearn's bug, so a test catches it. Off (a
/// release build, the user's), none is checked, and a wrong one costs a run
/// as the chain learns again (ADR 0074), never an error for the user.
/// @param placed The step: the columns reaching it, and those it read.
/// @param after The columns after it, as bound.
/// @param from Each column's source, as the step's data stage recorded it
///     (`Frame::from`): the column it read that the column was made from.
/// @throws core::StepError For a user's step, naming it, its position and
///     the column, with what it declared and what it made.
/// @throws core::Error For a built-in step, while `checks_built_ins` is on.
void refuse_untrue(const Placed &placed, const step::Schema &after,
                   std::span<const std::optional<std::string>> from);

/// Turn the check of built-in steps' declarations on or off, for the
/// process: on by default in a build without NDEBUG, off with it; sqlearn's
/// tests, which run the release build, turn it on.
/// @param on Whether to check them.
void check_built_ins(bool on) noexcept;

/// Return whether built-in steps' declarations are checked.
/// @return Whether they are.
[[nodiscard]] bool checks_built_ins() noexcept;

} // namespace sq::compose
