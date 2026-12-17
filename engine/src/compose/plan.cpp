/// @file
/// The planner's runs on a graph of columns (spec §4.4 of
/// docs/specs/native-engine-g3-steps.md, ADR 0074; the old `_plan.py`'s
/// meaning). The planner follows each column through the chain: its name
/// (unknown for the columns a dynamic step creates, until it learns), its
/// type (any, when the step declares none), the run it is ready in, and the
/// steps it comes from. A step learns in the run its latest-ready read column
/// is ready in, and writes its outputs ready then, or in the run after for a
/// dynamic step.
#include "compose/plan.hpp"

#include "compose/compose.hpp"
#include "compose/stages.hpp"
#include "core/error.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <algorithm>
#include <cstddef>
#include <format>
#include <iterator>
#include <memory>
#include <new>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_set>
#include <utility>
#include <variant>
#include <vector>

namespace sq::compose {

namespace {

/// The steps a column comes from, as their indices, ascending; shared by
/// every column one step writes.
using From = std::shared_ptr<const std::vector<int>>;

/// A column at some point of the chain, as the planner sees it. A name of
/// nothing stands for a group of columns a dynamic step creates, whose names
/// are known only once it learns; a type of nothing for any type, as when a
/// static step writes a column and its type cannot be known without data
/// (ADR 0074: a wrong guess costs a run, never a wrong result).
struct Column {
    std::optional<std::string> name;
    std::optional<duckdb::LogicalType> type;
    int ready = 0;
    From from;
};

/// The names known: those of the columns known by name.
using Names = std::unordered_set<std::string>;

/// Return the union of steps, ascending.
/// @param left One set.
/// @param right The other.
/// @return Their union.
std::vector<int> joined(const std::vector<int> &left, const std::vector<int> &right) {
    std::vector<int> out;
    out.reserve(left.size() + right.size());
    std::ranges::set_union(left, right, std::back_inserter(out));
    return out;
}

/// Run a step's method whose failure the planner does not raise, letting
/// through what stops the plan itself.
/// @param call The call.
/// @return What it returns, or nothing when it threw anything else.
/// @throws duckdb::InterruptException When the connection is interrupted.
/// @throws core::Stop When the method was stopped (the user's interrupt).
/// @throws std::bad_alloc When memory ran out.
template <class Call> auto unless_refused(const Call &call) -> std::optional<decltype(call())> {
    try {
        return call();
    } catch (const duckdb::InterruptException &) {
        throw;
    } catch (const core::Stop &) {
        throw;
    } catch (const std::bad_alloc &) {
        throw;
    } catch (...) {
        return std::nullopt;
    }
}

/// Return whether a selector may read an unknown group, or a column taken
/// away: a list of names when one of them is not known (or, for a column of
/// a known name, names it); any other rule when it may match the column's
/// type.
/// @param cols The selector.
/// @param column The column.
/// @param names The names known.
/// @return Whether it may.
bool may_read(const select::Selector &cols, const Column &column, const Names &names) {
    if (const auto listed = cols.names()) {
        if (column.name) {
            return std::ranges::find(*listed, *column.name) != listed->end();
        }
        return std::ranges::any_of(
            *listed, [&names](const std::string &name) { return !names.contains(name); });
    }
    return !column.type || cols.may_match(step::selectable(*column.type));
}

/// Return the type of a static step's output, when it is known without data:
/// the column itself, unchanged, keeps its type; any other expression (a
/// cast, a call, a constant) is of a type only binding knows.
/// @param output The output's expression.
/// @param x The column, its type nothing when not known.
/// @return The type, or nothing for any.
std::optional<duckdb::LogicalType> type_of(const duckdb::ParsedExpression &output,
                                           const Column &x) {
    if (output.GetExpressionClass() != duckdb::ExpressionClass::COLUMN_REF) {
        return std::nullopt;
    }
    const auto &reference = output.Cast<duckdb::ColumnRefExpression>();
    if (reference.IsQualified() || !x.name ||
        reference.GetColumnName().GetIdentifierName() != *x.name) {
        return std::nullopt;
    }
    return x.type;
}

/// Return a static step's outputs for a column, as the compositor labels
/// them: its `to_apply` called once, with references in place of its
/// learned values.
/// @param placed The step.
/// @param x The column.
/// @param declared Whether it declares itself static and the column's type
///     is known, so a failure is raised; any other step whose apply cannot
///     be read here is planned as one output, as learning will find what it
///     gives.
/// @return Whether `to_apply` gave one expression, and the outputs.
std::pair<bool, std::vector<step::Output>> static_outputs(const Placed &placed,
                                                          const step::Field &x, bool declared) {
    const step::Step &step = *placed.step;
    const auto outputs = [&] {
        std::vector<std::pair<std::string, std::string>> slots;
        if (step.learns()) {
            for (std::size_t slot = 0; auto &learn : step.to_learn(x)) {
                slots.emplace_back(std::move(learn.name), std::format("v{}", slot));
                ++slot;
            }
        }
        step::Applied applied = step.to_apply(x, step::Learned::references("learn", slots));
        const bool one = std::holds_alternative<expr::Tree>(applied);
        return std::pair{
            one, step::labelled(std::move(applied), placed.name, step.keep(), step.suffix())};
    };
    if (declared) {
        return detail::as_step(placed, outputs);
    }
    if (auto given = unless_refused(outputs)) {
        return std::move(*given);
    }
    return {true, step::labelled(expr::column(x.name), placed.name, step.keep(), step.suffix())};
}

/// The columns after a static step, as they are made: each with its name as
/// the compositor names it, and whether the step created it.
class Written {
public:
    /// Add a column the step passes through, keeps or replaces.
    /// @param column The column.
    /// @param place Its column's place among the step's inputs.
    void passed(Column column, std::size_t place) {
        all_known_ = all_known_ && column.name.has_value();
        named_.push_back({.column = column.name.value_or(""), .label = "", .place = place});
        created_.push_back(false);
        columns_.push_back(std::move(column));
    }

