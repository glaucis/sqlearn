/// @file
/// The rows a model predicts for, by number: checked as they come, the columns
/// handed back first copied beside them, and the two joined.
#include "feed/front.hpp"

#include "core/error.hpp"
#include "feed/feed.hpp"
#include "feed/tables.hpp"
#include "query/query.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp" // IWYU pragma: keep
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/column/column_data_collection_iterators.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"  // IWYU pragma: keep
#include "duckdb/common/types/vector.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/common/vector/vector_iterator.hpp"
#include "duckdb/main/client_context.hpp" // IWYU pragma: keep
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <format>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace sq::feed {

namespace {

/// What the user may do when DuckDB runs out of memory: all but streaming,
/// which a prediction does already.
constexpr auto fixes = std::span(query::memory_fixes).first<2>();

/// Quote a name for SQL. Not `quoted`: for a std::string the compiler may find
/// the standard library's own.
std::string quoted_name(std::string_view name) {
    return duckdb::SQLIdentifier::ToString(std::string(name));
}

/// Name a column handed back by its place, in the copy.
std::string at_place(std::size_t place) {
    return std::format("c{}", place);
}

/// Run one of sqlearn's own queries over its own tables.
/// @param con The connection.
/// @param sql The query.
/// @return Its counts, one row of them.
/// @throws core::UserError When DuckDB runs out of memory, or fails.
std::vector<std::uint64_t> counts_of(duckdb::Connection &con, const std::string &sql) {
    const auto result = con.Query(sql);
    if (result->HasError()) {
        query::refuse(*con.context, result->GetErrorObject(),
                      "DuckDB failed while it checked the predictions' rows.", fixes);
    }
    const auto rows = result->Collection().GetRows();
    std::vector<std::uint64_t> counts;
    counts.reserve(result->ColumnCount());
    for (std::size_t column = 0; column < result->ColumnCount(); ++column) {
        counts.push_back(rows.GetValue(column, 0).GetValue<std::uint64_t>());
    }
    return counts;
}

/// Raise row numbers that do not tell the rows apart: sqlearn gives them.
/// @param what What is wrong with them.
[[noreturn]] void refuse_numbers(const std::string &what) {
    throw core::Error(
        what, "a prediction is kept beside its row's number, so each row has one of its own",
        core::report_line());
}

} // namespace

void RowNumbers::add(const duckdb::ColumnDataCollection &rows) {
    const bool whole = rows.Types().front() == duckdb::LogicalType::BIGINT;
    for (auto &chunk : rows.Chunks({0})) {
        const auto &column = chunk.data.front();
        const duckdb::VectorValidityIterator given(column);
        for (std::size_t at = 0; at < chunk.size(); ++at) {
            if (!given.IsValid(at)) {
                refuse_numbers("a row to predict has no number");
            }
        }
        if (!whole || !rising_) {
            rising_ = false;
            continue;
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
    const auto twice =
        counts_of(con, std::format("SELECT count(*) FROM (SELECT {0} FROM {1} GROUP BY {0} "
                                   "HAVING count(*) > 1)",
                                   quoted_name(row_column), table));
    if (twice.front() > 0) {
        refuse_numbers(
            std::format("rows to predict share a number (numbers shared: {})", twice.front()));
    }
}

std::unique_ptr<FeedTable> copy_front(duckdb::Connection &con, std::string_view sql,
                                      const std::string &row,
                                      std::span<const std::string> columns) {
    const auto refuse = [&con](const duckdb::ErrorData &error) {
        query::refuse(*con.context, error,
                      "DuckDB failed while it read the columns to hand back with the predictions.",
                      fixes);
    };
    if (const auto error = attach_feed(con); error.HasError()) {
        refuse(error);
    }
    const query::Columns data(
        con, sql, "DuckDB refused the query of the columns to hand back with the predictions.",
        fixes);
    std::string items = std::format("{} AS {}", data.item(row), quoted_name(row_column));
    std::size_t place = 0;
    for (const std::string &column : columns) {
        items += std::format(", {} AS {}", data.item(column), at_place(place++));
    }
    const std::string name = new_feed_table("front");
    const auto made =
        con.Query(std::format("CREATE TABLE {} AS SELECT {} FROM {}", name, items, data.from()));
    if (made->HasError()) {
        refuse(made->GetErrorObject());
    }
    return std::make_unique<FeedTable>(con.context->db, name);
}

void check_front(duckdb::Connection &con, const std::string &front,
                 std::span<const std::string> columns, const std::string &table,
                 std::span<const std::string> outputs) {
    for (const std::string &column : columns) {
        if (std::ranges::any_of(outputs, [&column](const std::string &output) {
                return duckdb::StringUtil::CIEquals(column, output);
            })) {
            throw core::UserError(
                std::format("the column '{}' cannot be handed back with the predictions.", column),
                "sqlearn gives the predictions a column of that name.", "rename it in the data.");
        }
    }
    // As many of either side as the predictions have rows, whose numbers differ:
    // then each has one row of the other, and no more.
    const std::string sql =
        std::format("SELECT (SELECT count(*) FROM {0}), "
                    "(SELECT count(*) FROM {0} AS p SEMI JOIN {1} AS f ON p.{2} = f.{2}), "
                    "(SELECT count(*) FROM {1} AS f SEMI JOIN {0} AS p ON p.{2} = f.{2})",
                    table, front, quoted_name(row_column));
    const auto counts = counts_of(con, sql);
    const std::uint64_t predicted = counts.at(0);
    const std::uint64_t matched = counts.at(1);
    const std::uint64_t given = counts.at(2);
    if (matched == predicted && given == predicted) {
        return;
    }
    throw core::UserError(
        matched < predicted
            ? std::format("{} of the {} rows predicted have no row in the columns to hand back.",
                          predicted - matched, predicted)
            : std::format("the columns to hand back have {} rows for the {} rows predicted.", given,
                          predicted),
        "sqlearn reads them apart from the features and joins them by the rows' numbers, so the "
        "data may have changed between the two reads.",
        "predict again while nothing writes to the data.");
}

std::string predictions_query(std::string_view table, std::span<const std::string> outputs,
                              std::string_view front, std::span<const std::string> columns) {
    std::string items;
    const auto add = [&items](const std::string &item) {
        items += items.empty() ? "" : ", ";
        items += item;
    };
    std::size_t place = 0;
    for (const std::string &column : columns) {
        add(std::format("f.{} AS {}", at_place(place++), quoted_name(column)));
    }
    for (const std::string &output : outputs) {
        add(std::format("p.{}", quoted_name(output)));
    }
    const std::string row = quoted_name(row_column);
    const std::string joined =
        front.empty() ? "" : std::format(" JOIN {0} AS f ON p.{1} = f.{1}", front, row);
    return std::format("SELECT {} FROM {} AS p{} ORDER BY p.{} ASC", items, table, joined, row);
}

} // namespace sq::feed
