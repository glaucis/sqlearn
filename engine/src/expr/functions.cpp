/// @file
/// The column functions, built by DuckDB's own expression classes.
#include "expr/functions.hpp"

#include "expr/tree.hpp"

#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/parser/expression/operator_expression.hpp"

#include <memory> // IWYU pragma: keep
#include <string_view>
#include <utility>
#include <vector>

namespace sq::expr {

namespace {

/// Return a call of a function over one argument.
/// @param function The function's name.
/// @param x The argument.
/// @return The call.
Tree unary(std::string_view function, Tree x) {
    std::vector<Tree> args;
    args.push_back(std::move(x));
    return call(function, std::move(args));
}

} // namespace

Tree ln(Tree x) {
    return unary("ln", std::move(x));
}

Tree log10(Tree x) {
    return unary("log10", std::move(x));
}

Tree exp(Tree x) {
    return unary("exp", std::move(x));
}

Tree sqrt(Tree x) {
    return unary("sqrt", std::move(x));
}

Tree abs(Tree x) {
    return unary("abs", std::move(x));
}

Tree lower(Tree x) {
    return unary("lower", std::move(x));
}

Tree upper(Tree x) {
    return unary("upper", std::move(x));
}

Tree least(std::vector<Tree> xs) {
    return call("least", std::move(xs));
}

Tree greatest(std::vector<Tree> xs) {
    return call("greatest", std::move(xs));
}

Tree coalesce(std::vector<Tree> xs) {
    duckdb::vector<Tree> children;
    children.reserve(xs.size());
    for (auto &x : xs) {
        children.push_back(std::move(x));
    }
    return duckdb::make_uniq<duckdb::OperatorExpression>(duckdb::ExpressionType::OPERATOR_COALESCE,
                                                         std::move(children));
}

} // namespace sq::expr
