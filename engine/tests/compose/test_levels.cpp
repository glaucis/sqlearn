/// @file
/// Aggregates nested in levels (ADR 0078): an aggregate's level is 1 when its
/// argument holds none, else one more than the highest inside it; every
/// aggregate of a level shares that level's one-row stages (a stage of plain
/// aggregates, a sort, a count of modes, the two passes), each read by the
/// level above it. Each value is checked against numpy's, written out here,
/// and a property checks any nesting `sq.agg` builds against the same nesting
/// written in DuckDB's own aggregates.
#include "compose/compose.hpp"

#include "agg/agg.hpp"
#include "core/error.hpp"
#include "expr/aggregates.hpp"
#include "expr/functions.hpp"
#include "expr/helpers.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp"                     // IWYU pragma: keep
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
// duckdb::FunctionArgument, a window's argument: include-what-you-use counts
// it used, misc-include-cleaner does not.
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/expression/function_expression.hpp" // IWYU pragma: keep
#include "duckdb/parser/expression/window_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <format>
#include <functional>
// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory>  // IWYU pragma: keep
#include <ostream> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>
// The CTE map's lookup: include-what-you-use counts it used,
// misc-include-cleaner does not.
#include <unordered_map> // IWYU pragma: keep
#include <utility>
#include <vector>

namespace {

using sq::compose::Input;
using sq::step::Applied;
using sq::step::Field;
using sq::step::Learned;
using sq::step::Learns;
using sq::step::Schema;
using sq::step::Values;

/// What a stub learns for a column: each name and how to build its value
/// from the column.
using Builders = std::vector<std::pair<std::string, std::function<sq::expr::Tree(const Field &)>>>;

/// Return `sq.agg.<name>` over an expression, with params given, as G1
/// builds it.
sq::expr::Tree agg(std::string_view name, sq::expr::Tree x,
                   const std::vector<sq::agg::Given> &given = {}) {
    const sq::agg::Aggregate *found = sq::agg::lookup(name);
    REQUIRE(found != nullptr);
    return sq::expr::build(found->with(given), std::move(x));
}

/// Return the column a stub learns over.
sq::expr::Tree x_of(const Field &x) {
    return sq::expr::column(x.name);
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

    /// A user's step: its failure is its own.
    [[nodiscard]] bool built_in() const override { return false; }

private:
    Builders builders_;
};

/// A step learning `mean(x - median(x))` for every column that refuses a
/// missing value in its own words, as a scaler refuses an all-missing
/// column.
class RefuseMissing final : public sq::step::Step {
public:
    [[nodiscard]] std::string name() const override { return "centre"; }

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
        learns.push_back({.name = "centred",
                          .aggregate = agg("mean", binary("-", x_of(x), agg("median", x_of(x))))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    void after_learn(const Values &values) const override {
        for (const auto &column : values) {
            for (const auto &[name, value] : column.values) {
                if (value.IsNull()) {
                    throw sq::core::StepError(
                        std::format("centre cannot centre the column '{}'.", column.column),
                        "every value of it is missing.", "impute the column first.", "centre", 1);
                }
            }
        }
    }

    [[nodiscard]] bool learns() const override { return true; }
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
    sq::compose::Inspections memory;
    return sq::compose::learn_chain(con, input, steps, memory).values;
}

/// Return the names of the stages a step's learn statement holds, in order.
std::vector<std::string> stages_of(duckdb::Connection &con, std::string_view sql,
                                   const sq::step::Step &step) {
    const Input input = sq::compose::input(con, sql);
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;
    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    std::vector<std::string> stages;
    for (const auto &[name, info] : statement->node->cte_map.map) {
        stages.push_back(name.GetIdentifierName());
    }
    return stages;
}

/// Return whether a stage is among a statement's.
bool holds(const std::vector<std::string> &stages, std::string_view stage) {
    return std::ranges::find(stages, stage) != stages.end();
}

/// Learn one step whose learning is refused, and return the refusal's text.
std::string refusal(duckdb::Connection &con, std::string_view sql, const sq::step::Step &step) {
    try {
        (void)learn_one(con, sql, step);
    } catch (const sq::core::UserError &error) {
        return error.message();
    }
    FAIL("learn did not refuse");
    return {};
}

/// The data the tests below learn from: x = 1, 2, 3, 4, 10.
constexpr std::string_view five = "SELECT * FROM (VALUES (1.0), (2.0), (3.0), (4.0), (10.0)) t(x)";

/// x = 1, 2, 3, 4.
constexpr std::string_view four = "SELECT * FROM (VALUES (1.0), (2.0), (3.0), (4.0)) t(x)";

/// numpy's `np.var([1, 2, 3, 4])`.
constexpr double var_of_four = 1.25;

/// Return numpy's `np.std([1, 2, 3, 4])`.
double std_of_four() {
    return std::sqrt(var_of_four);
}

} // namespace

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each value is numpy's
// for the rows its test writes.

TEST_CASE("mean(abs(x - median(x))) learns in two levels", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"mad", [](const Field &x) {
                            return agg("mean",
                                       unary("abs", binary("-", x_of(x), agg("median", x_of(x)))));
                        }}});
    // np.mean(np.abs(x - np.median(x))) = mean([2, 1, 0, 1, 7]) = 2.2.
    const auto values = learn_one(con, five, step);
    CHECK(learned_value(values.front(), "x", "mad") == duckdb::Value::DOUBLE(2.2));
    // The median in level 1's sort; the mean, level 2, in the learn stage.
    const auto stages = stages_of(con, five, step);
    CHECK(holds(stages, "l01_spread_quantile"));
    CHECK_FALSE(std::ranges::any_of(
        stages, [](const std::string &stage) { return stage.starts_with("l01_spread_l2"); }));
}

