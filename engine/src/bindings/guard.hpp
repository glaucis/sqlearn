/// @file
/// How sqlearn's C++ errors cross into Python: every binding body runs
/// inside guarded().
#pragma once

#include "agg/agg.hpp"
#include "core/error.hpp"
#include "raw/demangle.hpp"
#include "select/select.hpp"

#include "duckdb/common/exception.hpp"

#include <nanobind/nanobind.h>
// nanobind's caster for std::string, here so that every binding file has it.
// A file that calls nb::cast<std::string> without it compiles nanobind's
// generic caster under the same name as the other files' (and DuckDB's), and
// the link may keep that one: every cast to std::string in the module, DuckDB's
// own included, then fails with std::bad_cast (docs/agents/traps.md).
#include <nanobind/stl/string.h> // IWYU pragma: keep

#include <exception>
#include <new>
#include <optional>
#include <string>
#include <string_view>
#include <typeinfo>
#include <utility>

namespace sq::bindings {

/// Raise sqlearn.errors.InternalError with `message` as the pending Python
/// error, and throw so nanobind returns to Python. The GIL must be held.
/// @param message The full message, its Why: and Fix: lines included.
[[noreturn]] void raise_internal(const std::string &message);

/// Raise sqlearn.errors.SqlearnError (or StepError, when `step` is given) with
/// `message` as the pending Python error, and throw so nanobind returns to
/// Python. The GIL must be held.
/// @param message The one-line message.
/// @param step The step's name and position, when a step failed.
/// @param cause What the error is raised from, set as its `__cause__`;
///     none for none.
[[noreturn]] void raise_user(const std::string &message, const core::StepError *step = nullptr,
                             nanobind::handle cause = nanobind::handle());

/// Return what a user's error is raised from: the original Python exception
/// nested in it (`std::throw_with_nested`), itself or as a `step::Raised`, at
/// any depth. The GIL must be held.
/// @param error The error.
/// @return The original, or none when nothing of Python's is nested.
[[nodiscard]] nanobind::object cause_of(const std::exception &error);

/// Refuse a form a result is handed over in whose library is not installed:
/// the module is imported, so a missing one is found before a run. The GIL
/// must be held.
/// @param module The module it needs.
/// @param form The form as the user wrote it: `out='numpy'`.
/// @param why Why it needs the module.
/// @param other What the user may choose instead: another "output".
/// @throws core::UserError Naming the module and how to install it.
void need_module(std::string_view module, std::string_view form, std::string why,
                 std::string_view other);

/// Return an attribute of a module already loaded, looked up through
/// `sys.modules` alone: nothing is imported, so a module the user never loaded
/// has none. The GIL must be held.
/// @param module The module's name.
/// @param name The attribute's name.
/// @return It, or none.
[[nodiscard]] nanobind::object loaded_attribute(const char *module, const char *name);

/// Say whether an object is an instance of a class of a module already loaded.
/// The GIL must be held.
/// @param object The user's object.
/// @param module The module's name.
/// @param name The class's name in it.
/// @return Whether it is one; false when the module is not loaded.
[[nodiscard]] bool is_instance_of_loaded(nanobind::handle object, const char *module,
                                         const char *name);

/// Return a Python str as UTF-8, every byte kept, a NUL included: the one
/// way every binding reads a user's text. The GIL must be held.
/// @param text The str.
/// @param what What the text is, for a refusal: "column name".
/// @return Its UTF-8.
/// @throws nanobind::type_error When `text` is no str.
/// @throws core::UserError When UTF-8 cannot hold it: a lone surrogate.
[[nodiscard]] std::string utf8(nanobind::handle text, std::string_view what);

/// Return a Python str as UTF-8 for printing, never failing on its text: a
/// lone surrogate is written as its escape (`\ud800`), as Python prints such
/// text (`backslashreplace`). The GIL must be held.
/// @param text A str.
/// @return Its UTF-8.
[[nodiscard]] std::string printable(nanobind::handle text);

/// Return `repr(value)` as printable() writes it: what a repr or a message
/// shows of a user's value, which never fails on the repr's text. The GIL
/// must be held.
/// @param value Any Python value.
/// @return Its repr, UTF-8.
/// @throws nanobind::python_error When the value's `__repr__` raises.
[[nodiscard]] std::string repr_text(nanobind::handle value);

/// Return the name of a value's type, for a message. The GIL must be held.
/// @param value The value.
/// @return `list`, `int`, ...
[[nodiscard]] std::string type_kind(nanobind::handle value);

/// Return what follows "a" before a type's name: "n" before a vowel ("an
/// int"), else "".
/// @param type The name.
/// @return "n" or "".
[[nodiscard]] std::string_view article(std::string_view type);

/// Read an attribute of a user's object as Python's
/// `getattr(object, name, None)` reads it (#126): an AttributeError is none;
/// any other error, the user's interrupt included, is thrown as Python raised
/// it, where `nanobind::getattr` with a default would swallow it. The GIL
/// must be held.
/// @param object The object.
/// @param attribute The attribute.
/// @return It, or none when it is missing.
/// @throws nanobind::python_error What reading it raised, but an
///         AttributeError.
[[nodiscard]] nanobind::object attribute_or_none(nanobind::handle object, const char *attribute);

/// Run `body`, letting what Python and DuckDB raise pass as they are (a
/// `core::Stop` raising again what it holds), and
/// turning a user's error into sqlearn.errors.SqlearnError (StepError for a
/// step's), sqlearn's own errors and any other C++ exception into
/// sqlearn.errors.InternalError, so nothing crashes the interpreter.
/// @param body The binding's work; it may release the GIL inside.
/// @return What `body` returns.
template <typename Body> decltype(auto) guarded(Body &&body) {
    try {
        return std::forward<Body>(body)();
    } catch (const core::Stop &stop) {
        std::rethrow_exception(stop.inner()); // what stopped, as Python raised it
    } catch (const nanobind::python_error &) {
        throw;
    } catch (const nanobind::builtin_exception &) {
        throw;
    } catch (const duckdb::Exception &) {
        throw; // DuckDB's translators, which the shared domain gives us
    } catch (const std::bad_alloc &) {
        throw; // nanobind's MemoryError
    } catch (const core::StepError &e) {
        raise_user(e.message(), &e, cause_of(e)); // a step's own raise, its cause
    } catch (const core::UserError &e) {
        raise_user(e.message(), nullptr, cause_of(e));
    } catch (const core::Error &e) {
        raise_internal(std::string(e.what()) + "\nWhy: " + e.why() + "\nFix: " + e.fix());
    } catch (const std::exception &e) {
        raise_internal("sqlearn's engine failed with a C++ exception it did not expect (" +
                       raw::demangle(typeid(e).name()) + "): " + e.what() +
                       "\nWhy: sqlearn's C++ let an exception through that it should have "
                       "handled, which is a bug in sqlearn, not a mistake in your code"
                       "\nFix: " +
                       core::report_line() + " with this message");
    }
}

/// Add `Aggregate`, `sq.agg`'s aggregates, with `agg_builtin`, `agg_lookup`,
/// `agg_present`, `agg_methods` and `_live_aggregates`, their leak check's
/// hook, to the module.
/// @param m The _native module.
void add_agg(nanobind::module_ &m);

/// Return a Python value as the engine's checks read it: a number (an int
/// or a float, not a bool), a bool, a str, a list or tuple, or anything
/// else, with its `repr` (as `sq.agg`'s params are read). The GIL must be
/// held, also when the `repr` is asked.
/// @param value Any Python value.
/// @return Its classification; a sequence's items are not read.
[[nodiscard]] agg::Given::Item classify(nanobind::handle value);

/// Say whether a Python value is a bool: Python's own, or numpy's (`np.True_`),
/// as scikit-learn's parameter checks take a bool. The GIL must be held.
/// @param value Any Python value.
/// @return True for either kind of bool.
[[nodiscard]] bool is_bool(nanobind::handle value);

/// Return the aggregate a Python value is, when it is a bound `Aggregate`
/// (`sq.agg.median`, or one of the user's own). The GIL must be held.
/// @param value Any Python value.
/// @return A copy of its aggregate; nothing for any other value.
[[nodiscard]] std::optional<agg::Aggregate> aggregate_of(nanobind::handle value);

/// Add the column functions of `sq.fn` (fn_ln, fn_coalesce, fn_const, ...) to
/// the module.
/// @param m The _native module.
void add_fn(nanobind::module_ &m);

/// Add count_rows and roundtrip, the functions that take a user's
/// connection, to the module.
/// @param m The _native module.
void add_connection(nanobind::module_ &m);

/// Add `_name_columns` and `_lower`, the naming rule's test hooks, to the
/// module.
/// @param m The _native module.
void add_names(nanobind::module_ &m);

/// Add `Selector`, `to_selector`, `numeric_columns` and `text_columns`, the
/// column selectors, and
/// `_live_selectors`, their leak check's hook, to the module.
/// @param m The _native module.
void add_selectors(nanobind::module_ &m);

/// Say whether a Python value is a `Selector`.
/// @param value The value.
/// @return True for one of the bound selectors.
[[nodiscard]] bool is_selector(nanobind::handle value);

/// Say whether a Python value is exactly a `Selector`, not a subclass.
/// @param value The value.
/// @return True for sqlearn's own selector type itself.
[[nodiscard]] bool is_exact_selector(nanobind::handle value);

/// Return the selector of what a user passed as `cols=`: a selector itself,
/// one name, or an iterable of names. The GIL must be held.
/// @param cols The value, not None.
/// @return Its selector.
/// @throws nanobind::type_error When a name is no str.
[[nodiscard]] select::Selector selector_of(nanobind::handle cols);

/// Add `columns_arg`, `refuse_positionals`, `refuse_setting_beside_dict`,
/// `column_names` and `call_repr`, what the step groups share, to the module.
/// @param m The _native module.
void add_group(nanobind::module_ &m);

} // namespace sq::bindings
