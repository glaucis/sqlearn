/// @file
/// The guard on a step's class: `learn` and `apply` are the actions on data,
/// sqlearn's own, so a step defining either is refused when its class is
/// made, not when it runs (spec §4.2).
#include "step/step.hpp"

#include "core/error.hpp"

#include <algorithm>
#include <array>
#include <format>
#include <span>
#include <string>
#include <string_view>

namespace sq::step {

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

} // namespace sq::step