    /// Add a column the step creates, named once every column is known.
    /// @param column The column, of no name yet.
    /// @param from_column The name of the column it comes from.
    /// @param label Its label.
    /// @param place Its column's place among the step's inputs.
    void created(Column column, const std::string &from_column, const std::string &label,
                 std::size_t place) {
        named_.push_back({.column = from_column, .label = label, .place = place});
        created_.push_back(true);
        columns_.push_back(std::move(column));
    }

    /// Add a static step's outputs for a column known by name: the column
    /// itself, replaced, and a kept column's one output, of the type its
    /// expression has when known without data (`type_of`); a labelled output
    /// of outputs, of the type the step creates.
    /// @param x The column.
    /// @param given Whether `to_apply` gave one expression, and the outputs.
    /// @param creates The type the step creates.
    /// @param made The outputs' ready run and the steps they come from.
    /// @param place The column's place among the step's inputs.
    void outputs(const Column &x, const std::pair<bool, std::vector<step::Output>> &given,
                 const std::optional<duckdb::LogicalType> &creates, const Column &made,
                 std::size_t place) {
        const auto &[one, outputs] = given;
        for (const step::Output &output : outputs) {
            const auto type = one ? type_of(*output.expression, x) : creates;
            if (output.label.empty()) {
                passed({.name = x.name, .type = type, .ready = made.ready, .from = made.from},
                       place);
            } else {
                created(
                    {.name = std::nullopt, .type = type, .ready = made.ready, .from = made.from},
                    x.name.value_or(""), output.label, place);
            }
        }
    }

    /// Return the columns, the created ones named as the compositor names
    /// them (ADR 0035). While an unknown group might hold any name, so might
    /// they, and they stay unknown.
    /// @param placed The step.
    /// @return The columns, in order.
    /// @throws core::StepError When the step gives one column itself twice.
    std::vector<Column> columns(const Placed &placed) && {
        if (all_known_) {
            const auto names = detail::output_names(named_, placed);
            for (std::size_t at = 0; at < columns_.size(); ++at) {
                if (created_.at(at)) {
                    columns_.at(at).name = names.at(at);
                }
            }
        }
        return std::move(columns_);
    }

private:
    std::vector<Column> columns_;
    std::vector<detail::Named> named_;
    std::vector<bool> created_;
    bool all_known_ = true;
};

/// The planner's state between steps: the columns, those dynamic steps took
/// away, and each step's runs.
class Planner {
public:
    /// Begin with the input's columns, each ready in run 0.
    /// @param input The input's columns.
    /// @param memory The session's inspections.
    Planner(const step::Schema &input, Inspections &memory) : memory_(&memory) {
        const auto none = std::make_shared<const std::vector<int>>();
        columns_.reserve(input.size());
        for (const step::Field &field : input) {
            columns_.push_back({.name = field.name, .type = field.type, .ready = 0, .from = none});
        }
    }

    /// Plan one step, the next of the chain.
    /// @param step The step.
    void add(const step::Step &step);

    /// Return the runs planned.
    /// @return Each step's runs, the run feeding the output, and the count.
    Runs runs() && {
        int feed = 0;
        for (const Column &column : columns_) {
            feed = std::max(feed, column.ready);
        }
        return {.steps = std::move(steps_), .feed_run = feed, .count = feed + 1};
    }

private:
    /// What a step reads and what it writes, by place among the columns.
    struct Reading {
        /// Every column it reads: learning waits for each.
        std::vector<bool> reads;
        /// The columns it changes: those it chooses among the known ones,
        /// and the unknown groups it may read.
        std::vector<bool> writes;
        /// Its selector, nothing when it reads every column.
        std::optional<select::Selector> cols;
    };

