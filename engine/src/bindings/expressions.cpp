/// @file
/// The bridge, node by node. A constant (a literal, a cast of one, a
/// negative float, a list or struct of constants) goes to Python through
/// duckdb-python's own value-to-Python conversion as
/// `duckdb.ConstantExpression` of that value, when that expression's text
/// parses back to the same tree: so a Python constant keeps the text its
/// constructor gave it. Every other node goes by the constructor or Python
/// operator that builds it, and a node with none is refused, never passed as
/// text.
#include "bindings/expressions.hpp"

#include "bindings/guard.hpp"
#include "core/error.hpp"
#include "expr/helpers.hpp"
#include "expr/tree.hpp"

#include "duckdb/common/enum_util.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_properties.hpp"
#include "duckdb/parser/expression/case_expression.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/expression/comparison_expression.hpp"
#include "duckdb/parser/expression/conjunction_expression.hpp"
#include "duckdb/parser/expression/constant_expression.hpp"
#include "duckdb/parser/expression/function_expression.hpp"
#include "duckdb/parser/expression/operator_expression.hpp"
#include "duckdb/parser/expression/type_expression.hpp"
#include "duckdb/parser/literal.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/qualified_name.hpp"
#include "duckdb/parser/result_modifier.hpp"
#include "duckdb_python/python_objects.hpp"

#include <nanobind/nanobind.h>
// nanobind's caster for std::string, which the calls below use through
// templates, so no symbol of it is named here.
#include <nanobind/stl/string.h> // IWYU pragma: keep

#include <cstddef>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// Return Python's text of a string, every byte kept.
/// @param text The text, UTF-8.
/// @return It as a Python str.
nb::str py_str(const std::string &text) {
    return nb::str(text.c_str(), text.size());
}

/// Return the refusal of a node the bridge has no constructor for.
/// @param node The node.
/// @return The error: a bug of sqlearn's, as no step builds such a node.
core::Error not_carried(const duckdb::ParsedExpression &node) {
    return {std::format("the expression {} holds a node kind the bridge does not carry ({})",
                        node.ToString(),
                        duckdb::ExpressionClassToString(node.GetExpressionClass())),
            "the bridge to Python carries the nodes sqlearn's steps build: columns, constants, "
            "calls, casts, CASE, COALESCE and the comparison, conjunction and arithmetic operators",
            "please report it at https://github.com/glaucis/sqlearn/issues with this message"};
}

/// Return whether a call carries what no Python constructor gives it:
/// DISTINCT, FILTER, ORDER BY or EXPORT_STATE.
/// @param function The call.
/// @return Whether it does.
bool has_modifiers(const duckdb::FunctionExpression &function) {
    return function.Distinct() || function.Filter() ||
           (function.OrderBy() && !function.OrderBy()->orders.empty()) || function.ExportState();
}

/// Return the function's name when it has no schema, else nothing.
/// @param function The call.
/// @return Its one name.
std::optional<std::string> plain_name(const duckdb::FunctionExpression &function) {
    const auto &path = function.GetQualifiedName().Path();
    if (path.size() != 1) {
        return std::nullopt;
    }
    return path.front().GetIdentifierName();
}

std::optional<duckdb::Value> constant_value(const duckdb::ParsedExpression &node);

/// Return the value of a cast of a constant to a built-in type.
/// @param cast The cast.
/// @return Its value, or nothing.
std::optional<duckdb::Value> cast_value(const duckdb::CastExpression &cast) {
    if (cast.IsTryCast()) {
        return std::nullopt;
    }
    const auto child = constant_value(cast.Child());
    if (!child) {
        return std::nullopt;
    }
    const auto type = duckdb::UnboundType::TryDefaultBind(cast.TargetType());
    if (type.IsUnbound()) {
        return std::nullopt;
    }
    return child->DefaultCastAs(type);
}

