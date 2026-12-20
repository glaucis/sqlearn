/// @file
/// The standard deviation's and the variance's two compensated passes (ADR
/// 0078): a learned value holding `__sqlearn_std(x)` or `__sqlearn_var(x)`
/// anywhere is learned in two one-row stages beside its learn stage, the
/// compensated mean, then `favg((x - mean) ^ 2)`, exactly 0 when every value
/// is the same.
#include "compose/compose.hpp"

#include "agg/agg.hpp"

#include "core/error.hpp"
#include "expr/aggregates.hpp"
#include "expr/helpers.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"                     // IWYU pragma: keep
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/profiler/profiler_print_format.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/statement/explain_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <cmath>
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
    sq::compose::Inspections memory;
    return sq::compose::learn_chain(con, input, steps, memory).values;
}

/// Return the names of a statement's stages, in order.
std::vector<std::string> stages_of(const duckdb::SelectStatement &statement) {
    std::vector<std::string> stages;
    for (const auto &[name, info] : statement.node->cte_map.map) {
        stages.push_back(name.GetIdentifierName());
    }
    return stages;
}

/// Return `sq.agg.<name>` over the present values of a column, as G1 builds
/// it.
std::function<sq::expr::Tree(const Field &)> agg_of(std::string_view name) {
    return [name](const Field &x) {
        const sq::agg::Aggregate *found = sq::agg::lookup(name);
        REQUIRE(found != nullptr);
        return sq::expr::build(*found, sq::expr::column(x.name));
    };
}

/// Return `outer(x - inner(x))`, each `sq.agg`'s, as G1 builds them.
std::function<sq::expr::Tree(const Field &)> centred(std::string_view outer,
                                                     std::string_view inner) {
    return [outer, inner](const Field &x) {
        const sq::agg::Aggregate *out = sq::agg::lookup(outer);
        const sq::agg::Aggregate *in = sq::agg::lookup(inner);
        REQUIRE(out != nullptr);
        REQUIRE(in != nullptr);
        return sq::expr::build(*out, binary("-", sq::expr::column(x.name),
                                            sq::expr::build(*in, sq::expr::column(x.name))));
    };
}

/// Return how many times DuckDB's physical plan of a statement reads the
/// data: the scans of the input's stage, `source`, when DuckDB keeps it as a
/// stage of its own (a stage read more than once), else the scans of the
/// table `t` the tests read. Read from the plan as JSON, where a stage's
/// name and index follow its children and a scan's index follows its name.
std::size_t reads_of(duckdb::Connection &con, const duckdb::SelectStatement &statement) {
    auto explain = duckdb::make_uniq<duckdb::ExplainStatement>(
        statement.Copy(), duckdb::ExplainType::EXPLAIN_STANDARD,
        duckdb::ProfilerPrintFormat::JSON());
    const auto result = con.Query(std::move(explain));
    INFO((result->HasError() ? result->GetError() : std::string()));
    REQUIRE(!result->HasError());
    std::string plan;
    for (auto chunk = result->Fetch(); chunk && chunk->size() > 0; chunk = result->Fetch()) {
        for (std::size_t row = 0; row < chunk->size(); ++row) {
            plan += chunk->GetValue(1, row).ToString();
        }
    }
    // The value after a key, from a place in the plan.
    const auto value_after = [&plan](std::string_view key, std::size_t from) {
        const auto at = plan.find(key, from);
        REQUIRE(at != std::string::npos);
        const auto begin = at + key.size();
        return plan.substr(begin, plan.find('"', begin) - begin);
    };
    std::size_t reads = 0;
    const auto source = plan.find(R"("CTE Name": "source")");
    if (source == std::string::npos) {
        const std::string_view table = R"("Table": "memory.main.t")";
        for (auto at = plan.find(table); at != std::string::npos; at = plan.find(table, at + 1)) {
            ++reads;
        }
        return reads;
    }
    const std::string index = value_after(R"("Table Index": ")", source);
    const std::string_view scan = R"("name": "CTE_SCAN")";
    for (auto at = plan.find(scan); at != std::string::npos; at = plan.find(scan, at + 1)) {
        if (value_after(R"("CTE Index": ")", at) == index) {
            ++reads;
        }
    }
    return reads;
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
    sq::compose::Inspections memory;
    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    CHECK(stages_of(*statement) ==
          std::vector<std::string>{"source", "l01_spread_mean", "l01_spread_var", "l01_spread"});
    // One pair of passes for the step, one column a distinct argument: a's
    // and b's, not four; the first pass also counts the rows, folded from
    // the learn stage.
    const auto &passes = statement->node->cte_map.map;
    for (const auto &[name, info] : passes) {
        if (name.GetIdentifierName() == "l01_spread_var") {
            CHECK(info->query_node->Cast<duckdb::SelectNode>().select_list.size() == 2);
        }
        if (name.GetIdentifierName() == "l01_spread_mean") {
            CHECK(info->query_node->Cast<duckdb::SelectNode>().select_list.size() == 3);
        }
    }

    const auto values = sq::compose::learn_chain(con, input, steps, memory).values;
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
        sq::compose::Inspections memory;
        try {
            (void)sq::compose::learn_chain(con, input, steps, memory).values;
            FAIL("learn did not refuse " << marker);
        } catch (const sq::core::UserError &error) {
            INFO(error.message());
            CHECK(error.message().find(marker) != std::string::npos);
        }
    }
}

