/// @file
/// The mode (ADR 0078, the old `_mode_ctes`): every mode marker of a learn
/// stage, `__sqlearn_mode(present_value(x))`, is learned in one stage
/// `lNN_<name>_mode` by counting each present value (`GROUP BY`) and keeping
/// the most frequent, the smallest of a tie, as scikit-learn's
/// `most_frequent` does; the mode keeps its column's type.
#include "compose/compose.hpp"

#include "agg/agg.hpp"
#include "expr/aggregates.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/identifier.hpp"                     // IWYU pragma: keep
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <cstddef>
#include <functional>
// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::compose::Input;
using sq::compose::Placed;
using sq::step::Applied;
using sq::step::Field;
using sq::step::Learned;
using sq::step::Learns;
using sq::step::Schema;
using sq::step::Values;

/// What a stub learns for a column: each name and how to build its value
/// from the column.
using Builders = std::vector<std::pair<std::string, std::function<sq::expr::Tree(const Field &)>>>;

/// Return `sq.agg.<name>` over a column, as G1 builds it.
sq::expr::Tree agg_of(std::string_view name, const Field &x) {
    const sq::agg::Aggregate *found = sq::agg::lookup(name);
    REQUIRE(found != nullptr);
    return sq::expr::build(*found, sq::expr::column(x.name));
}

/// `sq.agg.mode(x)`.
sq::expr::Tree mode_of(const Field &x) {
    return agg_of("mode", x);
}

/// A call of one argument.
sq::expr::Tree unary(std::string_view function, sq::expr::Tree x) {
    std::vector<sq::expr::Tree> args;
    args.push_back(std::move(x));
    return sq::expr::call(function, std::move(args));
}

/// A call of two arguments.
sq::expr::Tree binary(std::string_view function, sq::expr::Tree left, sq::expr::Tree right) {
    std::vector<sq::expr::Tree> args;
    args.push_back(std::move(left));
    args.push_back(std::move(right));
    return sq::expr::call(function, std::move(args));
}

/// A step learning what it is given for every column, and applying the
/// column as it is.
class Spread final : public sq::step::Step {
public:
    explicit Spread(Builders builders) : builders_(std::move(builders)) {}

    [[nodiscard]] std::string name() const override { return "spread"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        std::vector<std::string> all;
        all.reserve(schema.size());
        for (const Field &field : schema) {
            all.push_back(field.name);
        }
        return all;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        for (const auto &[name, build] : builders_) {
            learns.push_back({.name = name, .aggregate = build(x)});
        }
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return true; }

private:
    Builders builders_;
};

/// Return the value a step learned for a column under a name.
duckdb::Value learned_value(const Values &values, std::string_view column, std::string_view name) {
    for (const auto &column_values : values) {
        if (column_values.column != column) {
            continue;
        }
        for (const auto &[learned, value] : column_values.values) {
            if (learned == name) {
                return value;
            }
        }
    }
    FAIL("nothing learned for " << column << " under " << name);
    return duckdb::Value();
}

/// Learn one step over a query.
std::vector<Values> learn_one(duckdb::Connection &con, std::string_view sql,
                              const sq::step::Step &step) {
    const Input input = sq::compose::input(con, sql);
    const std::vector<const sq::step::Step *> steps{&step};
    const std::vector<Placed> chain = sq::compose::place(con, input, steps);
    return sq::compose::learn(con, input, chain);
}

/// Return the names of a statement's stages, in order.
std::vector<std::string> stages_of(const duckdb::SelectStatement &statement) {
    std::vector<std::string> stages;
    for (const auto &[name, info] : statement.node->cte_map.map) {
        stages.push_back(name.GetIdentifierName());
    }
    return stages;
}

/// Return how many columns a statement's stage selects.
std::size_t columns_of(const duckdb::SelectStatement &statement, std::string_view stage) {
    for (const auto &[name, info] : statement.node->cte_map.map) {
        if (name.GetIdentifierName() == stage) {
            return info->query_node->Cast<duckdb::SelectNode>().select_list.size();
        }
    }
    FAIL("no stage " << stage);
    return 0;
}

/// Return the value of a one-value query.
duckdb::Value value_of(duckdb::Connection &con, const std::string &sql) {
    INFO(sql);
    const auto result = con.Query("SELECT " + sql);
    REQUIRE_FALSE(result->HasError());
    const auto chunk = result->Fetch();
    REQUIRE(chunk);
    return chunk->GetValue(0, 0);
}

} // namespace

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each value is read off
// the rows its test writes.

TEST_CASE("the mode is the most frequent value", "[compose][mode]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"mode", mode_of}});
    const auto values =
        learn_one(con, "SELECT * FROM (VALUES (3), (7), (1), (7), (3), (7)) t(x)", step);
    CHECK(learned_value(values.front(), "x", "mode") == duckdb::Value::INTEGER(7));
}

TEST_CASE("a tie goes to the smallest value", "[compose][mode]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"mode", mode_of}});
    // 'b' and 'a' twice each, 'a' the smaller by DuckDB's order of text.
    const auto text =
        learn_one(con, "SELECT * FROM (VALUES ('b'), ('a'), ('c'), ('b'), ('a')) t(x)", step);
    CHECK(learned_value(text.front(), "x", "mode") == duckdb::Value("a"));
    // 5 and -2 twice each: -2, the smaller, though 5 comes first.
    const auto numbers =
        learn_one(con, "SELECT * FROM (VALUES (5.5), (-2.0), (5.5), (9.0), (-2.0)) t(x)", step);
    CHECK(learned_value(numbers.front(), "x", "mode") ==
          value_of(con, "CAST(-2.0 AS DECIMAL(2,1))"));
}