TEST_CASE("iqr(x) / median(x) shares one sort", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"ratio", [](const Field &x) {
                            return binary("/", agg("iqr", x_of(x)), agg("median", x_of(x)));
                        }}});
    const std::string_view nine =
        "SELECT * FROM (VALUES (1.0), (2.0), (3.0), (4.0), (5.0), (6.0), (7.0), (8.0), (9.0)) "
        "t(x)";
    // np.subtract(*np.percentile(x, [75, 25])) / np.median(x) = (7 - 3) / 5.
    const auto values = learn_one(con, nine, step);
    CHECK(learned_value(values.front(), "x", "ratio") == duckdb::Value::DOUBLE(0.8));
    const auto stages = stages_of(con, nine, step);
    CHECK(std::ranges::count(stages, std::string("l01_spread_quantile")) == 1);
    CHECK(std::ranges::count_if(
              stages, [](const std::string &stage) { return stage.ends_with("_quantile"); }) == 1);
}

TEST_CASE("std(x - mean(x)) is learned as written", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"spread", [](const Field &x) {
                            return agg("std", binary("-", x_of(x), agg("mean", x_of(x))));
                        }}});
    // np.std(x - np.mean(x)) = np.std([-1.5, -0.5, 0.5, 1.5]).
    const auto values = learn_one(con, four, step);
    CHECK(learned_value(values.front(), "x", "spread") == duckdb::Value::DOUBLE(std_of_four()));
    // No algebra: the mean is learned in level 1's stage of plain
    // aggregates, the standard deviation of x minus it in level 2's passes.
    const auto stages = stages_of(con, four, step);
    CHECK(holds(stages, "l01_spread_plain"));
    CHECK(holds(stages, "l01_spread_l2_mean"));
    CHECK(holds(stages, "l01_spread_l2_var"));
    CHECK_FALSE(holds(stages, "l01_spread_var"));
}

TEST_CASE("a standard deviation inside a standard deviation", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"spread", [](const Field &x) {
                            return agg("std", binary("-", x_of(x), agg("std", x_of(x))));
                        }}});
    // np.std(x - np.std(x)) = np.std(x): a constant moved, not scaled.
    const auto values = learn_one(con, four, step);
    CHECK(learned_value(values.front(), "x", "spread") == duckdb::Value::DOUBLE(std_of_four()));
    const auto stages = stages_of(con, four, step);
    CHECK(holds(stages, "l01_spread_var"));
    CHECK(holds(stages, "l01_spread_l2_var"));
}

TEST_CASE("a quantile of an expression holding a standard deviation", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"shifted", [](const Field &x) {
                            return agg("median", binary("-", x_of(x), agg("std", x_of(x))));
                        }}});
    // np.median(x - np.std(x)): the middle two, 2 - s and 3 - s, averaged
    // as numpy interpolates them.
    const double low = 2.0 - std_of_four();
    const double high = 3.0 - std_of_four();
    const auto values = learn_one(con, four, step);
    CHECK(learned_value(values.front(), "x", "shifted") ==
          duckdb::Value::DOUBLE(low + ((high - low) * 0.5)));
    const auto stages = stages_of(con, four, step);
    CHECK(holds(stages, "l01_spread_var"));
    CHECK(holds(stages, "l01_spread_l2_quantile"));
}

