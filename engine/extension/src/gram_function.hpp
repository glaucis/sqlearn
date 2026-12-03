/// @file
/// sqlearn_gram(x1, ..., xp), a DuckDB aggregate over the gram group's
/// moments: the row count, each column's mean and XᵀX of the centred
/// columns, in one pass (docs/specs/archived/native-engine-phase-2.md §4.1, §4.2).
#pragma once

#include "duckdb/main/extension/extension_loader.hpp"

namespace sq::extension {

/// Register sqlearn_gram with the database `loader` is loading into.
/// @param loader The extension's loader.
void register_gram(duckdb::ExtensionLoader &loader);

} // namespace sq::extension
