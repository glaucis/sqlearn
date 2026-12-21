/// @file
/// The imputer, `sq.impute` (spec §4.6 of
/// docs/specs/archived/native-engine-g3-steps.md): it fills each column's missing
/// values (NULL, and NaN in a floating column alone) with an aggregate
/// learned from it or a constant; picks by default the columns its value
/// suits, and refuses the others with the old messages; refuses an
/// all-missing column and infinity at learn; checks the values a user gives,
/// and prints as the shortest call that rebuilds it.
#include "steps/impute.hpp"

#include "agg/agg.hpp"
#include "compose/compose.hpp"
#include "core/error.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"
#include "step/step.hpp"
#include "steps/scale.hpp"
#include "steps/shared.hpp"

#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/expression/function_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <cstddef>
#include <format>
// std::function, the type of Part::build and of a repr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <functional> // IWYU pragma: keep
// std::default_delete, the deleter of a DuckDB result: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::agg::Given;
using sq::compose::Input;
using sq::core::StepError;
using sq::core::UserError;
using sq::step::Values;
using sq::steps::Fill;
using sq::steps::GivenFill;
using sq::steps::Impute;

/// Return a value as the bindings classify it.
Given::Item item(Given::Is is, std::string repr, std::string text = {}) {
    return {.is = is,
            .number = 0.0,
            .boolean = false,
            .text = std::move(text),
            .repr = [repr = std::move(repr)] { return repr; }};
}

/// Return a built-in aggregate as given.
GivenFill aggregate(std::string_view name) {
    const sq::agg::Aggregate *found = sq::agg::lookup(name);
    REQUIRE(found != nullptr);
    return {.is = GivenFill::Is::aggregate,
            .item = item(Given::Is::other, found->repr()),
            .aggregate = *found,
            .constant = std::nullopt,
            .text = {}};
}

/// Return a plain value as given: its constant, as DuckDB makes it.
GivenFill plain(const duckdb::Value &value, std::string repr) {
    const Given::Is is =
        value.type().id() == duckdb::LogicalTypeId::VARCHAR ? Given::Is::text : Given::Is::other;
    return {.is = GivenFill::Is::value,
            .item = item(is, std::move(repr),
                         is == Given::Is::text ? value.GetValue<std::string>() : std::string()),
            .aggregate = std::nullopt,
            .constant = value,
            .text = {}};
}

/// Return a str as given.
GivenFill text(std::string_view value) {
    return plain(duckdb::Value(std::string(value)), "'" + std::string(value) + "'");
}

/// Return None as given.
GivenFill none() {
    return {.is = GivenFill::Is::none,
            .item = item(Given::Is::other, "None"),
            .aggregate = std::nullopt,
            .constant = std::nullopt,
            .text = {}};
}

/// Return a fill value checked as `value=` takes it.
Fill fill(const GivenFill &given) {
    return sq::steps::check_fill(given, false);
}

/// Return the imputer of one fill value over every suited column.
Impute imputer(const GivenFill &given) {
    return {std::nullopt, fill(given), false, std::nullopt};
}

/// Return the imputer of one fill value with the indicator.
Impute indicated(const GivenFill &given, bool keep = false) {
    return {std::nullopt, fill(given), keep, std::nullopt, true};
}

/// Return the imputer of one fill value over chosen columns.
Impute chosen(std::vector<std::string> cols, const GivenFill &given) {
    return {sq::select::Selector::cols(std::move(cols)), fill(given), false, std::nullopt};
}

/// Return what a step learned from a query.
Values learned_from(duckdb::Connection &con, std::string_view sql, const sq::step::Step &step) {
    const Input input = sq::compose::input(con, sql);
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;
    return sq::compose::learn_chain(con, input, steps, memory).values.front();
}

/// What applying a step gave: each column's name and type, and each row.
struct Applied {
    std::vector<std::string> names;
    std::vector<duckdb::LogicalType> types;
    std::vector<std::vector<duckdb::Value>> rows;
};

/// Return what a step, learned from a query, applied to it gives.
Applied applied(duckdb::Connection &con, std::string_view sql, const sq::step::Step &step) {
    const Values values = step.learns() ? learned_from(con, sql, step) : Values{};
    const Input input = sq::compose::input(con, sql);
    const std::vector<const sq::step::Step *> steps{&step};
    const std::vector<Values> all{values};
    const auto statement = sq::compose::apply_chain(con, input, steps, all);
    REQUIRE(statement);
    const auto result = con.Query(sq::compose::apply_sql(*statement, con));
    // REQUIRE_FALSE's flags read as out of range to the analyser.
    REQUIRE(!result->HasError());
    Applied out{
        .names = {}, .types = {result->GetTypes().begin(), result->GetTypes().end()}, .rows = {}};
    for (std::size_t at = 0; at < result->ColumnCount(); ++at) {
        out.names.push_back(result->ColumnName(at).GetIdentifierName());
    }
    while (const auto chunk = result->Fetch()) {
        for (std::size_t row = 0; row < chunk->size(); ++row) {
            std::vector<duckdb::Value> one;
            one.reserve(chunk->ColumnCount());
            for (std::size_t column = 0; column < chunk->ColumnCount(); ++column) {
                one.push_back(chunk->GetValue(column, row));
            }
            out.rows.push_back(std::move(one));
        }
    }
    return out;
}

