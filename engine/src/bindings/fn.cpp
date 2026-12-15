/// @file
/// `sq.fn` in Python: the column functions, which `src/sqlearn/fn.py` gives
/// their names and docstrings. A user's plain value becomes the constant
/// `duckdb.ConstantExpression` makes of it, as the old `sq.fn` did (a str is
/// a string constant, never a column), and any value DuckDB has no constant
/// for is refused by DuckDB's own error, before the engine sees it.
#include "bindings/expressions.hpp"
#include "bindings/guard.hpp"
#include "expr/functions.hpp"
#include "expr/helpers.hpp"
#include "expr/tree.hpp"

#include "duckdb/common/exception.hpp"

#include <nanobind/nanobind.h>

#include <format>
#include <memory> // IWYU pragma: keep
#include <string>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// Return whether a value is a duckdb.Expression.
/// @param value Any Python value.
/// @return True when it is one.
bool is_expression(nb::handle value) {
    return nb::isinstance(value, nb::module_::import_("duckdb").attr("Expression"));
}

/// Return the tree of an argument: an expression as it is, any other value
/// as the constant DuckDB makes of it.
/// @param value A duckdb.Expression or a plain value.
/// @return Its tree.
expr::Tree operand(nb::handle value) {
    return is_expression(value) ? from_python(value) : constant_from_python(value);
}

/// Return the trees of the arguments of a variadic function, in order.
/// @param xs The arguments.
/// @return Their trees.
std::vector<expr::Tree> operands(const nb::args &xs) {
    std::vector<expr::Tree> trees;
    trees.reserve(xs.size());
    for (const nb::handle x : xs) {
        trees.push_back(operand(x));
    }
    return trees;
}

/// Bind a function of one argument.
/// @param m The _native module.
/// @param name The name in `_native`.
/// @param signature Its stub, a string literal nanobind keeps.
/// @param build The engine's function.
template <typename Build>
void def_unary(nb::module_ &m, const char *name, const char *signature, Build build) {
    m.def(
        name,
        [build](nb::handle x) { return guarded([&] { return to_python(*build(operand(x))); }); },
        nb::arg("x"), nb::sig(signature));
}

/// Bind a function of any number of arguments.
/// @param m The _native module.
/// @param name The name in `_native`.
/// @param signature Its stub, a string literal nanobind keeps.
/// @param build The engine's function.
template <typename Build>
void def_variadic(nb::module_ &m, const char *name, const char *signature, Build build) {
    m.def(
        name,
        [build](const nb::args &xs) {
            return guarded([&] { return to_python(*build(operands(xs))); });
        },
        nb::sig(signature));
}

/// Return the missing-value test of an expression.
/// @param x A duckdb.Expression.
/// @return `x IS NULL OR isnan(x::DOUBLE)`.
/// @throws nanobind::attribute_error When `x` is no expression, as the old
///     code's `x.isnull()` raised.
nb::object is_missing(nb::handle x) {
    return guarded([&] {
        if (!is_expression(x)) {
            const auto type = nb::cast<std::string>(nb::handle(x.type()).attr("__name__"));
            throw nb::attribute_error(
                std::format("'{}' object has no attribute 'isnull'", type).c_str());
        }
        return to_python(*expr::is_missing(from_python(x)));
    });
}

/// Return the constant of a plain value.
/// @param v Any value `duckdb.ConstantExpression` takes.
/// @return The constant.
nb::object constant(nb::handle v) {
    return guarded([&] { return to_python(*constant_from_python(v)); });
}

/// Return the coalesce of the arguments.
/// @param xs The arguments, any number but none.
/// @return `COALESCE(x, ...)`.
/// @throws duckdb::InvalidInputException When there is none, as DuckDB's
///     own `CoalesceOperator()` refused.
nb::object coalesce(const nb::args &xs) {
    return guarded([&] {
        if (xs.size() == 0) {
            throw duckdb::InvalidInputException("Please provide at least one argument");
        }
        return to_python(*expr::coalesce(operands(xs)));
    });
}

} // namespace

void add_fn(nb::module_ &m) {
    def_unary(m, "fn_ln", "def fn_ln(x: object) -> duckdb.Expression", expr::ln);
    def_unary(m, "fn_log10", "def fn_log10(x: object) -> duckdb.Expression", expr::log10);
    def_unary(m, "fn_exp", "def fn_exp(x: object) -> duckdb.Expression", expr::exp);
    def_unary(m, "fn_sqrt", "def fn_sqrt(x: object) -> duckdb.Expression", expr::sqrt);
    def_unary(m, "fn_abs", "def fn_abs(x: object) -> duckdb.Expression", expr::abs);
    def_unary(m, "fn_lower", "def fn_lower(x: object) -> duckdb.Expression", expr::lower);
    def_unary(m, "fn_upper", "def fn_upper(x: object) -> duckdb.Expression", expr::upper);
    def_variadic(m, "fn_least", "def fn_least(*xs: object) -> duckdb.Expression", expr::least);
    def_variadic(m, "fn_greatest", "def fn_greatest(*xs: object) -> duckdb.Expression",
                 expr::greatest);
    m.def("fn_coalesce", &coalesce, nb::sig("def fn_coalesce(*xs: object) -> duckdb.Expression"));
    m.def("fn_is_missing", &is_missing, nb::arg("x"),
          nb::sig("def fn_is_missing(x: object) -> duckdb.Expression"));
    m.def("fn_const", &constant, nb::arg("v").none(),
          nb::sig("def fn_const(v: object) -> duckdb.Expression"));
}

} // namespace sq::bindings
