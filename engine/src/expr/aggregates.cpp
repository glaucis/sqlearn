/// @file
/// Each aggregate's expression, built by DuckDB's own expression classes:
/// the same expressions the old `sq.agg` built, as trees.
#include "expr/aggregates.hpp"

#include "agg/agg.hpp"
#include "core/error.hpp"
#include "expr/functions.hpp"
#include "expr/helpers.hpp"
#include "expr/tree.hpp"

#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/parser/expression/case_expression.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/conjunction_expression.hpp"
#include "duckdb/parser/expression/function_expression.hpp"
#include "duckdb/parser/expression/operator_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <algorithm>
#include <array> // IWYU pragma: keep
#include <format>
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <utility>
#include <variant> // IWYU pragma: keep
#include <vector>

namespace sq::expr {

namespace {

/// Return `CASE WHEN when THEN NULL ELSE otherwise END`.
/// @param when The condition.
/// @param otherwise The value where it does not hold.
/// @return The CASE.
Tree null_when(Tree when, Tree otherwise) {
    auto out = duckdb::make_uniq<duckdb::CaseExpression>();
    duckdb::CaseCheck check;
    check.when_expr = std::move(when);
    check.then_expr = constant(duckdb::Value());
    out->CaseChecksMutable().push_back(std::move(check));
    out->ElseMutable() = std::move(otherwise);
    return out;
}

/// Return a call of a function over one argument.
/// @param function The function's name.
/// @param x The argument.
/// @return The call.
Tree unary(std::string_view function, Tree x) {
    std::vector<Tree> args;
    args.push_back(std::move(x));
    return call(function, std::move(args));
}

/// Return `left - right`, DuckDB's subtraction operator.
/// @param left The minuend.
/// @param right The subtrahend.
/// @return The difference.
Tree minus(Tree left, Tree right) {
    duckdb::vector<Tree> children;
    children.push_back(std::move(left));
    children.push_back(std::move(right));
    return duckdb::make_uniq<duckdb::FunctionExpression>(
        duckdb::Identifier("-"), std::move(children), nullptr, nullptr, false, true);
}

/// Return a float constant: the tree DuckDB reads from the text
/// `duckdb.ConstantExpression` of a Python float prints, Python's `repr` of
/// it cast to DOUBLE (`0.9::DOUBLE`, `1e-05::DOUBLE`), as the bridge reads
/// the old expressions.
/// @param number The float.
/// @return The constant.
Tree number(double number) {
    return parse(agg::python_repr(number) + "::DOUBLE");
}

/// Return a quantile marker over the present values.
/// @param x The column.
/// @param q The quantile.
/// @param method The method's name.
/// @return `__sqlearn_quantile(present(x), q, method)`.
Tree quantile(Tree x, double q, const std::string &method) {
    std::vector<Tree> args;
    args.push_back(present(std::move(x)));
    args.push_back(number(q));
    args.push_back(constant(duckdb::Value(method)));
    return call(quantile_marker, std::move(args));
}

/// Return DuckDB's approximate quantile over the present values.
/// @param x The column.
/// @param q The quantile.
/// @return `approx_quantile(present(x), CAST(q AS FLOAT))`.
Tree approximate(Tree x, double q) {
    std::vector<Tree> args;
    args.push_back(present(std::move(x)));
    args.push_back(
        duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::FLOAT, number(q)));
    return call("approx_quantile", std::move(args));
}

/// Return the value of a param among the full params.
/// @param full The params, every one the aggregate takes.
/// @param name The param's name.
/// @return Its value.
const agg::Value &param(const std::vector<agg::Param> &full, std::string_view name) {
    return std::ranges::find(full, name, &agg::Param::name)->value;
}

/// Return the sorted distinct present values, an empty list for none.
/// @param x The column.
/// @return `COALESCE(list_sort(map_keys(histogram(present_value(x)))), [])`.
Tree distinct(Tree x) {
    auto keys =
        unary("list_sort", unary("map_keys", unary("histogram", present_value(std::move(x)))));
    std::vector<Tree> args;
    args.push_back(std::move(keys));
    // The empty list as DuckDB reads `[]`, the text of the old
    // `duckdb.ConstantExpression([])`.
    args.push_back(parse("[]"));
    return coalesce(std::move(args));
}

} // namespace

Tree present(Tree x) {
    auto as_double =
        duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::DOUBLE, x->Copy());
    return null_when(is_missing(std::move(x)), std::move(as_double));
}

Tree present_value(Tree x) {
    duckdb::vector<Tree> in;
    in.push_back(unary("typeof", x->Copy()));
    in.push_back(constant(duckdb::Value("FLOAT")));
    in.push_back(constant(duckdb::Value("DOUBLE")));
    auto floating = duckdb::make_uniq<duckdb::OperatorExpression>(
        duckdb::ExpressionType::COMPARE_IN, std::move(in));
    auto nan = unary("isnan", duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::DOUBLE,
                                                                        x->Copy(), true));
    auto both = duckdb::make_uniq<duckdb::ConjunctionExpression>(
        duckdb::ExpressionType::CONJUNCTION_AND, std::move(floating), std::move(nan));
    return null_when(std::move(both), std::move(x));
}

Tree build(const agg::Aggregate &aggregate, Tree x) {
    const auto full = aggregate.full();
    switch (aggregate.kind()) {
    case agg::Kind::approx_quantile:
        return approximate(std::move(x), std::get<double>(param(full, "q")));
    case agg::Kind::count:
        return unary("count", present_value(std::move(x)));
    case agg::Kind::distinct:
        return distinct(std::move(x));
    case agg::Kind::iqr: {
        const auto &[low, high] = std::get<agg::Pair>(param(full, "q"));
        auto upper = quantile(x->Copy(), high, "linear");
        return minus(std::move(upper), quantile(std::move(x), low, "linear"));
    }
    case agg::Kind::max:
        return unary("max", present_value(std::move(x)));
    case agg::Kind::maxabs:
        return unary("max", unary("abs", present(std::move(x))));
    case agg::Kind::mean:
        return unary("favg", present(std::move(x)));
    case agg::Kind::median: {
        constexpr double half = 0.5;
        if (std::get<bool>(param(full, "approx"))) {
            return approximate(std::move(x), half);
        }
        return quantile(std::move(x), half, "linear");
    }
    case agg::Kind::min:
        return unary("min", present_value(std::move(x)));
    case agg::Kind::mode:
        return unary(mode_marker, present_value(std::move(x)));
    case agg::Kind::quantile:
        return quantile(std::move(x), std::get<double>(param(full, "q")),
                        std::get<std::string>(param(full, "method")));
    case agg::Kind::range: {
        auto largest = unary("max", present(x->Copy()));
        return minus(std::move(largest), unary("min", present(std::move(x))));
    }
    case agg::Kind::std:
        return unary(std_marker, present(std::move(x)));
    case agg::Kind::var:
        return unary(var_marker, present(std::move(x)));
    case agg::Kind::user:
        throw core::Error(
            std::format("sq.agg.{} was asked of sqlearn's own builds", aggregate.name()),
            "a user's aggregate is built by the user's own build, which the "
            "bindings call, a bug in sqlearn",
            "please report it at https://github.com/glaucis/sqlearn/issues");
    }
    throw core::Error("an aggregate has no kind sqlearn builds",
                      "its kind is outside the catalogue's, a bug in sqlearn",
                      "please report it at https://github.com/glaucis/sqlearn/issues");
}

} // namespace sq::expr
