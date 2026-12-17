/// @file
/// The standard deviation's and the variance's two compensated passes (ADR
/// 0078). The markers `__sqlearn_std(x)` and `__sqlearn_var(x)` of one level
/// of a learn stage (levels.cpp) are handed here; each distinct argument is
/// learned once a level, in two one-row stages:
///
///     lNN_<name>_mean AS MATERIALIZED (
///         SELECT favg(p.x0) AS u0, … FROM (SELECT CAST(<x> AS DOUBLE) AS x0, …
///                                          FROM <frame>[, <below>…]) p),
///     lNN_<name>_var AS MATERIALIZED (
///         SELECT CASE WHEN min(p.x0) = max(p.x0) AND isfinite(min(p.x0))
///                THEN 0.0 ELSE favg(pow(p.x0 - lNN_<name>_mean.u0, 2)) END AS v0, …
///         FROM (…) p, lNN_<name>_mean)
///
/// `<below>` the one-row stages of the levels below that the arguments read,
/// and the marker becomes `lNN_<name>_var.v0` (a variance) or its square
/// root (a standard deviation), read per row inside an aggregate and once,
/// by `any_value`, outside one.
#include "compose/compose.hpp"
#include "compose/stages.hpp"

#include "expr/helpers.hpp"
#include "expr/tree.hpp"

#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/parser/common_table_expression_info.hpp" // IWYU pragma: keep
#include "duckdb/parser/expression/case_expression.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/comparison_expression.hpp"
#include "duckdb/parser/expression/conjunction_expression.hpp"
#include "duckdb/parser/expression/function_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/tableref.hpp"

#include <cstddef>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <unordered_map> // IWYU pragma: keep
#include <utility>
#include <vector>

namespace sq::compose::detail {

namespace {

/// The alias of the passes' projection of their arguments.
constexpr std::string_view projected = "p";

/// Return a pass's argument column `x<k>`, read from the projection.
expr::Tree argument(std::size_t index) {
    return col(projected, std::format("x{}", index));
}

/// Return the projection both passes read: each argument as DOUBLE, `x<k>`,
/// from the frame, aliased `p`.
duckdb::unique_ptr<duckdb::TableRef> projection(const std::vector<expr::Tree> &arguments,
                                                const Frame &frame,
                                                const std::vector<std::string> &below) {
    auto node = duckdb::make_uniq<duckdb::SelectNode>();
    for (std::size_t index = 0; index < arguments.size(); ++index) {
        expr::Tree value = arguments.at(index)->Copy();
        point(value, frame);
        expr::Tree as_double = duckdb::make_uniq<duckdb::CastExpression>(
            duckdb::LogicalType::DOUBLE, std::move(value));
        as_double->SetAlias(duckdb::Identifier(std::format("x{}", index)));
        node->select_list.push_back(std::move(as_double));
    }
    std::vector<duckdb::unique_ptr<duckdb::TableRef>> from;
    from.push_back(stage_ref(frame.stage));
    for (const std::string &row : below) {
        from.push_back(stage_ref(row));
    }
    node->from_table = cross(std::move(from));
    return subquery(std::move(node), projected);
}

} // namespace

Passes::Passes(std::string stage) : stage_(std::move(stage)) {}

std::string Passes::var_stage() const {
    return stage_ + "_var";
}

expr::Tree Passes::read(const duckdb::ParsedExpression &node, bool in_aggregate) {
    const auto &function = node.Cast<duckdb::FunctionExpression>();
    const duckdb::ParsedExpression &argument = function.GetArguments().front().GetExpression();
    // One column of the passes a distinct argument, so a variance and a
    // standard deviation of one value share them.
    std::size_t index = 0;
    while (index < arguments_.size() && !arguments_.at(index)->Equals(argument)) {
        ++index;
    }
    if (index == arguments_.size()) {
        arguments_.push_back(argument.Copy());
    }
    expr::Tree value = col(var_stage(), std::format("v{}", index));
    if (!in_aggregate) {
        value = fn("any_value", std::move(value));
    }
    if (function.FunctionName().GetIdentifierName() == expr::std_marker) {
        value = fn("sqrt", std::move(value));
    }
    value->SetAlias(node.GetAlias());
    return value;
}

void Passes::add(duckdb::CommonTableExpressionMap &ctes, const Frame &frame,
                 const std::vector<std::string> &below) const {
    const std::string mean_stage = stage_ + "_mean";
    auto means = duckdb::make_uniq<duckdb::SelectNode>();
    auto spreads = duckdb::make_uniq<duckdb::SelectNode>();
    for (std::size_t index = 0; index < arguments_.size(); ++index) {
        // The first pass: the compensated mean of the present values.
        expr::Tree mean = render(*fn("favg", argument(index)));
        mean->SetAlias(duckdb::Identifier(std::format("u{}", index)));
        means->select_list.push_back(std::move(mean));

        // The second: the compensated mean of the squared distances, or
        // exactly 0 when every value is the same and finite.
        std::vector<expr::Tree> difference;
        difference.push_back(argument(index));
        difference.push_back(col(mean_stage, std::format("u{}", index)));
        std::vector<expr::Tree> squared;
        squared.push_back(expr::call("-", std::move(difference)));
        squared.push_back(expr::constant(duckdb::Value::INTEGER(2)));
        expr::Tree spread = render(*fn("favg", expr::call("pow", std::move(squared))));

        auto same = duckdb::make_uniq<duckdb::ComparisonExpression>(
            duckdb::ExpressionType::COMPARE_EQUAL, fn("min", argument(index)),
            fn("max", argument(index)));
        auto finite = fn("isfinite", fn("min", argument(index)));
        auto check = duckdb::make_uniq<duckdb::ConjunctionExpression>(
            duckdb::ExpressionType::CONJUNCTION_AND, std::move(same), std::move(finite));
        auto choice = duckdb::make_uniq<duckdb::CaseExpression>();
        duckdb::CaseCheck when;
        when.when_expr = std::move(check);
        when.then_expr = expr::constant(duckdb::Value::DOUBLE(0.0));
        choice->CaseChecksMutable().push_back(std::move(when));
        choice->ElseMutable() = std::move(spread);
        choice->SetAlias(duckdb::Identifier(std::format("v{}", index)));
        spreads->select_list.push_back(std::move(choice));
    }
    means->from_table = projection(arguments_, frame, below);
    std::vector<duckdb::unique_ptr<duckdb::TableRef>> from;
    from.push_back(projection(arguments_, frame, below));
    from.push_back(stage_ref(mean_stage));
    spreads->from_table = cross(std::move(from));
    ctes.map.insert(duckdb::Identifier(mean_stage), stage_of(std::move(means), true));
    ctes.map.insert(duckdb::Identifier(var_stage()), stage_of(std::move(spreads), true));
}

} // namespace sq::compose::detail