TEST_CASE("a mode of an expression holding an aggregate learns", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"mode", [](const Field &x) {
                            return agg("mode", binary("-", x_of(x), agg("min", x_of(x))));
                        }}});
    // x - min(x) = 0, 1, 1, 3: its mode is 1.
    const std::string_view data =
        "SELECT CAST(x AS DOUBLE) AS x FROM (VALUES (2.0), (3.0), (3.0), (5.0)) t(x)";
    const auto values = learn_one(con, data, step);
    CHECK(learned_value(values.front(), "x", "mode") == duckdb::Value::DOUBLE(1.0));
    CHECK(holds(stages_of(con, data, step), "l01_spread_l2_mode"));
}

TEST_CASE("a quantile of an expression holding an aggregate learns", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // A user's own DuckDB aggregate, sum, learned as written, inside one of
    // sq.agg's.
    const Spread step({{"centred", [](const Field &x) {
                            return agg("median", binary("-", x_of(x), unary("sum", x_of(x))));
                        }}});
    // np.median(x - 20) for x = 1, 2, 3, 4, 10: 3 - 20.
    const auto values = learn_one(con, five, step);
    CHECK(learned_value(values.front(), "x", "centred") == duckdb::Value::DOUBLE(-17.0));
}

TEST_CASE("a plain aggregate inside a plain aggregate learns", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"centred", [](const Field &x) {
                            return unary("sum", binary("-", x_of(x), agg("mean", x_of(x))));
                        }}});
    // np.sum(x - np.mean(x)) for x = 1, 2, 3, 4: 0.
    const auto values = learn_one(con, four, step);
    CHECK(learned_value(values.front(), "x", "centred") == duckdb::Value::DOUBLE(0.0));
}

TEST_CASE("a window over an aggregate learns in the learn stage", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"windowed", [](const Field &x) {
                            (void)x;
                            return sq::expr::parse("sum(avg(x)) OVER ()");
                        }}});
    // The aggregate's one row, avg = 4 for x = 1, 2, 3, 4, 10, summed over
    // a window of that one row.
    const auto values = learn_one(con, five, step);
    CHECK(learned_value(values.front(), "x", "windowed").GetValue<double>() == 4.0);
    CHECK_FALSE(holds(stages_of(con, five, step), "l01_spread_plain"));
}

TEST_CASE("a marker inside a window learns", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"windowed", [](const Field &x) {
                            sq::expr::Tree window = sq::expr::parse("sum(0) OVER ()");
                            window->Cast<duckdb::WindowExpression>()
                                .GetArgumentsMutable()
                                .front()
                                .GetExpressionMutable() = agg("median", x_of(x));
                            return window;
                        }}});
    // np.median([1, 2, 3, 4, 10]) = 3, summed over a window of one row.
    const auto values = learn_one(con, five, step);
    CHECK(learned_value(values.front(), "x", "windowed").GetValue<double>() == 3.0);
}

TEST_CASE("a missing inner value is NULL to the outer aggregate", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step(
        {{"mean",
          [](const Field &x) { return agg("mean", binary("-", x_of(x), agg("median", x_of(x)))); }},
         {"each",
          [](const Field &x) {
              // Fed per row: three rows, each inner value NULL, so -1 each.
              std::vector<sq::expr::Tree> args;
              args.push_back(agg("median", x_of(x)));
              args.push_back(sq::expr::constant(duckdb::Value::DOUBLE(-1.0)));
              return unary("sum", sq::expr::coalesce(std::move(args)));
          }},
         {"count", [](const Field &x) {
              return unary("count", binary("-", x_of(x), agg("median", x_of(x))));
          }}});
    const auto values = learn_one(
        con, "SELECT * FROM (VALUES (CAST(NULL AS DOUBLE)), (CAST('NaN' AS DOUBLE)), (NULL)) t(x)",
        step);
    // Every value missing: the median is NULL, and each aggregate does with
    // it what its SQL does.
    CHECK(learned_value(values.front(), "x", "mean").IsNull());
    CHECK(learned_value(values.front(), "x", "each") == duckdb::Value::DOUBLE(-3.0));
    CHECK(learned_value(values.front(), "x", "count") == duckdb::Value::BIGINT(0));
}

