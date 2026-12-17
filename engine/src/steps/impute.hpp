/// @file
/// The imputer, `sq.impute` and its shortcuts (spec §4.6 of
/// docs/specs/native-engine-g3-steps.md; the old `Impute` without its
/// indicator, which is Part 3's): the missing values of each column (NULL,
/// and NaN in a FLOAT or DOUBLE column alone) are replaced by a fill value,
/// learned with an aggregate (the median, the mean, the mode...) or given as
/// a constant, one for every column or one a column (a dict). Filled by an
/// aggregate of numbers or by a number, a column comes out DOUBLE, as
/// scikit-learn returns floats; filled by text, a date, a bool, a timestamp,
/// the mode, `min` or `max`, it keeps its type, an ENUM included.
#pragma once

#include "agg/agg.hpp"
#include "select/select.hpp"
#include "step/step.hpp"
#include "steps/scale.hpp"

#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"

#include <optional>
#include <span>
#include <string>
#include <utility>
#include <vector>

namespace sq::steps {

/// A fill value as the user gave it, classified by the bindings.
struct GivenFill {
    /// What it is.
    enum class Is : unsigned char {
        /// None: the values are left missing.
        none,
        /// An aggregate (`sq.agg.median`, or one of the user's own).
        aggregate,
        /// An expression (`sq.fn.const('unknown')`, or any other).
        expression,
        /// Any other value: a str, a number, a date...
        value,
    };

    /// What it is.
    Is is = Is::value;
    /// The value as the checks read it: a str is text; with its `repr`.
    agg::Given::Item item;
    /// The aggregate, for `Is::aggregate`.
    std::optional<agg::Aggregate> aggregate;
    /// For an expression, the constant it holds; for any other value, the
    /// constant DuckDB makes of it; nothing when there is none.
    std::optional<duckdb::Value> constant;
    /// For an expression, its text, as `str` writes it.
    std::string text;
};

/// A fill value, checked (the old `_resolve`).
struct Fill {
    /// What it is.
    enum class Is : unsigned char {
        /// None: the values are left missing.
        none,
        /// An aggregate, learned from the column.
        aggregate,
        /// A constant.
        constant,
    };

    /// What it is.
    Is is = Is::none;
    /// The aggregate, for `Is::aggregate`.
    std::optional<Part> aggregate;
    /// The constant, for `Is::constant`: of a type a fill value has
    /// (fill_kind).
    duckdb::Value constant = duckdb::Value();
    /// The value as the step prints it: the aggregate's `repr`, the
    /// constant's as given, `sq.fn.const('median')` for a text naming an
    /// aggregate, `None`.
    std::string repr;
    /// Whether it was given as an aggregate's name (`"median"`), so it is
    /// kept as the aggregate of that name.
    bool named = false;
    /// Whether it is a text naming an aggregate, a constant all the same
    /// (`sq.fn.const('median')`, `sq.impute.constant('median')`).
    bool literal = false;
};

/// Return the kind of column a constant fills, as the old `_constant_kind`
/// named it.
/// @param value The constant.
/// @return `numeric`, `text`, `boolean`, `date` or `timestamp`; nothing for
///     a value of any other type, which is no fill value.
[[nodiscard]] std::optional<std::string> fill_kind(const duckdb::Value &value);

/// Return the kind of a column's type, as the old `_column_kind` named it.
/// @param type The column's type.
/// @return `numeric`, `text` (VARCHAR and ENUM), `boolean`, `date`,
///     `timestamp` (any TIMESTAMP), or the type's name for any other.
[[nodiscard]] std::string column_kind(const duckdb::LogicalType &type);

/// Check a fill value as given (the old `_resolve`): None, an aggregate, a
/// built-in aggregate's name, a constant expression, or a str, a number, a
/// bool, a date or a timestamp (any other str is text).
/// @param given The value given.
/// @param constant Whether it was given to `sq.impute.constant`: a str is
///     then text, even one naming an aggregate, and an aggregate is
///     refused.
/// @return The fill value, its aggregate without the user's build (the
///     bindings add it).
/// @throws core::UserError For an expression that is no constant, any other
///     value that is no fill value, or an aggregate given as a constant,
///     with the old messages.
[[nodiscard]] Fill check_fill(const GivenFill &given, bool constant);

/// Refuse a dict of fill values given with `cols=` other than its keys (the
/// old `Impute`'s check).
/// @param keys The dict's keys, in order.
/// @param cols The `cols=` given, read as names; nothing when it is not
///     names (a selector).
/// @param has_cols Whether `cols=` was given.
/// @param dict The dict, as `repr` writes it.
/// @param cols_repr `cols=`, as `repr` writes it.
/// @throws core::UserError When `cols=` was given and is not the keys.
void check_dict_cols(std::span<const std::string> keys,
                     const std::optional<std::vector<std::string>> &cols, bool has_cols,
                     const agg::Repr &dict, const agg::Repr &cols_repr);

/// Fill the missing values of columns with an aggregate learned from each,
/// or a constant. A static step: what it applies is one expression a
/// column, whatever it learned.
class Impute final : public step::Step {
public:
    /// Make the imputer of one fill value.
    /// @param cols The columns to fill; nothing for those the value suits.
    /// @param value The fill value.
    /// @param keep Keep each column and add the filled one beside it.
    /// @param suffix The label of the filled column `keep` adds; nothing for
    ///     the step's name.
    /// @throws core::UserError For a constant of a type no fill value has.
    Impute(std::optional<select::Selector> cols, Fill value, bool keep,
           std::optional<std::string> suffix);

