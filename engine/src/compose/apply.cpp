/// @file
/// The apply query: a chain's data stages with each step's learned values
/// written in as constants (`Learned::constants`, DuckDB's own
/// `ConstantExpression::FromValue`, which writes a value so it binds back to
/// its exact type), and no learn stage. Its text is printed once, by DuckDB's
/// `ToString`, for duckdb-python's `sql`, and checked to read back: bound on
/// the connection, it gives the names and types the tree gives.
#include "compose/compose.hpp"
#include "compose/stages.hpp"

#include "core/error.hpp"
#include "step/step.hpp"

#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types.hpp"       // IWYU pragma: keep
#include "duckdb/common/types/value.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/prepared_statement.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp" // IWYU pragma: keep
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp" // IWYU pragma: keep

#include <algorithm>
#include <cstddef>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::compose {

namespace {

/// The fix for a bug of sqlearn's.
constexpr std::string_view report = "please report it at https://github.com/glaucis/sqlearn/issues";

/// Return a column's learned values, written in as constants.
/// @param values What its step learned.
/// @param column The column.
/// @return Its values; none for a column, or a step, that learned nothing.
step::Learned constants_of(const step::Values &values, const std::string &column) {
    const auto found = std::ranges::find(values, column, &step::ColumnValues::column);
    if (found == values.end()) {
        return step::Learned::constants({.column = column, .values = {}});
    }
    return step::Learned::constants(*found);
}

} // namespace

duckdb::unique_ptr<duckdb::SelectStatement> apply_statement(const Input &input,
                                                            std::span<const Placed> chain,
                                                            std::span<const step::Values> values) {
    if (values.size() != chain.size()) {
        throw core::Error(std::format("an apply query was given values of {} steps for a chain "
                                      "of {}",
                                      values.size(), chain.size()),
                          "learn gives one entry a step, empty for a step that learns nothing",
                          std::string(report));
    }
    detail::Stages stages(input, nullptr);
    auto learned = values.begin();
    for (const Placed &placed : chain) {
        const step::Values &own = *learned++;
        stages.apply(
            placed, [&](std::size_t index) { return constants_of(own, placed.columns.at(index)); },
            std::nullopt);
    }
    // The last stage's columns under their own names: a stage holds a column
    // equal to an earlier one but for case under a name of its own.
    const detail::Frame &frame = stages.frame();
    auto select = duckdb::make_uniq<duckdb::SelectNode>();
    for (std::size_t at = 0; at < frame.names.size(); ++at) {
        auto column = duckdb::make_uniq<duckdb::ColumnRefExpression>(
            duckdb::Identifier(frame.held.at(at)), duckdb::Identifier(frame.stage));
        column->SetAlias(duckdb::Identifier(frame.names.at(at)));
        select->select_list.push_back(std::move(column));
    }
    select->from_table = detail::stage_ref(frame.stage);
    return stages.statement(std::move(select));
}

std::string apply_sql(const duckdb::SelectStatement &statement, duckdb::Connection &con) {
    const auto tree = con.Prepare(statement.Copy());
    if (tree->HasError()) {
        throw core::UserError("DuckDB refused the query that applies the steps.", tree->GetError(),
                              "check the step its stage names (sNN_, NN its position).");
    }
    std::string text = statement.ToString();
    const auto back = con.Prepare(text);
    if (back->HasError()) {
        throw core::Error("the apply query's text does not read back", back->GetError(),
                          std::string(report));
    }
    const auto &names = tree->GetNames();
    const auto &types = tree->GetTypes();
    const auto &read_names = back->GetNames();
    const auto &read_types = back->GetTypes();
    if (read_names.size() != names.size()) {
        throw core::Error(std::format("the apply query's text reads back {} columns, not {}",
                                      read_names.size(), names.size()),
                          "its text must read back as its tree", std::string(report));
    }
    for (std::size_t at = 0; at < names.size(); ++at) {
        const std::string name = names.at(at).GetIdentifierName();
        if (read_names.at(at).GetIdentifierName() != name || read_types.at(at) != types.at(at)) {
            throw core::Error(
                std::format("the apply query's column '{}' of type {} reads back as '{}' of "
                            "type {}",
                            name, types.at(at).ToString(), read_names.at(at).GetIdentifierName(),
                            read_types.at(at).ToString()),
                "its text must read back as its tree", std::string(report));
        }
    }
    return text;
}

} // namespace sq::compose
