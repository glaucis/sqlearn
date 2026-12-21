/// @file
/// The learn query: a chain of steps built into one statement of DuckDB's
/// own trees, run as a tree, one row back. Each stage names its columns so
/// DuckDB tells them apart: DuckDB compares names without case, so a column
/// equal to an earlier one but for case (`age` beside `Age`) is held under a
/// name of its own inside the statement, and each reference a step makes to
/// a column of the data is pointed at the column of the stage it reads,
/// qualified by the stage, so a column named like a learn stage's slot (`n`,
/// `v0`) is never ambiguous. What a step gives is named as ADR 0035 says
/// (`output_names`); every step's values are read before any step is told
/// by `after_learn`, the last step first, so a later step's refusal leaves
/// no earlier step told.
#include "compose/compose.hpp"
#include "compose/diagnose.hpp"
#include "compose/plan.hpp"
#include "compose/stages.hpp"

#include "core/expects.hpp"
#include "expr/tree.hpp"
#include "memory/memory.hpp"
#include "query/query.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include "duckdb/common/enums/cte_materialize.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/enums/joinref_type.hpp"
#include "duckdb/common/enums/tableref_type.hpp"
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/insertion_order_preserving_map.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/main/setting_info.hpp"
#include "duckdb/main/settings.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/expression/lambda_expression.hpp"
#include "duckdb/parser/expression/star_expression.hpp"
#include "duckdb/parser/group_by_node.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/parsed_expression_iterator.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/query_node/set_operation_node.hpp"
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp"
#include "duckdb/parser/tableref/basetableref.hpp"
#include "duckdb/parser/tableref/emptytableref.hpp"
#include "duckdb/parser/tableref/joinref.hpp"
#include "duckdb/parser/tableref/subqueryref.hpp"

#include <algorithm>
#include <compare> // IWYU pragma: keep
#include <cstddef>
#include <cstdint>
#include <exception>
#include <format>
#include <functional>
#include <iterator>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <new>
#include <optional>
#include <span>
#include <string>
#include <unordered_map> // IWYU pragma: keep
#include <unordered_set>
#include <utility>
#include <vector>

