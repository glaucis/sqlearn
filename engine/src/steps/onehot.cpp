/// @file
/// The one-hot encoder (onehot.hpp): its learned values and its 0/1 columns
/// as DuckDB's own trees, the old `OneHot`'s.
#include "steps/onehot.hpp"

#include "steps/shared.hpp"

#include "core/expects.hpp"
#include "expr/functions.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
// duckdb::vector, the list ListValue::GetChildren gives: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include "duckdb/common/vector.hpp" // IWYU pragma: keep
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/comparison_expression.hpp"
#include "duckdb/parser/expression/operator_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <format>
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace sq::steps {

namespace {

/// Return a call of one argument.
/// @param function The function's name.
/// @param x Its argument.
/// @return `function(x)`.
expr::Tree unary(std::string_view function, expr::Tree x) {
    std::vector<expr::Tree> args;
    args.push_back(std::move(x));
    return expr::call(function, std::move(args));
}

/// Return the sorted distinct values of a column, NULL left out, NaN kept,
/// an empty list for none. Not `sq.agg.distinct`, which leaves NaN out: to
/// the encoder, as to scikit-learn's `OneHotEncoder`, NaN in a floating
/// column is a category.
/// @param x The column.
/// @return `COALESCE(list_sort(map_keys(histogram(x))), [])`.
expr::Tree categories(expr::Tree x) {
    std::vector<expr::Tree> args;
    args.push_back(unary("list_sort", unary("map_keys", unary("histogram", std::move(x)))));
    // The empty list as DuckDB reads `[]`, as `sq.agg.distinct` gives it.
    args.push_back(expr::parse("[]"));
    return expr::coalesce(std::move(args));
}

/// Return `x IS NULL`.
/// @param x The expression.
/// @return The test.
expr::Tree is_null(expr::Tree x) {
    return duckdb::make_uniq<duckdb::OperatorExpression>(duckdb::ExpressionType::OPERATOR_IS_NULL,
                                                         std::move(x));
}

/// Return a 0/1 INTEGER that is 1 where a test holds.
/// @param test The test.
/// @return `CAST(CASE WHEN test THEN 1 ELSE 0 END AS INTEGER)`.
expr::Tree indicator(expr::Tree test) {
    return duckdb::make_uniq<duckdb::CastExpression>(
        duckdb::LogicalType::INTEGER,
        detail::when(std::move(test), expr::constant(duckdb::Value::INTEGER(1)),
                     expr::constant(duckdb::Value::INTEGER(0))));
}

/// Return a category's label: its text, as Python's `str()` and
/// scikit-learn's `get_feature_names_out` give it for a bool (`True`,
/// `False`); DuckDB's own text for any other type (a FLOAT's shortest
/// digits, a TIMESTAMPTZ's `+00`, a BLOB's escapes: Tomas's ruling).
/// @param category The category.
/// @return Its label.
std::string label(const duckdb::Value &category) {
    if (category.type().id() == duckdb::LogicalTypeId::BOOLEAN) {
        return category.GetValue<bool>() ? "True" : "False";
    }
    return category.ToString();
}

} // namespace

OneHot::OneHot(std::optional<select::Selector> cols, bool keep,
               const std::optional<std::string> &suffix)
    : cols_(std::move(cols)), keep_(keep) {
    if (suffix) {
        throw core::UserError(
            std::format("sq.encode.onehot got suffix={}, which an encoder does not take.",
                        select::python_repr(*suffix)),
            "an encoder gives one column a category, named <column>_<category> by it; suffix= "
            "names the one column a scaler or an imputer adds with keep=True.",
            "leave suffix out.");
    }
}

std::string OneHot::name() const {
    return "onehot";
}

std::vector<std::string> OneHot::inputs(const step::Schema &schema) const {
    return (cols_ ? *cols_ : select::Selector::string()).resolve(step::selectable(schema));
}

step::Learns OneHot::to_learn(const step::Field &x) const {
    const expr::Tree column = expr::column(x.name);
    step::Learns learns;
    learns.push_back({.name = "categories", .aggregate = categories(column->Copy())});
    learns.push_back({.name = "has_null", .aggregate = unary("bool_or", is_null(column->Copy()))});
    return learns;
}

step::Applied OneHot::to_apply(const step::Field &x, const step::Learned &learned) const {
    // A dynamic step is applied with its real values alone, both of them.
    const duckdb::Value *categories = learned.value("categories");
    const duckdb::Value *has_null = learned.value("has_null");
    SQ_EXPECTS(categories != nullptr && has_null != nullptr);
    const expr::Tree column = expr::column(x.name);
    std::vector<step::Output> out;
    if (!categories->IsNull()) {
        for (const duckdb::Value &category : duckdb::ListValue::GetChildren(*categories)) {
            out.push_back({.label = label(category),
                           .expression = indicator(duckdb::make_uniq<duckdb::ComparisonExpression>(
                               duckdb::ExpressionType::COMPARE_EQUAL, column->Copy(),
                               expr::constant(category))),
                           .category = true});
        }
    }
    // NULL learned for has_null: no rows, so NULL was not seen.
    if (!has_null->IsNull() && has_null->GetValue<bool>()) {
        out.push_back(
            {.label = "NULL", .expression = indicator(is_null(column->Copy())), .category = true});
    }
    return out;
}

bool OneHot::learns() const {
    return true;
}

std::optional<step::Kind> OneHot::declared() const {
    return step::Kind::dynamic;
}

std::optional<duckdb::LogicalType> OneHot::creates() const {
    return duckdb::LogicalType::INTEGER;
}

std::optional<select::Selector> OneHot::cols() const {
    return cols_;
}

bool OneHot::keep() const {
    return keep_;
}

} // namespace sq::steps
