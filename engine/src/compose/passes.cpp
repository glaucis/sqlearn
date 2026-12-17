/// @file
/// The standard deviation's and the variance's two compensated passes (ADR
/// 0078). G1's markers `__sqlearn_std(x)` and `__sqlearn_var(x)` are found
/// anywhere in a learned value by walking its tree with an explicit stack
/// (ADR 0098); each distinct argument is learned once a learn stage, in two
/// one-row stages before it:
///
///     lNN_<name>_mean AS MATERIALIZED (
///         SELECT favg(p.x0) AS u0, … FROM (SELECT CAST(<x> AS DOUBLE) AS x0, …
///                                          FROM <frame>) p),
///     lNN_<name>_var AS MATERIALIZED (
///         SELECT CASE WHEN min(p.x0) = max(p.x0) AND isfinite(min(p.x0))
///                THEN 0.0 ELSE favg(pow(p.x0 - lNN_<name>_mean.u0, 2)) END AS v0, …
///         FROM (…) p, lNN_<name>_mean)
///
/// and the marker becomes `lNN_<name>_var.v0` (a variance) or its square
/// root (a standard deviation), read per row inside an aggregate and once,
/// by `any_value`, outside one. An aggregate is known by DuckDB's own
/// catalogue, never by a list of sqlearn's.
#include "compose/compose.hpp"
#include "compose/stages.hpp"

#include "core/error.hpp"
#include "expr/helpers.hpp"
#include "expr/tree.hpp"

#include "duckdb/catalog/catalog.hpp"
#include "duckdb/catalog/catalog_entry.hpp"
#include "duckdb/catalog/entry_lookup_info.hpp"
#include "duckdb/common/enums/catalog_type.hpp"
#include "duckdb/common/enums/cte_materialize.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/enums/on_entry_not_found.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/optional_ptr.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/expression/case_expression.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/expression/comparison_expression.hpp"
#include "duckdb/parser/expression/conjunction_expression.hpp"
#include "duckdb/parser/expression/function_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/parsed_expression_iterator.hpp"
#include "duckdb/parser/qualified_name.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/result_modifier.hpp"
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp"
#include "duckdb/parser/tableref/subqueryref.hpp"

#include <cstddef>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map> // IWYU pragma: keep
#include <utility>
#include <vector>

