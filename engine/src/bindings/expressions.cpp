/// @file
/// The bridge, node by node. A constant (a literal, a cast of one, a
/// negative float, a list or struct of constants) goes to Python through
/// duckdb-python's own value-to-Python conversion as
/// `duckdb.ConstantExpression` of that value, when that expression's text
/// parses back to the same tree: so a Python constant keeps the text its
/// constructor gave it. Every other node goes by the constructor, method or
/// Python operator that builds it, so its text is the one Python writes. A
/// node no Python builder makes (IS DISTINCT FROM, NOT LIKE, GLOB, a window,
/// a subquery, a DISTINCT other than count's) crosses as
/// `duckdb.SQLExpression` of DuckDB's own SQL for it, checked to parse back
/// to the same node: the user's expression passes through, as the old sq.fn
/// passed it. Only a node whose SQL cannot be printed or does not parse back
/// is refused.
#include "bindings/expressions.hpp"

#include "bindings/guard.hpp"
#include "bindings/session.hpp"
#include "core/error.hpp"
#include "expr/helpers.hpp"
#include "expr/tree.hpp"

#include "duckdb/common/enum_util.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/enums/order_type.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/serializer/serialization_data.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/typedefs.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/client_properties.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/setting_info.hpp"
#include "duckdb/parser/expression/between_expression.hpp"
#include "duckdb/parser/expression/case_expression.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/collate_expression.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/expression/comparison_expression.hpp"
#include "duckdb/parser/expression/conjunction_expression.hpp"
#include "duckdb/parser/expression/constant_expression.hpp"
#include "duckdb/parser/expression/function_expression.hpp"
#include "duckdb/parser/expression/lambda_expression.hpp"
#include "duckdb/parser/expression/operator_expression.hpp"
#include "duckdb/parser/expression/type_expression.hpp"
#include "duckdb/parser/literal.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/parser_options.hpp"
#include "duckdb/parser/qualified_name.hpp"
#include "duckdb/parser/result_modifier.hpp"
#include "duckdb_python/pyconnection/pyconnection.hpp"
#include "duckdb_python/python_objects.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>
// nanobind's caster for std::string, which the calls below use through
// templates, so no symbol of it is named here.
#include <nanobind/stl/string.h> // IWYU pragma: keep

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <ranges>
#include <string>
#include <string_view>
#include <unordered_map>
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

