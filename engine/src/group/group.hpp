/// @file
/// What the step groups (`sq.scale`, `sq.impute` and so on) share: how a group
/// method reads the columns it was given, refuses a setting given by position
/// and prints its call. The old `_group.py`'s rules to the letter, over plain
/// values: the bindings classify each Python argument (an `isinstance` is
/// Python's) and hand over its `repr` as text, and every refusal is a
/// core::UserError with the old module's message.
#pragma once

#include <cstddef>
#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::group {

/// A Python object's `repr`, made only when a message needs it: a user's
/// object may be large.
using Repr = std::function<std::string()>;

/// What one positional argument is, for reading the columns.
enum class Shape : unsigned char {
    /// A dict (column name to setting).
    dict,
    /// A list or a tuple.
    sequence,
    /// Anything else: one column name, a selector.
    other,
};

/// What a group method was given for its columns.
struct ColumnsGiven {
    /// How many positional arguments were given.
    std::size_t count = 0;
    /// The shape of the positional when `count` is one; ignored otherwise.
    Shape only = Shape::other;
    /// Whether `cols=` was given (not None).
    bool has_cols = false;
    /// The positionals' tuple, as `repr` writes it.
    Repr names;
    /// The one positional, as `repr` writes it.
    Repr only_repr;
    /// The `cols=` keyword, as `repr` writes it.
    Repr cols;
};

/// What the columns are, out of what was given.
enum class Reading : unsigned char {
    /// Nothing by position: the `cols=` keyword as it is (None when absent).
    cols_keyword,
    /// Several positionals: each is a name, the columns are the list of them.
    positionals,
    /// One positional: the columns are it, as it is (a name or a dict).
    the_positional,
    /// One list or tuple: the columns are the list of its items.
    its_items,
};

/// Read the columns a group method was given, by name or by `cols=`.
/// @param given What was given.
/// @param allow_dict Whether a single dict (column name to setting) is
///     accepted.
/// @return How to take the columns out of the arguments.
/// @throws core::UserError When names and `cols=` are both given, or a dict
///     is given where none is accepted.
[[nodiscard]] Reading columns_arg(const ColumnsGiven &given, bool allow_dict);

/// What one positional argument is, for refusing a setting given by position.
enum class Kind : unsigned char {
    /// A column name, a list or tuple of names, a selector or a dict: fine
    /// here (a dict is refused by columns_arg, in its own words).
    accepted,
    /// An int or a float (not a bool): a setting given by position.
    number,
    /// Anything else.
    other,
};

/// One positional argument.
struct Positional {
    /// What it is.
    Kind kind = Kind::accepted;
    /// Its `repr`.
    Repr repr;
};

/// Refuse a positional that is not a column name, a list of names or a
/// selector: a setting given by position (`sq.select.percentile(20)`) would
/// be taken as a column, and fail only at learn.
/// @param positionals The positionals the group method was given.
/// @param call The method as the user wrote it, such as
///     `sq.select.percentile`.
/// @param setting The setting the `Fix:` names, such as `percentile`.
/// @throws core::UserError When a positional is not accepted: the first one.
void refuse_positionals(const std::vector<Positional> &positionals, std::string_view call,
                        std::string_view setting);

/// Refuse a setting given beside a dict that gives it per column.
/// @param call The method as the user wrote it, such as `sq.scale`.
/// @param setting The setting, also what the dict gives each column.
/// @param dict The dict, as `repr` writes it.
/// @param value The setting's value, as `repr` writes it.
/// @param given Whether the setting was given, that is, is not its `Unset`
///     default.
/// @throws core::UserError When it was given.
void refuse_setting_beside_dict(std::string_view call, std::string_view setting, const Repr &dict,
                                const Repr &value, bool given);

/// What `column_names` is given: a column name, a sequence, or anything else.
struct NamesGiven {
    /// What the value is.
    enum class Is : unsigned char {
        /// A str.
        text,
        /// A sequence that is not a str.
        sequence,
        /// Anything else, such as a selector.
        other,
    };

    /// What the value is.
    Is is = Is::other;
    /// For a text, itself; for a sequence, each item that is a str (nothing
    /// for an item that is not).
    std::vector<std::optional<std::string>> items;
};

/// Read `cols` as a list of names.
/// @param cols The value.
/// @return The names, in order; nothing when `cols` is not a name or names.
[[nodiscard]] std::optional<std::vector<std::string>> column_names(const NamesGiven &cols);

/// Write the call that builds a step, for its `repr`: the shortest call that
/// rebuilds it, the step picking which arguments to give.
/// @param path What is called, such as `sq.impute.median`.
/// @param args The positional arguments, as `repr` writes each.
/// @param kwargs The keyword arguments in order, each a name and its `repr`.
/// @return The call, such as `sq.impute.median(cols='age')`.
[[nodiscard]] std::string call_repr(std::string_view path, const std::vector<std::string> &args,
                                    const std::vector<std::pair<std::string, std::string>> &kwargs);

} // namespace sq::group