namespace sq::compose {

namespace detail {

namespace {

/// The first stage, the input's query.
constexpr std::string_view source_stage = "source";

/// A learn stage's column holding the rows that reached it.
constexpr std::string_view rows_slot = "n";

/// Return the names a stage gives its columns: each column's own, unless it
/// equals an earlier one but for case, when it is `<name>_1`, `<name>_2`, …,
/// the first such name no column of the stage holds or is named.
/// @param names The columns' names, in order.
/// @return The stage's names, in the same order, no two equal but for case.
std::vector<std::string> stage_columns(std::span<const std::string> names) {
    // Every name the data holds is taken first, so a column renamed for case
    // (age beside Age) is never held under a name another column has (age_1).
    duckdb::identifier_set_t named;
    for (const std::string &name : names) {
        named.insert(duckdb::Identifier(name));
    }
    duckdb::identifier_set_t taken;
    std::vector<std::string> held;
    held.reserve(names.size());
    for (const std::string &name : names) {
        std::string candidate = name;
        for (std::size_t suffix = 1;
             taken.contains(duckdb::Identifier(candidate)) ||
             (candidate != name && named.contains(duckdb::Identifier(candidate)));
             ++suffix) {
            candidate = std::format("{}_{}", name, suffix);
        }
        taken.insert(duckdb::Identifier(candidate));
        held.push_back(std::move(candidate));
    }
    return held;
}

/// Return the frame of a stage, its columns named as the steps see them.
Frame frame_of(std::string stage, std::vector<std::string> names) {
    std::vector<std::string> held = stage_columns(names);
    return {
        .stage = std::move(stage), .names = std::move(names), .held = std::move(held), .from = {}};
}

/// Return the column a frame holds under a name, matched exactly (with
/// case), the first of that name.
/// @return Its index, or none.
std::optional<std::size_t> column_of(const Frame &frame, std::string_view name) {
    const auto found = std::ranges::find(frame.names, name);
    if (found == frame.names.end()) {
        return std::nullopt;
    }
    return static_cast<std::size_t>(found - frame.names.begin());
}

/// Return the reference to a frame's column, qualified by its stage.
expr::Tree reference(const Frame &frame, std::size_t column) {
    return duckdb::make_uniq<duckdb::ColumnRefExpression>(duckdb::Identifier(frame.held.at(column)),
                                                          duckdb::Identifier(frame.stage));
}

/// The names of the lambda parameters in scope at a node.
using Scope = std::shared_ptr<const duckdb::identifier_set_t>;

/// One node for `point` to walk, with the parameters in scope there.
using Visit = std::pair<expr::Tree *, Scope>;

/// Return a lambda's sides for `point` to walk: its body with its own
/// parameters added to the scope, compared without regard to case as
/// DuckDB's binder compares them (LambdaExpression::IsLambdaParameter); or,
/// when its left side is no list of parameters (DuckDB binds it as JSON's
/// `->` operator), both sides with the scope as it is.
/// @param lambda The lambda.
/// @param scope The parameters in scope around it.
/// @return The sides to walk.
std::vector<Visit> open_lambda(duckdb::LambdaExpression &lambda, const Scope &scope) {
    std::string error;
    const auto parameters = lambda.ExtractColumnRefExpressions(error);
    std::vector<Visit> sides;
    if (!error.empty()) {
        sides.emplace_back(&lambda.LeftMutable(), scope);
        sides.emplace_back(&lambda.RightMutable(), scope);
        return sides;
    }
    auto inner = std::make_shared<duckdb::identifier_set_t>(*scope);
    for (const duckdb::ParsedExpression &parameter : parameters) {
        inner->insert(parameter.Cast<duckdb::ColumnRefExpression>().GetColumnName());
    }
    sides.emplace_back(&lambda.RightMutable(), std::move(inner));
    return sides;
}

} // namespace

void point(expr::Tree &tree, const Frame &frame) {
    // Each node with the lambda parameters in scope where it stands.
    std::vector<Visit> stack;
    stack.emplace_back(&tree, std::make_shared<const duckdb::identifier_set_t>());
    while (!stack.empty()) {
        auto [slot, scope] = std::move(stack.back());
        stack.pop_back();
        duckdb::ParsedExpression &node = **slot;
        if (node.GetExpressionClass() == duckdb::ExpressionClass::LAMBDA) {
            std::ranges::move(open_lambda(node.Cast<duckdb::LambdaExpression>(), scope),
                              std::back_inserter(stack));
            continue;
        }
        if (node.GetExpressionClass() == duckdb::ExpressionClass::COLUMN_REF) {
            const auto &ref = node.Cast<duckdb::ColumnRefExpression>();
            const auto column = ref.IsQualified() || scope->contains(ref.GetColumnName())
                                    ? std::nullopt
                                    : column_of(frame, ref.GetColumnName().GetIdentifierName());
            if (column) {
                auto pointed = reference(frame, *column);
                pointed->SetAlias(node.GetAlias());
                *slot = std::move(pointed);
            }
            continue;
        }
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            node, [&stack, &scope](duckdb::unique_ptr<duckdb::ParsedExpression> &child) {
                stack.emplace_back(&child, scope);
            });
    }
}

duckdb::unique_ptr<duckdb::TableRef> stage_ref(std::string_view stage) {
    auto ref = duckdb::make_uniq<duckdb::BaseTableRef>();
    ref->SetTable(duckdb::Identifier(stage));
    return ref;
}

duckdb::unique_ptr<duckdb::TableRef>
cross(std::vector<duckdb::unique_ptr<duckdb::TableRef>> tables) {
    duckdb::unique_ptr<duckdb::TableRef> joined;
    for (auto &table : tables) {
        if (!joined) {
            joined = std::move(table);
            continue;
        }
        auto join = duckdb::make_uniq<duckdb::JoinRef>(duckdb::JoinRefType::CROSS);
        join->left = std::move(joined);
        join->right = std::move(table);
        joined = std::move(join);
    }
    return joined;
}

duckdb::unique_ptr<duckdb::TableRef> frame_with(const Frame &frame,
                                                const std::vector<std::string> &below) {
    std::vector<duckdb::unique_ptr<duckdb::TableRef>> from;
    from.push_back(stage_ref(frame.stage));
    for (const std::string &row : below) {
        from.push_back(stage_ref(row));
    }
    return cross(std::move(from));
}

expr::Tree col(std::string_view name) {
    return expr::column(name);
}

expr::Tree col(std::string_view table, std::string_view name) {
    return duckdb::make_uniq<duckdb::ColumnRefExpression>(duckdb::Identifier(name),
                                                          duckdb::Identifier(table));
}

expr::Tree named(expr::Tree value, std::string_view alias) {
    value->SetAlias(duckdb::Identifier(alias));
    return value;
}

duckdb::unique_ptr<duckdb::TableRef> subquery(duckdb::unique_ptr<duckdb::QueryNode> node,
                                              std::string_view alias) {
    auto statement = duckdb::make_uniq<duckdb::SelectStatement>();
    statement->node = std::move(node);
    return duckdb::make_uniq<duckdb::SubqueryRef>(std::move(statement), duckdb::Identifier(alias));
}

duckdb::unique_ptr<duckdb::SelectNode> select(std::vector<expr::Tree> items,
                                              duckdb::unique_ptr<duckdb::TableRef> from) {
    auto node = duckdb::make_uniq<duckdb::SelectNode>();
    for (auto &item : items) {
        node->select_list.push_back(std::move(item));
    }
    node->from_table = std::move(from);
    return node;
}

duckdb::unique_ptr<duckdb::CommonTableExpressionInfo>
stage_of(duckdb::unique_ptr<duckdb::QueryNode> node, bool materialized) {
    auto info = duckdb::make_uniq<duckdb::CommonTableExpressionInfo>();
    info->query_node = std::move(node);
    if (materialized) {
        info->materialized = duckdb::CTEMaterialize::CTE_MATERIALIZE_ALWAYS;
    }
    return info;
}

std::vector<std::string> output_names(const std::vector<Named> &outputs, const Placed &placed) {
    std::vector<std::string> names(outputs.size());
    duckdb::identifier_set_t taken;
    std::vector<std::size_t> created;
    for (std::size_t at = 0; at < outputs.size(); ++at) {
        const Named &output = outputs.at(at);
        if (!output.label.empty() || output.category) {
            created.push_back(at);
            continue;
        }
        if (std::ranges::find(names, output.column) != names.end()) {
            throw core::StepError(
                std::format("{} (step {}) gives the column '{}' twice.", placed.name,
                            placed.position, output.column),
                "a column given with an empty label is the column itself, and a stage holds "
                "each column once.",
                "give the second output a label of its own.", placed.name, placed.position);
        }
        names.at(at) = output.column;
        taken.insert(duckdb::Identifier(output.column));
    }
    std::ranges::stable_sort(created, [&outputs](std::size_t left, std::size_t right) {
        const Named &a = outputs.at(left);
        const Named &b = outputs.at(right);
        return a.place != b.place ? a.place < b.place : a.label < b.label;
    });
    for (const std::size_t at : created) {
        const std::string base = std::format("{}_{}", outputs.at(at).column, outputs.at(at).label);
        std::string candidate = base;
        for (std::size_t number = 2; taken.contains(duckdb::Identifier(candidate)); ++number) {
            candidate = std::format("{}_{}", base, number);
        }
        taken.insert(duckdb::Identifier(candidate));
        names.at(at) = std::move(candidate);
    }
    return names;
}

ToLearn learning_of(const Placed &placed) {
    ToLearn learning;
    if (!placed.step->learns()) {
        return learning;
    }
    learning.reserve(placed.columns.size());
    for (const std::string &column : placed.columns) {
        const auto field = std::ranges::find(placed.schema, column, &step::Field::name);
        if (field == placed.schema.end()) {
            throw core::Error(std::format("the column '{}' a step reads does not reach it", column),
                              "a chain's steps are placed before they learn, which refuses "
                              "such a column",
                              core::report_line());
        }
        learning.push_back(as_step(placed, [&] { return placed.step->to_learn(*field); }));
    }
    return learning;
}

step::Learned constants_of(const step::Values &values, const std::string &column, bool as_values) {
    // As DuckDB finds a column: whatever the case it is asked in.
    const duckdb::Identifier asked(column);
    const auto found = std::ranges::find_if(
        values, [&](const step::ColumnValues &one) { return asked == one.column; });
    if (found == values.end()) {
        return step::Learned::constants({.column = column, .values = {}}, as_values);
    }
    return step::Learned::constants(*found, as_values);
}

Stages::Stages(const Input &input, duckdb::ClientContext *context) : context_(context) {
    std::vector<std::string> names;
    names.reserve(input.schema.size());
    for (const step::Field &field : input.schema) {
        names.push_back(field.name);
    }
    frame_ = frame_of(std::string(source_stage), std::move(names));
    auto info = duckdb::make_uniq<duckdb::CommonTableExpressionInfo>();
    info->query_node = input.query->Copy();
    for (const std::string &held : frame_.held) {
        info->aliases.emplace_back(held);
    }
    ctes_.map.insert(duckdb::Identifier(source_stage), std::move(info));
}

std::optional<LearnStage> Stages::learn(const Placed &placed, const ToLearn &learning) {
    if (!has_values(learning)) {
        return std::nullopt;
    }
    if (context_ == nullptr) {
        throw core::Error("a chain that only applies was asked to learn",
                          "its stages were begun with no connection, a bug in sqlearn",
                          core::report_line());
    }
    const std::string stage = stage_name(placed.position, placed.name, true);
    Levels levels(*context_, placed, stage);
    LearnStage made;
    auto node = duckdb::make_uniq<duckdb::SelectNode>();
    for (std::size_t column = 0; column < learning.size(); ++column) {
        for (const step::Learn &learn : learning.at(column)) {
            expr::Tree value = render(*learn.aggregate);
            levels.take(value);
            point(value, frame_);
            value->SetAlias(duckdb::Identifier(value_slot(made.slots.size())));
            node->select_list.push_back(std::move(value));
            made.slots.push_back(
                {.column = placed.columns.at(column), .name = learn.name, .hidden = learn.hidden});
        }
    }
    expr::Tree rows = expr::call("count_star", {});
    rows->SetAlias(duckdb::Identifier(rows_slot));
    node->select_list.push_back(std::move(rows));
    // The learn stage's own aggregates computed in a level's read where they
    // can be, so it reads no data of its own (a scaler's mean and rows with
    // its standard deviation's first pass).
    const auto folded = levels.fold(node->select_list, frame_);
    std::vector<duckdb::unique_ptr<duckdb::TableRef>> from;
    from.push_back(stage_ref(folded ? *folded : frame_.stage));
    for (const std::string &row : levels.add(ctes_, frame_)) {
        if (row != folded) {
            from.push_back(stage_ref(row));
        }
    }
    node->from_table = cross(std::move(from));
    ctes_.map.insert(duckdb::Identifier(stage), stage_of(std::move(node), true));
    refuse_deep(placed, stage);
    made.passes = levels.passes();
    return made;
}

/// Return a stage's created columns: each name before numbering and the
/// name taken (`Stages::created`).
/// @param named The stage's outputs.
/// @param names Their names, in the same order.
/// @return The created ones, in order.
CreatedNames created_of(const std::vector<Named> &named, const std::vector<std::string> &names) {
    CreatedNames out;
    for (std::size_t at = 0; at < named.size(); ++at) {
        if (!named.at(at).label.empty() || named.at(at).category) {
            out.emplace_back(std::format("{}_{}", named.at(at).column, named.at(at).label),
                             names.at(at));
        }
    }
    return out;
}

namespace {

/// Return whether a stage's output is a column the step creates: one with
/// a label of its own, or a category.
/// @param output The output.
/// @return Whether it is created.
bool is_created(const Named &output) {
    return !output.label.empty() || output.category;
}

/// Return an output's name before numbering, `<column>_<label>`.
/// @param output The output.
/// @return The name.
std::string base_of(const Named &output) {
    return std::format("{}_{}", output.column, output.label);
}

/// Give each created output the name it took at learn, matched by its
/// name before numbering, in order among equal ones.
/// @param outputs The stage's outputs.
/// @param names Their names, those matched replaced.
/// @param learned The step's created names at learn.
/// @return Whether each output took its learned name.
std::vector<bool> learned_kept(const std::vector<Named> &outputs, std::vector<std::string> &names,
                               const CreatedNames &learned) {
    std::vector<bool> used(learned.size(), false);
    std::vector<bool> kept(outputs.size(), false);
    for (std::size_t at = 0; at < outputs.size(); ++at) {
        if (!is_created(outputs.at(at))) {
            continue;
        }
        const duckdb::Identifier base(base_of(outputs.at(at)));
        for (std::size_t one = 0; one < learned.size(); ++one) {
            if (!used.at(one) && duckdb::Identifier(learned.at(one).first) == base) {
                used.at(one) = true;
                kept.at(at) = true;
                names.at(at) = learned.at(one).second;
                break;
            }
        }
    }
    return kept;
}

/// Refuse a column reaching the step named as an output it keeps, naming
/// the column as the data spells it.
/// @param outputs The stage's outputs.
/// @param names The stage's names.
/// @param kept Whether each output took its learned name.
/// @param placed The step.
/// @throws core::StepError Naming the column.
void refuse_held(const std::vector<Named> &outputs, const std::vector<std::string> &names,
                 const std::vector<bool> &kept, const Placed &placed) {
    for (std::size_t at = 0; at < names.size(); ++at) {
        if (!kept.at(at)) {
            continue;
        }
        const duckdb::Identifier learned(names.at(at));
        for (std::size_t other = 0; other < names.size(); ++other) {
            if (is_created(outputs.at(other)) || duckdb::Identifier(names.at(other)) != learned) {
                continue;
            }
            const std::string &held = names.at(other);
            const std::string &name = names.at(at);
            const std::string as = held == name ? "" : std::format(", named as '{}'", name);
            throw core::StepError(
                std::format("the data to apply holds '{}'{}, a column {} (step {}) creates.", held,
                            as, placed.name, placed.position),
                std::format("{} named its output '{}' when it learned and keeps that name, so "
                            "the data's own column of that name would stand where the output "
                            "should, and a later step, or your code, would read one for the "
                            "other.",
                            placed.name, name),
                std::format("rename or drop the column '{}' of the data before apply.", held),
                placed.name, placed.position);
        }
    }
}

} // namespace

std::vector<std::string> kept_names(const std::vector<Named> &outputs,
                                    std::vector<std::string> names, const CreatedNames &learned,
                                    const Placed &placed) {
    if (learned.empty()) {
        return names; // nothing learned to keep: the naming rule's names
    }
    const std::vector<bool> kept = learned_kept(outputs, names, learned);
    // A column reaching the step (not one it creates) named as an output it
    // keeps would stand where the output should.
    refuse_held(outputs, names, kept, placed);
    duckdb::identifier_set_t taken;
    for (std::size_t at = 0; at < outputs.size(); ++at) {
        if (!is_created(outputs.at(at)) || kept.at(at)) {
            taken.insert(duckdb::Identifier(names.at(at)));
        }
    }
    // An output learn did not make is numbered past every other name, in
    // the naming rule's order: by place, then label (`output_names`).
    std::vector<std::size_t> rest;
    for (std::size_t at = 0; at < outputs.size(); ++at) {
        if (is_created(outputs.at(at)) && !kept.at(at)) {
            rest.push_back(at);
        }
    }
    std::ranges::stable_sort(rest, [&outputs](std::size_t left, std::size_t right) {
        const Named &a = outputs.at(left);
        const Named &b = outputs.at(right);
        return a.place != b.place ? a.place < b.place : a.label < b.label;
    });
    for (const std::size_t at : rest) {
        const std::string base = base_of(outputs.at(at));
        std::string candidate = base;
        for (std::size_t number = 2; taken.contains(duckdb::Identifier(candidate)); ++number) {
            candidate = std::format("{}_{}", base, number);
        }
        taken.insert(duckdb::Identifier(candidate));
        names.at(at) = std::move(candidate);
    }
    return names;
}

std::vector<std::string> Stages::stage_names(const std::vector<Named> &named,
                                             const Placed &placed) {
    std::vector<std::string> names = output_names(named, placed);
    if (learned_names_ != nullptr) {
        names = kept_names(named, std::move(names), *learned_names_, placed);
    }
    created_ = created_of(named, names);
    return names;
}

void Stages::refuse_in_output(const duckdb::ParsedExpression &output, const Placed &placed) {
    refuse_markers(output, placed);
    if (context_ != nullptr) {
        refuse_aggregates(output, placed, *context_, aggregates_);
    }
}

step::Applied Stages::real_answer(const Placed &placed, const step::Field &field,
                                  const step::Learned &values, bool &repeated) const {
    if (!repeated && ask_dynamic_ != nullptr && context_ != nullptr &&
        placed.step->declared() == step::Kind::dynamic) {
        repeated = true;
        check_dynamic(*placed.step, placed.schema, *ask_dynamic_, *context_);
    }
    return placed.step->to_apply(field, values);
}

void Stages::apply(const Placed &placed, const std::function<step::Learned(std::size_t)> &learned,
                   const std::optional<std::string> &join, Answers *answers) {
    // The answers of this stage's columns, the kept ones reused.
    Answers used;
    bool repeated = false;
    const auto answer = [&](const step::Field &field, const step::Learned &values) {
        if (answers == nullptr) {
            return placed.step->to_apply(field, values);
        }
        // As DuckDB finds a column: whatever the case it is asked in.
        const duckdb::Identifier asked(field.name);
        const auto kept = std::ranges::find_if(
            *answers, [&](const auto &one) { return asked == duckdb::Identifier(one.first); });
        step::Applied given = kept != answers->end() ? step::copied(kept->second)
                                                     : real_answer(placed, field, values, repeated);
        used.emplace_back(field.name, step::copied(given));
        return given;
    };
    std::vector<Named> named;
    std::vector<std::optional<std::string>> sources;
    duckdb::vector<expr::Tree> items;
    for (std::size_t at = 0; at < placed.schema.size(); ++at) {
        const step::Field &field = placed.schema.at(at);
        const auto chosen = std::ranges::find(placed.columns, field.name);
        if (chosen == placed.columns.end() || column_of(frame_, field.name) != at) {
            named.push_back({.column = field.name, .label = "", .place = at});
            sources.emplace_back();
            items.push_back(reference(frame_, at));
            continue;
        }
        const auto index = static_cast<std::size_t>(chosen - placed.columns.begin());
        const step::Learned values = learned(index);
        const bool keep = placed.step->keep();
        if (keep) {
            // Kept under its own name, the outputs beside it (ADR 0035).
            named.push_back({.column = field.name, .label = "", .place = at});
            sources.emplace_back();
            items.push_back(reference(frame_, at));
        }
        for (step::Output &output : as_step(placed, [&] {
                 return step::labelled(answer(field, values), placed.name, keep,
                                       placed.step->suffix());
             })) {
            refuse_in_output(*output.expression, placed);
            named.push_back({.column = field.name,
                             .label = output.label,
                             .place = at,
                             .category = output.category});
            sources.emplace_back(field.name);
            items.push_back(std::move(output.expression));
        }
    }
    std::vector<std::string> names = stage_names(named, placed);
    Frame next = frame_of(stage_name(placed.position, placed.name, false), std::move(names));
    next.from = std::move(sources);
    auto node = duckdb::make_uniq<duckdb::SelectNode>();
    for (std::size_t at = 0; at < items.size(); ++at) {
        point(items.at(at), frame_);
        items.at(at)->SetAlias(duckdb::Identifier(next.held.at(at)));
        node->select_list.push_back(std::move(items.at(at)));
    }
    std::vector<duckdb::unique_ptr<duckdb::TableRef>> from;
    from.push_back(stage_ref(frame_.stage));
    if (join) {
        from.push_back(stage_ref(*join));
    }
    node->from_table = cross(std::move(from));
    ctes_.map.insert(duckdb::Identifier(next.stage), stage_of(std::move(node), false));
    refuse_deep(placed, next.stage);
    frame_ = std::move(next);
    if (answers != nullptr) {
        *answers = std::move(used);
    }
}

namespace {

/// The levels DuckDB plans beyond the deepest stage: the statement's own
/// select and the projection over it. With them a chain of N static steps
/// learning nothing passes the default `max_expression_depth` of 1000 at
/// N = 997, as DuckDB's planner counts (measured 2026-12-18).
constexpr std::size_t levels_beyond = 2;

/// Bytes in a KiB, for the messages.
constexpr std::size_t kib = 1024;

/// Return DuckDB's default `max_expression_depth`, for stages with no
/// connection, from its own setting's definition.
/// @return It.
std::size_t default_depth() {
    return std::stoull(duckdb::MaxExpressionDepthSetting::DefaultValue);
}

/// Return the FROM of a query node, when it is a select that has one.
/// @param node The node.
/// @return Its FROM, or null.
const duckdb::TableRef *from_of(const duckdb::QueryNode &node) {
    if (node.type != duckdb::QueryNodeType::SELECT_NODE) {
        return nullptr;
    }
    return node.Cast<duckdb::SelectNode>().from_table.get();
}

/// Return the branches of a query node, when it is a set operation (the
/// mode's and the sort's stages of several arguments).
/// @param node The node.
/// @return Its branches; none for any other node.
std::vector<const duckdb::QueryNode *> branches_of(const duckdb::QueryNode &node) {
    std::vector<const duckdb::QueryNode *> branches;
    if (node.type == duckdb::QueryNodeType::SET_OPERATION_NODE) {
        for (const auto &child : node.Cast<duckdb::SetOperationNode>().children) {
            branches.push_back(child.get());
        }
    }
    return branches;
}

/// Refuse a kind of query node no stage is built of: its depth would be
/// counted short (sqlearn's bug).
/// @param node The node.
/// @throws core::Error For any node but a select or a set operation.
void refuse_uncounted(const duckdb::QueryNode &node) {
    if (node.type != duckdb::QueryNodeType::SELECT_NODE &&
        node.type != duckdb::QueryNodeType::SET_OPERATION_NODE) {
        throw core::Error("a stage holds a kind of query node its depth is not counted for",
                          "the stages sqlearn builds are selects and set operations alone",
                          core::report_line());
    }
}

/// A stage a query node reads, and how many subqueries deep it reads it.
struct StageRead {
    duckdb::Identifier stage;
    std::size_t nesting;
};

/// Return the stages a query node reads, by name, walked with an explicit
/// stack (ADR 0098): its FROM's tables, joins and subqueries, and each
/// branch of a set operation (the mode's and the sort's stages of several
/// arguments), each with the subqueries it is read inside: DuckDB binds
/// each subquery in a binder of its own, one level within the one around
/// it, so a stage read from inside them is that many levels deeper. A
/// join's sides and a set operation's branches DuckDB binds in binders of
/// their own too, and they are not counted: a join's stage already counts
/// two (`joins`), and probed at every `max_expression_depth` from 8 to 70 on
/// chains of sorting and mode stages (the deepest joins and unions sqlearn
/// builds) sqlearn's refusal came first at every one, with this count.
/// @param node The node.
/// @return The reads, each as often as made.
/// @throws core::Error For a kind of query node no stage is built of
///     (sqlearn's bug: its stages would be counted short).
std::vector<StageRead> read_by(const duckdb::QueryNode &node) {
    std::vector<StageRead> reads;
    std::vector<std::pair<const duckdb::TableRef *, std::size_t>> refs;
    std::vector<std::pair<const duckdb::QueryNode *, std::size_t>> nodes{{&node, 0}};
    while (!nodes.empty() || !refs.empty()) {
        if (!nodes.empty()) {
            const auto [one, nesting] = nodes.back();
            nodes.pop_back();
            refuse_uncounted(*one);
            if (const duckdb::TableRef *from = from_of(*one)) {
                refs.emplace_back(from, nesting);
            }
            for (const duckdb::QueryNode *branch : branches_of(*one)) {
                nodes.emplace_back(branch, nesting);
            }
            continue;
        }
        const auto [ref, nesting] = refs.back();
        refs.pop_back();
        // Other references (a table function, values) read no stage.
        if (ref->type == duckdb::TableReferenceType::BASE_TABLE) {
            reads.push_back(
                {.stage = ref->Cast<duckdb::BaseTableRef>().Table(), .nesting = nesting});
        } else if (ref->type == duckdb::TableReferenceType::JOIN) {
            const auto &join = ref->Cast<duckdb::JoinRef>();
            refs.emplace_back(join.left.get(), nesting);
            refs.emplace_back(join.right.get(), nesting);
        } else if (ref->type == duckdb::TableReferenceType::SUBQUERY) {
            nodes.emplace_back(ref->Cast<duckdb::SubqueryRef>().subquery->node.get(), nesting + 1);
        }
    }
    return reads;
}

/// Return whether a query node's FROM is a join.
/// @param node The node.
/// @return True for a select whose FROM joins.
bool joins(const duckdb::QueryNode &node) {
    return node.type == duckdb::QueryNodeType::SELECT_NODE &&
           node.Cast<duckdb::SelectNode>().from_table &&
           node.Cast<duckdb::SelectNode>().from_table->type == duckdb::TableReferenceType::JOIN;
}

/// Return the depth of the deepest stage a query node reads, each read the
/// subqueries it is made inside deeper (`read_by`).
/// @param node The node.
/// @param depths Each stage's depth, counted so far.
/// @return It; 0 when it reads none counted.
std::size_t deepest_read(const duckdb::QueryNode &node,
                         const duckdb::identifier_map_t<std::size_t> &depths) {
    std::size_t deepest = 0;
    for (const StageRead &read : read_by(node)) {
        if (const auto found = depths.find(read.stage); found != depths.end()) {
            deepest = std::max(deepest, found->second + read.nesting);
        }
    }
    return deepest;
}

/// Return the connection's `max_expression_depth`.
/// @param context The connection's context; null for DuckDB's default.
/// @return It.
std::size_t depth_limit(duckdb::ClientContext *context) {
    if (context != nullptr) {
        duckdb::Value set;
        if (context->TryGetCurrentSetting(duckdb::Identifier("max_expression_depth"), set)) {
            return static_cast<std::size_t>(set.GetValue<std::uint64_t>());
        }
    }
    return default_depth();
}

/// Refuse a statement as deep as DuckDB's `max_expression_depth`, or deeper.
/// @param placed The step whose stage made it so.
/// @param depth The statement's depth.
/// @param limit The limit.
/// @throws core::StepError Naming the step, the limit and the fixes.
void refuse_past_limit(const Placed &placed, std::size_t depth, std::size_t limit) {
    if (depth < limit) {
        return;
    }
    throw core::StepError(
        std::format("{} (step {}) takes the chain past DuckDB's max_expression_depth, {} levels.",
                    placed.name, placed.position, limit),
        std::format("DuckDB binds the steps of a chain one within the other, and counts the "
                    "levels against max_expression_depth: with this step the statement is {} "
                    "levels deep.",
                    depth),
        std::format("run the chain on a connection with a larger limit, passed to "
                    "sq.set_config(connection=...) after SET max_expression_depth = {}, or "
                    "split the chain before step {} and apply its parts in turn.",
                    depth * 2, placed.position),
        placed.name, placed.position);
}

/// The levels DuckDB's expression binder counts before an expression's own:
/// it starts each select's count at 5 (`ExpressionBinder::InitializeStackCheck`)
/// and checks each node, the root at 1, against max_expression_depth
/// (`ExpressionBinder::StackCheck`), so a node `d` edges below its root is
/// refused when 5 + d + 1 reaches the limit.
constexpr std::size_t expression_levels_before = 6;

/// Return the expressions a select binds itself: its select list, WHERE,
/// GROUP BY, HAVING and QUALIFY. No stage sqlearn builds holds a modifier
/// (ORDER BY, LIMIT) or a join's condition (its joins cross, or join USING
/// columns): one a later stage adds is counted short, and DuckDB's refusal
/// of it at a lowered setting is the setting's (`refuse_failed`).
/// @param select The select.
/// @return Them, each a root.
std::vector<const duckdb::ParsedExpression *> expressions_of(const duckdb::SelectNode &select) {
    std::vector<const duckdb::ParsedExpression *> roots;
    for (const auto &item : select.select_list) {
        roots.push_back(item.get());
    }
    for (const auto &group : select.groups.group_expressions) {
        roots.push_back(group.get());
    }
    for (const auto *one : {select.where_clause.get(), select.having.get(), select.qualify.get()}) {
        if (one != nullptr) {
            roots.push_back(one);
        }
    }
    return roots;
}

/// The lambda parameters a part of an expression sees: those of the
/// lambdas around it, each scope pointing at the one outside it.
struct LambdaScope {
    /// The scope outside, `no_scope` for none.
    std::size_t outside;
    /// The parameters this lambda names.
    duckdb::identifier_set_t names;
};

/// No lambda around.
constexpr std::size_t no_scope = static_cast<std::size_t>(-1);

/// Return the levels DuckDB's expression binder adds below a column
/// reference: as many as its names when its first names a parameter of a
/// lambda around it (`e` one, `e.i` two: DuckDB binds the reference again as
/// the parameter's, then each field), none for any other.
/// @param ref The reference.
/// @param scopes Every scope.
/// @param scope The innermost around it.
/// @return The levels.
std::size_t parameter_levels(const duckdb::ColumnRefExpression &ref,
                             const std::vector<LambdaScope> &scopes, std::size_t scope) {
    const auto &names = ref.ColumnNames();
    for (std::size_t at = scope; at != no_scope; at = scopes.at(at).outside) {
        if (scopes.at(at).names.contains(names.front())) {
            return names.size();
        }
    }
    return 0;
}

/// Return the most levels an expression takes below its root, walked with
/// an explicit stack (ADR 0098): every edge to a child is one, window
/// partitions and orders among them; a lambda's body is bound with no
/// check of the lambda's own (`BindExpression(LambdaExpression &, ...)`),
/// one level below the function holding it, as the lambda; a reference to
/// a lambda's parameter adds a level a name (`parameter_levels`). Measured
/// against DuckDB's refusals of each shape.
/// @param root The expression.
/// @return The levels; 0 for a lone node.
std::size_t expression_depth(const duckdb::ParsedExpression &root) {
    struct Part {
        const duckdb::ParsedExpression *node;
        std::size_t depth;
        std::size_t scope;
    };
    std::size_t deepest = 0;
    std::vector<LambdaScope> scopes;
    std::vector<Part> stack{{.node = &root, .depth = 0, .scope = no_scope}};
    while (!stack.empty()) {
        const Part part = stack.back();
        stack.pop_back();
        deepest = std::max(deepest, part.depth);
        if (part.node->GetExpressionClass() == duckdb::ExpressionClass::COLUMN_REF) {
            deepest = std::max(deepest,
                               part.depth +
                                   parameter_levels(part.node->Cast<duckdb::ColumnRefExpression>(),
                                                    scopes, part.scope));
            continue;
        }
        if (part.node->GetExpressionClass() == duckdb::ExpressionClass::LAMBDA) {
            // DuckDB binds a lambda's body, never its parameters as
            // expressions.
            const auto &lambda = part.node->Cast<duckdb::LambdaExpression>();
            LambdaScope scope{.outside = part.scope, .names = {}};
            std::string json;
            for (const auto &parameter : lambda.ExtractColumnRefExpressions(json)) {
                scope.names.insert(
                    parameter.get().Cast<duckdb::ColumnRefExpression>().GetColumnName());
            }
            scopes.push_back(std::move(scope));
            stack.push_back(
                {.node = &lambda.Right(), .depth = part.depth, .scope = scopes.size() - 1});
            continue;
        }
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            *part.node, [&stack, part](const duckdb::ParsedExpression &child) {
                stack.push_back({.node = &child, .depth = part.depth + 1, .scope = part.scope});
            });
    }
    return deepest;
}

/// Return the levels the deepest expression a select binds itself takes.
/// @param node The query node; 0 for one that is no select.
/// @return The levels.
std::size_t select_levels(const duckdb::QueryNode &node) {
    std::size_t deepest = 0;
    if (node.type == duckdb::QueryNodeType::SELECT_NODE) {
        for (const auto *root : expressions_of(node.Cast<duckdb::SelectNode>())) {
            deepest = std::max(deepest, expression_depth(*root) + expression_levels_before);
        }
    }
    return deepest;
}

/// Return the levels the deepest expression of a stage takes in DuckDB's
/// expression binder, its selects inside FROM subqueries, joins and set
/// operations each counted from DuckDB's start, as it binds each in a
/// binder of its own. DuckDB's own count on every shape probed (every
/// max_expression_depth from 8 to 45 on chains of sorting and mode stages;
/// the sort's quantiles 20 levels, refused at 20 and learned at 21); a
/// refusal this count misses (a newer DuckDB's) is the setting's when the
/// statement binds at DuckDB's default (`refuse_failed`).
/// @param node The stage's query.
/// @return The levels.
std::size_t expression_levels(const duckdb::QueryNode &node) {
    std::size_t deepest = 0;
    std::vector<const duckdb::QueryNode *> nodes{&node};
    std::vector<const duckdb::TableRef *> refs;
    while (!nodes.empty() || !refs.empty()) {
        if (!nodes.empty()) {
            const duckdb::QueryNode *one = nodes.back();
            nodes.pop_back();
            deepest = std::max(deepest, select_levels(*one));
            if (const duckdb::TableRef *from = from_of(*one)) {
                refs.push_back(from);
            }
            std::ranges::copy(branches_of(*one), std::back_inserter(nodes));
            continue;
        }
        const duckdb::TableRef *ref = refs.back();
        refs.pop_back();
        if (ref->type == duckdb::TableReferenceType::SUBQUERY) {
            nodes.push_back(ref->Cast<duckdb::SubqueryRef>().subquery->node.get());
        } else if (ref->type == duckdb::TableReferenceType::JOIN) {
            const auto &join = ref->Cast<duckdb::JoinRef>();
            refs.push_back(join.left.get());
            refs.push_back(join.right.get());
        }
    }
    return deepest;
}

/// Refuse a stage holding an expression as deep as DuckDB's
/// `max_expression_depth`, or deeper, as its expression binder counts it.
/// @param placed The step whose stage holds it.
/// @param levels The levels its deepest expression takes.
/// @param limit The limit.
/// @throws core::StepError Naming the step, the limit and the fix.
void refuse_expression_past_limit(const Placed &placed, std::size_t levels, std::size_t limit) {
    if (levels < limit) {
        return;
    }
    throw core::StepError(
        std::format("{} (step {}) writes an expression deeper than DuckDB's max_expression_depth, "
                    "{} levels.",
                    placed.name, placed.position, limit),
        std::format("DuckDB counts the levels of each expression a stage holds against "
                    "max_expression_depth, from {} of its own: one of this step's takes {} "
                    "levels.",
                    expression_levels_before - 1, levels),
        std::format("run the chain on a connection with a larger limit, passed to "
                    "sq.set_config(connection=...) after SET max_expression_depth = {}.",
                    levels * 2),
        placed.name, placed.position);
}

/// Refuse a statement deeper than the calling thread's stack binds (ADR
/// 0065: no crash reaching the user).
/// @param placed The step whose stage made it so.
/// @param depth The statement's depth.
/// @param left The stack left to the calling thread, if known.
/// @throws core::StepError Naming the step, the stack and the fixes.
void refuse_past_stack(const Placed &placed, std::size_t depth, std::optional<std::size_t> left) {
    if (!left) {
        return;
    }
    const std::size_t fits = *left <= stack_reserve ? 0 : (*left - stack_reserve) / stack_per_level;
    if (depth <= fits) {
        return;
    }
    throw core::StepError(
        std::format("{} (step {}) takes the chain deeper than this thread's stack can bind: {} "
                    "levels, where about {} fit in the {} KiB left.",
                    placed.name, placed.position, depth, fits, *left / kib),
        std::format("DuckDB binds the steps of a chain one within the other, by recursion on the "
                    "calling thread, about {} KiB of stack a level, and a thread's stack "
                    "overflowing would end the process.",
                    stack_per_level / kib),
        std::format("run it on a thread with a larger stack (threading.stack_size(...) before the "
                    "thread starts; a program's main thread on Windows has 1 MiB), or split the "
                    "chain before step {} and apply its parts in turn.",
                    placed.position),
        placed.name, placed.position);
}

} // namespace

