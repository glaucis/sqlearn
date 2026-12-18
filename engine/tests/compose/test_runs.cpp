/// @file
/// A chain learned in runs (spec §4.4, ADR 0074): one statement a run, run
/// *r* reading the input with the steps of earlier runs applied with their
/// real values, a dynamic step's `to_apply` called only with them, and each
/// read of the data inside a run reported as a pass with its reason (ADR
/// 0078).
#include "compose/compose.hpp"

#include "agg/agg.hpp"
#include "core/error.hpp"
#include "expr/aggregates.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp" // IWYU pragma: keep
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <functional>
// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::compose::Input;
using sq::compose::Inspections;
using sq::compose::Learning;
using sq::compose::Pass;
using sq::step::Applied;
using sq::step::Field;
using sq::step::Kind;
using sq::step::Learned;
using sq::step::Learns;
using sq::step::Output;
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

/// `sq.agg.<name>(x)`, as G1 builds it.
sq::expr::Tree agg_of(std::string_view name, sq::expr::Tree x) {
    const sq::agg::Aggregate *found = sq::agg::lookup(name);
    REQUIRE(found != nullptr);
    return sq::expr::build(*found, std::move(x));
}

/// `sq.agg.mean(x)`.
sq::expr::Tree mean_of(const Field &x) {
    return agg_of("mean", sq::expr::column(x.name));
}

/// `sq.agg.std(x)`.
sq::expr::Tree std_of(const Field &x) {
    return agg_of("std", sq::expr::column(x.name));
}

/// `sq.agg.median(x)`.
sq::expr::Tree median_of(const Field &x) {
    return agg_of("median", sq::expr::column(x.name));
}

/// `sq.agg.mean(x - sq.agg.median(x))`: a median nested in a mean.
sq::expr::Tree centred_mean_of(const Field &x) {
    return agg_of("mean", binary("-", sq::expr::column(x.name), median_of(x)));
}

/// A static step reading the columns its selector chooses (every column
/// when it has none), learning what it is given, and applying `x - <first
/// learned>` (the column itself when it learns nothing).
class Learner final : public sq::step::Step {
public:
    Learner(std::string name, Builders builders, std::optional<sq::select::Selector> cols = {})
        : name_(std::move(name)), builders_(std::move(builders)), cols_(std::move(cols)) {}

    Learner(std::string name, Builders builders, std::vector<std::string> names)
        : Learner(std::move(name), std::move(builders),
                  sq::select::Selector::cols(std::move(names))) {}

    [[nodiscard]] std::string name() const override { return name_; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        if (cols_) {
            return cols_->resolve(sq::step::selectable(schema));
        }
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
        if (builders_.empty()) {
            return sq::expr::column(x.name);
        }
        return binary("-", sq::expr::column(x.name), learned[builders_.front().first].Copy());
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override { return cols_; }

private:
    std::string name_;
    Builders builders_;
    std::optional<sq::select::Selector> cols_;
};

/// An undeclared step that centres every column it reads (the ones named,
/// every column when none is) on its mean, and needs the mean of `b`
/// itself, given as a value, not a reference to it: inspected on the first
/// column it reads, `a`, it is static; on `b` it is not.
class Odd final : public sq::step::Step {
public:
    Odd() = default;

    explicit Odd(std::vector<std::string> names)
        : cols_(sq::select::Selector::cols(std::move(names))) {}

    [[nodiscard]] std::string name() const override { return "odd"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        if (cols_) {
            return cols_->resolve(sq::step::selectable(schema));
        }
        std::vector<std::string> all;
        all.reserve(schema.size());
        for (const Field &field : schema) {
            all.push_back(field.name);
        }
        return all;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "mean", .aggregate = mean_of(x)});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        if (x.name == "b") {
            // Its value, given as a value, as Python's float(learned.mean).
            const duckdb::Value *mean = learned.value("mean");
            if (mean == nullptr || !learned.as_values()) {
                throw sq::core::StepError("odd needs b's mean.", "it writes it in.",
                                          "learn it first.", "odd", 0);
            }
            return binary("-", sq::expr::column(x.name), sq::expr::constant(*mean));
        }
        return binary("-", sq::expr::column(x.name), learned["mean"].Copy());
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override { return cols_; }

private:
    std::optional<sq::select::Selector> cols_;
};

