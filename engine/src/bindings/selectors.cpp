/// @file
/// The column selectors in Python: `Selector`, the bound select::Selector
/// with its operators, `to_selector` and the kinds, which
/// `src/sqlearn/_selectors.py`'s `sq.cols` forwards to, as the old
/// `sqlearn._selectors` had them. Types reach the C++ as Python's `str(type)`
/// prints them, with their `type.id`; names are quoted in a `repr` by Python's own `repr`.
#include "bindings/guard.hpp"
#include "select/select.hpp"

#include <nanobind/nanobind.h>
// nanobind's casters for the arguments and the results, which the calls
// below use through templates, so no symbol of them is named here.
#include <nanobind/stl/string.h> // IWYU pragma: keep
#include <nanobind/stl/vector.h> // IWYU pragma: keep

#include <atomic>
#include <cstddef>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// How many bound selectors are alive, for the test that none leaks.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::size_t> live_selectors{0};

/// A select::Selector as Python holds it, counted while alive.
struct BoundSelector {
    /// Hold `value`.
    /// @param value The selector.
    explicit BoundSelector(select::Selector value) : value(std::move(value)) { ++live_selectors; }

    BoundSelector(const BoundSelector &other) : value(other.value) { ++live_selectors; }
    BoundSelector(BoundSelector &&other) noexcept : value(std::move(other.value)) {
        ++live_selectors;
    }
    BoundSelector &operator=(const BoundSelector &) = default;
    BoundSelector &operator=(BoundSelector &&) noexcept = default;
    ~BoundSelector() { --live_selectors; }

    /// The selector.
    select::Selector value;
};

/// Return a Python str as UTF-8, refusing anything else as Python would.
/// @param value The value.
/// @param what What the value is, for the refusal.
/// @return Its text.
std::string text_of(nb::handle value, std::string_view what) {
    if (!nb::isinstance<nb::str>(value)) {
        const auto message = std::string(what) + " must be a str, not " +
                             nb::cast<std::string>(nb::type_name(value.type()));
        throw nb::type_error(message.c_str());
    }
    return nb::cast<std::string>(value);
}

/// Return the names in an iterable of str.
/// @param names The names.
/// @return Them, in order.
std::vector<std::string> names_of(nb::handle names) {
    std::vector<std::string> out;
    for (const nb::handle name : names) {
        out.push_back(text_of(name, "a column name"));
    }
    return out;
}

/// Quote a name as Python's `repr(str)` does.
/// @param name The name, UTF-8.
/// @return Its repr.
std::string python_quote(std::string_view name) {
    return nb::cast<std::string>(nb::repr(nb::str(name.data(), name.size())));
}

/// Return a column's type: `str(type)` and `type.id`.
/// @param type A DuckDBPyType.
/// @return Its printed name and its id.
select::Type type_of(nb::handle type) {
    // str(type), as a handle: nb::str of an object would take it as a str
    // already.
    return {.name = nb::cast<std::string>(nb::str(type)),
            .id = nb::cast<std::string>(nb::str(type.attr("id")))};
}

/// Return a schema of (name, type) pairs, each type as type_of reads it.
/// @param schema The pairs, as a relation's columns and types zip.
/// @return The schema.
select::Schema schema_of(nb::handle schema) {
    select::Schema out;
    for (const nb::handle column : schema) {
        std::vector<nb::object> pair;
        for (const nb::handle part : column) {
            pair.push_back(nb::borrow(part));
        }
        if (pair.size() != 2) {
            throw nb::type_error("a schema is a list of (name, type) pairs");
        }
        out.emplace_back(text_of(pair.front(), "a column name"), type_of(pair.back()));
    }
    return out;
}

/// Turn names, one name or a selector into a selector.
/// @param value What the user passed as `cols=`.
/// @return `value` itself when it is a selector, otherwise cols of the names.
nb::object to_selector(nb::handle value) {
    return guarded([&]() -> nb::object {
        if (nb::isinstance<BoundSelector>(value)) {
            return nb::borrow(value);
        }
        if (nb::isinstance<nb::str>(value)) {
            return nb::cast(
                BoundSelector(select::Selector::cols({text_of(value, "a column name")})));
        }
        return nb::cast(BoundSelector(select::Selector::cols(names_of(value))));
    });
}

constexpr const char *selector_doc = R"(A rule that chooses columns, resolved against a schema.

Selectors combine with ``|`` (or), ``&`` (and), ``-`` (except) and ``~``
(not), as in Polars. Two selectors with the same rule are equal and print
the same way.

Examples
--------
>>> import sqlearn as sq
>>> sq.cols.numeric() - sq.cols("id")
(numeric() - cols('id'))
)";

constexpr const char *resolve_doc = R"(Return the names this selector chooses, in schema order.

Parameters
----------
schema : list of (str, DuckDBPyType)
    The columns at this point in the pipeline, in order.

Returns
-------
list of str
    The chosen names. A name given to `cols` but absent from the
    schema is left out.

Examples
--------
>>> import sqlearn as sq
>>> from duckdb.sqltypes import INTEGER, VARCHAR
>>> sq.cols.numeric().resolve([("a", INTEGER), ("b", VARCHAR)])
['a']
)";

