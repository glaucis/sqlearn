/// @file
/// sqlearn._native: the second nanobind module in DuckDB's _duckdb binary,
/// in its nanobind domain (NB_DOMAIN=duckdb, from _duckdb_dependencies), so
/// DuckDB's connection type and exception translators serve it too.
#include "bindings/answers.hpp"
#include "bindings/expressions.hpp"
#include "bindings/feed.hpp"
#include "bindings/guard.hpp"
#include "bindings/inputs.hpp"
#include "bindings/models.hpp"
#include "bindings/predict.hpp"
#include "bindings/reading.hpp"
#include "bindings/session.hpp"
#include "bindings/steps.hpp"
#include "bindings/warn.hpp"
#include "compose/diagnose.hpp"
#include "core/error.hpp"
#include "core/version.hpp"
#include "crash/handler.hpp"
#include "step/step.hpp"

#include "duckdb/main/database.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>
// nanobind's caster for std::string, which describe's binding uses through
// templates, so no symbol of it is named here.
#include <nanobind/stl/string.h> // IWYU pragma: keep

#include <cstddef>
#include <exception>
#include <format>
#include <string>
#include <string_view>
#include <utility>

namespace nb = nanobind;

namespace sq::bindings {

void raise_internal(const std::string &message) {
    const nb::object cls = nb::module_::import_("sqlearn.errors").attr("InternalError");
    const nb::str text(message.c_str(), message.size());
    PyErr_SetObject(cls.ptr(), text.ptr());
    throw nb::python_error();
}

std::string utf8(nb::handle text, std::string_view what) {
    if (!nb::isinstance<nb::str>(text)) {
        const auto message = std::format("a {} must be a str, not {}", what,
                                         nb::cast<std::string>(nb::type_name(text.type())));
        throw nb::type_error(message.c_str());
    }
    Py_ssize_t size = 0;
    const char *data = PyUnicode_AsUTF8AndSize(text.ptr(), &size);
    if (data == nullptr) {
        PyErr_Clear(); // Python's UnicodeEncodeError, said again below
        // ascii() shows the text in ASCII alone, the surrogate escaped.
        const auto shown =
            nb::cast<std::string>(nb::module_::import_("builtins").attr("ascii")(text));
        throw core::UserError(
            std::format("The {} {} is not valid text.", what, shown),
            "It holds a lone surrogate (a code point from U+D800 to U+DFFF), which UTF-8, and so "
            "DuckDB, cannot hold.",
            "Remove the surrogate, for example with text.encode('utf-8', 'replace').decode().");
    }
    return {data, static_cast<std::size_t>(size)};
}

nb::object loaded_attribute(const char *module, const char *name) {
    const nb::dict modules = nb::borrow<nb::dict>(nb::module_::import_("sys").attr("modules"));
    return modules.contains(module) ? nb::getattr(modules[module], name, nb::none()) : nb::none();
}

bool is_instance_of_loaded(nb::handle object, const char *module, const char *name) {
    const nb::object type = loaded_attribute(module, name);
    if (type.is_none()) {
        return false;
    }
    const int found = PyObject_IsInstance(object.ptr(), type.ptr());
    if (found < 0) {
        throw nb::python_error();
    }
    return found == 1;
}

std::string printable(nb::handle text) {
    const auto encoded =
        nb::steal<nb::bytes>(PyUnicode_AsEncodedString(text.ptr(), "utf-8", "backslashreplace"));
    if (!encoded.is_valid()) {
        throw nb::python_error();
    }
    return {encoded.c_str(), encoded.size()};
}

std::string repr_text(nb::handle value) {
    return printable(nb::repr(value));
}

std::string type_kind(nb::handle value) {
    return printable(nb::getattr(value.type(), "__name__"));
}

std::string_view article(std::string_view type) {
    constexpr std::string_view vowels = "aeiouAEIOU";
    return !type.empty() && vowels.contains(type.front()) ? "n" : "";
}

nb::object attribute_or_none(nb::handle object, const char *attribute) {
    nb::object got = nb::steal(PyObject_GetAttrString(object.ptr(), attribute));
    if (!got.is_valid()) {
        if (!PyErr_ExceptionMatches(PyExc_AttributeError)) {
            throw nb::python_error();
        }
        PyErr_Clear();
        return nb::none();
    }
    return got;
}

nb::object cause_of(const std::exception &error) {
    // The nested errors walked in a loop, any depth (ADR 0098).
    const auto *nested = dynamic_cast<const std::nested_exception *>(&error);
    std::exception_ptr next = nested != nullptr ? nested->nested_ptr() : nullptr;
    while (next != nullptr) {
        try {
            std::rethrow_exception(next);
        } catch (const step::Raised &raised) {
            next = raised.original();
        } catch (const nb::python_error &original) {
            return nb::borrow(original.value());
        } catch (const std::exception &inner) {
            const auto *more = dynamic_cast<const std::nested_exception *>(&inner);
            next = more != nullptr ? more->nested_ptr() : nullptr;
        } catch (...) {
            next = nullptr; // nothing of Python's to chain
        }
    }
    return {};
}

void need_module(std::string_view module, std::string_view form, std::string why,
                 std::string_view other) {
    try {
        (void)nb::module_::import_(std::string(module).c_str());
    } catch (nb::python_error &error) {
        if (!error.matches(PyExc_ModuleNotFoundError)) {
            throw;
        }
        throw core::UserError(
            std::format("{} needs {}, which is not installed.", form, module), std::move(why),
            std::format("install it (uv add {}), or choose another {}.", module, other));
    }
}

void raise_user(const std::string &message, const core::StepError *step, nb::handle cause) {
    const nb::module_ errors = nb::module_::import_("sqlearn.errors");
    const nb::str text(message.c_str(), message.size());
    nb::object error;
    if (step != nullptr) {
        error = errors.attr("StepError")(text, nb::arg("step") = step->step(),
                                         nb::arg("position") = step->position());
    } else {
        error = errors.attr("SqlearnError")(text);
    }
    if (cause.is_valid()) {
        // As `raise ... from cause`: its __suppress_context__ set too.
        nb::setattr(error, "__cause__", cause);
    }
    PyErr_SetObject(error.type().ptr(), error.ptr());
    throw nb::python_error();
}

} // namespace sq::bindings