std::size_t levels_beyond_stages() {
    return levels_beyond;
}

void count_depths(const duckdb::CommonTableExpressionMap &ctes,
                  duckdb::identifier_map_t<std::size_t> &depths, std::size_t &counted) {
    // Each stage reads only stages added before it: counted in their order.
    for (auto at = ctes.map.begin() + static_cast<std::ptrdiff_t>(counted); at != ctes.map.end();
         ++at, ++counted) {
        // The input's own query is one level.
        const std::size_t deepest =
            counted == 0 ? 0 : deepest_read(*at->second->query_node, depths);
        depths[at->first] = deepest + (joins(*at->second->query_node) ? 2U : 1U);
    }
}

void Stages::refuse_deep(const Placed &placed, const std::string &stage) {
    const std::size_t first = counted_;
    count_depths(ctes_, depths_, counted_);
    const std::size_t depth = depths_.at(duckdb::Identifier(stage)) + levels_beyond;
    const std::size_t limit = depth_limit(context_);
    refuse_past_limit(placed, depth, limit);
    // The stages just added, each expression as DuckDB's expression binder
    // counts it; the input's own query (the first stage) DuckDB bound when
    // the input was read.
    std::size_t levels = 0;
    for (auto at = ctes_.map.begin() + static_cast<std::ptrdiff_t>(std::max<std::size_t>(first, 1));
         at < ctes_.map.end(); ++at) {
        levels = std::max(levels, expression_levels(*at->second->query_node));
    }
    refuse_expression_past_limit(placed, levels, limit);
    // Read once a chain: on Linux's main thread each read parses
    // /proc/self/maps.
    if (!stack_read_) {
        stack_left_ = memory::stack_left();
        stack_read_ = true;
    }
    refuse_past_stack(placed, depth, stack_left_);
}

