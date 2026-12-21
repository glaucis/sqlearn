/// @file
/// The estimate of a fetch and the check before it: one aggregate query for
/// the row count and the text columns' lengths, then the rules of `memory`.
#include "session/session.hpp"

#include "core/error.hpp"
#include "memory/memory.hpp"

#include "duckdb/common/enum_util.hpp" // IWYU pragma: keep
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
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

/// Return the first line of DuckDB's error: an internal one carries a stack
/// trace after it, and one of memory pages of advice.
/// @param error DuckDB's error.
/// @return Its first line.
std::string first_line(const duckdb::ErrorData &error) {
    const std::string &message = error.Message();
    return message.substr(0, message.find('\n'));
}

/// Raise what DuckDB failed with as whose it is: the user's interrupt, too
/// little memory, a bug, or the data's. The same rule as `feed`'s `refuse`
/// (engine/src/feed/matrix.cpp); the two libraries share no code, as neither
/// depends on the other and `core` and `memory` know no DuckDB.
/// @param con The connection it ran on. The task that finds an error stops
///        the others by the connection's interrupt flag, which is cleared
///        here, or the next read would take it for the user's interrupt.
/// @param error DuckDB's error.
/// @throws duckdb::InterruptException When it is an interrupt.
/// @throws core::Error When it is DuckDB's internal error.
/// @throws core::UserError Otherwise, always.
[[noreturn]] void refuse(duckdb::Connection &con, const duckdb::ErrorData &error) {
    if (error.Type() == duckdb::ExceptionType::INTERRUPT) {
        throw duckdb::InterruptException();
    }
    con.context->ClearInterrupt();
    if (error.Type() == duckdb::ExceptionType::OUT_OF_MEMORY) {
        throw core::UserError(
            "DuckDB ran out of memory while reading the data for the model.",
            "DuckDB's memory_limit is too small for the data and the query that makes it.",
            std::format("give DuckDB more memory with sq.set_config(memory=...), or with SET "
                        "memory_limit = '...' on the connection passed to "
                        "sq.set_config(connection=...), hand over fewer rows or columns, or use "
                        "feed=\"stream\" on a model with partial_fit. DuckDB says: {}",
                        first_line(error)));
    }
    if (error.Type() == duckdb::ExceptionType::INTERNAL) {
        throw core::Error(
            "DuckDB failed with an internal error while reading the data for the model",
            std::format("a bug in DuckDB or in sqlearn, not a mistake in your code. DuckDB says: "
                        "{}",
                        first_line(error)),
            core::report_line() + " with this message");
    }
    throw core::UserError(
        "DuckDB refused the query that reads the data's size.", error.Message(),
        "check the columns asked for, the data, and the query, view or file it comes from.");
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
        refuse(con, result->GetErrorObject());
    }
    return result;
}

/// Find a column of a query by name.
/// @param names The query's column names.
/// @param name The name asked for, matched ignoring case, as DuckDB does; the
///        first match, as `feed`'s matrix finds it. Not asked of DuckDB by
///        name: a name the data lacks, DuckDB may find elsewhere (`t`, the
///        query's alias, is the whole row; `t.user` a field of a STRUCT).
/// @return Its position.
/// @throws core::UserError When the query has no such column.
std::size_t find(const duckdb::vector<duckdb::Identifier> &names, const std::string &name) {
    for (std::size_t at = 0; at < names.size(); ++at) {
        if (duckdb::StringUtil::CIEquals(names.at(at).GetIdentifierName(), name)) {
            return at;
        }
    }
    throw core::UserError(std::format("the column '{}' is not in the data.", name),
                          "a column handed to the model must be one the data holds.",
                          "name a column the data has, or check how it is spelt.");
}

} // namespace

Size estimate(duckdb::Connection &con, std::string_view from_sql,
              std::span<const std::string> features, std::span<const std::string> aside,
              std::string_view feed) {
    if (features.empty() && aside.empty()) {
        return {};
    }
    const bool matrix = feed == "numpy" || feed == "stream";
    const std::string source = "(" + std::string(from_sql) + ") AS t";
    const auto described = run(con, "SELECT * FROM " + source + " LIMIT 0");
    const auto &names = described->GetNames();
    const auto &types = described->GetTypes();
    std::string select = "SELECT count(*)";
    // A number held once is a feature of a matrix; every other column is
    // counted twice, with a mask where the form has one.
    std::size_t once = 0;
    std::size_t numbers = 0;
    std::size_t texts = 0;
    const auto add = [&](const std::string &column, bool feature) {
        const std::size_t at = find(names, column);
        if (held_as_text(types.at(at))) {
            select += ", coalesce(avg(strlen(CAST(t." +
                      duckdb::SQLQuotedIdentifier::ToString(column) + " AS VARCHAR))), 0)";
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
    const auto counted = run(con, select + " FROM " + source);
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
