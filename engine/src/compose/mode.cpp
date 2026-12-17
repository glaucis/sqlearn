/// @file
/// The modes of one learn stage (ADR 0078, the old `_mode_ctes`). Every mode
/// marker `__sqlearn_mode(x)` of a learn stage is learned by counting each
/// present value of each distinct `x` in a `GROUP BY`, which spills to disk,
/// and keeping the most frequent, the smallest of a tie (`min_by` over the
/// count descending, then the value), as scikit-learn's `most_frequent`
/// does; NULL when `x` has no present value. One branch a distinct `x`, each
/// one row of one column, stacked by `UNION ALL BY NAME` and read back by
/// `any_value`, so each column keeps its own type and the tree grows linearly
/// with the modes (a stage a mode, cross-joined, made DuckDB's planning grow
/// faster than the number of stages: 4 s for 200 modes, the old Python's
/// finding):
///
///     lNN_<name>_mode AS MATERIALIZED (
///         SELECT any_value(m0) AS m0, … FROM (
///             SELECT min_by(x, row(-c, x)) AS m0
///             FROM (SELECT x, count_star() AS c
///                   FROM (SELECT <x0> AS x FROM <frame>[, <below>…]) v
///                   WHERE x IS NOT NULL GROUP BY x) g
///             UNION ALL BY NAME …) stacked)
///
/// The marker becomes its column `m0`, `m1`, …, read per row inside an aggregate and once, by
/// `any_value`, outside one. Every tree is DuckDB's own, built here, never
/// text.
#include "compose/stages.hpp"

#include "expr/tree.hpp"

#include "duckdb/common/enums/cte_materialize.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/enums/set_operation_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/projection_index.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/expression/function_expression.hpp"
#include "duckdb/parser/expression/operator_expression.hpp"
#include "duckdb/parser/group_by_node.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/query_node/set_operation_node.hpp"
#include "duckdb/parser/result_modifier.hpp" // IWYU pragma: keep
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp"
#include "duckdb/parser/tableref/subqueryref.hpp"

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

/// Return a call of a function over its arguments, in order.
template <class... Args> expr::Tree fn(std::string_view function, Args... args) {
    std::vector<expr::Tree> list;
    (list.push_back(std::move(args)), ...);
    return expr::call(function, std::move(list));
}

/// Return an unqualified column.
expr::Tree col(std::string_view name) {
    return expr::column(name);
}

/// Return an expression aliased.
expr::Tree named(expr::Tree value, std::string_view alias) {
    value->SetAlias(duckdb::Identifier(alias));
    return value;
}

/// Return the name of the mode stage's column of a distinct argument.
std::string mode_slot(std::size_t index) {
    return std::format("m{}", index);
}

/// Return a select node as a table in a FROM, under an alias.
duckdb::unique_ptr<duckdb::TableRef> subquery(duckdb::unique_ptr<duckdb::QueryNode> node,
                                              std::string_view alias) {
    auto statement = duckdb::make_uniq<duckdb::SelectStatement>();
    statement->node = std::move(node);
    return duckdb::make_uniq<duckdb::SubqueryRef>(std::move(statement), duckdb::Identifier(alias));
}

/// Return a select of items from a table.
duckdb::unique_ptr<duckdb::SelectNode> select(std::vector<expr::Tree> items,
                                              duckdb::unique_ptr<duckdb::TableRef> from) {
    auto node = duckdb::make_uniq<duckdb::SelectNode>();
    for (auto &item : items) {
        node->select_list.push_back(std::move(item));
    }
    node->from_table = std::move(from);
    return node;
}

