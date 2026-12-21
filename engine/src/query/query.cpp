/// @file
/// The rules the session's estimate and the hand-over's matrix share: a
/// failure of DuckDB's told by whose it is, a query's columns read without
/// running it, and a column found by name.
#include "query/query.hpp"

#include "core/error.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp"     // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp" // IWYU pragma: keep
#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/unique_ptr.hpp" // IWYU pragma: keep
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/prepared_statement.hpp"

#include <cstddef>
#include <format>
// std::default_delete, the deleter of a prepared statement: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::query {

namespace {

/// Return the first line of DuckDB's error: an internal one carries a stack
/// trace after it, and one of memory pages of advice.
/// @param error DuckDB's error.
/// @return Its first line.
std::string first_line(const duckdb::ErrorData &error) {
    const std::string &message = error.Message();
    return message.substr(0, message.find('\n'));
}

} // namespace

void refuse(duckdb::Connection &con, const duckdb::ErrorData &error, std::string what) {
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
        std::move(what), error.Message(),
        "check the columns asked for, the data, and the query, view or file it comes from.");
}

std::size_t Columns::place_of(const std::string &name) const {
    std::vector<std::size_t> places;
    for (std::size_t at = 0; at < names.size(); ++at) {
        if (duckdb::StringUtil::CIEquals(names.at(at).GetIdentifierName(), name)) {
            places.push_back(at);
        }
    }
    if (places.empty()) {
        throw core::UserError(std::format("the column '{}' is not in the data.", name),
                              "a column handed to the model must be one the data holds.",
                              "name a column the data has, or check how it is spelt.");
    }
    if (places.size() > 1) {
        std::string fitting;
        for (std::size_t i = 0; i < places.size(); ++i) {
            if (i > 0) {
                fitting += i + 1 == places.size() ? " and " : ", ";
            }
            fitting += std::format("'{}'", names.at(places.at(i)).GetIdentifierName());
        }
        throw core::UserError(
            std::format("the name '{}' fits more than one column of the data: {}.", name, fitting),
            "DuckDB reads names that differ only in case as one, so which of them is meant "
            "cannot be told.",
            "rename one of them in the query the data comes from.");
    }
    return places.front();
}

const duckdb::LogicalType &Columns::type_of(const std::string &name) const {
    return types.at(place_of(name));
}

std::string Columns::item(const std::string &name) const {
    return std::format("t.c{}", place_of(name));
}

std::string Columns::from(std::string_view sql) const {
    std::string places;
    for (std::size_t at = 0; at < names.size(); ++at) {
        places += std::format("{}c{}", at == 0 ? "" : ", ", at);
    }
    return std::format("({}) AS t({})", sql, places);
}

Columns columns_of(duckdb::Connection &con, std::string_view sql, std::string what) {
    const auto prepared = con.Prepare(std::string(sql));
    if (prepared->HasError()) {
        refuse(con, prepared->GetErrorObject(), std::move(what));
    }
    return {.names = prepared->GetNames(), .types = prepared->GetTypes()};
}

} // namespace sq::query
