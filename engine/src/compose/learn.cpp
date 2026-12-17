/// @file
/// The learn query: a chain of steps built into one statement of DuckDB's
/// own trees, run as a tree, one row back. Each stage names its columns so
/// DuckDB tells them apart: DuckDB compares names without case, so a column
/// equal to an earlier one but for case (`age` beside `Age`) is held under a
/// name of its own inside the statement, and each reference a step makes to
/// a column of the data is pointed at the column of the stage it reads,
/// qualified by the stage, so a column named like a learn stage's slot (`n`,
/// `v0`) is never ambiguous.
#include "compose/compose.hpp"

#include "core/error.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/enums/cte_materialize.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/enums/joinref_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/insertion_order_preserving_map.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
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

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map> // IWYU pragma: keep
#include <utility>
#include <variant>
#include <vector>

namespace sq::compose {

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

/// Call one of a step's own methods, so a `StepError` it raises names the
/// step and its position in the chain, which the step itself does not know.
/// @param placed The step.
/// @param call The call.
/// @return What the call returns.
template <class Call> auto as_step(const Placed &placed, const Call &call) -> decltype(call()) {
    try {
        return call();
    } catch (const core::StepError &error) {
        throw core::StepError(error.what(), error.why(), error.fix(), placed.name, placed.position);
    }
}

/// Return the names a stage gives its columns: each column's own, unless it
/// equals an earlier one but for case, when it is `<name>_1`, `<name>_2`, …,
/// the first such name no earlier column holds.
/// @param names The columns' names, in order.
/// @return The stage's names, in the same order, no two equal but for case.
std::vector<std::string> stage_columns(std::span<const std::string> names) {
    duckdb::identifier_set_t taken;
    std::vector<std::string> held;
    held.reserve(names.size());
    for (const std::string &name : names) {
        std::string candidate = name;
        for (std::size_t suffix = 1; taken.contains(duckdb::Identifier(candidate)); ++suffix) {
            candidate = std::format("{}_{}", name, suffix);
        }
        taken.insert(duckdb::Identifier(candidate));
        held.push_back(std::move(candidate));
    }
    return held;
}

/// The data a step reads: the stage holding it, its columns' names as the
/// steps see them, and the names the stage holds them under.
struct Frame {
    std::string stage;
    std::vector<std::string> names;
    std::vector<std::string> held;
};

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

/// Point each unqualified reference to a column of a frame at the stage's
/// column, walking the tree with an explicit stack (ADR 0098). A lambda's
/// body is left as it is: its parameters may share a column's name.
/// @param tree The expression, changed in place.
/// @param frame The data it reads.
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

/// Return a reference to a stage by its name.
duckdb::unique_ptr<duckdb::TableRef> stage_ref(std::string_view stage) {
    auto ref = duckdb::make_uniq<duckdb::BaseTableRef>();
    ref->SetTable(duckdb::Identifier(stage));
    return ref;
}

/// Return the cross join of stages, in order.
duckdb::unique_ptr<duckdb::TableRef> cross(std::span<const std::string> stages) {
    duckdb::unique_ptr<duckdb::TableRef> joined;
    for (const std::string &stage : stages) {
        if (!joined) {
            joined = stage_ref(stage);
            continue;
        }
        auto join = duckdb::make_uniq<duckdb::JoinRef>(duckdb::JoinRefType::CROSS);
        join->left = std::move(joined);
        join->right = stage_ref(stage);
        joined = std::move(join);
    }
    return joined;
}

/// One learned value's place in a learn stage: its column and its name.
struct Slot {
    std::string column;
    std::string name;
};

/// What a step learns, by column: what `to_learn` gave for each column it
/// reads, empty for a step that learns nothing.
using Learning = std::vector<step::Learns>;

/// Return what a step learns over the columns it reads.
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

/// Return whether a step's learning holds any value, so it has a learn stage.
bool has_values(const Learning &learning) {
    return std::ranges::any_of(learning,
                               [](const step::Learns &learns) { return !learns.empty(); });
}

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
        references.emplace_back(learn.name, value_slot(first++));
    }
    return step::Learned::references(stage, references);
}

/// Return what `to_apply` gave for a column as outputs: one expression
/// replacing the column is the output with an empty label.
/// @param applied What `to_apply` gave.
/// @return Its outputs, in order.
std::vector<step::Output> outputs_of(step::Applied applied) {
    if (auto *replaced = std::get_if<expr::Tree>(&applied)) {
        std::vector<step::Output> outputs;
        outputs.push_back({.label = "", .expression = std::move(*replaced)});
        return outputs;
    }
    return std::move(std::get<std::vector<step::Output>>(applied));
}

/// Return an output's column name: `<column>_<label>`, or the column itself
/// for an empty label.
std::string output_name(const std::string &column, const step::Output &output) {
    return output.label.empty() ? column : std::format("{}_{}", column, output.label);
}

