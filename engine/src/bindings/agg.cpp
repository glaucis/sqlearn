/// @file
/// `sq.agg` in Python: `Aggregate`, the bound agg::Aggregate, called with a
/// column for its expression (expr/aggregates.hpp) or without one for a new
/// aggregate with params merged in; equal, hashed and printed by the engine;
/// pickled through `sqlearn.agg.aggregates._rebuild(name, params)`, as the
/// old one was. `src/sqlearn/agg/aggregates.py` gives each built-in its name
/// and docstring. Each Python argument is classified here (an `isinstance`
/// is Python's) and its `repr` handed over, made only when a message needs
/// it; every rule is the engine's.
#include "agg/agg.hpp"
#include "bindings/expressions.hpp"
#include "bindings/guard.hpp"
#include "core/error.hpp"
#include "expr/aggregates.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>
// nanobind's str caster for nb::cast<std::string>. Without it this file
// would instantiate nanobind's generic caster under the same name as the
// other files' (and DuckDB's), and the link may keep this one: every
// cast<std::string> in the module, DuckDB's own included, would then fail
// with std::bad_cast.
#include <nanobind/stl/string.h> // IWYU pragma: keep

#include <atomic>
#include <cstddef>
#include <format>
#include <limits>
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// How many bound aggregates are alive, for the test that none leaks.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::size_t> live_aggregates{0};

/// An agg::Aggregate as Python holds it, counted while alive.
struct BoundAggregate {
    /// Hold `value`.
    /// @param value The aggregate.
    explicit BoundAggregate(agg::Aggregate value) : value(std::move(value)) { ++live_aggregates; }

    BoundAggregate(const BoundAggregate &other) : value(other.value) { ++live_aggregates; }
    BoundAggregate(BoundAggregate &&other) noexcept : value(std::move(other.value)) {
        ++live_aggregates;
    }
    BoundAggregate &operator=(const BoundAggregate &) = default;
    BoundAggregate &operator=(BoundAggregate &&) noexcept = default;
    ~BoundAggregate() { --live_aggregates; }

    /// The aggregate.
    agg::Aggregate value;
};

/// Return a C++ text as a Python str, every byte kept.
/// @param text UTF-8.
/// @return The str.
nb::str py_str(std::string_view text) {
    return nb::str(text.data(), text.size());
}

/// Return a value's `repr`, made when called.
/// @param value Any Python value.
/// @return Its repr, made with the GIL held (each binding holds it).
agg::Repr repr_of(nb::handle value) {
    return [object = nb::borrow(value)] { return utf8(nb::repr(object), "repr"); };
}

/// Return a str's UTF-8, or nothing when it holds a lone surrogate.
/// @param text A str.
/// @return Its UTF-8.
std::optional<std::string> text_of(nb::handle text) {
    Py_ssize_t size = 0;
    const char *data = PyUnicode_AsUTF8AndSize(text.ptr(), &size);
    if (data == nullptr) {
        PyErr_Clear(); // a lone surrogate: a text no method is named
        return std::nullopt;
    }
    return std::string(data, static_cast<std::size_t>(size));
}

/// Return one value classified as the old checks' `isinstance` calls saw it.
/// @param value Any Python value.
/// @return Its kind, value and `repr`.
agg::Given::Item item_of(nb::handle value) {
    using Is = agg::Given::Is;
    agg::Given::Item out;
    out.repr = repr_of(value);
    if (nb::isinstance<nb::bool_>(value)) {
        out.is = Is::boolean;
        out.boolean = nb::cast<bool>(value);
    } else if (nb::isinstance<nb::int_>(value)) {
        out.is = Is::number;
        out.number = PyLong_AsDouble(value.ptr());
        if (PyErr_Occurred() != nullptr) {
            PyErr_Clear(); // past a double: refused by any range
            out.number = std::numeric_limits<double>::infinity();
        }
    } else if (nb::isinstance<nb::float_>(value)) {
        out.is = Is::number;
        out.number = PyFloat_AsDouble(value.ptr());
    } else if (nb::isinstance<nb::str>(value)) {
        if (auto text = text_of(value)) {
            out.is = Is::text;
            out.text = std::move(*text);
        }
    } else if (nb::isinstance<nb::list>(value) || nb::isinstance<nb::tuple>(value)) {
        out.is = Is::sequence;
    }
    return out;
}

/// Return the params given by keyword, classified.
/// @param params The keywords and their values, in the order given.
/// @return The params.
std::vector<agg::Given> given_of(const nb::kwargs &params) {
    std::vector<agg::Given> out;
    out.reserve(params.size());
    for (const auto [key, value] : params) {
        agg::Given each;
        // Any str is a keyword; a lone surrogate kept, so none fails here.
        const nb::bytes encoded(key.attr("encode")("utf-8", "surrogatepass"));
        each.name = std::string(encoded.c_str(), encoded.size());
        each.name_repr = repr_of(key);
        each.value = item_of(value);
        if (each.value.is == agg::Given::Is::sequence) {
            for (const nb::handle item : value) {
                each.items.push_back(item_of(item));
            }
        }
        out.push_back(std::move(each));
    }
    return out;
}

