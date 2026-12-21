/// @file
/// The standard scaler, `sq.scale.standard` (spec §4.6 of
/// docs/specs/archived/native-engine-g3-steps.md): it learns each numeric column's
/// mean, its population standard deviation (1 where scikit-learn's test finds
/// the column constant) and, kept to itself, whether it holds infinity;
/// refuses an all-missing column and infinity at learn, and applies
/// `(x - center) / scale`, then `* (b - a) + a` with a feature range. Its
/// centre and spread are any aggregate given, or none.
#include "steps/scale.hpp"

#include "agg/agg.hpp"
#include "compose/compose.hpp"
#include "core/error.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <cmath>
#include <cstddef>
// std::function, the type of Part::build: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <functional> // IWYU pragma: keep
#include <limits>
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
using sq::step::Values;
using sq::steps::CheckedPart;
using sq::steps::GivenPart;
using sq::steps::GivenRange;
using sq::steps::Part;
using sq::steps::Parts;
using sq::steps::Scale;

/// Return a built-in aggregate as a scaler's centre or spread.
Part part(std::string_view name) {
    const sq::agg::Aggregate *found = sq::agg::lookup(name);
    REQUIRE(found != nullptr);
    return {.aggregate = *found, .build = {}};
}

/// Return a value as the bindings classify it.
Given::Item item(Given::Is is, std::string repr, double number = 0.0, std::string text = {}) {
    return {.is = is,
            .number = number,
            .boolean = false,
            .text = std::move(text),
            .repr = [repr = std::move(repr)] { return repr; }};
}

/// Return a str as given.
Given::Item text(std::string_view value) {
    return item(Given::Is::text, "'" + std::string(value) + "'", 0.0, std::string(value));
}

/// Return a number as given.
Given::Item number(double value, std::string repr) {
    return item(Given::Is::number, std::move(repr), value);
}

/// Return the message checking a centre or spread raises.
std::string part_refusal(std::string_view setting, const GivenPart &given) {
    try {
        (void)sq::steps::check_part(setting, given);
    } catch (const sq::core::UserError &error) {
        return error.message();
    }
    FAIL("the setting was not refused");
    return {};
}

/// Return the message checking a feature range raises.
std::string range_refusal(const GivenRange &given) {
    try {
        (void)sq::steps::check_range(given);
    } catch (const sq::core::UserError &error) {
        return error.message();
    }
    FAIL("the range was not refused");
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

/// Return what a scaler learned from a query.
Values learned_from(duckdb::Connection &con, std::string_view sql, const Scale &scale) {
    const Input input = sq::compose::input(con, sql);
    const std::vector<const sq::step::Step *> steps{&scale};
    sq::compose::Inspections memory;
    return sq::compose::learn_chain(con, input, steps, memory).values.front();
}

/// Return one learned value of one column.
duckdb::Value value(const Values &values, std::string_view column, std::string_view name) {
    const auto found = std::ranges::find(values, column, &sq::step::ColumnValues::column);
    REQUIRE(found != values.end());
    const auto entry =
        std::ranges::find(found->values, name, &std::pair<std::string, duckdb::Value>::first);
    REQUIRE(entry != found->values.end());
    return entry->second;
}

/// Return the first column of each row a scaler applied to a query gives.
std::vector<duckdb::Value> applied(duckdb::Connection &con, std::string_view sql,
                                   const Scale &scale, const Values &values) {
    const Input input = sq::compose::input(con, sql);
    const std::vector<const sq::step::Step *> steps{&scale};
    const std::vector<Values> all{values};
    const auto statement = sq::compose::apply_chain(con, input, steps, all);
    REQUIRE(statement);
    const auto result = con.Query(sq::compose::apply_sql(*statement, con));
    // REQUIRE_FALSE's flags read as out of range to the analyser.
    REQUIRE(!result->HasError());
    std::vector<duckdb::Value> out;
    while (const auto chunk = result->Fetch()) {
        for (std::size_t row = 0; row < chunk->size(); ++row) {
            out.push_back(chunk->GetValue(0, row));
        }
    }
    return out;
}

/// Return the message a learn of a scaler from a query raises.
std::string refusal(duckdb::Connection &con, std::string_view sql, const Scale &scale) {
    try {
        (void)learned_from(con, sql, scale);
    } catch (const StepError &error) {
        CHECK(error.step() == "standard");
        CHECK(error.position() == 1);
        return error.message();
    }
    FAIL("the learn was not refused");
    return {};
}

} // namespace

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each value is read off
// the rows its test writes.

