/// @file
/// The estimate of a fetch and the check before it: one aggregate query for
/// the row count and the text columns' lengths, then the rules of `memory`.
#include "session/session.hpp"

#include "core/error.hpp"
#include "memory/memory.hpp"

#include "duckdb/common/enum_util.hpp"  // IWYU pragma: keep
#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"

#include <cstddef>
#include <cstdint>
#include <format>
#include <span>
// std::default_delete, the deleter of a query result: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <vector>

namespace sq::session {

namespace {

/// Quote a column's name as a DuckDB identifier.
/// @param name Any text.
/// @return It in double quotes, each quote inside doubled.
std::string quoted(const std::string &name) {
    std::string text = "\"";
    for (const char c : name) {
        if (c == '"') {
            text += '"';
        }
        text += c;
    }
    return text + '"';
}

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
/// @throws core::UserError When DuckDB refuses it.
duckdb::unique_ptr<duckdb::QueryResult> run(duckdb::Connection &con, const std::string &sql) {
    auto result = con.Query(sql);
    if (result->HasError()) {
        throw core::UserError("DuckDB refused the query that reads the data's size.",
                              result->GetError(), "Fix the query the data comes from.");
    }
    return result;
}

} // namespace

std::uint64_t estimate(duckdb::Connection &con, std::string_view from_sql,
                       std::span<const std::string> columns, std::string_view feed) {
    if (columns.empty()) {
        return 0;
    }
    const std::string source = "(" + std::string(from_sql) + ") AS t";
    const auto described = run(con, "SELECT * FROM " + source + " LIMIT 0");
    const auto &names = described->GetNames();
    const auto &types = described->GetTypes();
    std::string select = "SELECT count(*)";
    std::size_t numbers = 0;
    std::size_t texts = 0;
    for (const auto &column : columns) {
        std::size_t at = 0;
        while (at < names.size() && names.at(at).GetIdentifierName() != column) {
            ++at;
        }
        if (at == names.size()) {
            throw core::UserError(std::format("the column '{}' is not in the data.", column),
                                  "A column of a fetch must be one the data holds.",
                                  "Name a column the data has, or check how it is spelt.");
        }
        if (held_as_text(types.at(at))) {
            select += ", coalesce(avg(strlen(CAST(" + quoted(column) + " AS VARCHAR))), 0)";
            ++texts;
        } else {
            ++numbers;
        }
    }
    const auto counted = run(con, select + " FROM " + source);
    // One row, as an aggregate without a group by gives.
    const auto chunk = counted->Fetch();
    const auto rows = chunk->GetValue(0, 0).GetValue<std::int64_t>();
    std::vector<double> averages;
    averages.reserve(texts);
    for (std::size_t i = 0; i < texts; ++i) {
        averages.push_back(chunk->GetValue(i + 1, 0).GetValue<double>());
    }
    return memory::estimate(static_cast<std::uint64_t>(rows), numbers, averages,
                            feed == "numpy" || feed == "stream");
}

void check(duckdb::Connection &con, std::string_view from_sql, std::span<const std::string> columns,
           std::string_view feed, std::uint64_t budget, bool user_connection) {
    const auto size = estimate(con, from_sql, columns, feed);
    const auto room = memory::allowance(budget, memory_limit(*con.context));
    memory::check(size, room, budget, user_connection);
}

} // namespace sq::session