namespace {

/// Raise the error `what`, `why` and `fix` make, so a test sees it cross.
/// @param what What failed.
/// @param why Why it failed.
/// @param fix What the user can do about it.
void raise_user_error_for_test(const std::string &what, const std::string &why,
                               const std::string &fix) {
    sq::bindings::guarded([&] { throw sq::core::UserError(what, why, fix); });
}

/// Return the build identity as a dictionary of its six fields.
/// @return sqlearn_version, duckdb_version, duckdb_commit, compiler,
///         build_type and target, each a string.
nb::dict build_identity() {
    return sq::bindings::guarded([] {
        const auto identity = sq::core::build_identity();
        nb::dict out;
        out["sqlearn_version"] = identity.sqlearn_version;
        out["duckdb_version"] = identity.duckdb_version;
        out["duckdb_commit"] = identity.duckdb_commit;
        out["compiler"] = identity.compiler;
        out["build_type"] = identity.build_type;
        out["target"] = identity.target;
        return out;
    });
}

/// Keep sqlearn's version for a report of sqlearn's bug, the others as
/// they are.
/// @param version sqlearn.__version__.
void set_report_version(const std::string &version) {
    sq::bindings::guarded([&] {
        auto versions = sq::compose::versions();
        versions.sqlearn = version;
        sq::compose::set_versions(std::move(versions));
    });
}

/// Return the versions a report of sqlearn's bug names.
/// @return sqlearn, duckdb and python, each a string.
nb::dict report_versions() {
    return sq::bindings::guarded([] {
        const auto versions = sq::compose::versions();
        nb::dict out;
        out["sqlearn"] = versions.sqlearn;
        out["duckdb"] = versions.duckdb;
        out["python"] = versions.python;
        return out;
    });
}

/// Return core::describe's one line for this build.
/// @return The line sq.version() and SELECT sqlearn_version() give.
std::string describe() {
    return sq::bindings::guarded([] { return sq::core::describe(sq::core::build_identity()); });
}

/// Raise the step's error these make, so a test sees it cross.
/// @param what What failed.
/// @param why Why it failed.
/// @param fix What the user can do about it.
/// @param step The step's name.
/// @param position The step's position, from 1.
void raise_step_error_for_test(const std::string &what, const std::string &why,
                               const std::string &fix, const std::string &step, int position) {
    sq::bindings::guarded([&] { throw sq::core::StepError(what, why, fix, step, position); });
}

/// Issue a defaults-used warning, so a test sees where it is placed.
/// @param message The warning's text.
void warn_for_test(const std::string &message) {
    sq::bindings::guarded(
        [&] { sq::bindings::warn(sq::core::WarningKind::defaults_used, message); });
}

} // namespace

