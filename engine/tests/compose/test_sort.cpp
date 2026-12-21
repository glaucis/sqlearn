/// @file
/// The exact quantiles' one sort (ADR 0078): every quantile marker of a
/// learn stage, `__sqlearn_quantile(present(x), q, method)`, is learned by one
/// sort of tagged values, one window with no partition, in a stage
/// `lNN_<name>_quantile`; each value is checked against numpy's, written
/// out here.
#include "compose/compose.hpp"
#include "compose/diagnose.hpp"

#include "agg/agg.hpp"
#include "core/error.hpp"
#include "expr/aggregates.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/enums/tableref_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"                     // IWYU pragma: keep
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
// duckdb::vector, a set operation's children: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include "duckdb/common/vector.hpp" // IWYU pragma: keep
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/profiler/profiler_print_format.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/query_node/set_operation_node.hpp"
#include "duckdb/parser/statement/explain_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp"
#include "duckdb/parser/tableref/basetableref.hpp"
#include "duckdb/parser/tableref/joinref.hpp"
#include "duckdb/parser/tableref/subqueryref.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <cstddef>
#include <format>
#include <functional>
#include <iterator>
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

/// Return `sq.agg.<name>` over a column, with params given, as G1 builds it.
sq::expr::Tree agg_of(std::string_view name, const Field &x,
                      const std::vector<sq::agg::Given> &given = {}) {
    const sq::agg::Aggregate *found = sq::agg::lookup(name);
    REQUIRE(found != nullptr);
    return sq::expr::build(found->with(given), sq::expr::column(x.name));
}

/// `sq.agg.median(x)`.
sq::expr::Tree median_of(const Field &x) {
    return agg_of("median", x);
}

/// `sq.agg.quantile(x, q=q, method=method)`.
std::function<sq::expr::Tree(const Field &)> quantile_of(double q, std::string method) {
    return [q, method = std::move(method)](const Field &x) {
        return agg_of("quantile", x, {sq::agg::given("q", q), sq::agg::given("method", method)});
    };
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

/// Return how many window operators of DuckDB's physical plan of a statement
/// number rows (`row_number`), the one sort of the values: read from its plan
/// as JSON, each such operator printing its projection once. A window over
/// the small tally of counts (each tag's start) is not one of them.
std::size_t windows_in_plan(duckdb::Connection &con, const duckdb::SelectStatement &statement) {
    auto explain = duckdb::make_uniq<duckdb::ExplainStatement>(
        statement.Copy(), duckdb::ExplainType::EXPLAIN_STANDARD,
        duckdb::ProfilerPrintFormat::JSON());
    const auto result = con.Query(std::move(explain));
    INFO((result->HasError() ? result->GetError() : std::string()));
    REQUIRE_FALSE(result->HasError());
    std::size_t windows = 0;
    for (auto chunk = result->Fetch(); chunk && chunk->size() > 0; chunk = result->Fetch()) {
        for (std::size_t row = 0; row < chunk->size(); ++row) {
            const std::string plan = chunk->GetValue(1, row).ToString();
            const std::string_view operator_name = R"("Projections": "row_number() OVER)";
            for (auto at = plan.find(operator_name); at != std::string::npos;
                 at = plan.find(operator_name, at + 1)) {
                ++windows;
            }
        }
    }
    return windows;
}

/// A table a walk meets, and whether it is a side of a join.
using Met = std::pair<const duckdb::TableRef *, bool>;

/// Return the tables a query node reads from, through its set operations,
/// walked with an explicit stack.
std::vector<Met> tables_of(const duckdb::QueryNode &root) {
    std::vector<Met> refs;
    std::vector<const duckdb::QueryNode *> nodes{&root};
    while (!nodes.empty()) {
        const duckdb::QueryNode &node = *nodes.back();
        nodes.pop_back();
        if (node.type == duckdb::QueryNodeType::SELECT_NODE) {
            const auto &select = node.Cast<duckdb::SelectNode>();
            if (select.from_table) {
                refs.emplace_back(select.from_table.get(), false);
            }
            continue;
        }
        if (node.type == duckdb::QueryNodeType::SET_OPERATION_NODE) {
            for (const auto &child : node.Cast<duckdb::SetOperationNode>().children) {
                nodes.push_back(child.get());
            }
        }
    }
    return refs;
}

