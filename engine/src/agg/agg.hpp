/// @file
/// The aggregates' catalogue, `sq.agg` in Python: each aggregate by its name,
/// the params it takes with their defaults, whether it needs numbers, and the
/// old `agg/aggregates.py`'s rules to the letter: params merged and checked
/// (`q`, `method`, `approx`) with the old messages, printed as the old `repr`,
/// equal and hashed alike for the same name and params. Plain values only:
/// the bindings classify each Python argument (an `isinstance` is Python's)
/// and hand over its `repr` as text, made only when a message needs it. Each
/// aggregate's expression is the expression library's
/// (`expr/aggregates.hpp`), which knows DuckDB. A user's own aggregate
/// (`Aggregate::user`) follows the same rules; the values no check
/// normalises stay the user's (`Object`, which the bindings implement), and
/// its build and own checks stay with the bindings.
#pragma once

#include <array>
#include <cstddef>
#include <functional>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

namespace sq::agg {

/// A Python object's `repr`, made only when a message needs it: a user's
/// object may be large.
using Repr = std::function<std::string()>;

/// Two quantiles, low then high: `iqr`'s `q`.
using Pair = std::array<double, 2>;

class Object;

/// A param's value: nothing (`std::monostate`, the default of a param that
/// must be given), a number (always a float, as the old checks returned
/// `float(q)`), a text, a bool, a pair of numbers, or a user's own value
/// (an `Object`), kept as given.
using Value =
    std::variant<std::monostate, double, std::string, bool, Pair, std::shared_ptr<const Object>>;

/// A user's own value, which only the bindings know (a Python object): it
/// prints, hashes and compares as its language does. The bindings make each,
/// and hold it only while the language's lock is held.
class Object {
public:
    Object() = default;
    Object(const Object &) = delete;
    Object(Object &&) = delete;
    Object &operator=(const Object &) = delete;
    Object &operator=(Object &&) = delete;
    virtual ~Object() = default;

    /// Return the value as its language's `repr` writes it.
    /// @return The repr.
    [[nodiscard]] virtual std::string repr() const = 0;

    /// Return its hash: that of the plain value it equals, if any
    /// (`hash_of`), so equal values hash alike.
    /// @return The hash.
    [[nodiscard]] virtual std::size_t hash() const = 0;

    /// Compare it with another value, as its language does.
    /// @param other Any value.
    /// @return True when they are equal.
    [[nodiscard]] virtual bool equals(const Value &other) const = 0;
};

/// Return whether two values are equal: a user's value as its language
/// compares, the rest as Python compares floats (-0.0 equals 0.0).
/// @param left A value.
/// @param right Another.
/// @return True when equal.
[[nodiscard]] bool same(const Value &left, const Value &right);

/// Return a value's hash, alike for equal values: a bool as its number (as
/// Python's True and 1.0), -0.0 as 0.0, a user's value by its own.
/// @param value The value.
/// @return The hash.
[[nodiscard]] std::size_t hash_of(const Value &value);

/// One param: its name and its value.
struct Param {
    /// The param's name, as the keyword.
    std::string name;
    /// Its value.
    Value value;

    /// Compare name and value (`same`).
    friend bool operator==(const Param &left, const Param &right) {
        return left.name == right.name && same(left.value, right.value);
    }
};

/// One param a user's aggregate takes.
struct Takes {
    /// The param's name.
    std::string name;
    /// Its default.
    Value default_value;
    /// Whether the user gave a check of its own for it, which the bindings
    /// run (`Aggregate::OwnCheck`); else it is checked as the built-ins'
    /// param of its name (`q`, `method`, `approx`), or not at all.
    bool own_check = false;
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
    /// A user's own: its build is the user's.
    user,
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
    /// The value itself, kept as given when no check normalises it: a
    /// user's own value from the bindings.
    Value as_given;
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
/// bool as `True` or `False`, a pair as a tuple, nothing as `None`, a
/// user's value as its own `repr`.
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

    /// A user's own check of one param, which the bindings run: the
    /// param's normalised value, or a throw.
    using OwnCheck = std::function<Value(const Given &)>;

    /// Make the aggregate a spec describes, with no param set.
    /// @param spec The spec.
    explicit Aggregate(std::shared_ptr<const Spec> spec) : spec_(std::move(spec)) {}

    /// Make a user's own aggregate, as the old `Aggregate(...)` did.
    /// @param name The name after `sq.agg.`.
    /// @param numeric_only Whether it needs numbers.
    /// @param takes The params it takes, with their defaults.
    /// @param params The params set, kept as given: neither checked nor
    ///     dropped for being a default, a param it does not take included.
    /// @return The aggregate, of `Kind::user`.
    [[nodiscard]] static Aggregate user(std::string name, bool numeric_only,
                                        std::vector<Takes> takes, std::vector<Param> params);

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

    /// Return every param it takes: those set, the defaults of the rest,
    /// and any other a user's aggregate was made with.
    /// @return The params, sorted by name.
    /// @throws core::UserError When a param with no default was not given.
    [[nodiscard]] std::vector<Param> full() const;

    /// Return the aggregate with the params given merged in, each checked
    /// and normalised (a number as a float, a pair as a tuple); a param
    /// given its default is left out.
    /// @param given The params, in the order given.
    /// @param own The user's own checks, for a param that has one.
    /// @return The new aggregate.
    /// @throws core::UserError When a param is not one it takes (the first
    ///     in sorted order), or a value is refused by its check (the first
    ///     in the order given).
    /// @throws core::Error When a param has a check of the user's own and
    ///     `own` is empty: a bug in the bindings.
    [[nodiscard]] Aggregate with(std::span<const Given> given, const OwnCheck &own = {}) const;

    /// Refuse a value given where the column goes: not an expression.
    /// @param x The value, as `repr` writes it.
    /// @throws core::UserError Always.
    [[noreturn]] void refuse_column(const Repr &x) const;

    /// Refuse what a user's build returned: not an expression.
    /// @param returned It, as `repr` writes it.
    /// @throws core::UserError Always.
    [[noreturn]] void refuse_built(const Repr &returned) const;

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
    /// The description: the catalogue's, or a user's own.
    std::shared_ptr<const Spec> spec_;
    /// The params set, defaults left out, sorted by name.
    std::vector<Param> params_;
};

/// Return the built-in aggregate a name names.
/// @param name A name, such as `median`.
/// @return The aggregate, with no param set; nothing for any other name.
[[nodiscard]] const Aggregate *lookup(std::string_view name);

} // namespace sq::agg
