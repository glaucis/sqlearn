/// @file
/// The column selectors: a graph of immutable nodes, shared between copies
/// and between the two sides of `s | s`. Every walk keeps its own stack, not
/// the thread's, and the walks that answer for the whole rule (resolve,
/// may_match, equality) visit each distinct node once; a node's hash is made
/// with it. So any depth and any sharing work; repr alone prints the rule
/// whole, as the old Python did.
#include "select/select.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <format>
// std::hash, of names and of nodes' addresses: misc-include-cleaner counts it
// used, include-what-you-use takes it from <string> and <memory>.
#include <functional> // IWYU pragma: keep
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace sq::select {

/// One node of a selector's rule.
struct Selector::Node {
    /// What a node chooses by.
    enum class Op : std::uint8_t { cols, numeric, string, either, both, except, negation };

    /// Make a node, its hash with it.
    /// @param op What it chooses by.
    /// @param names For cols, the names in the order given.
    /// @param left The left side, or negation's inner selector.
    /// @param right The right side.
    Node(Op op, std::vector<std::string> names, std::shared_ptr<Node> left,
         std::shared_ptr<Node> right);

    Node(const Node &) = delete;
    Node(Node &&) = delete;
    Node &operator=(const Node &) = delete;
    Node &operator=(Node &&) = delete;

    /// Free the node, taking apart every child it holds the last reference
    /// to one at a time, so a deep rule is freed without deep recursion.
    ~Node();

    /// What it chooses by.
    Op op;
    /// For cols, the names in the order given, and as a set for lookup.
    std::vector<std::string> names;
    std::unordered_set<std::string> set;
    /// The left side, or negation's inner selector; null for a leaf.
    std::shared_ptr<Node> left;
    /// The right side; null for a leaf and for negation.
    std::shared_ptr<Node> right;
    /// The rule's hash, equal for equal rules.
    std::size_t hash;
};

namespace {

using Node = Selector::Node;
using Op = Node::Op;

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

/// Say whether a type is of a node's kind: numeric by its printed name, text
/// by its id, as the old Python told them.
/// @param op numeric or string.
/// @param type The type.
/// @return True when it is.
bool of_kind(Op op, const Type &type) {
    return op == Op::numeric ? is_numeric(type.name) : is_text(type.id);
}

/// Mix a value into a hash, as Boost's hash_combine does.
/// @param seed The hash so far.
/// @param value The value's hash.
/// @return The two mixed.
std::size_t combine(std::size_t seed, std::size_t value) {
    constexpr std::size_t golden = 0x9e3779b97f4a7c15U;
    constexpr std::size_t up = 6;
    constexpr std::size_t down = 2;
    return seed ^ (value + golden + (seed << up) + (seed >> down));
}

/// A rule's distinct nodes, each after its children, the root last, with
/// each one's children's places in that order.
struct Plan {
    std::vector<const Node *> nodes;
    std::vector<std::size_t> left;
    std::vector<std::size_t> right;
};

/// Return the place of a node's child in a plan.
/// @param child The child, or null.
/// @param place Each placed node's place.
/// @return Its place, or 0 for none.
std::size_t place_of(const std::shared_ptr<Node> &child,
                     const std::unordered_map<const Node *, std::size_t> &place) {
    return child ? place.at(child.get()) : 0;
}

/// Return a rule's plan, walked with a stack of its own.
/// @param root The rule's root.
/// @return Its distinct nodes in post order.
Plan plan_of(const Node &root) {
    Plan plan;
    std::unordered_map<const Node *, std::size_t> place;
    // A node, and whether its children are done.
    std::vector<std::pair<const Node *, bool>> stack{{&root, false}};
    while (!stack.empty()) {
        const auto [node, done] = stack.back();
        stack.pop_back();
        if (done) {
            place.emplace(node, plan.nodes.size());
            plan.nodes.push_back(node);
            plan.left.push_back(place_of(node->left, place));
            plan.right.push_back(place_of(node->right, place));
        } else if (!place.contains(node)) { // else shared, and already placed
            stack.emplace_back(node, true);
            // A rule has no cycle, so a child pushed here is placed before
            // its parent is, whichever path reached it first.
            for (const auto *child : {node->right.get(), node->left.get()}) {
                if (child != nullptr) {
                    stack.emplace_back(child, false);
                }
            }
        }
    }
    return plan;
}

/// Print cols' names, quoted by `quote`.
/// @param names The names.
/// @param quote How a name is quoted.
/// @return The text, `cols(...)`.
std::string print_cols(const std::vector<std::string> &names, const Quote &quote) {
    std::string out = "cols(";
    bool first = true;
    for (const auto &name : names) {
        if (!first) {
            out += ", ";
        }
        first = false;
        out += quote(name);
    }
    out += ')';
    return out;
}

/// Return the text between a binary node's sides.
/// @param op either, both or except.
/// @return ` | `, ` & ` or ` - `.
std::string_view infix(Op op) {
    using std::string_view_literals::operator""sv;
    if (op == Op::either) {
        return " | "sv;
    }
    return op == Op::both ? " & "sv : " - "sv;
}

/// Print a rule, names quoted by `quote`, with a stack of its own.
/// @param root The rule's root.
/// @param quote How a name is quoted.
/// @return The text.
std::string print(const Node &root, const Quote &quote) {
    std::string out;
    using std::string_view_literals::operator""sv;
    // A node to print, or (when null) text to add.
    struct Item {
        const Node *node;
        std::string_view text;
    };
    std::vector<Item> stack{{.node = &root, .text = {}}};
    while (!stack.empty()) {
        const auto item = stack.back();
        stack.pop_back();
        if (item.node == nullptr) {
            out += item.text;
            continue;
        }
        const auto &node = *item.node;
        switch (node.op) {
        case Op::cols:
            out += print_cols(node.names, quote);
            break;
        case Op::numeric:
            out += "numeric()"sv;
            break;
        case Op::string:
            out += "string()"sv;
            break;
        case Op::negation:
            out += "(~"sv;
            stack.push_back({.node = nullptr, .text = ")"sv});
            stack.push_back({.node = node.left.get(), .text = {}});
            break;
        case Op::either:
        case Op::both:
        case Op::except:
            out += '(';
            stack.push_back({.node = nullptr, .text = ")"sv});
            stack.push_back({.node = node.right.get(), .text = {}});
            stack.push_back({.node = nullptr, .text = infix(node.op)});
            stack.push_back({.node = node.left.get(), .text = {}});
            break;
        }
    }
    return out;
}

/// Hash a pair of nodes' addresses, for equality's memory of pairs.
struct PairHash {
    std::size_t operator()(const std::pair<const Node *, const Node *> &pair) const noexcept {
        return combine(std::hash<const Node *>{}(pair.first),
                       std::hash<const Node *>{}(pair.second));
    }
};

/// Say whether two rules are the same, with a stack of its own, each pair
/// of nodes compared once.
/// @param left One rule's root.
/// @param right The other's.
/// @return True when they are the same.
bool same(const Node &left, const Node &right) {
    std::unordered_set<std::pair<const Node *, const Node *>, PairHash> seen;
    std::vector<std::pair<const Node *, const Node *>> stack{{&left, &right}};
    while (!stack.empty()) {
        const auto pair = stack.back();
        stack.pop_back();
        const auto [a, b] = pair;
        if (a == b || !seen.insert(pair).second) {
            continue;
        }
        if (a->op != b->op || a->hash != b->hash || a->names != b->names) {
            return false;
        }
        if (a->left) {
            stack.emplace_back(a->left.get(), b->left.get());
        }
        if (a->right) {
            stack.emplace_back(a->right.get(), b->right.get());
        }
    }
    return true;
}

/// Return the hash of a node from its parts.
/// @param op What it chooses by.
/// @param names For cols, its names.
/// @param left Its left side, or null.
/// @param right Its right side, or null.
/// @return The hash.
std::size_t hash_of(Op op, const std::vector<std::string> &names, const Node *left,
                    const Node *right) {
    auto seed = std::hash<std::uint8_t>{}(static_cast<std::uint8_t>(op));
    for (const auto &name : names) {
        seed = combine(seed, std::hash<std::string>{}(name));
    }
    seed = combine(seed, left != nullptr ? left->hash : 0);
    return combine(seed, right != nullptr ? right->hash : 0);
}

/// Return a new selector node.
/// @param op What it chooses by.
/// @param left Its left side, or negation's inner selector.
/// @param right Its right side.
/// @return The node.
std::shared_ptr<Node> make(Op op, std::shared_ptr<Node> left = nullptr,
                           std::shared_ptr<Node> right = nullptr) {
    return std::make_shared<Node>(op, std::vector<std::string>{}, std::move(left),
                                  std::move(right));
}

} // namespace

Selector::Node::Node(Op op, std::vector<std::string> names, std::shared_ptr<Node> left,
                     std::shared_ptr<Node> right)
    : op(op), names(std::move(names)), set(this->names.begin(), this->names.end()),
      left(std::move(left)), right(std::move(right)),
      hash(hash_of(op, this->names, this->left.get(), this->right.get())) {}

Selector::Node::~Node() {
    try {
        std::vector<std::shared_ptr<Node>> pending;
        pending.push_back(std::move(left));
        pending.push_back(std::move(right));
        while (!pending.empty()) {
            auto node = std::move(pending.back());
            pending.pop_back();
            // The last reference: take its children before it goes, so its
            // own destructor has none to free.
            if (node && node.use_count() == 1) {
                pending.push_back(std::move(node->left));
                pending.push_back(std::move(node->right));
            }
        }
        // NOLINTNEXTLINE(bugprone-empty-catch)
    } catch (...) {
        // No memory for the stack: what is left is freed as plain shared
        // pointers free it, recursively.
    }
}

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
    return Selector(std::make_shared<Node>(Op::cols, std::move(names), nullptr, nullptr));
}