duckdb::unique_ptr<duckdb::SelectStatement>
Stages::statement(duckdb::unique_ptr<duckdb::SelectNode> select) const {
    select->cte_map = ctes_.Copy();
    auto statement = duckdb::make_uniq<duckdb::SelectStatement>();
    statement->node = std::move(select);
    return statement;
}

void Stages::pass_on(const Placed &placed, const std::vector<std::string> &gone) {
    std::vector<std::string> names;
    std::vector<expr::Tree> items;
    for (std::size_t at = 0; at < frame_.names.size(); ++at) {
        if (std::ranges::find(gone, frame_.names.at(at)) == gone.end()) {
            names.push_back(frame_.names.at(at));
            items.push_back(reference(frame_, at));
        }
    }
    Frame next = frame_of(stage_name(placed.position, placed.name, false), std::move(names));
    for (std::size_t at = 0; at < items.size(); ++at) {
        items.at(at)->SetAlias(duckdb::Identifier(next.held.at(at)));
    }
    ctes_.map.insert(duckdb::Identifier(next.stage),
                     stage_of(select(std::move(items), stage_ref(frame_.stage)), false));
    refuse_deep(placed, next.stage);
    frame_ = std::move(next);
}

step::Schema Stages::bind(duckdb::Connection &con, const Frame &before, const step::Schema &schema,
                          std::size_t mark, const Placed &placed) const {
    // The statement, built again only for a refusal, which may bind it
    // again (`refuse_failed`).
    const auto build = [&] {
        // The data before, as typed NULLs and no row: binding the new stages
        // reads none of the stages before them.
        std::vector<expr::Tree> nulls;
        nulls.reserve(schema.size());
        for (std::size_t at = 0; at < schema.size(); ++at) {
            nulls.push_back(named(duckdb::make_uniq<duckdb::CastExpression>(
                                      schema.at(at).type, expr::constant(duckdb::Value())),
                                  before.held.at(at)));
        }
        if (nulls.empty()) {
            // A select holds at least one column; no stage reads this one.
            nulls.push_back(named(expr::constant(duckdb::Value()), "__sqlearn_none"));
        }
        duckdb::CommonTableExpressionMap map;
        map.map.insert(
            duckdb::Identifier(before.stage),
            stage_of(select(std::move(nulls), duckdb::make_uniq<duckdb::EmptyTableRef>()), false));
        for (std::size_t at = 0; const auto &[name, info] : ctes_.map) {
            if (at++ >= mark) {
                map.map.insert(name, info->Copy());
            }
        }
        std::vector<expr::Tree> star;
        star.push_back(duckdb::make_uniq<duckdb::StarExpression>());
        auto node = select(std::move(star), stage_ref(frame_.stage));
        node->cte_map = std::move(map);
        auto statement = duckdb::make_uniq<duckdb::SelectStatement>();
        statement->node = std::move(node);
        return statement;
    };
    // Bound, never prepared: a prepared statement is a query of DuckDB's,
    // which its log and its catalogue's transactions count.
    duckdb::StatementSignature bound;
    try {
        bound = con.context->BindStatement(build());
    } catch (const duckdb::InterruptException &) {
        throw;
    } catch (const std::bad_alloc &) {
        throw;
    } catch (const std::exception &refused) {
        const duckdb::ErrorData error(refused);
        if (error.Type() == duckdb::ExceptionType::INTERRUPT) {
            throw duckdb::InterruptException();
        }
        refuse_failed(placed, error, false, con.context.get(), build().get());
    }
    const auto &types = bound.types;
    step::Schema out;
    out.reserve(frame_.names.size());
    for (std::size_t column = 0; column < frame_.names.size(); ++column) {
        out.push_back({.name = frame_.names.at(column), .type = types.at(column)});
    }
    return out;
}

