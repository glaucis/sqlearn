/// @file
/// The settings of sqlearn's own steps, read from their Python objects:
/// `cols`, `keep` and `suffix` for every step; a scaler's centre, spread
/// and feature range and an imputer's fill values and indicator, checked by
/// the engine when the step is made and again when it learns; and the
/// engine's own step a class names, built from them.
#pragma once

#include "select/select.hpp"
#include "step/step.hpp"

#include <nanobind/nanobind.h>

#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::bindings {

/// Say whether a value is an instance of `collections.abc.Mapping`.
/// @param value The value.
/// @return True for a mapping.
[[nodiscard]] bool is_mapping(nanobind::handle value);

/// Return the pairs a mapping's items or a sequence of pairs give; an
/// element that is no pair gives (None, None), for the caller to refuse.
/// The GIL must be held.
/// @param given A mapping, or a list or tuple of pairs.
/// @return The pairs, in order.
[[nodiscard]] std::vector<std::pair<nanobind::object, nanobind::object>>
pairs_of(const nanobind::object &given);

/// The settings every step reads from its Python object: `cols`, `keep`
/// and `suffix`.
struct Settings {
    std::optional<select::Selector> cols;
    bool keep = false;
    std::optional<std::string> suffix;
};

/// Read a step's `cols`, `keep` and `suffix`. The GIL must be held.
/// @param object The step.
/// @return Its settings: `cols` as a selector, `keep`, `suffix` as UTF-8.
/// @throws core::UserError When `keep` is not True or False.
[[nodiscard]] Settings settings_of(nanobind::handle object);

/// The attribute of a step's class naming the engine's own step it is, such
/// as `scale.standard`: `sq.<kind>` builds it.
inline constexpr const char *native_attribute = "_sqlearn_native";

/// Return the engine's own step a step's class names, or nothing.
/// @param object The step.
/// @return Its kind, such as `scale.standard`; nothing for a user's step.
[[nodiscard]] std::optional<std::string> native_kind(nanobind::handle object);

/// Return the engine's own step a step's class names, its settings read from
/// the object. The GIL must be held.
/// @param object The step.
/// @param kind Its kind, as `native_kind` gives it.
/// @return The C++ step.
/// @throws core::Error For a kind the engine has no step of (a bug).
[[nodiscard]] std::unique_ptr<step::Step> native_step(nanobind::handle object,
                                                      std::string_view kind);

/// Add `scale_settings` and `impute_settings`, the checks the Python
/// steps' constructors call, to the module.
/// @param m The _native module.
void add_settings(nanobind::module_ &m);

} // namespace sq::bindings