/// The module sqlearn._native: PyInit__native, beside PyInit__duckdb.
NB_MODULE(_native, m) {
    m.doc() = "sqlearn's engine, compiled into DuckDB's _duckdb binary.";
    // The crash report, written on this machine only (ADR 0006). When its
    // directory cannot be made the handler is not installed, and the
    // import goes on.
    (void)sq::crash::install_default();
    // The versions a report of sqlearn's bug names: the DuckDB it runs and
    // the Python running it (platform.python_version()) now; sqlearn's
    // ("unknown" until then) once sqlearn/__init__.py has its __version__,
    // through set_report_version, and kept when the module loads again.
    {
        auto versions = sq::compose::versions();
        versions.duckdb = duckdb::DuckDB::LibraryVersion();
        versions.python =
            nb::cast<std::string>(nb::module_::import_("platform").attr("python_version")());
        sq::compose::set_versions(std::move(versions));
    }
    m.def("set_report_version", &set_report_version, nb::arg("version"),
          nb::sig("def set_report_version(version: str) -> None"),
          "Keep sqlearn.__version__ as the version a report of sqlearn's bug names.");
    m.def("report_versions", &report_versions, nb::sig("def report_versions() -> dict[str, str]"),
          "Return the versions a report of sqlearn's bug names: sqlearn, duckdb, python.");
    m.def("build_identity", &build_identity, nb::sig("def build_identity() -> dict[str, str]"),
          "Return what this engine was built as: sqlearn's and DuckDB's versions,\n"
          "DuckDB's commit, the compiler and the build type.");
    m.def("describe", &describe,
          "Return the build in one line, as sq.version() and SELECT sqlearn_version()\n"
          "give it.");
    m.def("_raise_user_error_for_test", &raise_user_error_for_test, nb::arg("what"), nb::arg("why"),
          nb::arg("fix"), "Raise a user's error, as the engine does.");
    m.def("_raise_step_error_for_test", &raise_step_error_for_test, nb::arg("what"), nb::arg("why"),
          nb::arg("fix"), nb::arg("step"), nb::arg("position"),
          "Raise a step's error, as the engine does.");
    m.def("_warn_for_test", &warn_for_test, nb::arg("message"),
          "Issue a DefaultsUsedWarning, as the engine does.");
    sq::bindings::add_agg(m);
    sq::bindings::add_answers(m);
    sq::bindings::add_connection(m);
    sq::bindings::add_expressions(m);
    sq::bindings::add_feed(m);
    sq::bindings::add_fn(m);
    sq::bindings::add_group(m);
    sq::bindings::add_inputs(m);
    sq::bindings::add_models(m);
    sq::bindings::add_names(m);
    sq::bindings::add_predict(m);
    sq::bindings::add_reading(m);
    sq::bindings::add_selectors(m);
    sq::bindings::add_session(m);
    sq::bindings::add_steps(m);
}
