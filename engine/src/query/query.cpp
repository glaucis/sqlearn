/// @file
/// The rules the session's estimate and the hand-over's matrix share: a
/// failure of DuckDB's told by whose it is, and a column found by name.
#include "query/query.hpp"

#include "core/error.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp"     // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp" // IWYU pragma: keep
#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"

#include <cstddef>
#include <format>
#include <string>
#include <utility>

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

const duckdb::LogicalType &Columns::type_of(const std::string &name) const {
    for (std::size_t at = 0; at < names.size(); ++at) {
        if (duckdb::StringUtil::CIEquals(names.at(at).GetIdentifierName(), name)) {
            return types.at(at);
        }
    }
    throw core::UserError(std::format("the column '{}' is not in the data.", name),
                          "a column handed to the model must be one the data holds.",
                          "name a column the data has, or check how it is spelt.");
}

} // namespace sq::query
