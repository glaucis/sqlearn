/// @file
/// A warning from sqlearn's C++ to Python's warnings.
#include "bindings/warn.hpp"

#include "core/error.hpp"

#include <nanobind/nanobind.h>
// nanobind's caster for std::string, which the call's arguments go through.
#include <nanobind/stl/string.h> // IWYU pragma: keep

#include <string>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// Return the name of the class of sqlearn.errors for `kind`.
/// @param kind Which warning.
/// @return The class's name.
const char *class_name(core::WarningKind kind) noexcept {
    switch (kind) {
    case core::WarningKind::defaults_used:
        return "DefaultsUsedWarning";
    case core::WarningKind::undefined_metric:
        return "UndefinedMetricWarning";
    }
    return "SqlearnWarning";
}

} // namespace

void warn(core::WarningKind kind, const std::string &message) {
    const nb::module_ errors = nb::module_::import_("sqlearn.errors");
    const nb::str text(message.c_str(), message.size());
    nb::module_::import_("warnings")
        .attr("warn")(text, errors.attr(class_name(kind)),
                      nb::arg("skip_file_prefixes") = errors.attr("PACKAGE_FILES"));
}

} // namespace sq::bindings
