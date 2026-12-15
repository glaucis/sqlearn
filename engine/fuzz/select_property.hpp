/// @file
/// The property the column selectors (the select group) keep for every
/// input, one place for the fuzz target (libFuzzer's inputs) and the replay
/// (the kept corpus). The input is a schema (up to eight columns, each a name
/// of any bytes, valid UTF-8 or not, and a type: one of the usual DuckDB
/// types or a name and an id of any bytes) and then a program for a stack of
/// selectors, one byte an operation: push cols (a count and names), numeric
/// or string, push a copy of the top, or `|`, `&`, `-` and `~` on the top of
/// the stack (a binary operation on fewer than two pushes cols instead). The
/// stack is folded into one selector by `|`. A program has no depth limit, and
/// a copy of the top joined to itself doubles the rule, so the rule's size
/// can be astronomical while its distinct nodes stay few: repr() is called
/// only while its text stays small.
///
/// For that selector: resolve() answers names of the schema, in schema order,
/// each at most once, the same on a second call and on a copy; may_match()
/// is true for the type of each column resolve() chose (it may be false only
/// when no column of the type can be chosen); a copy is equal, hashes alike
/// and prints alike; `s | s` and `s & s` choose what `s` chooses, `s - s`
/// nothing, and `~~s` what `s` chooses. Only sqlearn's own UserError and
/// Error may be thrown, never a PreconditionError (its bug signal); nothing
/// may crash or make a sanitizer fire, however deep the rule.
#pragma once

#include "core/error.hpp"
#include "select/select.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <span>
#include <string>
#include <unordered_set>
#include <utility>
#include <vector>

namespace sq::fuzz {

namespace select_detail {

using sq::select::Schema;
using sq::select::Selector;
using sq::select::Type;

/// The most columns in a schema, names in a cols, and bytes in a name.
inline constexpr std::size_t most_columns = 8;
inline constexpr std::size_t most_cols_names = 4;
/// The operations, by a byte modulo their number.
inline constexpr unsigned operation_count = 9;
/// The longest repr() the property asks for, in bytes of the rule's size
/// estimate: a rule larger than this is not printed.
inline constexpr std::size_t printable = std::size_t{1} << 16;

/// The input's bytes, read forward; past the end every read is 0 and the
/// reader says it is done.
class Reader {
public:
    /// @param input The bytes.
    explicit Reader(std::span<const std::uint8_t> input) : input_(input) {}

    /// @return Whether every byte was read.
    [[nodiscard]] bool done() const { return at_ >= input_.size(); }

    /// @return The next byte, or 0 once the bytes have run out.
    std::uint8_t byte() {
        if (at_ >= input_.size()) {
            return 0;
        }
        return input_[at_++];
    }