/// Return one column of what applying gave.
std::vector<duckdb::Value> column(const Applied &out, std::size_t index) {
    std::vector<duckdb::Value> values;
    values.reserve(out.rows.size());
    for (const auto &row : out.rows) {
        values.push_back(row.at(index));
    }
    return values;
}

/// Return the message a learn of a step from a query raises.
std::string refusal(duckdb::Connection &con, std::string_view sql, const Impute &step) {
    try {
        (void)learned_from(con, sql, step);
    } catch (const StepError &error) {
        CHECK(error.step() == step.name());
        CHECK(error.position() == 1);
        return error.message();
    }
    FAIL("the learn was not refused");
    return {};
}

/// Return the message checking a fill value raises.
std::string fill_refusal(const GivenFill &given, bool constant) {
    try {
        (void)sq::steps::check_fill(given, constant);
    } catch (const UserError &error) {
        return error.message();
    }
    FAIL("the value was not refused");
    return {};
}

/// Return the names a column learned, in order.
std::vector<std::string> names(const Values &values, std::string_view column) {
    const auto found = std::ranges::find(values, column, &sq::step::ColumnValues::column);
    REQUIRE(found != values.end());
    std::vector<std::string> out;
    for (const auto &entry : found->values) {
        out.push_back(entry.first);
    }
    return out;
}

/// The rows most tests fill: a DOUBLE, an INTEGER and a VARCHAR column,
/// each with one NULL; the DOUBLE one also a NaN.
constexpr std::string_view people =
    "SELECT * FROM (VALUES (1.0::DOUBLE, 1, 'oslo'), (NULL, NULL, NULL), ('nan'::DOUBLE, 3, "
    "'rome'), (4.0, 3, 'oslo'), (10.0, 4, 'lima')) v(d, i, s)";

} // namespace

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each value is read off
// the rows its test writes.

TEST_CASE("the fill of each value kind", "[steps][impute]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const auto d = duckdb::Value::DOUBLE;

    SECTION("the median of numbers, as DOUBLE, NaN missing in a DOUBLE column") {
        const Applied out = applied(con, people, imputer(aggregate("median")));
        CHECK(out.types.at(0) == duckdb::LogicalType::DOUBLE);
        CHECK(out.types.at(1) == duckdb::LogicalType::DOUBLE);
        CHECK(out.types.at(2) == duckdb::LogicalType::VARCHAR);
        CHECK(column(out, 0) == std::vector{d(1.0), d(4.0), d(4.0), d(4.0), d(10.0)});
        CHECK(column(out, 1) == std::vector{d(1.0), d(3.0), d(3.0), d(3.0), d(4.0)});
        CHECK(column(out, 2).at(1).IsNull());
    }
    SECTION("the mean") {
        const Applied out = applied(con, people, imputer(aggregate("mean")));
        CHECK(column(out, 0) == std::vector{d(1.0), d(5.0), d(5.0), d(4.0), d(10.0)});
        CHECK(column(out, 1) == std::vector{d(1.0), d(2.75), d(3.0), d(3.0), d(4.0)});
    }
    SECTION("the mode, keeping each column's type") {
        const Applied out = applied(con, people, imputer(aggregate("mode")));
        CHECK(out.types.at(1) == duckdb::LogicalType::INTEGER);
        CHECK(out.types.at(2) == duckdb::LogicalType::VARCHAR);
        CHECK(column(out, 1).at(1) == duckdb::Value::INTEGER(3));
        CHECK(column(out, 2).at(1) == duckdb::Value("oslo"));
        // Each DOUBLE value once: the smallest wins the tie; NaN is no value.
        CHECK(column(out, 0) == std::vector{d(1.0), d(1.0), d(1.0), d(4.0), d(10.0)});
    }
    SECTION("a number, as DOUBLE, into the numeric columns") {
        const Applied out = applied(con, people, imputer(plain(duckdb::Value::INTEGER(0), "0")));
        CHECK(out.types.at(1) == duckdb::LogicalType::DOUBLE);
        CHECK(column(out, 0) == std::vector{d(1.0), d(0.0), d(0.0), d(4.0), d(10.0)});
        CHECK(column(out, 1).at(1) == d(0.0));
        CHECK(column(out, 2).at(1).IsNull());
    }
    SECTION("a text, into the text columns") {
        const Applied out = applied(con, people, imputer(text("unknown")));
        CHECK(column(out, 2).at(1) == duckdb::Value("unknown"));
        CHECK(column(out, 0).at(1).IsNull());
    }
    SECTION("a date, into the date columns") {
        const auto day = duckdb::Value::DATE(2020, 1, 1);
        const Applied out =
            applied(con, "SELECT * FROM (VALUES (NULL::DATE), (DATE '2021-01-01')) v(t)",
                    imputer(plain(day, "datetime.date(2020, 1, 1)")));
        CHECK(column(out, 0) == std::vector{day, duckdb::Value::DATE(2021, 1, 1)});
    }
    SECTION("a bool, into the boolean columns") {
        const Applied out = applied(con, "SELECT * FROM (VALUES (NULL::BOOLEAN), (true)) v(b)",
                                    imputer(plain(duckdb::Value::BOOLEAN(false), "False")));
        CHECK(column(out, 0) ==
              std::vector{duckdb::Value::BOOLEAN(false), duckdb::Value::BOOLEAN(true)});
    }
    SECTION("None leaves the values missing") {
        const Applied out = applied(con, people, imputer(none()));
        CHECK(column(out, 2).at(1).IsNull());
        CHECK(column(out, 0).at(1).IsNull());
    }
    SECTION("a dict, each column its own") {
        std::vector<std::pair<std::string, Fill>> by_column;
        by_column.emplace_back("i", fill(aggregate("median")));
        by_column.emplace_back("s", fill(text("unknown")));
        const Impute step(std::move(by_column), false, std::nullopt);
        const Applied out = applied(con, people, step);
        CHECK(column(out, 0).at(1).IsNull());
        CHECK(column(out, 1).at(1) == d(3.0));
        CHECK(column(out, 2).at(1) == duckdb::Value("unknown"));
    }
}

