/// @file
/// `sq.agg` in Python: `Aggregate`, the bound agg::Aggregate, called with a
/// column for its expression (expr/aggregates.hpp) or without one for a new
/// aggregate with params merged in; equal, hashed and printed by the engine;
/// pickled through `sqlearn.agg.aggregates._rebuild(name, params)`, as the
/// old one was. `src/sqlearn/agg/aggregates.py` gives each built-in its name
/// and docstring. Each Python argument is classified here (an `isinstance`
/// is Python's) and its `repr` handed over, made only when a message needs
/// it; every rule is the engine's.
///
/// An aggregate the user builds, `Aggregate(name, build, ...)`, is an
/// agg::Aggregate of the user's own (`agg::Aggregate::user`): its values are
/// Python objects held as agg::Object (`PyValue`), and its build and own
/// checks are kept in the instance's `__dict__` (`_build`, `_checks`, the
/// old attributes' names), which nanobind's collector support traverses, so
/// a build that closes over its own aggregate is a cycle Python frees. A
/// param value holding the aggregate itself is not collectable: the values
/// are shared between derived aggregates by `shared_ptr`, so no one
/// instance's traverse may count them.
#include "agg/agg.hpp"
#include "bindings/expressions.hpp"
#include "bindings/guard.hpp"
#include "core/error.hpp"
#include "expr/aggregates.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>
// nanobind's caster for nb::cast<std::string>, as guard.hpp says why.
#include <nanobind/stl/string.h> // IWYU pragma: keep

#include <atomic>
#include <cstddef>
#include <format>
#include <limits>
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <thread>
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

/// A user's value: a Python object, printed, hashed and compared as Python
/// does. Made with the GIL held, as every binding holds it; dropped on any
/// thread, the GIL taken for it.
class PyValue final : public agg::Object {
public:
    /// Hold `object`.
    /// @param object Any Python value.
    explicit PyValue(nb::object object) : object_(std::move(object)) {}

    PyValue(const PyValue &) = delete;
    PyValue(PyValue &&) = delete;
    PyValue &operator=(const PyValue &) = delete;
    PyValue &operator=(PyValue &&) = delete;

    /// Drop the value, taking the GIL when the thread lacks it: an aggregate
    /// may be dropped where the GIL is released (G3's steps keep aggregates
    /// across queries run without it). Once Python is finalised the
    /// reference is left, as no interpreter remains to take it.
    ~PyValue() override {
        if (Py_IsInitialized() == 0) {
            (void)object_.release();
            return;
        }
        const nb::gil_scoped_acquire gil;
        object_.reset();
    }

    /// Return the value held.
    /// @return It.
    [[nodiscard]] const nb::object &object() const { return object_; }

    [[nodiscard]] std::string repr() const override { return repr_text(object_); }

    [[nodiscard]] std::size_t hash() const override;

    [[nodiscard]] bool equals(const agg::Value &other) const override;

private:
    nb::object object_;
};

/// Return a Python value as a user's value.
/// @param value Any Python value.
/// @return It, held.
agg::Value held(nb::handle value) {
    return std::make_shared<const PyValue>(nb::borrow(value));
}