/// Return the value of a negative float: DuckDB reads `-0.5::DOUBLE` as the
/// negation of a cast.
/// @param arguments The negation's arguments.
/// @return Its value, or nothing.
std::optional<duckdb::Value>
negation_value(const duckdb::vector<duckdb::FunctionArgument> &arguments) {
    if (arguments.size() != 1 || arguments.front().HasName()) {
        return std::nullopt;
    }
    const auto child = constant_value(arguments.front().GetExpression());
    if (!child || child->IsNull() || child->type().id() != duckdb::LogicalTypeId::DOUBLE) {
        return std::nullopt;
    }
    return duckdb::Value::DOUBLE(-child->GetValue<double>());
}

/// Return the value of a struct of constants, every field named.
/// @param arguments struct_pack's arguments.
/// @return Its value, or nothing.
std::optional<duckdb::Value>
struct_value(const duckdb::vector<duckdb::FunctionArgument> &arguments) {
    duckdb::child_list_t<duckdb::Value> fields;
    for (const auto &argument : arguments) {
        auto field = constant_value(argument.GetExpression());
        if (!argument.HasName() || !field) {
            return std::nullopt;
        }
        fields.emplace_back(argument.GetName(), std::move(*field));
    }
    return duckdb::Value::STRUCT(std::move(fields));
}

/// Return the value of a list of constants, each cast to the widest type
/// among them.
/// @param arguments list_value's arguments.
/// @return Its value, or nothing.
std::optional<duckdb::Value> list_value(const duckdb::vector<duckdb::FunctionArgument> &arguments) {
    duckdb::vector<duckdb::Value> items;
    auto type = duckdb::LogicalType(duckdb::LogicalTypeId::SQLNULL);
    for (const auto &argument : arguments) {
        auto item = constant_value(argument.GetExpression());
        if (argument.HasName() || !item) {
            return std::nullopt;
        }
        type = duckdb::LogicalType::DefaultForceMaxLogicalType(type, item->type());
        items.push_back(std::move(*item));
    }
    for (auto &item : items) {
        item = item.DefaultCastAs(type);
    }
    return duckdb::Value::LIST(type, std::move(items));
}

/// Return the value of a call that makes a constant: a negative float, a
/// struct or a list of constants.
/// @param function The call.
/// @return Its value, or nothing.
std::optional<duckdb::Value> call_value(const duckdb::FunctionExpression &function) {
    const auto name = plain_name(function);
    if (!name || has_modifiers(function)) {
        return std::nullopt;
    }
    const auto &arguments = function.GetArguments();
    if (function.IsOperator()) {
        return *name == "-" ? negation_value(arguments) : std::nullopt;
    }
    if (*name == "struct_pack") {
        return struct_value(arguments);
    }
    if (*name == "list_value") {
        return list_value(arguments);
    }
    return std::nullopt;
}

/// Return the value a constant node holds, when it is one: a literal, a
/// cast of a constant to a built-in type, a negative float, or a list or
/// struct of constants.
/// @param node The node.
/// @return Its value, or nothing when the node is no constant.
std::optional<duckdb::Value> constant_value(const duckdb::ParsedExpression &node) {
    const auto kind = node.GetExpressionClass();
    try {
        if (kind == duckdb::ExpressionClass::CONSTANT) {
            return node.Cast<duckdb::ConstantExpression>().GetLiteral().ToValue();
        }
        if (kind == duckdb::ExpressionClass::CAST) {
            return cast_value(node.Cast<duckdb::CastExpression>());
        }
        if (kind == duckdb::ExpressionClass::FUNCTION) {
            return call_value(node.Cast<duckdb::FunctionExpression>());
        }
        return std::nullopt;
    } catch (const duckdb::Exception &) {
        return std::nullopt; // no value DuckDB makes without a database
    }
}

/// Return whether SQL text parses to the tree `node`.
/// @param sql The text.
/// @param node The tree.
/// @return Whether it does; text that is no expression does not.
bool parses_to(const std::string &sql, const duckdb::ParsedExpression &node) {
    try {
        return expr::parse(sql)->Equals(node);
    } catch (const core::Error &) {
        return false;
    }
}

/// Return a Python object's text, every byte kept, a NUL included.
/// @param object The object.
/// @return `str(object)`, UTF-8.
/// @throws core::UserError When UTF-8 cannot hold it.
std::string text_of(nb::handle object) {
    return utf8(nb::str(object), "expression's text");
}