TEST_CASE("a constant column is divided by one", "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Scale scale(std::nullopt, false, std::nullopt);
    for (const std::string_view sql :
         {"SELECT * FROM (VALUES (5.0::DOUBLE), (5.0), (5.0)) v(x)",
          "SELECT 0.1::DOUBLE AS x FROM range(1000)", "SELECT 7 AS x"}) {
        INFO(sql);
        const Values values = learned_from(con, sql, scale);
        CHECK(value(values, "x", "scale") == duckdb::Value::DOUBLE(1.0));
        for (const duckdb::Value &one : applied(con, sql, scale, values)) {
            CHECK(one == duckdb::Value::DOUBLE(0.0));
        }
    }
}

TEST_CASE("the scale is the population standard deviation", "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Scale scale(std::nullopt, false, std::nullopt);
    const std::string_view sql = "SELECT * FROM (VALUES (1), (2), (3), (4)) v(x)";
    const Values values = learned_from(con, sql, scale);
    CHECK(value(values, "x", "center") == duckdb::Value::DOUBLE(2.5));
    CHECK(value(values, "x", "scale") == duckdb::Value::DOUBLE(std::sqrt(1.25)));
    CHECK(names(values, "x") == std::vector<std::string>{"center", "scale"});
    const auto out = applied(con, sql, scale, values);
    REQUIRE(out.size() == 4);
    CHECK(out.at(0) == duckdb::Value::DOUBLE(-1.5 / std::sqrt(1.25)));
    CHECK(out.at(3) == duckdb::Value::DOUBLE(1.5 / std::sqrt(1.25)));
}

TEST_CASE("the numeric columns are scaled by default, and text chosen is refused",
          "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const std::string_view sql = "SELECT 1.5 AS a, 'oslo' AS city, 2::TINYINT AS b";
    const Input input = sq::compose::input(con, sql);
    const Scale all(std::nullopt, false, std::nullopt);
    CHECK(all.inputs(input.schema) == std::vector<std::string>{"a", "b"});
    const Scale city(sq::select::Selector::cols({"city"}), false, std::nullopt);
    CHECK(refusal(con, sql, city) ==
          "cannot scale column 'city', which is VARCHAR. Why: scaling subtracts and divides, "
          "which takes numbers. Fix: choose numeric columns with cols=, or encode the column as "
          "numbers before this step.");
}

TEST_CASE("an all-missing column is refused at learn", "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Scale scale(std::nullopt, false, std::nullopt);
    for (const std::string_view sql :
         {"SELECT * FROM (VALUES (NULL::DOUBLE), ('nan'::DOUBLE)) v(x)",
          "SELECT NULL::INTEGER AS x"}) {
        INFO(sql);
        CHECK(refusal(con, sql, scale) ==
              "cannot learn from column 'x': every value is missing. Why: there is nothing to "
              "learn from. Fix: drop the column, or exclude it with cols=.");
    }
}

TEST_CASE("an all-missing column is refused by a scaler of a spread or a centre alone",
          "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const std::string_view sql = "SELECT NULL::DOUBLE AS x";
    for (const auto &parts :
         {Parts{.center = std::nullopt, .spread = part("maxabs"), .feature_range = {}},
          Parts{.center = part("mean"), .spread = std::nullopt, .feature_range = {}}}) {
        const Scale scale(std::nullopt, false, std::nullopt, parts);
        try {
            (void)learned_from(con, sql, scale);
            FAIL("the learn was not refused");
        } catch (const StepError &error) {
            CHECK(error.message() ==
                  "cannot learn from column 'x': every value is missing. Why: there is nothing "
                  "to learn from. Fix: drop the column, or exclude it with cols=.");
        }
    }
}

TEST_CASE("infinity is refused at learn", "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Scale scale(std::nullopt, false, std::nullopt);
    for (const std::string_view sql :
         {"SELECT * FROM (VALUES (1.0::DOUBLE), ('inf'::DOUBLE)) v(x)",
          "SELECT * FROM (VALUES (1.0::DOUBLE), ('-inf'::DOUBLE), (NULL)) v(x)"}) {
        INFO(sql);
        CHECK(refusal(con, sql, scale) ==
              "cannot learn from column 'x': it contains infinity. Why: infinity makes what is "
              "learned meaningless. Fix: replace the infinite values with NULL before this "
              "step.");
    }
}