/// A dynamic step: it learns a text column's sorted distinct values and
/// creates a column `<x>_<value>` of 1 or 0 for each, the column itself gone
/// (a one-hot encoding). It records whether each `to_apply` was given its
/// real values.
class Categories final : public sq::step::Step {
public:
    explicit Categories(std::string column,
                        duckdb::LogicalType creates = duckdb::LogicalType::DOUBLE)
        : column_(std::move(column)), creates_(std::move(creates)) {}

    [[nodiscard]] std::string name() const override { return "categories"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {column_};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "values",
                          .aggregate = unary("list_sort", unary("list_distinct", agg_of_list(x)))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        const duckdb::Value *values = learned.value("values");
        given_.push_back(values != nullptr);
        if (values == nullptr) {
            throw sq::core::StepError("categories needs its values.", "it creates a column each.",
                                      "learn it first.", "categories", 0);
        }
        std::vector<Output> outputs;
        for (const duckdb::Value &one : duckdb::ListValue::GetChildren(*values)) {
            outputs.push_back(
                {.label = one.ToString(),
                 .expression = duckdb::make_uniq<duckdb::CastExpression>(
                     duckdb::LogicalType::DOUBLE,
                     binary("=", sq::expr::column(x.name), sq::expr::constant(one)))});
        }
        return outputs;
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::dynamic; }

    [[nodiscard]] std::optional<duckdb::LogicalType> creates() const override { return creates_; }

    /// Return, for each `to_apply` call, whether it was given real values.
    [[nodiscard]] const std::vector<bool> &given() const { return given_; }

private:
    /// `list(x)`, every value of the column.
    static sq::expr::Tree agg_of_list(const Field &x) {
        return unary("list", sq::expr::column(x.name));
    }

    std::string column_;
    duckdb::LogicalType creates_;
    mutable std::vector<bool> given_;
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

/// What a chain learned, and how many statements DuckDB ran for it.
struct Logged {
    Learning learning;
    std::size_t statements = 0;
};

/// Learn a chain over a query, with the queries DuckDB runs logged.
/// @param con The connection.
/// @param sql The input.
/// @param steps The chain.
/// @return What it learned, and how many statements ran (a tree's text is
///     empty in DuckDB's query log).
Logged learn_logged(duckdb::Connection &con, std::string_view sql,
                    std::span<const sq::step::Step *const> steps) {
    const Input input = sq::compose::input(con, sql);
    Inspections memory;
    REQUIRE(!con.Query("CALL enable_logging('QueryLog')")->HasError());
    Learning learning = sq::compose::learn_chain(con, input, steps, memory);
    REQUIRE(!con.Query("CALL disable_logging()")->HasError());
    const auto logged =
        con.Query("SELECT count(*) FROM duckdb_logs WHERE type = 'QueryLog' AND message = ''");
    REQUIRE(!logged->HasError());
    const auto statements = logged->Fetch()->GetValue(0, 0).GetValue<std::int64_t>();
    REQUIRE(!con.Query("CALL truncate_duckdb_logs()")->HasError());
    return {.learning = std::move(learning), .statements = static_cast<std::size_t>(statements)};
}

/// Return the passes as `(run, position, step, stage, reason)` text, each.
std::vector<std::string> passes_of(const Learning &learning) {
    std::vector<std::string> out;
    out.reserve(learning.passes.size());
    for (const Pass &pass : learning.passes) {
        out.push_back(std::to_string(pass.run) + " " + std::to_string(pass.position) + " " +
                      pass.step + " " + pass.stage + ": " + pass.reason);
    }
    return out;
}

/// The data the dynamic chains read: a text column and a number.
constexpr std::string_view cities =
    "SELECT * FROM (VALUES ('oslo', 1.0), ('rome', 2.0), ('oslo', 4.0), ('bern', 9.0)) "
    "t(city, x)";

} // namespace

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each value is numpy's
// for the rows its test writes.