    /// Return the known columns, as a step sees them.
    /// @return Each column known by name, in order.
    [[nodiscard]] step::Schema known() const;

    /// Return a step placed over the known columns, with the columns it
    /// chooses among them; every known column when its `inputs` refuses them,
    /// a refusal learning gives on the real schema.
    /// @param step The step.
    /// @return It, placed.
    [[nodiscard]] Placed place(const step::Step &step) const;

    /// Return what a step reads.
    /// @param placed The step, placed.
    /// @param names The names known.
    /// @return Its reads and writes.
    [[nodiscard]] Reading read(const Placed &placed, const Names &names) const;

    /// Return the run a step learns in, and the earlier steps it depends on.
    /// @param reading What it reads.
    /// @param names The names known.
    /// @return The run its latest-ready read column is ready in, and the
    ///     steps its read columns, and the columns taken away that it may
    ///     have read, come from; every step before it with no cols.
    [[nodiscard]] std::pair<int, std::vector<int>> learning(const Reading &reading,
                                                            const Names &names) const;

    /// Write a static step's outputs: each column it writes replaced, or kept
    /// beside its outputs, those named by the compositor's naming.
    /// @param placed The step.
    /// @param reading What it reads.
    /// @param ready The run its outputs are ready in.
    /// @param from The steps they come from.
    void write_static(const Placed &placed, const Reading &reading, int ready, const From &from);

    /// Write a dynamic step's outputs: each column it certainly reads taken
    /// away (or kept, with `keep`), written back with `keeps_inputs`, copied
    /// with `keep` and `copies_inputs`, then one unknown group of the type it
    /// creates.
    /// @param step The step.
    /// @param reading What it reads.
    /// @param ready The run its outputs are ready in.
    /// @param from The steps they come from.
    void write_dynamic(const step::Step &step, const Reading &reading, int ready, const From &from);

    /// Write what a dynamic step makes of one column it reads, beside the
    /// column itself (kept or passed through by the caller).
    /// @param step The step.
    /// @param column The column.
    /// @param selected Whether a selector read it (not every column).
    /// @param made The group it creates: its ready run and the steps it
    ///     comes from are those of every column it writes.
    /// @return The columns it adds after the column itself, in order.
    [[nodiscard]] std::vector<Column> write_dynamic_column(const step::Step &step,
                                                           const Column &column, bool selected,
                                                           const Column &made);

