/// @file
/// The compositor's own pieces, shared by its learn and apply queries: the
/// data a stage holds, the references a step's expressions make to it, the
/// names of what a step gives (ADR 0035), the two passes of the standard
/// deviation and the variance (ADR 0078), and the stages of a chain as they
/// are built. Inside sq::compose alone.
#pragma once

#include "compose/compose.hpp"
#include "core/error.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/insertion_order_preserving_map.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp"

#include <cstddef>
#include <cstdint>
#include <deque>
#include <functional>
#include <new>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace sq::compose::detail {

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
    } catch (const step::NeedsLearned &needs) {
        step::refuse_declared_static(placed.name, placed.position, needs);
    }
}

/// Run a step's method whose failure is not raised, letting through what
/// stops the work itself.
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

/// The data a step reads: the stage holding it, its columns' names as the
/// steps see them, and the names the stage holds them under (no two equal
/// but for case, since DuckDB compares names without case).
struct Frame {
    std::string stage;
    std::vector<std::string> names;
    std::vector<std::string> held;
};

/// One read of the data a learn stage makes: the stage reading, and why
/// (compose::Pass's reasons).
struct Read {
    std::string stage;
    std::string reason;
};

/// Point each unqualified reference to a column of a frame at the stage's
/// column, walking the tree with an explicit stack (ADR 0098). A lambda's
/// body is left as it is: its parameters may share a column's name.
/// @param tree The expression, changed in place.
/// @param frame The data it reads.
void point(expr::Tree &tree, const Frame &frame);

/// Return a reference to a stage by its name.
/// @param stage The stage.
/// @return The table reference.
[[nodiscard]] duckdb::unique_ptr<duckdb::TableRef> stage_ref(std::string_view stage);

/// Return the cross join of tables, in order.
/// @param tables The tables, at least one.
/// @return Their cross join.
[[nodiscard]] duckdb::unique_ptr<duckdb::TableRef>
cross(std::vector<duckdb::unique_ptr<duckdb::TableRef>> tables);

/// Return the table a level's stage reads: a frame's stage cross-joined
/// with the one-row stages below it, in order.
/// @param frame The data read.
/// @param below The one-row stages, none for a stage alone.
/// @return The frame's stage, or its cross join with them.
[[nodiscard]] duckdb::unique_ptr<duckdb::TableRef>
frame_with(const Frame &frame, const std::vector<std::string> &below);

/// Return a call of a function, by its name alone, over its arguments in
/// order.
/// @param function The function's name.
/// @param args Its arguments.
/// @return The call.
template <class... Args> expr::Tree fn(std::string_view function, Args... args) {
    std::vector<expr::Tree> list;
    (list.push_back(std::move(args)), ...);
    return expr::call(function, std::move(list));
}

/// Return an unqualified column (or a lambda's parameter).
/// @param name Its name.
/// @return The reference.
[[nodiscard]] expr::Tree col(std::string_view name);

/// Return a column qualified by its table.
/// @param table The table (a stage, or an alias).
/// @param name The column's name.
/// @return The reference.
[[nodiscard]] expr::Tree col(std::string_view table, std::string_view name);

/// Return an expression aliased.
/// @param value The expression.
/// @param alias Its alias.
/// @return The expression, aliased.
[[nodiscard]] expr::Tree named(expr::Tree value, std::string_view alias);

/// Return a query node as a table in a FROM, under an alias.
/// @param node The query node.
/// @param alias The alias.
/// @return The subquery.
[[nodiscard]] duckdb::unique_ptr<duckdb::TableRef>
subquery(duckdb::unique_ptr<duckdb::QueryNode> node, std::string_view alias);

/// Return a select of items from a table.
/// @param items The items, in order.
/// @param from The table.
/// @return The select.
[[nodiscard]] duckdb::unique_ptr<duckdb::SelectNode>
select(std::vector<expr::Tree> items, duckdb::unique_ptr<duckdb::TableRef> from);

/// Return a stage of a query node, `MATERIALIZED` when asked, so it is
/// computed once (a one-row stage).
/// @param node The query node.
/// @param materialized Whether it is `MATERIALIZED`.
/// @return The stage.
[[nodiscard]] duckdb::unique_ptr<duckdb::CommonTableExpressionInfo>
stage_of(duckdb::unique_ptr<duckdb::QueryNode> node, bool materialized);

