/// @file
/// What the step groups share, in Python: the binding of group::columns_arg,
/// refuse_positionals, refuse_setting_beside_dict, column_names and
/// call_repr, which `src/sqlearn/_group.py` hands each call to. The binding
/// classifies what Python holds (an `isinstance` is Python's) and gives each
/// `repr` as text only when a message needs it; every rule is C++'s.
#include "group/group.hpp"
#include "bindings/guard.hpp"
#include "core/error.hpp"

#include <nanobind/nanobind.h>
// nanobind's casters for the arguments and the results, which the calls
// below use through templates, so no symbol of them is named here.
#include <nanobind/stl/optional.h> // IWYU pragma: keep
#include <nanobind/stl/string.h>   // IWYU pragma: keep
#include <nanobind/stl/vector.h>   // IWYU pragma: keep

#include <cstddef>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// Return a Python object's `repr` as a lazy text.
/// @param object The object, which must outlive the result.
/// @return A repr giving `repr(object)`, UTF-8.
group::Repr repr_of(nb::handle object) {
    return [object] { return utf8(nb::repr(object), "repr"); };
}

/// Return a Python list of the items of a list or a tuple.
/// @param sequence The list or tuple.
/// @return `list(sequence)`.
nb::object list_of(nb::handle sequence) {
    return nb::module_::import_("builtins").attr("list")(sequence);
}

/// Return what a positional is, for columns_arg.
/// @param value The positional.
/// @return Its shape.
group::Shape shape_of(nb::handle value) {
    if (nb::isinstance<nb::dict>(value)) {
        return group::Shape::dict;
    }
    if (nb::isinstance<nb::list>(value) || nb::isinstance<nb::tuple>(value)) {
        return group::Shape::sequence;
    }
    return group::Shape::other;
}

/// Return whether a value is a column name, or a list or tuple of names.
/// @param value The value.
/// @return True for names.
bool is_names(nb::handle value) {
    if (nb::isinstance<nb::list>(value) || nb::isinstance<nb::tuple>(value)) {
        for (const nb::handle item : value) {
            if (!nb::isinstance<nb::str>(item)) {
                return false;
            }
        }
        return true;
    }
    return nb::isinstance<nb::str>(value);
}

/// Return what a positional is, for refuse_positionals.
/// @param value The positional.
/// @return Its kind.
group::Kind kind_of(nb::handle value) {
    if (nb::isinstance<nb::dict>(value) || is_selector(value) || is_names(value)) {
        return group::Kind::accepted;
    }
    const bool number = (nb::isinstance<nb::int_>(value) || nb::isinstance<nb::float_>(value)) &&
                        !nb::isinstance<nb::bool_>(value);
    return number ? group::Kind::number : group::Kind::other;
}

/// Read the columns a group method was given.
/// @param names The positionals.
/// @param cols The `cols=` keyword.
/// @param allow_dict Whether one dict is accepted.
/// @return None when nothing was given by position (the keyword as it is),
///     one name as it is, several as a list, a list or tuple as a list, a
///     dict as itself.
nb::object columns_arg_hook(const nb::tuple &names, nb::handle cols, bool allow_dict) {
    return guarded([&]() -> nb::object {
        const std::size_t count = names.size();
        group::ColumnsGiven given;
        given.count = count;
        given.has_cols = !cols.is_none();
        given.names = repr_of(names);
        given.cols = repr_of(cols);
        // The one positional, when there is one.
        const nb::handle only = count == 1 ? *names.begin() : nb::handle();
        if (count == 1) {
            given.only = shape_of(only);
            given.only_repr = repr_of(only);
        }
        switch (group::columns_arg(given, allow_dict)) {
        case group::Reading::cols_keyword:
            return nb::borrow(cols);
        case group::Reading::positionals:
            return list_of(names);
        case group::Reading::the_positional:
            return nb::borrow(only);
        case group::Reading::its_items:
            return list_of(only);
        }
        throw core::Error("columns_arg gave a reading it does not have",
                          "the enumeration has a value this switch does not name",
                          "please report it at https://github.com/glaucis/sqlearn/issues "
                          "with this message");
    });
}

