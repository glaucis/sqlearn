/// @file
/// The 32 distribution functions, sqlearn_<family>_<kind>: DuckDB scalar
/// functions over the dist group, one answer a row
/// (docs/specs/native-engine-phase-3b.md §4.1, §4.2).
#pragma once

#include "duckdb/main/extension/extension_loader.hpp"

namespace sq::extension {

/// Register the 32 distribution functions with the database `loader` is
/// loading into: the normal, t, chi² and F, each's pdf, logpdf, cdf, logcdf,
/// sf, logsf, ppf and isf.
/// @param loader The extension's loader.
void register_dist(duckdb::ExtensionLoader &loader);

} // namespace sq::extension