/// Return a param's value as the old Python held it.
/// @param value The value.
/// @return A float, a str, a bool or a tuple of two floats.
nb::object python_value(const agg::Value &value) {
    return std::visit(
        []<typename T>(const T &held) -> nb::object {
            if constexpr (std::is_same_v<T, double>) {
                return nb::float_(held);
            } else if constexpr (std::is_same_v<T, std::string>) {
                return py_str(held);
            } else if constexpr (std::is_same_v<T, bool>) {
                return nb::bool_(held);
            } else if constexpr (std::is_same_v<T, agg::Pair>) {
                return nb::make_tuple(held.at(0), held.at(1));
            } else {
                return nb::none();
            }
        },
        value);
}

/// Return the params set as a dict, sorted by name, defaults left out.
/// @param aggregate The aggregate.
/// @return The dict.
nb::dict params_of(const agg::Aggregate &aggregate) {
    nb::dict out;
    for (const auto &param : aggregate.params()) {
        out[py_str(param.name)] = python_value(param.value);
    }
    return out;
}

/// Return whether a value is a duckdb.Expression.
/// @param value Any Python value.
/// @return True when it is one.
bool is_expression(nb::handle value) {
    return nb::isinstance(value, nb::module_::import_("duckdb").attr("Expression"));
}

/// Return a new bound aggregate, documented as the one it came from.
/// @param from The aggregate it came from.
/// @param value The new aggregate.
/// @return It, as Python holds it.
nb::object derived(nb::handle from, agg::Aggregate value) {
    nb::object out = nb::cast(BoundAggregate(std::move(value)));
    const nb::object own = nb::getattr(from, "__dict__", nb::none());
    if (nb::isinstance<nb::dict>(own)) {
        const auto dict = nb::borrow<nb::dict>(own);
        if (dict.contains("__doc__")) {
            nb::setattr(out, "__doc__", dict["__doc__"]);
        }
    }
    return out;
}

/// Return the expression over a column, or a new aggregate with params
/// merged in.
/// @param self The aggregate.
/// @param x The column, or None.
/// @param params The params, by keyword.
/// @return The expression, or the new aggregate.
nb::object call(nb::handle self, nb::handle x, const nb::kwargs &params) {
    return guarded([&]() -> nb::object {
        const auto &bound = nb::cast<const BoundAggregate &>(self);
        const auto given = given_of(params);
        auto merged = bound.value.with(given);
        if (x.is_none()) {
            return derived(self, std::move(merged));
        }
        if (!is_expression(x)) {
            merged.refuse_column(repr_of(x));
        }
        (void)merged.full(); // a missing param before the column is read
        return to_python(*expr::build(merged, from_python(x)));
    });
}

/// Return `x` as DOUBLE, NULL where it is missing.
/// @param x A duckdb.Expression.
/// @return The expression.
/// @throws nanobind::attribute_error When `x` is no expression, as the old
///     code's `x.isnull()` raised.
nb::object present(nb::handle x) {
    return guarded([&] {
        if (!is_expression(x)) {
            const auto type = nb::cast<std::string>(nb::handle(x.type()).attr("__name__"));
            throw nb::attribute_error(
                std::format("'{}' object has no attribute 'isnull'", type).c_str());
        }
        return to_python(*expr::present(from_python(x)));
    });
}

/// Return the built-in aggregate of a name.
/// @param name A name the catalogue has.
/// @return The aggregate.
BoundAggregate builtin(nb::handle name) {
    return guarded([&] {
        const agg::Aggregate *found = agg::lookup(utf8(name, "aggregate name"));
        if (found == nullptr) {
            throw core::Error(
                std::format("sqlearn has no built-in aggregate {}", utf8(nb::repr(name), "repr")),
                "only sqlearn.agg.aggregates asks for one, by a name it knows",
                "please report it at https://github.com/glaucis/sqlearn/issues");
        }
        return BoundAggregate(*found);
    });
}

/// Return the name of the built-in aggregate a value names, or None.
/// @param name Any hashable value.
/// @return The name, for a str naming one; None otherwise.
/// @throws nanobind::python_error When `name` is not hashable, as a dict's
///     lookup raised.
nb::object lookup(nb::handle name) {
    return guarded([&]() -> nb::object {
        (void)nb::hash(name);
        if (!nb::isinstance<nb::str>(name)) {
            return nb::none();
        }
        const auto text = text_of(name);
        if (!text || agg::lookup(*text) == nullptr) {
            return nb::none();
        }
        return nb::borrow(name);
    });
}

constexpr const char *aggregate_doc =
    R"(An aggregate: a value a step takes, and the expression it learns.