TEST_CASE("a standard deviation and a quantile learn in one stage", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"std", [](const Field &x) { return agg("std", x_of(x)); }},
                       {"var", [](const Field &x) { return agg("var", x_of(x)); }},
                       {"median", [](const Field &x) { return agg("median", x_of(x)); }}});
    const auto values = learn_one(con, four, step);
    CHECK(learned_value(values.front(), "x", "std") == duckdb::Value::DOUBLE(std_of_four()));
    CHECK(learned_value(values.front(), "x", "var") == duckdb::Value::DOUBLE(var_of_four));
    CHECK(learned_value(values.front(), "x", "median") == duckdb::Value::DOUBLE(2.5));
}

TEST_CASE("an aggregate inside the target-statistics marker is refused", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"stats", [](const Field &x) {
                            return sq::expr::target_stats(
                                binary("-", x_of(x), agg("mean", x_of(x))), x_of(x),
                                sq::expr::constant(duckdb::Value::INTEGER(0)));
                        }}});
    const std::string message = refusal(con, four, step);
    INFO(message);
    CHECK(message.find("an aggregate inside __sqlearn_target_stats") != std::string::npos);
    CHECK(message.find("Fix: learn the inner aggregate in an earlier step.") != std::string::npos);
}

TEST_CASE("the target-statistics marker is refused until a step learns from the target",
          "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"stats", [](const Field &x) {
                            return sq::expr::target_stats(
                                x_of(x), x_of(x), sq::expr::constant(duckdb::Value::INTEGER(0)));
                        }}});
    const std::string message = refusal(con, four, step);
    INFO(message);
    CHECK(message.find("learns __sqlearn_target_stats, which sqlearn does not learn yet.") !=
          std::string::npos);
}

TEST_CASE("a marker not as sq.agg builds it is refused, with the builder to use",
          "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    struct Case {
        std::string_view sql;
        std::string_view fix;
    };
    const std::array cases{
        Case{.sql = "__sqlearn_quantile(x, 0.5, 'nearest')",
             .fix = "Fix: build it with sq.agg.quantile, sq.agg.median or sq.agg.iqr."},
        Case{.sql = "__sqlearn_quantile(x, 0.5)",
             .fix = "Fix: build it with sq.agg.quantile, sq.agg.median or sq.agg.iqr."},
        Case{.sql = "__sqlearn_quantile(x ORDER BY x, 0.5, 'linear')",
             .fix = "Fix: build it with sq.agg.quantile, sq.agg.median or sq.agg.iqr."},
        Case{.sql = "__sqlearn_quantile(x, avg(x), 'linear')",
             .fix = "Fix: build it with sq.agg.quantile, sq.agg.median or sq.agg.iqr."},
        Case{.sql = "__sqlearn_mode(x, x)", .fix = "Fix: build it with sq.agg.mode."},
        Case{.sql = "__sqlearn_mode(DISTINCT x)", .fix = "Fix: build it with sq.agg.mode."},
        Case{.sql = "__sqlearn_mode(x) FILTER (WHERE x > 1)",
             .fix = "Fix: build it with sq.agg.mode."},
        Case{.sql = "__sqlearn_std(x ORDER BY x)",
             .fix = "Fix: build it with sq.agg.std or sq.agg.var."},
        Case{.sql = "__sqlearn_var(x, x)", .fix = "Fix: build it with sq.agg.std or sq.agg.var."},
    };
    for (const Case &one : cases) {
        const Spread step({{"bad", [&one](const Field &x) {
                                (void)x;
                                return sq::expr::parse(one.sql);
                            }}});
        const std::string message = refusal(con, four, step);
        INFO(one.sql << ": " << message);
        CHECK(message.find(one.fix) != std::string::npos);
    }
}

TEST_CASE("a missing inner value reaches a refusing step's message", "[compose][levels]") {
    // The inner median is NULL, so the outer mean is: the step itself
    // refuses it in after_learn, in its own words, not DuckDB's.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const RefuseMissing step;
    CHECK(
        refusal(con, "SELECT * FROM (VALUES (CAST(NULL AS DOUBLE)), ('NaN'::DOUBLE)) t(x)", step) ==
        "centre cannot centre the column 'x'. Why: every value of it is missing. Fix: impute "
        "the column first.");
}