TEST_CASE("nan is missing only in floating columns", "[steps][impute]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Applied out = applied(con,
                                "SELECT * FROM (VALUES ('nan', 'nan'::FLOAT), ('nan', 1.0), (NULL, "
                                "NULL), ('a', 2.0)) v(s, f)",
                                imputer(aggregate("mode")));
    // The text 'nan' is a value: it is the mode, and stays.
    CHECK(column(out, 0) == std::vector<duckdb::Value>{duckdb::Value("nan"), duckdb::Value("nan"),
                                                       duckdb::Value("nan"), duckdb::Value("a")});
    CHECK(out.types.at(1) == duckdb::LogicalType::FLOAT);
    CHECK(column(out, 1).at(0) == duckdb::Value::FLOAT(1.0F));
}

TEST_CASE("an ENUM column keeps its type, filled by a text or the mode", "[steps][impute]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const std::string_view sql =
        "SELECT e::ENUM('a', 'b', 'c') AS e FROM (VALUES ('a'), ('a'), (NULL), ('b')) v(e)";
    for (const bool by_text : {true, false}) {
        INFO(by_text);
        const Applied out = applied(
            con, sql, by_text ? chosen({"e"}, text("c")) : chosen({"e"}, aggregate("mode")));
        CHECK(out.types.at(0).ToString() == "ENUM('a', 'b', 'c')");
        CHECK(column(out, 0).at(2).ToString() == (by_text ? "c" : "a"));
    }
}

TEST_CASE("the columns the value suits by default", "[steps][impute]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(
        con, "SELECT 1.5 AS n, 2 AS i, 'x' AS city, DATE '2020-01-01' AS day, true AS flag, "
             "TIMESTAMP '2020-01-01 10:00' AS at");
    using Names = std::vector<std::string>;
    CHECK(imputer(aggregate("median")).inputs(input.schema) == Names{"n", "i"});
    CHECK(imputer(plain(duckdb::Value::INTEGER(0), "0")).inputs(input.schema) == Names{"n", "i"});
    CHECK(imputer(text("x")).inputs(input.schema) == Names{"city"});
    CHECK(imputer(plain(duckdb::Value::DATE(2020, 1, 1), "datetime.date(2020, 1, 1)"))
              .inputs(input.schema) == Names{"day"});
    CHECK(imputer(plain(duckdb::Value::BOOLEAN(true), "True")).inputs(input.schema) ==
          Names{"flag"});
    const duckdb::Value moment =
        duckdb::Value("2020-01-01 10:00").DefaultCastAs(duckdb::LogicalType::TIMESTAMP);
    CHECK(imputer(plain(moment, "datetime.datetime(2020, 1, 1, 10, 0)")).inputs(input.schema) ==
          Names{"at"});
    CHECK(imputer(aggregate("mode")).inputs(input.schema) ==
          Names{"n", "i", "city", "day", "flag", "at"});
    CHECK(imputer(aggregate("max")).inputs(input.schema) ==
          Names{"n", "i", "city", "day", "flag", "at"});
    CHECK(imputer(none()).inputs(input.schema) == Names{"n", "i", "city", "day", "flag", "at"});
}

TEST_CASE("a chosen column the value does not suit is refused", "[steps][impute]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    CHECK(refusal(con, people, chosen({"s"}, plain(duckdb::Value::INTEGER(0), "0"))) ==
          "cannot fill column 's', which is VARCHAR, with the numeric 0. Why: a column holds one "
          "type, and a numeric is not VARCHAR. Fix: give a constant of the column's type, or "
          "choose numeric columns with cols=.");
    CHECK(refusal(con, people, chosen({"d"}, text("unknown"))) ==
          "cannot fill column 'd', which is DOUBLE, with the text 'unknown'. Why: a column holds "
          "one type, and a text is not DOUBLE. Fix: give a constant of the column's type, or "
          "choose text columns with cols=.");
    CHECK(refusal(con, people, chosen({"s"}, aggregate("median"))) ==
          "cannot impute column 's', which is VARCHAR (text or another non-numeric type), with "
          "sq.agg.median, which takes numbers. Why: an aggregate of numbers learns from numbers "
          "alone. Fix: choose numeric columns with cols=, fill it with sq.impute.mode or a "
          "constant, or drop it before this step.");
    const std::string count =
        "cannot impute column 'd', which is DOUBLE, with sq.agg.count. Why: its result is not a "
        "value of the column (a count, or a list of values), so it cannot fill one. Fix: use an "
        "aggregate whose result is a value, such as sq.agg.median, sq.agg.mode, sq.agg.min or "
        "sq.agg.max.";
    CHECK(refusal(con, people, chosen({"d"}, aggregate("count"))) == count);
    // By default an aggregate filling no column takes every column, refused.
    CHECK(refusal(con, people, imputer(aggregate("count"))) == count);
}