/// One output of a step at a stage: the column it comes from, its label
/// (empty for the column itself, or a column passed through), the column's
/// place among the stage's inputs, and whether its label is a category's
/// name, so an empty one is created as `<column>_` (`step::Output::category`).
struct Named {
    std::string column;
    std::string label;
    std::size_t place;
    bool category = false;
};

/// Return the names of a stage's outputs (ADR 0035): a column passed
/// through or replaced keeps its name, never renamed; a created column is
/// `<column>_<label>`, and one whose name clashes, compared without regard
/// to case, with any other is numbered `_2`, `_3`, … (the first such name
/// free), created columns taken by their column's place, then in the sorted
/// order of their labels.
/// @param outputs The outputs, in the stage's order.
/// @param placed The step giving them.
/// @return Their names, in the same order.
/// @throws core::StepError When the step gives one column itself twice.
[[nodiscard]] std::vector<std::string> output_names(const std::vector<Named> &outputs,
                                                    const Placed &placed);

/// Refuse a marker in what `to_apply` gives: markers are learned, never
/// applied, so one there is a bug.
/// @param tree The expression.
/// @param placed The step that gave it.
/// @throws core::Error When the tree holds a marker.
void refuse_markers(const duckdb::ParsedExpression &tree, const Placed &placed);

/// The exact quantiles of one learn stage (ADR 0078, sort.cpp): every
/// quantile marker `__sqlearn_quantile(x, q, method)` the stage holds learned
/// by one sort of the present values of each distinct `x`, tagged, one window
/// with no partition, gathered into one list `qs` in a one-row stage
/// `<stage>_quantile`. Built from the markers of one stage over the frame it
/// reads, so a level of aggregates may have a sort of its own.
class Sort {
public:
    /// Begin with none.
    /// @param placed The step learning.
    /// @param stage The stage the quantiles are learned for: their stage is
    ///     `<stage>_quantile`.
    Sort(const Placed &placed, std::string stage);

    /// Take one quantile marker, its shape already checked (three arguments:
    /// the value sorted, `q`, the method).
    /// @param node The marker's call.
    /// @param in_aggregate Whether it is inside an aggregate, so read on
    ///     every row.
    /// @return Its read: `qs[i + 1]` of the quantile stage, `i` its place
    ///     among the stage's distinct quantiles, by `any_value` outside an
    ///     aggregate.
    /// @throws core::StepError For a method other than `'linear'` and
    ///     `'averaged_inverted_cdf'`.
    [[nodiscard]] expr::Tree read(const duckdb::ParsedExpression &node, bool in_aggregate);

    /// Return whether no marker was taken.
    [[nodiscard]] bool empty() const { return asked_.empty(); }

    /// Return the one-row stage holding the quantiles, which the stage
    /// learning them joins.
    [[nodiscard]] const std::string &stage() const { return stage_; }

    /// Return the read of the data the sort makes.
    /// @return Its one-row stage and "the exact quantiles' sort".
    [[nodiscard]] Read pass() const;

    /// Add the sort's stages to a CTE map: the tagged values, their counts,
    /// the ranks asked, and the one-row quantile stage.
    /// @param ctes The map.
    /// @param frame The data the sorted values read.
    /// @param below The one-row stages the values may read (a level's
    ///     below it), cross-joined to the frame; none for a stage alone.
    void add(duckdb::CommonTableExpressionMap &ctes, const Frame &frame,
             const std::vector<std::string> &below = {}) const;

private:
    /// One quantile asked: its sorted value's tag, `q`, and its method's
    /// code (0 linear, 1 averaged_inverted_cdf).
    struct Asked {
        std::size_t tag;
        expr::Tree q;
        std::int32_t code;
    };

    const Placed *placed_;
    std::string stage_;
    std::vector<expr::Tree> sorted_;
    std::vector<Asked> asked_;
};

