/// @file
/// The standard deviation's and the variance's two compensated passes (ADR
/// 0078): a learned value holding `__sqlearn_std(x)` or `__sqlearn_var(x)`
/// anywhere is learned in two one-row stages beside its learn stage, the
/// compensated mean, then `favg((x - mean) ^ 2)`, exactly 0 when every value
/// is the same.
#include "compose/compose.hpp"

#include "core/error.hpp"
#include "expr/aggregates.hpp"
#include "expr/helpers.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/identifier.hpp"                     // IWYU pragma: keep
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <cmath>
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

/// The present values of a column, as `sq.agg` reads them.
sq::expr::Tree present(const Field &x) {
    return sq::expr::present(sq::expr::column(x.name));
}

/// `__sqlearn_std(present(x))`, as `sq.agg.std` builds it.
sq::expr::Tree std_of(const Field &x) {
    return unary(sq::expr::std_marker, present(x));
}

/// `__sqlearn_var(present(x))`, as `sq.agg.var` builds it.
sq::expr::Tree var_of(const Field &x) {
    return unary(sq::expr::var_marker, present(x));
}

/// `favg(present(x))`, as `sq.agg.mean` builds it.
sq::expr::Tree mean_of(const Field &x) {
    return unary("favg", present(x));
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

} // namespace

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each value is read off
// the rows its test writes.

TEST_CASE("the standard deviation is two compensated passes", "[compose][passes]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"std", std_of}, {"var", var_of}});

    const auto values =
        learn_one(con, "SELECT * FROM (VALUES (1.0), (2.0), (3.0), (4.0)) t(x)", step);
    CHECK(learned_value(values.front(), "x", "std") == duckdb::Value::DOUBLE(std::sqrt(1.25)));
    CHECK(learned_value(values.front(), "x", "var") == duckdb::Value::DOUBLE(1.25));

    // The compensated mean of 100,000 copies of 1/3 is not 1/3, so only the
    // min = max rule gives exactly 0.
    const auto same = learn_one(con, "SELECT CAST(1 AS DOUBLE) / 3 AS x FROM range(100000)", step);
    CHECK(learned_value(same.front(), "x", "std") == duckdb::Value::DOUBLE(0.0));
    CHECK(learned_value(same.front(), "x", "var") == duckdb::Value::DOUBLE(0.0));

    // Missing values are left out, as in every aggregate.
    const auto missing = learn_one(
        con, "SELECT * FROM (VALUES (1.0), (NULL), (2.0), ('NaN'::DOUBLE), (3.0), (4.0)) t(x)",
        step);
    CHECK(learned_value(missing.front(), "x", "var") == duckdb::Value::DOUBLE(1.25));
}

TEST_CASE("a variance and a standard deviation of one column share their passes",
          "[compose][passes]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input =
        sq::compose::input(con, "SELECT * FROM (VALUES (1.0, 10.0), (3.0, 30.0)) t(a, b)");
    const Spread step({{"var", var_of}, {"std", std_of}});
    const std::vector<const sq::step::Step *> steps{&step};
    const std::vector<Placed> chain = sq::compose::place(con, input, steps);
    const auto statement = sq::compose::learn_statement(con, input, chain);
    REQUIRE(statement);
    CHECK(stages_of(*statement) ==
          std::vector<std::string>{"source", "l01_spread_mean", "l01_spread_var", "l01_spread"});
    // One pair of passes for the step, one column a distinct argument: a's
    // and b's, not four.
    const auto &passes = statement->node->cte_map.map;
    for (const auto &[name, info] : passes) {
        if (name.GetIdentifierName() == "l01_spread_var" ||
            name.GetIdentifierName() == "l01_spread_mean") {
            CHECK(info->query_node->Cast<duckdb::SelectNode>().select_list.size() == 2);
        }
    }

    const auto values = sq::compose::learn(con, input, chain);
    CHECK(learned_value(values.front(), "a", "var") == duckdb::Value::DOUBLE(1.0));
    CHECK(learned_value(values.front(), "a", "std") == duckdb::Value::DOUBLE(1.0));
    CHECK(learned_value(values.front(), "b", "var") == duckdb::Value::DOUBLE(100.0));
    CHECK(learned_value(values.front(), "b", "std") == duckdb::Value::DOUBLE(10.0));
}

TEST_CASE("a standard deviation is found anywhere in a learned value", "[compose][passes]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // Beside an aggregate, and inside one, where it is read on every row.
    const Spread step(
        {{"ratio", [](const Field &x) { return binary("/", std_of(x), mean_of(x)); }},
         {"shifted",
          [](const Field &x) { return unary("favg", binary("-", present(x), var_of(x))); }},
         {"plain", mean_of}});
    const auto values =
        learn_one(con, "SELECT * FROM (VALUES (1.0), (2.0), (3.0), (4.0)) t(x)", step);
    CHECK(learned_value(values.front(), "x", "ratio") ==
          duckdb::Value::DOUBLE(std::sqrt(1.25) / 2.5));
    CHECK(learned_value(values.front(), "x", "shifted") == duckdb::Value::DOUBLE(1.25));
    CHECK(learned_value(values.front(), "x", "plain") == duckdb::Value::DOUBLE(2.5));
}

TEST_CASE("a marker sqlearn does not learn yet is refused, naming it", "[compose][passes]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    // The target's statistics wait for a step that learns from the target.
    for (const std::string_view marker : {sq::expr::target_stats_marker}) {
        const Spread step({{"q", [marker](const Field &x) {
                                return binary("+", unary(marker, present(x)), mean_of(x));
                            }}});
        const std::vector<const sq::step::Step *> steps{&step};
        const std::vector<Placed> chain = sq::compose::place(con, input, steps);
        try {
            (void)sq::compose::learn(con, input, chain);
            FAIL("learn did not refuse " << marker);
        } catch (const sq::core::UserError &error) {
            INFO(error.message());
            CHECK(error.message().find(marker) != std::string::npos);
        }
    }
}

TEST_CASE("an aggregate inside a standard deviation is refused until Part 2", "[compose][passes]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    // DuckDB's own catalogue says favg and the user's sum are aggregates.
    for (const std::string_view inner : {"favg", "sum"}) {
        const Spread step({{"nested", [inner](const Field &x) {
                                return unary(sq::expr::std_marker,
                                             binary("-", present(x), unary(inner, present(x))));
                            }}});
        const std::vector<const sq::step::Step *> steps{&step};
        const std::vector<Placed> chain = sq::compose::place(con, input, steps);
        try {
            (void)sq::compose::learn(con, input, chain);
            FAIL("learn did not refuse an aggregate inside " << inner);
        } catch (const sq::core::UserError &error) {
            INFO(error.message());
            CHECK(error.message().find("Part 2") == std::string::npos);
            CHECK(error.message().find("inside") != std::string::npos);
        }
    }
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