    /// Make the imputer of a fill value a column (a dict).
    /// @param by_column Each column and its fill value, in order.
    /// @param keep Keep each column and add the filled one beside it.
    /// @param suffix The label of the filled column `keep` adds; nothing for
    ///     the step's name.
    /// @throws core::UserError For a constant of a type no fill value has.
    Impute(std::vector<std::pair<std::string, Fill>> by_column, bool keep,
           std::optional<std::string> suffix);

    /// Return the shortcut its settings match (the old `default_name`).
    /// @return `mean`, `median` (exact or approximate) or `mode` for those
    ///     aggregates; `constant` for a constant; `impute` for anything else
    ///     (a dict, another aggregate, None).
    [[nodiscard]] std::string name() const override;

    /// Return the columns to fill, refusing any its value does not suit
    /// (the old `inputs`).
    /// @param schema The columns reaching the step.
    /// @return Those `cols` chooses, or the dict's keys; by default those
    ///     the value suits: numbers for an aggregate of numbers or a number,
    ///     columns of its own kind for any other constant, every column for
    ///     the mode, `min`, `max` or None; every column for an aggregate
    ///     filling none (`count`), to be refused.
    /// @throws core::StepError For a chosen column the value cannot fill,
    ///     or an ENUM column given a text not among its values, with the old
    ///     messages (no position: the compositor names it).
    [[nodiscard]] std::vector<std::string> inputs(const step::Schema &schema) const override;

    /// Return what to learn for a column.
    /// @param x The column.
    /// @return For an aggregate, `value`, it over the column; for an
    ///     aggregate of numbers also, hidden (kept to the step: `after_learn`
    ///     reads it, `.learned` never shows it), `infinite`, infinity where
    ///     the column holds any, else 0. Nothing for a constant or None.
    [[nodiscard]] step::Learns to_learn(const step::Field &x) const override;

    /// Return how to fill a column (the old `_fill`).
    /// @param x The column.
    /// @param learned Its `value`, for an aggregate.
    /// @return `CASE WHEN missing THEN v ELSE x::DOUBLE END` for an aggregate
    ///     of numbers or a number; `CASE WHEN x IS NULL THEN text ELSE x
    ///     END` for a text; `CASE WHEN missing THEN v ELSE x END` otherwise,
    ///     cast back to the column's ENUM for a text or an aggregate keeping
    ///     the type; the column itself for None. Missing is NULL, or NaN in
    ///     a FLOAT or DOUBLE column.
    [[nodiscard]] step::Applied to_apply(const step::Field &x,
                                         const step::Learned &learned) const override;

    /// Refuse what cannot be filled, column by column, at learn: a column
    /// filled by an aggregate every value of which is missing (its `value`
    /// learned as NULL), then one holding infinity, filled by an aggregate
    /// of numbers.
    /// @param values What the step learned, by column.
    /// @throws core::StepError For the first such column (no position: the
    ///     compositor names it).
    void after_learn(const step::Values &values) const override;

    /// Return whether the step learns: when any fill value is an aggregate.
    /// @return True then.
    [[nodiscard]] bool learns() const override;

    /// Return the kind the step declares: static, its one output a column, the filled column, known
    /// before it learns.
    /// @return `step::Kind::stable`.
    [[nodiscard]] std::optional<step::Kind> declared() const override;

    /// Return the `cols` setting, for the planner: nothing when none was
    /// given, so it counts the step as reading every column, though it
    /// chooses those its fill value suits among them.
    /// @return The selector, or nothing.
    [[nodiscard]] std::optional<select::Selector> cols() const override;

    /// Return the `keep` setting.
    /// @return Whether each column is kept beside its filled one.
    [[nodiscard]] bool keep() const override;

    /// Return the `suffix` setting.
    /// @return The label of the filled column `keep` adds, or nothing.
    [[nodiscard]] std::optional<std::string> suffix() const override;

    /// Return the shortest call that rebuilds the step (the old `repr`).
    /// @param settings The settings differing from their defaults, each its
    ///     name and `repr`; `cols`, `keep` and `suffix` are read from them.
    /// @return `sq.impute.<shortcut>(...)` for a shortcut, the constant
    ///     first for `sq.impute.constant`, `sq.impute({...})` for a dict,
    ///     `sq.impute(value=...)` for anything else.
    [[nodiscard]] std::optional<std::string>
    call(std::span<const std::pair<std::string, std::string>> settings) const override;

private:
    /// Return the columns chosen, before their refusals.
    /// @param schema The columns reaching the step.
    /// @return The dict's keys, those `cols` chooses, or those the value
    ///     suits (every column for an aggregate filling none).
    [[nodiscard]] std::vector<std::string> chosen(const step::Schema &schema) const;

    /// Return a column's fill value.
    /// @param column The column.
    /// @return Its fill value.
    [[nodiscard]] const Fill &fill_of(const std::string &column) const;

    std::optional<select::Selector> cols_;
    std::optional<Fill> value_;
    std::vector<std::pair<std::string, Fill>> by_column_;
    bool keep_;
    std::optional<std::string> suffix_;
};

} // namespace sq::steps