TEST_CASE("an ENUM column given a text not among its values is refused", "[steps][impute]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // Each declared value fills it, the first among them.
    const Input declared =
        sq::compose::input(con, "SELECT e::ENUM('a', 'b') AS e FROM (VALUES ('a'), (NULL)) v(e)");
    for (const auto *value : {"a", "b"}) {
        CHECK(imputer(text(value)).inputs(declared.schema) == std::vector<std::string>{"e"});
    }
    CHECK(refusal(con, "SELECT e::ENUM('a', 'b') AS e FROM (VALUES ('a'), (NULL)) v(e)",
                  imputer(text("z"))) ==
          "cannot fill column 'e', which is ENUM('a', 'b'), with 'z'. Why: an ENUM holds only its "
          "declared values, and 'z' is not one of them. Fix: pass one of the declared values, or "
          "cast the column to VARCHAR before this step.");
}

TEST_CASE("an all-missing column and infinity are refused at learn", "[steps][impute]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    CHECK(refusal(con, "SELECT * FROM (VALUES (NULL::DOUBLE), ('nan'::DOUBLE)) v(x)",
                  imputer(aggregate("median"))) ==
          "cannot learn from column 'x': every value is missing. Why: there is nothing to learn "
          "from. Fix: drop the column, or exclude it with cols=.");
    CHECK(refusal(con, "SELECT NULL::VARCHAR AS dead, 'a' AS ok", imputer(aggregate("mode"))) ==
          "cannot learn from column 'dead': every value is missing. Why: there is nothing to "
          "learn from. Fix: drop the column, or exclude it with cols=.");
    CHECK(refusal(con, "SELECT * FROM (VALUES (1.0::DOUBLE), ('-inf'::DOUBLE), (NULL)) v(x)",
                  imputer(aggregate("median"))) ==
          "cannot learn from column 'x': it contains infinity. Why: infinity makes what is "
          "learned meaningless. Fix: replace the infinite values with NULL before this step.");
    // A constant learns nothing: an all-missing column is filled.
    const Applied out = applied(con, "SELECT NULL::DOUBLE AS dead",
                                imputer(plain(duckdb::Value::INTEGER(-1), "-1")));
    CHECK(column(out, 0) == std::vector{duckdb::Value::DOUBLE(-1.0)});
}

TEST_CASE("a scaler then an imputer, both refused, names the scaler first", "[steps][impute]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(
        con, "SELECT * FROM (VALUES (1.0::DOUBLE), ('inf'::DOUBLE), (3.0)) v(x)");
    const sq::steps::Scale scale(std::nullopt, false, std::nullopt);
    const Impute impute = imputer(aggregate("mean"));
    const std::vector<const sq::step::Step *> steps{&scale, &impute};
    sq::compose::Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("the learn was not refused");
    } catch (const StepError &error) {
        CHECK(error.step() == "standard");
        CHECK(error.position() == 1);
        CHECK(error.message() ==
              "cannot learn from column 'x': it contains infinity. Why: infinity makes what is "
              "learned meaningless. Fix: replace the infinite values with NULL before this step.");
    }
}

TEST_CASE("the value is learned, infinite kept to the step", "[steps][impute]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Values numbers = learned_from(con, people, imputer(aggregate("median")));
    CHECK(names(numbers, "d") == std::vector<std::string>{"value"});
    const Values any = learned_from(con, people, imputer(aggregate("mode")));
    CHECK(names(any, "s") == std::vector<std::string>{"value"});
    CHECK(!imputer(text("x")).learns());
    CHECK(imputer(text("x")).to_learn({.name = "s", .type = duckdb::LogicalType::VARCHAR}).empty());
    const auto learns =
        imputer(aggregate("mean")).to_learn({.name = "d", .type = duckdb::LogicalType::DOUBLE});
    REQUIRE(learns.size() == 2);
    CHECK(learns.at(1).name == "infinite");
    CHECK(learns.at(1).hidden);
}

TEST_CASE("a fill value is an aggregate, its name, a constant or None", "[steps][impute]") {
    const Fill named = fill(text("median"));
    CHECK(named.is == Fill::Is::aggregate);
    CHECK(named.named);
    CHECK(named.repr == "sq.agg.median");
    const Fill other = fill(text("Median"));
    CHECK(other.is == Fill::Is::constant);
    CHECK(other.constant == duckdb::Value("Median"));
    CHECK(other.repr == "'Median'");
    const Fill literal = sq::steps::check_fill(text("median"), true);
    CHECK(literal.is == Fill::Is::constant);
    CHECK(literal.literal);
    CHECK(literal.repr == "sq.fn.const('median')");
    GivenFill expression{.is = GivenFill::Is::expression,
                         .item = item(Given::Is::other, "'median'"),
                         .aggregate = std::nullopt,
                         .constant = duckdb::Value("median"),
                         .text = "'median'"};
    const Fill from_expression = fill(expression);
    CHECK(from_expression.is == Fill::Is::constant);
    CHECK(from_expression.literal);
    CHECK(fill(none()).is == Fill::Is::none);
    CHECK(fill(aggregate("mode")).is == Fill::Is::aggregate);
}

