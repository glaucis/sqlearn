/// @file
/// A chain's input: the query a relation's `sql_query()` gives, parsed once
/// by DuckDB's parser with the connection's options and bound once for its
/// columns. The chain's statements copy its tree; it is never parsed again.
#include "compose/compose.hpp"

#include "core/error.hpp"
#include "step/step.hpp"

#include "duckdb/common/enums/statement_type.hpp"
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/prepared_statement.hpp"
#include "duckdb/parser/parser.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/sql_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <algorithm>
#include <cstddef>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <utility>

namespace sq::compose {

namespace {

/// The fix for data DuckDB does not read.
constexpr std::string_view read_fix = "pass a table, a relation or a query DuckDB reads.";

} // namespace

Input input(duckdb::Connection &con, std::string_view sql) {
    duckdb::Parser parser(*con.context);
    try {
        parser.ParseQuery(std::string(sql));
    } catch (const duckdb::Exception &error) {
        throw core::UserError("DuckDB does not read the data's query.",
                              duckdb::ErrorData(error).Message(), std::string(read_fix));
    }
    if (parser.statements.size() != 1 ||
        parser.statements.front()->type != duckdb::StatementType::SELECT_STATEMENT) {
        throw core::UserError("the data's query is not one SELECT statement.",
                              "a chain reads its data from one query.", std::string(read_fix));
    }
    auto &select = parser.statements.front()->Cast<duckdb::SelectStatement>();
    Input in{.query = select.node->Copy(), .schema = {}};

    const auto prepared = con.Prepare(std::move(parser.statements.front()));
    if (prepared->HasError()) {
        throw core::UserError("DuckDB does not read the data's query.", prepared->GetError(),
                              std::string(read_fix));
    }
    const auto &names = prepared->GetNames();
    const auto &types = prepared->GetTypes();
    in.schema.reserve(names.size());
    for (std::size_t at = 0; at < names.size(); ++at) {
        std::string name = names.at(at).GetIdentifierName();
        // Equal but for case is two columns; exactly equal, a step could
        // never tell the second apart, so it would pass by untouched.
        if (std::ranges::find(in.schema, name, &step::Field::name) != in.schema.end()) {
            throw core::UserError(std::format("the data has two columns named '{}'.", name),
                                  "a step reads a column by its name, so the second could never "
                                  "be told apart.",
                                  "rename one, such as with AS in the query.");
        }
        in.schema.push_back({.name = std::move(name), .type = types.at(at)});
    }
    return in;
}

} // namespace sq::compose
