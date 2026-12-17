/// @file
/// A step alone in Python (spec §4.1, §4.2 of
/// docs/specs/native-engine-g3-steps.md): `sq.Step`'s `learn`, `apply`,
/// `.learned` and printing, and the class guard, each handed to the engine
/// here. A Python step reaches the compositor through a `step::Step` that
/// calls its `to_learn`, `to_apply` and `after_learn`, bridging its
/// expressions as G1 does; `learn` and `apply` run on the session's
/// connection, under its lock, with the GIL released while DuckDB runs.
#pragma once

#include <nanobind/nanobind.h>

namespace sq::bindings {

/// Add `Learned`, `step_class`, `step_learn`, `step_apply`, `step_learned`,
/// `step_repr` and `_live_learned`, the leak check's hook, to the module.
/// @param m The _native module.
void add_steps(nanobind::module_ &m);

} // namespace sq::bindings
