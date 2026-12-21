/// @file
/// The rows' numbers looked at as they come, and in the table when they do not
/// rise.
#include "feed/row_numbers.hpp"

#include "core/expects.hpp"
#include "feed/feed.hpp"
#include "feed/tables.hpp"
#include "query/query.hpp"

#include "duckdb/common/shared_ptr_ipp.hpp" // IWYU pragma: keep
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/column/column_data_collection_iterators.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"  // IWYU pragma: keep
#include "duckdb/common/types/vector.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"   // IWYU pragma: keep
#include "duckdb/common/vector.hpp"
#include "duckdb/common/vector/vector_iterator.hpp"
#include "duckdb/main/client_context.hpp" // IWYU pragma: keep
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"

#include <cstddef>
#include <cstdint>
#include <format>
#include <memory> // IWYU pragma: keep
#include <span>
#include <string>

namespace sq::feed {

namespace {

/// What the user may do when DuckDB runs out of memory: all but streaming,
/// which a prediction does already.
constexpr auto fixes = std::span(query::memory_fixes).first<2>();

/// Raise row numbers that do not tell the rows apart: sqlearn gives them.
/// @param what What is wrong with them.
[[noreturn]] void refuse_numbers(const std::string &what) {
    throw core::Error(
        what, "a prediction is kept beside its row's number, so each row has one of its own",
        core::report_line());
}

} // namespace

void RowNumbers::add(const duckdb::ColumnDataCollection &rows) {
    // A DOUBLE holds no whole number past 2^53 apart from the next.
    SQ_EXPECTS(rows.Types().front() == duckdb::LogicalType::BIGINT);
    for (auto &chunk : rows.Chunks({0})) {
        const auto &column = chunk.data.front();
        const duckdb::VectorValidityIterator given(column);
        for (std::size_t at = 0; at < chunk.size(); ++at) {
            if (!given.IsValid(at)) {
                refuse_numbers("a row to predict has no number");
            }
        }
        const auto numbers = column.Values<std::int64_t>();
        for (std::size_t at = 0; at < chunk.size(); ++at) {
            const std::int64_t number = numbers.GetValueUnsafe(at);
            rising_ = rising_ && (!last_ || *last_ < number);
            last_ = number;
        }
    }
}

void RowNumbers::check(duckdb::Connection &con, const std::string &table) const {
    if (rising_) {
        return;
    }
    const auto result = con.Query(std::format("SELECT count(*) FROM (SELECT {0} FROM {1} GROUP BY "
                                              "{0} HAVING count(*) > 1)",
                                              quoted_name(row_column), table));
    if (result->HasError()) {
        query::refuse(*con.context, result->GetErrorObject(),
                      "DuckDB failed while it checked the predictions' rows.", fixes);
    }
    const auto shared = result->Collection().GetRows().GetValue(0, 0).GetValue<std::uint64_t>();
    if (shared > 0) {
        refuse_numbers(std::format("rows to predict share a number (numbers shared: {})", shared));
    }
}

} // namespace sq::feed
