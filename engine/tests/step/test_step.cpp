/// @file
/// The step contract: a learned value as `to_apply` sees it, a reference to
/// its slot while a chain learns and a constant once known, and the guard
/// that refuses a step defining sqlearn's own `learn` or `apply`.
#include "step/step.hpp"

#include "core/error.hpp"
#include "expr/tree.hpp"

#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cstdint>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::core::StepError;
using sq::step::ColumnValues;
using sq::step::Learned;
using sq::step::refuse_reserved;

/// A mean, as a step learns one.
constexpr double mean = 41.2;

/// A DECIMAL(5, 2), 41.20: its unscaled value, width and scale.
constexpr std::int64_t unscaled = 4120;
constexpr std::uint8_t width = 5;
constexpr std::uint8_t scale = 2;

/// Return the value DuckDB gives an expression's SQL text when it runs it.
/// @param sql The expression.
/// @return The one value of `SELECT <sql>`, with the type DuckDB gives it.
duckdb::Value value_of(const std::string &sql) {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection connection(db);
    const auto result = connection.Query("SELECT " + sql);
    REQUIRE(result->HasError() == false);
    const auto chunk = result->Fetch();
    REQUIRE(chunk);
    return chunk->GetValue(0, 0);
}

} // namespace

TEST_CASE("a learned value is a reference to its slot while a chain learns", "[step]") {
    const std::array<std::pair<std::string, std::string>, 2> slots{{
        {"center", "v0"},
        {"scale", "v1"},
    }};
    const auto learned = Learned::references("l01_scale", slots);
    CHECK(sq::expr::to_sql(learned["center"]) == "l01_scale.v0");
    CHECK(sq::expr::to_sql(learned["scale"]) == "l01_scale.v1");
    CHECK(learned.value("center") == nullptr);
    CHECK(learned.names() == std::vector<std::string>{"center", "scale"});
}

TEST_CASE("a learned value is a constant once known", "[step]") {
    ColumnValues values{.column = "age", .values = {}};
    values.values.emplace_back("mean", duckdb::Value::DOUBLE(mean));
    values.values.emplace_back("rounded", duckdb::Value::DECIMAL(unscaled, width, scale));
    values.values.emplace_back(
        "cities", duckdb::Value::LIST(duckdb::LogicalType::VARCHAR,
                                      {duckdb::Value("Oslo"), duckdb::Value("Bergen")}));
    const auto learned = Learned::constants(values);

    const std::string mean_sql = sq::expr::to_sql(learned["mean"]);
    const duckdb::Value mean_read = value_of(mean_sql);
    CHECK(mean_read.type() == duckdb::LogicalType::DOUBLE);
    CHECK(mean_read == duckdb::Value::DOUBLE(mean));

    const std::string rounded = sq::expr::to_sql(learned["rounded"]);
    const duckdb::Value rounded_read = value_of(rounded);
    CHECK(rounded_read.type() == duckdb::LogicalType::DECIMAL(width, scale));
    CHECK(rounded_read == duckdb::Value::DECIMAL(unscaled, width, scale));

    const duckdb::Value *cities = learned.value("cities");
    REQUIRE(cities != nullptr);
    CHECK(cities->type() == duckdb::LogicalType::LIST(duckdb::LogicalType::VARCHAR));
    CHECK(*cities == values.values.at(2).second);
    REQUIRE(learned.value("mean") != nullptr);
    CHECK(*learned.value("mean") == duckdb::Value::DOUBLE(mean));
    CHECK(learned.names() == std::vector<std::string>{"mean", "rounded", "cities"});
}

TEST_CASE("a name nothing learned is refused", "[step]") {
    const std::array<std::pair<std::string, std::string>, 1> slots{{{"center", "v0"}}};
    const auto learned = Learned::references("l01_scale", slots);
    try {
        (void)learned["scale"];
        FAIL("learned[\"scale\"] did not throw");
    } catch (const StepError &error) {
        CHECK(std::string(error.what()) == "nothing named 'scale' was learned.");
        CHECK(error.why() == "the names learned are: center.");
        CHECK(error.fix() == "read a name to_learn returns, or learn scale in to_learn.");
    }
    CHECK(learned.value("scale") == nullptr);
}

TEST_CASE("a step defining learn is refused when its class is made", "[step]") {
    const std::array<std::string, 3> defined{"to_learn", "learn", "apply"};
    try {
        refuse_reserved("Clip", defined);
        FAIL("refuse_reserved did not throw");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "Clip defines learn, which reads data and is sqlearn's own. Why: inside a step, "
              "what to learn is to_learn, and how to apply it is to_apply. Fix: rename learn to "
              "to_learn.");
        CHECK(error.fix() == "rename learn to to_learn.");
        CHECK(error.step() == "Clip");
    }
}

TEST_CASE("a step defining apply is refused too", "[step]") {
    const std::array<std::string, 2> defined{"to_learn", "apply"};
    try {
        refuse_reserved("Clip", defined);
        FAIL("refuse_reserved did not throw");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "Clip defines apply, which reads data and is sqlearn's own. Why: inside a step, "
              "what to learn is to_learn, and how to apply it is to_apply. Fix: rename apply to "
              "to_apply.");
    }
    const std::array<std::string, 2> allowed{"to_learn", "to_apply"};
    CHECK_NOTHROW(refuse_reserved("Clip", allowed));
}