Selector Selector::numeric() {
    return Selector(make(Op::numeric));
}

Selector Selector::string() {
    return Selector(make(Op::string));
}

namespace {

/// Return a name in lower case, ASCII letters only, as DuckDB compares
/// identifiers.
std::string lowered(std::string_view name) {
    std::string out(name);
    for (char &letter : out) {
        if (letter >= 'A' && letter <= 'Z') {
            letter = static_cast<char>(letter - 'A' + 'a');
        }
    }
    return out;
}

/// Return the columns a name given to `cols` may mean: the one it names
/// exactly, else every column it matches by DuckDB's case rule.
/// @param name The name.
/// @param schema The columns.
/// @return One column when named exactly, else those matching by case.
std::vector<std::string> columns_for(const std::string &name, const Schema &schema) {
    if (std::ranges::find(schema, name, &Schema::value_type::first) != schema.end()) {
        return {name};
    }
    const std::string wanted = lowered(name);
    std::vector<std::string> found;
    for (const auto &[column, type] : schema) {
        (void)type;
        if (lowered(column) == wanted) {
            found.push_back(column);
        }
    }
    return found;
}

/// Return the column a name given to `cols` chooses: the one it names
/// exactly, else the one column it matches by DuckDB's case rule when
/// exactly one does.
/// @param name The name.
/// @param schema The columns.
/// @return The column's name in the schema, or nothing.
std::optional<std::string> column_named(const std::string &name, const Schema &schema) {
    auto found = columns_for(name, schema);
    if (found.size() != 1) {
        return std::nullopt; // none, or more than one: ambiguous
    }
    return std::move(found.front());
}

/// Return the names written in a rule, each with whether it is excluded: under
/// an odd number of `-` right sides and `~`, so a name written there that the
/// data lacks changes nothing. Walked with a stack of its own, each shared
/// node once for each way it is reached.
/// @param root The rule's root.
/// @return Each name and whether it is excluded, in the order met.
std::vector<std::pair<std::string, bool>> written_names(const Node &root) {
    std::vector<std::pair<std::string, bool>> out;
    std::set<std::pair<const Node *, bool>> seen;
    std::vector<std::pair<const Node *, bool>> stack{{&root, false}};
    while (!stack.empty()) {
        const auto [node, excluded] = stack.back();
        stack.pop_back();
        if (!seen.emplace(node, excluded).second) {
            continue;
        }
        if (node->op == Op::cols) {
            for (const std::string &name : node->names) {
                out.emplace_back(name, excluded);
            }
        }
        if (node->right) {
            stack.emplace_back(node->right.get(), excluded != (node->op == Op::except));
        }
        if (node->left) {
            stack.emplace_back(node->left.get(), excluded != (node->op == Op::negation));
        }
    }
    return out;
}

/// Return the columns each `cols` node of a plan chooses in a schema.
/// @param plan The rule's plan.
/// @param schema The columns.
/// @return One set a node, empty for a node that is no `cols`.
std::vector<std::unordered_set<std::string>> named_columns(const Plan &plan, const Schema &schema) {
    std::vector<std::unordered_set<std::string>> named(plan.nodes.size());
    for (std::size_t i = 0; i < plan.nodes.size(); ++i) {
        if (plan.nodes.at(i)->op != Op::cols) {
            continue;
        }
        for (const std::string &name : plan.nodes.at(i)->names) {
            if (const auto column = column_named(name, schema)) {
                named.at(i).insert(*column);
            }
        }
    }
    return named;
}

} // namespace