/// Return the first column a step reads that does not reach it.
/// @param placed The step.
/// @return The column, or none.
std::optional<std::string> missing_of(const Placed &placed) {
    for (const std::string &column : placed.columns) {
        if (std::ranges::find(placed.schema, column, &step::Field::name) == placed.schema.end()) {
            return column;
        }
    }
    return std::nullopt;
}

std::string value_slot(std::size_t slot) {
    return std::format("v{}", slot);
}

namespace {

/// Refuse the first name a step's `cols` writes that matches more than one
/// column by case alone.
/// @param step The step.
/// @param schema The columns reaching it.
/// @throws core::StepError Naming the name and the columns it matches.
void refuse_ambiguous(const step::Step &step, const select::Schema &schema) {
    const auto cols = step.cols();
    if (!cols) {
        return;
    }
    for (const auto &[name, matching] : cols->ambiguous(schema)) {
        std::string shown;
        for (const std::string &column : matching) {
            shown += (shown.empty() ? "'" : ", '") + column + "'";
        }
        throw core::StepError(
            std::format("{} reads the column '{}', which matches more than one column by case: "
                        "{}.",
                        step.name(), name, shown),
            "DuckDB finds a column whatever the case, and cannot tell which of these is meant.",
            "write the name exactly, as one of them.", step.name(), 0);
    }
}

} // namespace

std::vector<std::string> inputs_in(const step::Step &step, const step::Schema &schema,
                                   bool unmatched) {
    std::vector<std::string> columns;
    for (const std::string &column : step.inputs(schema)) {
        // As DuckDB finds a column: whatever the case it is asked in, under
        // the data's own spelling.
        const duckdb::Identifier asked(column);
        const auto found = std::ranges::find_if(
            schema, [&](const step::Field &field) { return asked == field.name; });
        const bool exact = std::ranges::find(schema, column, &step::Field::name) != schema.end();
        columns.push_back(!exact && found != schema.end() ? found->name : column);
    }
    if (unmatched) {
        if (const auto cols = step.cols()) {
            const auto typed = step::selectable(schema);
            refuse_ambiguous(step, typed);
            const auto names = cols->unmatched(typed);
            columns.insert(columns.end(), names.begin(), names.end());
        }
    }
    return columns;
}

bool has_values(const ToLearn &learning) {
    return std::ranges::any_of(learning,
                               [](const step::Learns &learns) { return !learns.empty(); });
}

void refuse_settings(const Placed &placed) {
    if (placed.step->declares_both_kinds()) {
        step::refuse_both_kinds(placed.name, placed.position);
    }
    as_step(placed, [&] {
        step::refuse_suffix_without_keep(placed.name, placed.step->keep(), placed.step->suffix());
        placed.step->refuse_own_settings(placed.name);
    });
}

/// Refuse a column a step reads that does not reach it.
void refuse_missing(const Placed &placed) {
    const auto column = missing_of(placed);
    if (!column) {
        return;
    }
    std::string known;
    for (const step::Field &field : placed.schema) {
        known += known.empty() ? field.name : ", " + field.name;
    }
    throw core::StepError(
        std::format("{} (step {}) reads the column '{}', which does not reach it.", placed.name,
                    placed.position, *column),
        std::format("the columns reaching it are: {}.", known.empty() ? "none" : known),
        "choose a column the data has, or check how it is spelt.", placed.name, placed.position);
}

} // namespace detail

namespace {

using detail::has_values;
using detail::LearnStage;
using detail::missing_of;
using detail::refuse_missing;
using detail::refuse_settings;
using detail::Slot;
using detail::Stages;
using detail::ToLearn;
using detail::value_slot;

/// Return a column's learned values as `to_apply` reads them while a chain
/// learns: each a reference to its slot in the step's learn stage.
/// @param stage The learn stage.
/// @param learns What the step learns for the column.
/// @param first The slot of its first value.
/// @return The references.
step::Learned learned_of(std::string_view stage, const step::Learns &learns, std::size_t first) {
    std::vector<std::pair<std::string, std::string>> references;
    references.reserve(learns.size());
    for (const step::Learn &learn : learns) {
        references.emplace_back(learn.name, detail::value_slot(first++));
    }
    return step::Learned::references(stage, references);
}

/// Add a step's data stage while a chain learns, its learned values read
/// from its learn stage.
/// @param referenced Where to keep its answers to the references, by
///     column (a user's step's, for its check), or none.
void apply_learning(Stages &stages, const Placed &placed, const ToLearn &learning,
                    const std::optional<LearnStage> &stage, Answers *referenced = nullptr) {
    const std::string learn_stage = stage_name(placed.position, placed.name, true);
    // Each column's first slot: the slots follow the columns it reads, in
    // the order it gave them (none for a step that learns nothing).
    std::vector<std::size_t> first_slot(placed.columns.size(), 0);
    std::size_t slot_count = 0;
    for (std::size_t column = 0; column < learning.size(); ++column) {
        first_slot.at(column) = slot_count;
        slot_count += learning.at(column).size();
    }
    const step::Learns none;
    stages.apply(
        placed,
        [&](std::size_t index) {
            return learned_of(learn_stage, stage ? learning.at(index) : none, first_slot.at(index));
        },
        stage ? std::optional<std::string>(learn_stage) : std::nullopt, referenced);
}

/// Call a step's `to_apply` on each column it reads with references into its
/// learn stage, building nothing: whether it builds from references.
/// @param placed The step.
/// @param learning What it learns, by column.
/// @param stage Its learn stage, if any.
/// @param referenced Where to keep its answers, by column, or none.
void try_apply(const Placed &placed, const ToLearn &learning,
               const std::optional<LearnStage> &stage, Answers *referenced) {
    const std::string learn_stage = stage_name(placed.position, placed.name, true);
    const step::Learns none;
    // Gathered here, then handed over once the loop is done.
    Answers made;
    std::size_t slot = 0;
    for (std::size_t column = 0; column < placed.columns.size(); ++column) {
        const step::Learns &learns = stage ? learning.at(column) : none;
        const auto field =
            std::ranges::find(placed.schema, placed.columns.at(column), &step::Field::name);
        SQ_EXPECTS(field != placed.schema.end());
        step::Applied applied =
            placed.step->to_apply(*field, learned_of(learn_stage, learns, slot));
        made.emplace_back(field->name, std::move(applied));
        slot += learns.size();
    }
    if (referenced != nullptr) {
        referenced->insert(referenced->end(), std::make_move_iterator(made.begin()),
                           std::make_move_iterator(made.end()));
    }
}

/// Drop the values a step keeps to itself (step::Learn::hidden) from what
/// it learned, each column's entry kept, empty or not.
/// @param values What it learned, by column, in its slots' order.
/// @param slots Its learn stage's slots.
/// @return The values shown.
step::Values drop_hidden(step::Values values, std::span<const Slot> slots) {
    // One slot a value, in order: each value read against its own slot, and
    // every slot read, so a value is never shown or dropped by another's.
    auto slot = slots.begin();
    for (step::ColumnValues &column : values) {
        std::vector<std::pair<std::string, duckdb::Value>> shown;
        for (auto &entry : column.values) {
            SQ_EXPECTS(slot != slots.end());
            SQ_EXPECTS(slot->column == column.column && slot->name == entry.first);
            if (!(slot++)->hidden) {
                shown.push_back(std::move(entry));
            }
        }
        column.values = std::move(shown);
    }
    SQ_EXPECTS(slot == slots.end());
    return values;
}

/// Return what a step learned, read from a learn statement's row, its
/// learn stage's rows first.
/// @param row The row.
/// @param at The row's column the stage's rows are in, moved past its
///     values.
/// @param placed The step.
/// @param slots Its learn stage's slots.
/// @return Its values, by column: every column it reads, in order, one that
///     learned nothing with no value.
/// @throws core::StepError When no rows reached it.
step::Values unpack(duckdb::DataChunk &row, std::size_t &at, const Placed &placed,
                    std::span<const Slot> slots) {
    if (row.GetValue(at++, 0).GetValue<std::int64_t>() == 0) {
        throw core::StepError(
            std::format("{} (step {}) learned from no rows.", placed.name, placed.position),
            "the data reaching it is empty, so there is nothing to learn.",
            "pass data with at least one row.", placed.name, placed.position);
    }
    // Every column the step reads has its entry, one that learned nothing
    // (an imputer's constant) too: `apply` reads the columns learned on
    // from them.
    step::Values values;
    values.reserve(placed.columns.size());
    auto slot = slots.begin();
    for (const std::string &column : placed.columns) {
        values.push_back({.column = column, .values = {}});
        for (; slot != slots.end() && slot->column == column; ++slot) {
            values.back().values.emplace_back(slot->name, row.GetValue(at++, 0));
        }
    }
    SQ_EXPECTS(slot == slots.end());
    return values;
}

/// Return a step placed at its position over the columns reaching it, the
/// columns it reads not chosen yet.
Placed placed_at(std::span<const step::Step *const> steps, std::size_t index, step::Schema schema) {
    const step::Step &step = *steps.subspan(index, 1).front();
    return {.step = &step,
            .position = static_cast<int>(index + 1),
            .name = step.name(),
            .columns = {},
            .schema = std::move(schema)};
}

/// What learning knows of one step of a chain between its runs.
struct Known {
    /// Whether it learned in an earlier run.
    bool learned = false;
    /// The run it learned in.
    int run = 0;
    /// Whether it was not applied in the run it learned in: a dynamic step,
    /// or one the data showed dynamic.
    bool dynamic = false;
    /// Whether its `to_apply` needs its values as values (`as_values`): a
    /// dynamic step, or an undeclared one whose `to_apply` failed on
    /// references to them though nothing in its run read it.
    bool as_values = false;
    /// Whether it learned past a step not applied, so the columns it reads
    /// are checked again once every step before it applies.
    bool check = false;
    /// The columns it read when it learned.
    std::vector<std::string> columns;
    /// What it learned, what it keeps to itself still in.
    step::Values values;
    /// Its learn stage's slots, if it had one.
    std::optional<std::vector<Slot>> slots;
};

/// A step learning in a run.
struct Learner {
    std::size_t index;
    Placed placed;
    std::optional<LearnStage> stage;
    bool dynamic;
    bool as_values;
    bool check;
    /// A user's step's answers to the references in this run, by column:
    /// what a later step of the run learned on, which its check compares
    /// with its one answer to the real values.
    Answers referenced;
};

/// One run as built: its statement, the steps learning in it, its passes,
/// and what its walk found of the steps that learned before.
struct Built {
    /// The statement; null when no step learning in it has a learn stage.
    duckdb::unique_ptr<duckdb::SelectStatement> statement;
    std::vector<Learner> learners;
    /// The steps learned before whose columns were checked, every step
    /// before them applied.
    std::vector<std::size_t> checked;
    /// The first step learned before that reads other columns now that
    /// every step before it applies: its values are wrong for the chain.
    std::optional<std::size_t> mismatch;
};

/// The walk of one run through a chain: the stages built, the columns
/// reaching the next step, and what the steps not applied in the run change.
class Walk {
public:
    Walk(duckdb::Connection &con, const Input &input, std::span<const step::Step *const> steps,
         const Runs &plan, const std::vector<Known> &known, int run, bool safe,
         const std::vector<bool> &found, std::vector<Answers> &answers, Inspections &memory)
        : con_(&con), steps_(steps), plan_(&plan), known_(&known), found_(&found),
          answers_(&answers), run_(run), safe_(safe), stages_(input, con.context.get()),
          schema_(input.schema), select_(duckdb::make_uniq<duckdb::SelectNode>()) {
        // A user's dynamic step first answering its real values here is
        // asked its stand-ins twice first (#126).
        stages_.ask_dynamic(&memory);
    }