TEST_CASE("a chain of scalers names the first whose data is refused, with its own fault",
          "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(
        con, "SELECT * FROM (VALUES (1.0::DOUBLE), ('inf'::DOUBLE), (3.0)) v(x)");
    const Scale first(std::nullopt, false, std::nullopt);
    const Scale second(std::nullopt, false, std::nullopt);
    const Scale third(std::nullopt, false, std::nullopt);
    const std::vector<const sq::step::Step *> steps{&first, &second, &third};
    sq::compose::Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("the learn was not refused");
    } catch (const StepError &error) {
        // The infinity at the first scaler is the cause; the later ones
        // only see what it made of it.
        CHECK(error.position() == 1);
        CHECK(error.message() ==
              "cannot learn from column 'x': it contains infinity. Why: infinity makes what is "
              "learned meaningless. Fix: replace the infinite values with NULL before this "
              "step.");
    }
}

TEST_CASE("the scaler is named standard, keeps and suffixes as asked, and learns",
          "[steps][scale]") {
    const Scale plain(std::nullopt, false, std::nullopt);
    CHECK(plain.name() == "standard");
    CHECK(plain.learns());
    CHECK(!plain.keep());
    CHECK(!plain.suffix().has_value());
    const Scale kept(std::nullopt, true, "z");
    CHECK(kept.keep());
    CHECK(kept.suffix() == "z");
}

TEST_CASE("a near-constant column counts as constant", "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Scale scale(std::nullopt, false, std::nullopt);
    // Its variance is not 0, but under the bound on a two-pass variance's
    // rounding, as scikit-learn's _is_constant_feature judges it.
    const std::string_view sql =
        "SELECT * FROM (VALUES (1.0::DOUBLE), (1.0000000000000002::DOUBLE)) v(x)";
    const auto variance = con.Query("SELECT var_pop(x) FROM (" + std::string(sql) + ")");
    REQUIRE(!variance->HasError());
    const auto chunk = variance->Fetch();
    REQUIRE(chunk);
    REQUIRE(chunk->GetValue(0, 0).GetValue<double>() > 0.0);
    CHECK(value(learned_from(con, sql, scale), "x", "scale") == duckdb::Value::DOUBLE(1.0));
}

TEST_CASE("any spread but the standard deviation counts as constant below ten epsilons",
          "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Scale range(std::nullopt, false, std::nullopt,
                      {.center = std::nullopt, .spread = part("range"), .feature_range = {}});
    // Ten epsilons are 2.22e-15: a range of 1e-15 is below, of 3e-15 above.
    CHECK(value(learned_from(con, "SELECT * FROM (VALUES (0.0::DOUBLE), (1e-15)) v(x)", range), "x",
                "scale") == duckdb::Value::DOUBLE(1.0));
    CHECK(value(learned_from(con, "SELECT * FROM (VALUES (0.0::DOUBLE), (3e-15)) v(x)", range), "x",
                "scale") == duckdb::Value::DOUBLE(3e-15));
    // The standard deviation keeps its own test: 5e-16 is below ten
    // epsilons, yet far above its variance's rounding bound.
    const Scale standard(std::nullopt, false, std::nullopt);
    CHECK(value(learned_from(con, "SELECT * FROM (VALUES (0.0::DOUBLE), (1e-15)) v(x)", standard),
                "x", "scale") == duckdb::Value::DOUBLE(5e-16));
}

TEST_CASE("the centre and the spread are each the aggregate given, or none", "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const std::string_view sql = "SELECT * FROM (VALUES (1.0::DOUBLE), (2.0), (4.0), (9.0)) v(x)";
    const Scale robust(std::nullopt, false, std::nullopt,
                       {.center = part("median"), .spread = part("iqr"), .feature_range = {}});
    const Values values = learned_from(con, sql, robust);
    // The median 3, the quartiles 1.75 and 5.25 (numpy's linear method).
    CHECK(value(values, "x", "center") == duckdb::Value::DOUBLE(3.0));
    CHECK(value(values, "x", "scale") == duckdb::Value::DOUBLE(3.5));
    const Scale divides(std::nullopt, false, std::nullopt,
                        {.center = std::nullopt, .spread = part("maxabs"), .feature_range = {}});
    const Values only = learned_from(con, sql, divides);
    CHECK(names(only, "x") == std::vector<std::string>{"scale"});
    const auto out = applied(con, sql, divides, only);
    REQUIRE(out.size() == 4);
    CHECK(out.at(1) == duckdb::Value::DOUBLE(2.0 / 9.0));
}