    Inspections *memory_;
    std::vector<Column> columns_;
    /// The columns dynamic steps took away: a later step whose selector
    /// could have read one depends on what took it away.
    std::vector<Column> removed_;
    std::vector<StepRuns> steps_;
};

step::Schema Planner::known() const {
    step::Schema schema;
    schema.reserve(columns_.size());
    for (const Column &column : columns_) {
        if (column.name && column.type) {
            schema.push_back({.name = *column.name, .type = *column.type});
        }
    }
    return schema;
}

Placed Planner::place(const step::Step &step) const {
    Placed placed{.step = &step,
                  .position = static_cast<int>(steps_.size()) + 1,
                  .name = step.name(),
                  .columns = {},
                  .schema = known()};
    // The known columns' types are exact, so a refusal of them repeats on
    // the real schema: it is raised here, naming the step.
    placed.columns = detail::as_step(placed, [&] { return step.inputs(placed.schema); });
    return placed;
}

Planner::Reading Planner::read(const Placed &placed, const Names &names) const {
    Reading reading{.reads = std::vector<bool>(columns_.size()),
                    .writes = std::vector<bool>(columns_.size()),
                    .cols = placed.step->cols()};
    const Names chosen(placed.columns.begin(), placed.columns.end());
    for (std::size_t at = 0; at < columns_.size(); ++at) {
        const Column &column = columns_.at(at);
        // A column known by name and type is chosen by `inputs`; one of a
        // type not known, or an unknown group, by what the selector may read.
        const bool writes = column.name && column.type
                                ? chosen.contains(*column.name)
                                : !reading.cols || may_read(*reading.cols, column, names);
        reading.writes.at(at) = writes;
        // With no cols, it reads every column reaching it.
        reading.reads.at(at) = writes || !reading.cols;
    }
    return reading;
}

std::pair<int, std::vector<int>> Planner::learning(const Reading &reading,
                                                   const Names &names) const {
    int learn = 0;
    std::vector<int> depends;
    for (std::size_t at = 0; at < columns_.size(); ++at) {
        if (reading.reads.at(at)) {
            learn = std::max(learn, columns_.at(at).ready);
            depends = joined(depends, *columns_.at(at).from);
        }
    }
    if (!reading.cols) {
        // It depends on every step before it.
        depends.clear();
        for (int before = 0; std::cmp_less(before, steps_.size()); ++before) {
            depends.push_back(before);
        }
        return {learn, std::move(depends)};
    }
    for (const Column &gone : removed_) {
        if (may_read(*reading.cols, gone, names)) {
            depends = joined(depends, *gone.from);
        }
    }
    return {learn, std::move(depends)};
}

void Planner::add(const step::Step &step) {
    const Placed placed = place(step);
    if (step.declares_both_kinds()) {
        step::refuse_both_kinds(placed.name, placed.position);
    }
    const step::Kind kind =
        detail::as_step(placed, [&] { return kind_of(step, placed.schema, *memory_); });
    Names names;
    for (const Column &column : columns_) {
        if (column.name) {
            names.insert(*column.name);
        }
    }
    const Reading reading = read(placed, names);
    auto [learn, depends] = learning(reading, names);
    const bool dynamic = kind == step::Kind::dynamic;
    const int ready = dynamic ? learn + 1 : learn;
    const int index = static_cast<int>(steps_.size());
    const From from = std::make_shared<const std::vector<int>>(joined(depends, {index}));
    if (dynamic) {
        write_dynamic(step, reading, ready, from);
    } else {
        write_static(placed, reading, ready, from);
    }
    steps_.push_back(
        {.learn_run = learn, .apply_run = ready, .depends_on = std::move(depends), .kind = kind});
}

std::vector<Column> Planner::write_dynamic_column(const step::Step &step, const Column &column,
                                                  bool selected, const Column &made) {
    const bool keep = step.keep();
    std::vector<Column> out;
    if (step.keeps_inputs()) {
        if (!keep) {
            // Written again under its own name, of its type, once it learns.
            out.push_back(
                {.name = column.name, .type = column.type, .ready = made.ready, .from = made.from});
        }
    } else if (!column.name && selected) {
        // A selector may read only part of an unknown group: the rest stays.
        if (!keep) {
            out.push_back(column);
        }
    } else if (!keep) {
        removed_.push_back(
            {.name = column.name, .type = column.type, .ready = made.ready, .from = made.from});
    }
    if (keep && step.copies_inputs()) {
        // The copy's name is known once it learns; its type is the input's.
        out.push_back(
            {.name = std::nullopt, .type = column.type, .ready = made.ready, .from = made.from});
    }
    return out;
}

void Planner::write_dynamic(const step::Step &step, const Reading &reading, int ready,
                            const From &from) {
    const Column made{.name = std::nullopt, .type = step.creates(), .ready = ready, .from = from};
    std::vector<Column> out;
    out.reserve(columns_.size() + 1);
    bool wrote = false;
    for (std::size_t at = 0; at < columns_.size(); ++at) {
        const Column &column = columns_.at(at);
        const bool writes = reading.writes.at(at);
        if (!writes || step.keep()) {
            out.push_back(column);
        }
        if (writes) {
            wrote = true;
            std::ranges::move(write_dynamic_column(step, column, reading.cols.has_value(), made),
                              std::back_inserter(out));
        }
    }
    if (wrote) {
        out.push_back(made);
    }
    columns_ = std::move(out);
}

void Planner::write_static(const Placed &placed, const Reading &reading, int ready,
                           const From &from) {
    const step::Step &step = *placed.step;
    const bool declared = step.declared() == step::Kind::stable;
    Written written;
    for (std::size_t at = 0; at < columns_.size(); ++at) {
        const Column &column = columns_.at(at);
        const bool writes = reading.writes.at(at);
        if (!writes || step.keep()) {
            written.passed(column, at);
        }
        if (!writes) {
            continue;
        }
        if (!column.name) {
            // An unknown group written stays unknown, of a type now unknown
            // too (the step may cast it); with `keep`, beside it.
            written.passed(
                {.name = std::nullopt, .type = std::nullopt, .ready = ready, .from = from}, at);
            continue;
        }
        // A column of a type not known is shown to `to_apply` as SQLNULL,
        // and a failure on it is never raised: the type is the planner's.
        const step::Field field{.name = *column.name,
                                .type = column.type.value_or(duckdb::LogicalType::SQLNULL)};
        written.outputs(
            column, static_outputs(placed, field, declared && column.type), step.creates(),
            {.name = std::nullopt, .type = std::nullopt, .ready = ready, .from = from}, at);
    }
    columns_ = std::move(written).columns(placed);
}

} // namespace

Runs plan_runs(const step::Schema &input, std::span<const step::Step *const> chain,
               Inspections &memory) {
    Planner planner(input, memory);
    for (const step::Step *step : chain) {
        planner.add(*step);
    }
    return std::move(planner).runs();
}

} // namespace sq::compose