TEST_CASE("a value that is no fill value is refused", "[steps][impute]") {
    GivenFill column{.is = GivenFill::Is::expression,
                     .item = item(Given::Is::other, "\"a\""),
                     .aggregate = std::nullopt,
                     .constant = std::nullopt,
                     .text = "\"a\""};
    CHECK(fill_refusal(column, false) ==
          "sq.impute got value=\"a\", an expression that is not a constant. Why: a fill value is "
          "an aggregate, its name, a constant or None. Fix: give a constant, such as "
          "sq.fn.const('unknown'), or an aggregate, such as sq.agg.median.");
    // An expression whose constant is a list is no constant either.
    GivenFill listed = column;
    listed.constant = duckdb::Value::LIST({duckdb::Value::INTEGER(1)});
    CHECK(fill_refusal(listed, false) ==
          "sq.impute got value=\"a\", an expression that is not a constant. Why: a fill value is "
          "an aggregate, its name, a constant or None. Fix: give a constant, such as "
          "sq.fn.const('unknown'), or an aggregate, such as sq.agg.median.");
    const std::string not_fill =
        "sq.impute got value=[1], which is not a fill value. Why: a fill value is an aggregate "
        "(sq.agg.median), its name ('median'), a constant (0, 'unknown') or None. Fix: give one of "
        "those; for a value per column, give a dict as the first argument.";
    CHECK(fill_refusal(plain(duckdb::Value::LIST({duckdb::Value::INTEGER(1)}), "[1]"), false) ==
          not_fill);
    GivenFill object{.is = GivenFill::Is::value,
                     .item = item(Given::Is::other, "[1]"),
                     .aggregate = std::nullopt,
                     .constant = std::nullopt,
                     .text = {}};
    CHECK(fill_refusal(object, false) == not_fill);
    CHECK(fill_refusal(aggregate("median"), true) ==
          "sq.impute.constant got sq.agg.median, an aggregate. Why: a constant is a value given, "
          "not learned. Fix: give the aggregate as value=, such as "
          "sq.impute(value=sq.agg.median).");
}

TEST_CASE("a dict names its columns itself", "[steps][impute]") {
    const std::vector<std::string> keys{"a", "b"};
    const sq::agg::Repr dict = [] { return std::string("{'a': 'median', 'b': 0}"); };
    const sq::agg::Repr cols = [] { return std::string("'a'"); };
    sq::steps::check_dict_cols(keys, std::nullopt, false, dict, cols);
    sq::steps::check_dict_cols(keys, keys, true, dict, cols);
    try {
        sq::steps::check_dict_cols(keys, std::vector<std::string>{"a"}, true, dict, cols);
        FAIL("the dict and cols were not refused");
    } catch (const UserError &error) {
        CHECK(error.message() == "sq.impute got the dict {'a': 'median', 'b': 0} and cols='a'. "
                                 "Why: a dict names the columns itself, by its keys. Fix: leave "
                                 "cols= out.");
    }
    CHECK_THROWS_AS(sq::steps::check_dict_cols(keys, std::nullopt, true, dict, cols), UserError);
}

TEST_CASE("the name is the shortcut the settings match", "[steps][impute]") {
    CHECK(imputer(aggregate("median")).name() == "median");
    CHECK(imputer(aggregate("mean")).name() == "mean");
    CHECK(imputer(aggregate("mode")).name() == "mode");
    CHECK(imputer(text("x")).name() == "constant");
    CHECK(imputer(aggregate("max")).name() == "impute");
    CHECK(imputer(none()).name() == "impute");
    const auto approx = sq::agg::lookup("median")->with(
        std::vector<Given>{sq::agg::given("approx", sq::agg::Value{true})});
    GivenFill given = aggregate("median");
    given.aggregate = approx;
    CHECK(imputer(given).name() == "median");
    std::vector<std::pair<std::string, Fill>> by_column;
    by_column.emplace_back("a", fill(aggregate("median")));
    const Impute dict(std::move(by_column), false, std::nullopt);
    CHECK(dict.name() == "impute");
}

TEST_CASE("the approximate median is DuckDB's approx_quantile", "[steps][impute]") {
    // What the imputer stores to learn: DuckDB's approximate quantile at a
    // half, not the exact quantile's marker sorted by sqlearn.
    const auto approx = sq::agg::lookup("median")->with(
        std::vector<Given>{sq::agg::given("approx", sq::agg::Value{true})});
    GivenFill given = aggregate("median");
    given.aggregate = approx;
    const auto learns = imputer(given).to_learn({.name = "x", .type = duckdb::LogicalType::DOUBLE});
    REQUIRE(!learns.empty());
    CHECK(learns.front().name == "value");
    const auto &stored = learns.front().aggregate->Cast<duckdb::FunctionExpression>();
    CHECK(stored.FunctionName().GetIdentifierName() == "approx_quantile");
    REQUIRE(stored.GetArguments().size() == 2);
    CHECK(stored.GetArguments().at(1).GetExpression().ToString() ==
          "CAST(CAST(0.5 AS DOUBLE) AS FLOAT)");

    const auto exact =
        imputer(aggregate("median")).to_learn({.name = "x", .type = duckdb::LogicalType::DOUBLE});
    REQUIRE(!exact.empty());
    CHECK(exact.front()
              .aggregate->Cast<duckdb::FunctionExpression>()
              .FunctionName()
              .GetIdentifierName() == "__sqlearn_quantile");
}