std::vector<std::string> Selector::unmatched(const Schema &schema) const {
    std::vector<std::string> out;
    for (auto &[name, excluded] : written_names(*node_)) {
        // A name only excluded, absent, changes nothing.
        if (!excluded && columns_for(name, schema).empty()) {
            out.push_back(std::move(name));
        }
    }
    return out;
}

std::vector<std::pair<std::string, std::vector<std::string>>>
Selector::ambiguous(const Schema &schema) const {
    std::vector<std::pair<std::string, std::vector<std::string>>> out;
    for (auto &[name, excluded] : written_names(*node_)) {
        (void)excluded;
        auto found = columns_for(name, schema);
        if (found.size() > 1) {
            out.emplace_back(std::move(name), std::move(found));
        }
    }
    return out;
}

std::vector<std::string> Selector::resolve(const Schema &schema) const {
    const auto plan = plan_of(*node_);
    const auto named = named_columns(plan, schema);
    std::vector<char> chosen(plan.nodes.size());
    std::vector<std::string> out;
    for (const auto &[name, type] : schema) {
        for (std::size_t i = 0; i < plan.nodes.size(); ++i) {
            const auto &node = *plan.nodes.at(i);
            const bool left = node.left && chosen.at(plan.left.at(i)) != 0;
            const bool right = node.right && chosen.at(plan.right.at(i)) != 0;
            switch (node.op) {
            case Op::cols:
                chosen.at(i) = static_cast<char>(named.at(i).contains(name));
                break;
            case Op::numeric:
            case Op::string:
                chosen.at(i) = static_cast<char>(of_kind(node.op, type));
                break;
            case Op::either:
                chosen.at(i) = static_cast<char>(left || right);
                break;
            case Op::both:
                chosen.at(i) = static_cast<char>(left && right);
                break;
            case Op::except:
                chosen.at(i) = static_cast<char>(left && !right);
                break;
            case Op::negation:
                chosen.at(i) = static_cast<char>(!left);
                break;
            }
        }
        if (chosen.back() != 0) {
            out.push_back(name);
        }
    }
    return out;
}

