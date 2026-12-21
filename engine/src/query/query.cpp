/// @file
/// The rules the session's estimate and the hand-over's matrix share: a
/// failure of DuckDB's told by whose it is, a query's columns read without
/// running it, and a column found by name.
#include "query/query.hpp"

#include "core/error.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp" // IWYU pragma: keep
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/prepared_statement.hpp"

#include <cstddef>
#include <format>
// std::default_delete, the deleter of a prepared statement: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::query {

namespace {

/// Write what may be done as a list: `a`, `a, or b`, `a, b, or c`.
/// @param fixes Each thing.
/// @return The list.
std::string either(std::span<const std::string_view> fixes) {
    std::string list;
    std::size_t left = fixes.size();
    for (const std::string_view fix : fixes) {
        if (!list.empty()) {
            list += left == 1 ? ", or " : ", ";
        }
        list += fix;
        --left;
    }
    return list;
}

/// Say whether DuckDB's message is a Python exception it met, as a traceback.
bool is_traceback(std::string_view message) {
    return message.substr(0, message.find('\n')).ends_with("Traceback (most recent call last):");
}

/// Bind a query, without running it.
/// @param con The connection.
/// @param sql The query.
/// @param what What failed when DuckDB refuses it, as `refuse` takes it.
/// @param fixes What the user may do when it runs out of memory.
/// @param mend What the user may do otherwise.
/// @return It, prepared.
duckdb::unique_ptr<duckdb::PreparedStatement>
bound_query(duckdb::Connection &con, const std::string &sql, const std::string &what,
            std::span<const std::string_view> fixes, std::string_view mend) {
    auto prepared = con.Prepare(sql);
    if (prepared->HasError()) {
        refuse(*con.context, prepared->GetErrorObject(), what, fixes, mend);
    }
    return prepared;
}

} // namespace

std::string first_line(const duckdb::ErrorData &error) {
    const std::string_view message = error.Message();
    if (!is_traceback(message)) {
        return std::string(message.substr(0, message.find('\n')));
    }
    const auto end = message.find_last_not_of('\n');
    const std::string_view told = message.substr(0, end + 1);
    return std::string(told.substr(told.rfind('\n') + 1));
}

void refuse(duckdb::ClientContext &context, const duckdb::ErrorData &error, std::string what,
            std::span<const std::string_view> fixes, std::string_view mend) {
    if (error.Type() != duckdb::ExceptionType::INTERRUPT) {
        context.ClearInterrupt();
    }
    refuse(error, std::move(what), fixes, mend);
}

void refuse_apart_from_data(const duckdb::ErrorData &error, std::span<const std::string_view> fixes,
                            const Doing &words) {
    if (error.Type() == duckdb::ExceptionType::INTERRUPT) {
        throw duckdb::InterruptException();
    }
    if (error.Type() == duckdb::ExceptionType::OUT_OF_MEMORY) {
        throw core::UserError(std::format("DuckDB ran out of memory while {}.", words.doing),
                              std::string(words.too_small),
                              std::format("{}. DuckDB says: {}", either(fixes), first_line(error)));
    }
    if (error.Type() == duckdb::ExceptionType::INTERNAL) {
        throw core::Error(
            std::format("DuckDB failed with an internal error while {}", words.doing),
            std::format("a bug in DuckDB or in sqlearn, not a mistake in your code. DuckDB says: "
                        "{}",
                        first_line(error)),
            core::report_line() + " with this message");
    }
}

void refuse(const duckdb::ErrorData &error, std::string what,
            std::span<const std::string_view> fixes, std::string_view mend) {
    refuse_apart_from_data(error, fixes);
    throw core::UserError(std::move(what),
                          is_traceback(error.Message()) ? first_line(error) : error.Message(),
                          std::string(mend));
}

Columns::Columns(duckdb::Connection &con, std::string_view sql, const std::string &what,
                 std::span<const std::string_view> fixes, std::string_view mend)
    : sql_(sql), alias_("__sqlearn_data") {
    const auto bound = bound_query(con, sql_, what, fixes, mend);
    names_ = bound->GetNames();
    types_ = bound->GetTypes();
    for (std::size_t at = 0; at < names_.size(); ++at) {
        places_[names_.at(at)].push_back(at);
    }
    while (places_.contains(alias_)) {
        alias_ = duckdb::Identifier(alias_ + "_");
    }
    if (places_.size() == names_.size()) {
        return;
    }
    inside_ = bound_query(con, "SELECT * FROM " + from(), what, fixes, mend)->GetNames();
    if (inside_.size() != names_.size()) {
        throw core::UserError(
            std::format("the data changed while sqlearn was reading its columns: it had {}, then "
                        "{}.",
                        names_.size(), inside_.size()),
            "another connection or program wrote to it meanwhile.",
            "run it again once the data is no longer being written.");
    }
}

std::size_t Columns::place_of(const std::string &name) const {
    const duckdb::Identifier asked(name);
    if (!places_.contains(asked)) {
        throw core::UserError(std::format("the column '{}' is not in the data.", name),
                              "a column handed to the model must be one the data holds.",
                              "name a column the data has, or check how it is spelt.");
    }
    const std::vector<std::size_t> &places = places_.at(asked);
    if (places.size() > 1) {
        std::string fitting;
        for (std::size_t i = 0; i < places.size(); ++i) {
            if (i > 0) {
                fitting += i + 1 == places.size() ? " and " : ", ";
            }
            fitting += std::format("'{}'", names_.at(places.at(i)).GetIdentifierName());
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
    return types_.at(place_of(name));
}

std::string Columns::item(const std::string &name) const {
    const auto &inside = inside_.empty() ? names_ : inside_;
    return std::format("{}.{}", alias_.GetIdentifierName(),
                       duckdb::SQLQuotedIdentifier::ToString(inside.at(place_of(name))));
}

std::string Columns::from() const {
    return std::format("({}\n) AS {}", sql_, alias_.GetIdentifierName());
}

} // namespace sq::query