TEST_CASE("an ENUM's tie goes to the value declared first", "[compose][mode]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query("CREATE TYPE mood AS ENUM ('sad', 'ok', 'glad')")->HasError());
    const Spread step({{"mode", mode_of}});
    // 'glad' and 'sad' twice each: 'sad', declared first, though 'glad'
    // comes first alphabetically.
    const auto values = learn_one(con,
                                  "SELECT CAST(x AS mood) AS feel FROM "
                                  "(VALUES ('glad'), ('sad'), ('ok'), ('glad'), ('sad')) t(x)",
                                  step);
    CHECK(learned_value(values.front(), "feel", "mode").ToString() == "sad");
}

TEST_CASE("the mode keeps its column's type", "[compose][mode]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query("CREATE TYPE mood AS ENUM ('sad', 'ok', 'glad')")->HasError());
    const Spread step({{"mode", mode_of}});
    const auto values =
        learn_one(con,
                  "SELECT CAST(i % 3 AS TINYINT) AS small, "
                  "DATE '2024-02-27' + CAST(i % 2 AS INTEGER) AS day, "
                  "CAST(i % 2 AS VARCHAR) AS label, "
                  "CAST(CASE WHEN i < 3 THEN 'glad' ELSE 'sad' END AS mood) AS feel "
                  "FROM range(5) r(i)",
                  step);
    // i = 0 to 4: i % 3 is 0, 1, 2, 0, 1 (0 and 1 tie, 0 the smaller);
    // i % 2 is 0, 1, 0, 1, 0 (0 three times); i < 3 three times.
    const duckdb::Value small = learned_value(values.front(), "small", "mode");
    CHECK(small.type() == duckdb::LogicalType::TINYINT);
    CHECK(small == duckdb::Value::TINYINT(0));
    const duckdb::Value day = learned_value(values.front(), "day", "mode");
    CHECK(day.type() == duckdb::LogicalType::DATE);
    CHECK(day == value_of(con, "DATE '2024-02-27'"));
    const duckdb::Value label = learned_value(values.front(), "label", "mode");
    CHECK(label.type() == duckdb::LogicalType::VARCHAR);
    CHECK(label == duckdb::Value("0"));
    const duckdb::Value feel = learned_value(values.front(), "feel", "mode");
    const duckdb::Value glad = value_of(con, "CAST('glad' AS mood)");
    CHECK(feel.type() == glad.type());
    CHECK(feel.ToString() == "glad");
}

TEST_CASE("NULL is no mode", "[compose][mode]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"mode", mode_of}});
    // NULL three times and NaN three times, each more often than 1.0, yet
    // neither is a value: the mode is 1.0. A column with no value has none.
    const auto values = learn_one(con,
                                  "SELECT * FROM (VALUES (NULL, NULL::INTEGER), (NULL, NULL), "
                                  "(NULL, NULL), ('NaN'::DOUBLE, NULL), ('NaN', NULL), "
                                  "('NaN', NULL), (1.0, NULL)) t(x, empty)",
                                  step);
    CHECK(learned_value(values.front(), "x", "mode") == duckdb::Value::DOUBLE(1.0));
    const duckdb::Value empty = learned_value(values.front(), "empty", "mode");
    CHECK(empty.IsNull());
    CHECK(empty.type() == duckdb::LogicalType::INTEGER);
}

TEST_CASE("several columns' modes in one step", "[compose][mode]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT i % 2 AS a, CAST(i % 3 AS VARCHAR) AS b, "
                                                "i % 4 = 0 AS c FROM range(7) r(i)");
    const Spread step({{"mode", mode_of}});
    const std::vector<const sq::step::Step *> steps{&step};
    const std::vector<Placed> chain = sq::compose::place(con, input, steps);
    const auto statement = sq::compose::learn_statement(con, input, chain);
    REQUIRE(statement);
    CHECK(stages_of(*statement) ==
          std::vector<std::string>{"source", "l01_spread_mode", "l01_spread"});

    const auto values = sq::compose::learn(con, input, chain);
    // i = 0 to 6: i % 2 is 0 four times; i % 3 is 0 three times; i % 4 = 0
    // twice (0, 4), so false.
    CHECK(learned_value(values.front(), "a", "mode") == duckdb::Value::BIGINT(0));
    CHECK(learned_value(values.front(), "b", "mode") == duckdb::Value("0"));
    CHECK(learned_value(values.front(), "c", "mode") == duckdb::Value::BOOLEAN(false));
}

TEST_CASE("a mode is found anywhere in a learned value", "[compose][mode]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // Beside an aggregate, and inside one, where it is read on every row; a
    // mode of one value learned twice shares its column.
    const Spread step(
        {{"sum", [](const Field &x) { return binary("+", mode_of(x), agg_of("mean", x)); }},
         {"off", [](const Field &x) {
              return unary("favg",
                           binary("-", sq::expr::present(sq::expr::column(x.name)), mode_of(x)));
          }}});
    const std::string_view data = "SELECT * FROM (VALUES (1.0), (2.0), (2.0), (7.0)) t(x)";
    const auto values = learn_one(con, data, step);
    CHECK(learned_value(values.front(), "x", "sum") == duckdb::Value::DOUBLE(2.0 + 3.0));
    CHECK(learned_value(values.front(), "x", "off") == duckdb::Value::DOUBLE(1.0));
    const Input input = sq::compose::input(con, data);
    const std::vector<const sq::step::Step *> steps{&step};
    const std::vector<Placed> chain = sq::compose::place(con, input, steps);
    const auto statement = sq::compose::learn_statement(con, input, chain);
    REQUIRE(statement);
    CHECK(columns_of(*statement, "l01_spread_mode") == 1);
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