/// Return a text cut to its first 80 bytes or so, for a message, never in
/// the middle of a character.
/// @param text The text, UTF-8.
/// @return It whole, or its start and "...".
std::string shortened(const std::string &text) {
    constexpr std::size_t most = 80;
    if (text.size() <= most) {
        return text;
    }
    std::size_t end = most;
    constexpr unsigned char continuation_mask = 0xC0;
    constexpr unsigned char continuation = 0x80;
    while (end > 0 &&
           (static_cast<unsigned char>(text.at(end)) & continuation_mask) == continuation) {
        --end;
    }
    return text.substr(0, end) + "...";
}

/// Return a reason as a sentence: a capital first, a full stop last.
/// @param reason The reason, as DuckDB gave it.
/// @return The sentence.
std::string sentence(std::string reason) {
    if (!reason.empty() && reason.front() >= 'a' && reason.front() <= 'z') {
        reason.front() = static_cast<char>(reason.front() - 'a' + 'A');
    }
    if (!reason.ends_with('.')) {
        reason += '.';
    }
    return reason;
}

/// Return `duckdb.ConstantExpression` of a value, or nothing when Python
/// cannot hold the value (duckdb-python's conversion refuses its type or
/// range) or the constructor refuses it: the node then goes node by node.
/// @param value The value.
/// @param duckdb_module The duckdb module.
/// @return The expression, or nothing.
std::optional<nb::object> constant_expression(const duckdb::Value &value,
                                              const nb::module_ &duckdb_module) {
    try {
        const nb::object python_value =
            duckdb::PythonObject::FromValue(value, value.type(), duckdb::ClientProperties());
        return duckdb_module.attr("ConstantExpression")(python_value);
    } catch (const duckdb::Exception &) {
        return std::nullopt; // a type or range duckdb-python does not convert
    } catch (const nb::python_error &) {
        return std::nullopt; // Python's error, dropped with the exception
    }
}

/// Return `duckdb.ConstantExpression` of a constant node's Python value,
/// when its text parses back to the node itself.
/// @param node The node.
/// @param duckdb_module The duckdb module.
/// @return The expression, or nothing when the node is no constant or its
///     Python value prints as another tree.
std::optional<nb::object> as_constant(const duckdb::ParsedExpression &node,
                                      const nb::module_ &duckdb_module) {
    const auto value = constant_value(node);
    if (!value) {
        return std::nullopt;
    }
    auto candidate = constant_expression(*value, duckdb_module);
    if (candidate && parses_to(text_of(*candidate), node)) {
        return candidate;
    }
    return std::nullopt;
}

/// Return the name of Python's `operator` function for one of DuckDB's
/// operators on two arguments, or nothing.
/// @param op The operator, as DuckDB's parser names its function.
/// @return The function's name in Python's `operator` module.
std::optional<const char *> arithmetic(std::string_view op) {
    if (op == "+") {
        return "add";
    }
    if (op == "-") {
        return "sub";
    }
    if (op == "*") {
        return "mul";
    }
    if (op == "/") {
        return "truediv";
    }
    if (op == "//") {
        return "floordiv";
    }
    if (op == "%") {
        return "mod";
    }
    return std::nullopt;
}

/// Return the name of Python's `operator` function for a comparison, or
/// nothing.
/// @param type The comparison's type.
/// @return The function's name in Python's `operator` module.
std::optional<const char *> comparison(duckdb::ExpressionType type) {
    using duckdb::ExpressionType;
    if (type == ExpressionType::COMPARE_EQUAL) {
        return "eq";
    }
    if (type == ExpressionType::COMPARE_NOTEQUAL) {
        return "ne";
    }
    if (type == ExpressionType::COMPARE_LESSTHAN) {
        return "lt";
    }
    if (type == ExpressionType::COMPARE_GREATERTHAN) {
        return "gt";
    }
    if (type == ExpressionType::COMPARE_LESSTHANOREQUALTO) {
        return "le";
    }
    if (type == ExpressionType::COMPARE_GREATERTHANOREQUALTO) {
        return "ge";
    }
    return std::nullopt;
}

