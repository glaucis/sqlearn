/// @file
/// The naming rule's private hooks, for the Python tests: later groups call
/// the C++ itself.
#include "names/names.hpp"
#include "bindings/guard.hpp"

#include <nanobind/nanobind.h>
// nanobind's casters for the arguments and the result, which the calls below
// use through templates, so no symbol of them is named here.
#include <nanobind/stl/string.h> // IWYU pragma: keep
#include <nanobind/stl/vector.h> // IWYU pragma: keep

#include <string>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// Name created columns by the naming rule.
/// @param planned `(column, label)` per output, in output order, each a str.
/// @param taken The names of the columns passing through, each a str.
/// @return The final name of each planned output.
std::vector<std::string> name_columns_hook(nb::handle planned, nb::handle taken) {
    return guarded([&] {
        std::vector<names::Planned> outputs;
        for (const nb::handle pair : planned) {
            std::vector<nb::handle> parts;
            for (const nb::handle part : pair) {
                parts.push_back(part);
            }
            if (parts.size() != 2) {
                throw nb::type_error("a planned output is a (column, label) pair");
            }
            outputs.push_back({.column = utf8(parts.front(), "column name"),
                               .label = utf8(parts.back(), "label")});
        }
        std::vector<std::string> names;
        for (const nb::handle name : taken) {
            names.push_back(utf8(name, "column name"));
        }
        return names::name_columns(outputs, names);
    });
}

/// Return a text in lowercase, as Python 3.12's `str.lower()`.
/// @param text The text, a str.
/// @return Its lowercase.
std::string lower_hook(nb::handle text) {
    return guarded([&] { return names::lower(utf8(text, "text")); });
}

} // namespace

void add_names(nb::module_ &m) {
    m.def("_name_columns", &name_columns_hook, nb::arg("planned"), nb::arg("taken"),
          nb::sig("def _name_columns(planned: collections.abc.Sequence[tuple[str, str]], taken: "
                  "collections.abc.Sequence[str]) -> list[str]"),
          "Return the names of created columns, clashes numbered (ADR 0035).");
    m.def("_lower", &lower_hook, nb::arg("text"), nb::sig("def _lower(text: str) -> str"),
          "Return a text in lowercase, as Python 3.12's str.lower().");
}

} // namespace sq::bindings