    /// Build the run.
    /// @return It, built.
    Built build() &&;

    /// Build the run cut short after one step, for a diagnosis: the
    /// statements that read whole what that step adds to it, its learn stage
    /// and its data stage, each as the run builds it.
    /// @param last The step's index.
    /// @return The statements, none when the step adds nothing to the run
    ///     or is past its end, and the columns reaching the step.
    Probe probes(std::size_t last) &&;

private:
    /// Return the step at an index.
    [[nodiscard]] const step::Step &step_at(std::size_t index) const {
        return *steps_.subspan(index, 1).front();
    }

    /// Return where a step's answers to its real values are kept: a user's
    /// step's entry, none for a built-in step.
    [[nodiscard]] Answers *kept(std::size_t index) const {
        return step_at(index).built_in() ? nullptr : &answers_->at(index);
    }

    /// Return whether the planner made a step dynamic, or learning found it
    /// dynamic on its real values (`found_dynamic`).
    [[nodiscard]] bool planned_dynamic(std::size_t index) const {
        return plan_->steps.at(index).kind == step::Kind::dynamic || found_->at(index);
    }

    /// Return whether a step may learn in this run: it has not learned, it
    /// learns, and the planner put it here or earlier (any run once the
    /// plan was found unsafe).
    [[nodiscard]] bool may_learn(std::size_t index) const;

    /// Return where the walk ends: after the last step that may learn, or
    /// the whole chain when none may and a step learned before waits for
    /// its check; nowhere when neither.
    [[nodiscard]] std::size_t end() const;

    /// Build one step's stages, and bind what it gives when a later step of
    /// the run reads it.
    void visit(std::size_t index, bool read_after);

    /// Build one step's stages.
    /// @return Whether it was applied.
    bool place(Placed &placed, std::size_t index, bool read_after);

    /// Apply a step learned before, its values written in; check the columns
    /// it reads when every step before it applies.
    /// @return Whether it was applied.
    bool apply_known(Placed &placed, std::size_t index);

    /// Learn a step in this run, unless what reaches it is not yet what will.
    /// @return Whether it was applied.
    bool learn_or_wait(Placed &placed, std::size_t index, bool read_after);

    /// Learn a step in this run, applying it when it is static and a later
    /// step of the run reads its output.
    /// @return Whether it was applied.
    bool learn(Placed &placed, std::size_t index, bool read_after);

    /// Apply a step that learns nothing over what reaches it.
    /// @return Whether it was applied.
    bool apply_fresh(Placed &placed, std::size_t index);

    /// Account for a step not applied in this run: the columns it would
    /// change are not to be learned from, and those it takes away no later
    /// step sees.
    void unapplied(Placed &placed, bool dynamic);

    /// Read a learn stage in the run's statement: its rows, then its values.
    void select(const Placed &placed, const LearnStage &stage);