/// Return the refusal of a node the bridge cannot carry: no Python builder
/// makes it, and no SQL text is it.
/// @param node The node.
/// @param reason Why its SQL will not do, a phrase.
/// @return The error: a bug of sqlearn's or of DuckDB's printer, as every
///     node DuckDB parses prints as SQL that parses back to it.
core::Error not_carried(const duckdb::ParsedExpression &node, std::string_view reason) {
    return {std::format("the bridge cannot carry an expression node of class {}: {}",
                        duckdb::ExpressionClassToString(node.GetExpressionClass()), reason),
            "a node no Python builder makes crosses to Python as duckdb.SQLExpression of its "
            "SQL, which must print and parse back to the same node",
            core::report_line() + " with this message"};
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

/// The values and Python expressions of one tree's nodes, each computed
/// once, children before their parents, by a walk with an explicit stack
/// (ADR 0098: no recursion, so no depth DuckDB's parser takes overflows the
/// bridge's stack).
struct Walk {
    /// What a node gave: its Python expression, or the error it raised,
    /// raised again only where a parent's builder asks for the node, so a
    /// node no builder reads (a child of a constant, or of a node crossing
    /// as its SQL) raises nothing.
    struct Converted {
        nb::object object;
        std::exception_ptr error;
    };
    /// The value of each node that is a constant.
    std::unordered_map<const duckdb::ParsedExpression *, std::optional<duckdb::Value>> values;
    /// The depth of each node's subtree: 1 for a leaf.
    std::unordered_map<const duckdb::ParsedExpression *, std::size_t> depths;
    /// The Python expression of each node a parent asks for.
    std::unordered_map<const duckdb::ParsedExpression *, Converted> objects;
    /// Whether this walk converts nodes to Python: a node asked for and not
    /// yet converted is then `Missing`, for `to_python` to convert first.
    bool converting = false;
};

/// A node a builder asked for before it was converted: `to_python` converts
/// it, then runs the builder again. No builder catches a std::exception
/// around its asking (`sql_to_python`'s handler holds the printing alone).
struct Missing : std::exception {
    explicit Missing(const duckdb::ParsedExpression &asked) : node(&asked) {}
    const duckdb::ParsedExpression *node;
};

/// @return The walk in progress on this thread, if any.
Walk *&active_walk() {
    thread_local Walk *walk = nullptr;
    return walk;
}

/// Make a walk the thread's own for a scope, and give back the one before.
class Active {
public:
    explicit Active(Walk &walk) : before_(active_walk()) { active_walk() = &walk; }
    Active(const Active &) = delete;
    Active(Active &&) = delete;
    Active &operator=(const Active &) = delete;
    Active &operator=(Active &&) = delete;
    ~Active() { active_walk() = before_; }

private:
    Walk *before_;
};

std::optional<duckdb::Value> constant_value(const duckdb::ParsedExpression &node);
nb::object converted(const duckdb::ParsedExpression &node);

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
/// struct of constants. Its children's values are read from the walk.
/// @param node The node.
/// @return Its value, or nothing when the node is no constant.
std::optional<duckdb::Value> value_of(const duckdb::ParsedExpression &node) {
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
    // duckdb-python prints a constant by recursion through C (its generators),
    // whose limit Windows reaches first, about 750 levels: a constant nested
    // deeper than this crosses node by node on every place, the same text
    // everywhere, and no printing is tried and failed at each level.
    constexpr std::size_t deepest_constant = 256;
    if (const auto *walk = active_walk()) {
        if (const auto found = walk->depths.find(&node);
            found != walk->depths.end() && found->second > deepest_constant) {
            return std::nullopt;
        }
    }
    const auto value = constant_value(node);
    if (!value) {
        return std::nullopt;
    }
    auto candidate = constant_expression(*value, duckdb_module);
    if (!candidate) {
        return std::nullopt;
    }
    std::string text;
    try {
        text = text_of(*candidate);
    } catch (const nb::python_error &error) {
        if (!error.matches(PyExc_Exception)) {
            throw; // KeyboardInterrupt and its kind stop the bridge
        }
        // duckdb-python's printer cannot write it (a list nested deeper than
        // its recursion goes, on Windows' smaller C stack): node by node.
        return std::nullopt;
    }
    if (parses_to(text, node)) {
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

/// A Python expression, or nothing when no Python builder makes the node:
/// the node then crosses as its SQL (sql_to_python).
using Built = std::optional<nb::object>;

/// Return a call's arguments as Python expressions: the positional ones,
/// then the named ones by name.
/// @param function The call.
/// @return Them, or nothing when a named argument comes before a
///     positional one or a name comes twice, which Python's `fn` cannot
///     write.
std::optional<std::pair<nb::list, nb::dict>>
call_arguments(const duckdb::FunctionExpression &function) {
    nb::list positional;
    nb::dict named;
    for (const auto &argument : function.GetArguments()) {
        auto value = converted(argument.GetExpression());
        if (!argument.HasName()) {
            if (nb::len(named) != 0) {
                return std::nullopt;
            }
            positional.append(value);
            continue;
        }
        const auto name = py_str(argument.GetName().GetIdentifierName());
        if (named.contains(name)) {
            return std::nullopt;
        }
        named[name] = value;
    }
    return std::pair{positional, named};
}

/// Return the Python expressions of a call's arguments, when none is named.
/// @param function The call.
/// @return Them, in their order, or nothing.
std::optional<std::vector<nb::object>>
positional_arguments(const duckdb::FunctionExpression &function) {
    std::vector<nb::object> args;
    for (const auto &argument : function.GetArguments()) {
        if (argument.HasName()) {
            return std::nullopt;
        }
        args.push_back(converted(argument.GetExpression()));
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

/// Return the operands of a chain of `||`, flattened from the left, as
/// Python's `concat` writes `a || b || c` and DuckDB reads it back.
/// @param function A `||` call.
/// @return The operands, in order.
std::vector<const duckdb::ParsedExpression *>
concat_operands(const duckdb::FunctionExpression &function) {
    // Walk the left spine with a loop, outermost first, then reverse.
    std::vector<const duckdb::ParsedExpression *> rights;
    const duckdb::FunctionExpression *at = &function;
    while (true) {
        const auto &arguments = at->GetArguments();
        rights.push_back(&arguments.at(1).GetExpression());
        const auto &left = arguments.at(0).GetExpression();
        const auto *inner = left.GetExpressionClass() == duckdb::ExpressionClass::FUNCTION
                                ? &left.Cast<duckdb::FunctionExpression>()
                                : nullptr;
        if (inner == nullptr || !inner->IsOperator() || plain_name(*inner) != "||" ||
            inner->GetArguments().size() != 2 || has_modifiers(*inner) || inner->HasAlias() ||
            inner->GetArguments().at(0).HasName() || inner->GetArguments().at(1).HasName()) {
            rights.push_back(&left);
            break;
        }
        at = inner;
    }
    return {rights.rbegin(), rights.rend()};
}

/// Return the Python expression of a chain of `||`.
/// @param function A `||` call.
/// @return It, by `.concat` of the chain's operands.
nb::object concat_to_python(const duckdb::FunctionExpression &function) {
    const auto operands = concat_operands(function);
    nb::list rest;
    for (std::size_t i = 1; i < operands.size(); ++i) {
        rest.append(converted(*operands.at(i)));
    }
    return converted(*operands.front()).attr("concat")(*rest);
}

/// Return the Python expression of an operator DuckDB parses as a call:
/// the arithmetic on two arguments, the negation of one, `||`, LIKE and
/// ILIKE.
/// @param function The call.
/// @return It, by Python's operator or the method that writes it.
Built operator_to_python(const duckdb::FunctionExpression &function) {
    const auto name = plain_name(function);
    const auto &arguments = function.GetArguments();
    if (!name || std::ranges::any_of(arguments, [](const auto &a) { return a.HasName(); })) {
        return std::nullopt;
    }
    if (arguments.size() == 2 && *name == "||") {
        return concat_to_python(function);
    }
    const auto positional = positional_arguments(function);
    if (!positional) {
        return std::nullopt;
    }
    const auto &args = *positional;
    if (args.size() == 2) {
        if (const auto op = arithmetic(*name)) {
            return python_operator(*op)(args.at(0), args.at(1));
        }
        if (*name == "~~") {
            return args.at(0).attr("like")(args.at(1));
        }
        if (*name == "~~*") {
            return args.at(0).attr("ilike")(args.at(1));
        }
    }
    if (args.size() == 1 && *name == "-") {
        return python_operator("neg")(args.at(0));
    }
    return std::nullopt;
}

/// Return the Python expression of LIKE or ILIKE with ESCAPE, which DuckDB
/// reads as `like_escape` or `ilike_escape` of three arguments.
/// @param function The call.
/// @param name Its name.
/// @return It, by `.like` or `.ilike` with `escape=`, or nothing when the
///     escape is no text constant.
Built escape_to_python(const duckdb::FunctionExpression &function, const std::string &name) {
    const auto &arguments = function.GetArguments();
    if (arguments.size() != 3 || has_modifiers(function)) {
        return std::nullopt;
    }
    const auto escape = constant_value(arguments.at(2).GetExpression());
    const auto args = positional_arguments(function);
    if (!args || !escape || escape->IsNull() ||
        escape->type().id() != duckdb::LogicalTypeId::VARCHAR) {
        return std::nullopt;
    }
    return args->at(0).attr(name == "like_escape" ? "like" : "ilike")(
        args->at(1), nb::arg("escape") = py_str(escape->GetValue<std::string>()));
}

/// Return the Python expression of one key of an ORDER BY inside a call.
/// @param order The key.
/// @return It, with `.asc()`, `.desc()`, `.nulls_first()` or
///     `.nulls_last()` where the key gives them.
nb::object order_key(const duckdb::OrderByNode &order) {
    auto key = converted(*order.expression);
    if (order.type == duckdb::OrderType::ASCENDING) {
        key = key.attr("asc")();
    } else if (order.type == duckdb::OrderType::DESCENDING) {
        key = key.attr("desc")();
    }
    if (order.null_order == duckdb::OrderByNullType::NULLS_FIRST) {
        key = key.attr("nulls_first")();
    } else if (order.null_order == duckdb::OrderByNullType::NULLS_LAST) {
        key = key.attr("nulls_last")();
    }
    return key;
}

/// Return a call's ORDER BY and FILTER, added to its Python expression.
/// @param function The call.
/// @param out Its Python expression, without them.
/// @return It with them, by `.order_by` and `.where`.
nb::object with_modifiers(const duckdb::FunctionExpression &function, nb::object out) {
    if (function.OrderBy() && !function.OrderBy()->orders.empty()) {
        nb::list keys;
        for (const auto &order : function.OrderBy()->orders) {
            keys.append(order_key(order));
        }
        out = out.attr("order_by")(*keys);
    }
    if (function.Filter()) {
        out = out.attr("where")(converted(*function.Filter()));
    }
    return out;
}

/// Return the Python expression of a call without DISTINCT: by
/// `duckdb.FunctionExpression`, or `duckdb.fn` when an argument is named.
/// @param function The call.
/// @param duckdb_module The duckdb module.
/// @return It, or nothing.
Built plain_call(const duckdb::FunctionExpression &function, const nb::module_ &duckdb_module) {
    const auto arguments = call_arguments(function);
    if (!arguments) {
        return std::nullopt;
    }
    const auto &[positional, named] = *arguments;
    const auto &path = function.GetQualifiedName().Path();
    nb::object name;
    if (path.size() == 1) {
        name = py_str(path.front().GetIdentifierName());
    } else {
        nb::list parts;
        for (const auto &part : path) {
            parts.append(py_str(part.GetIdentifierName()));
        }
        name = nb::tuple(parts);
    }
    if (nb::len(named) == 0) {
        return duckdb_module.attr("FunctionExpression")(name, *positional);
    }
    return duckdb_module.attr("fn")(name, *positional, **named);
}

/// Return the Python expression of a function call.
/// @param function The call.
/// @param duckdb_module The duckdb module.
/// @return It, by the builder that writes it, or nothing.
Built call_to_python(const duckdb::FunctionExpression &function, const nb::module_ &duckdb_module) {
    if (function.ExportState()) {
        return std::nullopt;
    }
    const auto name = plain_name(function);
    if (name && (*name == "like_escape" || *name == "ilike_escape")) {
        return escape_to_python(function, *name);
    }
    if (function.IsOperator()) {
        return has_modifiers(function) ? std::nullopt : operator_to_python(function);
    }
    Built out;
    if (function.Distinct()) {
        // Python writes DISTINCT only as count(DISTINCT x), by n_unique.
        const auto args = positional_arguments(function);
        if (name != "count" || !args || args->size() != 1) {
            return std::nullopt;
        }
        out = args->front().attr("n_unique")();
    } else {
        out = plain_call(function, duckdb_module);
    }
    if (!out) {
        return std::nullopt;
    }
    return with_modifiers(function, std::move(*out));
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
/// @return It, by `.cast` or `.try_cast` of its type's SQL.
nb::object cast_to_python(const duckdb::CastExpression &node) {
    return converted(node.Child())
        .attr(node.IsTryCast() ? "try_cast" : "cast")(node.TargetType().ToString());
}

/// Return the Python expression of CASE.
/// @param node The CASE.
/// @param duckdb_module The duckdb module.
/// @return It, by `duckdb.CaseExpression`, `.when` and `.otherwise`.
Built case_to_python(const duckdb::CaseExpression &node, const nb::module_ &duckdb_module) {
    nb::object out;
    for (const auto &check : node.CaseChecks()) {
        auto when = converted(*check.when_expr);
        auto then = converted(*check.then_expr);
        out = out.is_valid() ? out.attr("when")(when, then)
                             : duckdb_module.attr("CaseExpression")(when, then);
    }
    if (!out.is_valid()) {
        return std::nullopt;
    }
    return out.attr("otherwise")(converted(node.Else()));
}

/// Return the Python expression of a comparison.
/// @param node The comparison.
/// @return It, by Python's operator, or nothing (IS DISTINCT FROM and the
///     rest).
Built comparison_to_python(const duckdb::ComparisonExpression &node) {
    const auto name = comparison(node.GetExpressionType());
    if (!name) {
        return std::nullopt;
    }
    return python_operator(*name)(converted(node.Left()), converted(node.Right()));
}

/// Return the Python expression of AND or OR, its children combined from
/// the left.
/// @param node The conjunction.
/// @return It, by Python's `&` or `|`.
Built conjunction_to_python(const duckdb::ConjunctionExpression &node) {
    const auto combine = python_operator(
        node.GetExpressionType() == duckdb::ExpressionType::CONJUNCTION_AND ? "and_" : "or_");
    nb::object out;
    for (const auto &child : node.GetChildren()) {
        auto next = converted(*child);
        out = out.is_valid() ? combine(out, next) : next;
    }
    if (!out.is_valid()) {
        return std::nullopt;
    }
    return out;
}

/// Return the Python key of an index, `x['f']` or `x[1]`: a text or an
/// integer constant.
/// @param node The key's node.
/// @return It, or nothing.
std::optional<nb::object> index_key(const duckdb::ParsedExpression &node) {
    const auto value = constant_value(node);
    if (!value || value->IsNull()) {
        return std::nullopt;
    }
    if (value->type().id() == duckdb::LogicalTypeId::VARCHAR) {
        return py_str(value->GetValue<std::string>());
    }
    if (value->type().IsIntegral()) {
        return nb::int_(value->GetValue<std::int64_t>());
    }
    return std::nullopt;
}

/// Return the Python expression of an operator: COALESCE, NOT, IS NULL,
/// IS NOT NULL, IN and an index.
/// @param node The operator.
/// @param duckdb_module The duckdb module.
/// @return It, by its constructor, Python's operator or its method.
Built operator_to_python(const duckdb::OperatorExpression &node, const nb::module_ &duckdb_module) {
    const auto &children = node.GetChildren();
    const auto type = node.GetExpressionType();
    if (type == duckdb::ExpressionType::ARRAY_EXTRACT && children.size() == 2) {
        const auto key = index_key(*children.at(1));
        if (!key) {
            return std::nullopt;
        }
        return python_operator("getitem")(converted(*children.at(0)), *key);
    }
    std::vector<nb::object> args;
    for (const auto &child : children) {
        args.push_back(converted(*child));
    }
    if (type == duckdb::ExpressionType::OPERATOR_COALESCE && !args.empty()) {
        return duckdb_module.attr("CoalesceOperator")(*as_list(args));
    }
    if (type == duckdb::ExpressionType::COMPARE_IN && args.size() >= 2) {
        return args.front().attr("isin")(*as_list({args.begin() + 1, args.end()}));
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
    return std::nullopt;
}

/// Return the Python expression of BETWEEN.
/// @param node The BETWEEN.
/// @return It, by `.between`.
nb::object between_to_python(const duckdb::BetweenExpression &node) {
    return converted(node.Input())
        .attr("between")(converted(node.LowerBound()), converted(node.UpperBound()));
}

/// Return the Python expression of COLLATE.
/// @param node The COLLATE.
/// @return It, by `.collate`.
nb::object collate_to_python(const duckdb::CollateExpression &node) {
    return converted(node.Child()).attr("collate")(py_str(node.Collation()));
}

/// Return the name of a lambda's parameter: a column of one name.
/// @param node The parameter's node.
/// @return Its name, or nothing.
std::optional<nb::object> parameter(const duckdb::ParsedExpression &node) {
    if (node.GetExpressionClass() != duckdb::ExpressionClass::COLUMN_REF || node.HasAlias()) {
        return std::nullopt;
    }
    const auto &names = node.Cast<duckdb::ColumnRefExpression>().ColumnNames();
    if (names.size() != 1) {
        return std::nullopt;
    }
    return py_str(names.front().GetIdentifierName());
}

/// Return the Python expression of a lambda, `x -> x + 1` or
/// `lambda x, y: x + y`: DuckDB's trees of the two are equal.
/// @param node The lambda.
/// @param duckdb_module The duckdb module.
/// @return It, by `duckdb.LambdaExpression`, or nothing when a parameter is
///     no plain name.
Built lambda_to_python(const duckdb::LambdaExpression &node, const nb::module_ &duckdb_module) {
    const auto &left = node.Left();
    nb::object names;
    if (auto one = parameter(left)) {
        names = std::move(*one);
    } else if (left.GetExpressionClass() == duckdb::ExpressionClass::FUNCTION &&
               plain_name(left.Cast<duckdb::FunctionExpression>()) == "row" &&
               !has_modifiers(left.Cast<duckdb::FunctionExpression>())) {
        nb::list parts;
        for (const auto &argument : left.Cast<duckdb::FunctionExpression>().GetArguments()) {
            auto name = parameter(argument.GetExpression());
            if (argument.HasName() || !name) {
                return std::nullopt;
            }
            parts.append(*name);
        }
        names = nb::tuple(parts);
    } else {
        return std::nullopt;
    }
    return duckdb_module.attr("LambdaExpression")(names, converted(node.Right()));
}

/// Return a node no Python builder makes as `duckdb.SQLExpression` of its
/// SQL, so a user's expression passes through, the same tree.
/// @param node The node.
/// @param duckdb_module The duckdb module.
/// @return It.
/// @throws sq::core::Error When the node's SQL cannot be printed or does
///     not parse back to the node: then no text would be it.
nb::object sql_to_python(const duckdb::ParsedExpression &node, const nb::module_ &duckdb_module) {
    std::string text;
    try {
        text = expr::to_sql(node);
    } catch (const std::exception &) {
        throw not_carried(node, "its SQL cannot be printed");
    }
    if (!parses_to(text, node)) {
        throw not_carried(node, "its SQL does not parse back to it");
    }
    try {
        return duckdb_module.attr("SQLExpression")(py_str(text));
    } catch (const nb::python_error &) {
        throw not_carried(node, "duckdb.SQLExpression refuses its SQL");
    }
}

/// Return the Python expression of a node, by the builder that writes it,
/// alias aside.
/// @param node The node.
/// @param duckdb_module The duckdb module.
/// @return It, or nothing when no builder writes it.
Built built_to_python(const duckdb::ParsedExpression &node, const nb::module_ &duckdb_module) {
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
    if (kind == ExpressionClass::BETWEEN) {
        return between_to_python(node.Cast<duckdb::BetweenExpression>());
    }
    if (kind == ExpressionClass::COLLATE) {
        return collate_to_python(node.Cast<duckdb::CollateExpression>());
    }
    if (kind == ExpressionClass::LAMBDA) {
        return lambda_to_python(node.Cast<duckdb::LambdaExpression>(), duckdb_module);
    }
    return std::nullopt;
}

/// Return the Python expression of a node, alias aside.
/// @param node The node.
/// @param duckdb_module The duckdb module.
/// @return It: a constant's, the builder's, or its SQL's.
nb::object node_to_python(const duckdb::ParsedExpression &node, const nb::module_ &duckdb_module) {
    if (auto constant = as_constant(node, duckdb_module)) {
        return std::move(*constant);
    }
    if (auto built = built_to_python(node, duckdb_module)) {
        return std::move(*built);
    }
    return sql_to_python(node, duckdb_module);
}

/// Return a node's children, every one DuckDB lists.
/// @param node The node.
/// @return Them, or none for a node DuckDB cannot list (it crosses as its
///     SQL, which reads no child).
std::vector<const duckdb::ParsedExpression *> children_of(const duckdb::ParsedExpression &node) {
    std::vector<const duckdb::ParsedExpression *> out;
    try {
        for (const auto &child : node.Children()) {
            out.push_back(&child);
        }
    } catch (const duckdb::Exception &) {
        out.clear();
    }
    return out;
}

/// Return whether a call is a `||` that crosses by `.concat` of its chain.
/// @param node The node.
/// @return Whether it is.
bool is_concat(const duckdb::ParsedExpression &node) {
    if (node.GetExpressionClass() != duckdb::ExpressionClass::FUNCTION) {
        return false;
    }
    const auto &function = node.Cast<duckdb::FunctionExpression>();
    const auto &arguments = function.GetArguments();
    return function.IsOperator() && !function.ExportState() && !has_modifiers(function) &&
           plain_name(function) == "||" && arguments.size() == 2 &&
           std::ranges::none_of(arguments, [](const auto &a) { return a.HasName(); });
}

/// Return the nodes whose Python expressions a node's own is built from: its
/// children, or a `||` chain's operands (not the chain's inner links, which
/// no builder reads).
/// @param node The node.
/// @return Them.
std::vector<const duckdb::ParsedExpression *> dependencies(const duckdb::ParsedExpression &node) {
    if (is_concat(node)) {
        return concat_operands(node.Cast<duckdb::FunctionExpression>());
    }
    return children_of(node);
}

/// Visit a tree's nodes children first, with an explicit stack.
/// @param root The tree.
/// @param next A node's nodes to visit before it.
/// @param done Whether a node was visited.
/// @param visit Called once a node, after the nodes `next` gives.
template <typename Next, typename Done, typename Visit>
void post_order(const duckdb::ParsedExpression &root, Next next, Done done, Visit visit) {
    std::vector<std::pair<const duckdb::ParsedExpression *, bool>> stack{{&root, false}};
    while (!stack.empty()) {
        auto [node, expanded] = stack.back();
        stack.pop_back();
        if (expanded) {
            visit(*node);
            continue;
        }
        if (done(*node)) {
            continue;
        }
        stack.emplace_back(node, true);
        const auto children = next(*node);
        for (const auto *child : children | std::views::reverse) {
            if (!done(*child)) {
                stack.emplace_back(child, false);
            }
        }
    }
}

/// Fill a walk's values of a tree's nodes.
/// @param root The tree.
/// @param walk The walk.
void fill_values(const duckdb::ParsedExpression &root, Walk &walk) {
    post_order(
        root, children_of,
        [&walk](const duckdb::ParsedExpression &node) { return walk.values.contains(&node); },
        [&walk](const duckdb::ParsedExpression &node) {
            if (!walk.values.contains(&node)) {
                walk.values.emplace(&node, value_of(node));
                std::size_t depth = 1;
                for (const auto *child : children_of(node)) {
                    depth = std::max(depth, walk.depths[child] + 1);
                }
                walk.depths.insert_or_assign(&node, depth);
            }
        });
}

/// Return the value a constant node holds, when it is one (`value_of`), read
/// from the walk in progress, or from a walk of its own.
/// @param node The node.
/// @return Its value, or nothing when the node is no constant.
std::optional<duckdb::Value> constant_value(const duckdb::ParsedExpression &node) {
    if (auto *walk = active_walk()) {
        if (const auto found = walk->values.find(&node); found != walk->values.end()) {
            return found->second;
        }
    }
    Walk own;
    const Active scope(own);
    fill_values(node, own);
    return own.values.at(&node);
}

/// Return the Python expression of a node, its alias included, read from the
/// walk in progress, or from a walk of its own.
/// @param node The node.
/// @return It.
/// @throws The error its conversion raised.
nb::object converted(const duckdb::ParsedExpression &node) {
    if (const auto *walk = active_walk()) {
        if (const auto found = walk->objects.find(&node); found != walk->objects.end()) {
            if (found->second.error) {
                std::rethrow_exception(found->second.error);
            }
            return found->second.object;
        }
        if (walk->converting) {
            throw Missing(node);
        }
    }
    return to_python(node);
}

/// Return what `_round_trip` gives: the expression to C++ and back.
/// @param expression A duckdb.Expression.
/// @return `converted(*from_python(expression))`.
nb::object round_trip(nb::handle expression) {
    return guarded([&] { return converted(*from_python(expression)); });
}

/// Return the missing-value test of an expression, as Python's.
/// @param expression A duckdb.Expression.
/// @return `is_missing` of it.
nb::object is_missing_hook(nb::handle expression) {
    return guarded([&] { return converted(*expr::is_missing(from_python(expression))); });
}

/// Return the grouped marker of three expressions, as Python's.
/// @param x The category's expression.
/// @param y The target's.
/// @param fold The fold's.
/// @return `target_stats` of them.
nb::object target_stats_hook(nb::handle x, nb::handle y, nb::handle fold) {
    return guarded([&] {
        return converted(*expr::target_stats(from_python(x), from_python(y), from_python(fold)));
    });
}

/// Return the constant of a Python value, as Python's.
/// @param value Any value `duckdb.ConstantExpression` takes.
/// @return The constant, after its trip through the engine.
nb::object constant_hook(nb::handle value) {
    return guarded([&] { return converted(*constant_from_python(value)); });
}

/// Return a name quoted as a SQL identifier.
/// @param name The name, a str.
/// @return It in double quotes, inner quotes doubled.
nb::object quote_hook(nb::handle name) {
    return guarded([&] { return py_str(expr::quote(utf8(name, "name"))); });
}

} // namespace

namespace {

/// Convert one node of a walk, or push what its builder asked for first.
/// @param node The node.
/// @param walk The walk.
/// @param stack The nodes to convert; the node is popped once converted.
/// @param duckdb_module The duckdb module.
void convert_one(const duckdb::ParsedExpression &node, Walk &walk,
                 std::vector<const duckdb::ParsedExpression *> &stack,
                 const nb::module_ &duckdb_module) {
    Walk::Converted out;
    try {
        out.object = node_to_python(node, duckdb_module);
        if (node.HasAlias()) {
            out.object = out.object.attr("alias")(py_str(node.GetAlias().GetIdentifierName()));
        }
    } catch (const Missing &missing) {
        // Its dependencies first, then the builder again; the node stays.
        const auto needed = dependencies(node);
        for (const auto *child : needed | std::views::reverse) {
            if (!walk.objects.contains(child)) {
                stack.push_back(child);
            }
        }
        if (std::ranges::find(needed, missing.node) == needed.end()) {
            stack.push_back(missing.node);
        }
        return;
    } catch (const nb::python_error &error) {
        if (!error.matches(PyExc_Exception)) {
            throw; // KeyboardInterrupt and its kind stop the walk now
        }
        out.error = std::current_exception();
    } catch (...) {
        // Raised again only where a parent's builder asks for it.
        out.error = std::current_exception();
    }
    walk.objects.insert_or_assign(&node, std::move(out));
    stack.pop_back();
}

} // namespace

nb::object to_python(const duckdb::ParsedExpression &tree) {
    const nb::module_ duckdb_module = nb::module_::import_("duckdb");
    Walk walk;
    const Active scope(walk);
    fill_values(tree, walk);
    walk.converting = true;
    // Each node is converted only when its parent's builder asks for it, so
    // a node that crosses whole (a constant, or a node crossing as its SQL)
    // has no child converted. A builder that asks for a node not yet
    // converted stops (`Missing`): its dependencies are pushed, converted,
    // and the builder runs again.
    std::vector<const duckdb::ParsedExpression *> stack{&tree};
    while (!stack.empty()) {
        const auto *node = stack.back();
        if (walk.objects.contains(node)) {
            stack.pop_back();
        } else {
            convert_one(*node, walk, stack, duckdb_module);
        }
    }
    return converted(tree);
}

nb::object expression_type() {
    return nb::module_::import_("duckdb").attr("Expression");
}

bool is_expression(nb::handle value, nb::handle type) {
    return nb::isinstance(value, type);
}

void refuse_not_expression(nb::handle value) {
    const auto type = nb::cast<std::string>(nb::handle(value.type()).attr("__name__"));
    throw nb::attribute_error(std::format("'{}' object has no attribute 'isnull'", type).c_str());
}

/// Return the parser's options for the bridge: DuckDB's builtin ones, with the
/// `max_expression_depth` of the connection the user passed to
/// `sq.set_config`. Without one, sqlearn's own connection holds DuckDB's
/// default, which is read without opening it (no connection is opened just to
/// build an expression). Read before any parse, holding no lock of the
/// bridge's; the connection's lock only while the setting is read.
/// @return The options.
duckdb::ParserOptions bridge_options() {
    auto options = duckdb::ParserOptions::Builtin();
    const auto user = session().user_connection();
    if (user && !user->con.ConnectionIsClosed()) {
        try {
            const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*user);
            duckdb::idx_t depth = 0;
            if (user->con.GetConnection().context->TryGetCurrentSetting(
                    duckdb::Identifier("max_expression_depth"), depth)) {
                options.max_expression_depth = depth;
            }
        } catch (const duckdb::Exception &) {
            // Busy in another thread: DuckDB's default stands for this parse.
            options = duckdb::ParserOptions::Builtin();
        }
    }
    return options;
}

expr::Tree from_python(nb::handle expression) {
    if (!is_expression(expression, expression_type())) {
        // ascii(), so no text Python holds can fail the message itself.
        throw core::Error(
            std::format(
                "the bridge was handed {}, which is not a duckdb.Expression",
                nb::cast<std::string>(nb::module_::import_("builtins").attr("ascii")(expression))),
            "the bridge reads only DuckDB's expressions; a string or a value read as SQL "
            "would change what the user asked for",
            core::report_line() + " with this message");
    }
    std::string text;
    try {
        text = text_of(expression);
    } catch (const nb::python_error &error) {
        // DuckDB's Python writes an expression out level by level, so one
        // nested past Python's recursion limit cannot be written: the
        // user's, as DuckDB's own depth limit is (#126).
        if (!error.matches(PyExc_RecursionError)) {
            throw;
        }
        throw core::UserError(
            "The expression does not print in DuckDB's Python.",
            std::format("It nests deeper than Python's recursion limit, {} levels, and DuckDB's "
                        "Python writes an expression out one level a call.",
                        nb::cast<long>(nb::module_::import_("sys").attr("getrecursionlimit")())),
            "Write it flatter: a long chain of + over many columns, for example, can be one "
            "call, such as list_sum([...]).");
    }
    const auto options = bridge_options();
    try {
        return expr::parse(text, options);
    } catch (const core::Error &error) {
        // Only DuckDB's depth limit is the user's mistake; any other text its own
        // printer wrote and its parser refuses is a bug, left as it is.
        if (!std::string_view(error.why()).contains("Max expression depth limit of")) {
            throw;
        }
        throw core::UserError(
            std::format("The expression {} does not parse in DuckDB.", shortened(text)),
            std::format("It nests deeper than max_expression_depth, {} levels.",
                        options.max_expression_depth),
            "Write it flatter: a long chain of + over many columns, for example, can be "
            "one call, such as list_sum([...]), or raise the connection's "
            "max_expression_depth.");
    }
}

std::optional<duckdb::Value> constant_of(const duckdb::ParsedExpression &node) {
    return constant_value(node);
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
