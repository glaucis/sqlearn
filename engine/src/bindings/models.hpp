/// @file
/// Models from other libraries in Python (spec §4.1 of
/// docs/specs/native-engine-g4-hand-overs.md): what `sq.Model` checks and
/// shows, and what the later groups ask of a model: whether an object is one,
/// whether it is trained, and an untrained copy of it.
#pragma once

#include <nanobind/nanobind.h>

namespace sq::bindings {

/// Add `model_check` and `model_repr`, which `sq.Model` calls, and
/// `_as_model`, `_is_model`, `_is_trained` and `_copy_model`, the private
/// seams of the pipeline and the search, to the module.
/// @param m The _native module.
void add_models(nanobind::module_ &m);

} // namespace sq::bindings
