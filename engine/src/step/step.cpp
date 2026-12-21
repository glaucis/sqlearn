/// @file
/// The guard on a step's class: `learn` and `apply` are the actions on data,
/// sqlearn's own, so a step defining either is refused when its class is
/// made, not when it runs (spec §4.2); a step declaring both kinds is refused
/// when it is placed; and the labels `keep` and `suffix`
/// give a column's outputs (ADR 0035).
#include "step/step.hpp"

#include "core/error.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"

#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <algorithm>
#include <array>
#include <exception>
#include <format>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

namespace sq::step {

void refuse_suffix_without_keep(std::string_view step, bool keep,
                                const std::optional<std::string> &suffix) {
    // An empty label means the column itself, so an empty suffix would give
    // the column twice: it names nothing, with keep or without.
    if (suffix && suffix->empty()) {
        throw core::StepError(
            std::format("{} has suffix='', an empty name.", step),
            "suffix names the column keep adds beside each column it reads, "
            "<column>_<suffix>; an empty suffix names nothing.",
            "give suffix a name of its own, or leave it out and the step's name labels the "
            "column.",
            std::string(step), 0);
    }
    if (suffix && !keep) {
        throw core::StepError(
            std::format("{} has suffix='{}' without keep=True.", step, *suffix),
            "suffix names the column keep adds beside each column it reads; without keep the "
            "output replaces the column under its own name, so the suffix would be ignored.",
            "pass keep=True to keep the column and add the output beside it, or leave suffix "
            "out.",
            std::string(step), 0);
    }
}

std::vector<Output> labelled(Applied applied, std::string_view step, bool keep,
                             const std::optional<std::string> &suffix) {
    std::vector<Output> outputs;
    if (auto *replaced = std::get_if<expr::Tree>(&applied)) {
        outputs.push_back({.label = "", .expression = std::move(*replaced)});
    } else {
        outputs = std::move(std::get<std::vector<Output>>(applied));
    }
    if (keep) {
        const std::string label = suffix ? *suffix : std::string(step);
        for (Output &output : outputs) {
            if (output.label.empty() && !output.category) {
                output.label = label;
            }
        }
    }
    return outputs;
}

void refuse_both_kinds(std::string_view step, int position) {
    throw core::StepError(
        std::format("{} (step {}) declares both static=True and dynamic=True, which contradict "
                    "each other.",
                    step, position),
        "static says its outputs never depend on what it learns, dynamic that they do.",
        "declare one, or neither (sqlearn will then detect it).", std::string(step), position);
}

void refuse_raised(std::string_view step, int position, const Raised &raised) {
    std::throw_with_nested(core::StepError(
        std::format("{} (step {}) failed in its {}() with {}: {}.", step, position, raised.method(),
                    raised.type(), raised.message()),
        "the step's own code raised it.",
        "correct the step's code; sqlearn calls to_apply with SQL expressions for a static step "
        "and with Python values for a dynamic one.",
        std::string(step), position));
}

void refuse_declared_static(std::string_view step, int position, const NeedsLearned &needs) {
    throw core::StepError(
        std::format("{} (step {}) is declared static, but its to_apply() {} learned.{}, which is "
                    "only known after learning.",
                    step, position, needs.loops() ? "loops over" : "uses", needs.name()),
        "a step that needs learned values to write its SQL is dynamic.",
        "remove static=True (sqlearn will then detect it), or set dynamic=True.", std::string(step),
        position);
}

Applied copied(const Applied &applied) {
    if (const auto *one = std::get_if<expr::Tree>(&applied)) {
        return (*one)->Copy();
    }
    std::vector<Output> out;
    for (const Output &output : std::get<std::vector<Output>>(applied)) {
        out.push_back({.label = output.label,
                       .expression = output.expression->Copy(),
                       .category = output.category});
    }
    return out;
}

void refuse_nondeterministic(std::string_view step, int position) {
    throw core::StepError(
        std::format("{} (step {}) gave two different answers from its to_apply() to the same "
                    "learned values.",
                    step, position),
        "sqlearn calls to_apply more than once while it learns (to inspect the step and to learn "
        "it), then keeps the answer it gives with the real values for apply, so its answer may "
        "depend only on the column, the learned values and the step's settings.",
        "build to_apply's answer from x, learned and the settings alone, keeping counters, random "
        "draws and the clock out of it; randomness the data needs belongs in the SQL it returns "
        "(DuckDB's random()).",
        std::string(step), position);
}

void refuse_reserved(std::string_view class_name, std::span<const std::string> defined) {
    static constexpr std::array<std::string_view, 2> reserved{"learn", "apply"};
    for (const std::string_view name : reserved) {
        if (std::ranges::find(defined, name) == defined.end()) {
            continue;
        }
        // A class is refused before any pipeline holds it, so it has no
        // position: 0.
        throw core::StepError(
            std::format("{} defines {}, which reads data and is sqlearn's own.", class_name, name),
            "inside a step, what to learn is to_learn, and how to apply it is to_apply.",
            std::format("rename {} to to_{}.", name, name), std::string(class_name), 0);
    }
}

void refuse_builtin_subclass(std::string_view class_name, std::string_view base_name) {
    throw core::StepError(
        std::format("{} subclasses {}, a step of sqlearn's own.", class_name, base_name),
        "a step of sqlearn's own learns and applies in sqlearn's engine, so no method a "
        "subclass defines would be called.",
        "subclass sq.Step, with to_learn and to_apply of your own.", std::string(class_name), 0);
}

void refuse_builtin_method(std::string_view step, std::string_view method) {
    throw core::StepError(
        std::format("{}.{} cannot be called: {} is a step of sqlearn's own.", step, method, step),
        "a step of sqlearn's own learns and applies in sqlearn's engine, not through Python "
        "methods.",
        "use learn(data), apply(data) and .learned; for a step of your own, subclass sq.Step.",
        std::string(step), 0);
}

select::Type selectable(const duckdb::LogicalType &type) {
    return {.name = type.ToString(),
            .id = duckdb::StringUtil::Lower(duckdb::LogicalTypeIdToString(type.id()))};
}

select::Schema selectable(const Schema &schema) {
    select::Schema typed;
    typed.reserve(schema.size());
    for (const auto &field : schema) {
        typed.emplace_back(field.name, selectable(field.type));
    }
    return typed;
}

} // namespace sq::step
