/// @file
/// The standard scaler (scale.hpp): its learned values and its expression
/// as DuckDB's own trees, the old `Scale`'s with `method="standard"` and its
/// `center`, `spread` and `feature_range`.
#include "steps/scale.hpp"

#include "agg/agg.hpp"
#include "core/expects.hpp"
#include "expr/aggregates.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/parser/expression/case_expression.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/comparison_expression.hpp"
#include "duckdb/parser/expression/function_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <algorithm>
#include <cmath>
#include <format>
#include <limits>
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace sq::steps {

namespace {

/// Ten machine epsilons: below it, any spread but the standard deviation is
/// at the level of rounding (scikit-learn's `_handle_zeros_in_scale`).
constexpr double ten_eps = 10 * eps;

/// Return `x` cast to DOUBLE.
/// @param x The expression.
/// @return `CAST(x AS DOUBLE)`.
expr::Tree as_double(expr::Tree x) {
    return duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::DOUBLE, std::move(x));
}

/// Return a DOUBLE constant.
/// @param number The number.
/// @return Its tree.
expr::Tree number(double number) {
    return expr::constant(duckdb::Value::DOUBLE(number));
}

/// Return DuckDB's arithmetic operator over two operands.
/// @param op The operator: `+`, `-`, `*` or `/`.
/// @param left The left operand.
/// @param right The right operand.
/// @return `left op right`.
expr::Tree arithmetic(std::string_view op, expr::Tree left, expr::Tree right) {
    duckdb::vector<expr::Tree> children;
    children.push_back(std::move(left));
    children.push_back(std::move(right));
    return duckdb::make_uniq<duckdb::FunctionExpression>(
        duckdb::Identifier(std::string(op)), std::move(children), nullptr, nullptr, false, true);
}

/// Return a built-in aggregate's expression over a column.
/// @param name The aggregate's name in `sq.agg`.
/// @param x The column.
/// @return Its expression (expr::build).
expr::Tree aggregate(std::string_view name, const expr::Tree &x) {
    const agg::Aggregate *found = agg::lookup(name);
    SQ_EXPECTS(found != nullptr);
    return expr::build(*found, x->Copy());
}

/// Return `CASE WHEN when THEN then ELSE otherwise END`.
/// @param when The condition.
/// @param then The value where it holds.
/// @param otherwise The value elsewhere.
/// @return The CASE.
expr::Tree when(expr::Tree when, expr::Tree then, expr::Tree otherwise) {
    auto out = duckdb::make_uniq<duckdb::CaseExpression>();
    duckdb::CaseCheck check;
    check.when_expr = std::move(when);
    check.then_expr = std::move(then);
    out->CaseChecksMutable().push_back(std::move(check));
    out->ElseMutable() = std::move(otherwise);
    return out;
}

/// Return a centre's or spread's expression over a column.
/// @param part The centre or spread.
/// @param x The column.
/// @return Its aggregate's expression: the user's build for one of the
///     user's own, expr::build's otherwise.
expr::Tree built(const Part &part, const expr::Tree &x) {
    return part.build ? part.build(x->Copy()) : expr::build(part.aggregate, x->Copy());
}

/// Return whether a column's spread is at the level of rounding: none. As
/// scikit-learn's scalers judge it (the old `_constant`): the standard
/// deviation by the variance, against its bound on the rounding of a
/// two-pass variance (`_is_constant_feature`); any other spread below ten
/// machine epsilons (`_handle_zeros_in_scale`). NULL (no value) is not
/// constant.
/// @param x The column.
/// @param spread The spread.
/// @param raw The spread's value, as DOUBLE.
/// @return `var <= n * eps * var + (n * mean * eps) * (n * mean * eps)` for
///     the standard deviation, `raw < 10 * eps` for any other.
expr::Tree constant(const expr::Tree &x, const agg::Aggregate &spread, expr::Tree raw) {
    const agg::Aggregate *deviation = agg::lookup("std");
    SQ_EXPECTS(deviation != nullptr);
    if (!(spread == *deviation)) {
        return duckdb::make_uniq<duckdb::ComparisonExpression>(
            duckdb::ExpressionType::COMPARE_LESSTHAN, std::move(raw), number(ten_eps));
    }
    const auto n = [&x] { return as_double(aggregate("count", x)); };
    const auto rounding = [&] {
        return arithmetic("*", arithmetic("*", n(), aggregate("mean", x)), number(eps));
    };
    auto bound =
        arithmetic("+", arithmetic("*", arithmetic("*", n(), number(eps)), aggregate("var", x)),
                   arithmetic("*", rounding(), rounding()));
    return duckdb::make_uniq<duckdb::ComparisonExpression>(
        duckdb::ExpressionType::COMPARE_LESSTHANOREQUALTO, aggregate("var", x), std::move(bound));
}

/// Return the aggregate saying whether a column holds infinity (the old
/// `infinite`).
/// @param x The column.
/// @return `max(CASE WHEN isinf(x::DOUBLE) THEN 'inf'::DOUBLE ELSE 0.0 END)`.
expr::Tree infinite(const expr::Tree &x) {
    std::vector<expr::Tree> test;
    test.push_back(as_double(x->Copy()));
    auto flag = when(expr::call("isinf", std::move(test)),
                     number(std::numeric_limits<double>::infinity()), number(0.0));
    std::vector<expr::Tree> args;
    args.push_back(std::move(flag));
    return expr::call("max", std::move(args));
}

/// Return a column's learned value.
/// @param values The column's values.
/// @param name The learned name.
/// @return The value; NULL when it learned no such name.
duckdb::Value learned_value(const step::ColumnValues &values, std::string_view name) {
    const auto found =
        std::ranges::find(values.values, name, &std::pair<std::string, duckdb::Value>::first);
    return found == values.values.end() ? duckdb::Value() : found->second;
}

/// The setting that takes the method's own centre, spread or feature range
/// (the old `DEFAULT`).
constexpr std::string_view default_setting = "default";

/// Say whether a value given is the text `"default"`.
/// @param item The value.
/// @return True for it.
bool is_default(const agg::Given::Item &item) {
    return item.is == agg::Given::Is::text && item.text == default_setting;
}

/// Refuse a centre or spread (the old `_part`'s message).
/// @param setting `center` or `spread`.
/// @param repr The value's `repr`.
[[noreturn]] void refuse_part(std::string_view setting, const std::string &repr) {
    throw core::UserError(
        std::format("sq.scale got {}={}, which is not a {}.", setting, repr, setting),
        std::format("a {} is an aggregate learned from the column (such as sq.agg.median), its "
                    "name ('median'), or None.",
                    setting),
        "give one of those; sq.agg.distinct is a list, not a number.");
}

/// Refuse a feature range (the old `_feature_range`'s message).
/// @param repr The value's `repr`.
[[noreturn]] void refuse_range(const std::string &repr) {
    throw core::UserError(std::format("sq.scale got feature_range={}, which is not a range.", repr),
                          "the scaled values are stretched onto (a, b), and a must be below b.",
                          "give two numbers, such as feature_range=(0, 1).");
}

/// Say whether a range's ends are two finite numbers, the low one first.
/// @param a The low end.
/// @param b The high end.
/// @return True for a range.
bool is_range(double a, double b) {
    return std::isfinite(a) && std::isfinite(b) && a < b;
}

/// Return the aggregate the standard method takes as a setting's own.
/// @param setting `center` or `spread`.
/// @return The mean, or the standard deviation.
const agg::Aggregate &own(std::string_view setting) {
    const agg::Aggregate *found = agg::lookup(setting == "center" ? "mean" : "std");
    SQ_EXPECTS(found != nullptr);
    return *found;
}

} // namespace