TEST_CASE("the imputer prints as the shortest call that rebuilds it", "[steps][impute]") {
    using Settings = std::vector<std::pair<std::string, std::string>>;
    CHECK(imputer(aggregate("median")).call(Settings{}) == "sq.impute.median()");
    CHECK(imputer(aggregate("mean"))
              .call(Settings{{"cols", "['a', 'b']"}, {"value", "sq.agg.mean"}}) ==
          "sq.impute.mean(cols=['a', 'b'])");
    CHECK(imputer(plain(duckdb::Value::INTEGER(0), "0"))
              .call(Settings{{"cols", "'s'"}, {"value", "0"}, {"keep", "True"}}) ==
          "sq.impute.constant(0, cols='s', keep=True)");
    CHECK(sq::steps::Impute(std::nullopt, sq::steps::check_fill(text("median"), true), false,
                            std::nullopt)
              .call(Settings{{"value", "'median'"}}) ==
          "sq.impute.constant(sq.fn.const('median'))");
    CHECK(imputer(none()).call(Settings{{"value", "None"}}) == "sq.impute(value=None)");
    CHECK(imputer(aggregate("max")).call(Settings{{"value", "sq.agg.max"}}) ==
          "sq.impute(value=sq.agg.max)");
    const auto approx = sq::agg::lookup("median")->with(
        std::vector<Given>{sq::agg::given("approx", sq::agg::Value{true})});
    GivenFill given = aggregate("median");
    given.aggregate = approx;
    given.item = item(Given::Is::other, approx.repr());
    CHECK(imputer(given).call(Settings{{"value", approx.repr()}}) ==
          "sq.impute.median(approx=True)");
    std::vector<std::pair<std::string, Fill>> by_column;
    by_column.emplace_back("age", fill(text("median")));
    by_column.emplace_back("city", fill(text("unknown")));
    const Impute dict(std::move(by_column), false, std::nullopt);
    CHECK(dict.call(Settings{{"cols", "['age', 'city']"}, {"value", "{...}"}}) ==
          "sq.impute({'age': sq.agg.median, 'city': 'unknown'})");
}

TEST_CASE("the indicator is learned beside the value", "[steps][impute]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Values values = learned_from(con, people, indicated(aggregate("median")));
    // infinite stays kept to the step.
    CHECK(names(values, "d") == std::vector<std::string>{"value", "missing"});
    const Values alone = learned_from(con, people, indicated(none()));
    CHECK(names(alone, "s") == std::vector<std::string>{"missing"});
    CHECK(indicated(none()).learns());
    CHECK(indicated(text("x")).learns());
    // The filled column, then its 0/1 INTEGER `missing` where one was
    // missing; NaN counts in the DOUBLE column alone.
    const Applied out = applied(con, people, indicated(aggregate("median")));
    CHECK(out.names == std::vector<std::string>{"d", "d_missing", "i", "i_missing", "s"});
    CHECK(out.types.at(1) == duckdb::LogicalType::INTEGER);
    const auto flags = [](const std::vector<int> &bits) {
        std::vector<duckdb::Value> values;
        values.reserve(bits.size());
        for (const int bit : bits) {
            values.push_back(duckdb::Value::INTEGER(bit));
        }
        return values;
    };
    CHECK(column(out, 1) == flags({0, 1, 1, 0, 0}));
    CHECK(column(out, 3) == flags({0, 1, 0, 0, 0}));
    CHECK(column(out, 0).at(1) == duckdb::Value::DOUBLE(4.0));
    // A column complete at learn gets no `missing` column.
    const Applied complete =
        applied(con, "SELECT * FROM (VALUES (1.0::DOUBLE), (2.0)) v(d)", indicated(none()));
    CHECK(complete.names == std::vector<std::string>{"d"});
    // With keep and a value: the column, its filled copy, its flag; with
    // keep alone, the column and its flag.
    const Applied kept = applied(con, people, indicated(aggregate("median"), true));
    CHECK(std::ranges::equal(std::span(kept.names).first(3),
                             std::vector<std::string>{"d", "d_median", "d_missing"}));
    const Applied flagged = applied(con, people, indicated(none(), true));
    CHECK(std::ranges::equal(std::span(flagged.names).first(2),
                             std::vector<std::string>{"d", "d_missing"}));
}

