/// @file
/// The imputer (impute.hpp): its fill values checked, the columns each
/// suits, what it learns and how it fills, as DuckDB's own trees, its
/// indicator too: the old `Impute`'s.
#include "steps/impute.hpp"

#include "agg/agg.hpp"
#include "core/expects.hpp"
#include "expr/tree.hpp"
#include "group/group.hpp"
#include "select/select.hpp"
#include "step/step.hpp"
#include "steps/scale.hpp"
#include "steps/shared.hpp"

#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/string_type.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/conjunction_expression.hpp"
#include "duckdb/parser/expression/operator_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <algorithm>
#include <array>
#include <format>
// std::function, the type of Part::build: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <functional> // IWYU pragma: keep
#include <memory>     // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::steps {

namespace {

using detail::as_double;
using detail::when;

/// The aggregates with a shortcut of their own, named after them.
constexpr std::array<std::string_view, 3> shortcuts = {"mean", "median", "mode"};

/// The aggregates taking any type whose result keeps the column's type.
constexpr std::array<std::string_view, 3> keeps_type = {"mode", "min", "max"};

/// Say whether a name is among some.
/// @param names The names.
/// @param name The name.
/// @return True when it is.
bool among(std::span<const std::string_view> names, std::string_view name) {
    return std::ranges::find(names, name) != names.end();
}

/// Return the approximate median, `sq.agg.median(approx=True)`.
/// @return It.
const agg::Aggregate &approx_median() {
    static const agg::Aggregate approx = [] {
        const agg::Aggregate *median = agg::lookup("median");
        SQ_EXPECTS(median != nullptr);
        const std::vector<agg::Given> given{agg::given("approx", agg::Value{true})};
        return median->with(given);
    }();
    return approx;
}

/// Say whether an aggregate is the approximate median.
/// @param aggregate The aggregate.
/// @return True for it.
bool is_approx_median(const agg::Aggregate &aggregate) {
    return aggregate == approx_median();
}

/// Return an aggregate fill value's aggregate and build.
/// @param fill The fill value, of `Fill::Is::aggregate`.
/// @return Its aggregate.
/// @throws core::Error When it holds none, a bug in its maker.
const Part &part_in(const Fill &fill) {
    const Part *part = fill.aggregate ? &*fill.aggregate : nullptr;
    SQ_EXPECTS(part != nullptr);
    return *part;
}

/// Return an aggregate fill value's aggregate.
/// @param fill The fill value, of `Fill::Is::aggregate`.
/// @return Its aggregate.
const agg::Aggregate &aggregate_in(const Fill &fill) {
    return part_in(fill).aggregate;
}

/// Say whether an aggregate's result can fill a column at all (the old
/// `_fills`).
/// @param aggregate The aggregate.
/// @return True for one of numbers, the mode, `min` and `max`.
bool fills(const agg::Aggregate &aggregate) {
    return aggregate.numeric_only() || among(keeps_type, aggregate.name());
}

/// Say whether a fill value can fill a column of a type (the old `_suits`).
/// @param fill The fill value.
/// @param type The column's type.
/// @return True when it can.
bool suits(const Fill &fill, const duckdb::LogicalType &type) {
    switch (fill.is) {
    case Fill::Is::none:
        return true;
    case Fill::Is::aggregate:
        if (aggregate_in(fill).numeric_only()) {
            return column_kind(type) == "numeric";
        }
        return among(keeps_type, aggregate_in(fill).name());
    case Fill::Is::constant:
        break;
    }
    return fill_kind(fill.constant) == column_kind(type);
}

/// Say whether a fill value keeps a column's own type, so an ENUM column is
/// cast back to its ENUM: a text, or an aggregate that does not take
/// numbers.
/// @param fill The fill value.
/// @return True for those.
bool keeps_text(const Fill &fill) {
    if (fill.is == Fill::Is::aggregate) {
        return !aggregate_in(fill).numeric_only();
    }
    return fill.is == Fill::Is::constant && fill_kind(fill.constant) == "text";
}

/// Return whether a fill is of numbers, which `filled` writes as doubles:
/// an aggregate of numbers alone, or a numeric constant.
/// @param fill The fill.
/// @return Whether it is.
bool numeric_fill(const Fill &fill) {
    return fill.is == Fill::Is::aggregate ? aggregate_in(fill).numeric_only()
                                          : fill_kind(fill.constant) == "numeric";
}

/// Return whether a column's value is NULL.
/// @param x The column.
/// @return `x IS NULL`.
expr::Tree is_null(expr::Tree x) {
    return duckdb::make_uniq<duckdb::OperatorExpression>(duckdb::ExpressionType::OPERATOR_IS_NULL,
                                                         std::move(x));
}

/// Return whether a column's value is missing: NULL, or NaN in a FLOAT or
/// DOUBLE column alone (the old `_missing`, the type known here).
/// @param x The column.
/// @param type Its type.
/// @return `x IS NULL`, or `x IS NULL OR isnan(x)` for a floating column.
expr::Tree missing(const expr::Tree &x, const duckdb::LogicalType &type) {
    const auto id = type.id();
    if (id != duckdb::LogicalTypeId::FLOAT && id != duckdb::LogicalTypeId::DOUBLE) {
        return is_null(x->Copy());
    }
    std::vector<expr::Tree> args;
    args.push_back(x->Copy());
    return duckdb::make_uniq<duckdb::ConjunctionExpression>(duckdb::ExpressionType::CONJUNCTION_OR,
                                                            is_null(x->Copy()),
                                                            expr::call("isnan", std::move(args)));
}

/// Refuse an expression that is no constant (the old `_resolve`'s message).
/// @param text The expression, as `str` writes it.
[[noreturn]] void refuse_expression(std::string_view text) {
    throw core::UserError(
        std::format("sq.impute got value={}, an expression that is not a constant.", text),
        "a fill value is an aggregate, its name, a constant or None.",
        "give a constant, such as sq.fn.const('unknown'), or an aggregate, such as "
        "sq.agg.median.");
}

/// Refuse a value that is no fill value (the old `_resolve`'s message).
/// @param repr The value, as `repr` writes it.
[[noreturn]] void refuse_value(std::string_view repr) {
    throw core::UserError(
        std::format("sq.impute got value={}, which is not a fill value.", repr),
        "a fill value is an aggregate (sq.agg.median), its name ('median'), a constant (0, "
        "'unknown') or None.",
        "give one of those; for a value per column, give a dict as the first argument.");
}

/// Say whether a value is nested (a list, a struct, a map...): an
/// expression holding one is no constant fill value (the old `_resolve`).
/// @param value The value.
/// @return True for a nested value.
bool is_nested(const duckdb::Value &value) {
    return value.type().IsNested();
}

/// Return the text a constant holds, when it is text.
/// @param value The constant.
/// @return Its text; nothing for any other type.
std::optional<std::string> text_of(const duckdb::Value &value) {
    if (value.type().id() != duckdb::LogicalTypeId::VARCHAR || value.IsNull()) {
        return std::nullopt;
    }
    return value.GetValue<std::string>();
}

/// Return a text constant naming an aggregate, as it prints.
/// @param text The text.
/// @return `sq.fn.const('<text>')`.
std::string literal_repr(std::string_view text) {
    return std::format("sq.fn.const({})", select::python_repr(text));
}

/// Return a setting's `repr`, from the settings differing from their
/// defaults.
/// @param settings The settings.
/// @param name The setting.
/// @return Its `repr`; nothing when it has its default.
std::optional<std::string> setting(std::span<const std::pair<std::string, std::string>> settings,
                                   std::string_view name) {
    const auto found =
        std::ranges::find(settings, name, &std::pair<std::string, std::string>::first);
    if (found == settings.end()) {
        return std::nullopt;
    }
    return found->second;
}

/// Refuse a fill value of a type no fill value has, as the constructor's
/// check for any caller.
/// @param fill The fill value.
void check_made(const Fill &fill) {
    if (fill.is == Fill::Is::aggregate) {
        SQ_EXPECTS(fill.aggregate.has_value());
    }
    if (fill.is == Fill::Is::constant && !fill_kind(fill.constant)) {
        refuse_value(fill.repr);
    }
}

/// Refuse a fill value that cannot fill a column (the old `_check_suits`).
/// @param step The step's name.
/// @param field The column.
/// @param fill Its fill value.
/// @throws core::StepError When the value does not suit the column, with
///     the old messages (no position: the compositor names it).
void refuse_unsuited(const std::string &step, const step::Field &field, const Fill &fill) {
    if (suits(fill, field.type)) {
        return;
    }
    const std::string type = field.type.ToString();
    const std::string quoted = select::python_repr(field.name);
    if (fill.is == Fill::Is::aggregate && !fills(aggregate_in(fill))) {
        throw core::StepError(
            std::format("cannot impute column {}, which is {}, with {}.", quoted, type, fill.repr),
            "its result is not a value of the column (a count, or a list of values), so it "
            "cannot fill one.",
            "use an aggregate whose result is a value, such as sq.agg.median, sq.agg.mode, "
            "sq.agg.min or sq.agg.max.",
            step, 0);
    }
    if (fill.is == Fill::Is::aggregate) {
        throw core::StepError(std::format("cannot impute column {}, which is {} (text or another "
                                          "non-numeric type), with {}, which takes numbers.",
                                          quoted, type, fill.repr),
                              "an aggregate of numbers learns from numbers alone.",
                              "choose numeric columns with cols=, fill it with sq.impute.mode or "
                              "a constant, or drop it before this step.",
                              step, 0);
    }
    const std::string kind = fill_kind(fill.constant).value_or(type);
    throw core::StepError(
        std::format("cannot fill column {}, which is {}, with the {} {}.", quoted, type, kind,
                    fill.repr),
        std::format("a column holds one type, and a {} is not {}.", kind, type),
        std::format("give a constant of the column's type, or choose {} columns with cols=.", kind),
        step, 0);
}

/// Refuse a text that is not a declared value of an ENUM column (the old
/// `_check_declared`).
/// @param step The step's name.
/// @param field The column.
/// @param fill Its fill value.
/// @throws core::StepError For such a text (no position: the compositor
///     names it).
void refuse_undeclared(const std::string &step, const step::Field &field, const Fill &fill) {
    const auto text = fill.is == Fill::Is::constant ? text_of(fill.constant) : std::nullopt;
    if (field.type.id() != duckdb::LogicalTypeId::ENUM || !text ||
        duckdb::EnumType::GetPos(field.type, duckdb::string_t(*text)) >= 0) {
        return;
    }
    const std::string shown = select::python_repr(*text);
    throw core::StepError(
        std::format("cannot fill column {}, which is {}, with {}.", select::python_repr(field.name),
                    field.type.ToString(), shown),
        std::format("an ENUM holds only its declared values, and {} is not one of them.", shown),
        "pass one of the declared values, or cast the column to VARCHAR before this step.", step,
        0);
}

/// Add a setting to a call's keywords when it differs from its default.
/// @param kwargs The keywords.
/// @param settings The settings differing from their defaults.
/// @param name The setting.
void add_setting(std::vector<std::pair<std::string, std::string>> &kwargs,
                 std::span<const std::pair<std::string, std::string>> settings,
                 const std::string &name) {
    if (auto shown = setting(settings, name)) {
        kwargs.emplace_back(name, *std::move(shown));
    }
}

/// Return a dict of fill values as it prints.
/// @param by_column Each column and its fill value.
/// @return `{'age': sq.agg.median, 'city': 'unknown'}`.
std::string dict_repr(std::span<const std::pair<std::string, Fill>> by_column) {
    std::string dict = "{";
    for (const auto &[column, fill] : by_column) {
        if (dict.size() > 1) {
            dict += ", ";
        }
        dict += select::python_repr(column) + ": " + fill.repr;
    }
    return dict + "}";
}

/// Return an aggregate given as a fill value.
/// @param given The value given, of `GivenFill::Is::aggregate`.
/// @param constant Whether it was given to `sq.impute.constant`.
/// @return The fill value.
/// @throws core::UserError For an aggregate given as a constant.
Fill aggregate_fill(const GivenFill &given, bool constant) {
    const agg::Aggregate *aggregate = given.aggregate ? &*given.aggregate : nullptr;
    SQ_EXPECTS(aggregate != nullptr);
    std::string repr = aggregate->repr();
    if (constant) {
        throw core::UserError(
            std::format("sq.impute.constant got {}, an aggregate.", repr),
            "a constant is a value given, not learned.",
            std::format("give the aggregate as value=, such as sq.impute(value={}).", repr));
    }
    Fill out;
    out.is = Fill::Is::aggregate;
    out.aggregate = Part{.aggregate = *aggregate, .build = {}};
    out.repr = std::move(repr);
    return out;
}

} // namespace