TEST_CASE("a quantile with DISTINCT is refused", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"bad", [](const Field &x) {
                            (void)x;
                            return sq::expr::parse("__sqlearn_quantile(DISTINCT x, 0.5, 'linear')");
                        }}});
    CHECK(refusal(con, four, step) ==
          "spread (step 1) learns __sqlearn_quantile of 3 arguments. Why: __sqlearn_quantile "
          "takes a value a row, q and the method as sq.agg builds it, and nothing else. Fix: "
          "build it with sq.agg.quantile, sq.agg.median or sq.agg.iqr.");
}

TEST_CASE("a quantile with a FILTER is refused", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"bad", [](const Field &x) {
                            (void)x;
                            return sq::expr::parse(
                                "__sqlearn_quantile(x, 0.5, 'linear') FILTER (WHERE x > 1)");
                        }}});
    CHECK(refusal(con, four, step) ==
          "spread (step 1) learns __sqlearn_quantile of 3 arguments. Why: __sqlearn_quantile "
          "takes a value a row, q and the method as sq.agg builds it, and nothing else. Fix: "
          "build it with sq.agg.quantile, sq.agg.median or sq.agg.iqr.");
}

TEST_CASE("a mode with an ORDER BY is refused", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"bad", [](const Field &x) {
                            (void)x;
                            return sq::expr::parse("__sqlearn_mode(x ORDER BY x)");
                        }}});
    CHECK(refusal(con, four, step) ==
          "spread (step 1) learns __sqlearn_mode of 1 arguments. Why: __sqlearn_mode takes one "
          "value a row as sq.agg builds it, and nothing else. Fix: build it with sq.agg.mode.");
}

TEST_CASE("a mode with two arguments is refused", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"bad", [](const Field &x) {
                            (void)x;
                            return sq::expr::parse("__sqlearn_mode(x, x)");
                        }}});
    CHECK(refusal(con, four, step) ==
          "spread (step 1) learns __sqlearn_mode of 2 arguments. Why: __sqlearn_mode takes one "
          "value a row as sq.agg builds it, and nothing else. Fix: build it with sq.agg.mode.");
}

TEST_CASE("a marker not as sq.agg builds it inside a mode is refused", "[compose][levels]") {
    // The walk refuses the inner marker before the mode around it is placed.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"bad", [](const Field &x) {
                            (void)x;
                            return sq::expr::parse("__sqlearn_mode(__sqlearn_std(x, x))");
                        }}});
    CHECK(refusal(con, four, step) ==
          "spread (step 1) learns __sqlearn_std of 2 arguments. Why: __sqlearn_std takes one "
          "value a row as sq.agg builds it, and nothing else. Fix: build it with sq.agg.std or "
          "sq.agg.var.");
}

TEST_CASE("a function in no catalogue is left to DuckDB's binder", "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    for (const std::string_view sql :
         {"nowhere.main.f(x) + avg(x)", "nowhere.f(x) + avg(x)", "favg(nowhere.f(x))"}) {
        const Spread step({{"odd", [sql](const Field &x) {
                                (void)x;
                                return sq::expr::parse(sql);
                            }}});
        INFO(sql);
        // Not an aggregate to the walk, and refused by DuckDB when the
        // statement binds, naming the function; the diagnosis names the
        // step that wrote it.
        const std::string message = refusal(con, four, step);
        INFO(message);
        CHECK(message.starts_with(
            "spread (step 1) builds SQL that DuckDB refuses. Why: DuckDB says: Catalog Error: "));
    }
}

TEST_CASE("an interrupt during the aggregate lookup is not read as 'not an aggregate'",
          "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"spread", [](const Field &x) {
                            return agg("std", binary("-", x_of(x), agg("mean", x_of(x))));
                        }}});
    const Input input = sq::compose::input(con, four);
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;
    // An interrupt pending when the lookup runs (a Ctrl-C from another
    // thread) is the user's: it reaches the caller, never read as an answer.
    con.Interrupt();
    CHECK_THROWS_AS(sq::compose::learn_chain(con, input, steps, memory).values,
                    duckdb::InterruptException);
    // Asked again, the same steps learn.
    const auto values = sq::compose::learn_chain(con, input, steps, memory).values;
    CHECK(learned_value(values.front(), "x", "spread") == duckdb::Value::DOUBLE(std_of_four()));
}

