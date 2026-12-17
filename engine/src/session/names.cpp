/// @file
/// What the session's files share: the quoting of names and text, the
/// running of a query that must work, and the reading of a table's name.
#include "core/error.hpp"
#include "session/internal.hpp"

#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"

#include <cstddef>
#include <cstdint>
#include <format>
// std::default_delete, the deleter of a query result: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <tuple> // IWYU pragma: keep
#include <vector>

namespace sq::session::detail {

duckdb::unique_ptr<duckdb::QueryResult> run(duckdb::Connection &con, const std::string &sql,
                                            const std::string &what) {
    auto result = con.Query(sql);
    if (result->HasError()) {
        throw core::UserError(std::format("DuckDB refused the query that reads {}.", what),
                              result->GetError(), "Fix the query the data comes from.");
    }
    return result;
}

std::string literal(std::string_view text) {
    return duckdb::SQLString::ToString(std::string(text));
}

std::string identifier(const std::string &name) {
    return duckdb::SQLQuotedIdentifier::ToString(name);
}

std::string same_name(std::string_view column, std::string_view name) {
    std::string folded(name);
    for (auto &c : folded) {
        if (c >= 'A' && c <= 'Z') {
            c = static_cast<char>(c - 'A' + 'a');
        }
    }
    return std::format("translate({}, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
                       "'abcdefghijklmnopqrstuvwxyz') = {}",
                       column, literal(folded));
}

std::optional<std::vector<std::string>> split_name(std::string_view name) {
    std::vector<std::string> parts;
    std::size_t start = 0;
    while (true) {
        const auto dot = name.find('.', start);
        const auto length = dot == std::string_view::npos ? dot : dot - start;
        parts.emplace_back(name.substr(start, length));
        if (parts.back().empty()) {
            return std::nullopt;
        }
        if (dot == std::string_view::npos) {
            break;
        }
        start = dot + 1;
    }
    if (parts.size() > 3) {
        return std::nullopt;
    }
    return parts;
}

std::vector<Candidate> candidates_of(duckdb::Connection &con,
                                     const std::vector<std::string> &parts) {
    if (parts.size() == 3) {
        return {{parts.at(0), parts.at(1), parts.at(2)}};
    }
    const auto current = run(con, "SELECT current_database(), current_schema()", "the database");
    const auto here = current->Fetch();
    const std::string database = here->GetValue(0, 0).ToString();
    if (parts.size() == 2) {
        return {{database, parts.at(0), parts.at(1)}, {parts.at(0), "main", parts.at(1)}};
    }
    return {{database, here->GetValue(1, 0).ToString(), parts.at(0)}};
}

bool shadowed(duckdb::Connection &con, const std::string &table) {
    const auto shadow = run(con,
                            "SELECT count(*) FROM duckdb_tables() WHERE temporary AND " +
                                same_name("table_name", table),
                            "the tables");
    return shadow->Fetch()->GetValue(0, 0).GetValue<std::int64_t>() != 0;
}

bool remote(std::string_view text) {
    const auto colon = text.find("://");
    // A one-letter scheme is a Windows drive (`C://x`), far more likely
    // than a URL.
    if (colon == std::string_view::npos || colon < 2) {
        return false;
    }
    // RFC 3986: a letter, then letters, digits, plus, minus and dot.
    for (std::size_t i = 0; i < colon; ++i) {
        const auto c = text.at(i);
        const bool letter = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
        const bool more = (c >= '0' && c <= '9') || c == '+' || c == '-' || c == '.';
        if (!letter && !(i > 0 && more)) {
            return false;
        }
    }
    std::string scheme(text.substr(0, colon));
    for (auto &c : scheme) {
        if (c >= 'A' && c <= 'Z') {
            c = static_cast<char>(c - 'A' + 'a');
        }
    }
    return scheme != "file";
}

} // namespace sq::session::detail