    duckdb::Connection *con_;
    std::span<const step::Step *const> steps_;
    const Runs *plan_;
    const std::vector<Known> *known_;
    const std::vector<bool> *found_;
    /// Each user's step's answers to its real values, made once and used
    /// in every run (`Answers`).
    std::vector<Answers> *answers_;
    int run_;
    bool safe_;
    Stages stages_;
    step::Schema schema_;
    /// Every step so far applied in this run: the columns reaching the next
    /// are those reaching it once the chain applies whole.
    bool applied_all_ = true;
    /// A step not applied whose columns are not known: no later step learns.
    bool blocked_ = false;
    /// The columns a step not applied changes once it applies.
    std::unordered_set<std::string> touched_;
    /// The run's select, of each learn stage's row, and those stages.
    duckdb::unique_ptr<duckdb::SelectNode> select_;
    std::vector<duckdb::unique_ptr<duckdb::TableRef>> learn_stages_;
    Built built_;
};

bool Walk::may_learn(std::size_t index) const {
    return !known_->at(index).learned && step_at(index).learns() &&
           (safe_ || plan_->steps.at(index).learn_run <= run_);
}

std::size_t Walk::end() const {
    std::optional<std::size_t> last;
    bool checks = false;
    for (std::size_t index = 0; index < steps_.size(); ++index) {
        if (may_learn(index)) {
            last = index;
        }
        checks = checks || (known_->at(index).learned && known_->at(index).check);
    }
    if (last) {
        return *last + 1;
    }
    return checks ? steps_.size() : 0;
}

bool Walk::apply_known(Placed &placed, std::size_t index) {
    const Known &known = known_->at(index);
    if (applied_all_ && known.check) {
        const auto now =
            detail::as_step(placed, [&] { return detail::inputs_in(*placed.step, schema_, true); });
        if (now != known.columns) {
            built_.mismatch = index;
            return false;
        }
        built_.checked.push_back(index);
    }
    placed.columns = known.columns;
    if (missing_of(placed)) {
        if (applied_all_) {
            refuse_missing(placed);
        }
        // A column it learned on is missing here: what it changes once it
        // applies is not known in this run.
        applied_all_ = false;
        blocked_ = true;
        return false;
    }
    const step::Values shown = known.slots ? drop_hidden(known.values, *known.slots) : known.values;
    stages_.apply(
        placed,
        [&](std::size_t column) {
            return detail::constants_of(shown, placed.columns.at(column), known.as_values);
        },
        std::nullopt, kept(index));
    return true;
}

bool Walk::learn_or_wait(Placed &placed, std::size_t index, bool read_after) {
    placed.columns =
        detail::as_step(placed, [&] { return detail::inputs_in(*placed.step, schema_, true); });
    if (applied_all_) {
        refuse_missing(placed);
    }
    const bool waits = missing_of(placed) || (safe_ && !applied_all_) ||
                       std::ranges::any_of(placed.columns, [&](const std::string &column) {
                           return touched_.contains(column);
                       });
    if (waits) {
        unapplied(placed, planned_dynamic(index));
        return false;
    }
    return learn(placed, index, read_after);
}

bool Walk::learn(Placed &placed, std::size_t index, bool read_after) {
    const step::Step &step = *placed.step;
    const ToLearn learning = detail::learning_of(placed);
    auto stage = stages_.learn(placed, learning);
    if (stage) {
        select(placed, *stage);
    }
    bool dynamic = planned_dynamic(index);
    bool applied = !dynamic;
    Answers referenced;
    Answers *const keep = step.built_in() ? nullptr : &referenced;
    if (!dynamic && read_after) {
        if (step.declared() == step::Kind::stable) {
            apply_learning(stages_, placed, learning, stage, keep);
        } else {
            // Inspected static on the planner's columns: on the real ones its
            // to_apply may need what it learns, so it is dynamic here.
            applied = detail::unless_refused([&] {
                          apply_learning(stages_, placed, learning, stage, keep);
                          return true;
                      }).has_value();
            dynamic = !applied;
        }
    }
    // A step nothing in the run reads was not applied in it: whether its
    // to_apply needs its values on these columns is asked now, without a
    // stage, so `apply` gives them as values (Learning::kinds); its runs do
    // not change.
    bool as_values = dynamic;
    if (!as_values && !read_after && !step.declared()) {
        as_values = !detail::unless_refused([&] {
                         try_apply(placed, learning, stage, keep);
                         return true;
                     }).has_value();
    }
    // A static step last in the run is applied as far as the run goes:
    // nothing in it reads its output.
    built_.learners.push_back({.index = index,
                               .placed = placed,
                               .stage = std::move(stage),
                               .dynamic = dynamic,
                               .as_values = as_values,
                               .check = !applied_all_,
                               .referenced = std::move(referenced)});
    if (!applied) {
        unapplied(placed, dynamic);
    }
    return applied;
}

bool Walk::apply_fresh(Placed &placed, std::size_t index) {
    const auto nothing = [](std::size_t) { return step::Learned::constants({}); };
    if (applied_all_) {
        placed.columns =
            detail::as_step(placed, [&] { return detail::inputs_in(*placed.step, schema_, true); });
        refuse_missing(placed);
        stages_.apply(placed, nothing, std::nullopt, kept(index));
        return true;
    }
    // Past a step not applied, what reaches it is not what will: a failure
    // here is the data's of this run, and the step waits.
    auto columns =
        detail::unless_refused([&] { return detail::inputs_in(*placed.step, schema_, true); });
    if (!columns) {
        return false;
    }
    placed.columns = std::move(*columns);
    if (missing_of(placed)) {
        return false;
    }
    return detail::unless_refused([&] {
               stages_.apply(placed, nothing, std::nullopt, kept(index));
               return true;
           })
        .has_value();
}

void Walk::unapplied(Placed &placed, bool dynamic) {
    applied_all_ = false;
    if (placed.columns.empty()) {
        auto columns =
            detail::unless_refused([&] { return detail::inputs_in(*placed.step, schema_); });
        if (!columns) {
            blocked_ = true;
            return;
        }
        placed.columns = std::move(*columns);
    }
    const step::Step &step = *placed.step;
    if (step.keep()) {
        // Its inputs pass on as they are; its outputs are new columns.
        return;
    }
    const auto index = static_cast<std::size_t>(placed.position - 1);
    if (dynamic && !step.keeps_inputs() && planned_dynamic(index)) {
        // A dynamic step takes its inputs away once it applies: no later
        // step of the run may see them.
        stages_.pass_on(placed, placed.columns);
        std::erase_if(schema_, [&](const step::Field &field) {
            return std::ranges::find(placed.columns, field.name) != placed.columns.end();
        });
        return;
    }
    // A step the data showed dynamic is not known to take its inputs away:
    // they stay, and no later step of the run learns from them.
    touched_.insert(placed.columns.begin(), placed.columns.end());
}

void Walk::select(const Placed &placed, const LearnStage &stage) {
    const std::string name = stage_name(placed.position, placed.name, true);
    learn_stages_.push_back(detail::stage_ref(name));
    select_->select_list.push_back(duckdb::make_uniq<duckdb::ColumnRefExpression>(
        duckdb::Identifier(detail::rows_slot), duckdb::Identifier(name)));
    for (std::size_t slot = 0; slot < stage.slots.size(); ++slot) {
        select_->select_list.push_back(duckdb::make_uniq<duckdb::ColumnRefExpression>(
            duckdb::Identifier(value_slot(slot)), duckdb::Identifier(name)));
    }
}

bool Walk::place(Placed &placed, std::size_t index, bool read_after) {
    if (known_->at(index).learned) {
        return apply_known(placed, index);
    }
    if (may_learn(index) && !blocked_) {
        return learn_or_wait(placed, index, read_after);
    }
    if (!placed.step->learns()) {
        if (apply_fresh(placed, index)) {
            return true;
        }
        placed.columns.clear();
        unapplied(placed, false);
        return false;
    }
    // It learns in a later run.
    unapplied(placed, planned_dynamic(index));
    return false;
}

void Walk::visit(std::size_t index, bool read_after) {
    Placed placed = placed_at(steps_, index, schema_);
    const detail::Frame before = stages_.frame();
    const std::size_t mark = stages_.mark();
    if (place(placed, index, read_after) && read_after && stages_.mark() > mark) {
        schema_ = stages_.bind(*con_, before, placed.schema, mark, placed);
        // A dynamic step applies only in a run after it learned, and here
        // its columns are first known: what the planner trusted of it is
        // checked against them before any later step of the run learns on
        // them (a step learned earlier on a guess is checked after it).
        // A step found dynamic only when it learned (`found_dynamic`) is not
        // checked: it was planned static, so the planner trusted none of a
        // dynamic step's declarations for it, and after its relearn every
        // later step learns on its real columns, bound here.
        if (plan_->steps.at(index).kind == step::Kind::dynamic && known_->at(index).learned) {
            refuse_untrue(placed, schema_, stages_.frame().from);
        }
    }
}

Built Walk::build() && {
    const std::size_t stop = end();
    for (std::size_t index = 0; index < stop && !built_.mismatch; ++index) {
        visit(index, index + 1 < stop);
    }
    if (!built_.mismatch && !learn_stages_.empty()) {
        select_->from_table = detail::cross(std::move(learn_stages_));
        built_.statement = stages_.statement(std::move(select_));
    }
    return std::move(built_);
}

Probe Walk::probes(std::size_t last) && {
    Probe probe;
    const std::size_t stop = end();
    if (last >= stop) {
        return probe;
    }
    // Each step visited as the run visits it, so the stages are those of
    // the statement that failed, up to this step.
    for (std::size_t index = 0; index <= last && !built_.mismatch; ++index) {
        if (index == last) {
            probe.schema = schema_;
        }
        visit(index, index + 1 < stop);
    }
    if (built_.mismatch) {
        probe.statements.clear();
        return probe;
    }
    const step::Step &step = step_at(last);
    const int position = static_cast<int>(last + 1);
    if (!built_.learners.empty() && built_.learners.back().index == last &&
        built_.learners.back().stage) {
        std::vector<expr::Tree> star;
        star.push_back(duckdb::make_uniq<duckdb::StarExpression>());
        probe.statements.push_back(stages_.statement(detail::select(
            std::move(star), detail::stage_ref(stage_name(position, step.name(), true)))));
    }
    const detail::Frame &frame = stages_.frame();
    if (frame.stage == stage_name(position, step.name(), false)) {
        std::vector<expr::Tree> items;
        items.reserve(frame.held.size());
        for (const std::string &held : frame.held) {
            items.push_back(detail::col(frame.stage, held));
        }
        probe.statements.push_back(every_value(
            stages_.statement(detail::select(std::move(items), detail::stage_ref(frame.stage)))));
    }
    return probe;
}

/// Refuse every step's settings, then plan the chain.
Runs planned(duckdb::Connection &con, const Input &input, std::span<const step::Step *const> steps,
             Inspections &memory) {
    for (std::size_t index = 0; index < steps.size(); ++index) {
        refuse_settings(placed_at(steps, index, {}));
    }
    return plan_runs(input.schema, steps, memory, *con.context);
}

/// Run a learn statement as a tree and return its one row.
/// @param con The connection.
/// @param statement The statement.
/// @return Its row.
/// @throws duckdb::InterruptException When the connection was interrupted.
/// @throws Refused When DuckDB refuses or fails it: the diagnosis looks for
///     the step (`learn_chain`).
/// @throws OutOfMemory When DuckDB ran out of memory, with no step yet:
///     `take` names those learning in the run.
/// @throws core::UserError When DuckDB failed for a reason no step's SQL
///     causes (`diagnosable`).
duckdb::unique_ptr<duckdb::DataChunk>
run_statement(duckdb::Connection &con, duckdb::unique_ptr<duckdb::SelectStatement> statement) {
    // A Ctrl-C between two statements: DuckDB forgets an interrupt when a
    // statement begins, so it is asked here.
    if (interrupt_requested()) {
        throw duckdb::InterruptException();
    }
    const auto result = con.Query(std::move(statement));
    if (result->HasError()) {
        const duckdb::ErrorData &error = result->GetErrorObject();
        if (error.Type() == duckdb::ExceptionType::INTERRUPT) {
            throw duckdb::InterruptException();
        }
        // The task that found the error interrupted the others; a query run
        // from text clears that flag, one run as a tree does not
        // (ClientContext::Query), so it is cleared here, or the next lookup
        // would read it as the user's interrupt.
        con.context->ClearInterrupt();
        if (error.Type() == duckdb::ExceptionType::OUT_OF_MEMORY) {
            throw OutOfMemory({}, false, false, query::first_line(error));
        }
        if (!diagnosable(error)) {
            throw core::UserError(
                "DuckDB refused the query that learns the steps.", result->GetError(),
                "check the step its stage names (sNN_ or lNN_, NN its position).");
        }
        throw Refused("DuckDB refused the query that learns the steps.", error,
                      "check the step its stage names (sNN_ or lNN_, NN its position).");
    }
    const auto rows = result->RowCount();
    if (rows != 1) {
        throw core::Error(std::format("the learn statement returned {} rows, not one", rows),
                          "the learn stages are one row each, cross-joined",
                          "report this bug with the steps that were learned");
    }
    return result->Fetch();
}

/// Return whether a chain has a step still to learn, or one learned past an
/// unapplied step still to check.
bool waiting(std::span<const step::Step *const> steps, const std::vector<Known> &known) {
    for (std::size_t index = 0; const step::Step *step : steps) {
        const Known &one = known.at(index++);
        if ((!one.learned && step->learns()) || (one.learned && one.check)) {
            return true;
        }
    }
    return false;
}

/// Return running out of memory in a run, its steps named: every step
/// reading the data in it, as DuckDB's error names no stage, and whether one
/// of them sorts, by its pass's reason (`quantiles_sort`), never DuckDB's
/// text.
/// @param built The run.
/// @param failed What `run_statement` threw.
/// @return It, with the run's steps.
OutOfMemory in_run(const Built &built, const OutOfMemory &failed) {
    std::vector<std::size_t> learning;
    bool sorts = false;
    const auto sorting = [](const detail::Read &read) { return read.reason == quantiles_sort; };
    for (const Learner &learner : built.learners) {
        if (learner.stage) {
            learning.push_back(learner.index);
            sorts = sorts || std::ranges::any_of(learner.stage->passes, sorting);
        }
    }
    return {std::move(learning), sorts, false, failed.duckdb()};
}

/// Run a run's statement and keep what each step learning in it learned.
/// @param con The connection.
/// @param built The run.
/// @param run Its number.
/// @param known What learning knows, each learner's entry set.
/// @return The run's passes.
std::vector<Pass> take(duckdb::Connection &con, Built &built, int run, std::vector<Known> &known) {
    std::vector<Pass> passes;
    duckdb::unique_ptr<duckdb::DataChunk> row;
    if (built.statement) {
        try {
            row = run_statement(con, std::move(built.statement));
        } catch (const OutOfMemory &failed) {
            throw in_run(built, failed);
        }
    }
    std::size_t at = 0;
    for (Learner &learner : built.learners) {
        Known &one = known.at(learner.index);
        one = {.learned = true,
               .run = run,
               .dynamic = learner.dynamic,
               .as_values = learner.as_values,
               .check = learner.check,
               .columns = learner.placed.columns,
               .values = {},
               .slots = std::nullopt};
        if (!learner.stage) {
            // Nothing learned on any column (`to_learn` gave none): each
            // column it reads still keeps its entry, empty, as `unpack`
            // gives one, so `apply` reads the columns it learned on (#126).
            for (const std::string &column : learner.placed.columns) {
                one.values.push_back({.column = column, .values = {}});
            }
            continue;
        }
        one.values = unpack(*row, at, learner.placed, learner.stage->slots);
        one.slots = std::move(learner.stage->slots);
        for (detail::Read &read : learner.stage->passes) {
            passes.push_back({.run = run,
                              .position = learner.placed.position,
                              .step = learner.placed.name,
                              .stage = std::move(read.stage),
                              .reason = std::move(read.reason)});
        }
    }
    return passes;
}

/// Return the slots a column's values hold in a step's learn stage, in
/// order.
/// @param one What the step learned, its slots moved in (`take`).
/// @param column The column.
/// @return The slots' names.
std::vector<std::string> held_by(const Known &one, const std::string &column) {
    std::vector<std::string> held;
    if (one.slots) {
        for (std::size_t at = 0; const detail::Slot &slot : *one.slots) {
            if (slot.column == column) {
                held.push_back(value_slot(at));
            }
            ++at;
        }
    }
    return held;
}

/// Compare a step's answer on one column, as its run made it with
/// references (asked again when it made none), with its one answer to the
/// column's real values (`detail::compare_sets`).
/// @param learner The step, as it learned in the run.
/// @param one What it learned.
/// @param column The column's values, some learned.
/// @param ran The run's answer for the column, or null.
/// @return The comparison, the answer to the real values in it.
detail::Comparison compared_on(const Learner &learner, const Known &one,
                               const step::ColumnValues &column, const step::Applied *ran) {
    const auto field = std::ranges::find(learner.placed.schema, column.column, &step::Field::name);
    SQ_EXPECTS(field != learner.placed.schema.end());
    std::vector<std::pair<std::string, std::string>> slots;
    detail::StandIns constants;
    for (const auto &[name, value] : column.values) {
        slots.emplace_back(name, value_slot(slots.size()));
        constants.emplace_back(value);
    }
    std::optional<step::Applied> given;
    if (ran != nullptr) {
        given = detail::as_inspected(*ran,
                                     stage_name(learner.placed.position, learner.placed.name, true),
                                     held_by(one, column.column));
    }
    return detail::compare_sets(*learner.placed.step, *field, slots, constants, false,
                                learner.placed.step->declared().has_value(),
                                given ? &*given : nullptr);
}

/// Check a step on one column (`dynamic_on_values`), keeping its answer to
/// the real values when it is the same.
/// @param learner The step, as it learned in the run.
/// @param one What it learned.
/// @param column The column's values.
/// @param kept Where its answers to the real values are kept, by column.
/// @return The comparison; `same` for a column nothing was learned on.
detail::Compared checked_on(const Learner &learner, const Known &one,
                            const step::ColumnValues &column, Answers &kept) {
    // The run's answer to the references for this column, if it made one.
    const auto ran = std::ranges::find(learner.referenced, column.column,
                                       &std::pair<std::string, step::Applied>::first);
    const step::Applied *made = ran != learner.referenced.end() ? &ran->second : nullptr;
    if (column.values.empty() && made != nullptr) {
        // Nothing learned on it: the answer the run made is the answer to the
        // real values.
        kept.emplace_back(column.column, step::copied(*made));
        return detail::Compared::same;
    }
    auto compared = compared_on(learner, one, column, made);
    if (compared.is == detail::Compared::same && compared.answer) {
        kept.emplace_back(column.column, std::move(*compared.answer));
    }
    if (compared.is == detail::Compared::different && learner.placed.step->declared()) {
        step::refuse_declared_static(learner.placed.name, learner.placed.position,
                                     step::NeedsLearned(compared.changed, false));
    }
    if (compared.is == detail::Compared::failed && learner.placed.step->declared() &&
        compared.failure) {
        // A declared step's check call raised: its own error, now, naming
        // it; never asked again by the freeze (#126).
        detail::as_step(learner.placed, [&] { std::rethrow_exception(compared.failure); });
    }
    return compared.is;
}

/// Return whether a step learned as static gives, with its real values, the
/// answer it gave with references on every column it read (#126 G5, G7):
/// the check the inspection, on one column with stand-ins, can only guess.
/// A user's step declared static that differs is refused.
/// The answer compared with the real values' is the very one the run applied
/// to its references, when it did, so what a later step learned on is what
/// is checked; the one answer to the real values, the same, is kept for every
/// later use (`Answers`), never asked again (#126).
/// @param learner The step, as it learned in the run.
/// @param one What it learned.
/// @param kept Where its answers to the real values are kept, by column.
/// @return Whether it is dynamic on its real values: a different answer,
///     or a failure with them that references did not show.
/// @throws core::StepError For a user's step declared static whose answer
///     differs, naming the step and the value.
bool dynamic_on_values(const Learner &learner, const Known &one, Answers &kept) {
    const step::Step &step = *learner.placed.step;
    const auto declared = step.declared();
    if (learner.dynamic || learner.as_values || step.built_in() ||
        declared == step::Kind::dynamic) {
        return false;
    }
    for (const step::ColumnValues &column : one.values) {
        // A declared step's failure is the apply's to raise, with its own
        // words; an undeclared one's makes it dynamic.
        if (checked_on(learner, one, column, kept) != detail::Compared::same && !declared) {
            return true;
        }
    }
    return false;
}

/// Return the first step learned in a run as static that its real values
/// show dynamic (`dynamic_on_values`).
/// @param built The run.
/// @param known What learning knows, the run's learners' values read.
/// @return Its index, or nothing.
/// @throws core::StepError For a user's step declared static that differs.
/// @param answers Each step's answers to its real values, those checked kept.
std::optional<std::size_t> found_dynamic(const Built &built, const std::vector<Known> &known,
                                         std::vector<Answers> &answers) {
    for (const Learner &learner : built.learners) {
        if (dynamic_on_values(learner, known.at(learner.index), answers.at(learner.index))) {
            return learner.index;
        }
    }
    return std::nullopt;
}

/// Return the input's columns a chain's steps read by name, so a rerun of
/// the input reads those alone: a column passed through unread is never
/// read by a learn statement (DuckDB reads only what a stage uses).
/// @param input The input.
/// @param steps The steps.
/// @return The columns, in the input's order; every column when a step's
///     columns cannot be asked of it over the input.
std::optional<std::vector<std::string>> read_columns(const Input &input,
                                                     std::span<const step::Step *const> steps) {
    std::unordered_set<std::string> read;
    for (const step::Step *step : steps) {
        const auto columns =
            detail::unless_refused([&] { return detail::inputs_in(*step, input.schema); });
        if (!columns) {
            return std::nullopt;
        }
        read.insert(columns->begin(), columns->end());
    }
    std::vector<std::string> out;
    for (const step::Field &field : input.schema) {
        if (read.contains(field.name)) {
            out.push_back(field.name);
        }
    }
    return out;
}

/// A run whose statement DuckDB failed, as `learn_chain` built it.
struct FailedRun {
    duckdb::Connection *con;
    const Input *input;
    std::span<const step::Step *const> steps;
    const Runs *plan;
    const std::vector<Known> *known;
    int run;
    bool safe;
    const std::vector<bool> *found;
    std::vector<Answers> *answers;
    Inspections *memory;
};

/// Diagnose a run whose statement DuckDB failed, only now, after the
/// failure: the input read alone (`input_reads`), then the run rebuilt one
/// step longer at a time until a step's own stages fail.
/// @param failed The run.
/// @throws core::UserError When the input itself cannot be read.
/// @throws core::StepError Naming the step whose stages fail.
/// @throws core::Error For a built-in step failing for no reason of the
///     data's (sqlearn's bug).
void diagnose_run(const FailedRun &failed) {
    if (!input_reads(*failed.con, *failed.input, read_columns(*failed.input, failed.steps))) {
        return; // abandoned
    }
    const auto failure = first_failing(*failed.con, failed.steps.size(), [&](std::size_t last) {
        return Walk(*failed.con, *failed.input, failed.steps, *failed.plan, *failed.known,
                    failed.run, failed.safe, *failed.found, *failed.answers, *failed.memory)
            .probes(last);
    });
    if (failure) {
        refuse_failed(placed_at(failed.steps, failure->index, failure->schema), failure->error,
                      failure->running, failed.con->context.get(), failure->statement.get());
    }
}

/// Check every step that learns against what it learned, in the chain's
/// order, so the first step whose data is refused is named with its own
/// fault (a later step sees only what an earlier one made of it); then tell
/// each, the last step first, so a later step's refusal in `after_learn`
/// leaves no earlier step told. Every step's values were read before, and
/// no step is told before every check passed.
void tell(std::span<const step::Step *const> steps, const std::vector<Known> &known) {
    for (std::size_t index = 0; index < steps.size(); ++index) {
        const Placed placed = placed_at(steps, index, {});
        if (placed.step->learns()) {
            detail::as_step(placed, [&] { placed.step->check_learned(known.at(index).values); });
        }
    }
    for (std::size_t index = steps.size(); index-- > 0;) {
        const Placed placed = placed_at(steps, index, {});
        if (placed.step->learns()) {
            detail::as_step(placed, [&] { placed.step->after_learn(known.at(index).values); });
        }
    }
}

/// Return the runs with each step's kind as it learned: dynamic when
/// planned so, or found so on its values (`found_dynamic`).
/// @param plan The runs planned.
/// @param known What learning knows.
/// @return The runs.
Runs as_learned(Runs plan, const std::vector<Known> &known) {
    for (std::size_t index = 0; index < known.size(); ++index) {
        if (known.at(index).learned && known.at(index).dynamic) {
            plan.steps.at(index).kind = step::Kind::dynamic;
        }
    }
    return plan;
}

/// Return what a chain learned: the runs as they ran, the passes, and each
/// step's values, what it keeps to itself dropped once it was told.
Learning finish(const Runs &plan, std::vector<Known> known, std::vector<Pass> passes) {
    Learning out{
        .runs = plan, .passes = std::move(passes), .values = {}, .kinds = {}, .answers = {}};
    out.values.reserve(known.size());
    out.kinds.reserve(known.size());
    for (std::size_t index = 0; Known &one : known) {
        StepRuns &ran = out.runs.steps.at(index++);
        if (one.learned) {
            ran.learn_run = one.run;
            ran.apply_run = one.run + (one.dynamic ? 1 : 0);
            out.runs.feed_run = std::max(out.runs.feed_run, ran.apply_run);
        }
        out.kinds.push_back(one.learned ? std::optional<step::Kind>(one.dynamic || one.as_values
                                                                        ? step::Kind::dynamic
                                                                        : step::Kind::stable)
                                        : std::nullopt);
        out.values.push_back(one.slots ? drop_hidden(std::move(one.values), *one.slots)
                                       : std::move(one.values));
    }
    out.runs.count = out.runs.feed_run + 1;
    return out;
}

} // namespace