std::optional<std::string> fill_kind(const duckdb::Value &value) {
    const duckdb::LogicalType &type = value.type();
    const std::string name = type.ToString();
    if (type.id() == duckdb::LogicalTypeId::BOOLEAN) {
        return "boolean";
    }
    if (select::is_numeric(name)) {
        return "numeric";
    }
    if (type.id() == duckdb::LogicalTypeId::VARCHAR) {
        return "text";
    }
    if (name.starts_with("TIMESTAMP")) {
        return "timestamp";
    }
    if (type.id() == duckdb::LogicalTypeId::DATE) {
        return "date";
    }
    return std::nullopt;
}

std::string column_kind(const duckdb::LogicalType &type) {
    std::string name = type.ToString();
    if (select::is_numeric(name)) {
        return "numeric";
    }
    if (select::is_text(duckdb::StringUtil::Lower(duckdb::LogicalTypeIdToString(type.id())))) {
        return "text";
    }
    if (name.starts_with("TIMESTAMP")) {
        return "timestamp";
    }
    if (type.id() == duckdb::LogicalTypeId::BOOLEAN) {
        return "boolean";
    }
    if (type.id() == duckdb::LogicalTypeId::DATE) {
        return "date";
    }
    return name;
}

Fill check_fill(const GivenFill &given, bool constant) {
    Fill out;
    switch (given.is) {
    case GivenFill::Is::none:
        out.is = Fill::Is::none;
        out.repr = "None";
        return out;
    case GivenFill::Is::aggregate:
        return aggregate_fill(given, constant);
    case GivenFill::Is::expression:
    case GivenFill::Is::value:
        break;
    }
    const bool expression = given.is == GivenFill::Is::expression;
    if (!expression && !constant && given.item.is == agg::Given::Is::text) {
        if (const agg::Aggregate *found = agg::lookup(given.item.text)) {
            out.is = Fill::Is::aggregate;
            out.aggregate = Part{.aggregate = *found, .build = {}};
            out.repr = found->repr();
            out.named = true;
            return out;
        }
    }
    const auto &value = given.constant;
    if (expression && (!value || is_nested(*value))) {
        refuse_expression(given.text);
    }
    if (!value || !fill_kind(*value)) {
        refuse_value(given.item.repr());
    }
    out.is = Fill::Is::constant;
    out.constant = *value;
    out.repr = given.item.repr();
    // A text naming an aggregate is a constant only when given as one.
    if (const auto text = text_of(*value); text && agg::lookup(*text) != nullptr) {
        out.literal = true;
        out.repr = literal_repr(*text);
    }
    return out;
}