/// Return Python's `operator` function of that name.
/// @param name The function's name.
/// @return The function.
nb::object python_operator(const char *name) {
    return nb::module_::import_("operator").attr(name);
}

/// Return the Python expressions of a call's arguments, none named.
/// @param function The call.
/// @return Them, in their order.
std::vector<nb::object> arguments_to_python(const duckdb::FunctionExpression &function) {
    std::vector<nb::object> args;
    for (const auto &argument : function.GetArguments()) {
        if (argument.HasName()) {
            throw not_carried(function);
        }
        args.push_back(to_python(argument.GetExpression()));
    }
    return args;
}

/// Return a list of Python objects, for a call's `*args`.
/// @param objects The objects.
/// @return Them as a Python list.
nb::list as_list(const std::vector<nb::object> &objects) {
    nb::list out;
    for (const auto &object : objects) {
        out.append(object);
    }
    return out;
}

/// Return the Python expression of an operator DuckDB parses as a call:
/// the arithmetic on two arguments, and the negation of one.
/// @param function The call.
/// @return It, by Python's operator.
nb::object operator_to_python(const duckdb::FunctionExpression &function) {
    const auto args = arguments_to_python(function);
    const auto name = plain_name(function);
    if (name && args.size() == 2) {
        if (const auto op = arithmetic(*name)) {
            return python_operator(*op)(args.at(0), args.at(1));
        }
    }
    if (name && args.size() == 1 && *name == "-") {
        return python_operator("neg")(args.at(0));
    }
    throw not_carried(function);
}

/// Return the Python expression of a function call.
/// @param function The call.
/// @param duckdb_module The duckdb module.
/// @return It, by `duckdb.FunctionExpression` or Python's operator.
nb::object call_to_python(const duckdb::FunctionExpression &function,
                          const nb::module_ &duckdb_module) {
    if (has_modifiers(function)) {
        throw not_carried(function);
    }
    if (function.IsOperator()) {
        return operator_to_python(function);
    }
    const nb::list args = as_list(arguments_to_python(function));
    const auto &path = function.GetQualifiedName().Path();
    if (path.size() == 1) {
        return duckdb_module.attr("FunctionExpression")(py_str(path.front().GetIdentifierName()),
                                                        *args);
    }
    nb::list parts;
    for (const auto &part : path) {
        parts.append(py_str(part.GetIdentifierName()));
    }
    return duckdb_module.attr("FunctionExpression")(nb::tuple(parts), *args);
}

/// Return the Python expression of a column.
/// @param node The column.
/// @param duckdb_module The duckdb module.
/// @return It, by `duckdb.ColumnExpression` of its names, each exact.
nb::object column_to_python(const duckdb::ColumnRefExpression &node,
                            const nb::module_ &duckdb_module) {
    nb::list names;
    for (const auto &part : node.ColumnNames()) {
        names.append(py_str(part.GetIdentifierName()));
    }
    return duckdb_module.attr("ColumnExpression")(*names);
}

/// Return the Python expression of a cast.
/// @param node The cast.
/// @return It, by `.cast` of its type's SQL.
nb::object cast_to_python(const duckdb::CastExpression &node) {
    if (node.IsTryCast()) {
        throw not_carried(node);
    }
    return to_python(node.Child()).attr("cast")(node.TargetType().ToString());
}

/// Return the Python expression of CASE.
/// @param node The CASE.
/// @param duckdb_module The duckdb module.
/// @return It, by `duckdb.CaseExpression`, `.when` and `.otherwise`.
nb::object case_to_python(const duckdb::CaseExpression &node, const nb::module_ &duckdb_module) {
    nb::object out;
    for (const auto &check : node.CaseChecks()) {
        auto when = to_python(*check.when_expr);
        auto then = to_python(*check.then_expr);
        out = out.is_valid() ? out.attr("when")(when, then)
                             : duckdb_module.attr("CaseExpression")(when, then);
    }
    if (!out.is_valid()) {
        throw not_carried(node);
    }
    return out.attr("otherwise")(to_python(node.Else()));
}

/// Return the Python expression of a comparison.
/// @param node The comparison.
/// @return It, by Python's operator.
nb::object comparison_to_python(const duckdb::ComparisonExpression &node) {
    const auto name = comparison(node.GetExpressionType());
    if (!name) {
        throw not_carried(node);
    }
    return python_operator(*name)(to_python(node.Left()), to_python(node.Right()));
}