/// Return the stages a statement joins: each stage read as a side of a join,
/// anywhere in its stages and their subqueries.
std::vector<std::string> joined_stages(const duckdb::SelectStatement &statement) {
    std::vector<Met> refs = tables_of(*statement.node);
    for (const auto &[name, info] : statement.node->cte_map.map) {
        std::ranges::copy(tables_of(*info->query_node), std::back_inserter(refs));
    }
    std::vector<std::string> joined;
    while (!refs.empty()) {
        const auto [ref, side] = refs.back();
        refs.pop_back();
        if (ref->type == duckdb::TableReferenceType::JOIN) {
            const auto &join = ref->Cast<duckdb::JoinRef>();
            refs.emplace_back(join.left.get(), true);
            refs.emplace_back(join.right.get(), true);
        } else if (ref->type == duckdb::TableReferenceType::SUBQUERY) {
            std::ranges::copy(tables_of(*ref->Cast<duckdb::SubqueryRef>().subquery->node),
                              std::back_inserter(refs));
        } else if (ref->type == duckdb::TableReferenceType::BASE_TABLE && side) {
            joined.push_back(ref->Cast<duckdb::BaseTableRef>().Table().GetIdentifierName());
        }
    }
    return joined;
}

} // namespace

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each value is numpy's
// for the rows its test writes.

TEST_CASE("the median of an even count averages the two middle values", "[compose][sort]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"median", median_of}});
    const auto values =
        learn_one(con, "SELECT * FROM (VALUES (3.0), (1.0), (4.0), (2.0)) t(x)", step);
    CHECK(learned_value(values.front(), "x", "median") == duckdb::Value::DOUBLE(2.5));
}

TEST_CASE("the median of one value is that value", "[compose][sort]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"median", median_of},
                       {"low", quantile_of(0.1, "averaged_inverted_cdf")},
                       {"high", quantile_of(0.9, "linear")}});
    const auto values = learn_one(con, "SELECT 5.0 AS x", step);
    CHECK(learned_value(values.front(), "x", "median") == duckdb::Value::DOUBLE(5.0));
    CHECK(learned_value(values.front(), "x", "low") == duckdb::Value::DOUBLE(5.0));
    CHECK(learned_value(values.front(), "x", "high") == duckdb::Value::DOUBLE(5.0));
}

TEST_CASE("NULL and NaN are left out of a quantile", "[compose][sort]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"median", median_of}});
    const auto values = learn_one(
        con, "SELECT * FROM (VALUES (1.0), (NULL), (2.0), ('NaN'::DOUBLE), (3.0), (4.0)) t(x)",
        step);
    CHECK(learned_value(values.front(), "x", "median") == duckdb::Value::DOUBLE(2.5));
}