TEST_CASE("the indicator makes the imputer dynamic", "[steps][impute]") {
    const Impute plain = indicated(aggregate("median"));
    CHECK(plain.declared() == sq::step::Kind::dynamic);
    CHECK(plain.creates() == duckdb::LogicalType::INTEGER);
    CHECK(plain.keeps_inputs());
    CHECK_FALSE(plain.copies_inputs());
    CHECK(indicated(aggregate("median"), true).copies_inputs());
    CHECK_FALSE(indicated(none(), true).copies_inputs());
    CHECK_FALSE(imputer(aggregate("median")).creates().has_value());
    CHECK_FALSE(imputer(aggregate("median")).keeps_inputs());
    CHECK(indicated(none()).name() == "indicator");
    CHECK(indicated(aggregate("median")).name() == "median");
    using Settings = std::vector<std::pair<std::string, std::string>>;
    CHECK(indicated(none()).call(
              Settings{{"cols", "'age'"}, {"value", "None"}, {"indicator", "True"}}) ==
          "sq.impute.indicator(cols='age')");
    CHECK(indicated(none(), true)
              .call(Settings{{"value", "None"}, {"indicator", "True"}, {"keep", "True"}}) ==
          "sq.impute.indicator(keep=True)");
    CHECK(indicated(aggregate("median")).call(Settings{{"indicator", "True"}}) ==
          "sq.impute.median(indicator=True)");
    CHECK(indicated(aggregate("max"))
              .call(Settings{{"value", "sq.agg.max"}, {"indicator", "True"}}) ==
          "sq.impute(value=sq.agg.max, indicator=True)");
}

TEST_CASE("a dict with the indicator is refused", "[steps][impute]") {
    const std::string refused =
        "sq.impute got the dict {'a': sq.agg.median} and indicator=True. Why: a dict step is "
        "one static step, choosing a value per column, and the indicator would make it "
        "dynamic. Fix: leave indicator out of the dict step and add sq.impute.indicator(...) "
        "as its own step before it.";
    std::vector<std::pair<std::string, Fill>> by_column;
    by_column.emplace_back("a", fill(aggregate("median")));
    try {
        const Impute dict(std::move(by_column), false, std::nullopt, true);
        FAIL("the dict and the indicator were not refused");
    } catch (const UserError &error) {
        CHECK(error.message() == refused);
    }
    const sq::agg::Repr given = [] { return std::string("{'a': 'median'}"); };
    sq::steps::check_dict_indicator(false, given);
    try {
        sq::steps::check_dict_indicator(true, given);
        FAIL("the dict and the indicator were not refused");
    } catch (const UserError &error) {
        CHECK(error.message().starts_with("sq.impute got the dict {'a': 'median'} and "
                                          "indicator=True."));
    }
}

TEST_CASE("the imputer's settings refused when made", "[steps][impute]") {
    // A constant of a type no fill value has, past the checks of check_fill
    // (a caller building a Fill itself): each constructor refuses it.
    const std::string refused =
        "sq.impute got value=[1], which is not a fill value. Why: a fill value is an aggregate "
        "(sq.agg.median), its name ('median'), a constant (0, 'unknown') or None. Fix: give one of "
        "those; for a value per column, give a dict as the first argument.";
    const Fill list{.is = Fill::Is::constant,
                    .aggregate = std::nullopt,
                    .constant = duckdb::Value::LIST({duckdb::Value::INTEGER(1)}),
                    .repr = "[1]",
                    .named = false,
                    .literal = false};
    try {
        const Impute one(std::nullopt, list, false, std::nullopt);
        FAIL("the constant was not refused");
    } catch (const UserError &error) {
        CHECK(error.message() == refused);
    }
    std::vector<std::pair<std::string, Fill>> by_column;
    by_column.emplace_back("a", fill(text("median")));
    by_column.emplace_back("b", list);
    try {
        const Impute dict(std::move(by_column), false, std::nullopt);
        FAIL("the dict's constant was not refused");
    } catch (const UserError &error) {
        CHECK(error.message() == refused);
    }
    // A constant of a type a fill value has is made.
    const Fill zero{.is = Fill::Is::constant,
                    .aggregate = std::nullopt,
                    .constant = duckdb::Value::INTEGER(0),
                    .repr = "0",
                    .named = false,
                    .literal = false};
    CHECK(Impute(std::nullopt, zero, false, std::nullopt).name() == "constant");
}

TEST_CASE("a suffix with keep, the indicator and no value names its step", "[steps][impute]") {
    const Impute step(std::nullopt, fill(none()), true, "f", true);
    try {
        step.refuse_own_settings("indicator");
        FAIL("the suffix was not refused");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "impute has suffix='f' with keep=True, indicator=True and no value. Why: with no "
              "value the imputer keeps the column and adds only its missing column, so the "
              "suffix names nothing. Fix: drop suffix, or give a value to fill with.");
        CHECK(error.step() == "indicator");
        CHECK(error.position() == 0);
    }
    // A value to fill, no keep, or no indicator: the suffix names an output.
    CHECK_NOTHROW(
        Impute(std::nullopt, fill(text("median")), true, "f", true).refuse_own_settings("median"));
    CHECK_NOTHROW(
        Impute(std::nullopt, fill(none()), false, "f", true).refuse_own_settings("indicator"));
    CHECK_NOTHROW(
        Impute(std::nullopt, fill(none()), true, "f", false).refuse_own_settings("impute"));
}

