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
#include "compose/stages.hpp"

#include "core/expects.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/enums/cte_materialize.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/enums/joinref_type.hpp"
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
#include "duckdb/main/prepared_statement.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/expression/star_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/parsed_expression_iterator.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp"
#include "duckdb/parser/tableref/basetableref.hpp"
#include "duckdb/parser/tableref/joinref.hpp"
#include "duckdb/parser/tableref/subqueryref.hpp"

#include <algorithm>
#include <compare> // IWYU pragma: keep
#include <cstddef>
#include <cstdint>
#include <format>
#include <functional>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <ranges>
#include <span>
#include <string>
#include <unordered_map> // IWYU pragma: keep
#include <utility>
#include <vector>

namespace sq::compose {

namespace detail {

namespace {

/// The first stage, the input's query.
constexpr std::string_view source_stage = "source";

/// A learn stage's column holding the rows that reached it.
constexpr std::string_view rows_slot = "n";

/// Return the name of a learn stage's column holding one value.
/// @param slot The value's index in the stage.
/// @return `v0`, `v1`, ….
std::string value_slot(std::size_t slot) {
    return std::format("v{}", slot);
}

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
    return {.stage = std::move(stage), .names = std::move(names), .held = std::move(held)};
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

/// Return whether a step's learning holds any value, so it has a learn stage.
bool has_values(const Learning &learning) {
    return std::ranges::any_of(learning,
                               [](const step::Learns &learns) { return !learns.empty(); });
}

} // namespace

void point(expr::Tree &tree, const Frame &frame) {
    std::vector<expr::Tree *> stack{&tree};
    while (!stack.empty()) {
        expr::Tree *slot = stack.back();
        stack.pop_back();
        duckdb::ParsedExpression &node = **slot;
        if (node.GetExpressionClass() == duckdb::ExpressionClass::LAMBDA) {
            continue;
        }
        if (node.GetExpressionClass() == duckdb::ExpressionClass::COLUMN_REF) {
            const auto &ref = node.Cast<duckdb::ColumnRefExpression>();
            if (!ref.IsQualified()) {
                const auto column = column_of(frame, ref.GetColumnName().GetIdentifierName());
                if (column) {
                    auto pointed = reference(frame, *column);
                    pointed->SetAlias(node.GetAlias());
                    *slot = std::move(pointed);
                }
            }
            continue;
        }
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            node, [&stack](duckdb::unique_ptr<duckdb::ParsedExpression> &child) {
                stack.push_back(&child);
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
        if (!output.label.empty()) {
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

Learning learning_of(const Placed &placed) {
    Learning learning;
    if (!placed.step->learns()) {
        return learning;
    }
    learning.reserve(placed.columns.size());
    for (const std::string &column : placed.columns) {
        const auto field = std::ranges::find(placed.schema, column, &step::Field::name);
        if (field == placed.schema.end()) {
            throw core::Error(std::format("the column '{}' a step reads does not reach it", column),
                              "a chain's steps are placed by place(), which refuses such a column",
                              "place the steps before learning them");
        }
        learning.push_back(as_step(placed, [&] { return placed.step->to_learn(*field); }));
    }
    return learning;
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

std::optional<std::vector<Slot>> Stages::learn(const Placed &placed, const Learning &learning) {
    if (!has_values(learning)) {
        return std::nullopt;
    }
    if (context_ == nullptr) {
        throw core::Error("a chain that only applies was asked to learn",
                          "its stages were begun with no connection, a bug in sqlearn",
                          "please report it at https://github.com/glaucis/sqlearn/issues");
    }
    const std::string stage = stage_name(placed.position, placed.name, true);
    Levels levels(*context_, placed, stage);
    std::vector<Slot> slots;
    auto node = duckdb::make_uniq<duckdb::SelectNode>();
    for (std::size_t column = 0; column < learning.size(); ++column) {
        for (const step::Learn &learn : learning.at(column)) {
            expr::Tree value = render(*learn.aggregate);
            levels.take(value);
            point(value, frame_);
            value->SetAlias(duckdb::Identifier(value_slot(slots.size())));
            node->select_list.push_back(std::move(value));
            slots.push_back(
                {.column = placed.columns.at(column), .name = learn.name, .hidden = learn.hidden});
        }
    }
    expr::Tree rows = expr::call("count_star", {});
    rows->SetAlias(duckdb::Identifier(rows_slot));
    node->select_list.push_back(std::move(rows));
    std::vector<duckdb::unique_ptr<duckdb::TableRef>> from;
    from.push_back(stage_ref(frame_.stage));
    for (const std::string &row : levels.add(ctes_, frame_)) {
        from.push_back(stage_ref(row));
    }
    node->from_table = cross(std::move(from));
    ctes_.map.insert(duckdb::Identifier(stage), stage_of(std::move(node), true));
    return slots;
}

void Stages::apply(const Placed &placed, const std::function<step::Learned(std::size_t)> &learned,
                   const std::optional<std::string> &join) {
    std::vector<Named> named;
    duckdb::vector<expr::Tree> items;
    for (std::size_t at = 0; at < placed.schema.size(); ++at) {
        const step::Field &field = placed.schema.at(at);
        const auto chosen = std::ranges::find(placed.columns, field.name);
        if (chosen == placed.columns.end() || column_of(frame_, field.name) != at) {
            named.push_back({.column = field.name, .label = "", .place = at});
            items.push_back(reference(frame_, at));
            continue;
        }
        const auto index = static_cast<std::size_t>(chosen - placed.columns.begin());
        const step::Learned values = learned(index);
        const bool keep = placed.step->keep();
        if (keep) {
            // Kept under its own name, the outputs beside it (ADR 0035).
            named.push_back({.column = field.name, .label = "", .place = at});
            items.push_back(reference(frame_, at));
        }
        for (step::Output &output : as_step(placed, [&] {
                 return step::labelled(placed.step->to_apply(field, values), placed.name, keep,
                                       placed.step->suffix());
             })) {
            refuse_markers(*output.expression, placed);
            named.push_back({.column = field.name, .label = output.label, .place = at});
            items.push_back(std::move(output.expression));
        }
    }
    Frame next =
        frame_of(stage_name(placed.position, placed.name, false), output_names(named, placed));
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
    frame_ = std::move(next);
}

duckdb::unique_ptr<duckdb::SelectStatement>
Stages::statement(duckdb::unique_ptr<duckdb::SelectNode> select) const {
    select->cte_map = ctes_.Copy();
    auto statement = duckdb::make_uniq<duckdb::SelectStatement>();
    statement->node = std::move(select);
    return statement;
}

} // namespace detail

namespace {

using detail::Learning;
using detail::Slot;
using detail::Stages;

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
        references.emplace_back(learn.name, std::format("v{}", first++));
    }
    return step::Learned::references(stage, references);
}

/// Add a step's data stage while a chain learns, its learned values read
/// from its learn stage.
void apply_learning(Stages &stages, const Placed &placed, const Learning &learning,
                    const std::optional<std::vector<Slot>> &slots) {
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
            return learned_of(learn_stage, slots ? learning.at(index) : none, first_slot.at(index));
        },
        slots ? std::optional<std::string>(learn_stage) : std::nullopt);
}

/// A chain's learn statement and where its row holds each step's values.
struct Plan {
    duckdb::unique_ptr<duckdb::SelectStatement> statement;
    /// For each step in chain order, its learn stage's slots, if it has one.
    std::vector<std::optional<std::vector<Slot>>> slots;
};

/// Build a chain's learn statement.
Plan plan(duckdb::Connection &con, const Input &input, std::span<const Placed> chain) {
    std::vector<Learning> learnings;
    learnings.reserve(chain.size());
    std::optional<std::size_t> last;
    for (std::size_t at = 0; const Placed &placed : chain) {
        learnings.push_back(detail::learning_of(placed));
        if (std::ranges::any_of(learnings.back(),
                                [](const step::Learns &learns) { return !learns.empty(); })) {
            last = at;
        }
        ++at;
    }
    Plan built{.statement = nullptr, .slots = {}};
    built.slots.resize(chain.size());
    if (!last) {
        return built;
    }
    Stages stages(input, con.context.get());
    std::vector<duckdb::unique_ptr<duckdb::TableRef>> learn_stages;
    auto select = duckdb::make_uniq<duckdb::SelectNode>();
    for (std::size_t at = 0; const Placed &placed : chain.first(*last + 1)) {
        const auto &slots = built.slots.at(at) = stages.learn(placed, learnings.at(at));
        if (slots) {
            const std::string stage = stage_name(placed.position, placed.name, true);
            learn_stages.push_back(detail::stage_ref(stage));
            select->select_list.push_back(duckdb::make_uniq<duckdb::ColumnRefExpression>(
                duckdb::Identifier(detail::rows_slot), duckdb::Identifier(stage)));
            for (std::size_t slot = 0; slot < slots->size(); ++slot) {
                select->select_list.push_back(duckdb::make_uniq<duckdb::ColumnRefExpression>(
                    duckdb::Identifier(detail::value_slot(slot)), duckdb::Identifier(stage)));
            }
        }
        if (at < *last) {
            apply_learning(stages, placed, learnings.at(at), slots);
        }
        ++at;
    }
    select->from_table = detail::cross(std::move(learn_stages));
    built.statement = stages.statement(std::move(select));
    return built;
}

/// Drop the values a step keeps to itself (step::Learn::hidden) from what
/// it learned, each column's entry kept, empty or not.
/// @param values What it learned, by column, in its slots' order.
/// @param slots Its learn stage's slots.
void drop_hidden(step::Values &values, std::span<const Slot> slots) {
    auto slot = slots.begin();
    for (step::ColumnValues &column : values) {
        std::vector<std::pair<std::string, duckdb::Value>> shown;
        for (auto &entry : column.values) {
            if (!(slot++)->hidden) {
                shown.push_back(std::move(entry));
            }
        }
        column.values = std::move(shown);
    }
}

/// Return what a step learned, read from the learn statement's row, its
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

/// Refuse a column a step reads that does not reach it.
void refuse_missing(const Placed &placed) {
    for (const std::string &column : placed.columns) {
        if (std::ranges::find(placed.schema, column, &step::Field::name) != placed.schema.end()) {
            continue;
        }
        std::string known;
        for (const step::Field &field : placed.schema) {
            known += known.empty() ? field.name : ", " + field.name;
        }
        throw core::StepError(
            std::format("{} (step {}) reads the column '{}', which does not reach it.", placed.name,
                        placed.position, column),
            std::format("the columns reaching it are: {}.", known.empty() ? "none" : known),
            "choose a column the data has, or check how it is spelt.", placed.name,
            placed.position);
    }
}

} // namespace

std::string stage_name(int position, std::string_view name, bool learn) {
    return std::format("{}{:02d}_{}", learn ? 'l' : 's', position, name);
}

expr::Tree render(const duckdb::ParsedExpression &aggregate) {
    return aggregate.Copy();
}

std::vector<Placed> place(duckdb::Connection &con, const Input &input,
                          std::span<const step::Step *const> steps) {
    std::vector<Placed> chain;
    chain.reserve(steps.size());
    Stages stages(input, con.context.get());
    step::Schema schema = input.schema;
    for (std::size_t at = 0; const step::Step *step : steps) {
        Placed placed{.step = step,
                      .position = static_cast<int>(at + 1),
                      .name = step->name(),
                      .columns = {},
                      .schema = schema};
        if (step->declares_both_kinds()) {
            step::refuse_both_kinds(placed.name, placed.position);
        }
        placed.columns = detail::as_step(placed, [&] {
            step::refuse_suffix_without_keep(placed.name, step->keep(), step->suffix());
            return step->inputs(placed.schema);
        });
        refuse_missing(placed);
        if (at + 1 < steps.size()) {
            const Learning learning = detail::learning_of(placed);
            const auto slots = stages.learn(placed, learning);
            apply_learning(stages, placed, learning, slots);
            auto select = duckdb::make_uniq<duckdb::SelectNode>();
            select->select_list.push_back(duckdb::make_uniq<duckdb::StarExpression>());
            select->from_table = detail::stage_ref(stages.frame().stage);
            const auto prepared = con.Prepare(stages.statement(std::move(select)));
            if (prepared->HasError()) {
                throw core::StepError(std::format("{} (step {}) gives an output DuckDB refuses.",
                                                  placed.name, placed.position),
                                      prepared->GetError(),
                                      "check the expressions its to_apply returns.", placed.name,
                                      placed.position);
            }
            const auto &types = prepared->GetTypes();
            const auto &names = stages.frame().names;
            schema.clear();
            schema.reserve(names.size());
            for (std::size_t column = 0; column < names.size(); ++column) {
                schema.push_back({.name = names.at(column), .type = types.at(column)});
            }
        }
        chain.push_back(std::move(placed));
        ++at;
    }
    return chain;
}

duckdb::unique_ptr<duckdb::SelectStatement>
learn_statement(duckdb::Connection &con, const Input &input, std::span<const Placed> chain) {
    return plan(con, input, chain).statement;
}

std::vector<step::Values> learn(duckdb::Connection &con, const Input &input,
                                std::span<const Placed> chain) {
    Plan built = plan(con, input, chain);
    std::vector<step::Values> learned(chain.size());
    if (!built.statement) {
        return learned;
    }
    const auto result = con.Query(std::move(built.statement));
    if (result->HasError()) {
        throw core::UserError("DuckDB refused the query that learns the steps.", result->GetError(),
                              "check the step its stage names (sNN_ or lNN_, NN its position).");
    }
    const auto rows = result->RowCount();
    if (rows != 1) {
        throw core::Error(std::format("the learn statement returned {} rows, not one", rows),
                          "the learn stages are one row each, cross-joined",
                          "report this bug with the steps that were learned");
    }
    const auto chunk = result->Fetch();
    // Every step's values are read, its rows checked, before any step is
    // told: a refusal of a later step's values leaves no step told.
    std::size_t at = 0;
    for (std::size_t index = 0; const Placed &placed : chain) {
        if (const auto &slots = built.slots.at(index)) {
            learned.at(index) = unpack(*chunk, at, placed, *slots);
        }
        ++index;
    }
    // The last step first: a later step's refusal leaves no earlier step
    // told, so a chain that refuses what it learned told none of the steps
    // its refusal stops.
    for (std::size_t index = chain.size(); const Placed &placed : chain | std::views::reverse) {
        --index;
        if (placed.step->learns()) {
            detail::as_step(placed, [&] { placed.step->after_learn(learned.at(index)); });
        }
    }
    // What a step keeps to itself is dropped once it was told: nothing
    // learned after holds it.
    for (std::size_t index = 0; index < chain.size(); ++index) {
        if (const auto &slots = built.slots.at(index)) {
            drop_hidden(learned.at(index), *slots);
        }
    }
    return learned;
}

} // namespace sq::compose