CheckedPart check_part(std::string_view setting, const GivenPart &given) {
    if (given.none) {
        return {.is = CheckedPart::Is::none, .aggregate = std::nullopt, .named = false};
    }
    if (is_default(given.item)) {
        return {.is = CheckedPart::Is::method, .aggregate = std::nullopt, .named = false};
    }
    std::optional<agg::Aggregate> aggregate = given.aggregate;
    bool named = false;
    if (given.item.is == agg::Given::Is::text) {
        if (const agg::Aggregate *found = agg::lookup(given.item.text)) {
            aggregate = *found;
            named = true;
        }
    }
    if (!aggregate) {
        refuse_part(setting, given.item.repr());
    }
    if (aggregate->name() == "distinct") {
        refuse_part(setting, aggregate->repr());
    }
    if (*aggregate == own(setting)) {
        return {.is = CheckedPart::Is::method, .aggregate = std::nullopt, .named = false};
    }
    return {.is = CheckedPart::Is::aggregate, .aggregate = std::move(aggregate), .named = named};
}

std::optional<std::pair<double, double>> check_range(const GivenRange &given) {
    if (given.none || is_default(given.item)) {
        return std::nullopt;
    }
    const auto number = [](const agg::Given::Item &item) {
        return item.is == agg::Given::Is::number;
    };
    if (given.item.is != agg::Given::Is::sequence || given.items.size() != 2 ||
        !std::ranges::all_of(given.items, number) ||
        !is_range(given.items.front().number, given.items.back().number)) {
        refuse_range(given.item.repr());
    }
    return std::pair{given.items.front().number, given.items.back().number};
}