bool check_indicator(const agg::Given::Item &given) {
    if (given.is == agg::Given::Is::boolean) {
        return given.boolean;
    }
    throw core::UserError(
        std::format("sq.impute got indicator={}, which is not True or False.", given.repr()),
        "indicator says whether to add a column marking where values were missing.",
        "give indicator=True or indicator=False.");
}

void check_dict_indicator(bool indicator, const agg::Repr &dict) {
    if (!indicator) {
        return;
    }
    throw core::UserError(
        std::format("sq.impute got the dict {} and indicator=True.", dict()),
        "a dict step is one static step, choosing a value per column, and the indicator would "
        "make it dynamic.",
        "leave indicator out of the dict step and add sq.impute.indicator(...) as its own step "
        "before it.");
}

void check_dict_cols(std::span<const std::string> keys,
                     const std::optional<std::vector<std::string>> &cols, bool has_cols,
                     const agg::Repr &dict, const agg::Repr &cols_repr) {
    if (!has_cols || (cols && std::ranges::equal(*cols, keys))) {
        return;
    }
    throw core::UserError(
        std::format("sq.impute got the dict {} and cols={}.", dict(), cols_repr()),
        "a dict names the columns itself, by its keys.", "leave cols= out.");
}

Impute::Impute(std::optional<select::Selector> cols, Fill value, bool keep,
               std::optional<std::string> suffix, bool indicator)
    : cols_(std::move(cols)), value_(std::move(value)), keep_(keep), suffix_(std::move(suffix)),
      indicator_(indicator) {
    check_made(*value_);
}