std::optional<std::vector<std::string>> Selector::names() const {
    if (node_->op != Op::cols) {
        return std::nullopt;
    }
    return node_->names;
}

bool Selector::may_match(const Type &type) const {
    // may: a column of the type could be chosen; must: every one is.
    const auto plan = plan_of(*node_);
    std::vector<char> may(plan.nodes.size());
    std::vector<char> must(plan.nodes.size());
    for (std::size_t i = 0; i < plan.nodes.size(); ++i) {
        const auto &node = *plan.nodes.at(i);
        const auto l = plan.left.at(i);
        const auto r = plan.right.at(i);
        bool can = false;
        bool all = false;
        switch (node.op) {
        case Op::cols:
            can = true;
            break;
        case Op::numeric:
        case Op::string:
            can = all = of_kind(node.op, type);
            break;
        case Op::either:
            can = may.at(l) != 0 || may.at(r) != 0;
            all = must.at(l) != 0 || must.at(r) != 0;
            break;
        case Op::both:
            can = may.at(l) != 0 && may.at(r) != 0;
            all = must.at(l) != 0 && must.at(r) != 0;
            break;
        case Op::except:
            can = may.at(l) != 0 && must.at(r) == 0;
            all = must.at(l) != 0 && may.at(r) == 0;
            break;
        case Op::negation:
            can = must.at(l) == 0;
            all = may.at(l) == 0;
            break;
        }
        may.at(i) = static_cast<char>(can);
        must.at(i) = static_cast<char>(all);
    }
    return may.back() != 0;
}

std::string Selector::repr() const {
    return repr(python_repr);
}

std::string Selector::repr(const Quote &quote) const {
    return print(*node_, quote);
}

std::size_t Selector::hash() const noexcept {
    return node_->hash;
}

bool operator==(const Selector &left, const Selector &right) {
    return same(*left.node_, *right.node_);
}

Selector operator|(const Selector &left, const Selector &right) {
    return Selector(make(Op::either, left.node_, right.node_));
}

Selector operator&(const Selector &left, const Selector &right) {
    return Selector(make(Op::both, left.node_, right.node_));
}

Selector operator-(const Selector &left, const Selector &right) {
    return Selector(make(Op::except, left.node_, right.node_));
}

Selector operator~(const Selector &inner) {
    return Selector(make(Op::negation, inner.node_));
}

} // namespace sq::select