/// The modes of one learn stage (ADR 0078, mode.cpp, the old `_mode_ctes`):
/// every mode marker `__sqlearn_mode(x)` the stage holds learned by counting
/// each present value of each distinct `x` (`GROUP BY`, which spills to disk)
/// and keeping the most frequent, the smallest of a tie, in its own type,
/// gathered into a one-row stage `<stage>_mode`, one column `m0`, `m1`, … a
/// distinct `x`. Built from the markers of one stage over the frame it
/// reads, so a level of aggregates may have its own, the one-row stages
/// below it joined in.
class Mode {
public:
    /// Begin with none.
    /// @param stage The stage the modes are learned for: their stage is
    ///     `<stage>_mode`.
    explicit Mode(std::string stage);

    /// Take one mode marker, its shape already checked (one argument).
    /// @param node The marker's call.
    /// @param in_aggregate Whether it is inside an aggregate, so read on
    ///     every row.
    /// @return Its read: the mode stage's column of its argument (`m0` for
    ///     the stage's first distinct argument, `m1` for the next, …), by
    ///     `any_value` outside an aggregate.
    [[nodiscard]] expr::Tree read(const duckdb::ParsedExpression &node, bool in_aggregate);

    /// Return whether no marker was taken.
    [[nodiscard]] bool empty() const { return arguments_.empty(); }

    /// Return the one-row stage holding the modes, which the stage learning
    /// them joins.
    [[nodiscard]] const std::string &stage() const { return stage_; }

    /// Return the read of the data the counts make.
    /// @return Its one-row stage and "the mode's counts".
    [[nodiscard]] Read pass() const;

    /// Add the mode stage to a CTE map.
    /// @param ctes The map.
    /// @param frame The data the counted values read.
    /// @param below The one-row stages the values may read (a level's
    ///     below it), cross-joined to the frame; none for a stage alone.
    void add(duckdb::CommonTableExpressionMap &ctes, const Frame &frame,
             const std::vector<std::string> &below = {}) const;

private:
    std::string stage_;
    std::vector<expr::Tree> arguments_;
};

/// The standard deviations and variances of one level of a learn stage
/// (ADR 0078): each distinct argument learned once, in two one-row stages,
/// `<stage>_mean`, the compensated mean of its present values, then
/// `<stage>_var`, the compensated mean of their squared distance to it,
/// exactly 0 when every value is the same. A variance reads that column, a
/// standard deviation its square root.
class Passes {
public:
    /// Begin with none.
    /// @param stage The stage the passes are learned for: theirs are
    ///     `<stage>_mean` and `<stage>_var`.
    explicit Passes(std::string stage);

    /// Take one standard deviation or variance marker, its shape already
    /// checked (one argument).
    /// @param node The marker's call.
    /// @param in_aggregate Whether it is inside an aggregate, so read on
    ///     every row.
    /// @return Its read: its column of the second pass, the square root's for
    ///     a standard deviation, by `any_value` outside an aggregate.
    [[nodiscard]] expr::Tree read(const duckdb::ParsedExpression &node, bool in_aggregate);

    /// Return whether no marker was taken.
    [[nodiscard]] bool empty() const { return arguments_.empty(); }

    /// Return the stage of the second pass, which the stage learning them
    /// joins.
    [[nodiscard]] std::string var_stage() const;

    /// Return the read of the data the second pass makes; the first, the
    /// compensated mean, is counted as its level's own read (the learn
    /// stage's, for level 1).
    /// @return The second pass's stage and "the standard deviation's second
    ///     pass".
    [[nodiscard]] Read pass() const;

    /// Add the two stages to a CTE map.
    /// @param ctes The map.
    /// @param frame The data the arguments read.
    /// @param below The one-row stages the arguments may read (a level's
    ///     below it), cross-joined to the frame; none for a stage alone.
    void add(duckdb::CommonTableExpressionMap &ctes, const Frame &frame,
             const std::vector<std::string> &below = {}) const;

private:
    std::string stage_;
    std::vector<expr::Tree> arguments_;
};