void Impute::refuse_own_settings(std::string_view step) const {
    // With keep and no value the column stays unfilled under its own name
    // beside its flag: no output takes the suffix.
    if (!indicator_ || !keep_ || !suffix_ || !value_ || value_->is != Fill::Is::none) {
        return;
    }
    throw core::StepError(
        std::format("impute has suffix='{}' with keep=True, indicator=True and no value.",
                    *suffix_),
        "with no value the imputer keeps the column and adds only its missing column, so the "
        "suffix names nothing.",
        "drop suffix, or give a value to fill with.", std::string(step), 0);
}

Impute::Impute(std::vector<std::pair<std::string, Fill>> by_column, bool keep,
               std::optional<std::string> suffix, bool indicator)
    : by_column_(std::move(by_column)), keep_(keep), suffix_(std::move(suffix)) {
    check_dict_indicator(indicator, [this] { return dict_repr(by_column_); });
    for (const auto &[column, fill] : by_column_) {
        check_made(fill);
    }
}

std::string Impute::name() const {
    if (!value_) {
        return "impute";
    }
    switch (value_->is) {
    case Fill::Is::none:
        return indicator_ ? "indicator" : "impute";
    case Fill::Is::constant:
        return "constant";
    case Fill::Is::aggregate:
        break;
    }
    const agg::Aggregate &aggregate = aggregate_in(*value_);
    const std::string_view named = aggregate.name();
    const agg::Aggregate *plain = agg::lookup(named);
    const bool shortcut = among(shortcuts, named) && plain != nullptr &&
                          (aggregate == *plain || is_approx_median(aggregate));
    return shortcut ? std::string(named) : "impute";
}

