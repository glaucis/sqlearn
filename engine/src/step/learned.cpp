/// @file
/// A column's learned values as `to_apply` sees them: references into a
/// learn stage while a chain learns, constants once known. Each is a tree of
/// DuckDB's own; a constant keeps its value's exact type (G1's `constant`).
#include "core/error.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <algorithm>
#include <format>
// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::step {

Learned Learned::references(std::string_view stage,
                            std::span<const std::pair<std::string, std::string>> slots) {
    Learned learned;
    learned.entries_.reserve(slots.size());
    for (const auto &[name, slot] : slots) {
        learned.entries_.push_back({.name = name,
                                    .expression = duckdb::make_uniq<duckdb::ColumnRefExpression>(
                                        duckdb::Identifier(slot), duckdb::Identifier(stage)),
                                    .value = std::nullopt});
    }
    return learned;
}

Learned Learned::stand_ins(std::string_view stage,
                           std::span<const std::pair<std::string, std::string>> slots,
                           std::span<const std::optional<duckdb::Value>> constants) {
    Learned learned;
    learned.entries_.reserve(slots.size());
    auto constant = constants.begin();
    for (const auto &[name, slot] : slots) {
        const std::optional<duckdb::Value> &given =
            constant != constants.end() ? *constant++ : std::optional<duckdb::Value>{};
        if (given) {
            learned.entries_.push_back(
                {.name = name, .expression = expr::constant(*given), .value = given});
        } else {
            learned.entries_.push_back(
                {.name = name,
                 .expression = duckdb::make_uniq<duckdb::ColumnRefExpression>(
                     duckdb::Identifier(slot), duckdb::Identifier(stage)),
                 .value = std::nullopt});
        }
    }
    return learned;
}

Learned Learned::constants(const ColumnValues &values, bool as_values) {
    Learned learned;
    learned.as_values_ = as_values;
    learned.entries_.reserve(values.values.size());
    for (const auto &[name, value] : values.values) {
        learned.entries_.push_back(
            {.name = name, .expression = expr::constant(value), .value = value});
    }
    return learned;
}

core::StepError nothing_learned(std::string_view name, std::span<const std::string> names) {
    std::string known;
    for (const std::string &one : names) {
        known += known.empty() ? one : ", " + one;
    }
    // The bindings and the compositor know the step and its position; this
    // function does not, so it names none (position 0).
    return {std::format("nothing named '{}' was learned.", name),
            std::format("the names learned are: {}.", known.empty() ? "none" : known),
            std::format("read a name to_learn returns, or learn {} in to_learn.", name), "", 0};
}

const Learned::Entry *Learned::find(std::string_view name) const {
    const auto found = std::ranges::find(entries_, name, &Entry::name);
    return found == entries_.end() ? nullptr : &*found;
}

const duckdb::ParsedExpression &Learned::operator[](std::string_view name) const {
    read_ = true;
    if (const Entry *entry = find(name); entry != nullptr) {
        return *entry->expression;
    }
    throw nothing_learned(name, names());
}

const duckdb::Value *Learned::value(std::string_view name) const {
    read_ = true;
    const Entry *entry = find(name);
    return entry == nullptr || !entry->value ? nullptr : &*entry->value;
}

std::vector<std::string> Learned::names() const {
    std::vector<std::string> names;
    names.reserve(entries_.size());
    for (const Entry &entry : entries_) {
        names.push_back(entry.name);
    }
    return names;
}

} // namespace sq::step