TEST_CASE("the linear and averaged_inverted_cdf methods match numpy", "[compose][sort]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"l10", quantile_of(0.1, "linear")},
                       {"l25", quantile_of(0.25, "linear")},
                       {"l90", quantile_of(0.9, "linear")},
                       {"a10", quantile_of(0.1, "averaged_inverted_cdf")},
                       {"a25", quantile_of(0.25, "averaged_inverted_cdf")},
                       {"a90", quantile_of(0.9, "averaged_inverted_cdf")},
                       {"a50", quantile_of(0.5, "averaged_inverted_cdf")}});
    const auto values =
        learn_one(con, "SELECT CAST(i AS DOUBLE) AS x FROM range(7, 0, -1) r(i)", step);
    // numpy.quantile([1, 2, 3, 4, 5, 6, 7], q, method=...).
    CHECK(learned_value(values.front(), "x", "l10") == duckdb::Value::DOUBLE(1.6));
    CHECK(learned_value(values.front(), "x", "l25") == duckdb::Value::DOUBLE(2.5));
    CHECK(learned_value(values.front(), "x", "l90") == duckdb::Value::DOUBLE(6.4));
    CHECK(learned_value(values.front(), "x", "a10") == duckdb::Value::DOUBLE(1.0));
    CHECK(learned_value(values.front(), "x", "a25") == duckdb::Value::DOUBLE(2.0));
    CHECK(learned_value(values.front(), "x", "a90") == duckdb::Value::DOUBLE(7.0));
    CHECK(learned_value(values.front(), "x", "a50") == duckdb::Value::DOUBLE(4.0));

    // A whole n * q averages two ranks: numpy.quantile([1, 2, 3, 4], 0.5,
    // method='averaged_inverted_cdf') is 2.5.
    const Spread half({{"a50", quantile_of(0.5, "averaged_inverted_cdf")}});
    const auto even =
        learn_one(con, "SELECT * FROM (VALUES (1.0), (2.0), (3.0), (4.0)) t(x)", half);
    CHECK(learned_value(even.front(), "x", "a50") == duckdb::Value::DOUBLE(2.5));
}

TEST_CASE("every quantile of a learn stage shares one sort", "[compose][sort][slow]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    constexpr int columns = 200;
    // Column c<k> holds k + 1 to k + 5, in no order: its median is k + 3.
    std::string select = "SELECT ";
    for (int k = 0; k < columns; ++k) {
        select += std::format("{}(i * 7 % 5) + {} AS c{}", k == 0 ? "" : ", ", k + 1, k);
    }
    select += " FROM range(5) r(i)";
    const Input input = sq::compose::input(con, select);
    const Spread step({{"median", median_of}});
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;

    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    const auto stages = stages_of(*statement);
    CHECK(std::ranges::count(stages, std::string("l01_spread_quantile")) == 1);
    CHECK(windows_in_plan(con, *statement) == 1);

    const auto values = sq::compose::learn_chain(con, input, steps, memory).values;
    for (int k = 0; k < columns; ++k) {
        INFO("column c" << k);
        CHECK(learned_value(values.front(), std::format("c{}", k), "median") ==
              duckdb::Value::DOUBLE(k + 3));
    }
}

TEST_CASE("each column's quantile keeps its repeated values", "[compose][sort]") {
    // Each column's values are tagged by the column and stacked: a value
    // repeated within a column is counted each time it is present.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"median", median_of}});
    // numpy.median([1, 1, 1, 4]) = 1; numpy.median([2, 3, 3, 9]) = 3.
    const auto values = learn_one(
        con, "SELECT * FROM (VALUES (1.0, 2.0), (1.0, 3.0), (1.0, 3.0), (4.0, 9.0)) t(a, b)", step);
    CHECK(learned_value(values.front(), "a", "median") == duckdb::Value::DOUBLE(1.0));
    CHECK(learned_value(values.front(), "b", "median") == duckdb::Value::DOUBLE(3.0));
}

TEST_CASE("each column's values are counted apart whatever DuckDB counts them with",
          "[compose][sort]") {
    // The tally counts the present values by tag. DuckDB counts a few tags
    // in a perfect hash table and many (past 2^12 by default) in its
    // partitioned one; perfect_ht_threshold = 0, a user's setting, sends a
    // few there too, so the case of many columns is reached with two.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query("SET perfect_ht_threshold = 0")->HasError());
    const Spread step({{"median", median_of}});
    // numpy.median([1, 2, 3]) = 2; numpy.median([10, 20, 30, 40, 50]) = 30.
    const auto values = learn_one(con,
                                  "SELECT * FROM (VALUES (1.0, 10.0), (2.0, 20.0), (3.0, 30.0), "
                                  "(NULL, 40.0), (NULL, 50.0)) t(a, b)",
                                  step);
    CHECK(learned_value(values.front(), "a", "median") == duckdb::Value::DOUBLE(2.0));
    CHECK(learned_value(values.front(), "b", "median") == duckdb::Value::DOUBLE(30.0));
}

