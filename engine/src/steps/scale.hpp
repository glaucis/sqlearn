/// @file
/// The standard scaler, `sq.scale.standard` (spec §4.6 of
/// docs/specs/archived/native-engine-g3-steps.md; the old `Scale` with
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
#include <string_view>
#include <utility>
#include <vector>

namespace sq::steps {

/// The machine epsilon of DOUBLE, 2⁻⁵², by which scikit-learn judges a
/// spread.
inline constexpr double eps = 0x1p-52;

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

/// Return whether a centre, spread or fill value is the exact median.
/// @param part It, or nothing.
/// @return True for `median` without `approx=True`.
[[nodiscard]] bool exact_median(const std::optional<Part> &part);

/// A centre or spread as the user gave it, classified by the bindings.
struct GivenPart {
    /// Whether it is None.
    bool none = false;
    /// The value: a str (a name, or `"default"`), or anything else, with its
    /// `repr`.
    agg::Given::Item item;
    /// The aggregate it is, when it is one.
    std::optional<agg::Aggregate> aggregate;
};

/// What a centre or spread setting is kept as (the old `_part`).
struct CheckedPart {
    /// What it is.
    enum class Is : unsigned char {
        /// None: no centre (0), no spread (1).
        none,
        /// The method's own, given as `"default"` or equal to it.
        method,
        /// An aggregate of the user's choice.
        aggregate,
    };

    /// What it is.
    Is is = Is::method;
    /// The aggregate, for `Is::aggregate`.
    std::optional<agg::Aggregate> aggregate;
    /// Whether it was given by its name (`"median"`), so it is kept as the
    /// aggregate of that name, not as given.
    bool named = false;
};

/// Check a centre or spread as given (the old `_part`): None, `"default"`, a
/// built-in aggregate's name or an aggregate, any but `sq.agg.distinct`; one
/// equal to the standard method's own (the mean, the standard deviation) is
/// the method's.
/// @param setting `center` or `spread`.
/// @param given The value given.
/// @return What it is kept as.
/// @throws core::UserError For any other value, with the old message.
[[nodiscard]] CheckedPart check_part(std::string_view setting, const GivenPart &given);

/// A feature range as the user gave it, classified by the bindings.
struct GivenRange {
    /// Whether it is None.
    bool none = false;
    /// The value: `"default"`, a list or tuple, or anything else, with its
    /// `repr`.
    agg::Given::Item item;
    /// A list's or tuple's items, in order.
    std::vector<agg::Given::Item> items;
};

/// Check a feature range as given (the old `_feature_range`): None and
/// `"default"` are the standard method's own, none; otherwise two finite
/// numbers, not bools, the first below the second.
/// @param given The value given.
/// @return Nothing for the method's own; the range otherwise.
/// @throws core::UserError For any other value, with the old message.
[[nodiscard]] std::optional<std::pair<double, double>> check_range(const GivenRange &given);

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
    /// @throws core::UserError For `sq.agg.distinct` as a centre or spread,
    ///     or a range that is not finite, its low end first, with the
    ///     messages of `check_part` and `check_range`.
    Scale(std::optional<select::Selector> cols, bool keep, std::optional<std::string> suffix,
          Parts parts = Parts::standard());

    /// The step's name, whatever its settings.
    static constexpr std::string_view own_name = "standard";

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
    ///     and, hidden (kept to the step: `check_learned` reads it, `.learned`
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
    void check_learned(const step::Values &values) const override;

    /// Return whether the step learns: it does.
    /// @return True.
    [[nodiscard]] bool learns() const override;

    /// Return whether its centre or spread is the exact median.
    /// @return True then.
    [[nodiscard]] bool learns_exact_median() const override;

    /// Return the kind the step declares: static: its one output, the
    /// scaled column, is known before it learns.
    /// @return `step::Kind::stable`.
    [[nodiscard]] std::optional<step::Kind> declared() const override;

    /// Return the `cols` setting, for the planner: nothing when none was
    /// given, so it counts the step as reading every column, though it
    /// chooses the numeric ones among them.
    /// @return The selector, or nothing.
    [[nodiscard]] std::optional<select::Selector> cols() const override;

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