TEST_CASE("an indicator that is not a bool is refused", "[steps][impute]") {
    Given::Item yes = item(Given::Is::boolean, "True");
    yes.boolean = true;
    CHECK(sq::steps::check_indicator(yes));
    CHECK_FALSE(sq::steps::check_indicator(item(Given::Is::boolean, "False")));
    // ASSUMPTION: by its kind, not its truth: a truthy text or number too.
    for (const auto &[given, shown] : {std::pair{item(Given::Is::text, "'no'", "no"), "'no'"},
                                       std::pair{item(Given::Is::number, "1"), "1"},
                                       std::pair{item(Given::Is::other, "None"), "None"}}) {
        try {
            (void)sq::steps::check_indicator(given);
            FAIL("the indicator was not refused");
        } catch (const UserError &error) {
            CHECK(error.message() ==
                  std::format("sq.impute got indicator={}, which is not True or False. Why: "
                              "indicator says whether to add a column marking where values were "
                              "missing. Fix: give indicator=True or indicator=False.",
                              shown));
        }
    }
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)

TEST_CASE("the imputer learns an exact median only when a fill value is one", "[steps][impute]") {
    CHECK(imputer(aggregate("median")).learns_exact_median());
    CHECK_FALSE(imputer(aggregate("mean")).learns_exact_median());
    CHECK_FALSE(imputer(aggregate("quantile")).learns_exact_median());
    // approx=True is the median already close but not exact.
    GivenFill approx = aggregate("median");
    approx.aggregate = sq::agg::lookup("median")->with(
        std::vector<Given>{sq::agg::given("approx", sq::agg::Value{true})});
    CHECK_FALSE(imputer(approx).learns_exact_median());
    // A dict: any column's fill value.
    std::vector<std::pair<std::string, Fill>> by_column;
    by_column.emplace_back("s", fill(text("unknown")));
    by_column.emplace_back("i", fill(aggregate("median")));
    const Impute dict(std::move(by_column), false, std::nullopt);
    CHECK(dict.learns_exact_median());
    std::vector<std::pair<std::string, Fill>> no_median;
    no_median.emplace_back("i", fill(aggregate("mean")));
    const Impute dict_of_mean(std::move(no_median), false, std::nullopt);
    CHECK_FALSE(dict_of_mean.learns_exact_median());
}

TEST_CASE("the imputer declares itself static", "[steps][impute]") {
    CHECK(imputer(text("median")).declared() == sq::step::Kind::stable);
    CHECK(imputer(text("mean")).identity() == std::nullopt);
}

TEST_CASE("the imputer learns only when a column is filled by an aggregate", "[steps][impute]") {
    std::vector<std::pair<std::string, Fill>> constants;
    constants.emplace_back("a", fill(text("x")));
    constants.emplace_back("b", fill(plain(duckdb::Value::INTEGER(0), "0")));
    CHECK_FALSE(Impute(constants, false, std::nullopt).learns());
    auto mixed = constants;
    mixed.emplace_back("c", fill(aggregate("median")));
    const Impute with_aggregate(std::move(mixed), false, std::nullopt);
    CHECK(with_aggregate.learns());
    CHECK_FALSE(imputer(text("x")).learns());
    CHECK(imputer(aggregate("mean")).learns());
}

TEST_CASE("the type a filled column keeps: doubles for numbers, else its own", "[steps][impute]") {
    const sq::step::Field whole{.name = "i", .type = duckdb::LogicalType::INTEGER};
    const sq::step::Field words{.name = "s", .type = duckdb::LogicalType::VARCHAR};
    CHECK(imputer(aggregate("mean")).kept_type(whole) == duckdb::LogicalType::DOUBLE);
    CHECK(imputer(plain(duckdb::Value::INTEGER(0), "0")).kept_type(whole) ==
          duckdb::LogicalType::DOUBLE);
    CHECK(imputer(aggregate("mode")).kept_type(whole) == duckdb::LogicalType::INTEGER);
    CHECK(imputer(text("x")).kept_type(words) == duckdb::LogicalType::VARCHAR);
    CHECK(imputer(none()).kept_type(whole) == duckdb::LogicalType::INTEGER);
    // By column: each its own fill, and a column it does not name as it is.
    std::vector<std::pair<std::string, Fill>> by_column;
    by_column.emplace_back("i", fill(aggregate("median")));
    const Impute dict(std::move(by_column), false, std::nullopt);
    CHECK(dict.kept_type(whole) == duckdb::LogicalType::DOUBLE);
    CHECK(dict.kept_type(words) == duckdb::LogicalType::VARCHAR);
}

TEST_CASE("an aggregate of the user's own is built by the build the bindings give",
          "[steps][impute]") {
    const sq::agg::Aggregate *mean = sq::agg::lookup("mean");
    REQUIRE(mean != nullptr);
    const sq::steps::Part own{.aggregate = *mean, .build = [](sq::expr::Tree x) {
                                  std::vector<sq::expr::Tree> args;
                                  args.push_back(std::move(x));
                                  return sq::expr::call("min", std::move(args));
                              }};
    CHECK(sq::expr::to_sql(*sq::steps::detail::built(own, sq::expr::column("a"))) == "min(a)");
    const sq::steps::Part plain_mean{.aggregate = *mean, .build = {}};
    CHECK(sq::expr::to_sql(*sq::steps::detail::built(plain_mean, sq::expr::column("a"))) !=
          "min(a)");
}

TEST_CASE("the imputer gives the planner its cols", "[steps][impute]") {
    CHECK_FALSE(imputer(text("median")).cols().has_value());
    CHECK(chosen({"age"}, text("median")).cols() == sq::select::Selector::cols({"age"}));
}
