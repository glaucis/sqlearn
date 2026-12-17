/// @file
/// The standard scaler, `sq.scale.standard` (spec §4.6 of
/// docs/specs/native-engine-g3-steps.md): it learns each numeric column's
/// mean, its population standard deviation (1 where scikit-learn's test finds
/// the column constant) and whether it holds infinity, refuses an all-missing
/// column and infinity at learn, and applies `(x - center) / scale`.
#include "steps/scale.hpp"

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

using sq::compose::Input;
using sq::compose::Placed;
using sq::core::StepError;
using sq::step::Values;
using sq::steps::Scale;

/// Return what a scaler learned from a query.
Values learned_from(duckdb::Connection &con, std::string_view sql, const Scale &scale) {
    const Input input = sq::compose::input(con, sql);
    const std::vector<const sq::step::Step *> steps{&scale};
    const std::vector<Placed> chain = sq::compose::place(con, input, steps);
    return sq::compose::learn(con, input, chain).front();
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
    const std::vector<Placed> chain = sq::compose::place(con, input, steps);
    const std::vector<Values> all{values};
    const auto statement = sq::compose::apply_statement(input, chain, all);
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
    CHECK(value(values, "x", "infinite") == duckdb::Value::DOUBLE(0.0));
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

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
