/// @file
/// The estimate of a fetch and the check before it: one aggregate query for
/// the row count and the text columns' lengths, then the rules of `memory`.
#include "session/session.hpp"

#include "memory/memory.hpp"
#include "query/query.hpp"

#include "duckdb/common/enum_util.hpp"  // IWYU pragma: keep
#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp" // IWYU pragma: keep
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"

#include <cstddef>
#include <cstdint>
#include <span>
// std::default_delete, the deleter of a query result: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <vector>

namespace sq::session {

namespace {

/// What failed when DuckDB refuses the estimate's query.
constexpr std::string_view refused = "DuckDB refused the query that reads the data's size.";

/// Say whether a column of this type is held as text when it is fetched, so
/// its size is its text's length.
/// @param type The column's type.
/// @return True for a list, array, struct, map, union, varchar, blob, bit,
///         bignum or variant.
bool held_as_text(const duckdb::LogicalType &type) {
    using duckdb::LogicalTypeId;
    const auto id = type.id();
    return id == LogicalTypeId::LIST || id == LogicalTypeId::ARRAY || id == LogicalTypeId::STRUCT ||
           id == LogicalTypeId::MAP || id == LogicalTypeId::UNION || id == LogicalTypeId::VARCHAR ||
           id == LogicalTypeId::BLOB || id == LogicalTypeId::BIT || id == LogicalTypeId::BIGNUM ||
           id == LogicalTypeId::VARIANT;
}

/// Run a query, or refuse it.
/// @param con The connection.
/// @param sql The query.
/// @return Its result.
/// @throws duckdb::InterruptException When it is interrupted.
/// @throws core::Error When DuckDB fails with an internal error.
/// @throws core::UserError When DuckDB refuses it otherwise.
duckdb::unique_ptr<duckdb::QueryResult> run(duckdb::Connection &con, const std::string &sql) {
    auto result = con.Query(sql);
    if (result->HasError()) {
        query::refuse(*con.context, result->GetErrorObject(), std::string(refused),
                      query::memory_fixes);
    }
    return result;
}

} // namespace

Size estimate(duckdb::Connection &con, std::string_view from_sql,
              std::span<const std::string> features, std::span<const std::string> aside,
              std::string_view feed) {
    if (features.empty() && aside.empty()) {
        return {};
    }
    const bool matrix = feed == "numpy" || feed == "stream";
    const query::Columns data(con, from_sql, std::string(refused), query::memory_fixes);
    std::string select = "SELECT count(*)";
    // A number held once is a feature of a matrix; every other column is
    // counted twice, with a mask where the form has one.
    // `feed::take` numbers the rows beside the columns it sets aside, 8 bytes
    // a row, held once too.
    std::size_t once = matrix && !aside.empty() ? 1 : 0;
    std::size_t numbers = 0;
    std::size_t texts = 0;
    const auto add = [&](const std::string &column, bool feature) {
        const auto &type = data.type_of(column);
        // `feed::take` casts an ENUM set aside to VARCHAR, so a matrix's
        // receiver is given text: counted as the text it becomes. Every other
        // form holds an ENUM as it always did.
        const bool becomes_text = matrix && !feature && type.id() == duckdb::LogicalTypeId::ENUM;
        if (held_as_text(type) || becomes_text) {
            select += ", coalesce(avg(strlen(CAST(" + data.item(column) + " AS VARCHAR))), 0)";
            ++texts;
        } else if (matrix && feature) {
            ++once;
        } else {
            ++numbers;
        }
    };
    for (const auto &column : features) {
        add(column, true);
    }
    for (const auto &column : aside) {
        add(column, false);
    }
    const auto counted = run(con, select + " FROM " + data.from());
    // One row, as an aggregate without a group by gives.
    const auto chunk = counted->Fetch();
    const auto rows = static_cast<std::uint64_t>(chunk->GetValue(0, 0).GetValue<std::int64_t>());
    std::vector<double> averages;
    averages.reserve(texts);
    for (std::size_t i = 0; i < texts; ++i) {
        averages.push_back(chunk->GetValue(i + 1, 0).GetValue<double>());
    }
    return {.bytes = memory::estimate(rows, numbers, averages, matrix, once), .rows = rows};
}

Size check(duckdb::Connection &con, std::string_view from_sql,
           std::span<const std::string> features, std::span<const std::string> aside,
           std::string_view feed, std::uint64_t budget, bool user_connection) {
    const auto size = estimate(con, from_sql, features, aside, feed);
    const auto room = memory::allowance(budget, memory_limit(*con.context));
    memory::check(size.bytes, room, budget, user_connection);
    return size;
}

} // namespace sq::session
