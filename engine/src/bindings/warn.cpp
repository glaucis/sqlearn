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
    case core::WarningKind::general:
        return "SqlearnWarning";
    }
    return "SqlearnWarning";
}

} // namespace

void warn(core::WarningKind kind, const std::string &message) {
    const nb::module_ errors = nb::module_::import_("sqlearn.errors");
    const nb::str text(message.c_str(), message.size());
    const nb::object category = errors.attr(class_name(kind));
    const nb::tuple prefixes = nb::borrow<nb::tuple>(errors.attr("PACKAGE_FILES"));
    const nb::object warnings = nb::module_::import_("warnings");
    // The first Python frame outside sqlearn's own files: the topmost frame is
    // the caller of the engine's function, which may be the user's own.
    nb::object frame = nb::module_::import_("sys").attr("_getframe")(0);
    while (frame.is_valid() && !frame.is_none()) {
        const nb::object filename = frame.attr("f_code").attr("co_filename");
        if (!nb::cast<bool>(filename.attr("startswith")(prefixes))) {
            const nb::object globals = frame.attr("f_globals");
            const nb::object registry =
                globals.attr("setdefault")("__warningregistry__", nb::dict());
            // No `module_globals`: Python uses it only to find the source line's
            // text through the module's loader, and asks the loader even where the
            // caller is no file (`-c`, stdin, the prompt, IPython's cells), which
            // fails there. The file on disk still gives the line's text.
            warnings.attr("warn_explicit")(text, category, filename, frame.attr("f_lineno"),
                                           nb::arg("module") =
                                               globals.attr("get")("__name__", "<string>"),
                                           nb::arg("registry") = registry);
            return;
        }
        frame = frame.attr("f_back");
    }
    // No frame outside sqlearn: Python's own placement, stacklevel 1.
    warnings.attr("warn")(text, category);
}

} // namespace sq::bindings