namespace sq::compose::detail {

namespace {

/// The alias of the passes' projection of their arguments.
constexpr std::string_view projected = "p";

/// Return the marker a node is, if it is one: an unqualified call of a
/// marker's name.
/// @param node Any node.
/// @return The marker's name, or none.
std::optional<std::string_view> marker_of(const duckdb::ParsedExpression &node) {
    if (node.GetExpressionClass() != duckdb::ExpressionClass::FUNCTION) {
        return std::nullopt;
    }
    const auto &function = node.Cast<duckdb::FunctionExpression>();
    const auto &qualified = function.GetQualifiedName();
    if (!qualified.Catalog().empty() || !qualified.Schema().empty()) {
        return std::nullopt;
    }
    const std::string &name = function.FunctionName().GetIdentifierName();
    for (const std::string_view marker : {expr::std_marker, expr::var_marker, expr::quantile_marker,
                                          expr::mode_marker, expr::target_stats_marker}) {
        if (name == marker) {
            return marker;
        }
    }
    return std::nullopt;
}

/// Return a call of a function by its name.
expr::Tree call(std::string_view function, expr::Tree x) {
    std::vector<expr::Tree> args;
    args.push_back(std::move(x));
    return expr::call(function, std::move(args));
}

/// Return the column of a pass, qualified by its table.
expr::Tree column(std::string_view table, std::string_view name) {
    return duckdb::make_uniq<duckdb::ColumnRefExpression>(duckdb::Identifier(name),
                                                          duckdb::Identifier(table));
}

/// Return a pass's argument column `x<k>`, read from the projection.
expr::Tree argument(std::size_t index) {
    return column(projected, std::format("x{}", index));
}

/// Return the projection both passes read: each argument as DOUBLE, `x<k>`,
/// from the frame, aliased `p`.
duckdb::unique_ptr<duckdb::TableRef> projection(const std::vector<expr::Tree> &arguments,
                                                const Frame &frame) {
    auto node = duckdb::make_uniq<duckdb::SelectNode>();
    for (std::size_t index = 0; index < arguments.size(); ++index) {
        expr::Tree value = arguments.at(index)->Copy();
        point(value, frame);
        expr::Tree as_double = duckdb::make_uniq<duckdb::CastExpression>(
            duckdb::LogicalType::DOUBLE, std::move(value));
        as_double->SetAlias(duckdb::Identifier(std::format("x{}", index)));
        node->select_list.push_back(std::move(as_double));
    }
    node->from_table = stage_ref(frame.stage);
    auto statement = duckdb::make_uniq<duckdb::SelectStatement>();
    statement->node = std::move(node);
    return duckdb::make_uniq<duckdb::SubqueryRef>(std::move(statement),
                                                  duckdb::Identifier(projected));
}

/// Return a one-row stage of a select node, `MATERIALIZED` so it is computed
/// once.
duckdb::unique_ptr<duckdb::CommonTableExpressionInfo>
one_row(duckdb::unique_ptr<duckdb::SelectNode> node) {
    auto info = duckdb::make_uniq<duckdb::CommonTableExpressionInfo>();
    info->query_node = std::move(node);
    info->materialized = duckdb::CTEMaterialize::CTE_MATERIALIZE_ALWAYS;
    return info;
}

/// Refuse a marker sqlearn does not learn yet (the target's statistics), or
/// one not as sq.agg builds it: one value a row for a standard deviation, a
/// variance or a mode; the value sorted, `q` and the method for a quantile;
/// never DISTINCT, a FILTER or an ORDER BY.
/// @param node The marker's call.
/// @param marker Its name.
/// @param placed The step learning it.
/// @throws core::StepError For either.
void refuse_shape(const duckdb::ParsedExpression &node, std::string_view marker,
                  const Placed &placed) {
    const bool quantile = marker == expr::quantile_marker;
    const bool mode = marker == expr::mode_marker;
    if (!quantile && !mode && marker != expr::std_marker && marker != expr::var_marker) {
        throw core::StepError(
            std::format("{} (step {}) learns {}, which sqlearn does not learn yet.", placed.name,
                        placed.position, marker),
            std::format("{} is learned from the target, by stages of its own, which this build "
                        "does not have yet.",
                        marker),
            "learn the column's statistics with sq.agg's aggregates for now.", placed.name,
            placed.position);
    }
    const auto &function = node.Cast<duckdb::FunctionExpression>();
    const std::size_t arity = quantile ? 3 : 1;
    if (function.GetArguments().size() != arity || function.Distinct() || function.Filter() ||
        !function.OrderBy()->orders.empty()) {
        throw core::StepError(
            std::format("{} (step {}) learns {} of {} arguments.", placed.name, placed.position,
                        marker, function.GetArguments().size()),
            std::format("{} takes {} as sq.agg builds it, and nothing else.", marker,
                        quantile ? "a value a row, q and the method" : "one value a row"),
            quantile ? "build it with sq.agg.quantile, sq.agg.median or sq.agg.iqr."
            : mode   ? "build it with sq.agg.mode."
                     : "build it with sq.agg.std or sq.agg.var.",
            placed.name, placed.position);
    }
}

} // namespace

Passes::Passes(duckdb::ClientContext &context, const Placed &placed, std::string stage, Sort &sort,
               Mode &mode)
    : context_(&context), placed_(&placed), stage_(std::move(stage)), sort_(&sort), mode_(&mode) {}

std::string Passes::var_stage() const {
    return stage_ + "_var";
}

bool Passes::aggregate(const duckdb::ParsedExpression &function) {
    const auto &qualified = function.Cast<duckdb::FunctionExpression>().GetQualifiedName();
    const std::string key = qualified.ToString();
    if (const auto known = aggregates_.find(key); known != aggregates_.end()) {
        return known->second;
    }
    bool found = false;
    try {
        context_->RunFunctionInTransaction([&] {
            // Scalar, aggregate and window functions share one set of the
            // catalogue: a lookup of one kind finds any of them, as DuckDB's
            // binder looks a call up.
            const auto entry = duckdb::Catalog::GetEntry(
                *context_,
                duckdb::EntryLookupInfo(duckdb::CatalogType::SCALAR_FUNCTION_ENTRY, qualified),
                duckdb::OnEntryNotFound::RETURN_NULL);
            found = entry && entry->type == duckdb::CatalogType::AGGREGATE_FUNCTION_ENTRY;
        });
    } catch (const duckdb::Exception &) {
        // A name the catalogue cannot look up (a catalogue not attached) is
        // no aggregate here; DuckDB refuses it when the statement binds.
        found = false;
    }
    aggregates_.emplace(key, found);
    return found;
}

void Passes::refuse_nested(const duckdb::ParsedExpression &argument, std::string_view marker) {
    std::vector<const duckdb::ParsedExpression *> stack{&argument};
    while (!stack.empty()) {
        const duckdb::ParsedExpression &node = *stack.back();
        stack.pop_back();
        const bool nested = node.GetExpressionClass() == duckdb::ExpressionClass::WINDOW ||
                            (node.GetExpressionClass() == duckdb::ExpressionClass::FUNCTION &&
                             (marker_of(node) || aggregate(node)));
        if (nested) {
            throw core::StepError(
                std::format("{} (step {}) learns an aggregate inside {}.", placed_->name,
                            placed_->position, marker),
                std::format("{} is learned from one value a row; an aggregate inside it ({}) "
                            "needs levels of passes, which sqlearn does not learn yet.",
                            marker, node.ToString()),
                "learn the inner aggregate beside it, or in an earlier step.", placed_->name,
                placed_->position);
        }
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            node, [&stack](const duckdb::ParsedExpression &child) { stack.push_back(&child); });
    }
}