TEST_CASE("a feature range stretches the scaled values onto it", "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const std::string_view sql = "SELECT * FROM (VALUES (1.0::DOUBLE), (3.0)) v(x)";
    const Scale stretched(
        std::nullopt, false, std::nullopt,
        {.center = part("mean"), .spread = part("std"), .feature_range = std::pair{2.0, 6.0}});
    const Values values = learned_from(con, sql, stretched);
    // (x - 2) / 1 gives -1 and 1, then * (6 - 2) + 2.
    const auto out = applied(con, sql, stretched, values);
    REQUIRE(out.size() == 2);
    CHECK(out.at(0) == duckdb::Value::DOUBLE(-2.0));
    CHECK(out.at(1) == duckdb::Value::DOUBLE(6.0));
}

TEST_CASE("infinity is checked at learn and kept out of what is learned", "[steps][scale]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Scale none(std::nullopt, false, std::nullopt,
                     {.center = std::nullopt, .spread = std::nullopt, .feature_range = {}});
    const Values values =
        learned_from(con, "SELECT * FROM (VALUES (1.0::DOUBLE), (2.0)) v(x)", none);
    CHECK(names(values, "x").empty());
    CHECK(refusal(con, "SELECT * FROM (VALUES (1.0::DOUBLE), ('inf'::DOUBLE)) v(x)", none) ==
          "cannot learn from column 'x': it contains infinity. Why: infinity makes what is "
          "learned meaningless. Fix: replace the infinite values with NULL before this step.");
}

TEST_CASE("a centre or spread is None, the method's own, or an aggregate", "[steps][scale]") {
    const auto given = [](Given::Item value,
                          std::optional<sq::agg::Aggregate> aggregate = std::nullopt) {
        return GivenPart{
            .none = false, .item = std::move(value), .aggregate = std::move(aggregate)};
    };
    using Is = CheckedPart::Is;
    CHECK(sq::steps::check_part("center", {.none = true, .item = {}, .aggregate = {}}).is ==
          Is::none);
    CHECK(sq::steps::check_part("center", given(text("default"))).is == Is::method);
    // Equal to the method's own, by name or as the aggregate: the method's.
    CHECK(sq::steps::check_part("center", given(text("mean"))).is == Is::method);
    CHECK(sq::steps::check_part("spread",
                                given(item(Given::Is::other, "sq.agg.std"), part("std").aggregate))
              .is == Is::method);
    // The standard deviation is the spread's own, not the centre's.
    CHECK(sq::steps::check_part("center", given(text("std"))).is == Is::aggregate);
    const CheckedPart named = sq::steps::check_part("center", given(text("median")));
    CHECK(named.is == Is::aggregate);
    CHECK(named.named);
    CHECK(named.aggregate == part("median").aggregate);
    const CheckedPart kept = sq::steps::check_part(
        "spread", given(item(Given::Is::other, "sq.agg.iqr"), part("iqr").aggregate));
    CHECK(kept.is == Is::aggregate);
    CHECK(!kept.named);
}

TEST_CASE("a centre or spread that is no aggregate is refused", "[steps][scale]") {
    CHECK(part_refusal("center", {.none = false, .item = text("middle"), .aggregate = {}}) ==
          "sq.scale got center='middle', which is not a center. Why: a center is an aggregate "
          "learned from the column (such as sq.agg.median), its name ('median'), or None. Fix: "
          "give one of those; sq.agg.distinct is a list, not a number.");
    CHECK(part_refusal("center", {.none = false, .item = number(0.0, "0"), .aggregate = {}}) ==
          "sq.scale got center=0, which is not a center. Why: a center is an aggregate learned "
          "from the column (such as sq.agg.median), its name ('median'), or None. Fix: give one "
          "of those; sq.agg.distinct is a list, not a number.");
    // distinct, by name or as itself, shown as the aggregate.
    const std::string distinct =
        "sq.scale got spread=sq.agg.distinct, which is not a spread. Why: a spread is an "
        "aggregate learned from the column (such as sq.agg.median), its name ('median'), or "
        "None. Fix: give one of those; sq.agg.distinct is a list, not a number.";
    CHECK(part_refusal("spread", {.none = false, .item = text("distinct"), .aggregate = {}}) ==
          distinct);
    CHECK(part_refusal("spread", {.none = false,
                                  .item = item(Given::Is::other, "sq.agg.distinct"),
                                  .aggregate = part("distinct").aggregate}) == distinct);
}