/// Return the Python expression of AND or OR, its children combined from
/// the left.
/// @param node The conjunction.
/// @return It, by Python's `&` or `|`.
nb::object conjunction_to_python(const duckdb::ConjunctionExpression &node) {
    const auto combine = python_operator(
        node.GetExpressionType() == duckdb::ExpressionType::CONJUNCTION_AND ? "and_" : "or_");
    nb::object out;
    for (const auto &child : node.GetChildren()) {
        auto next = to_python(*child);
        out = out.is_valid() ? combine(out, next) : next;
    }
    if (!out.is_valid()) {
        throw not_carried(node);
    }
    return out;
}

/// Return the Python expression of an operator: COALESCE, NOT, IS NULL and
/// IS NOT NULL.
/// @param node The operator.
/// @param duckdb_module The duckdb module.
/// @return It, by its constructor, Python's `~` or its method.
nb::object operator_to_python(const duckdb::OperatorExpression &node,
                              const nb::module_ &duckdb_module) {
    std::vector<nb::object> args;
    for (const auto &child : node.GetChildren()) {
        args.push_back(to_python(*child));
    }
    const auto type = node.GetExpressionType();
    if (type == duckdb::ExpressionType::OPERATOR_COALESCE) {
        return duckdb_module.attr("CoalesceOperator")(*as_list(args));
    }
    if (args.size() == 1 && type == duckdb::ExpressionType::OPERATOR_NOT) {
        return python_operator("invert")(args.at(0));
    }
    if (args.size() == 1 && type == duckdb::ExpressionType::OPERATOR_IS_NULL) {
        return args.at(0).attr("isnull")();
    }
    if (args.size() == 1 && type == duckdb::ExpressionType::OPERATOR_IS_NOT_NULL) {
        return args.at(0).attr("isnotnull")();
    }
    throw not_carried(node);
}

/// Return the Python expression of a node, alias aside.
/// @param node The node.
/// @param duckdb_module The duckdb module.
/// @return It.
nb::object node_to_python(const duckdb::ParsedExpression &node, const nb::module_ &duckdb_module) {
    if (auto constant = as_constant(node, duckdb_module)) {
        return std::move(*constant);
    }
    using duckdb::ExpressionClass;
    const auto kind = node.GetExpressionClass();
    if (kind == ExpressionClass::CONSTANT) {
        // A literal whose Python value prints otherwise (a number DuckDB
        // reads as a DECIMAL, a hex or bit string): its own text alone.
        return duckdb_module.attr("SQLExpression")(
            node.Cast<duckdb::ConstantExpression>().GetLiteral().ToString());
    }
    if (kind == ExpressionClass::COLUMN_REF) {
        return column_to_python(node.Cast<duckdb::ColumnRefExpression>(), duckdb_module);
    }
    if (kind == ExpressionClass::FUNCTION) {
        return call_to_python(node.Cast<duckdb::FunctionExpression>(), duckdb_module);
    }
    if (kind == ExpressionClass::CAST) {
        return cast_to_python(node.Cast<duckdb::CastExpression>());
    }
    if (kind == ExpressionClass::CASE) {
        return case_to_python(node.Cast<duckdb::CaseExpression>(), duckdb_module);
    }
    if (kind == ExpressionClass::COMPARISON) {
        return comparison_to_python(node.Cast<duckdb::ComparisonExpression>());
    }
    if (kind == ExpressionClass::CONJUNCTION) {
        return conjunction_to_python(node.Cast<duckdb::ConjunctionExpression>());
    }
    if (kind == ExpressionClass::OPERATOR) {
        return operator_to_python(node.Cast<duckdb::OperatorExpression>(), duckdb_module);
    }
    throw not_carried(node);
}

/// Return what `_round_trip` gives: the expression to C++ and back.
/// @param expression A duckdb.Expression.
/// @return `to_python(*from_python(expression))`.
nb::object round_trip(nb::handle expression) {
    return guarded([&] { return to_python(*from_python(expression)); });
}

