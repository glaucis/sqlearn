/// @file
/// The naming rule's private hooks, for the Python tests: later groups call
/// the C++ itself.
#include "names/names.hpp"
#include "bindings/guard.hpp"

#include <nanobind/nanobind.h>
// nanobind's casters for the arguments and the result, which the calls below
// use through templates, so no symbol of them is named here.
#include <nanobind/stl/pair.h>   // IWYU pragma: keep
#include <nanobind/stl/string.h> // IWYU pragma: keep
#include <nanobind/stl/vector.h> // IWYU pragma: keep

#include <string>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// Name created columns by the naming rule.
/// @param planned `(column, label)` per output, in output order.
/// @param taken The names of the columns passing through.
/// @return The final name of each planned output.
std::vector<std::string>
name_columns_hook(const std::vector<std::pair<std::string, std::string>> &planned,
                  const std::vector<std::string> &taken) {
    return guarded([&] {
        std::vector<names::Planned> outputs;
        outputs.reserve(planned.size());
        for (const auto &[column, label] : planned) {
            outputs.push_back({.column = column, .label = label});
        }
        return names::name_columns(outputs, taken);
    });
}

/// Return a text in lowercase, as Python 3.12's `str.lower()`.
/// @param text The text.
/// @return Its lowercase.
std::string lower_hook(const std::string &text) {
    return guarded([&] { return names::lower(text); });
}

} // namespace

void add_names(nb::module_ &m) {
    m.def("_name_columns", &name_columns_hook, nb::arg("planned"), nb::arg("taken"),
          "Return the names of created columns, clashes numbered (ADR 0035).");
    m.def("_lower", &lower_hook, nb::arg("text"),
          "Return a text in lowercase, as Python 3.12's str.lower().");
}

} // namespace sq::bindings
