/// @file
/// The trees, each built by DuckDB's own expression classes and its parser
/// without a database: parse() reads with DuckDB's built-in grammar, the
/// same whatever connection later runs the SQL, and turns any exception of
/// DuckDB's parser into sqlearn's error, its plain message the why.
#include "expr/tree.hpp"

#include "core/error.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/expression/constant_expression.hpp"
#include "duckdb/parser/expression/function_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/parser.hpp"
#include "duckdb/parser/parser_options.hpp"

#include <format>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::expr {

Tree column(std::string_view name) {
    return duckdb::make_uniq<duckdb::ColumnRefExpression>(duckdb::Identifier(name));
}

Tree constant(const duckdb::Value &value) {
    return duckdb::ConstantExpression::FromValue(value);
}

Tree call(std::string_view function, std::vector<Tree> args) {
    duckdb::vector<Tree> children;
    children.reserve(args.size());
    for (auto &arg : args) {
        children.push_back(std::move(arg));
    }
    return duckdb::make_uniq<duckdb::FunctionExpression>(duckdb::Identifier(function),
                                                         std::move(children));
}

Tree parse(std::string_view sql) {
    return parse(sql, duckdb::ParserOptions::Builtin());
}

Tree parse(std::string_view sql, const duckdb::ParserOptions &options) {
    duckdb::vector<Tree> trees;
    try {
        trees = duckdb::Parser(options).ParseExpressionList(std::string(sql));
    } catch (const duckdb::Exception &error) {
        throw core::Error(std::format("the SQL expression '{}' does not parse", sql),
                          duckdb::ErrorData(error).RawMessage(),
                          "write one SQL expression, as it would stand in a SELECT list");
    }
    if (trees.size() != 1) {
        throw core::Error(std::format("the SQL text '{}' holds {} expressions", sql, trees.size()),
                          "an expression is one SQL expression, as one item of a SELECT list",
                          "pass one expression; build each of several apart");
    }
    return std::move(trees.front());
}

std::string to_sql(const duckdb::ParsedExpression &tree) {
    return tree.ToString();
}

} // namespace sq::expr