Called with a column, it returns the expression; called without one, a
new aggregate with the params given merged in. Two aggregates with the
same name and params are equal and print alike, so an aggregate is a
setting the learning store and a search can key on.

Attributes
----------
name : str
    The name after ``sq.agg.``.
params : dict of str to object
    The params set, defaults left out.
numeric_only : bool
    Whether the aggregate needs numbers.

Examples
--------
>>> import duckdb
>>> import sqlearn as sq
>>> sq.agg.quantile(q=0.9)
sq.agg.quantile(q=0.9)
>>> sq.agg.quantile(q=0.9) == sq.agg.quantile(q=0.9, method="linear")
True
>>> str(sq.agg.mean(duckdb.ColumnExpression("a"))).startswith("favg(")
True
)";

constexpr const char *call_doc =
    R"(Return the expression over `x`, or, without `x`, a new aggregate.

Parameters
----------
x : duckdb.Expression, optional
    The column to aggregate.
**params : object
    The aggregate's params, by keyword.

Returns
-------
duckdb.Expression or Aggregate
    The expression with `x`; else the aggregate with `params` set.

Raises
------
SqlearnError
    If a param is unknown or invalid, `x` is not an expression, or a
    required param is missing when `x` is given.

Examples
--------
>>> import duckdb
>>> import sqlearn as sq
>>> sq.agg.quantile(q=0.25)
sq.agg.quantile(q=0.25)
>>> expr = sq.agg.quantile(duckdb.ColumnExpression("a"), q=0.25)
>>> str(expr).startswith("__sqlearn_quantile(")
True
)";

/// Bind `Aggregate`, once a process: loading the module again (as the tests
/// do) finds it registered and reuses it.
/// @param m The _native module.
void bind_types(nb::module_ &m) {
    if (nb::type<BoundAggregate>().is_valid()) {
        m.attr("Aggregate") = nb::type<BoundAggregate>();
        return;
    }
    using Self = const BoundAggregate &;
    nb::class_<BoundAggregate>(m, "Aggregate", nb::dynamic_attr(), aggregate_doc)
        .def_prop_ro(
            "name", [](Self self) { return guarded([&] { return py_str(self.value.name()); }); },
            nb::sig("def name(self) -> str"))
        .def_prop_ro(
            "params", [](Self self) { return guarded([&] { return params_of(self.value); }); },
            nb::sig("def params(self) -> dict[str, object]"))
        .def_prop_ro("numeric_only", [](Self self) { return self.value.numeric_only(); })
        // Two overloads, as the old `@overload`s typed them: without a
        // column, an aggregate; with one (anything but None), its
        // expression, a value that is no expression refused by `call`.
        .def(
            "__call__",
            [](nb::handle self, const nb::none &x, const nb::kwargs &params) {
                return call(self, x, params);
            },
            nb::arg("x") = nb::none(), nb::arg("params"),
            nb::sig("def __call__(self, x: None = None, **params: object) -> Aggregate"), call_doc)
        .def("__call__", &call, nb::arg("x"), nb::arg("params"),
             nb::sig("def __call__(self, x: duckdb.Expression, **params: object) -> "
                     "duckdb.Expression"))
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
             [](Self self) { return guarded([&] { return py_str(self.value.repr()); }); })
        .def(
            "__reduce__",
            [](Self self) {
                return guarded([&] {
                    const nb::object rebuild =
                        nb::module_::import_("sqlearn.agg.aggregates").attr("_rebuild");
                    return nb::make_tuple(
                        rebuild, nb::make_tuple(py_str(self.value.name()), params_of(self.value)));
                });
            },
            nb::sig("def __reduce__(self) -> tuple[object, tuple[str, dict[str, object]]]"));
}

} // namespace

void add_agg(nb::module_ &m) {
    bind_types(m);
    m.def("agg_builtin", &builtin, nb::arg("name"),
          nb::sig("def agg_builtin(name: str) -> Aggregate"),
          "Return the built-in aggregate of a name, with no param set.");
    m.def("agg_lookup", &lookup, nb::arg("name"),
          nb::sig("def agg_lookup(name: object) -> str | None"),
          "Return the name of the built-in aggregate a value names, or None.");
    m.def("agg_present", &present, nb::arg("x"),
          nb::sig("def agg_present(x: object) -> duckdb.Expression"),
          "Return `x` as DOUBLE, or NULL where it is missing (NULL or NaN).");
    m.def(
        "agg_methods",
        [] {
            return guarded([] {
                return nb::make_tuple(py_str(agg::methods.at(0)), py_str(agg::methods.at(1)));
            });
        },
        nb::sig("def agg_methods() -> tuple[str, ...]"),
        "Return the quantile methods built, by numpy's names.");
    m.def(
        "_live_aggregates", [] { return live_aggregates.load(); },
        "Return how many bound aggregates are alive, for the test that none leaks.");
}

} // namespace sq::bindings