TEST_CASE("an aggregate inside a standard deviation learns", "[compose][passes]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // DuckDB's own catalogue says favg and the user's sum are aggregates:
    // each learned in level 1, the standard deviation of x minus it in
    // level 2 (ADR 0078). np.std(x - c) = np.std(x) for x = 1, 2, 3, 4.
    for (const std::string_view inner : {"favg", "sum"}) {
        const Spread step({{"nested", [inner](const Field &x) {
                                return unary(sq::expr::std_marker,
                                             binary("-", present(x), unary(inner, present(x))));
                            }}});
        INFO(inner);
        const auto values =
            learn_one(con, "SELECT * FROM (VALUES (1.0), (2.0), (3.0), (4.0)) t(x)", step);
        CHECK(learned_value(values.front(), "x", "nested") ==
              duckdb::Value::DOUBLE(std::sqrt(1.25)));
    }
}

TEST_CASE("a scaler's plain aggregates read the data once with its first pass",
          "[compose][passes]") {
    // A scaler learns a mean and a standard deviation: the mean, the rows
    // and the standard deviation's first pass read the data together, its
    // second pass once more. Two reads, not three.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE(!con.Query("CREATE TABLE t AS SELECT * FROM (VALUES (1.0), (2.0), (3.0), (4.0)) v(x)")
                 ->HasError());
    const Input input = sq::compose::input(con, "SELECT * FROM t");
    const Spread step({{"mean", mean_of}, {"std", std_of}});
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;

    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    CHECK(reads_of(con, *statement) == 2);

    const auto learning = sq::compose::learn_chain(con, input, steps, memory);
    std::vector<std::string> passes;
    passes.reserve(learning.passes.size());
    for (const auto &pass : learning.passes) {
        passes.push_back(pass.stage + ": " + pass.reason);
    }
    CHECK(passes ==
          std::vector<std::string>{"l01_spread_mean: the learn stage",
                                   "l01_spread_var: the standard deviation's second pass"});
    CHECK(learned_value(learning.values.front(), "x", "mean") == duckdb::Value::DOUBLE(2.5));
    CHECK(learned_value(learning.values.front(), "x", "std") ==
          duckdb::Value::DOUBLE(std::sqrt(1.25)));
}