TEST_CASE("a chain of static steps learns in one statement", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Learner centre("centre", {{"mean", mean_of}}, {"x"});
    const Learner spread("spread", {{"mean", mean_of}, {"std", std_of}}, {"x"});
    const Learner middle("middle", {{"median", median_of}}, {"x"});
    const std::vector<const sq::step::Step *> steps{&centre, &spread, &middle};
    const auto [learning, statements] =
        learn_logged(con, "SELECT * FROM (VALUES (1.0), (2.0), (6.0)) t(x)", steps);
    CHECK(statements == 1);
    CHECK(learning.runs.count == 1);
    REQUIRE(learning.values.size() == 3);
    // numpy: x = [1, 2, 6]; mean 3; centred [-2, -1, 3], mean 0, std
    // sqrt(14 / 3); centred again, the median -1.
    CHECK(learned_value(learning.values.at(0), "x", "mean") == duckdb::Value::DOUBLE(3.0));
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(0.0));
    const double deviation = learned_value(learning.values.at(1), "x", "std").GetValue<double>();
    CHECK(std::abs(deviation - std::sqrt(14.0 / 3.0)) <= 4e-16 * std::sqrt(14.0 / 3.0));
    CHECK(learned_value(learning.values.at(2), "x", "median") == duckdb::Value::DOUBLE(-1.0));
}

TEST_CASE("a step after a dynamic step learns from its applied output", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    // No columns named: it reads every column, the created ones included, so
    // it waits for the encoder (ADR 0074).
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> steps{&encode, &centre};
    const auto [learning, statements] = learn_logged(con, cities, steps);
    CHECK(statements == 2);
    CHECK(learning.runs.count == 2);
    REQUIRE(learning.runs.steps.size() == 2);
    CHECK(learning.runs.steps.at(0).learn_run == 0);
    CHECK(learning.runs.steps.at(1).learn_run == 1);
    // numpy: city one-hot over [oslo, rome, oslo, bern], sorted bern, oslo,
    // rome: means 0.25, 0.5, 0.25; x [1, 2, 4, 9], mean 4.
    const Values &means = learning.values.at(1);
    REQUIRE(means.size() == 4);
    // The created columns take the encoded column's place.
    CHECK(means.at(0).column == "city_bern");
    CHECK(means.at(3).column == "x");
    CHECK(learned_value(means, "x", "mean") == duckdb::Value::DOUBLE(4.0));
    CHECK(learned_value(means, "city_bern", "mean") == duckdb::Value::DOUBLE(0.25));
    CHECK(learned_value(means, "city_oslo", "mean") == duckdb::Value::DOUBLE(0.5));
    CHECK(learned_value(means, "city_rome", "mean") == duckdb::Value::DOUBLE(0.25));
}

TEST_CASE("a static step on another column shares the dynamic step's run", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Learner centre("centre", {{"mean", mean_of}}, {"x"});
    const std::vector<const sq::step::Step *> steps{&encode, &centre};
    const auto [learning, statements] = learn_logged(con, cities, steps);
    // Both learn in the first statement; the output needs the encoder's
    // columns, read in the run after.
    CHECK(statements == 1);
    CHECK(learning.runs.count == 2);
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(4.0));
}

TEST_CASE("a dynamic step's to_apply is called only with real values", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Categories encode("city");
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> steps{&encode, &centre};
    const auto [learning, statements] = learn_logged(con, cities, steps);
    (void)statements;
    // Applied once, in the second run, with what it learned.
    CHECK(encode.given() == std::vector<bool>{true});

    const Input input = sq::compose::input(con, cities);
    const auto statement = sq::compose::apply_chain(con, input, steps, learning.values);
    CHECK(encode.given() == std::vector<bool>{true, true});
    const auto result = con.Query(sq::compose::apply_sql(*statement, con));
    REQUIRE_FALSE(result->HasError());
    std::vector<std::string> names;
    for (const auto &name : result->GetNames()) {
        names.push_back(name.GetIdentifierName());
    }
    CHECK(names == std::vector<std::string>{"city_bern", "city_oslo", "city_rome", "x"});
}