const Fill &Impute::fill_of(const std::string &column) const {
    if (value_) {
        return *value_;
    }
    const auto found = std::ranges::find(by_column_, column, &std::pair<std::string, Fill>::first);
    SQ_EXPECTS(found != by_column_.end());
    return found->second;
}

std::vector<std::string> Impute::chosen(const step::Schema &schema) const {
    const auto typed = step::selectable(schema);
    if (!value_) {
        std::vector<std::string> keys;
        keys.reserve(by_column_.size());
        for (const auto &[column, fill] : by_column_) {
            keys.push_back(column);
        }
        return select::Selector::cols(std::move(keys)).resolve(typed);
    }
    if (cols_) {
        return cols_->resolve(typed);
    }
    // An aggregate filling no column takes every column, to be refused.
    const bool refused = value_->is == Fill::Is::aggregate && !fills(aggregate_in(*value_));
    std::vector<std::string> out;
    out.reserve(schema.size());
    for (const auto &field : schema) {
        if (refused || suits(*value_, field.type)) {
            out.push_back(field.name);
        }
    }
    return out;
}

std::vector<std::string> Impute::inputs(const step::Schema &schema) const {
    auto out = chosen(schema);
    for (const auto &column : out) {
        const auto field = std::ranges::find(schema, column, &step::Field::name);
        SQ_EXPECTS(field != schema.end());
        refuse_unsuited(name(), *field, fill_of(column));
        refuse_undeclared(name(), *field, fill_of(column));
    }
    return out;
}

step::Learns Impute::to_learn(const step::Field &x) const {
    const Fill &fill = fill_of(x.name);
    step::Learns learns;
    const expr::Tree column = expr::column(x.name);
    if (fill.is == Fill::Is::aggregate) {
        learns.push_back({.name = "value", .aggregate = detail::built(part_in(fill), column)});
        if (aggregate_in(fill).numeric_only()) {
            learns.push_back(
                {.name = "infinite", .aggregate = detail::infinite(column), .hidden = true});
        }
    }
    if (indicator_) {
        std::vector<expr::Tree> args;
        args.push_back(missing(column, x.type));
        learns.push_back({.name = "missing", .aggregate = expr::call("bool_or", std::move(args))});
    }
    return learns;
}

step::Applied Impute::to_apply(const step::Field &x, const step::Learned &learned) const {
    if (!indicator_) {
        return filled(x, learned);
    }
    // A dynamic step is applied with its real values: `missing` is known.
    const duckdb::Value *seen = learned.value("missing");
    SQ_EXPECTS(seen != nullptr);
    std::vector<step::Output> out;
    // With keep and no value, the column kept is already the unfilled one.
    if (!keep_ || fill_of(x.name).is != Fill::Is::none) {
        out.push_back({.label = "", .expression = filled(x, learned)});
    }
    // NULL learned for missing: no rows, so nothing was missing.
    if (!seen->IsNull() && seen->GetValue<bool>()) {
        out.push_back({.label = "missing",
                       .expression = detail::flag(missing(expr::column(x.name), x.type))});
    }
    return out;
}