TEST_CASE("a marker qualified by a catalogue or a schema is left to DuckDB's binder",
          "[compose][levels]") {
    // A marker is an unqualified call of a marker's name: one qualified by
    // a catalogue alone or a schema alone is a user's own call, refused by
    // DuckDB when the statement binds, never learned as a mode.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    struct Case {
        std::string_view name;
        std::string_view catalog;
        std::string_view schema;
    };
    for (const Case &one : {Case{.name = "a catalogue alone", .catalog = "memory", .schema = ""},
                            Case{.name = "a schema alone", .catalog = "", .schema = "main"}}) {
        const Spread step({{"odd", [&one](const Field &x) {
                                sq::expr::Tree mode = agg("mode", x_of(x));
                                mode->Cast<duckdb::FunctionExpression>().SetQualifiedName(
                                    duckdb::Identifier(std::string(one.catalog)),
                                    duckdb::Identifier(std::string(one.schema)),
                                    duckdb::Identifier(std::string(sq::expr::mode_marker)));
                                return mode;
                            }}});
        INFO(one.name);
        const std::string message = refusal(con, four, step);
        INFO(message);
        CHECK(message.starts_with(
            "spread (step 1) builds SQL that DuckDB refuses. Why: DuckDB says: Catalog Error: "));
    }
}

TEST_CASE("a reference to a level's stage sqlearn has not built is left to DuckDB's binder",
          "[compose][levels]") {
    // Only the levels a value needs are made, so a column qualified by the
    // name of a level not made (level 2, where the values reach level 1) is
    // a user's own column: DuckDB refuses it as a table it cannot find in the
    // query, never as a stage sqlearn joined and did not build.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"odd", [](const Field &x) {
                            (void)x;
                            return sq::expr::parse("max(x - favg(x + l01_spread_l2_plain.p0))");
                        }}});
    const std::string message = refusal(con, four, step);
    INFO(message);
    CHECK(message.starts_with(
        "spread (step 1) builds SQL that DuckDB refuses. Why: DuckDB says: Binder Error: "));
}

TEST_CASE("a marker inside the target-statistics marker or a quantile's q is an aggregate there",
          "[compose][levels]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread stats({{"stats", [](const Field &x) {
                             return sq::expr::target_stats(
                                 binary("-", x_of(x), agg("median", x_of(x))), x_of(x),
                                 sq::expr::constant(duckdb::Value::INTEGER(0)));
                         }}});
    const std::string inside = refusal(con, four, stats);
    INFO(inside);
    CHECK(inside.starts_with("spread (step 1) learns an aggregate inside __sqlearn_target_stats."));

    const Spread quantile({{"odd", [](const Field &x) {
                                std::vector<sq::expr::Tree> args;
                                args.push_back(x_of(x));
                                args.push_back(agg("median", x_of(x)));
                                args.push_back(sq::expr::constant(duckdb::Value("linear")));
                                return sq::expr::call(sq::expr::quantile_marker, std::move(args));
                            }}});
    const std::string q = refusal(con, four, quantile);
    INFO(q);
    CHECK(q.starts_with("spread (step 1) learns a quantile whose q or method holds an aggregate"));
}

TEST_CASE("an inner aggregate repeated in a level is learned once", "[compose][levels]") {
    // One column of the level's plain stage a distinct aggregate: mean(x)
    // inside two learned values is one column.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step(
        {{"sum",
          [](const Field &x) { return unary("sum", binary("-", x_of(x), agg("mean", x_of(x)))); }},
         {"max", [](const Field &x) {
              return unary("max", binary("-", x_of(x), agg("mean", x_of(x))));
          }}});
    const Input input = sq::compose::input(con, four);
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;
    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    const auto &map = statement->node->cte_map.map;
    const auto plain = map.find(duckdb::Identifier("l01_spread_plain"));
    REQUIRE(plain != map.end());
    CHECK(plain->second->query_node->Cast<duckdb::SelectNode>().select_list.size() == 1);
    // np.sum(x - 2.5) = 0 and np.max(x - 2.5) = 1.5 for x = 1, 2, 3, 4.
    const auto values = sq::compose::learn_chain(con, input, steps, memory).values;
    CHECK(learned_value(values.front(), "x", "sum") == duckdb::Value::DOUBLE(0.0));
    CHECK(learned_value(values.front(), "x", "max") == duckdb::Value::DOUBLE(1.5));
}