TEST_CASE("a quantile of a column with only missing values is NULL", "[compose][sort]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"median", median_of}});
    // The rows reach the step, so it learns; what it does with a NULL is its
    // own (a scaler refuses it).
    const auto values = learn_one(
        con, "SELECT * FROM (VALUES (1.0, NULL::DOUBLE), (2.0, 'NaN'::DOUBLE)) t(a, b)", step);
    CHECK(learned_value(values.front(), "a", "median") == duckdb::Value::DOUBLE(1.5));
    CHECK(learned_value(values.front(), "b", "median").IsNull());

    const auto alone = learn_one(con, "SELECT * FROM (VALUES (NULL::DOUBLE), (NULL)) t(b)", step);
    CHECK(learned_value(alone.front(), "b", "median").IsNull());
}

TEST_CASE("iqr learns as two quantiles of one sort", "[compose][sort]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input =
        sq::compose::input(con, "SELECT CAST(i AS DOUBLE) AS x FROM range(8, 0, -1) r(i)");
    const Spread step({{"iqr", [](const Field &x) { return agg_of("iqr", x); }}});
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;
    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    CHECK(std::ranges::count(stages_of(*statement), std::string("l01_spread_quantile")) == 1);
    CHECK(windows_in_plan(con, *statement) == 1);
    // numpy.quantile([1, ..., 8], 0.75) - numpy.quantile([1, ..., 8], 0.25).
    const auto values = sq::compose::learn_chain(con, input, steps, memory).values;
    CHECK(learned_value(values.front(), "x", "iqr") == duckdb::Value::DOUBLE(6.25 - 2.75));
}

TEST_CASE("a quantile is found anywhere in a learned value", "[compose][sort]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // Beside an aggregate, and inside one, where it is read on every row.
    const Spread step(
        {{"sum", [](const Field &x) { return binary("+", median_of(x), agg_of("mean", x)); }},
         {"centred", [](const Field &x) {
              return unary("favg",
                           binary("-", sq::expr::present(sq::expr::column(x.name)), median_of(x)));
          }}});
    const auto values =
        learn_one(con, "SELECT * FROM (VALUES (1.0), (2.0), (3.0), (10.0)) t(x)", step);
    CHECK(learned_value(values.front(), "x", "sum") == duckdb::Value::DOUBLE(2.5 + 4.0));
    CHECK(learned_value(values.front(), "x", "centred") == duckdb::Value::DOUBLE(1.5));
}

TEST_CASE("no join reads the quantiles' tally", "[compose][sort]") {
    // Each tag's start is a running sum over the tally, one row a tag: a join
    // of the tally to itself, or to its counts, would grow with the square
    // of the tags.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(
        con, "SELECT CAST(i AS DOUBLE) AS a, CAST(i * 2 AS DOUBLE) AS b, CAST(i * 3 AS DOUBLE) "
             "AS c FROM range(5) r(i)");
    const Spread step({{"median", median_of}, {"low", quantile_of(0.25, "linear")}});
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;
    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    REQUIRE(std::ranges::count(stages_of(*statement), std::string("l01_spread_quantile_tally")) ==
            1);
    const auto joined = joined_stages(*statement);
    INFO(joined.size() << " stages joined");
    CHECK(std::ranges::count(joined, std::string("l01_spread_quantile_tally")) == 0);
    const auto values = sq::compose::learn_chain(con, input, steps, memory).values;
    // numpy.median([0, 1, 2, 3, 4] * k) and its 0.25 quantile.
    CHECK(learned_value(values.front(), "c", "median") == duckdb::Value::DOUBLE(6.0));
    CHECK(learned_value(values.front(), "b", "low") == duckdb::Value::DOUBLE(2.0));
}