expr::Tree Impute::filled(const step::Field &x, const step::Learned &learned) const {
    const Fill &fill = fill_of(x.name);
    if (fill.is == Fill::Is::none) {
        return expr::column(x.name);
    }
    const bool numbers = numeric_fill(fill);
    expr::Tree column = expr::column(x.name);
    // Text replaces NULL alone: a text column holds no NaN.
    expr::Tree test = fill.is == Fill::Is::constant && fill_kind(fill.constant) == "text"
                          ? is_null(column->Copy())
                          : missing(column, x.type);
    expr::Tree value =
        fill.is == Fill::Is::aggregate ? learned["value"].Copy() : expr::constant(fill.constant);
    if (numbers) {
        return when(std::move(test), as_double(std::move(value)), as_double(std::move(column)));
    }
    expr::Tree out = when(std::move(test), std::move(value), std::move(column));
    if (x.type.id() == duckdb::LogicalTypeId::ENUM && keeps_text(fill)) {
        return duckdb::make_uniq<duckdb::CastExpression>(x.type, std::move(out));
    }
    return out;
}

void Impute::check_learned(const step::Values &values) const {
    for (const auto &column : values) {
        if (fill_of(column.column).is != Fill::Is::aggregate) {
            continue;
        }
        if (detail::learned_value(column, "value").IsNull()) {
            detail::refuse_all_missing(name(), column.column);
        }
        detail::refuse_infinite(name(), column);
    }
}

bool Impute::learns() const {
    const auto learned = [](const Fill &fill) { return fill.is == Fill::Is::aggregate; };
    if (indicator_) {
        return true;
    }
    if (value_) {
        return learned(*value_);
    }
    return std::ranges::any_of(by_column_,
                               [&](const auto &entry) { return learned(entry.second); });
}

bool Impute::learns_exact_median() const {
    const auto median = [](const Fill &fill) {
        return fill.is == Fill::Is::aggregate && exact_median(fill.aggregate);
    };
    return (value_ && median(*value_)) ||
           std::ranges::any_of(by_column_, [&](const auto &entry) { return median(entry.second); });
}

std::optional<step::Kind> Impute::declared() const {
    return indicator_ ? step::Kind::dynamic : step::Kind::stable;
}

std::optional<duckdb::LogicalType> Impute::creates() const {
    if (!indicator_) {
        return std::nullopt;
    }
    return duckdb::LogicalType::INTEGER;
}

bool Impute::keeps_inputs() const {
    return indicator_;
}

bool Impute::copies_inputs() const {
    return indicator_ && keep_ && value_ && value_->is != Fill::Is::none;
}

duckdb::LogicalType Impute::kept_type(const step::Field &x) const {
    // The planner asks of an unknown group too, whose name is not known: a
    // fill by column has none for it.
    if (!value_ && std::ranges::find(by_column_, x.name, &std::pair<std::string, Fill>::first) ==
                       by_column_.end()) {
        return x.type;
    }
    const Fill &fill = fill_of(x.name);
    if (fill.is == Fill::Is::none) {
        return x.type;
    }
    return numeric_fill(fill) ? duckdb::LogicalType::DOUBLE : x.type;
}

std::optional<select::Selector> Impute::cols() const {
    return cols_;
}

bool Impute::keep() const {
    return keep_;
}

std::optional<std::string> Impute::suffix() const {
    return suffix_;
}

std::optional<std::string>
Impute::call(std::span<const std::pair<std::string, std::string>> settings) const {
    std::vector<std::string> args;
    std::vector<std::pair<std::string, std::string>> kwargs;
    std::string path = "sq.impute";
    if (!value_) {
        args.push_back(dict_repr(by_column_));
    } else {
        const std::string shortcut = name();
        add_setting(kwargs, settings, "cols");
        if (among(shortcuts, shortcut) || shortcut == "indicator") {
            path += "." + shortcut;
            if (value_->is == Fill::Is::aggregate && is_approx_median(aggregate_in(*value_))) {
                kwargs.emplace_back("approx", "True");
            }
        } else if (shortcut == "constant") {
            path += ".constant";
            args.push_back(value_->repr);
        } else {
            kwargs.emplace_back("value", value_->repr);
        }
        if (indicator_ && shortcut != "indicator") {
            kwargs.emplace_back("indicator", "True");
        }
    }
    add_setting(kwargs, settings, "keep");
    add_setting(kwargs, settings, "suffix");
    return group::call_repr(path, args, kwargs);
}

} // namespace sq::steps
