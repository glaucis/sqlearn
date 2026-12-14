/// @file
/// The column selectors: a tree of immutable nodes, shared between copies,
/// walked to resolve, plan and print. Every walk is bounded by max_size, so
/// none can exhaust the stack.
#include "select/select.hpp"

#include "core/error.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <format>
// std::hash, of the rule's text: misc-include-cleaner counts it used,
// include-what-you-use takes it from <string>.
#include <functional> // IWYU pragma: keep
#include <memory>
#include <string>
#include <string_view>
#include <unordered_set>
#include <utility>
#include <variant>
#include <vector>

namespace sq::select {

namespace detail {

/// The kinds a selector chooses by.
enum class Kind : std::uint8_t { numeric, string };

} // namespace detail

namespace {

using detail::Kind;

/// The integer and float types the old `_NUMERIC` held.
constexpr std::array<std::string_view, 12> numeric_types{
    "TINYINT",   "SMALLINT", "INTEGER", "BIGINT",   "HUGEINT", "UTINYINT",
    "USMALLINT", "UINTEGER", "UBIGINT", "UHUGEINT", "FLOAT",   "DOUBLE"};

/// Skip one or more ASCII digits at `at`.
/// @param text The text.
/// @param at Where the digits start; moved past them.
/// @return False when no digit is at `at`.
bool digits(std::string_view text, std::size_t &at) {
    const auto start = at;
    while (at < text.size() && text.at(at) >= '0' && text.at(at) <= '9') {
        ++at;
    }
    return at > start;
}

/// Say whether a type is `DECIMAL(p,s)`, as the old pattern
/// `DECIMAL\(\d+,\s*\d+\)` matched it whole.
/// @param type The type's name.
/// @return True for a decimal with its precision and scale.
bool is_decimal(std::string_view type) {
    constexpr std::string_view head = "DECIMAL(";
    if (!type.starts_with(head)) {
        return false;
    }
    std::size_t at = head.size();
    if (!digits(type, at) || at >= type.size() || type.at(at) != ',') {
        return false;
    }
    ++at;
    // Python's \s in a str pattern: ASCII whitespace here, the only kind a
    // DuckDB type name holds.
    constexpr std::string_view whitespace = " \t\n\r\f\v";
    while (at < type.size() && whitespace.contains(type.at(at))) {
        ++at;
    }
    return digits(type, at) && at + 1 == type.size() && type.at(at) == ')';
}

/// Say whether a type is of a kind: numeric by its printed name, text by its
/// id, as the old Python told them.
/// @param kind The kind.
/// @param type The type.
/// @return True when it is.
bool of_kind(Kind kind, const Type &type) {
    return kind == Kind::numeric ? is_numeric(type.name) : is_text(type.id);
}

/// The refusal of a selector past max_size.
/// @return The user's error.
core::UserError too_large() {
    return {std::format("The selector combines more than {} selectors.", Selector::max_size),
            "sqlearn walks a selector to resolve and print it, and a larger one would exhaust "
            "its stack.",
            "choose the columns with fewer combinations, for example by name with "
            "sq.cols(...)."};
}

} // namespace

namespace detail {

/// Names, in the order given; `set` holds them for lookup.
struct Cols {
    std::vector<std::string> names;
    std::unordered_set<std::string> set;
};

/// A kind.
struct ByKind {
    Kind kind;
};

/// `left | right`.
struct Or {
    Selector left;
    Selector right;
};

/// `left & right`.
struct And {
    Selector left;
    Selector right;
};

/// `left - right`.
struct Sub {
    Selector left;
    Selector right;
};

/// `~inner`.
struct Not {
    Selector inner;
};

} // namespace detail

/// One node of a selector's rule.
struct Selector::Node {
    using Cols = detail::Cols;
    using ByKind = detail::ByKind;
    using Or = detail::Or;
    using And = detail::And;
    using Sub = detail::Sub;
    using Not = detail::Not;