std::string stage_name(int position, std::string_view name, bool learn) {
    return std::format("{}{:02d}_{}", learn ? 'l' : 's', position, name);
}

expr::Tree render(const duckdb::ParsedExpression &aggregate) {
    return aggregate.Copy();
}

duckdb::unique_ptr<duckdb::SelectStatement>
learn_statement(duckdb::Connection &con, const Input &input,
                std::span<const step::Step *const> steps, Inspections &memory) {
    const Runs plan = planned(con, input, steps, memory);
    const std::vector<Known> known(steps.size());
    const std::vector<bool> found(steps.size(), false);
    std::vector<Answers> answers(steps.size());
    return Walk(con, input, steps, plan, known, 0, false, found, answers, memory).build().statement;
}

Learning learn_chain(duckdb::Connection &con, const Input &input,
                     std::span<const step::Step *const> steps, Inspections &memory) {
    const Runs plan = planned(con, input, steps, memory);
    std::vector<Known> known(steps.size());
    std::vector<Pass> passes;
    // The steps planned static that their real values showed dynamic.
    std::vector<bool> found(steps.size(), false);
    // Each user's step's answers to its real values, made once (#126).
    std::vector<Answers> answers(steps.size());
    const auto forget = [&](std::size_t first) {
        std::fill(known.begin() + static_cast<std::ptrdiff_t>(first), known.end(), Known{});
        for (std::size_t at = first; at < answers.size(); ++at) {
            answers.at(at).clear();
        }
    };
    bool safe = false;
    for (int run = 0; waiting(steps, known);) {
        Built built =
            Walk(con, input, steps, plan, known, run, safe, found, answers, memory).build();
        if (built.mismatch) {
            // A step learned past an unapplied one reads other columns once
            // the chain applies whole: it and every step after it learn
            // again, each once every step before it applies.
            forget(*built.mismatch);
            safe = true;
            continue;
        }
        for (const std::size_t index : built.checked) {
            known.at(index).check = false;
        }
        std::vector<Pass> ran;
        try {
            ran = take(con, built, run, known);
        } catch (const Refused &) {
            diagnose_run({.con = &con,
                          .input = &input,
                          .steps = steps,
                          .plan = &plan,
                          .known = &known,
                          .run = run,
                          .safe = safe,
                          .found = &found,
                          .answers = &answers,
                          .memory = &memory});
            throw; // abandoned or not reproduced: DuckDB's error as it was
        }
        if (const auto first = found_dynamic(built, known, answers)) {
            // Its output in this run was built from references, so it and
            // every step after it learn again, it as dynamic, in a run of
            // their own: the statement ran, so its reads stay in the passes
            // and the relearn costs a run.
            found.at(*first) = true;
            std::ranges::move(ran, std::back_inserter(passes));
            forget(*first);
            safe = true;
            ++run;
            continue;
        }
        std::ranges::move(ran, std::back_inserter(passes));
        ++run;
    }
    tell(steps, known);
    const Runs ran = as_learned(plan, known);
    Learning out = finish(ran, std::move(known), std::move(passes));
    out.answers = std::move(answers);
    return out;
}

std::size_t depth_of(const duckdb::SelectStatement &statement) {
    const auto &node = *statement.node;
    duckdb::identifier_map_t<std::size_t> depths;
    std::size_t counted = 0;
    detail::count_depths(node.cte_map, depths, counted);
    std::size_t deepest = 0;
    for (const auto &[name, depth] : depths) {
        deepest = std::max(deepest, depth);
    }
    // Counted as `refuse_deep` counts the deepest stage.
    return deepest + detail::levels_beyond_stages();
}

} // namespace sq::compose
