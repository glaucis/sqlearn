/// @file
/// The hand-over's matrix: every row of a query in one batch of a reader's,
/// and the refusal of a target missing in it.
#include "feed/feed.hpp"

#include "core/error.hpp"

#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/column/column_data_collection_iterators.hpp" // IWYU pragma: keep
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/vector.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"   // IWYU pragma: keep
#include "duckdb/common/vector.hpp"       // IWYU pragma: keep
#include "duckdb/common/vector/vector_iterator.hpp"
#include "duckdb/main/connection.hpp"

#include <cstddef>
#include <cstdint>
#include <format>
#include <limits>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory>   // IWYU pragma: keep
#include <optional> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>

namespace sq::feed {

Taken take(duckdb::Connection &con, std::string_view sql, std::span<const std::string> columns,
           std::span<const std::string> aside, std::uint64_t expected_rows) {
    Reader reader(con, sql, columns, aside, Features::matrix);
    // The first batch is never nothing: with no rows it is empty.
    return reader.next(std::numeric_limits<std::size_t>::max(), expected_rows).value_or(Taken{});
}

void refuse_missing_target(const Taken &taken, std::string_view target) {
    std::uint64_t missing = 0;
    for (const auto &chunk : taken.aside->Chunks({0})) {
        const duckdb::VectorValidityIterator validity(chunk.data.at(0));
        for (std::size_t row = 0; row < chunk.size(); ++row) {
            missing += validity.IsValid(row) ? 0 : 1;
        }
    }
    refuse_missing_target(missing, target);
}

void refuse_missing_target(std::uint64_t missing, std::string_view target) {
    if (missing > 0) {
        throw core::UserError(
            std::format("the target '{}' is missing in {} row(s).", target, missing),
            "a model learns only from rows whose answer is known.",
            "leave those rows out of the data passed to train.");
    }
}

} // namespace sq::feed