    std::variant<Cols, ByKind, Or, And, Sub, Not> rule;
    /// The selectors this node combines, itself included.
    std::size_t size;
};

namespace {

using Node = Selector::Node;

/// Say whether a node chooses a column.
bool matches(const Node &node, const std::string &name, const Type &type);

/// Say whether a column of a type could be chosen by a node.
bool may(const Node &node, const Type &type);

/// Say whether every column of a type is chosen by a node.
bool must(const Node &node, const Type &type);

/// A helper's visitor of a node's alternatives.
template <class... Ts> struct overloaded : Ts... {
    using Ts::operator()...;
};

} // namespace

bool is_numeric(std::string_view type) {
    return std::ranges::find(numeric_types, type) != numeric_types.end() || is_decimal(type);
}

bool is_text(std::string_view id) {
    return id == "varchar" || id == "enum";
}

std::string python_repr(std::string_view name) {
    // The first byte Python prints as itself, and DEL, which it escapes.
    constexpr unsigned char first_printable = 0x20;
    constexpr unsigned char del = 0x7f;
    const bool has_single = name.find('\'') != std::string_view::npos;
    const bool has_double = name.find('"') != std::string_view::npos;
    const char quote = has_single && !has_double ? '"' : '\'';
    std::string out(1, quote);
    for (const char c : name) {
        const auto byte = static_cast<unsigned char>(c);
        if (c == '\\' || c == quote) {
            out += '\\';
            out += c;
        } else if (c == '\t') {
            out += "\\t";
        } else if (c == '\n') {
            out += "\\n";
        } else if (c == '\r') {
            out += "\\r";
        } else if (byte < first_printable || byte == del) {
            out += std::format("\\x{:02x}", byte);
        } else {
            out += c;
        }
    }
    out += quote;
    return out;
}

Selector Selector::cols(std::vector<std::string> names) {
    std::unordered_set<std::string> set(names.begin(), names.end());
    return Selector(std::make_shared<const Node>(
        Node{.rule = Node::Cols{.names = std::move(names), .set = std::move(set)}, .size = 1}));
}

Selector Selector::numeric() {
    return Selector(
        std::make_shared<const Node>(Node{.rule = Node::ByKind{Kind::numeric}, .size = 1}));
}

Selector Selector::string() {
    return Selector(
        std::make_shared<const Node>(Node{.rule = Node::ByKind{Kind::string}, .size = 1}));
}

namespace {

bool matches(const Node &node, const std::string &name, const Type &type) {
    return std::visit(
        overloaded{
            [&](const Node::Cols &cols) { return cols.set.contains(name); },
            [&](const Node::ByKind &kind) { return of_kind(kind.kind, type); },
            [&](const Node::Or &both) {
                return matches(both.left.node(), name, type) ||
                       matches(both.right.node(), name, type);
            },
            [&](const Node::And &both) {
                return matches(both.left.node(), name, type) &&
                       matches(both.right.node(), name, type);
            },
            [&](const Node::Sub &both) {
                return matches(both.left.node(), name, type) &&
                       !matches(both.right.node(), name, type);
            },
            [&](const Node::Not &one) { return !matches(one.inner.node(), name, type); },
        },
        node.rule);
}

bool may(const Node &node, const Type &type) {
    return std::visit(overloaded{
                          [](const Node::Cols &) { return true; },
                          [&](const Node::ByKind &kind) { return of_kind(kind.kind, type); },
                          [&](const Node::Or &both) {
                              return may(both.left.node(), type) || may(both.right.node(), type);
                          },
                          [&](const Node::And &both) {
                              return may(both.left.node(), type) && may(both.right.node(), type);
                          },
                          [&](const Node::Sub &both) {
                              return may(both.left.node(), type) && !must(both.right.node(), type);
                          },
                          [&](const Node::Not &one) { return !must(one.inner.node(), type); },
                      },
                      node.rule);
}

bool must(const Node &node, const Type &type) {
    return std::visit(overloaded{
                          [](const Node::Cols &) { return false; },
                          [&](const Node::ByKind &kind) { return of_kind(kind.kind, type); },
                          [&](const Node::Or &both) {
                              return must(both.left.node(), type) || must(both.right.node(), type);
                          },
                          [&](const Node::And &both) {
                              return must(both.left.node(), type) && must(both.right.node(), type);
                          },
                          [&](const Node::Sub &both) {
                              return must(both.left.node(), type) && !may(both.right.node(), type);
                          },
                          [&](const Node::Not &one) { return !may(one.inner.node(), type); },
                      },
                      node.rule);
}

/// Print a node, names quoted by `quote`.
void print(const Node &node, const Quote &quote, std::string &out) {
    const auto binary = [&](const Selector &left, std::string_view op, const Selector &right) {
        out += '(';
        print(left.node(), quote, out);
        out += op;
        print(right.node(), quote, out);
        out += ')';
    };
    std::visit(overloaded{
                   [&](const Node::Cols &cols) {
                       out += "cols(";
                       bool first = true;
                       for (const auto &name : cols.names) {
                           if (!first) {
                               out += ", ";
                           }
                           first = false;
                           out += quote(name);
                       }
                       out += ')';
                   },
                   [&](const Node::ByKind &kind) {
                       out += kind.kind == Kind::numeric ? "numeric()" : "string()";
                   },
                   [&](const Node::Or &both) { binary(both.left, " | ", both.right); },
                   [&](const Node::And &both) { binary(both.left, " & ", both.right); },
                   [&](const Node::Sub &both) { binary(both.left, " - ", both.right); },
                   [&](const Node::Not &one) {
                       out += "(~";
                       print(one.inner.node(), quote, out);
                       out += ')';
                   },
               },
               node.rule);
}

/// Say whether two nodes have the same rule.
bool same(const Node &left, const Node &right) {
    if (&left == &right) {
        return true;
    }
    if (left.rule.index() != right.rule.index() || left.size != right.size) {
        return false;
    }
    return std::visit(overloaded{
                          [&](const Node::Cols &cols) {
                              return cols.names == std::get<Node::Cols>(right.rule).names;
                          },
                          [&](const Node::ByKind &kind) {
                              return kind.kind == std::get<Node::ByKind>(right.rule).kind;
                          },
                          [&](const Node::Or &both) {
                              const auto &other = std::get<Node::Or>(right.rule);
                              return both.left == other.left && both.right == other.right;
                          },
                          [&](const Node::And &both) {
                              const auto &other = std::get<Node::And>(right.rule);
                              return both.left == other.left && both.right == other.right;
                          },
                          [&](const Node::Sub &both) {
                              const auto &other = std::get<Node::Sub>(right.rule);
                              return both.left == other.left && both.right == other.right;
                          },
                          [&](const Node::Not &one) {
                              return one.inner == std::get<Node::Not>(right.rule).inner;
                          },
                      },
                      left.rule);
}

/// Return the size of a node combining `left` and `right`, refused past
/// max_size.
std::size_t combined(const Selector &left, const Selector &right) {
    const auto size = left.size() + right.size() + 1;
    if (size > Selector::max_size) {
        throw too_large();
    }
    return size;
}

} // namespace

std::vector<std::string> Selector::resolve(const Schema &schema) const {
    std::vector<std::string> out;
    for (const auto &[name, type] : schema) {
        if (matches(*node_, name, type)) {
            out.push_back(name);
        }
    }
    return out;
}

bool Selector::may_match(const Type &type) const {
    return may(*node_, type);
}

std::string Selector::repr() const {
    return repr(python_repr);
}

std::string Selector::repr(const Quote &quote) const {
    std::string out;
    print(*node_, quote, out);
    return out;
}

std::size_t Selector::hash() const {
    return std::hash<std::string>{}(repr());
}

std::size_t Selector::size() const noexcept {
    return node_->size;
}

bool operator==(const Selector &left, const Selector &right) {
    return same(*left.node_, *right.node_);
}

Selector operator|(const Selector &left, const Selector &right) {
    const auto size = combined(left, right);
    return Selector(
        std::make_shared<const Node>(Node{.rule = Node::Or{left, right}, .size = size}));
}

Selector operator&(const Selector &left, const Selector &right) {
    const auto size = combined(left, right);
    return Selector(
        std::make_shared<const Node>(Node{.rule = Node::And{left, right}, .size = size}));
}

Selector operator-(const Selector &left, const Selector &right) {
    const auto size = combined(left, right);
    return Selector(
        std::make_shared<const Node>(Node{.rule = Node::Sub{left, right}, .size = size}));
}

Selector operator~(const Selector &inner) {
    const auto size = inner.size() + 1;
    if (size > Selector::max_size) {
        throw too_large();
    }
    return Selector(std::make_shared<const Node>(Node{.rule = Node::Not{inner}, .size = size}));
}

} // namespace sq::select