/// The levels of one learn stage (ADR 0078, levels.cpp). An aggregate's
/// level is 1 when its argument holds none, else one more than the highest
/// inside it. Each marker (`sq.agg`'s quantiles, modes, standard deviations
/// and variances) anywhere in a learned value, and each aggregate inside
/// another, is learned in its level's one-row stages and replaced by a
/// reference to them; an aggregate not inside another stays in the learn
/// stage, which reads every level. Level 1's stages are named after the learn
/// stage (`lNN_<name>_quantile`, `_mode`, `_mean`, `_var`, `_plain`), level
/// `k`'s after `lNN_<name>_l<k>`; each reads the step's frame cross-joined
/// with the one-row stages of the levels below that its values read, so an
/// inner value is complete before an outer argument is computed on any row.
/// An aggregate is known by DuckDB's own catalogue.
class Levels {
public:
    /// Begin with none.
    /// @param context The connection's context: its catalogue tells which
    ///     functions are aggregates.
    /// @param placed The step learning.
    /// @param stage The step's learn stage.
    Levels(duckdb::ClientContext &context, const Placed &placed, std::string stage);

    /// Take a learned value: each marker, and each aggregate inside another,
    /// placed in its level and replaced by its read, a reference to its
    /// level's one-row stage, per row inside an aggregate and once
    /// (`any_value`) outside one. The tree is walked with an explicit stack
    /// (ADR 0098).
    /// @param value The learned value, changed in place.
    /// @throws core::StepError For a marker not learned yet (the target's
    ///     statistics), an aggregate inside it, or a marker not as sq.agg
    ///     builds it.
    /// @throws duckdb::InterruptException When the connection was
    ///     interrupted during the catalogue's lookup.
    void take(expr::Tree &value);

    /// Return the reads of the data the learn stage and its levels make:
    /// the learn stage's first, "the learn stage" or, when a value in it
    /// nests aggregates `k` deep, "level <k> of nested aggregates"; then
    /// each level's, the lowest first: its plain aggregates' ("level <k> of
    /// nested aggregates"), its standard deviations' second pass, its sort
    /// and its modes' counts.
    /// @return The reads, in that order.
    [[nodiscard]] std::vector<Read> passes() const;

    /// Add every level's stages to a CTE map, the lowest level first.
    /// @param ctes The map.
    /// @param frame The data the step reads.
    /// @return The one-row stages, which the learn stage joins.
    [[nodiscard]] std::vector<std::string> add(duckdb::CommonTableExpressionMap &ctes,
                                               const Frame &frame) const;

private:
    /// One level's stages: its sort, modes and passes, its plain aggregates
    /// (each an aggregate inside another, `p0`, `p1`, … of `<base>_plain`),
    /// and the one-row stages below it that its values read.
    struct Level {
        std::string base;
        Sort sort;
        Mode mode;
        Passes passes;
        std::vector<expr::Tree> plain;
        std::vector<std::string> reads;
    };

    /// Return level `k`, from 1, made when first asked for.
    Level &level(std::size_t k);

    /// Return whether a function is an aggregate, by DuckDB's catalogue.
    [[nodiscard]] bool aggregate(const duckdb::ParsedExpression &function);

    /// Return whether a tree holds an aggregate or a marker anywhere.
    [[nodiscard]] bool holds_aggregate(const duckdb::ParsedExpression &tree);

    /// Refuse a marker sqlearn does not learn yet, or one not as sq.agg
    /// builds it, before its arguments are walked.
    void refuse(const duckdb::ParsedExpression &node, std::string_view marker);

    /// Refuse a marker not learned here before its arguments are walked, and
    /// return the children the walk visits: a quantile's value sorted alone,
    /// every child of any other node.
    [[nodiscard]] std::vector<expr::Tree *> open(duckdb::ParsedExpression &node,
                                                 std::optional<std::string_view> marker);

    /// Place an aggregate or marker, its arguments already placed, in level
    /// `k`, and return its read.
    [[nodiscard]] expr::Tree place(expr::Tree &node, std::optional<std::string_view> marker,
                                   std::size_t k, bool in_aggregate);

    duckdb::ClientContext *context_;
    const Placed *placed_;
    std::string stage_;
    std::deque<Level> levels_;
    std::unordered_map<std::string, bool> aggregates_;
    std::unordered_set<std::string> rows_;
    /// The deepest nesting of aggregates in a value taken, 1 for one not
    /// nested.
    std::size_t top_ = 0;
};

/// What a step learns, by column: what `to_learn` gave for each column it
/// reads, empty for a step that learns nothing.
using ToLearn = std::vector<step::Learns>;

