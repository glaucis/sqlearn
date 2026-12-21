/// @file
/// Rows DuckDB holds, read by its queries under a name.
#pragma once

// It declares duckdb-python's connection, before the seam defines it.
#include "bindings/session.hpp" // IWYU pragma: keep

#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/optionally_owned_ptr.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/parser/tableref/column_data_ref.hpp"
#include "duckdb_python/pyconnection/seam.hpp"

#include <memory>
#include <string>
#include <utility>

namespace sq::bindings {

/// Register held rows under a name of duckdb-python's registry, which every
/// connection of the instance reads. The GIL must be held.
/// @param context A connection of the instance.
/// @param rows The rows; shared, as DuckDB copies rows it owns alone at each
///        lookup.
/// @param names Their columns' names.
/// @return The registration: dropped, the name is forgotten.
[[nodiscard]] inline std::shared_ptr<duckdb::SourceHandle>
held_source(duckdb::ClientContext &context, duckdb::shared_ptr<duckdb::ColumnDataCollection> rows,
            duckdb::vector<duckdb::Identifier> names) {
    return duckdb::DuckDBPySeam::RegisterTableRef(
        context,
        duckdb::make_uniq<duckdb::ColumnDataRef>(
            duckdb::optionally_owned_ptr<duckdb::ColumnDataCollection>(std::move(rows)),
            std::move(names)),
        std::string());
}

} // namespace sq::bindings
