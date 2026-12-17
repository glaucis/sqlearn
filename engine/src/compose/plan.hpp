/// @file
/// The planner (spec §4.4 of docs/specs/native-engine-g3-steps.md, ADR 0074):
/// the run each step of a chain learns in, from a graph of columns, before
/// any SQL is built or run. Each step goes in the earliest run its own inputs
/// allow; a run is split only where a dynamic step's learned values decide
/// the columns a later step reads, or the output needs them.
#pragma once

#include "compose/compose.hpp"
#include "step/step.hpp"

#include <span>
#include <vector>

namespace sq::compose {

/// When one step of a chain learns, and what it reads from.
struct StepRuns {
    /// The run it learns in, from 0 (a static step that learns nothing gets
    /// the run its inputs allow).
    int learn_run;
    /// The run from which its outputs reach later steps: its learn run for a
    /// static step, the run after for a dynamic one.
    int apply_run;
    /// The earlier steps whose outputs it reads, followed back through the
    /// graph of columns, as their indices in the chain from 0, ascending.
    std::vector<int> depends_on;
    /// Its kind, declared or inspected.
    step::Kind kind;
};

/// The runs of a chain.
struct Runs {
    /// Each step's runs, in chain order.
    std::vector<StepRuns> steps;
    /// The run that produces the chain's output, every column of it ready.
    int feed_run;
    /// The number of runs: `feed_run + 1`, since the output needs every
    /// column.
    int count;
};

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
/// values; a replaced column keeps its type, a created one has the type the
/// step `creates`, and is unknown, name and type, when it declares none. The
/// schema reaching each step is computed here, never by preparing SQL.
/// @param input The columns of the chain's input.
/// @param chain The steps, in order.
/// @param memory The session's inspections, for an undeclared step's kind.
/// @return Each step's runs, the run feeding the output, and the count.
/// @throws core::StepError For a step declaring both kinds, from an
///     undeclared step's `inputs` while it is inspected, from a declared
///     static step's `to_learn` or `to_apply`, or for a step giving one
///     column itself twice, naming the step and its position. A step's
///     `inputs` refusing the planned columns is not raised here: learning
///     refuses it on the real schema, and the planner counts the step as
///     reading every column.
/// @throws duckdb::InterruptException When the connection is interrupted
///     during a step's method.
/// @throws core::Stop When a step's method was stopped (the user's
///     interrupt in Python).
/// @throws std::bad_alloc When memory ran out.
[[nodiscard]] Runs plan_runs(const step::Schema &input, std::span<const step::Step *const> chain,
                             Inspections &memory);

} // namespace sq::compose