constexpr const char *may_match_doc = R"(Say whether a column of this type could be chosen.

Planning uses this for columns whose names are not yet known.

Parameters
----------
dtype : DuckDBPyType
    The type of the column.

Returns
-------
bool
    False only when no column of this type can be chosen.

Examples
--------
>>> import sqlearn as sq
>>> from duckdb.sqltypes import VARCHAR
>>> sq.cols.numeric().may_match(VARCHAR)
False
)";

constexpr const char *numeric_doc =
    R"(Return the numeric-columns selector (what ``cols.numeric()`` gives).

Returns
-------
Selector
    ``numeric()``.
)";

constexpr const char *string_doc =
    R"(Return the text-columns selector (what ``cols.string()`` gives).

Returns
-------
Selector
    ``string()``.
)";

constexpr const char *to_selector_doc =
    R"(Turn a selector, one name or a sequence of names into a selector.

Parameters
----------
value : Selector or str or sequence of str
    What the user passed as ``cols=``.

Returns
-------
Selector
    `value` itself when it is a selector, otherwise `cols` of the names.

Examples
--------
>>> from sqlearn._selectors import to_selector
>>> to_selector(["a", "b"])
cols('a', 'b')
)";

/// Bind `Selector`, once a process: loading the module
/// again (as the tests do) finds them registered and reuses them.
/// @param m The _native module.
void bind_types(nb::module_ &m) {
    if (nb::type<BoundSelector>().is_valid()) {
        m.attr("Selector") = nb::type<BoundSelector>();
        return;
    }
    using Self = const BoundSelector &;
    nb::class_<BoundSelector>(m, "Selector", selector_doc)
        .def(
            "resolve",
            [](Self self, nb::handle schema) {
                return guarded([&] { return self.value.resolve(schema_of(schema)); });
            },
            nb::arg("schema"),
            nb::sig("def resolve(self, schema: list[tuple[str, duckdb.sqltypes.DuckDBPyType]]) "
                    "-> list[str]"),
            resolve_doc)
        .def(
            "may_match",
            [](Self self, nb::handle dtype) {
                return guarded([&] { return self.value.may_match(type_of(dtype)); });
            },
            nb::arg("dtype"),
            nb::sig("def may_match(self, dtype: duckdb.sqltypes.DuckDBPyType) -> bool"),
            may_match_doc)
        .def(
            "__or__",
            [](Self left, Self right) {
                return guarded([&] { return BoundSelector(left.value | right.value); });
            },
            nb::is_operator())
        .def(
            "__and__",
            [](Self left, Self right) {
                return guarded([&] { return BoundSelector(left.value & right.value); });
            },
            nb::is_operator())
        .def(
            "__sub__",
            [](Self left, Self right) {
                return guarded([&] { return BoundSelector(left.value - right.value); });
            },
            nb::is_operator())
        .def("__invert__",
             [](Self self) { return guarded([&] { return BoundSelector(~self.value); }); })
        .def(
            "__eq__",
            [](Self left, Self right) {
                return guarded([&] { return left.value == right.value; });
            },
            nb::is_operator(), nb::sig("def __eq__(self, other: object, /) -> bool"))
        .def(
            "__ne__",
            [](Self left, Self right) {
                return guarded([&] { return !(left.value == right.value); });
            },
            nb::is_operator(), nb::sig("def __ne__(self, other: object, /) -> bool"))
        .def("__hash__", [](Self self) { return guarded([&] { return self.value.hash(); }); })
        .def("__repr__",
             [](Self self) { return guarded([&] { return self.value.repr(python_quote); }); })
        // Immutable: a copy is the selector itself, as a frozen dataclass's
        // copy was equal to it.
        .def(
            "__copy__", [](nb::handle self) { return nb::borrow(self); },
            nb::sig("def __copy__(self) -> Selector"))
        .def(
            "__deepcopy__", [](nb::handle self, nb::handle /*memo*/) { return nb::borrow(self); },
            nb::arg("memo"), nb::sig("def __deepcopy__(self, memo: object) -> Selector"));
}

} // namespace

void add_selectors(nb::module_ &m) {
    bind_types(m);
    m.def(
        "numeric_columns",
        [] { return guarded([] { return BoundSelector(select::Selector::numeric()); }); },
        nb::sig("def numeric_columns() -> Selector"), numeric_doc);
    m.def(
        "text_columns",
        [] { return guarded([] { return BoundSelector(select::Selector::string()); }); },
        nb::sig("def text_columns() -> Selector"), string_doc);
    m.def("to_selector", &to_selector, nb::arg("value"),
          // A sequence named without collections.abc: stubgen would import it
          // with a from-import, which the formatter moves.
          nb::sig("def to_selector(value: Selector | str | list[str] | tuple[str, ...]) -> "
                  "Selector"),
          to_selector_doc);
    m.def(
        "_live_selectors", [] { return live_selectors.load(); },
        "Return how many bound selectors are alive, for the test that none leaks.");
}

} // namespace sq::bindings
