/// @file
/// The helpers, built by DuckDB's own expression classes: the same
/// expressions the old Python helpers built, as trees.
#include "expr/helpers.hpp"

#include "expr/tree.hpp"

#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/conjunction_expression.hpp"
#include "duckdb/parser/expression/operator_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::expr {

Tree is_missing(Tree x) {
    auto as_double =
        duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::DOUBLE, x->Copy());
    std::vector<Tree> args;
    args.push_back(std::move(as_double));
    auto is_nan = call("isnan", std::move(args));
    auto is_null = duckdb::make_uniq<duckdb::OperatorExpression>(
        duckdb::ExpressionType::OPERATOR_IS_NULL, std::move(x));
    return duckdb::make_uniq<duckdb::ConjunctionExpression>(duckdb::ExpressionType::CONJUNCTION_OR,
                                                            std::move(is_null), std::move(is_nan));
}

Tree target_stats(Tree x, Tree y, Tree fold) {
    std::vector<Tree> args;
    args.push_back(std::move(x));
    args.push_back(std::move(y));
    args.push_back(std::move(fold));
    return call(target_stats_marker, std::move(args));
}

std::string quote(std::string_view name) {
    std::string out;
    out.reserve(name.size() + 2);
    out.push_back('"');
    for (const char c : name) {
        if (c == '"') {
            out.push_back('"');
        }
        out.push_back(c);
    }
    out.push_back('"');
    return out;
}

} // namespace sq::expr