TEST_CASE("every inner aggregate of a level is read back from its first pass",
          "[compose][levels]") {
    // std(x) gives level 1 its passes; mean(x) and max(x) inside sum are
    // its plain aggregates, computed with the first pass and read back.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"std", [](const Field &x) { return agg("std", x_of(x)); }},
                       {"sum", [](const Field &x) {
                            return unary("sum",
                                         binary("+", binary("-", x_of(x), agg("mean", x_of(x))),
                                                agg("max", x_of(x))));
                        }}});
    // np.std([1, 2, 3, 4]); np.sum(x - 2.5 + 4) = 10 - 10 + 16.
    const auto values = learn_one(con, four, step);
    CHECK(learned_value(values.front(), "x", "std") == duckdb::Value::DOUBLE(std_of_four()));
    CHECK(learned_value(values.front(), "x", "sum") == duckdb::Value::DOUBLE(16.0));
}

namespace {

/// One aggregate sq.agg builds, its DuckDB twin, and the q it takes.
struct Kind {
    std::string_view agg;
    std::string_view duckdb;
    bool quantile;
};

/// The aggregates the property nests.
constexpr std::array<Kind, 7> kinds{
    Kind{.agg = "mean", .duckdb = "avg", .quantile = false},
    Kind{.agg = "median", .duckdb = "median", .quantile = false},
    Kind{.agg = "std", .duckdb = "stddev_pop", .quantile = false},
    Kind{.agg = "var", .duckdb = "var_pop", .quantile = false},
    Kind{.agg = "min", .duckdb = "min", .quantile = false},
    Kind{.agg = "max", .duckdb = "max", .quantile = false},
    Kind{.agg = "quantile", .duckdb = "quantile_cont", .quantile = true},
};

/// The quantiles the property asks.
constexpr std::array<double, 5> qs{0.1, 0.25, 0.5, 0.75, 0.9};

/// The deepest nesting the property builds.
constexpr int deepest = 4;

/// One instruction of a generated nesting, read by a stack machine: push the
/// column (0), subtract or add the top two (2, 3), take the top's absolute
/// value (4), or wrap the top in an aggregate (1, 5, 6, 7: half the
/// instructions, so deep nestings are common).
struct Instruction {
    int op;
    int kind;
    int q;
};

/// A piece of a nesting as built: sqlearn's tree, the same in DuckDB's own
/// aggregates (each a scalar subquery over the table), its depth of nested
/// aggregates, and whether it reads the column outside any aggregate.
struct Piece {
    sq::expr::Tree tree;
    std::string sql;
    int depth;
    bool row;
};

/// Return a piece wrapped in an aggregate.
Piece wrap(Piece inner, const Kind &kind, double q) {
    std::vector<sq::agg::Given> given;
    std::string sql = std::format("(SELECT {}({}) FROM t)", kind.duckdb, inner.sql);
    if (kind.quantile) {
        given.push_back(sq::agg::given("q", q));
        given.push_back(sq::agg::given("method", std::string("linear")));
        sql = std::format("(SELECT {}({}, {}) FROM t)", kind.duckdb, inner.sql, q);
    }
    return {.tree = agg(kind.agg, std::move(inner.tree), given),
            .sql = std::move(sql),
            .depth = inner.depth + 1,
            .row = false};
}

/// Return two pieces joined by an operator.
Piece join(std::string_view op, Piece left, Piece right) {
    return {.tree = binary(op, std::move(left.tree), std::move(right.tree)),
            .sql = std::format("({} {} {})", left.sql, op, right.sql),
            .depth = std::max(left.depth, right.depth),
            .row = left.row || right.row};
}

/// Return the column, as a piece.
Piece column_piece() {
    return {.tree = sq::expr::column("x"), .sql = "x", .depth = 0, .row = true};
}

/// Run one instruction on the stack of pieces.
void run(std::vector<Piece> &stack, const Instruction &step) {
    switch (step.op) {
    case 0:
        stack.push_back(column_piece());
        return;
    case 2:
    case 3:
        if (stack.size() >= 2) {
            Piece right = std::move(stack.back());
            stack.pop_back();
            stack.back() =
                join(step.op == 2 ? "-" : "+", std::move(stack.back()), std::move(right));
        }
        return;
    case 4:
        stack.back() = {.tree = unary("abs", std::move(stack.back().tree)),
                        .sql = std::format("abs({})", stack.back().sql),
                        .depth = stack.back().depth,
                        .row = stack.back().row};
        return;
    default:
        if (stack.back().depth < deepest - 1) {
            stack.back() =
                wrap(std::move(stack.back()), kinds.at(static_cast<std::size_t>(step.kind)),
                     qs.at(static_cast<std::size_t>(step.q)));
        }
        return;
    }
}

/// Return the nesting a program builds: never deeper than `deepest`, its
/// column read only inside an aggregate.
Piece nesting(const std::vector<Instruction> &program) {
    std::vector<Piece> stack;
    stack.push_back(column_piece());
    for (const Instruction &step : program) {
        run(stack, step);
    }
    while (stack.size() > 1) {
        Piece right = std::move(stack.back());
        stack.pop_back();
        stack.back() = join("+", std::move(stack.back()), std::move(right));
    }
    Piece top = std::move(stack.back());
    if (top.row) {
        const Instruction last = program.empty() ? Instruction{} : program.back();
        top = wrap(std::move(top), kinds.at(static_cast<std::size_t>(last.kind)),
                   qs.at(static_cast<std::size_t>(last.q)));
    }
    return top;
}

/// A step learning one value, given whole, of every column.
class Nested final : public sq::step::Step {
public:
    explicit Nested(const sq::expr::Tree &value) : value_(value->Copy()) {}

