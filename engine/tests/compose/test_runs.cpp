/// @file
/// A chain learned in runs (spec §4.4, ADR 0074): one statement a run, run
/// *r* reading the input with the steps of earlier runs applied with their
/// real values, a dynamic step's `to_apply` called only with them, and each
/// read of the data inside a run reported as a pass with its reason (ADR
/// 0078).
#include "compose/compose.hpp"
#include "compose/plan.hpp"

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

/// What a `Rewrite` step declares, true or not.
struct Says {
    std::optional<duckdb::LogicalType> creates;
    bool keeps_inputs = false;
    /// Whether `keeps_inputs` is stated (else left unset, the planner's
    /// guess).
    bool states_keeps_inputs = true;
    bool keep = false;
    bool copies_inputs = false;
    /// The output's label: "" writes the column back, or with `keep`
    /// names it `<x>_copy`.
    std::string label;
    /// The type it says it writes a column back or copies it as; the
    /// column's own when nothing.
    std::optional<duckdb::LogicalType> kept;
    /// A column it makes a second output of, labelled `more`.
    std::string more_on;
    /// A column it makes no output of.
    std::string none_on;
};

/// A dynamic step reading the columns named: it learns each one's largest
/// value and returns the column cast to a type, under the column's own name
/// (the label ""), or with `keep` beside it as `<x>_copy`, or under a label;
/// on one column a second output, on one none. What it declares is given, so
/// it may lie.
class Rewrite final : public sq::step::Step {
public:
    Rewrite(std::vector<std::string> columns, duckdb::LogicalType makes, Says says)
        : columns_(std::move(columns)), makes_(std::move(makes)), says_(std::move(says)) {}

    Rewrite(std::string column, duckdb::LogicalType makes, Says says)
        : Rewrite(std::vector<std::string>{std::move(column)}, std::move(makes), std::move(says)) {}

    [[nodiscard]] std::string name() const override { return "rewrite"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return columns_;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "high", .aggregate = agg_of("max", sq::expr::column(x.name))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        std::vector<Output> outputs;
        if (x.name == says_.none_on) {
            return outputs;
        }
        outputs.push_back({.label = says_.keep && says_.label.empty() ? "copy" : says_.label,
                           .expression = duckdb::make_uniq<duckdb::CastExpression>(
                               makes_, sq::expr::column(x.name))});
        if (x.name == says_.more_on) {
            outputs.push_back({.label = "more",
                               .expression = duckdb::make_uniq<duckdb::CastExpression>(
                                   makes_, sq::expr::column(x.name))});
        }
        return outputs;
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<Kind> declared() const override { return Kind::dynamic; }

    [[nodiscard]] std::optional<duckdb::LogicalType> creates() const override {
        return says_.creates;
    }

    [[nodiscard]] bool keeps_inputs() const override { return says_.keeps_inputs; }

    [[nodiscard]] bool declares_keeps_inputs() const override { return says_.states_keeps_inputs; }

    [[nodiscard]] bool keep() const override { return says_.keep; }

    [[nodiscard]] bool copies_inputs() const override { return says_.copies_inputs; }

    [[nodiscard]] duckdb::LogicalType kept_type(const Field &x) const override {
        return says_.kept.value_or(x.type);
    }

    [[nodiscard]] bool built_in() const override { return false; }

private:
    std::vector<std::string> columns_;
    duckdb::LogicalType makes_;
    Says says_;
};

/// Learn a chain whose first step lies about what it makes, and return the
/// refusal: a StepError naming that step at position 1.
/// @param con The connection.
/// @param sql The input.
/// @param steps The chain.
/// @return The refusal's what, Why and Fix, one line each.
std::string refused(duckdb::Connection &con, std::string_view sql,
                    std::span<const sq::step::Step *const> steps) {
    const Input input = sq::compose::input(con, sql);
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
    } catch (const sq::core::StepError &error) {
        CHECK(error.position() == 1);
        return std::string(error.what()) + "\n" + error.why() + "\n" + error.fix();
    }
    FAIL("the chain learned");
    return "";
}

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

/// sqlearn's tests check built-in steps' declarations: the release build
/// they run does not by itself.
const bool built_ins_checked = (sq::compose::check_built_ins(true), true);

/// The same data, its number a DOUBLE.
constexpr std::string_view doubles =
    "SELECT * FROM (VALUES ('oslo', 1.0::DOUBLE), ('rome', 2.0), ('oslo', 4.0), ('bern', 9.0)) "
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