/// The stages of a chain as they are built, in order.
class Stages {
public:
    /// Begin with the input's stage.
    explicit Stages(const Input &input) {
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

    /// Add a step's learn stage, when it learns anything: one row, each value
    /// `v<k>` and the rows `n`, `MATERIALIZED` so it is computed once.
    /// @param placed The step.
    /// @param learning What it learns, by column.
    /// @return Each value's place, in slot order; none when it has no stage.
    std::optional<std::vector<Slot>> learn(const Placed &placed, const Learning &learning) {
        if (!has_values(learning)) {
            return std::nullopt;
        }
        std::vector<Slot> slots;
        auto node = duckdb::make_uniq<duckdb::SelectNode>();
        for (std::size_t column = 0; column < learning.size(); ++column) {
            for (const step::Learn &learn : learning.at(column)) {
                expr::Tree value = render(*learn.aggregate);
                point(value, frame_);
                value->SetAlias(duckdb::Identifier(value_slot(slots.size())));
                node->select_list.push_back(std::move(value));
                slots.push_back({.column = placed.columns.at(column), .name = learn.name});
            }
        }
        expr::Tree rows = expr::call("count_star", {});
        rows->SetAlias(duckdb::Identifier(rows_slot));
        node->select_list.push_back(std::move(rows));
        node->from_table = stage_ref(frame_.stage);
        auto info = duckdb::make_uniq<duckdb::CommonTableExpressionInfo>();
        info->query_node = std::move(node);
        info->materialized = duckdb::CTEMaterialize::CTE_MATERIALIZE_ALWAYS;
        ctes_.map.insert(duckdb::Identifier(stage_name(placed.position, placed.name, true)),
                         std::move(info));
        return slots;
    }

    /// Add a step's data stage, its output: each column it reads replaced by
    /// what `to_apply` gives, reading its learned values from its learn
    /// stage, and every other column passed through, in their order.
    /// @param placed The step.
    /// @param learning What it learns, by column.
    /// @param slots Its learn stage's slots, if it has one.
    void apply(const Placed &placed, const Learning &learning,
               const std::optional<std::vector<Slot>> &slots) {
        const std::string learn_stage = stage_name(placed.position, placed.name, true);
        // Each column's first slot: the slots follow the columns it reads,
        // in the order it gave them (none for a step that learns nothing).
        std::vector<std::size_t> first_slot(placed.columns.size(), 0);
        std::size_t slot_count = 0;
        for (std::size_t column = 0; column < learning.size(); ++column) {
            first_slot.at(column) = slot_count;
            slot_count += learning.at(column).size();
        }
        const step::Learns none;
        std::vector<std::string> names;
        duckdb::vector<expr::Tree> items;
        for (std::size_t at = 0; at < placed.schema.size(); ++at) {
            const step::Field &field = placed.schema.at(at);
            const auto chosen = std::ranges::find(placed.columns, field.name);
            if (chosen == placed.columns.end() || column_of(frame_, field.name) != at) {
                names.push_back(field.name);
                items.push_back(reference(frame_, at));
                continue;
            }
            const auto index = static_cast<std::size_t>(chosen - placed.columns.begin());
            const step::Learns &learns = slots ? learning.at(index) : none;
            const auto learned = learned_of(learn_stage, learns, first_slot.at(index));
            for (step::Output &output : outputs_of(
                     as_step(placed, [&] { return placed.step->to_apply(field, learned); }))) {
                names.push_back(output_name(field.name, output));
                items.push_back(std::move(output.expression));
            }
        }
        Frame next = frame_of(stage_name(placed.position, placed.name, false), std::move(names));
        auto node = duckdb::make_uniq<duckdb::SelectNode>();
        for (std::size_t at = 0; at < items.size(); ++at) {
            point(items.at(at), frame_);
            items.at(at)->SetAlias(duckdb::Identifier(next.held.at(at)));
            node->select_list.push_back(std::move(items.at(at)));
        }
        std::vector<std::string> from{frame_.stage};
        if (slots) {
            from.push_back(learn_stage);
        }
        node->from_table = cross(from);
        auto info = duckdb::make_uniq<duckdb::CommonTableExpressionInfo>();
        info->query_node = std::move(node);
        ctes_.map.insert(duckdb::Identifier(next.stage), std::move(info));
        frame_ = std::move(next);
    }

    /// Return the data the next step reads.
    [[nodiscard]] const Frame &frame() const { return frame_; }

    /// Return a statement over the stages built: a copy of them, then a
    /// select.
    /// @param select The select reading them.
    /// @return The statement.
    [[nodiscard]] duckdb::unique_ptr<duckdb::SelectStatement>
    statement(duckdb::unique_ptr<duckdb::SelectNode> select) const {
        select->cte_map = ctes_.Copy();
        auto statement = duckdb::make_uniq<duckdb::SelectStatement>();
        statement->node = std::move(select);
        return statement;
    }

private:
    duckdb::CommonTableExpressionMap ctes_;
    Frame frame_;
};

/// A chain's learn statement and where its row holds each step's values.
struct Plan {
    duckdb::unique_ptr<duckdb::SelectStatement> statement;
    /// For each step in chain order, its learn stage's slots, if it has one.
    std::vector<std::optional<std::vector<Slot>>> slots;
};

/// Build a chain's learn statement.
Plan plan(const Input &input, std::span<const Placed> chain) {
    std::vector<Learning> learnings;
    learnings.reserve(chain.size());
    std::optional<std::size_t> last;
    for (std::size_t at = 0; const Placed &placed : chain) {
        learnings.push_back(learning_of(placed));
        if (has_values(learnings.back())) {
            last = at;
        }
        ++at;
    }
    Plan built{.statement = nullptr, .slots = {}};
    built.slots.resize(chain.size());
    if (!last) {
        return built;
    }
    Stages stages(input);
    std::vector<std::string> learn_stages;
    auto select = duckdb::make_uniq<duckdb::SelectNode>();
    for (std::size_t at = 0; const Placed &placed : chain.first(*last + 1)) {
        const auto &slots = built.slots.at(at) = stages.learn(placed, learnings.at(at));
        if (slots) {
            const std::string stage = stage_name(placed.position, placed.name, true);
            learn_stages.push_back(stage);
            select->select_list.push_back(duckdb::make_uniq<duckdb::ColumnRefExpression>(
                duckdb::Identifier(rows_slot), duckdb::Identifier(stage)));
            for (std::size_t slot = 0; slot < slots->size(); ++slot) {
                select->select_list.push_back(duckdb::make_uniq<duckdb::ColumnRefExpression>(
                    duckdb::Identifier(value_slot(slot)), duckdb::Identifier(stage)));
            }
        }
        if (at < *last) {
            stages.apply(placed, learnings.at(at), slots);
        }
        ++at;
    }
    select->from_table = cross(learn_stages);
    built.statement = stages.statement(std::move(select));
    return built;
}

/// Return what a step learned, read from the learn statement's row, its
/// learn stage's rows first.
/// @param row The row.
/// @param at The row's column the stage's rows are in, moved past its
///     values.
/// @param placed The step.
/// @param slots Its learn stage's slots.
/// @return Its values, by column.
/// @throws core::StepError When no rows reached it.
step::Values unpack(duckdb::DataChunk &row, std::size_t &at, const Placed &placed,
                    std::span<const Slot> slots) {
    if (row.GetValue(at++, 0).GetValue<std::int64_t>() == 0) {
        throw core::StepError(
            std::format("{} (step {}) learned from no rows.", placed.name, placed.position),
            "the data reaching it is empty, so there is nothing to learn.",
            "pass data with at least one row.", placed.name, placed.position);
    }
    step::Values values;
    for (const Slot &slot : slots) {
        if (values.empty() || values.back().column != slot.column) {
            values.push_back({.column = slot.column, .values = {}});
        }
        values.back().values.emplace_back(slot.name, row.GetValue(at++, 0));
    }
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
    Stages stages(input);
    step::Schema schema = input.schema;
    for (std::size_t at = 0; const step::Step *step : steps) {
        Placed placed{.step = step,
                      .position = static_cast<int>(at + 1),
                      .name = step->name(),
                      .columns = {},
                      .schema = schema};
        placed.columns = as_step(placed, [&] { return step->inputs(placed.schema); });
        refuse_missing(placed);
        if (at + 1 < steps.size()) {
            const Learning learning = learning_of(placed);
            const auto slots = stages.learn(placed, learning);
            stages.apply(placed, learning, slots);
            auto select = duckdb::make_uniq<duckdb::SelectNode>();
            select->select_list.push_back(duckdb::make_uniq<duckdb::StarExpression>());
            select->from_table = stage_ref(stages.frame().stage);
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

duckdb::unique_ptr<duckdb::SelectStatement> learn_statement(const Input &input,
                                                            std::span<const Placed> chain) {
    return plan(input, chain).statement;
}

std::vector<step::Values> learn(duckdb::Connection &con, const Input &input,
                                std::span<const Placed> chain) {
    Plan built = plan(input, chain);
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
    std::size_t at = 0;
    for (std::size_t index = 0; const Placed &placed : chain) {
        if (const auto &slots = built.slots.at(index)) {
            learned.at(index) = unpack(*chunk, at, placed, *slots);
        }
        if (placed.step->learns()) {
            as_step(placed, [&] { placed.step->after_learn(learned.at(index)); });
        }
        ++index;
    }
    return learned;
}

} // namespace sq::compose
