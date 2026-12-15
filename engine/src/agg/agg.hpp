/// @file
/// The aggregates' catalogue, `sq.agg` in Python: each aggregate by its name,
/// the params it takes with their defaults, whether it needs numbers, and the
/// old `agg/aggregates.py`'s rules to the letter: params merged and checked
/// (`q`, `method`, `approx`) with the old messages, printed as the old `repr`,
/// equal and hashed alike for the same name and params. Plain values only:
/// the bindings classify each Python argument (an `isinstance` is Python's)
/// and hand over its `repr` as text, made only when a message needs it. Each
/// aggregate's expression is the expression library's
/// (`expr/aggregates.hpp`), which knows DuckDB.
#pragma once

#include <array>
#include <cstddef>
#include <functional>
#include <span>
#include <string>
#include <string_view>
#include <variant>
#include <vector>

namespace sq::agg {

/// A Python object's `repr`, made only when a message needs it: a user's
/// object may be large.
using Repr = std::function<std::string()>;

/// Two quantiles, low then high: `iqr`'s `q`.
using Pair = std::array<double, 2>;

/// A param's value: nothing (`std::monostate`, the default of a param that
/// must be given), a number (always a float, as the old checks returned
/// `float(q)`), a text, a bool or a pair of numbers.
using Value = std::variant<std::monostate, double, std::string, bool, Pair>;

/// One param: its name and its value.
struct Param {
    /// The param's name, as the keyword.
    std::string name;
    /// Its value.
    Value value;

    /// Compare name and value, numbers as Python compares floats (-0.0
    /// equals 0.0).
    friend bool operator==(const Param &, const Param &) = default;
};

/// The quantile methods built, by numpy's names.
inline constexpr std::array<std::string_view, 2> methods = {"linear", "averaged_inverted_cdf"};

/// Which aggregate it is, for its expression.
enum class Kind : unsigned char {
    /// DuckDB's approximate quantile `q`.
    approx_quantile,
    /// The number of present values.
    count,
    /// The sorted distinct present values.
    distinct,
    /// The spread between two exact quantiles.
    iqr,
    /// The largest value.
    max,
    /// The largest absolute value.
    maxabs,
    /// The compensated mean.
    mean,
    /// The median, exact or approximate.
    median,
    /// The smallest value.
    min,
    /// The most frequent value.
    mode,
    /// The exact quantile `q`.
    quantile,
    /// The largest value less the smallest.
    range,
    /// The population standard deviation.
    std,
    /// The population variance.
    var,
};

/// A param as a user gave it, classified by the bindings.
struct Given {
    /// What a value is, for the checks.
    enum class Is : unsigned char {
        /// An int or a float, not a bool: its value as a double (an int too
        /// large for one is an infinity).
        number,
        /// A bool.
        boolean,
        /// A str.
        text,
        /// A list or a tuple: its items in `items`.
        sequence,
        /// Anything else.
        other,
    };

    /// One value: the param's, or an item of it.
    struct Item {
        /// What it is.
        Is is = Is::other;
        /// The number, for `Is::number`.
        double number = 0.0;
        /// The bool, for `Is::boolean`.
        bool boolean = false;
        /// The text, for `Is::text`.
        std::string text;
        /// Its `repr`.
        Repr repr;
    };

    /// The keyword.
    std::string name;
    /// The keyword, as `repr` writes it.
    Repr name_repr;
    /// The value.
    Item value;
    /// For a sequence, its items, in order.
    std::vector<Item> items;
};

/// Return a param given by keyword with a value: what the bindings would make
/// of the Python value it stands for, its `repr` Python's.
/// @param name The keyword.
/// @param value The value; a pair is a tuple of two numbers, nothing is
///     Python's None.
/// @return The param.
[[nodiscard]] Given given(std::string name, const Value &value);

/// Return a value as Python's `repr` writes the value it stands for: a
/// number as a float (`0.9`, `1.0`, `1e-05`), a text in single quotes, a
/// bool as `True` or `False`, a pair as a tuple, nothing as `None`.
/// @param value The value.
/// @return Its `repr`.
[[nodiscard]] std::string python_repr(const Value &value);

/// An aggregate: a name, the params it takes with their defaults, and the
/// params set.
class Aggregate {
public:
    /// One param the aggregate takes.
    struct Default;

    /// The catalogue's description of one aggregate.
    struct Spec;

    /// Make the aggregate a spec describes, with no param set.
    /// @param spec The spec, which outlives the aggregate (the catalogue's).
    explicit Aggregate(const Spec &spec) : spec_(&spec) {}

    /// Return the name after `sq.agg.`.
    /// @return The name.
    [[nodiscard]] std::string_view name() const;

    /// Return which aggregate it is.
    /// @return Its kind.
    [[nodiscard]] Kind kind() const;

    /// Return whether it needs numbers (false: any type, such as text).
    /// @return True when it needs numbers.
    [[nodiscard]] bool numeric_only() const;

    /// Return the params set, defaults left out.
    /// @return The params, sorted by name.
    [[nodiscard]] const std::vector<Param> &params() const { return params_; }

    /// Return every param it takes: those set, the defaults of the rest.
    /// @return The params, sorted by name.
    /// @throws core::UserError When a param with no default was not given.
    [[nodiscard]] std::vector<Param> full() const;

    /// Return the aggregate with the params given merged in, each checked
    /// and normalised (a number as a float, a pair as a tuple); a param
    /// given its default is left out.
    /// @param given The params, in the order given.
    /// @return The new aggregate.
    /// @throws core::UserError When a param is not one it takes (the first
    ///     in sorted order), or a value is refused by its check (the first
    ///     in the order given).
    [[nodiscard]] Aggregate with(std::span<const Given> given) const;

    /// Refuse a value given where the column goes: not an expression.
    /// @param x The value, as `repr` writes it.
    /// @throws core::UserError Always.
    [[noreturn]] void refuse_column(const Repr &x) const;

    /// Return the aggregate as the old `repr` wrote it.
    /// @return `sq.agg.<name>`, then the params set, sorted, in brackets, if
    ///     any: `sq.agg.quantile(q=0.9)`.
    [[nodiscard]] std::string repr() const;

    /// Return a hash of the name and params, as equality compares them.
    /// @return The hash.
    [[nodiscard]] std::size_t hash() const;

    /// Compare name and params.
    /// @param other The other aggregate.
    /// @return True when both are the same aggregate with the same params.
    [[nodiscard]] bool operator==(const Aggregate &other) const;

private:
    /// The catalogue's description.
    const Spec *spec_;
    /// The params set, defaults left out, sorted by name.
    std::vector<Param> params_;
};

/// Return the built-in aggregate a name names.
/// @param name A name, such as `median`.
/// @return The aggregate, with no param set; nothing for any other name.
[[nodiscard]] const Aggregate *lookup(std::string_view name);

} // namespace sq::agg