TEST_CASE("a built-in dynamic step making columns of a type it does not declare",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // The encoder (built in, as a C++ step is unless it says otherwise) says
    // it creates text and creates numbers: a numeric step after it is
    // planned beside it on what it says (#126 G3).
    const Categories encode("city", duckdb::LogicalType::VARCHAR);
    const Learner centre("centre", {{"mean", mean_of}}, sq::select::Selector::numeric());
    const std::vector<const sq::step::Step *> steps{&encode, &centre};
    // Checked (sqlearn's tests, a build without NDEBUG): raised as sqlearn's
    // bug.
    const Input input = sq::compose::input(con, cities);
    Inspections memory;
    try {
        (void)sq::compose::learn_chain(con, input, steps, memory);
        FAIL("the chain learned");
    } catch (const sq::core::StepError &error) {
        FAIL("a built-in step's lie raised as the user's: " << error.what());
    } catch (const sq::core::Error &error) {
        CHECK(std::string(error.what()) ==
              "categories (step 1) made the column 'city_bern' of type DOUBLE, but declares "
              "that it creates VARCHAR. It is a built-in step (categories).");
        CHECK(error.why() == "this is sqlearn's bug, not a mistake in your pipeline.");
        CHECK(error.fix().ends_with(" with the call: categories."));
    }

    // Unchecked (a release build, the user's): never an error. The numeric
    // step learns again once the encoder applies, on its columns too, so its
    // values are those learned step by step (ADR 0074).
    sq::compose::check_built_ins(false);
    const auto [learning, statements] = learn_logged(con, cities, steps);
    sq::compose::check_built_ins(true);
    CHECK(statements == 2);
    CHECK(learning.runs.steps.at(1).learn_run == 1);
    const Values &means = learning.values.at(1);
    REQUIRE(means.size() == 4);
    CHECK(learned_value(means, "city_oslo", "mean") == duckdb::Value::DOUBLE(0.5));
    CHECK(learned_value(means, "x", "mean") == duckdb::Value::DOUBLE(4.0));
}

