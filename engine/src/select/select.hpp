/// @file
/// The column selectors (ADR 0020): rules that choose columns by name or by
/// kind, combined with `|`, `&`, `-` and `~` as in Polars, resolved against
/// a schema of names and DuckDB type names. The old `_selectors.py` to the
/// letter: its kinds, its `repr`s, and a name absent from the schema left
/// out, never an error.
#pragma once

#include <cstddef>
#include <functional>
#include <memory>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::select {

/// A column's DuckDB type, as Python's `DuckDBPyType` gives it: the old
/// Python told numeric by the printed name and text by the id, and so does
/// this.
struct Type {
    /// The type as `str(type)` prints it: `INTEGER`, `DECIMAL(18,3)`,
    /// `ENUM('a', 'b')`, `JSON` (an alias prints as itself).
    std::string name;
    /// The type's id, `type.id`: `integer`, `decimal`, `varchar`, `enum`
    /// (`varchar` for JSON and for any alias of VARCHAR).
    std::string id;
};

/// The columns at a point in a pipeline, in order: each one's name and its
/// type.
using Schema = std::vector<std::pair<std::string, Type>>;

/// Say whether a DuckDB type is numeric: an integer of any width, signed or
/// unsigned, `FLOAT`, `DOUBLE`, or `DECIMAL(p,s)` of any precision.
/// @param type The type's name, as `str(type)` prints it.
/// @return True for numeric.
[[nodiscard]] bool is_numeric(std::string_view type);

/// Say whether a DuckDB type is text, as the old `dtype.id in {"varchar",
/// "enum"}`: VARCHAR, collated or not, JSON, any alias of VARCHAR, and any
/// ENUM.
/// @param id The type's id, as `type.id` gives it.
/// @return True for text.
[[nodiscard]] bool is_text(std::string_view id);

/// How a name is quoted in a selector's `repr`: Python's `repr(str)`.
using Quote = std::function<std::string(std::string_view)>;

/// Quote a name as Python's `repr(str)` does, exactly for ASCII: single
/// quotes unless the name holds a `'` and no `"`; `\\`, the quote, `\t`,
/// `\n`, `\r` escaped, and every other control byte as `\xhh`. Bytes past
/// ASCII are kept as they are (Python escapes the non-printable ones; the
/// bindings pass Python's own `repr`).
/// @param name The name, UTF-8.
/// @return Its quoted form.
[[nodiscard]] std::string python_repr(std::string_view name);

/// A rule that chooses columns, resolved against a schema. An immutable
/// value: copies share their nodes. Two selectors with the same rule are
/// equal and print the same way.
class Selector {
public:
    /// The most selectors one selector may combine, itself included: a
    /// deeper one is refused, so resolving and printing stay within the
    /// stack and in time linear in the rule.
    static constexpr std::size_t max_size = 1000;

    /// Choose columns by name.
    /// @param names The names, kept in the order given for `repr`.
    /// @return The selector `cols('a', 'b')`.
    [[nodiscard]] static Selector cols(std::vector<std::string> names);

    /// Choose every numeric column (is_numeric).
    /// @return The selector `numeric()`.
    [[nodiscard]] static Selector numeric();

    /// Choose every text column (is_text).
    /// @return The selector `string()`.
    [[nodiscard]] static Selector string();

    /// Return the names this selector chooses, in schema order. A name given
    /// to cols but absent from the schema is left out.
    /// @param schema The columns, in order.
    /// @return The chosen names.
    [[nodiscard]] std::vector<std::string> resolve(const Schema &schema) const;

    /// Say whether a column of this type could be chosen, for planning a
    /// column whose name is not yet known.
    /// @param type The column's type.
    /// @return False only when no column of this type can be chosen.
    [[nodiscard]] bool may_match(const Type &type) const;

    /// Print the rule as the old Python did: `cols('a', 'b')`, `numeric()`,
    /// `string()`, `(a | b)`, `(a & b)`, `(a - b)`, `(~a)`.
    /// @return The rule's text, names quoted by python_repr.
    [[nodiscard]] std::string repr() const;

    /// Print the rule, names quoted by `quote`.
    /// @param quote How a name is quoted.
    /// @return The rule's text.
    [[nodiscard]] std::string repr(const Quote &quote) const;

    /// Return a hash, equal for equal selectors.
    /// @return The hash of the rule's text.
    [[nodiscard]] std::size_t hash() const;

    /// Return how many selectors this one combines, itself included.
    /// @return At least 1, at most max_size.
    [[nodiscard]] std::size_t size() const noexcept;

    /// Say whether two selectors have the same rule.
    /// @param left One selector.
    /// @param right The other.
    /// @return True when their rules are the same.
    friend bool operator==(const Selector &left, const Selector &right);

    /// Choose what either chooses.
    /// @throws core::UserError when the result would combine more than
    ///     max_size selectors.
    friend Selector operator|(const Selector &left, const Selector &right);

    /// Choose what both choose.
    /// @throws core::UserError past max_size.
    friend Selector operator&(const Selector &left, const Selector &right);

    /// Choose what `left` chooses and `right` does not.
    /// @throws core::UserError past max_size.
    friend Selector operator-(const Selector &left, const Selector &right);

    /// Choose what `inner` does not.
    /// @throws core::UserError past max_size.
    friend Selector operator~(const Selector &inner);

    /// One node of a selector's rule, defined in select.cpp.
    struct Node;

    /// Return the selector's root node, for select.cpp's walks.
    /// @return The node, alive as long as this selector.
    [[nodiscard]] const Node &node() const noexcept { return *node_; }

private:
    explicit Selector(std::shared_ptr<const Node> node) : node_(std::move(node)) {}

    std::shared_ptr<const Node> node_;
};

} // namespace sq::select