TEST_CASE("the passes name their reasons", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    constexpr std::string_view data = "SELECT * FROM (VALUES (1.0), (2.0), (6.0)) t(x)";
    Inspections memory;
    const Input input = sq::compose::input(con, data);

    const Learner scale("scale", {{"mean", mean_of}, {"std", std_of}}, {"x"});
    const std::vector<const sq::step::Step *> scaler{&scale};
    // The mean and the rows read with the standard deviation's first pass.
    CHECK(
        passes_of(sq::compose::learn_chain(con, input, scaler, memory)) ==
        std::vector<std::string>{"0 1 scale l01_scale_mean: the learn stage",
                                 "0 1 scale l01_scale_var: the standard deviation's second pass"});

    const Learner median("median", {{"median", median_of}}, {"x"});
    const std::vector<const sq::step::Step *> sorted{&scale, &median};
    CHECK(passes_of(sq::compose::learn_chain(con, input, sorted, memory)) ==
          std::vector<std::string>{
              "0 1 scale l01_scale_mean: the learn stage",
              "0 1 scale l01_scale_var: the standard deviation's second pass",
              "0 2 median l02_median: the learn stage",
              "0 2 median l02_median_quantile_tally: the exact quantiles' counts",
              "0 2 median l02_median_quantile: the exact quantiles' sort"});

    const Learner nested("nested", {{"mean", centred_mean_of}}, {"x"});
    const std::vector<const sq::step::Step *> levels{&nested};
    CHECK(passes_of(sq::compose::learn_chain(con, input, levels, memory)) ==
          std::vector<std::string>{
              "0 1 nested l01_nested: level 2 of nested aggregates",
              "0 1 nested l01_nested_quantile_tally: the exact quantiles' counts",
              "0 1 nested l01_nested_quantile: the exact quantiles' sort"});

    // A second run reports its passes as its own.
    const Input text = sq::compose::input(con, cities);
    const Categories encode("city");
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> runs{&encode, &centre};
    CHECK(passes_of(sq::compose::learn_chain(con, text, runs, memory)) ==
          std::vector<std::string>{"0 1 categories l01_categories: the learn stage",
                                   "1 2 centre l02_centre: the learn stage"});
}

TEST_CASE("every learned value of a chain reads back as learned alone", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    Inspections memory;
    const Categories encode("city");
    const Learner middle("middle", {{"median", median_of}}, {"x"});
    const Learner centre("centre", {{"mean", mean_of}, {"std", std_of}});
    const std::vector<const sq::step::Step *> steps{&encode, &middle, &centre};
    const Input input = sq::compose::input(con, cities);
    const Learning learning = sq::compose::learn_chain(con, input, steps, memory);
    REQUIRE(learning.values.size() == 3);

    // Each step learned alone on the earlier steps' applied output, written
    // to a table, learns what the chain learned for it.
    for (std::size_t at = 0; at < steps.size(); ++at) {
        INFO("step " << at + 1);
        const auto before = std::span<const sq::step::Step *const>(steps).first(at);
        std::string source(cities);
        if (at > 0) {
            const auto statement = sq::compose::apply_chain(
                con, input, before, std::span<const Values>(learning.values).first(at));
            const std::string table = "written_" + std::to_string(at);
            REQUIRE_FALSE(con.Query("CREATE TABLE " + table + " AS " +
                                    sq::compose::apply_sql(*statement, con))
                              ->HasError());
            source = "SELECT * FROM " + table;
        }
        const Input written = sq::compose::input(con, source);
        const std::array<const sq::step::Step *, 1> alone{steps.at(at)};
        const Learning one = sq::compose::learn_chain(con, written, alone, memory);
        REQUIRE(one.values.size() == 1);
        CHECK(one.values.front().size() == learning.values.at(at).size());
        for (std::size_t column = 0; column < one.values.front().size(); ++column) {
            const auto &mine = one.values.front().at(column);
            const auto &chained = learning.values.at(at).at(column);
            CHECK(mine.column == chained.column);
            REQUIRE(mine.values.size() == chained.values.size());
            for (std::size_t value = 0; value < mine.values.size(); ++value) {
                CHECK(mine.values.at(value).first == chained.values.at(value).first);
                CHECK(mine.values.at(value).second == chained.values.at(value).second);
            }
        }
    }
}