TEST_CASE("a dynamic step's declared type is compared as a type, never as text",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // DECIMAL(18,3) and DECIMAL(38,10) are two types; DOUBLE declared is
    // DOUBLE made, whatever its spelling was.
    const Rewrite wide("x", duckdb::LogicalType::DECIMAL(18, 3),
                       {.creates = duckdb::LogicalType::DECIMAL(38, 10),
                        .keeps_inputs = false,
                        .states_keeps_inputs = false,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> steps{&wide, &centre};
    CHECK(
        refused(con, doubles, steps)
            .starts_with(
                "rewrite (step 1) made the column 'x' of type DECIMAL(18,3), but declares that it "
                "creates DECIMAL(38,10).\n"));
}

TEST_CASE("a dynamic step writing back a column while it says keeps_inputs is false is refused",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // It says x is gone once it applies, and writes x back (#126 G4).
    const Rewrite back("x", duckdb::LogicalType::DOUBLE,
                       {.creates = {},
                        .keeps_inputs = false,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&back, &centre};
    CHECK(refused(con, doubles, steps) ==
          "rewrite (step 1) writes the column 'x' back under its own name, but declares "
          "keeps_inputs = False.\n"
          "the planner takes each column a dynamic step reads as gone once it applies when it "
          "declares keeps_inputs = False: it declared False and made 'x' again, of type "
          "DOUBLE.\n"
          "declare keeps_inputs = True when it writes each column it reads back, of that "
          "column's type; otherwise leave keeps_inputs unset, or give the output a label of "
          "its own.");
}

TEST_CASE("a dynamic step with keeps_inputs unset may write a column back as one it creates",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // Unset is no statement: x written back is one of the columns it
    // creates, of the type it declares; centred after it, x * 1 is [1, 2,
    // 4, 9], mean 4.
    const Rewrite back("x", duckdb::LogicalType::DOUBLE,
                       {.creates = duckdb::LogicalType::DOUBLE,
                        .keeps_inputs = false,
                        .states_keeps_inputs = false,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    const std::vector<const sq::step::Step *> steps{&back, &centre};
    const auto [learning, statements] = learn_logged(con, doubles, steps);
    CHECK(statements == 2);
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(4.0));

    // Of another type than it declares, it is refused as any created column.
    const Rewrite text("x", duckdb::LogicalType::VARCHAR,
                       {.creates = duckdb::LogicalType::DOUBLE,
                        .keeps_inputs = false,
                        .states_keeps_inputs = false,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> lying{&text, &centre};
    CHECK(refused(con, doubles, lying)
              .starts_with("rewrite (step 1) made the column 'x' of type VARCHAR, but declares "
                           "that it creates "
                           "DOUBLE.\n"));
}

TEST_CASE("a dynamic step saying keeps_inputs is true must write each column back as it was",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    // Truthful: x back as DOUBLE, the centre learning in the run after.
    const Rewrite same("x", duckdb::LogicalType::DOUBLE,
                       {.creates = {},
                        .keeps_inputs = true,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> truthful{&same, &centre};
    const auto [learning, statements] = learn_logged(con, doubles, truthful);
    CHECK(statements == 2);
    CHECK(learning.runs.count == 2);
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(4.0));

    // Back as another type: the planner had it of its own type.
    const Rewrite text("x", duckdb::LogicalType::VARCHAR,
                       {.creates = {},
                        .keeps_inputs = true,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> retyped{&text, &centre};
    CHECK(refused(con, doubles, retyped) ==
          "rewrite (step 1) declares keeps_inputs = True, but wrote the column 'x' back as "
          "VARCHAR, not DOUBLE.\n"
          "the planner takes each column a dynamic step reads as written back under its own "
          "name, of the type it keeps, when it declares keeps_inputs = True: it declared True "
          "and 'x' came back VARCHAR, not DOUBLE.\n"
          "write 'x' back as DOUBLE, or leave keeps_inputs unset so it counts as one of the "
          "columns it creates.");

    // Not back at all: its output is labelled, so x is gone, x_flag made.
    const Rewrite gone("x", duckdb::LogicalType::DOUBLE,
                       {.creates = {},
                        .keeps_inputs = true,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "flag",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> missing{&gone, &centre};
    CHECK(refused(con, doubles, missing) ==
          "rewrite (step 1) declares keeps_inputs = True, but did not write the column 'x' "
          "back.\n"
          "the planner takes each column a dynamic step reads as written back under its own "
          "name, of the type it keeps, when it declares keeps_inputs = True: it declared True "
          "and 'x' is gone after it.\n"
          "declare keeps_inputs = False, or return the column under its own name (the label "
          "\"\").");
}

TEST_CASE("a dynamic step saying copies_inputs must make a copy of each column it reads",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Learner centre("centre", {{"mean", mean_of}});
    // Truthful: with keep, x_copy is x as DOUBLE; centred after it, its mean
    // is 4.
    const Rewrite copy("x", duckdb::LogicalType::DOUBLE,
                       {.creates = duckdb::LogicalType::INTEGER,
                        .keeps_inputs = false,
                        .states_keeps_inputs = true,
                        .keep = true,
                        .copies_inputs = true,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const Learner after("centre", {{"mean", mean_of}}, sq::select::Selector::numeric());
    const std::vector<const sq::step::Step *> truthful{&copy, &after};
    const auto [learning, statements] = learn_logged(con, doubles, truthful);
    CHECK(statements == 2);
    CHECK(learned_value(learning.values.at(1), "x_copy", "mean") == duckdb::Value::DOUBLE(4.0));

    // Its one new column is text, the type it creates: no copy of x.
    const Rewrite none("x", duckdb::LogicalType::VARCHAR,
                       {.creates = duckdb::LogicalType::VARCHAR,
                        .keeps_inputs = false,
                        .states_keeps_inputs = true,
                        .keep = true,
                        .copies_inputs = true,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> lying{&none, &centre};
    CHECK(refused(con, doubles, lying) ==
          "rewrite (step 1) declares copies_inputs = True, but made no copy of the column 'x', "
          "of type DOUBLE.\n"
          "the planner takes a dynamic step with keep to make a copy of each column it reads, "
          "of the type it keeps, when it declares copies_inputs = True: it declared True and "
          "made no new column of type DOUBLE from 'x'.\n"
          "declare copies_inputs = False, or make the copy.");

    // A copy it does not declare is a column of another type than it creates.
    const Rewrite hidden("x", duckdb::LogicalType::DOUBLE,
                         {.creates = duckdb::LogicalType::INTEGER,
                          .keeps_inputs = false,
                          .states_keeps_inputs = true,
                          .keep = true,
                          .copies_inputs = false,
                          .label = "",
                          .kept = {},
                          .more_on = "",
                          .none_on = ""});
    const std::vector<const sq::step::Step *> undeclared{&hidden, &centre};
    CHECK(refused(con, doubles, undeclared) ==
          "rewrite (step 1) made the column 'x_copy' of type DOUBLE, but declares that it "
          "creates INTEGER.\n"
          "the planner chooses which later steps read a dynamic step's columns by the type it "
          "declares in creates: it declared INTEGER and made DOUBLE.\n"
          "declare creates as DOUBLE, the type it makes, or leave creates unset so its columns "
          "may be of any type. If it is a copy of a column it reads, declare copies_inputs = "
          "True.");
}

TEST_CASE("a step may say the type it writes a column back as", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Learner centre("centre", {{"mean", mean_of}}, std::vector<std::string>{"x"});
    // x is DECIMAL(2,1) and comes back DOUBLE, as the imputer's numeric
    // fills do: said so, it learns, the centre on x as DOUBLE, mean 4.
    const Rewrite said("x", duckdb::LogicalType::DOUBLE,
                       {.creates = {},
                        .keeps_inputs = true,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = duckdb::LogicalType::DOUBLE,
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> truthful{&said, &centre};
    const auto [learning, statements] = learn_logged(con, cities, truthful);
    CHECK(statements == 2);
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(4.0));

    // Not said: the column's own type, DECIMAL(2,1), is expected.
    const Rewrite unsaid("x", duckdb::LogicalType::DOUBLE,
                         {.creates = {},
                          .keeps_inputs = true,
                          .states_keeps_inputs = true,
                          .keep = false,
                          .copies_inputs = false,
                          .label = "",
                          .kept = {},
                          .more_on = "",
                          .none_on = ""});
    const std::vector<const sq::step::Step *> lying{&unsaid, &centre};
    CHECK(refused(con, cities, lying)
              .starts_with(
                  "rewrite (step 1) declares keeps_inputs = True, but wrote the column 'x' back as "
                  "DOUBLE, not DECIMAL(2,1).\n"));
}

TEST_CASE("a copy is looked for among the outputs of its own column", "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // x gives two DOUBLE outputs, y none: two DOUBLE columns made, but no
    // copy of y among y's outputs.
    const Rewrite partial(std::vector<std::string>{"x", "y"}, duckdb::LogicalType::DOUBLE,
                          {.creates = {},
                           .keeps_inputs = false,
                           .states_keeps_inputs = true,
                           .keep = true,
                           .copies_inputs = true,
                           .label = "",
                           .kept = {},
                           .more_on = "x",
                           .none_on = "y"});
    const Learner centre("centre", {{"mean", mean_of}});
    const std::vector<const sq::step::Step *> steps{&partial, &centre};
    CHECK(
        refused(con, "SELECT * FROM (VALUES (1.0::DOUBLE, 2.0::DOUBLE), (3.0, 4.0)) t(x, y)", steps)
            .starts_with("rewrite (step 1) declares copies_inputs = True, but made no copy "
                         "of the column 'y', of type DOUBLE.\n"));
}

TEST_CASE("each output is the column's it comes from, two read columns side by side",
          "[compose][runs]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    constexpr std::string_view pair =
        "SELECT * FROM (VALUES (1.0::DOUBLE, 2.0::DOUBLE), (3.0, 6.0)) t(x, y)";
    const Learner centre("centre", {{"mean", mean_of}});
    // Both written back as they were: true, so it learns; x mean 2, y 4.
    const Rewrite back(std::vector<std::string>{"x", "y"}, duckdb::LogicalType::DOUBLE,
                       {.creates = {},
                        .keeps_inputs = true,
                        .states_keeps_inputs = true,
                        .keep = false,
                        .copies_inputs = false,
                        .label = "",
                        .kept = {},
                        .more_on = "",
                        .none_on = ""});
    const std::vector<const sq::step::Step *> written{&back, &centre};
    const auto [learning, statements] = learn_logged(con, pair, written);
    CHECK(statements == 2);
    CHECK(learned_value(learning.values.at(1), "x", "mean") == duckdb::Value::DOUBLE(2.0));
    CHECK(learned_value(learning.values.at(1), "y", "mean") == duckdb::Value::DOUBLE(4.0));

    // x written back with a second output, y given none: y is the one not
    // written back, though the outputs reach it in a row.
    const Rewrite uneven(std::vector<std::string>{"x", "y"}, duckdb::LogicalType::DOUBLE,
                         {.creates = duckdb::LogicalType::DOUBLE,
                          .keeps_inputs = true,
                          .states_keeps_inputs = true,
                          .keep = false,
                          .copies_inputs = false,
                          .label = "",
                          .kept = {},
                          .more_on = "x",
                          .none_on = "y"});
    const std::vector<const sq::step::Step *> lying{&uneven, &centre};
    CHECK(refused(con, pair, lying)
              .starts_with(
                  "rewrite (step 1) declares keeps_inputs = True, but did not write the column 'y' "
                  "back.\n"));
}

TEST_CASE("a stage reading the data inside a union is a level deeper than the data",
          "[compose][runs][depth]") {
    // The modes of x and y are learned in one stage, a union of one branch
    // each, every branch reading the input: source 1, the modes' stage 2,
    // l01 (source and the modes' stage) 4, and DuckDB's two levels beyond: 6.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(
        con, "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE), (2.0, 20.0)) t(x, y)");
    Inspections memory;
    const Learner modes("modes", {{"mode", [](const Field &x) {
                                       return agg_of("mode", sq::expr::column(x.name));
                                   }}});
    const std::vector<const sq::step::Step *> steps{&modes};
    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    CHECK(sq::compose::depth_of(*statement) == 6);
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
