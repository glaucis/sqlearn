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
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/insertion_order_preserving_map.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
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
#include <exception>
#include <functional>
#include <new>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace sq::compose::detail {

/// Throw a `StepError` again under a step's name and position, keeping
/// what it carries nested (the `step::Raised` of a step's own method, its
/// cause), so the bindings still chain it.
/// @param error The error.
/// @param placed The step.
[[noreturn]] void replace_step(const core::StepError &error, const Placed &placed);

/// Call one of a step's own methods, so a `StepError` it raises names the
/// step and its position in the chain, which the step itself does not know,
/// and so does an exception its own code raised (`step::Raised`, the
/// original nested as the error's cause).
/// @param placed The step.
/// @param call The call.
/// @return What the call returns.
template <class Call> auto as_step(const Placed &placed, const Call &call) -> decltype(call()) {
    try {
        return call();
    } catch (const core::StepError &error) {
        replace_step(error, placed);
    } catch (const step::NeedsLearned &needs) {
        step::refuse_declared_static(placed.name, placed.position, needs);
    } catch (const step::Nondeterministic &) {
        step::refuse_nondeterministic(placed.name, placed.position);
    } catch (const step::Raised &raised) {
        step::refuse_raised(placed.name, placed.position, raised);
    }
}

/// Run a step's method whose failure is not raised (an inspection, or a
/// trial whose failure says the step waits or is dynamic), letting through
/// what stops the work itself and sqlearn's own bugs.
/// @param call The call.
/// @return What it returns, or nothing when the step refused: a
///     `core::UserError` (a `StepError` among them), a `step::Raised`, a
///     `step::NeedsLearned`, or DuckDB's refusal of what the step built.
/// @throws duckdb::InterruptException When the connection is interrupted.
/// @throws core::Stop When the method was stopped (the user's interrupt).
/// @throws std::bad_alloc When memory ran out.
/// @throws core::Error For a bug of sqlearn's (a `PreconditionError`
///     among them), never read as the step's refusal.
template <class Call> auto unless_refused(const Call &call) -> std::optional<decltype(call())> {
    try {
        return call();
    } catch (const duckdb::InterruptException &) {
        throw;
    } catch (const core::Stop &) {
        throw;
    } catch (const std::bad_alloc &) {
        throw;
    } catch (const core::Error &) {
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
    /// For a step's data stage, each column's source: the column the step
    /// read that `to_apply` made it from, or nothing for a column passed
    /// through or kept; empty for any other stage.
    std::vector<std::optional<std::string>> from;
};

/// One read of the data a learn stage makes: the stage reading, and why
/// (compose::Pass's reasons).
struct Read {
    std::string stage;
    std::string reason;
};

/// Point each unqualified reference to a column of a frame at the stage's
/// column, walking the tree with an explicit stack (ADR 0098). In a
/// lambda's body a name of its parameters, or of an enclosing lambda's, is
/// the parameter, compared without regard to case as DuckDB does, and kept;
/// every other name is pointed. A lambda whose left side is no list of
/// parameters (JSON's `->`) has both sides pointed.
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

/// Give a step's created outputs the names they took at learn (#128),
/// each matched by `<column>_<label>`, in order among equal ones; an output
/// learn did not make keeps the naming rule's name, numbered past every
/// other.
/// @param outputs The stage's outputs.
/// @param names Their names as the naming rule gives them here.
/// @param learned The step's created names at learn.
/// @param placed The step.
/// @return The names, in the same order.
/// @throws core::StepError When the data reaching the step holds a column
///     named as one of its learned outputs.
[[nodiscard]] std::vector<std::string> kept_names(const std::vector<Named> &outputs,
                                                  std::vector<std::string> names,
                                                  const CreatedNames &learned,
                                                  const Placed &placed);

/// Refuse an aggregate in what `to_apply` gives (#126): `to_apply` applies a
/// step to each row, so an aggregate there is a learn in disguise, which
/// would collapse the rows to one. A call is an aggregate when DuckDB's
/// catalogue says so, never by its text; a window function, or an aggregate
/// inside one, inside a subquery or inside a lambda, is left to DuckDB.
/// @param tree The expression.
/// @param placed The step that gave it.
/// @param context The connection's context, for the catalogue.
/// @param known The calls already looked up, by qualified name.
/// @throws core::StepError When the tree holds an aggregate.
/// @throws duckdb::InterruptException When an interrupt is pending.
void refuse_aggregates(const duckdb::ParsedExpression &tree, const Placed &placed,
                       duckdb::ClientContext &context,
                       std::unordered_map<std::string, bool> &known);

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

    /// Return the read of the data the tally makes before the sort: the
    /// count of each sorted value's present values, from which each one's
    /// ranks are found.
    /// @return Its stage and "the exact quantiles' counts".
    [[nodiscard]] Read tally() const;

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

    /// Return the stage of the first pass, the compensated means, which
    /// reads the data with the aggregates beside it.
    [[nodiscard]] std::string mean_stage() const;

    /// Return the stage of the second pass, which the stage learning them
    /// joins.
    [[nodiscard]] std::string var_stage() const;

    /// Return the read of the data the second pass makes; the first pass's
    /// is its level's (Levels::passes).
    /// @return The second pass's stage and "the standard deviation's second
    ///     pass".
    [[nodiscard]] Read pass() const;

    /// Add the two stages to a CTE map.
    /// @param ctes The map.
    /// @param frame The data the arguments read.
    /// @param below The one-row stages the arguments may read (a level's
    ///     below it), cross-joined to the frame; none for a stage alone.
    /// @param beside Other aggregates of the same read, each aliased, which
    ///     the first pass's stage computes beside its means (a level's plain
    ///     aggregates, the learn stage's folded into it).
    void add(duckdb::CommonTableExpressionMap &ctes, const Frame &frame,
             const std::vector<std::string> &below = {}, std::vector<expr::Tree> beside = {}) const;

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
/// A level's plain aggregates are computed in its first pass's stage when it
/// has one, and the learn stage's own aggregates, when none reads a level's
/// stages on every row, in the lowest level's read (`fold`), so no two
/// stages read the data where one can. An aggregate is known by DuckDB's own
/// catalogue.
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

    /// Fold the learn stage's own aggregates into the lowest level's read of
    /// the data (its first pass's stage, or its plain aggregates'), when
    /// every aggregate of the learn stage reads either the frame alone or
    /// the levels' one-row stages alone and no other reference or window
    /// stands outside them: each aggregate reading the frame is computed
    /// there as `a<k>` and read back as `any_value(<stage>.a<k>)`, so the
    /// learn stage reads no data of its own. Call it once, after every value
    /// is taken and pointed, before `add`.
    /// @param items The learn stage's items, changed in place when folded.
    /// @param frame The data the step reads.
    /// @return The stage the learn stage reads in place of the frame, or
    ///     none when nothing was folded.
    /// @throws duckdb::InterruptException When the connection was
    ///     interrupted during the catalogue's lookup.
    [[nodiscard]] std::optional<std::string> fold(std::span<expr::Tree> items, const Frame &frame);

    /// Return the reads of the data the learn stage and its levels make,
    /// one a stage that reads the data, each with its reason: the learn
    /// stage's ("the learn stage" or, when a value in it nests aggregates
    /// `k` deep, "level <k> of nested aggregates") first, unless folded into
    /// a level's read, which then carries that reason; then each level's,
    /// the lowest first: its first read (its first pass's stage when it has
    /// one, its plain aggregates' else), "level <k> of nested aggregates"
    /// when it computes plain aggregates, else "the standard deviation's
    /// first pass"; its second pass; its sort's tally ("the exact quantiles'
    /// counts") and sort; and its modes' counts.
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

    /// Return the stage of a level that reads the data for its aggregates:
    /// its first pass's, or its plain aggregates'.
    [[nodiscard]] static std::string first_read(const Level &level);

    /// Return "level <k> of nested aggregates".
    [[nodiscard]] static std::string nested(std::size_t k);

    /// Return why the learn stage reads the data: "the learn stage", or
    /// the level its values nest to.
    [[nodiscard]] std::string learn_reason() const;

    /// Return why level `k` (from 0) reads the data for its aggregates.
    [[nodiscard]] std::string first_reason(std::size_t k) const;

    /// Return whether a node is a reference to a level's one-row stage.
    [[nodiscard]] bool reads_row(const duckdb::ParsedExpression &node) const;

    /// Return whether an aggregate of the learn stage reads the frame alone
    /// (true) or the one-row stages alone (false); none when it reads both.
    [[nodiscard]] std::optional<bool> reads_frame_alone(const duckdb::ParsedExpression &aggregate,
                                                        const Frame &frame) const;

    /// Return the learn stage's aggregates that read the frame alone, or
    /// none when the learn stage cannot be folded (Levels::fold).
    [[nodiscard]] std::optional<std::vector<expr::Tree *>> foldable(std::span<expr::Tree> items,
                                                                    const Frame &frame);

    /// Return what level `k`'s read of the data computes beside its first
    /// pass: its plain aggregates (`p0`, `p1`, …), then the learn stage's folded in.
    [[nodiscard]] std::vector<expr::Tree> first_items(std::size_t k, const Frame &frame) const;

    /// Add level `k`'s read of the data for its aggregates to a CTE map.
    /// @return Its plain aggregates' one-row stage, or empty when it has
    ///     none.
    [[nodiscard]] std::string add_first(duckdb::CommonTableExpressionMap &ctes, std::size_t k,
                                        const Frame &frame) const;

    duckdb::ClientContext *context_;
    const Placed *placed_;
    std::string stage_;
    std::deque<Level> levels_;
    /// The learn stage's aggregates folded into a level's read, each
    /// aliased `a<k>`, and the level's index; none when not folded.
    std::vector<expr::Tree> folded_;
    std::optional<std::size_t> fold_level_;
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

/// Return the levels DuckDB plans beyond a statement's stages.
/// @return Them.
[[nodiscard]] std::size_t levels_beyond_stages();

/// Count the depth of each stage of a map not counted yet: one more than
/// the deepest stage it reads, two when it joins, the first (the input's
/// own query) one.
/// @param ctes The stages, in the order they were added.
/// @param depths Each stage's depth; those not counted yet are added.
/// @param counted How many of `ctes` are counted; moved past them.
void count_depths(const duckdb::CommonTableExpressionMap &ctes,
                  duckdb::identifier_map_t<std::size_t> &depths, std::size_t &counted);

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
    /// @param answers The step's answers kept (`Answers`): a column found
    ///     there is not asked again, a column asked is added; on return it
    ///     holds the answers of the columns this stage applied, in order.
    ///     None asks `to_apply` for every column and keeps nothing.
    void apply(const Placed &placed, const std::function<step::Learned(std::size_t)> &learned,
               const std::optional<std::string> &join, Answers *answers = nullptr);

    /// Add a stage for a step not applied, passing on the columns it leaves
    /// to the steps after it in their order: every column but those it takes
    /// away once it applies.
    /// @param placed The step.
    /// @param gone The columns it takes away.
    void pass_on(const Placed &placed, const std::vector<std::string> &gone);

    /// Ask each user's step declared dynamic its stand-ins twice before it
    /// first answers real values in `apply` (`check_dynamic`), only where
    /// answers are kept: at learn, never at apply.
    /// @param memory The session's inspections; null asks none.
    void ask_dynamic(Inspections *memory) { ask_dynamic_ = memory; }

    /// Return the data the next step reads.
    [[nodiscard]] const Frame &frame() const { return frame_; }

    /// Return the columns the last data stage's step created: each its name
    /// before numbering (`<column>_<label>`) and the name it took.
    [[nodiscard]] const CreatedNames &created() const { return created_; }

    /// Name the next data stage's created outputs as at learn
    /// (`kept_names`), or by the naming rule alone.
    /// @param learned The step's created names at learn; null for none.
    void name_as(const CreatedNames *learned) { learned_names_ = learned; }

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
    /// Return a user's step's answer to one column's real values in `apply`
    /// (answers kept); before a dynamic step's first, once a stage, ask it
    /// its stand-ins twice (`check_dynamic`, #126), when `ask_dynamic` gave
    /// the session's inspections.
    /// @param placed The step.
    /// @param field The column.
    /// @param values Its learned values.
    /// @param repeated Whether this stage asked already; set when it asks.
    /// @return What `to_apply` gave.
    /// @throws step::Nondeterministic When the same stand-ins gave two
    ///     answers.
    step::Applied real_answer(const Placed &placed, const step::Field &field,
                              const step::Learned &values, bool &repeated) const;

    /// Refuse what an output of `to_apply` may not hold: a marker
    /// (`refuse_markers`) or an aggregate (`refuse_aggregates`, when the
    /// stages have a context).
    /// @param output The output's expression.
    /// @param placed The step that gave it.
    void refuse_in_output(const duckdb::ParsedExpression &output, const Placed &placed);

    /// Return a data stage's output names (`output_names`), each created
    /// one as at learn when the stage was named so (`name_as`,
    /// `kept_names`), keeping its created columns (`created`).
    /// @param named The stage's outputs.
    /// @param placed The step.
    /// @return The names, in order.
    std::vector<std::string> stage_names(const std::vector<Named> &named, const Placed &placed);

    /// Refuse the stage just added when the statement would be deeper than
    /// DuckDB binds: past its `max_expression_depth`, or past what this
    /// thread's stack takes (#132; ADR 0103). The depth is sqlearn's own
    /// count, never DuckDB's text: a stage is one level deeper than the
    /// deepest stage it reads, two when it joins (a projection over a
    /// join), as DuckDB plans it.
    /// @param placed The step whose stage was added.
    /// @param stage The stage.
    /// @throws core::StepError Naming the step, the limit and the fixes.
    void refuse_deep(const Placed &placed, const std::string &stage);

    duckdb::ClientContext *context_;
    /// Where a declared dynamic step's repeat is remembered (`ask_dynamic`).
    Inspections *ask_dynamic_ = nullptr;
    duckdb::CommonTableExpressionMap ctes_;
    /// Each stage's depth (`refuse_deep`), and how many stages of `ctes_`
    /// are counted.
    duckdb::identifier_map_t<std::size_t> depths_;
    std::size_t counted_ = 0;
    /// The stack left to the thread building the stages, read once
    /// (`refuse_deep`).
    std::optional<std::size_t> stack_left_;
    bool stack_read_ = false;
    Frame frame_;
    /// Each call `to_apply` gave, by qualified name: whether it is an
    /// aggregate (`refuse_aggregates`).
    std::unordered_map<std::string, bool> aggregates_;
    /// The last data stage's created columns (`created`).
    CreatedNames created_;
    /// The next data stage's step's created names at learn (`name_as`).
    const CreatedNames *learned_names_ = nullptr;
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

/// Return the name of a learn stage's column holding one value, the planner's
/// and the compositor's alike.
/// @param slot The value's index in the stage.
/// @return `v0`, `v1`, ….
[[nodiscard]] std::string value_slot(std::size_t slot);

/// Return the columns a step reads from the columns reaching it, each under
/// the spelling the data has: DuckDB finds a column whatever the case it is
/// asked in, so a step naming `Age` where the data holds `age` reads `age`.
/// A name no column matches is left as the step gave it.
/// @param step The step.
/// @param schema The columns reaching it.
/// @param unmatched Also list each name the step's `cols` gives that no
///     column matches, so a caller that applies refuses it as a column that
///     does not reach the step (a name is never dropped in silence).
/// @return `step.inputs(schema)`, spelt as the data does.
[[nodiscard]] std::vector<std::string> inputs_in(const step::Step &step, const step::Schema &schema,
                                                 bool unmatched = false);

/// Return whether a step's learning holds any value, so it has a learn stage.
/// @param learning What `to_learn` gave for each column the step reads.
/// @return True when any column learns a value.
[[nodiscard]] bool has_values(const ToLearn &learning);

/// Refuse what is wrong with a step before anything is planned or built:
/// both kinds declared, a suffix without keep, a setting of its own that
/// contradicts another. Learning and applying refuse in this one order.
/// @param placed The step, at its position.
/// @throws core::StepError Naming the step and its position.
void refuse_settings(const Placed &placed);

/// Return what a step learns over the columns it reads.
/// @param placed The step.
/// @return What `to_learn` gives for each column it reads.
[[nodiscard]] ToLearn learning_of(const Placed &placed);

/// One set of stand-ins for a step's learned values while it is inspected
/// (#126 G7): for each slot, in `to_learn`'s order, its constant, or nothing
/// for a reference into the inspection's learn stage (`"learn"."v<k>"`).
using StandIns = std::vector<std::optional<duckdb::Value>>;

/// Return the types a step's learned values bind to on one column: its
/// learn stage built over a stand-in of every column reaching it (no row,
/// each a typed NULL), so an aggregate over another column binds as when the
/// chain learns, and bound, never run, so no input row is read. Binding may
/// still do what DuckDB's binder does with a user's aggregate: sniff a file
/// it names, or resolve a Python variable through a replacement scan.
/// @param step The step.
/// @param x The column, among `reaching` (added when not).
/// @param reaching The columns reaching it.
/// @param learns What `to_learn` gave for `x`.
/// @param context The connection's context.
/// @return Each slot's type, in order; nothing when DuckDB does not bind
///     them or the step refuses the column.
/// @throws duckdb::InterruptException When the connection is interrupted.
/// @throws std::bad_alloc When memory ran out.
/// @throws core::Error For a bug of sqlearn's.
[[nodiscard]] std::optional<std::vector<duckdb::LogicalType>>
learned_types(const step::Step &step, const step::Field &x, const step::Schema &reaching,
              const step::Learns &learns, duckdb::ClientContext &context);

/// Return a typed constant a slot, of each type given: a small integer
/// cast to it, else a text cast to it (a date, a time, an interval, a
/// UUID), an empty list for a LIST, else the type's NULL; distinct between
/// slots where the type allows.
/// @param types The types, in slot order.
/// @return The constants.
[[nodiscard]] StandIns typed_stand_ins(std::span<const duckdb::LogicalType> types);

/// Ask a step's `to_apply` with a set of stand-ins.
/// @param step The step.
/// @param x The column.
/// @param slots Each learned name and its slot.
/// @param set The stand-ins, one a slot.
/// @param read Where to write whether it read a learned value
///     (`step::Learned::was_read`), when it returns; none for none.
/// @return What `to_apply` gave.
[[nodiscard]] step::Applied asked(const step::Step &step, const step::Field &x,
                                  std::span<const std::pair<std::string, std::string>> slots,
                                  const StandIns &set, bool *read = nullptr);

/// Return whether two answers of `to_apply`, each given its own set of
/// stand-ins, are one output: each answer's references to a slot the other
/// set holds a constant for are read as that constant, then both must be
/// one expression or the same outputs (labels, categories, count, order),
/// each the same tree. Trees are walked side by side with an explicit stack
/// (ADR 0098), every node of one class, expression type and alias with as
/// many children; then DuckDB's own `Equals` compares each node's own parts
/// (a function's name, a cast's type, a literal by its kind and text), on
/// trees already of one shape. Never compared as text; a tree `Equals`
/// refuses is not the same. A reference inside a subquery is not reached by
/// the walk, so it is not read as its constant: such a step is never the
/// same (a false dynamic, which costs a run, never a wrong answer).
/// @param first One answer.
/// @param first_set Its stand-ins.
/// @param second The other.
/// @param second_set Its stand-ins, as many as the first's.
/// @return Whether they are one output.
[[nodiscard]] bool same_output(const step::Applied &first, const StandIns &first_set,
                               const step::Applied &second, const StandIns &second_set);

/// How a step's `to_apply` answered references and constants.
enum class Compared : std::uint8_t {
    same,      ///< One output (`same_output`).
    different, ///< Not one output.
    failed,    ///< A call threw: nothing is shown either way.
};

/// A comparison, and the learned value that changes the answer when asked
/// and different.
struct Comparison {
    Compared is;
    std::string changed;
    /// The answer to the constants, when they were asked and it returned.
    std::optional<step::Applied> answer;
    /// What the failed call threw (`failed`), for a caller that raises it.
    std::exception_ptr failure;
};

/// Ask a step's `to_apply` on a column with references to its learned
/// values, then with constants, and compare the answers (`same_output`).
/// The reusable check: an inspection gives typed stand-ins, learning the
/// real values.
/// @param step The step.
/// @param x The column.
/// @param slots Each learned name and its slot.
/// @param constants One constant a slot.
/// @param one_expression Count outputs back (a mapping, pairs) under the
///     references as different, without the second call.
/// @param name Find, after a difference, the first value whose constant
///     alone changes the answer (one more call a value), else the first.
/// @param given The answer to the references already given, its references
///     read as the inspection's (`as_inspected`), so it is not asked again;
///     none asks it.
/// @return The comparison; a step learning nothing is asked once and the
///     same.
/// @throws duckdb::InterruptException When the connection is interrupted.
/// @throws core::Stop When the step's method was stopped.
/// @throws std::bad_alloc When memory ran out.
/// @throws core::Error For a bug of sqlearn's.
[[nodiscard]] Comparison compare_sets(const step::Step &step, const step::Field &x,
                                      std::span<const std::pair<std::string, std::string>> slots,
                                      const StandIns &constants, bool one_expression, bool name,
                                      const step::Applied *given = nullptr);

/// Return an answer of `to_apply` built on references into a learn stage,
/// each reference read as the inspection's (`"learn"."v<k>"`), so
/// `same_output` compares it with an answer to stand-ins.
/// @param applied The answer.
/// @param stage The learn stage.
/// @param slots The stage's slots the column's values hold, in order: the
///     k-th read as `v<k>`.
/// @return A copy, its references so read.
[[nodiscard]] step::Applied as_inspected(const step::Applied &applied, std::string_view stage,
                                         std::span<const std::string> slots);

} // namespace sq::compose::detail
