/// @file
/// The standard scaler, `sq.scale.standard` (spec §4.6 of
/// docs/specs/native-engine-g3-steps.md; the old `Scale` with
/// `method="standard"`): each numeric column becomes
/// `(x::DOUBLE - center) / scale`, its mean and its population standard
/// deviation learned over its present values (neither NULL nor NaN), as
/// scikit-learn's `StandardScaler`. A column whose variance is within
/// rounding of 0 is constant and divided by 1, as scikit-learn judges it.
/// `center`, `spread` and `feature_range` join in Part 2.
#pragma once

#include "select/select.hpp"
#include "step/step.hpp"

#include <optional>
#include <string>

namespace sq::steps {

/// The machine epsilon of DOUBLE, 2⁻⁵², by which scikit-learn judges a
/// spread.
inline constexpr double eps = 0x1p-52;

/// Return a step's schema as the selectors read it: each type's printed
/// name and its id, as Python's `DuckDBPyType` gives them.
/// @param schema The columns reaching a step.
/// @return The same columns, for `select::Selector::resolve`.
[[nodiscard]] select::Schema selectable(const step::Schema &schema);

/// Centre numeric columns on their mean and divide them by their population
/// standard deviation. A static step: what it applies is one expression a
/// column, whatever it learned.
class Scale final : public step::Step {
public:
    /// Make the scaler.
    /// @param cols The columns to scale; nothing for the numeric ones.
    /// @param keep Keep each column and add the scaled one beside it.
    /// @param suffix The label of the scaled column `keep` adds; nothing for
    ///     the step's name.
    Scale(std::optional<select::Selector> cols, bool keep, std::optional<std::string> suffix);

    /// Return the step's name.
    /// @return `standard`.
    [[nodiscard]] std::string name() const override;

    /// Return the columns to scale: those `cols` chooses, the numeric ones
    /// by default, in schema order.
    /// @param schema The columns reaching the step.
    /// @return Their names.
    /// @throws core::StepError For a chosen column that is not numeric, as
    ///     the old `_numeric_inputs` refused it (no position: the
    ///     compositor names it).
    [[nodiscard]] std::vector<std::string> inputs(const step::Schema &schema) const override;

    /// Return what to learn for a column.
    /// @param x The column.
    /// @return `center`, `favg(present(x))::DOUBLE`; `scale`, the standard
    ///     deviation as DOUBLE, or 1 where scikit-learn's
    ///     `_is_constant_feature` holds (`var <= n * eps * var +
    ///     (n * mean * eps)²`, the old `_constant`); `infinite`, infinity
    ///     where the column holds any, else 0.
    [[nodiscard]] step::Learns to_learn(const step::Field &x) const override;

    /// Return how to scale a column.
    /// @param x The column.
    /// @param learned Its `center` and `scale`.
    /// @return `(x::DOUBLE - center) / scale`.
    [[nodiscard]] step::Applied to_apply(const step::Field &x,
                                         const step::Learned &learned) const override;

    /// Refuse what cannot be scaled, column by column, at learn: a column
    /// every value of which is missing, then one holding infinity (ADR
    /// 0030), each with the old `_missing.py`'s words.
    /// @param values What the step learned, by column.
    /// @throws core::StepError For the first such column (no position: the
    ///     compositor names it).
    void after_learn(const step::Values &values) const override;

    /// Return whether the step learns: it does.
    /// @return True.
    [[nodiscard]] bool learns() const override;

    /// Return the `keep` setting.
    /// @return Whether each column is kept beside its scaled one.
    [[nodiscard]] bool keep() const override;

    /// Return the `suffix` setting.
    /// @return The label of the scaled column `keep` adds, or nothing.
    [[nodiscard]] std::optional<std::string> suffix() const override;

private:
    std::optional<select::Selector> cols_;
    bool keep_;
    std::optional<std::string> suffix_;
};

} // namespace sq::steps
