/// @file
/// What the built-in steps share (shared.hpp).
#include "steps/shared.hpp"

#include "core/error.hpp"
#include "expr/aggregates.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"
#include "step/step.hpp"
#include "steps/scale.hpp"

#include "duckdb/common/helper.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/parser/expression/case_expression.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <algorithm>
#include <cmath>
#include <format>
#include <functional>
#include <limits>
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::steps::detail {

expr::Tree as_double(expr::Tree x) {
    return duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::DOUBLE, std::move(x));
}

expr::Tree number(double value) {
    return expr::constant(duckdb::Value::DOUBLE(value));
}

expr::Tree when(expr::Tree when, expr::Tree then, expr::Tree otherwise) {
    auto out = duckdb::make_uniq<duckdb::CaseExpression>();
    duckdb::CaseCheck check;
    check.when_expr = std::move(when);
    check.then_expr = std::move(then);
    out->CaseChecksMutable().push_back(std::move(check));
    out->ElseMutable() = std::move(otherwise);
    return out;
}

expr::Tree flag(expr::Tree test) {
    return duckdb::make_uniq<duckdb::CastExpression>(
        duckdb::LogicalType::INTEGER,
        when(std::move(test), expr::constant(duckdb::Value::INTEGER(1)),
             expr::constant(duckdb::Value::INTEGER(0))));
}

expr::Tree infinite(const expr::Tree &x) {
    std::vector<expr::Tree> test;
    test.push_back(as_double(x->Copy()));
    auto flag = when(expr::call("isinf", std::move(test)),
                     number(std::numeric_limits<double>::infinity()), number(0.0));
    std::vector<expr::Tree> args;
    args.push_back(std::move(flag));
    return expr::call("max", std::move(args));
}

expr::Tree built(const Part &part, const expr::Tree &x) {
    return part.build ? part.build(x->Copy()) : expr::build(part.aggregate, x->Copy());
}

duckdb::Value learned_value(const step::ColumnValues &values, std::string_view name) {
    const auto found =
        std::ranges::find(values.values, name, &std::pair<std::string, duckdb::Value>::first);
    return found == values.values.end() ? duckdb::Value() : found->second;
}

void refuse_all_missing(std::string_view step, std::string_view column) {
    throw core::StepError(std::format("cannot learn from column {}: every value is missing.",
                                      select::python_repr(column)),
                          "there is nothing to learn from.",
                          "drop the column, or exclude it with cols=.", std::string(step), 0);
}

void refuse_infinite(std::string_view step, const step::ColumnValues &values) {
    const duckdb::Value flag = learned_value(values, "infinite");
    if (flag.IsNull() || std::isfinite(flag.GetValue<double>())) {
        return;
    }
    throw core::StepError(std::format("cannot learn from column {}: it contains infinity.",
                                      select::python_repr(values.column)),
                          "infinity makes what is learned meaningless.",
                          "replace the infinite values with NULL before this step.",
                          std::string(step), 0);
}

} // namespace sq::steps::detail