expr::Tree Passes::read(const duckdb::ParsedExpression &node, std::string_view marker,
                        bool in_aggregate) {
    refuse_shape(node, marker, *placed_);
    const auto &function = node.Cast<duckdb::FunctionExpression>();
    for (const auto &argument : function.GetArguments()) {
        refuse_nested(argument.GetExpression(), marker);
    }
    if (marker == expr::quantile_marker) {
        return sort_->read(node, in_aggregate);
    }
    if (marker == expr::mode_marker) {
        return mode_->read(node, in_aggregate);
    }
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
    expr::Tree value = column(var_stage(), std::format("v{}", index));
    if (!in_aggregate) {
        value = call("any_value", std::move(value));
    }
    if (marker == expr::std_marker) {
        value = call("sqrt", std::move(value));
    }
    value->SetAlias(node.GetAlias());
    return value;
}

void Passes::take(expr::Tree &value) {
    struct Visit {
        expr::Tree *slot;
        bool in_aggregate;
    };
    std::vector<Visit> stack{{.slot = &value, .in_aggregate = false}};
    while (!stack.empty()) {
        const Visit visit = stack.back();
        stack.pop_back();
        duckdb::ParsedExpression &node = **visit.slot;
        if (const auto marker = marker_of(node)) {
            *visit.slot = read(node, *marker, visit.in_aggregate);
            continue;
        }
        const bool inside =
            visit.in_aggregate || node.GetExpressionClass() == duckdb::ExpressionClass::WINDOW ||
            (node.GetExpressionClass() == duckdb::ExpressionClass::FUNCTION && aggregate(node));
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            node, [&stack, inside](duckdb::unique_ptr<duckdb::ParsedExpression> &child) {
                stack.push_back({.slot = &child, .in_aggregate = inside});
            });
    }
}

void Passes::add(duckdb::CommonTableExpressionMap &ctes, const Frame &frame) const {
    const std::string mean_stage = stage_ + "_mean";
    auto means = duckdb::make_uniq<duckdb::SelectNode>();
    auto spreads = duckdb::make_uniq<duckdb::SelectNode>();
    for (std::size_t index = 0; index < arguments_.size(); ++index) {
        // The first pass: the compensated mean of the present values.
        expr::Tree mean = render(*call("favg", argument(index)));
        mean->SetAlias(duckdb::Identifier(std::format("u{}", index)));
        means->select_list.push_back(std::move(mean));

        // The second: the compensated mean of the squared distances, or
        // exactly 0 when every value is the same and finite.
        std::vector<expr::Tree> difference;
        difference.push_back(argument(index));
        difference.push_back(column(mean_stage, std::format("u{}", index)));
        std::vector<expr::Tree> squared;
        squared.push_back(expr::call("-", std::move(difference)));
        squared.push_back(expr::constant(duckdb::Value::INTEGER(2)));
        expr::Tree spread = render(*call("favg", expr::call("pow", std::move(squared))));

        auto same = duckdb::make_uniq<duckdb::ComparisonExpression>(
            duckdb::ExpressionType::COMPARE_EQUAL, call("min", argument(index)),
            call("max", argument(index)));
        auto finite = call("isfinite", call("min", argument(index)));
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
    means->from_table = projection(arguments_, frame);
    std::vector<duckdb::unique_ptr<duckdb::TableRef>> from;
    from.push_back(projection(arguments_, frame));
    from.push_back(stage_ref(mean_stage));
    spreads->from_table = cross(std::move(from));
    ctes.map.insert(duckdb::Identifier(mean_stage), one_row(std::move(means)));
    ctes.map.insert(duckdb::Identifier(var_stage()), one_row(std::move(spreads)));
}

void refuse_markers(const duckdb::ParsedExpression &tree, const Placed &placed) {
    std::vector<const duckdb::ParsedExpression *> stack{&tree};
    while (!stack.empty()) {
        const duckdb::ParsedExpression &node = *stack.back();
        stack.pop_back();
        if (const auto marker = marker_of(node)) {
            throw core::Error(
                std::format("{} (step {}) applies {}, a marker only a learned value holds",
                            placed.name, placed.position, *marker),
                "a marker stands for a value learned from the whole column; to_apply reads "
                "it through learned, never builds it",
                "please report it at https://github.com/glaucis/sqlearn/issues");
        }
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            node, [&stack](const duckdb::ParsedExpression &child) { stack.push_back(&child); });
    }
}

} // namespace sq::compose::detail