/// Return the missing-value test of an expression, as Python's.
/// @param expression A duckdb.Expression.
/// @return `is_missing` of it.
nb::object is_missing_hook(nb::handle expression) {
    return guarded([&] { return to_python(*expr::is_missing(from_python(expression))); });
}

/// Return the grouped marker of three expressions, as Python's.
/// @param x The category's expression.
/// @param y The target's.
/// @param fold The fold's.
/// @return `target_stats` of them.
nb::object target_stats_hook(nb::handle x, nb::handle y, nb::handle fold) {
    return guarded([&] {
        return to_python(*expr::target_stats(from_python(x), from_python(y), from_python(fold)));
    });
}

/// Return the constant of a Python value, as Python's.
/// @param value Any value `duckdb.ConstantExpression` takes.
/// @return The constant, after its trip through the engine.
nb::object constant_hook(nb::handle value) {
    return guarded([&] { return to_python(*constant_from_python(value)); });
}

/// Return a name quoted as a SQL identifier.
/// @param name The name, a str.
/// @return It in double quotes, inner quotes doubled.
nb::object quote_hook(nb::handle name) {
    return guarded([&] { return py_str(expr::quote(utf8(name, "name"))); });
}

} // namespace

nb::object to_python(const duckdb::ParsedExpression &tree) {
    const nb::module_ duckdb_module = nb::module_::import_("duckdb");
    nb::object out = node_to_python(tree, duckdb_module);
    if (tree.HasAlias()) {
        out = out.attr("alias")(py_str(tree.GetAlias().GetIdentifierName()));
    }
    return out;
}

expr::Tree from_python(nb::handle expression) {
    const nb::object expression_type = nb::module_::import_("duckdb").attr("Expression");
    if (!nb::isinstance(expression, expression_type)) {
        // ascii(), so no text Python holds can fail the message itself.
        throw core::Error(
            std::format(
                "the bridge was handed {}, which is not a duckdb.Expression",
                nb::cast<std::string>(nb::module_::import_("builtins").attr("ascii")(expression))),
            "the bridge reads only DuckDB's expressions; a string or a value read as SQL "
            "would change what the user asked for",
            "please report it at https://github.com/glaucis/sqlearn/issues with this message");
    }
    const auto text = text_of(expression);
    try {
        return expr::parse(text);
    } catch (const core::Error &error) {
        // The user's expression, not sqlearn's text: their mistake.
        throw core::UserError(
            std::format("The expression {} does not parse in DuckDB.", shortened(text)),
            sentence(error.why()),
            "Nest it less deeply, as DuckDB reads at most 1000 levels: a long chain of + over "
            "many columns, for example, can be one call, such as list_sum([...]).");
    }
}

expr::Tree constant_from_python(nb::handle value) {
    return from_python(nb::module_::import_("duckdb").attr("ConstantExpression")(value));
}

void add_expressions(nb::module_ &m) {
    m.def("_round_trip", &round_trip, nb::arg("expression").none(),
          "Return the expression after its trip to the engine's tree and back.");
    m.def("_is_missing", &is_missing_hook, nb::arg("x"),
          "Return the expression of `x` being NULL or NaN.");
    m.def("_target_stats", &target_stats_hook, nb::arg("x"), nb::arg("y"), nb::arg("fold"),
          "Return the grouped marker `__sqlearn_target_stats(x, y, fold)`.");
    m.def("_constant", &constant_hook, nb::arg("value").none(),
          "Return the constant of a Python value, after its trip to the engine.");
    m.def("_quote", &quote_hook, nb::arg("name"), nb::sig("def _quote(name: str) -> object"),
          "Return a name as a SQL identifier, in double quotes.");
    guarded([&] {
        for (const auto &[name, marker] :
             {std::pair{"_QUANTILE", expr::quantile_marker}, std::pair{"_MODE", expr::mode_marker},
              std::pair{"_STD", expr::std_marker}, std::pair{"_VAR", expr::var_marker},
              std::pair{"_TARGET_STATS", expr::target_stats_marker}}) {
            m.attr(name) = py_str(std::string(marker));
        }
    });
}

} // namespace sq::bindings