TEST_CASE("a step whose kind differs on the real columns waits for a run", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // Inspected static on `a`, odd needs b's mean itself: in the run it
    // learns in it is not applied, and the mean of a after it waits a run
    // rather than learn from a not yet centred.
    const Odd odd;
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"a"});
    const std::vector<const sq::step::Step *> steps{&odd, &centre};
    const auto [learning, statements] =
        learn_logged(con, "SELECT * FROM (VALUES (1.0, 10.0), (3.0, 30.0)) t(a, b)", steps);
    CHECK(statements == 2);
    CHECK(learning.runs.count == 2);
    CHECK(learning.runs.steps.at(0).learn_run == 0);
    CHECK(learning.runs.steps.at(0).apply_run == 1);
    CHECK(learning.runs.steps.at(1).learn_run == 1);
    CHECK(learned_value(learning.values.at(0), "a", "mean") == duckdb::Value::DOUBLE(2.0));
    CHECK(learned_value(learning.values.at(0), "b", "mean") == duckdb::Value::DOUBLE(20.0));
    // a - 2 is [-1, 1].
    CHECK(learned_value(learning.values.at(1), "a", "mean") == duckdb::Value::DOUBLE(0.0));
}

TEST_CASE("a step that learned needing its values gets them when a later run applies it",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // odd learns in run 0 beside the encoder, nothing there reading it, and
    // needs b's mean itself; the centre, reading every column, waits for the
    // encoder, so run 1 applies odd from what it learned, with its values.
    const Categories encode("city");
    const Odd odd(std::vector<std::string>{"a", "b"});
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> steps{&encode, &odd, &centre};
    const auto [learning, statements] = learn_logged(
        con, "SELECT * FROM (VALUES ('oslo', 1.0, 10.0), ('rome', 3.0, 50.0)) t(city, a, b)",
        steps);
    CHECK(statements == 2);
    CHECK(learning.runs.steps.at(1).learn_run == 0);
    CHECK(learning.runs.steps.at(2).learn_run == 1);
    CHECK(learned_value(learning.values.at(1), "b", "mean") == duckdb::Value::DOUBLE(30.0));
    // b - 30 is [-20, 20].
    CHECK(learned_value(learning.values.at(2), "b", "mean") == duckdb::Value::DOUBLE(0.0));
}

TEST_CASE("a step that would read other columns once the chain applies learns again",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // The encoder says it creates text, and creates numbers: the planner lets
    // the numeric step learn beside it, and once the encoder applies the
    // numeric step reads its columns too, so it learns again, on them.
    const Categories encode("city", duckdb::LogicalType::VARCHAR);
    const Learner centre("centre", {{"mean", mean_of}}, sq::select::Selector::numeric());
    const std::vector<const sq::step::Step *> steps{&encode, &centre};
    const auto [learning, statements] = learn_logged(con, cities, steps);
    CHECK(statements == 2);
    CHECK(learning.runs.count == 2);
    CHECK(learning.runs.steps.at(1).learn_run == 1);
    const Values &means = learning.values.at(1);
    REQUIRE(means.size() == 4);
    CHECK(learned_value(means, "city_oslo", "mean") == duckdb::Value::DOUBLE(0.5));
    CHECK(learned_value(means, "x", "mean") == duckdb::Value::DOUBLE(4.0));
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
