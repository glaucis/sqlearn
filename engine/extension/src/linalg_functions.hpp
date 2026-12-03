/// @file
/// sqlearn_eigh, sqlearn_cholesky, sqlearn_solve and sqlearn_inv: DuckDB
/// scalar functions over the linalg group, one matrix a row, a matrix a
/// DOUBLE[][] of its rows (docs/specs/native-engine-phase-3a.md §4.1).
#pragma once

#include "duckdb/main/extension/extension_loader.hpp"

namespace sq::extension {

/// Register the four linear algebra functions with the database `loader` is
/// loading into.
/// @param loader The extension's loader.
void register_linalg(duckdb::ExtensionLoader &loader);

} // namespace sq::extension
