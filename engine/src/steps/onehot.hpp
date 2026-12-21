/// @file
/// The one-hot encoder, `sq.encode.onehot` (spec §4.6 of
/// docs/specs/archived/native-engine-g3-steps.md; the old `OneHot`): each column is
/// replaced by one 0/1 INTEGER column per category it held when learned,
/// named `<column>_<category>` by the category's text (`True` and `False`
/// for a bool, as Python's `str`; the empty text gives `<column>_`), and by a
/// `<column>_NULL` column when NULL was among them. A value not seen when
/// learning gives 0 in every column, as scikit-learn's
/// `OneHotEncoder(handle_unknown="ignore")`. The first dynamic step of
/// sqlearn's own: its columns are its categories, known once it learns.
/// Names that clash are numbered by the compositor (ADR 0035), never refused.
#pragma once

#include "select/select.hpp"
#include "step/step.hpp"

#include <optional>
#include <string>
#include <string_view>

namespace sq::steps {

/// Replace a column by one 0/1 INTEGER column per category: by default the
/// text columns (VARCHAR and ENUM). A dynamic step.
class OneHot final : public step::Step {
public:
    /// Make the encoder.
    /// @param cols The columns to encode; nothing for the text ones.
    /// @param keep Keep each column and add its 0/1 columns beside it.
    /// @param suffix The `suffix` setting, which an encoder does not take
    ///     (ADR 0035, rule 4): nothing, or it is refused.
    /// @throws core::UserError For a `suffix`: an encoder gives one column a
    ///     category, which its category names.
    OneHot(std::optional<select::Selector> cols, bool keep,
           const std::optional<std::string> &suffix = std::nullopt);

    /// The step's name, whatever its settings.
    static constexpr std::string_view own_name = "onehot";

    /// Return the step's name.
    /// @return `onehot`.
    [[nodiscard]] std::string name() const override;

    /// Return the columns to encode: those `cols` chooses, the text ones by
    /// default, in schema order. Any type may be chosen: a number is named
    /// by its text.
    /// @param schema The columns reaching the step.
    /// @return Their names.
    [[nodiscard]] std::vector<std::string> inputs(const step::Schema &schema) const override;

    /// Return what to learn for a column.
    /// @param x The column.
    /// @return `categories`, its distinct values sorted, NULL left out and
    ///     NaN kept, an empty list when it holds none
    ///     (`coalesce(list_sort(map_keys(histogram(x))), [])`); and
    ///     `has_null`, whether any value is NULL (`bool_or(x IS NULL)`).
    [[nodiscard]] step::Learns to_learn(const step::Field &x) const override;

    /// Return the 0/1 columns of a column, from its real learned values.
    /// @param x The column.
    /// @param learned Its `categories` and `has_null`, known.
    /// @return One output a category, in sorted order, labelled by the
    ///     category's text: `CAST(CASE WHEN x = category THEN 1 ELSE 0 END
    ///     AS INTEGER)`; then, where NULL was seen, `NULL`:
    ///     `CAST(CASE WHEN x IS NULL THEN 1 ELSE 0 END AS INTEGER)`.
    [[nodiscard]] step::Applied to_apply(const step::Field &x,
                                         const step::Learned &learned) const override;

    /// Return whether the step learns: it does.
    /// @return True.
    [[nodiscard]] bool learns() const override;

    /// Return the kind the step declares: dynamic, its columns its
    /// categories.
    /// @return `step::Kind::dynamic`.
    [[nodiscard]] std::optional<step::Kind> declared() const override;

    /// Return the type of the columns it creates.
    /// @return INTEGER.
    [[nodiscard]] std::optional<duckdb::LogicalType> creates() const override;

    /// Return the `cols` setting, for the planner: nothing when none was
    /// given, so it counts the step as reading every column, though it
    /// chooses the text ones among them.
    /// @return The selector, or nothing.
    [[nodiscard]] std::optional<select::Selector> cols() const override;

    /// Return the `keep` setting.
    /// @return Whether each column is kept beside its 0/1 columns.
    [[nodiscard]] bool keep() const override;

private:
    std::optional<select::Selector> cols_;
    bool keep_;
};

} // namespace sq::steps