select::Schema selectable(const step::Schema &schema) {
    select::Schema typed;
    typed.reserve(schema.size());
    for (const auto &field : schema) {
        typed.emplace_back(field.name,
                           select::Type{.name = field.type.ToString(),
                                        .id = duckdb::StringUtil::Lower(
                                            duckdb::LogicalTypeIdToString(field.type.id()))});
    }
    return typed;
}

Parts Parts::standard() {
    const agg::Aggregate *mean = agg::lookup("mean");
    const agg::Aggregate *deviation = agg::lookup("std");
    SQ_EXPECTS(mean != nullptr && deviation != nullptr);
    return {.center = Part{.aggregate = *mean, .build = {}},
            .spread = Part{.aggregate = *deviation, .build = {}},
            .feature_range = std::nullopt};
}

Scale::Scale(std::optional<select::Selector> cols, bool keep, std::optional<std::string> suffix,
             Parts parts)
    : cols_(std::move(cols)), keep_(keep), suffix_(std::move(suffix)), parts_(std::move(parts)) {
    // The bindings check what a user gives; these hold for any caller.
    for (const auto &[setting, part] :
         {std::pair{"center", &parts_.center}, std::pair{"spread", &parts_.spread}}) {
        if (*part && (*part)->aggregate.name() == "distinct") {
            refuse_part(setting, (*part)->aggregate.repr());
        }
    }
    if (parts_.feature_range) {
        const auto [a, b] = *parts_.feature_range;
        if (!is_range(a, b)) {
            refuse_range(agg::python_repr(agg::Value{agg::Pair{a, b}}));
        }
    }
}

std::string Scale::name() const {
    return "standard";
}

std::vector<std::string> Scale::inputs(const step::Schema &schema) const {
    const auto typed = selectable(schema);
    auto chosen = (cols_ ? *cols_ : select::Selector::numeric()).resolve(typed);
    for (const auto &column : chosen) {
        const auto found =
            std::ranges::find(typed, column, &std::pair<std::string, select::Type>::first);
        if (found != typed.end() && !select::is_numeric(found->second.name)) {
            throw core::StepError(std::format("cannot scale column {}, which is {}.",
                                              select::python_repr(column), found->second.name),
                                  "scaling subtracts and divides, which takes numbers.",
                                  "choose numeric columns with cols=, or encode the column as "
                                  "numbers before this step.",
                                  name(), 0);
        }
    }
    return chosen;
}

step::Learns Scale::to_learn(const step::Field &x) const {
    const expr::Tree column = expr::column(x.name);
    step::Learns learns;
    if (parts_.center) {
        learns.push_back({.name = "center", .aggregate = as_double(built(*parts_.center, column))});
    }
    if (parts_.spread) {
        expr::Tree raw = as_double(built(*parts_.spread, column));
        expr::Tree flat = constant(column, parts_.spread->aggregate, raw->Copy());
        learns.push_back(
            {.name = "scale", .aggregate = when(std::move(flat), number(1.0), std::move(raw))});
    }
    learns.push_back({.name = "infinite", .aggregate = infinite(column), .hidden = true});
    return learns;
}

step::Applied Scale::to_apply(const step::Field &x, const step::Learned &learned) const {
    expr::Tree out = as_double(expr::column(x.name));
    if (parts_.center) {
        out = arithmetic("-", std::move(out), learned["center"].Copy());
    }
    if (parts_.spread) {
        out = arithmetic("/", std::move(out), learned["scale"].Copy());
    }
    if (parts_.feature_range) {
        const auto [a, b] = *parts_.feature_range;
        out = arithmetic("+", arithmetic("*", std::move(out), number(b - a)), number(a));
    }
    return out;
}

void Scale::after_learn(const step::Values &values) const {
    // The spread is read, or the centre where there is no spread, as the
    // old `apply` read them; a scaler of neither learns nothing to miss.
    const char *read = parts_.spread ? "scale" : parts_.center ? "center" : nullptr;
    for (const auto &column : values) {
        if (read != nullptr && learned_value(column, read).IsNull()) {
            throw core::StepError(
                std::format("cannot learn from column {}: every value is missing.",
                            select::python_repr(column.column)),
                "there is nothing to learn from.", "drop the column, or exclude it with cols=.",
                name(), 0);
        }
        const duckdb::Value flag = learned_value(column, "infinite");
        if (!flag.IsNull() && !std::isfinite(flag.GetValue<double>())) {
            throw core::StepError(std::format("cannot learn from column {}: it contains infinity.",
                                              select::python_repr(column.column)),
                                  "infinity makes what is learned meaningless.",
                                  "replace the infinite values with NULL before this step.", name(),
                                  0);
        }
    }
}

bool Scale::learns() const {
    return true;
}

bool Scale::keep() const {
    return keep_;
}

std::optional<std::string> Scale::suffix() const {
    return suffix_;
}

} // namespace sq::steps