TEST_CASE("a feature range is two finite numbers, the low one first", "[steps][scale]") {
    const auto pair = [](Given::Item a, Given::Item b, std::string repr) {
        GivenRange given{
            .none = false, .item = item(Given::Is::sequence, std::move(repr)), .items = {}};
        given.items.push_back(std::move(a));
        given.items.push_back(std::move(b));
        return given;
    };
    CHECK(!sq::steps::check_range({.none = true, .item = {}, .items = {}}).has_value());
    CHECK(
        !sq::steps::check_range({.none = false, .item = text("default"), .items = {}}).has_value());
    CHECK(sq::steps::check_range(pair(number(2.0, "2"), number(6.0, "6"), "(2, 6)")) ==
          std::pair{2.0, 6.0});
    const auto message = [](std::string_view repr) {
        return "sq.scale got feature_range=" + std::string(repr) +
               ", which is not a range. Why: the scaled values are stretched onto (a, b), and a "
               "must be below b. Fix: give two numbers, such as feature_range=(0, 1).";
    };
    CHECK(range_refusal(pair(number(1.0, "1"), number(0.0, "0"), "(1, 0)")) == message("(1, 0)"));
    CHECK(range_refusal(pair(number(1.0, "1"), number(1.0, "1"), "(1, 1)")) == message("(1, 1)"));
    CHECK(range_refusal(pair(number(0.0, "0"),
                             number(std::numeric_limits<double>::infinity(), "inf"), "(0, inf)")) ==
          message("(0, inf)"));
    CHECK(range_refusal(pair(number(-std::numeric_limits<double>::infinity(), "-inf"),
                             number(0.0, "0"), "(-inf, 0)")) == message("(-inf, 0)"));
    CHECK(range_refusal(pair(item(Given::Is::boolean, "True"), number(2.0, "2"), "(True, 2)")) ==
          message("(True, 2)"));
    GivenRange three = pair(number(0.0, "0"), number(1.0, "1"), "(0, 1, 2)");
    three.items.push_back(number(2.0, "2"));
    CHECK(range_refusal(three) == message("(0, 1, 2)"));
    CHECK(range_refusal({.none = false, .item = item(Given::Is::other, "5"), .items = {}}) ==
          message("5"));
}

TEST_CASE("the scaler refuses distinct and a range that is none when made", "[steps][scale]") {
    try {
        const Scale distinct(std::nullopt, false, std::nullopt,
                             {.center = part("distinct"), .spread = {}, .feature_range = {}});
        FAIL("distinct was not refused");
    } catch (const sq::core::UserError &error) {
        CHECK(error.message().starts_with(
            "sq.scale got center=sq.agg.distinct, which is not a center."));
    }
    try {
        const Scale reversed(std::nullopt, false, std::nullopt,
                             {.center = {}, .spread = {}, .feature_range = std::pair{1.0, 0.0}});
        FAIL("the reversed range was not refused");
    } catch (const sq::core::UserError &error) {
        CHECK(error.message().starts_with(
            "sq.scale got feature_range=(1.0, 0.0), which is not a range."));
    }
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)

TEST_CASE("the scaler learns an exact median only when its centre or spread is one",
          "[steps][scale]") {
    CHECK_FALSE(Scale(std::nullopt, false, std::nullopt).learns_exact_median());
    CHECK(Scale(std::nullopt, false, std::nullopt,
                Parts{.center = part("median"), .spread = std::nullopt, .feature_range = {}})
              .learns_exact_median());
    CHECK(Scale(std::nullopt, false, std::nullopt,
                Parts{.center = std::nullopt, .spread = part("median"), .feature_range = {}})
              .learns_exact_median());
    // An IQR sorts the same way, but takes no approx.
    CHECK_FALSE(Scale(std::nullopt, false, std::nullopt,
                      Parts{.center = std::nullopt, .spread = part("iqr"), .feature_range = {}})
                    .learns_exact_median());
}

TEST_CASE("the scaler declares itself static", "[steps][scale]") {
    const Scale scale(std::nullopt, false, std::nullopt);
    CHECK(scale.declared() == sq::step::Kind::stable);
}

TEST_CASE("the scaler gives the planner its cols", "[steps][scale]") {
    const Scale every(std::nullopt, false, std::nullopt);
    CHECK_FALSE(every.cols().has_value());
    const Scale age(sq::select::Selector::cols({"age"}), false, std::nullopt);
    CHECK(age.cols() == sq::select::Selector::cols({"age"}));
}