/// One learned value's place in a learn stage: its column, its name, and
/// whether its step keeps it to itself (step::Learn::hidden).
struct Slot {
    std::string column;
    std::string name;
    bool hidden = false;
};

/// A step's learn stage: where its values are, and the reads of the data it
/// makes.
struct LearnStage {
    std::vector<Slot> slots;
    std::vector<Read> passes;
};

/// The stages of a chain as they are built, in order.
class Stages {
public:
    /// Begin with the input's stage.
    /// @param input The chain's input.
    /// @param context The connection's context, for a chain that learns; null
    ///     for one that only applies.
    Stages(const Input &input, duckdb::ClientContext *context);

    /// Add a step's learn stage, when it learns anything: one row, each value
    /// `v<k>` and the rows `n`, `MATERIALIZED` so it is computed once, after
    /// the stages of its standard deviations, variances, quantiles and modes.
    /// @param placed The step.
    /// @param learning What it learns, by column.
    /// @return Each value's place, in slot order, and the reads of the data
    ///     its stages make; none when it has no stage.
    std::optional<LearnStage> learn(const Placed &placed, const ToLearn &learning);

    /// Add a step's data stage, its output: each column it reads replaced by
    /// what `to_apply` gives, and every other column passed through, in their
    /// order.
    /// @param placed The step.
    /// @param learned A column's learned values, by its index among the
    ///     columns the step reads.
    /// @param join The learn stage the data stage reads, if any.
    void apply(const Placed &placed, const std::function<step::Learned(std::size_t)> &learned,
               const std::optional<std::string> &join);

    /// Add a stage for a step not applied, passing on the columns it leaves
    /// to the steps after it in their order: every column but those it takes
    /// away once it applies.
    /// @param placed The step.
    /// @param gone The columns it takes away.
    void pass_on(const Placed &placed, const std::vector<std::string> &gone);

    /// Return the data the next step reads.
    [[nodiscard]] const Frame &frame() const { return frame_; }

    /// Return how many stages are built, to bind those added after.
    [[nodiscard]] std::size_t mark() const { return ctes_.map.size(); }

    /// Return the columns of the last data stage, bound alone: the stages
    /// added since a mark, over a stand-in of the data before them (no row,
    /// each column a typed NULL), so the stages before are never bound
    /// again.
    /// @param con The connection to bind on.
    /// @param before The data the stages read.
    /// @param schema Its columns, as `before.names` holds them.
    /// @param mark The mark taken before the stages were added.
    /// @param placed The step that added them, named by a refusal.
    /// @return The last data stage's columns, by its names.
    /// @throws core::StepError When DuckDB refuses the stages.
    [[nodiscard]] step::Schema bind(duckdb::Connection &con, const Frame &before,
                                    const step::Schema &schema, std::size_t mark,
                                    const Placed &placed) const;

    /// Return a statement over the stages built: a copy of them, then a
    /// select.
    /// @param select The select reading them.
    /// @return The statement.
    [[nodiscard]] duckdb::unique_ptr<duckdb::SelectStatement>
    statement(duckdb::unique_ptr<duckdb::SelectNode> select) const;

private:
    duckdb::ClientContext *context_;
    duckdb::CommonTableExpressionMap ctes_;
    Frame frame_;
};

/// Return the first column a step reads that does not reach it.
/// @param placed The step.
/// @return The column, or none.
[[nodiscard]] std::optional<std::string> missing_of(const Placed &placed);

/// Refuse a column a step reads that does not reach it.
/// @param placed The step.
/// @throws core::StepError Naming the column, the columns reaching the step,
///     the step and its position.
void refuse_missing(const Placed &placed);

/// Return a column's learned values, written in as constants.
/// @param values What its step learned.
/// @param column The column.
/// @param as_values Whether `to_apply` takes them as values: a dynamic
///     step's (`step::Learned::constants`).
/// @return Its values; none for a column, or a step, that learned nothing.
[[nodiscard]] step::Learned constants_of(const step::Values &values, const std::string &column,
                                         bool as_values = false);

/// Return what a step learns over the columns it reads.
/// @param placed The step.
/// @return What `to_learn` gives for each column it reads.
[[nodiscard]] ToLearn learning_of(const Placed &placed);

} // namespace sq::compose::detail