    [[nodiscard]] std::string name() const override { return "nested"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        return {schema.front().name};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        (void)x;
        Learns learns;
        learns.push_back({.name = "v", .aggregate = value_->Copy()});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return true; }

private:
    sq::expr::Tree value_;
};

} // namespace

TEST_CASE("any nesting sq.agg builds learns the value DuckDB's own aggregates give",
          "[compose][levels][slow]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    rc::prop("any nesting sq.agg builds learns the value DuckDB's own aggregates give", [&con] {
        // A small column of whole numbers, some missing (-6 stands for NULL),
        // and a program of up to 12 instructions.
        const auto rows_count = *rc::gen::inRange<std::size_t>(1, 7);
        const auto column =
            *rc::gen::container<std::vector<int>>(rows_count, rc::gen::inRange(-6, 7));
        // The program's length and choices at full size, so every aggregate
        // and depth is as likely in the first cases as in the last.
        const auto choice = [](int count) {
            return rc::gen::resize(rc::kNominalSize, rc::gen::inRange(0, count));
        };
        const auto length = static_cast<std::size_t>(*choice(13));
        const auto program = *rc::gen::container<std::vector<Instruction>>(
            length, rc::gen::build<Instruction>(rc::gen::set(&Instruction::op, choice(8)),
                                                rc::gen::set(&Instruction::kind, choice(7)),
                                                rc::gen::set(&Instruction::q, choice(5))));
        std::string rows;
        for (const int value : column) {
            rows += std::format("{}({})", rows.empty() ? "" : ", ",
                                value == -6 ? std::string("NULL") : std::format("{}.0", value));
        }
        const auto made = con.Query(std::format(
            "CREATE OR REPLACE TABLE t AS SELECT CAST(x AS DOUBLE) AS x FROM (VALUES {}) v(x)",
            rows));
        RC_ASSERT_FALSE(made->HasError());
        const Piece value = nesting(program);
        RC_TAG(value.depth);
        RC_LOG() << value.sql << " over " << rows << "\n";

        const Nested step(value.tree);
        const auto learned = learn_one(con, "SELECT x FROM t", step);
        const duckdb::Value got = learned.front().front().values.front().second;
        const auto oracle = con.Query("SELECT CAST(" + value.sql + " AS DOUBLE)");
        RC_ASSERT_FALSE(oracle->HasError());
        const auto chunk = oracle->Fetch();
        RC_ASSERT(chunk != nullptr);
        const duckdb::Value want = chunk->GetValue(0, 0);
        RC_LOG() << "sqlearn " << got.ToString() << ", DuckDB " << want.ToString() << "\n";
        RC_ASSERT(got.IsNull() == want.IsNull());
        if (!want.IsNull()) {
            const double a = got.GetValue<double>();
            const double b = want.GetValue<double>();
            RC_ASSERT(std::abs(a - b) <= 1e-9 * std::max({1.0, std::abs(a), std::abs(b)}));
        }
    });
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