/// Return one branch: the mode of one argument, one row, one column `m0`, `m1`, ….
/// @param argument The argument, pointed at the frame.
/// @param index Its place among the stage's distinct arguments.
/// @param from The data it reads: the frame and the stages below.
duckdb::unique_ptr<duckdb::SelectNode> branch(expr::Tree argument, std::size_t index,
                                              duckdb::unique_ptr<duckdb::TableRef> from) {
    // Each value of the argument, `x`.
    std::vector<expr::Tree> values;
    values.push_back(named(std::move(argument), "x"));
    auto read = select(std::move(values), std::move(from));

    // Each present value counted once.
    std::vector<expr::Tree> counted_items;
    counted_items.push_back(col("x"));
    counted_items.push_back(named(fn("count_star"), "c"));
    auto counted = select(std::move(counted_items), subquery(std::move(read), "v"));
    counted->where_clause = duckdb::make_uniq<duckdb::OperatorExpression>(
        duckdb::ExpressionType::OPERATOR_IS_NOT_NULL, col("x"));
    counted->groups.group_expressions.push_back(col("x"));
    duckdb::GroupingSet set;
    set.insert(duckdb::ProjectionIndex(0));
    counted->groups.grouping_sets.push_back(std::move(set));

    // The most frequent, the smallest of a tie: the least (-count, value).
    std::vector<expr::Tree> mode_items;
    mode_items.push_back(
        named(fn("min_by", col("x"), fn("row", fn("-", col("c")), col("x"))), mode_slot(index)));
    return select(std::move(mode_items), subquery(std::move(counted), "g"));
}

} // namespace

Mode::Mode(std::string stage) : stage_(std::move(stage) + "_mode") {}

expr::Tree Mode::read(const duckdb::ParsedExpression &node, bool in_aggregate) {
    const auto &function = node.Cast<duckdb::FunctionExpression>();
    const duckdb::ParsedExpression &argument = function.GetArguments().front().GetExpression();
    // One column a distinct argument, so a mode of one value learned twice
    // shares it.
    std::size_t index = 0;
    while (index < arguments_.size() && !arguments_.at(index)->Equals(argument)) {
        ++index;
    }
    if (index == arguments_.size()) {
        arguments_.push_back(argument.Copy());
    }
    expr::Tree value = duckdb::make_uniq<duckdb::ColumnRefExpression>(
        duckdb::Identifier(mode_slot(index)), duckdb::Identifier(stage_));
    if (!in_aggregate) {
        value = fn("any_value", std::move(value));
    }
    value->SetAlias(node.GetAlias());
    return value;
}

void Mode::add(duckdb::CommonTableExpressionMap &ctes, const Frame &frame,
               const std::vector<std::string> &below) const {
    std::vector<duckdb::unique_ptr<duckdb::SelectNode>> branches;
    branches.reserve(arguments_.size());
    for (std::size_t index = 0; index < arguments_.size(); ++index) {
        expr::Tree argument = arguments_.at(index)->Copy();
        point(argument, frame);
        std::vector<duckdb::unique_ptr<duckdb::TableRef>> from;
        from.push_back(stage_ref(frame.stage));
        for (const std::string &row : below) {
            from.push_back(stage_ref(row));
        }
        branches.push_back(branch(std::move(argument), index, cross(std::move(from))));
    }
    duckdb::unique_ptr<duckdb::QueryNode> stacked;
    if (branches.size() == 1) {
        stacked = std::move(branches.front());
    } else {
        auto all = duckdb::make_uniq<duckdb::SetOperationNode>();
        all->setop_type = duckdb::SetOperationType::UNION_BY_NAME;
        all->setop_all = true;
        for (auto &one : branches) {
            all->children.push_back(std::move(one));
        }
        stacked = std::move(all);
    }
    std::vector<expr::Tree> picks;
    picks.reserve(arguments_.size());
    for (std::size_t index = 0; index < arguments_.size(); ++index) {
        picks.push_back(named(fn("any_value", col(mode_slot(index))), mode_slot(index)));
    }
    auto info = duckdb::make_uniq<duckdb::CommonTableExpressionInfo>();
    info->query_node = select(std::move(picks), subquery(std::move(stacked), "stacked"));
    info->materialized = duckdb::CTEMaterialize::CTE_MATERIALIZE_ALWAYS;
    ctes.map.insert(duckdb::Identifier(stage_), std::move(info));
}

} // namespace sq::compose::detail
