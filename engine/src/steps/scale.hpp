/// @file
/// The standard scaler, `sq.scale.standard` (spec §4.6 of
/// docs/specs/native-engine-g3-steps.md; the old `Scale` with
/// `method="standard"`): each numeric column becomes
/// `(x::DOUBLE - center) / scale`, then `* (b - a) + a` with a feature range
/// `(a, b)`; by default its mean and its population standard deviation
/// learned over its present values (neither NULL nor NaN), as scikit-learn's
/// `StandardScaler`, and any aggregate of `sq.agg` given in their place, or
/// none. A spread at the level of rounding counts as 1, as scikit-learn
/// judges it (the old `_constant`).
#pragma once

#include "agg/agg.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include <functional>
#include <optional>
#include <string>
#include <utility>

namespace sq::steps {

/// The machine epsilon of DOUBLE, 2⁻⁵², by which scikit-learn judges a
/// spread.
inline constexpr double eps = 0x1p-52;

/// Return a step's schema as the selectors read it: each type's printed
/// name and its id, as Python's `DuckDBPyType` gives them.
/// @param schema The columns reaching a step.
/// @return The same columns, for `select::Selector::resolve`.
[[nodiscard]] select::Schema selectable(const step::Schema &schema);

/// A scaler's centre or spread: an aggregate learned from the column.
struct Part {
    /// The aggregate, with its params.
    agg::Aggregate aggregate;
    /// The build of an aggregate of the user's own (`agg::Kind::user`),
    /// which the bindings give: the column in, the aggregate's expression
    /// out. Empty for sqlearn's own, built by `expr::build`.
    std::function<expr::Tree(expr::Tree)> build;
};

/// A scaler's centre, spread and feature range (the old `_parts`).
struct Parts {
    /// What to subtract; nothing for 0.
    std::optional<Part> center;
    /// What to divide by; nothing for 1.
    std::optional<Part> spread;
    /// The range `(a, b)` the scaled values are stretched onto, `a` below
    /// `b`; nothing to leave them.
    std::optional<std::pair<double, double>> feature_range;

    /// Return the standard method's own: the mean, the population standard
    /// deviation, no range (scikit-learn's `StandardScaler`).
    /// @return Them.
    [[nodiscard]] static Parts standard();
};

/// Centre numeric columns, divide them by their spread and stretch them onto
/// a range: by default on their mean and by their population standard
/// deviation. A static step: what it applies is one expression a column,
/// whatever it learned.
class Scale final : public step::Step {
public:
    /// Make the scaler.
    /// @param cols The columns to scale; nothing for the numeric ones.
    /// @param keep Keep each column and add the scaled one beside it.
    /// @param suffix The label of the scaled column `keep` adds; nothing for
    ///     the step's name.
    /// @param parts Its centre, spread and feature range; the standard
    ///     method's by default.
    Scale(std::optional<select::Selector> cols, bool keep, std::optional<std::string> suffix,
          Parts parts = Parts::standard());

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
    /// @return `center`, the centre's aggregate as DOUBLE, where there is
    ///     one; `scale`, the spread's as DOUBLE, where there is one, or 1
    ///     where it is at the level of rounding (the old `_constant`): the
    ///     standard deviation where scikit-learn's `_is_constant_feature`
    ///     holds (`var <= n * eps * var + (n * mean * eps)²`), any other
    ///     spread below ten machine epsilons (its `_handle_zeros_in_scale`);
    ///     and, hidden (kept to the step: `after_learn` reads it, `.learned`
    ///     never shows it), `infinite`, infinity where the column holds any,
    ///     else 0.
    [[nodiscard]] step::Learns to_learn(const step::Field &x) const override;

    /// Return how to scale a column.
    /// @param x The column.
    /// @param learned Its `center` and `scale`, each where there is one.
    /// @return `(x::DOUBLE - center) / scale`, then `* (b - a) + a` with a
    ///     feature range `(a, b)`; a part there is none of left out.
    [[nodiscard]] step::Applied to_apply(const step::Field &x,
                                         const step::Learned &learned) const override;

    /// Refuse what cannot be scaled, column by column, at learn: a column
    /// every value of which is missing (its spread, or its centre where it
    /// has no spread, learned as NULL), then one holding infinity (ADR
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
    Parts parts_;
};

} // namespace sq::steps