/// Return a value's `repr`, made when called.
/// @param value Any Python value.
/// @return Its repr, made with the GIL held (each binding holds it).
agg::Repr repr_of(nb::handle value) {
    return [object = nb::borrow(value)] { return repr_text(object); };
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

/// Say whether a value is a bool (see guard.hpp).
bool is_bool_value(nb::handle value) {
    if (nb::isinstance<nb::bool_>(value)) {
        return true;
    }
    // numpy's bool is no subclass of Python's: told by its type's module and
    // name, so numpy need not be imported here.
    const nb::handle type = value.type();
    const auto module_name = nb::getattr(type, "__module__", nb::none());
    const auto type_name = nb::getattr(type, "__name__", nb::none());
    if (!nb::isinstance<nb::str>(module_name) || !nb::isinstance<nb::str>(type_name)) {
        return false;
    }
    return nb::cast<std::string>(module_name) == "numpy" &&
           (nb::cast<std::string>(type_name) == "bool" ||
            nb::cast<std::string>(type_name) == "bool_");
}

/// Return one value classified as the old checks' `isinstance` calls saw it.
/// @param value Any Python value.
/// @return Its kind, value and `repr`.
agg::Given::Item item_of(nb::handle value) {
    using Is = agg::Given::Is;
    agg::Given::Item out;
    out.repr = repr_of(value);
    if (is_bool_value(value)) {
        out.is = Is::boolean;
        out.boolean = nb::cast<bool>(nb::bool_(value));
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
        each.as_given = held(value);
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
/// @return A float, a str, a bool, a tuple of two floats or the user's own
///     object.
/// @throws core::Error When a user's value is not this binding's.
nb::object python_value(const agg::Value &value) {
    return std::visit(
        []<typename T>(const T &held) -> nb::object {
            if constexpr (std::is_same_v<T, std::shared_ptr<const agg::Object>>) {
                const auto *own = dynamic_cast<const PyValue *>(held.get());
                if (own == nullptr) {
                    throw core::Error("an aggregate holds a value the Python binding did not make",
                                      "only the binding makes a user's values, a bug in sqlearn",
                                      core::report_line());
                }
                return own->object();
            }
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

/// Return the number a Python value equals, as Python compares: a bool as
/// 1.0 or 0.0; any other number (numpy's scalars, Fraction, Decimal, a
/// complex with no imaginary part) as the double it converts to, when it
/// equals that double. Called on hashable values only (`PyValue::hash`).
/// @param value Any Python value.
/// @return The number, or nothing.
std::optional<double> number_of(nb::handle value) {
    if (nb::isinstance<nb::bool_>(value)) {
        return nb::cast<bool>(value) ? 1.0 : 0.0;
    }
    if (nb::isinstance<nb::str>(value) || PyNumber_Check(value.ptr()) == 0) {
        return std::nullopt;
    }
    double out = 0.0;
    if (PyComplex_Check(value.ptr()) != 0) {
        out = PyComplex_RealAsDouble(value.ptr());
    } else {
        out = PyFloat_AsDouble(value.ptr());
    }
    if (PyErr_Occurred() != nullptr) {
        PyErr_Clear(); // past a double, or no float of it: equals no float
        return std::nullopt;
    }
    // A value the double rounds, or a complex with an imaginary part,
    // equals no float.
    if (!nb::float_(out).equal(value)) {
        return std::nullopt;
    }
    return out;
}

/// Return the plain value a Python value equals, as Python compares: a bool,
/// a number a double holds exactly, a str, or a tuple of two numbers. Its
/// hash is then the plain value's, as equal values hash alike.
/// @param value Any Python value.
/// @return The plain value, or nothing.
std::optional<agg::Value> plain_of(nb::handle value) {
    if (nb::isinstance<nb::bool_>(value)) {
        return agg::Value{nb::cast<bool>(value)};
    }
    if (const auto number = number_of(value)) {
        return agg::Value{*number};
    }
    if (nb::isinstance<nb::str>(value)) {
        auto text = text_of(value);
        return text ? std::optional<agg::Value>(std::move(*text)) : std::nullopt;
    }
    if (nb::isinstance<nb::tuple>(value) && nb::len(value) == 2) {
        std::vector<double> pair;
        for (const nb::handle item : value) {
            if (const auto number = number_of(item)) {
                pair.push_back(*number);
            }
        }
        if (pair.size() == 2) {
            return agg::Value{agg::Pair{pair.front(), pair.back()}};
        }
    }
    return std::nullopt;
}

std::size_t PyValue::hash() const {
    // Python's hash first: an unhashable value (a list, an array) stays
    // unhashable, as the old tuple of params was.
    const auto own = static_cast<std::size_t>(nb::hash(object_));
    if (const auto plain = plain_of(object_)) {
        return agg::hash_of(*plain);
    }
    return own;
}

bool PyValue::equals(const agg::Value &other) const {
    return object_.equal(python_value(other));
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

/// Return a new bound aggregate, documented and signed as the one it came
/// from: the instance's own attributes (`__doc__`, `__signature__`) copied.
/// @param from The aggregate it came from.
/// @param value The new aggregate.
/// @return It, as Python holds it.
nb::object derived(nb::handle from, agg::Aggregate value) {
    nb::object out = nb::cast(BoundAggregate(std::move(value)));
    const nb::object own = nb::getattr(from, "__dict__", nb::none());
    if (nb::isinstance<nb::dict>(own)) {
        for (const auto [key, attribute] : nb::borrow<nb::dict>(own)) {
            nb::setattr(out, key, attribute);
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
        const bool user = bound.value.kind() == agg::Kind::user;
        const auto given = given_of(params);
        agg::Aggregate::OwnCheck own;
        if (user) {
            // The user's own check of a param: check(name, value), as the
            // old `_merge` called it; what it raises passes as it is.
            own = [self, name = py_str(bound.value.name())](const agg::Given &each) {
                const nb::object check =
                    nb::getattr(self, "_checks").attr("__getitem__")(py_str(each.name));
                return held(check(name, python_value(each.as_given)));
            };
        }
        auto merged = bound.value.with(given, own);
        if (x.is_none()) {
            return derived(self, std::move(merged));
        }
        const nb::object type = expression_type();
        if (!is_expression(x, type)) {
            merged.refuse_column(repr_of(x));
        }
        const auto full = merged.full(); // a missing param before the column is read
        if (!user) {
            return to_python(*expr::build(merged, from_python(x)));
        }
        // The user's build, build(x, **params), every param by keyword.
        nb::dict keywords;
        for (const auto &param : full) {
            keywords[py_str(param.name)] = python_value(param.value);
        }
        const nb::object build = nb::getattr(self, "_build");
        const nb::object built =
            nb::steal(PyObject_Call(build.ptr(), nb::make_tuple(x).ptr(), keywords.ptr()));
        if (!built.is_valid()) {
            throw nb::python_error();
        }
        if (!is_expression(built, type)) {
            merged.refuse_built(repr_of(built));
        }
        return to_python(*from_python(built));
    });
}

/// Return a mapping as a dict, as the old `dict(value or {})`.
/// @param value A mapping, an iterable of pairs, or anything false.
/// @return The dict.
nb::dict dict_of(nb::handle value) {
    const int truth = PyObject_IsTrue(value.ptr());
    if (truth < 0) {
        throw nb::python_error();
    }
    if (truth == 0) {
        return {};
    }
    return nb::borrow<nb::dict>(nb::module_::import_("builtins").attr("dict")(value));
}

/// Return the aggregate a user builds, as the old `Aggregate(...)` made it.
/// @param name The name after `sq.agg.`.
/// @param build Takes the column and every param by keyword.
/// @param defaults Each param it takes, with its default.
/// @param numeric_only Whether it needs numbers.
/// @param params The params set, kept as given.
/// @param checks Per param, a check returning its normalised value.
/// @param doc Its docstring, or None for the class's.
/// @return The aggregate.
nb::object make(const nb::str &name, const nb::object &build, const nb::object &defaults,
                bool numeric_only, const nb::object &params, const nb::object &checks,
                const nb::object &doc) {
    return guarded([&] {
        const nb::dict own = dict_of(checks);
        std::vector<agg::Takes> takes;
        for (const auto [key, value] : dict_of(defaults)) {
            takes.push_back({utf8(key, "param name"), held(value), own.contains(key)});
        }
        std::vector<agg::Param> set;
        for (const auto [key, value] : dict_of(params)) {
            set.push_back({utf8(key, "param name"), held(value)});
        }
        nb::object out = nb::cast(BoundAggregate(agg::Aggregate::user(
            utf8(name, "aggregate name"), numeric_only, std::move(takes), std::move(set))));
        nb::setattr(out, "_build", build);
        nb::setattr(out, "_checks", own);
        nb::setattr(out, "__signature__",
                    nb::module_::import_("sqlearn.agg.aggregates").attr("_SIGNATURE"));
        if (!doc.is_none()) {
            nb::setattr(out, "__doc__", doc);
        }
        return out;
    });
}

/// Return `x` as DOUBLE, NULL where it is missing.
/// @param x A duckdb.Expression.
/// @return The expression.
/// @throws nanobind::attribute_error When `x` is no expression, as the old
///     code's `x.isnull()` raised.
nb::object present(nb::handle x) {
    return guarded([&] {
        if (!is_expression(x, expression_type())) {
            refuse_not_expression(x);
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
            throw core::Error(std::format("sqlearn has no built-in aggregate {}", repr_text(name)),
                              "only sqlearn.agg.aggregates asks for one, by a name it knows",
                              core::report_line());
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

Parameters
----------
name : str
    The name after ``sq.agg.``.
build : callable
    Takes the column and every param by keyword; returns the expression.
defaults : mapping of str to object, optional
    Each param the aggregate takes, with its default; a required param
    has none.
numeric_only : bool, default True
    Whether the aggregate needs numbers (False: any type, such as text).
params : mapping of str to object, optional
    The params set so far, defaults left out.
checks : mapping of str to callable, optional
    Per param, a check returning its normalised value or raising.
doc : str, optional
    The docstring of this aggregate.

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
        .def(nb::new_(&make), nb::arg("name"), nb::arg("build"), nb::kw_only(),
             nb::arg("defaults") = nb::none(), nb::arg("numeric_only") = true,
             nb::arg("params") = nb::none(), nb::arg("checks") = nb::none(),
             nb::arg("doc") = nb::none())
        .def_prop_ro(
            "name", [](Self self) { return guarded([&] { return py_str(self.value.name()); }); },
            nb::sig("def name(self) -> str"), "The name after ``sq.agg.``.")
        .def_prop_ro(
            "params", [](Self self) { return guarded([&] { return params_of(self.value); }); },
            nb::sig("def params(self) -> dict[str, object]"), "The params set, defaults left out.")
        .def_prop_ro(
            "numeric_only",
            [](Self self) { return guarded([&] { return self.value.numeric_only(); }); },
            nb::sig("def numeric_only(self) -> bool"), "Whether the aggregate needs numbers.")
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

/// Drop a user's aggregate holding `make()` as a param on a thread that does
/// not hold the GIL, the param's last reference with it.
/// @param make Returns the param's value.
void drop_without_gil(nb::handle make) {
    guarded([&] {
        std::vector<agg::Param> set;
        set.push_back({"p", held(make())});
        auto aggregate =
            std::make_optional(agg::Aggregate::user("dropped", true, {}, std::move(set)));
        const nb::gil_scoped_release released;
        std::thread([&aggregate] { aggregate.reset(); }).join();
    });
}

} // namespace

agg::Given::Item classify(nb::handle value) {
    return item_of(value);
}

bool is_bool(nb::handle value) {
    return is_bool_value(value);
}

std::optional<agg::Aggregate> aggregate_of(nb::handle value) {
    if (!nb::isinstance<BoundAggregate>(value)) {
        return std::nullopt;
    }
    return nb::cast<const BoundAggregate &>(value).value;
}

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
        "_live_aggregates", [] { return guarded([] { return live_aggregates.load(); }); },
        "Return how many bound aggregates are alive, for the test that none leaks.");
    m.def("_drop_without_gil", &drop_without_gil, nb::arg("make"),
          "Drop an aggregate holding make() as a param on a thread without the GIL.");
}

} // namespace sq::bindings