    /// @return The next text: a length byte below eight, then that many bytes
    ///         (fewer when they run out).
    std::string text() {
        const std::size_t size = byte() % most_columns;
        std::string out;
        for (std::size_t i = 0; i < size && !done(); ++i) {
            out.push_back(static_cast<char>(byte()));
        }
        return out;
    }

private:
    std::span<const std::uint8_t> input_;
    std::size_t at_ = 0;
};

/// The usual types: the name `str(type)` prints and the id.
inline const std::array<Type, 8> &usual_types() {
    static const std::array<Type, 8> types{{
        {.name = "INTEGER", .id = "integer"},
        {.name = "UBIGINT", .id = "ubigint"},
        {.name = "DOUBLE", .id = "double"},
        {.name = "DECIMAL(18,3)", .id = "decimal"},
        {.name = "VARCHAR", .id = "varchar"},
        {.name = "ENUM('a', 'b')", .id = "enum"},
        {.name = "JSON", .id = "varchar"},
        {.name = "BOOLEAN", .id = "boolean"},
    }};
    return types;
}

/// The schema the input opens with: distinct names, so a chosen name is one
/// column.
inline Schema schema_of(Reader &reader) {
    Schema schema;
    std::unordered_set<std::string> names;
    const std::size_t count = reader.byte() % (most_columns + 1);
    for (std::size_t i = 0; i < count; ++i) {
        std::string name = reader.text();
        const std::uint8_t kind = reader.byte();
        Type type = kind < usual_types().size() ? usual_types().at(kind)
                                                : Type{.name = reader.text(), .id = reader.text()};
        if (names.insert(name).second) {
            schema.emplace_back(std::move(name), std::move(type));
        }
    }
    return schema;
}

/// A selector and what repr() would print of it, at most.
struct Built {
    Selector selector;
    std::size_t size;
};

/// Add two sizes, never past `printable` times two.
inline std::size_t grown(std::size_t left, std::size_t right) {
    return std::min(left + right, printable * 2);
}

/// The selector the program builds, folded by `|`.
inline Built build(Reader &reader) {
    std::vector<Built> stack;
    const auto make_cols = [&reader]() {
        std::vector<std::string> names;
        std::size_t size = 8;
        const std::size_t count = reader.byte() % (most_cols_names + 1);
        for (std::size_t i = 0; i < count; ++i) {
            names.push_back(reader.text());
            size += names.back().size() * 4 + 4;
        }
        return Built{Selector::cols(std::move(names)), size};
    };
    while (!reader.done()) {
        const unsigned operation = reader.byte() % operation_count;
        const bool binary = operation >= 3 && operation <= 5;
        if ((binary && stack.size() < 2) || (operation >= 6 && stack.empty())) {
            stack.push_back(make_cols());
            continue;
        }
        switch (operation) {
        case 0:
            stack.push_back(make_cols());
            break;
        case 1:
            stack.push_back({Selector::numeric(), 11});
            break;
        case 2:
            stack.push_back({Selector::string(), 10});
            break;
        case 3:
        case 4:
        case 5: {
            const Built right = stack.back();
            stack.pop_back();
            const Built left = stack.back();
            stack.pop_back();
            const std::size_t size = grown(grown(left.size, right.size), 6);
            if (operation == 3) {
                stack.push_back({left.selector | right.selector, size});
            } else if (operation == 4) {
                stack.push_back({left.selector & right.selector, size});
            } else {
                stack.push_back({left.selector - right.selector, size});
            }
            break;
        }
        case 6:
            stack.back() = Built{~stack.back().selector, grown(stack.back().size, 4)};
            break;
        default: {
            // A copy of the top joined to itself: the rule's size doubles.
            const Built top = stack.back();
            stack.back() = Built{top.selector | top.selector, grown(top.size, grown(top.size, 6))};
            break;
        }
        }
    }
    if (stack.empty()) {
        stack.push_back(make_cols());
    }
    Built folded = stack.front();
    for (std::size_t i = 1; i < stack.size(); ++i) {
        folded = {folded.selector | stack.at(i).selector,
                  grown(grown(folded.size, stack.at(i).size), 6)};
    }
    return folded;
}

/// Whether `chosen` is a subsequence of the schema's names: each once, in
/// schema order.
inline bool in_schema_order(const std::vector<std::string> &chosen, const Schema &schema) {
    std::size_t next = 0;
    for (const auto &[name, type] : schema) {
        if (next < chosen.size() && chosen.at(next) == name) {
            ++next;
        }
    }
    return next == chosen.size();
}

/// Whether the property holds for the schema and the program.
inline bool selectors_hold(Reader &reader) {
    const Schema schema = schema_of(reader);
    const Built built = build(reader);
    const Selector &selector = built.selector;
    const std::vector<std::string> chosen = selector.resolve(schema);
    if (!in_schema_order(chosen, schema) || selector.resolve(schema) != chosen) {
        return false;
    }
    for (const std::string &name : chosen) {
        const auto column = std::ranges::find(schema, name, &Schema::value_type::first);
        if (column == schema.end() || !selector.may_match(column->second)) {
            return false;
        }
    }
    const Selector copy = selector;
    if (copy != selector || copy.hash() != selector.hash() || copy.resolve(schema) != chosen) {
        return false;
    }
    if (built.size <= printable && copy.repr() != selector.repr()) {
        return false;
    }
    if ((selector | selector).resolve(schema) != chosen ||
        (selector & selector).resolve(schema) != chosen ||
        !(selector - selector).resolve(schema).empty() || (~~selector).resolve(schema) != chosen) {
        return false;
    }
    return true;
}

} // namespace select_detail

/// Whether the property holds for an input.
/// @param input The input's bytes.
/// @return False when a call breaks it.
inline bool select_hold(std::span<const std::uint8_t> input) {
    try {
        select_detail::Reader reader{input};
        return select_detail::selectors_hold(reader);
    } catch (const sq::core::PreconditionError &) {
        return false;
    } catch (const sq::core::Error &) {
        return true;
    } catch (const sq::core::UserError &) {
        return true;
    } catch (const std::exception &) {
        return false;
    }
}

} // namespace sq::fuzz