/// Refuse a positional that is not a column name, a list of names or a
/// selector.
/// @param names The positionals.
/// @param call The method as the user wrote it.
/// @param setting The setting the Fix names.
void refuse_positionals_hook(const nb::tuple &names, const std::string &call,
                             const std::string &setting) {
    guarded([&] {
        std::vector<group::Positional> positionals;
        positionals.reserve(names.size());
        for (const nb::handle value : names) {
            positionals.push_back({.kind = kind_of(value), .repr = repr_of(value)});
        }
        group::refuse_positionals(positionals, call, setting);
    });
}

/// Refuse a setting given beside a dict that gives it per column.
/// @param call The method as the user wrote it.
/// @param setting The setting.
/// @param chosen The dict.
/// @param value The setting's value.
/// @param unset The setting's default, an Unset: `value` is given unless it
///     is this very object.
void refuse_setting_beside_dict_hook(const std::string &call, const std::string &setting,
                                     nb::handle chosen, nb::handle value, nb::handle unset) {
    guarded([&] {
        group::refuse_setting_beside_dict(call, setting, repr_of(chosen), repr_of(value),
                                          !value.is(unset));
    });
}

/// Read a value as a list of names.
/// @param cols A name, a sequence of names, or anything else.
/// @return The names; None when `cols` is not a name or names.
std::optional<std::vector<std::string>> column_names_hook(nb::handle cols) {
    return guarded([&] {
        group::NamesGiven given;
        if (nb::isinstance<nb::str>(cols)) {
            given.is = group::NamesGiven::Is::text;
            given.items.emplace_back(utf8(cols, "column name"));
        } else if (nb::isinstance(cols, nb::module_::import_("collections.abc").attr("Sequence"))) {
            given.is = group::NamesGiven::Is::sequence;
            for (const nb::handle item : cols) {
                if (!nb::isinstance<nb::str>(item)) {
                    given.items.emplace_back(std::nullopt);
                    break;
                }
                given.items.emplace_back(utf8(item, "column name"));
            }
        }
        return group::column_names(given);
    });
}

/// Write the call that builds a step, for its `repr`.
/// @param path What is called.
/// @param args The positional arguments.
/// @param kwargs The keyword arguments.
/// @return `path(arg, ..., name=value, ...)`, each by its `repr`.
std::string call_repr_hook(const std::string &path, const nb::args &args,
                           const nb::kwargs &kwargs) {
    return guarded([&] {
        std::vector<std::string> written;
        written.reserve(args.size());
        for (const nb::handle arg : args) {
            written.push_back(utf8(nb::repr(arg), "repr"));
        }
        std::vector<std::pair<std::string, std::string>> keywords;
        keywords.reserve(kwargs.size());
        for (const auto &[name, value] : kwargs) {
            keywords.emplace_back(utf8(name, "keyword"), utf8(nb::repr(value), "repr"));
        }
        return group::call_repr(path, written, keywords);
    });
}

} // namespace

void add_group(nb::module_ &m) {
    m.def("columns_arg", &columns_arg_hook, nb::arg("names"), nb::arg("cols").none(), nb::kw_only(),
          nb::arg("allow_dict"),
          nb::sig("def columns_arg(names: tuple[object, ...], cols: object, *, allow_dict: bool) "
                  "-> object"),
          "Read the columns a group method was given, by name or by ``cols=``.");
    m.def("refuse_positionals", &refuse_positionals_hook, nb::arg("names"), nb::arg("call"),
          nb::arg("setting"),
          nb::sig("def refuse_positionals(names: tuple[object, ...], call: str, setting: str) -> "
                  "None"),
          "Refuse a positional that is not a column name, a list of names or a selector.");
    m.def("refuse_setting_beside_dict", &refuse_setting_beside_dict_hook, nb::arg("call"),
          nb::arg("setting"), nb::arg("chosen"), nb::arg("value").none(), nb::arg("unset"),
          nb::sig("def refuse_setting_beside_dict(call: str, setting: str, chosen: object, "
                  "value: object, unset: object) -> None"),
          "Refuse a setting given beside a dict that gives it per column.");
    m.def("column_names", &column_names_hook, nb::arg("cols").none(),
          nb::sig("def column_names(cols: object) -> list[str] | None"),
          "Return `cols` as a list of names, or None when it is not names.");
    m.def("call_repr", &call_repr_hook, nb::arg("path"), nb::arg("args"), nb::arg("kwargs"),
          nb::sig("def call_repr(path: str, *args: object, **kwargs: object) -> str"),
          "Write the call that builds a step, for its ``repr``.");
}

} // namespace sq::bindings
