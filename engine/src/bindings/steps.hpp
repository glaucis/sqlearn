/// @file
/// A step alone in Python (spec §4.1, §4.2 of
/// docs/specs/archived/native-engine-g3-steps.md): `sq.Step`'s `learn`, `apply`,
/// `.learned` and printing, the class guard, and the output kinds `apply`
/// hands a result back in (§4.5), each handed to the engine
/// here. A Python step reaches the compositor through a `step::Step` that
/// calls its `to_learn`, `to_apply` and `after_learn`, bridging its
/// expressions as G1 does; `learn` and `apply` run on the session's
/// connection, under its lock, with the GIL released while DuckDB runs.
#pragma once

#include <nanobind/nanobind.h>

#include <string>
#include <string_view>

namespace sq::bindings {

/// Refuse a form a result is handed over in whose library is not installed:
/// the module is imported, so a missing one is found before a run. The GIL
/// must be held.
/// @param module The module it needs.
/// @param form The form as the user wrote it: `out='numpy'`.
/// @param why Why it needs the module.
/// @param other What the user may choose instead: another "output".
/// @throws core::UserError Naming the module and how to install it.
void need_module(std::string_view module, std::string_view form, std::string why,
                 std::string_view other);

/// Add `Learned`, `Output`, `out_file`, `step_class`, `step_learn`,
/// `step_apply`, `chain_learn`, `chain_apply` (the private chain runner),
/// `step_learned`, `step_repr`, and `_live_learned` and `_live_outputs`, the
/// leak checks' hooks, to the module.
/// @param m The _native module.
void add_steps(nanobind::module_ &m);

} // namespace sq::bindings
