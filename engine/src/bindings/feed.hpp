/// @file
/// The hand-over in Python (spec §4.2, §4.3, §4.6 and §4.7 of
/// docs/specs/native-engine-g4-hand-overs.md): a relation's rows handed to a
/// model in the form it takes. This file holds numpy's; the other forms join
/// it.
#pragma once

#include <nanobind/nanobind.h>

namespace sq::bindings {

/// Add `_hand_over`, the private hand-over the pipeline will call, to the
/// module.
/// @param m The _native module.
void add_feed(nanobind::module_ &m);

} // namespace sq::bindings