TEST_CASE("the passes report every read of the data, and no other", "[compose][passes]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE(!con.Query("CREATE TABLE t AS SELECT * FROM (VALUES (1.0), (2.0), (3.0), (4.0), "
                       "(10.0)) v(x)")
                 ->HasError());
    const Input input = sq::compose::input(con, "SELECT * FROM t");
    struct Case {
        std::string_view name;
        Builders builders;
    };
    const std::vector<Case> cases{
        {.name = "a mean", .builders = {{"mean", mean_of}}},
        {.name = "a scaler", .builders = {{"mean", mean_of}, {"std", std_of}}},
        {.name = "a standard deviation alone", .builders = {{"std", std_of}}},
        {.name = "a median", .builders = {{"median", agg_of("median")}}},
        {.name = "a mode", .builders = {{"mode", agg_of("mode")}}},
        {.name = "a scaler, a median and a mode",
         .builders = {{"mean", mean_of},
                      {"std", std_of},
                      {"median", agg_of("median")},
                      {"mode", agg_of("mode")}}},
        {.name = "mean(x - median(x))", .builders = {{"centred", centred("mean", "median")}}},
        {.name = "mean(x - mean(x))", .builders = {{"centred", centred("mean", "mean")}}},
        {.name = "std(x - mean(x))", .builders = {{"centred", centred("std", "mean")}}},
        {.name = "mean(x - std(x))", .builders = {{"centred", centred("mean", "std")}}},
        {.name = "mean(x - mean(x)) beside std(x)",
         .builders = {{"centred", centred("mean", "mean")}, {"std", std_of}}},
    };
    for (const Case &one : cases) {
        INFO(one.name);
        const Spread step(one.builders);
        const std::vector<const sq::step::Step *> steps{&step};
        sq::compose::Inspections memory;
        const auto statement = sq::compose::learn_statement(con, input, steps, memory);
        REQUIRE(statement);
        const auto learning = sq::compose::learn_chain(con, input, steps, memory);
        std::string report;
        for (const auto &pass : learning.passes) {
            report += pass.stage + ": " + pass.reason + "; ";
        }
        INFO(report);
        CHECK(reads_of(con, *statement) == learning.passes.size());
    }
}

TEST_CASE("each level's read of the data names why it reads", "[compose][passes]") {
    // The contract (Levels::passes): the learn stage's read first, unless
    // folded into a level's read, which then carries its reason; each
    // level's first read "level <k> of nested aggregates" when it computes
    // plain aggregates, else "the standard deviation's first pass".
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input =
        sq::compose::input(con, "SELECT * FROM (VALUES (1.0), (2.0), (3.0), (4.0)) t(x)");
    struct Case {
        std::string_view name;
        Builders builders;
        std::vector<std::string> passes;
    };
    const auto sum_centred = [](const Field &x) {
        return unary("sum", binary("-", present(x), mean_of(x)));
    };
    const auto max_of_mean = [](const Field &x) { return unary("max", mean_of(x)); };
    const auto min_of = [](const Field &x) { return unary("min", present(x)); };
    const std::vector<Case> cases{
        // Two levels of passes: the learn stage reads rows alone, folded
        // into level 1's first pass; level 2's first pass is its own.
        {.name = "std(x - std(x))",
         .builders = {{"spread", centred("std", "std")}},
         .passes = {"l01_spread_mean: level 2 of nested aggregates",
                    "l01_spread_var: the standard deviation's second pass",
                    "l01_spread_l2_mean: the standard deviation's first pass",
                    "l01_spread_l2_var: the standard deviation's second pass"}},
        // The learn stage reads the data and level 1's row, so nothing
        // folds: level 1's plain aggregates read the data on their own.
        {.name = "sum(x - mean(x))",
         .builders = {{"centred", sum_centred}},
         .passes = {"l01_spread: level 2 of nested aggregates",
                    "l01_spread_plain: level 1 of nested aggregates"}},
        // A level of plain aggregates alone takes the learn stage's
        // aggregates of the data, min(x), into its one read.
        {.name = "max(mean(x)) beside min(x)",
         .builders = {{"top", max_of_mean}, {"low", min_of}},
         .passes = {"l01_spread_plain: level 2 of nested aggregates"}},
    };
    for (const Case &one : cases) {
        INFO(one.name);
        const Spread step(one.builders);
        const std::vector<const sq::step::Step *> steps{&step};
        sq::compose::Inspections memory;
        const auto learning = sq::compose::learn_chain(con, input, steps, memory);
        std::vector<std::string> passes;
        passes.reserve(learning.passes.size());
        for (const auto &pass : learning.passes) {
            passes.push_back(pass.stage + ": " + pass.reason);
        }
        CHECK(passes == one.passes);
    }
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
