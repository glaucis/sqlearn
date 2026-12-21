/// @file
/// The hand-over in Python (spec §4.2, §4.3, §4.6 and §4.7 of
/// docs/specs/native-engine-g4-hand-overs.md): a relation's rows handed to a
/// model in the form it takes: numpy's here, the others by `frames.hpp`.
#pragma once

#include <nanobind/nanobind.h>

#include <string>

namespace sq::bindings {

/// Refuse a form whose library is missing, before anything runs.
/// @param form The form.
/// @throws core::Error When it is no form of DuckDB's rows: "numpy",
///         "pandas", "polars" or "arrow".
/// @throws core::UserError Naming the library and how to install it.
void need_library(const std::string &form);

/// Stop when a Ctrl-C came: DuckDB forgets one that arrives between two
/// statements, or before a bound one starts, so it is asked after each.
/// @throws duckdb::InterruptException When one did; `watching` raises it as
///         the user's.
void stop_if_interrupted();

/// Add `_hand_over`, the private hand-over the pipeline will call, to the
/// module.
/// @param m The _native module.
void add_feed(nanobind::module_ &m);

} // namespace sq::bindings