TEST_CASE("a quantile by an unknown method is refused in its own words", "[compose][sort]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Spread step({{"bad", [](const Field &x) {
                            (void)x;
                            return sq::expr::parse("__sqlearn_quantile(x, 0.5, 'nearest')");
                        }}});
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("learn did not refuse the method");
    } catch (const sq::core::StepError &error) {
        CHECK(error.message() ==
              "spread (step 1) learns a quantile by the method 'nearest'. Why: sqlearn learns a "
              "quantile by numpy's 'linear' or 'averaged_inverted_cdf', given as text. Fix: build "
              "it with sq.agg.quantile, sq.agg.median or sq.agg.iqr.");
    }
}

/// Rows every value distinct, generated as they are read: an exact median's
/// sort and a mode's counts each hold far more than 64 MB.
constexpr std::string_view distinct_rows =
    "SELECT i::DOUBLE AS x, i::DOUBLE AS y FROM range(3000000) r(i)";

/// Make a connection spill nothing (no temporary folder), on one thread, at
/// a 64 MB memory_limit.
void tight(duckdb::Connection &con) {
    for (const char *setting :
         {"SET threads = 1", "SET temp_directory = ''", "SET memory_limit = '64MB'"}) {
        REQUIRE(!con.Query(setting)->HasError());
    }
}

/// What a learn over the distinct rows ran into: whether it ran out of
/// memory, and the facts `OutOfMemory` carried.
struct Ran {
    bool out_of_memory = false;
    std::vector<std::size_t> learning;
    bool sorts = false;
    bool applying = false;
    std::string duckdb;
};

/// Learn a chain over the distinct rows at 64 MB, one thread, no spilling.
Ran learn_out_of_memory(const std::vector<const sq::step::Step *> &steps) {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    tight(con);
    const Input input = sq::compose::input(con, distinct_rows);
    sq::compose::Inspections memory;
    Ran ran;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
    } catch (const sq::compose::OutOfMemory &failed) {
        ran = {.out_of_memory = true,
               .learning = failed.learning(),
               .sorts = failed.sorts(),
               .applying = failed.applying(),
               .duckdb = failed.duckdb()};
    }
    return ran;
}

TEST_CASE("a median out of memory names its step and its sort", "[compose][sort][memory]") {
    const Spread step({{"median", median_of}});
    const Ran ran = learn_out_of_memory({&step});
    REQUIRE(ran.out_of_memory);
    CHECK(ran.learning == std::vector<std::size_t>{0});
    CHECK(ran.sorts);
    CHECK(!ran.applying);
    CHECK(ran.duckdb.starts_with("Out of Memory Error: "));
    CHECK(!ran.duckdb.contains('\n'));
}

TEST_CASE("a mode out of memory names its step and no sort", "[compose][sort][memory]") {
    const Spread step({{"mode", [](const Field &x) { return agg_of("mode", x); }}});
    const Ran ran = learn_out_of_memory({&step});
    REQUIRE(ran.out_of_memory);
    CHECK(ran.learning == std::vector<std::size_t>{0});
    CHECK(!ran.sorts);
}

TEST_CASE("every step learning in a run out of memory is named", "[compose][sort][memory]") {
    const Spread mode({{"mode", [](const Field &x) { return agg_of("mode", x); }}});
    const Spread median({{"median", median_of}});
    const Ran ran = learn_out_of_memory({&mode, &median});
    REQUIRE(ran.out_of_memory);
    CHECK(ran.learning == std::vector<std::size_t>{0, 1});
    CHECK(ran.sorts);
}

TEST_CASE("a step learning nothing in a run out of memory is not named",
          "[compose][sort][memory]") {
    // The first step reads every column and learns nothing: it has no learn
    // stage, so it reads none of the data that ran out.
    const Spread nothing({});
    const Spread median({{"median", median_of}});
    const Ran ran = learn_out_of_memory({&nothing, &median});
    REQUIRE(ran.out_of_memory);
    CHECK(ran.learning == std::vector<std::size_t>{1});
    CHECK(ran.sorts);
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
