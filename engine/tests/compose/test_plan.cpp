/// @file
/// The planner's runs on a graph of columns (spec §4.4, ADR 0074): each step
/// in the earliest run its own inputs allow, a run split only where a dynamic
/// step's learned values decide the columns a later step reads, or the output
/// needs them. The steps here declare themselves (but one, inspected), so no
/// DuckDB is needed, only the schema; a property checks generated chains
/// against the rule written once below.
#include "compose/plan.hpp"

#include "compose/compose.hpp"
#include "core/error.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"

#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <array>
#include <cstddef>
#include <deque>
#include <exception>
#include <iterator>
// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers)

namespace {

using sq::compose::Inspections;
using sq::compose::plan_runs;
using sq::compose::Runs;
using sq::select::Selector;
using sq::step::Applied;
using sq::step::Field;
using sq::step::Kind;
using sq::step::Learned;
using sq::step::Learns;
using sq::step::Output;
using sq::step::Schema;

/// What a test step's `to_apply` gives.
enum class Gives : unsigned char {
    expression,     ///< One expression: the column itself.
    outputs,        ///< Two outputs, labelled `low` and `high`.
    stops,          ///< A stop the bindings raise for Python's KeyboardInterrupt.
    casts,          ///< The column cast to VARCHAR.
    category,       ///< One output, the empty category: `<column>_`.
    qualified,      ///< The column qualified by its own name (`age.age`, a struct's field).
    raises,         ///< Its own code raises, on a column of a known type alone.
    raises_untyped, ///< Its own code raises, on a column of a type not known alone.
};

/// Return whether a column, as `to_apply` is shown it, is of a type the
/// planner does not know (shown as SQLNULL).
/// @param x The column.
/// @return Whether it is.
bool untyped(const Field &x) {
    return x.type == duckdb::LogicalType::SQLNULL;
}

/// A test step: its kind, its `cols` and its declarations as it is told.
struct Spec {
    std::string name = "step";
    std::optional<Kind> declared = Kind::stable;
    std::optional<Selector> cols;
    std::optional<duckdb::LogicalType> creates;
    bool keep = false;
    bool keeps_inputs = false;
    bool copies_inputs = false;
    /// Whether `inputs` is stopped, as by Python's KeyboardInterrupt.
    bool inputs_stop = false;
    Gives gives = Gives::expression;
    std::optional<std::string> identity;
};

/// A step planned as its `Spec` says, learning one value a column.
class Fake final : public sq::step::Step {
public:
    explicit Fake(Spec spec) : spec_(std::move(spec)) {}

    [[nodiscard]] std::string name() const override { return spec_.name; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        if (spec_.inputs_stop) {
            throw sq::core::Stop(std::make_exception_ptr(std::runtime_error("interrupted")));
        }
        if (spec_.cols) {
            return spec_.cols->resolve(sq::step::selectable(schema));
        }
        std::vector<std::string> out;
        out.reserve(schema.size());
        for (const Field &field : schema) {
            out.push_back(field.name);
        }
        return out;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        std::vector<sq::expr::Tree> args;
        args.push_back(sq::expr::column(x.name));
        learns.push_back({.name = "low", .aggregate = sq::expr::call("min", std::move(args))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned["low"];
        ++calls_;
        switch (spec_.gives) {
        case Gives::expression:
            break;
        case Gives::outputs: {
            std::vector<Output> outputs;
            outputs.push_back({.label = "low", .expression = sq::expr::column(x.name)});
            outputs.push_back({.label = "high", .expression = sq::expr::column(x.name)});
            return outputs;
        }
        case Gives::category: {
            std::vector<Output> outputs;
            outputs.push_back(
                {.label = "", .expression = sq::expr::column(x.name), .category = true});
            return outputs;
        }
        case Gives::stops:
            throw sq::core::Stop(std::make_exception_ptr(std::runtime_error("interrupted")));
        case Gives::casts:
            return duckdb::make_uniq<duckdb::CastExpression>(duckdb::LogicalType::VARCHAR,
                                                             sq::expr::column(x.name));
        case Gives::qualified:
            return duckdb::make_uniq<duckdb::ColumnRefExpression>(duckdb::Identifier(x.name),
                                                                  duckdb::Identifier(x.name));
        case Gives::raises:
        case Gives::raises_untyped:
            if (untyped(x) == (spec_.gives == Gives::raises_untyped)) {
                throw sq::step::Raised("to_apply", "ValueError", "no", nullptr);
            }
            break;
        }
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] bool keep() const override { return spec_.keep; }

    [[nodiscard]] std::optional<Kind> declared() const override { return spec_.declared; }

    [[nodiscard]] std::optional<duckdb::LogicalType> creates() const override {
        return spec_.creates;
    }

    [[nodiscard]] bool keeps_inputs() const override { return spec_.keeps_inputs; }

    [[nodiscard]] bool copies_inputs() const override { return spec_.copies_inputs; }

    [[nodiscard]] std::optional<std::string> identity() const override { return spec_.identity; }

    [[nodiscard]] std::optional<Selector> cols() const override { return spec_.cols; }

    /// Return how many times `to_apply` was called.
    [[nodiscard]] std::size_t calls() const { return calls_; }

private:
    Spec spec_;
    mutable std::size_t calls_ = 0;
};

/// Return a static step reading `cols`.
/// @param cols Its selector, or nothing for every column.
/// @return Its spec.
Spec stable(std::optional<Selector> cols) {
    Spec spec;
    spec.name = "stable";
    spec.declared = Kind::stable;
    spec.cols = std::move(cols);
    return spec;
}

/// Return a dynamic step reading `cols` and creating columns of a type.
/// @param cols Its selector, or nothing for every column.
/// @param creates The type of the columns it creates, or nothing for any.
/// @return Its spec.
Spec dynamic(std::optional<Selector> cols, std::optional<duckdb::LogicalType> creates) {
    Spec spec;
    spec.name = "dynamic";
    spec.declared = Kind::dynamic;
    spec.cols = std::move(cols);
    spec.creates = std::move(creates);
    return spec;
}

/// Return a selector of one name.
/// @param name The name.
/// @return `cols(name)`.
Selector named(const std::string &name) {
    return Selector::cols({name});
}

/// The input every test plans over: `age` and `income` DOUBLE, `city` and
/// `town` VARCHAR.
/// A database of a test's own, for the inspections' binding.
class Connected {
public:
    /// Return its connection's context.
    [[nodiscard]] duckdb::ClientContext &context() const { return *con_.context; }

private:
    duckdb::DuckDB db_{nullptr};
    mutable duckdb::Connection con_{db_};
};

Schema input() {
    return {{.name = "age", .type = duckdb::LogicalType::DOUBLE},
            {.name = "income", .type = duckdb::LogicalType::DOUBLE},
            {.name = "city", .type = duckdb::LogicalType::VARCHAR},
            {.name = "town", .type = duckdb::LogicalType::VARCHAR}};
}

/// Plan steps over the input, with a memory of its own.
/// @param specs The steps' specs, in order.
/// @return Their runs.
Runs plan(const std::vector<Spec> &specs) {
    const Connected connected;
    // Steps neither move nor copy: a deque keeps each where it was made.
    std::deque<Fake> steps;
    std::vector<const sq::step::Step *> chain;
    chain.reserve(specs.size());
    for (const Spec &spec : specs) {
        chain.push_back(&steps.emplace_back(spec));
    }
    Inspections memory;
    return plan_runs(input(), chain, memory, connected.context());
}

/// Return each step's learn run.
/// @param runs The runs.
/// @return The learn runs, in chain order.
std::vector<int> learn_runs(const Runs &runs) {
    std::vector<int> out;
    out.reserve(runs.steps.size());
    for (const auto &step : runs.steps) {
        out.push_back(step.learn_run);
    }
    return out;
}

/// Return each step's apply run.
/// @param runs The runs.
/// @return The apply runs, in chain order.
std::vector<int> apply_runs(const Runs &runs) {
    std::vector<int> out;
    out.reserve(runs.steps.size());
    for (const auto &step : runs.steps) {
        out.push_back(step.apply_run);
    }
    return out;
}

} // namespace

TEST_CASE("a chain of static steps is one run", "[compose][plan]") {
    const auto runs = plan({stable(named("age")), stable(Selector::numeric()), stable({})});
    CHECK(learn_runs(runs) == std::vector{0, 0, 0});
    CHECK(apply_runs(runs) == std::vector{0, 0, 0});
    CHECK(runs.feed_run == 0);
    CHECK(runs.count == 1);
    // Each reads what the steps before it wrote: the scaler of every numeric
    // column reads `age`, the step with no cols every step before it.
    CHECK(runs.steps.at(1).depends_on == std::vector{0});
    CHECK(runs.steps.at(2).depends_on == std::vector{0, 1});
}

TEST_CASE("a dynamic step alone learns in one run, its output in the next", "[compose][plan]") {
    const auto runs = plan({dynamic(named("city"), duckdb::LogicalType::INTEGER)});
    // It learns in one run; its columns are ready in the run after, which an
    // apply builds after learning anyway (spec §4.4, "A step alone").
    CHECK(learn_runs(runs) == std::vector{0});
    CHECK(apply_runs(runs) == std::vector{1});
    CHECK(runs.steps.front().kind == Kind::dynamic);
    CHECK(runs.feed_run == 1);
    CHECK(runs.count == 2);
}

TEST_CASE("a static step after a dynamic step on another column shares its run",
          "[compose][plan]") {
    const auto runs =
        plan({dynamic(named("city"), duckdb::LogicalType::INTEGER), stable(named("age"))});
    CHECK(learn_runs(runs) == std::vector{0, 0});
    CHECK(apply_runs(runs) == std::vector{1, 0});
    CHECK(runs.steps.at(1).depends_on.empty());
    // The output needs the encoder's columns.
    CHECK(runs.count == 2);
}

TEST_CASE("a step with no cols after a dynamic step waits one run", "[compose][plan]") {
    const auto runs =
        plan({dynamic(named("city"), duckdb::LogicalType::INTEGER), stable(std::nullopt)});
    CHECK(learn_runs(runs) == std::vector{0, 1});
    CHECK(apply_runs(runs) == std::vector{1, 1});
    CHECK(runs.steps.at(1).depends_on == std::vector{0});
    CHECK(runs.count == 2);
}

TEST_CASE("independent dynamic steps share a run", "[compose][plan]") {
    // Two encoders, then a scaler of the integer columns they create.
    const auto runs =
        plan({dynamic(named("city"), duckdb::LogicalType::INTEGER),
              dynamic(named("town"), duckdb::LogicalType::INTEGER), stable(Selector::numeric())});
    CHECK(learn_runs(runs) == std::vector{0, 0, 1});
    CHECK(apply_runs(runs) == std::vector{1, 1, 1});
    CHECK(runs.steps.at(1).depends_on.empty());
    CHECK(runs.steps.at(2).depends_on == std::vector{0, 1});
    CHECK(runs.count == 2);
}

TEST_CASE("a chain of dependent dynamic steps takes a run each", "[compose][plan]") {
    // Each creates text columns the next encodes.
    const auto runs = plan({dynamic(named("city"), duckdb::LogicalType::VARCHAR),
                            dynamic(Selector::string(), duckdb::LogicalType::VARCHAR),
                            dynamic(Selector::string(), duckdb::LogicalType::INTEGER)});
    CHECK(learn_runs(runs) == std::vector{0, 1, 2});
    CHECK(apply_runs(runs) == std::vector{1, 2, 3});
    CHECK(runs.steps.at(2).depends_on == std::vector{0, 1});
    CHECK(runs.count == 4);
}

TEST_CASE("a selector that cannot match the created type does not wait", "[compose][plan]") {
    const auto runs =
        plan({dynamic(named("city"), duckdb::LogicalType::INTEGER), stable(Selector::string())});
    // The text selector reads `town` alone: the encoder's integers cannot be
    // text. It depends on the encoder all the same, which took away `city`,
    // a text column it would have read.
    CHECK(learn_runs(runs) == std::vector{0, 0});
    CHECK(runs.steps.at(1).depends_on == std::vector{0});
    // Of any type, they might be.
    const auto any = plan({dynamic(named("city"), std::nullopt), stable(Selector::string())});
    CHECK(learn_runs(any) == std::vector{0, 1});
}

TEST_CASE("a list of names waits only when a name it asks is not known", "[compose][plan]") {
    const auto known = plan({dynamic(named("city"), duckdb::LogicalType::INTEGER),
                             stable(Selector::cols({"age", "town"}))});
    CHECK(learn_runs(known) == std::vector{0, 0});
    // `city_red` may be one the encoder creates.
    const auto unknown = plan({dynamic(named("city"), duckdb::LogicalType::INTEGER),
                               stable(Selector::cols({"age", "city_red"}))});
    CHECK(learn_runs(unknown) == std::vector{0, 1});
    CHECK(unknown.steps.at(1).depends_on == std::vector{0});
}

TEST_CASE("keeps_inputs makes a later reader of the input wait", "[compose][plan]") {
    Spec indicator = dynamic(named("age"), duckdb::LogicalType::BOOLEAN);
    indicator.keeps_inputs = true;
    const auto runs = plan({indicator, stable(named("age")), stable(named("income"))});
    // `age` is written again once the indicator learns; `income` is not.
    CHECK(learn_runs(runs) == std::vector{0, 1, 0});
    CHECK(runs.steps.at(1).depends_on == std::vector{0});
    CHECK(runs.steps.at(2).depends_on.empty());
    CHECK(runs.count == 2);
}

TEST_CASE("copies_inputs with keep adds a copy of the input's type", "[compose][plan]") {
    Spec copier = dynamic(named("age"), duckdb::LogicalType::BOOLEAN);
    copier.keep = true;
    copier.copies_inputs = true;
    // The numeric scaler reads the copy, a DOUBLE of a name not known yet;
    // without it, only the kept `age` and the BOOLEAN columns, never numeric.
    const auto runs = plan({copier, stable(Selector::numeric())});
    CHECK(learn_runs(runs) == std::vector{0, 1});
    Spec plain = dynamic(named("age"), duckdb::LogicalType::BOOLEAN);
    plain.keep = true;
    const auto without = plan({plain, stable(Selector::numeric())});
    CHECK(learn_runs(without) == std::vector{0, 0});
    // A text selector waits for neither.
    const auto text = plan({copier, stable(Selector::string())});
    CHECK(learn_runs(text) == std::vector{0, 0});
}

TEST_CASE("the indicator's declarations with keep: the input kept, its copy awaited",
          "[compose][plan]") {
    // The imputer's indicator with keep and a value: keeps_inputs, keep and
    // copies_inputs together. The kept `age` passes on as it was, so a
    // reader of it by name does not wait; the filled copy, a DOUBLE of a
    // name not known yet, makes a numeric reader wait.
    Spec indicator = dynamic(named("age"), duckdb::LogicalType::BOOLEAN);
    indicator.keeps_inputs = true;
    indicator.keep = true;
    indicator.copies_inputs = true;
    CHECK(learn_runs(plan({indicator, stable(named("age"))})) == std::vector{0, 0});
    CHECK(learn_runs(plan({indicator, stable(Selector::numeric())})) == std::vector{0, 1});
    // Without the copy (keep and no value), neither waits.
    Spec flag = indicator;
    flag.copies_inputs = false;
    CHECK(learn_runs(plan({flag, stable(named("age"))})) == std::vector{0, 0});
    CHECK(learn_runs(plan({flag, stable(Selector::numeric())})) == std::vector{0, 0});
}

TEST_CASE("a static step's created column is known by its name", "[compose][plan]") {
    // The columns `keep` adds, `age_scale` then `age_scale_2`, and the
    // labelled outputs `age_low` and `age_high` are named as the compositor
    // names them, so a later reader of them does not wait for the encoder.
    Spec kept = stable(named("age"));
    kept.name = "scale";
    kept.keep = true;
    Spec split = stable(named("age"));
    split.gives = Gives::outputs;
    split.creates = duckdb::LogicalType::DOUBLE;
    const auto runs = plan({kept, kept, split, dynamic(named("city"), duckdb::LogicalType::INTEGER),
                            stable(Selector::cols({"age_scale_2", "age_low", "age_high"}))});
    CHECK(learn_runs(runs) == std::vector{0, 0, 0, 0, 0});
    CHECK(runs.steps.at(4).depends_on == std::vector{1, 2});
    // Created while an unknown group reaches the step, which may hold any
    // name, they are not known by name: a reader waits.
    const auto after = plan({dynamic(named("city"), duckdb::LogicalType::INTEGER), split,
                             stable(Selector::cols({"age_low"}))});
    CHECK(learn_runs(after) == std::vector{0, 0, 1});
    // Of no type declared, they are known by name, of any type: a text
    // selector reads them, and the city the encoder took away.
    split.creates = std::nullopt;
    const auto untyped = plan({split, dynamic(named("city"), duckdb::LogicalType::INTEGER),
                               stable(Selector::cols({"age_low"})), stable(Selector::string())});
    CHECK(learn_runs(untyped) == std::vector{0, 0, 0, 0});
    CHECK(untyped.steps.at(2).depends_on == std::vector{0});
    CHECK(untyped.steps.at(3).depends_on == std::vector{0, 1, 2});
}

TEST_CASE("an empty category is created as <column>_, never the column itself", "[compose][plan]") {
    // `age_` is known by its name, so its reader shares the run; read as
    // the column itself, `age_` would be unknown and its reader would wait.
    Spec empty = stable(named("age"));
    empty.gives = Gives::category;
    empty.creates = duckdb::LogicalType::INTEGER;
    const auto runs = plan({empty, stable(Selector::cols({"age_"}))});
    CHECK(learn_runs(runs) == std::vector{0, 0});
    CHECK(runs.steps.at(1).depends_on == std::vector{0});
}

TEST_CASE("a static step writing an unknown group makes its type unknown", "[compose][plan]") {
    // The encoder creates integers; a static step casts them to text: a text
    // selector after it must wait for the encoder, or it would miss them.
    Spec cast = stable(Selector::numeric());
    cast.gives = Gives::casts;
    const auto runs = plan(
        {dynamic(named("city"), duckdb::LogicalType::INTEGER), cast, stable(Selector::string())});
    CHECK(learn_runs(runs) == std::vector{0, 1, 1});
    CHECK(runs.steps.at(2).depends_on == std::vector{0, 1});
    // A known column cast is of a type not known: a text selector reads it.
    Spec age = stable(named("age"));
    age.gives = Gives::casts;
    const auto known = plan({age, stable(Selector::string())});
    CHECK(known.steps.at(1).depends_on == std::vector{0});
    // Returned unchanged, it keeps its type: the text selector does not.
    const auto kept = plan({stable(named("age")), stable(Selector::string())});
    CHECK(kept.steps.at(1).depends_on.empty());
}

TEST_CASE("a cast column is read by a later step naming it, in the same run", "[compose][plan]") {
    // The cast output's type is not known without data, so the column leaves
    // the schema `inputs` reads; a later step naming it still reads it, and
    // depends on the cast.
    Spec age = stable(named("age"));
    age.gives = Gives::casts;
    const auto runs = plan({age, stable(named("age"))});
    CHECK(learn_runs(runs) == std::vector{0, 0});
    CHECK(runs.steps.at(1).depends_on == std::vector{0});
}

TEST_CASE("a step whose inputs refuse the known columns is refused by the planner",
          "[compose][plan]") {
    const Connected connected;
    class Refuses final : public sq::step::Step {
    public:
        [[nodiscard]] std::string name() const override { return "refuses"; }
        [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
            (void)schema;
            throw sq::core::StepError("cannot scale column 'city', which is VARCHAR.", "why", "fix",
                                      "refuses", 0);
        }
        [[nodiscard]] Learns to_learn(const Field &x) const override {
            (void)x;
            return {};
        }
        [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
            (void)learned;
            return sq::expr::column(x.name);
        }
        [[nodiscard]] bool learns() const override { return false; }
        [[nodiscard]] std::optional<Kind> declared() const override { return Kind::stable; }
    };
    const Fake first(stable(named("age")));
    const Refuses refuses;
    const std::array<const sq::step::Step *, 2> chain{&first, &refuses};
    Inspections memory;
    try {
        (void)plan_runs(input(), chain, memory, connected.context());
        FAIL("planned a step whose inputs refused");
    } catch (const sq::core::StepError &error) {
        CHECK(std::string(error.what()) == "cannot scale column 'city', which is VARCHAR.");
        CHECK(error.position() == 2);
    }
}

TEST_CASE("a static step's to_apply is called once a column it reads", "[compose][plan]") {
    const Connected connected;
    const Fake step(stable(Selector::numeric()));
    const std::array<const sq::step::Step *, 1> chain{&step};
    Inspections memory;
    (void)plan_runs(input(), chain, memory, connected.context());
    CHECK(step.calls() == 2);
}

TEST_CASE("an undeclared user's step is planned by its inspection", "[compose][plan]") {
    const Connected connected;
    // Outputs back make it dynamic; one expression static.
    Spec outputs = stable(named("city"));
    outputs.name = "user";
    outputs.declared = std::nullopt;
    outputs.gives = Gives::outputs;
    outputs.identity = "user(outputs)";
    Spec expression = stable(named("age"));
    expression.name = "user";
    expression.declared = std::nullopt;
    expression.identity = "user(expression)";
    std::deque<Fake> steps;
    const auto &first = steps.emplace_back(outputs);
    const auto &second = steps.emplace_back(expression);
    const auto &third = steps.emplace_back(stable(std::nullopt));
    const std::array<const sq::step::Step *, 3> chain{&first, &second, &third};
    Inspections memory;
    const auto runs = plan_runs(input(), chain, memory, connected.context());
    CHECK(runs.steps.at(0).kind == Kind::dynamic);
    CHECK(runs.steps.at(1).kind == Kind::stable);
    CHECK(learn_runs(runs) == std::vector{0, 0, 1});
    CHECK(apply_runs(runs) == std::vector{1, 0, 1});
    // Each answer is remembered for the session.
    CHECK(memory.size() == 2);
}

TEST_CASE("a step declaring both kinds is refused by the planner", "[compose][plan]") {
    const Connected connected;
    class Both final : public sq::step::Step {
    public:
        [[nodiscard]] std::string name() const override { return "both"; }
        [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
            (void)schema;
            return {};
        }
        [[nodiscard]] Learns to_learn(const Field &x) const override {
            (void)x;
            return {};
        }
        [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
            (void)learned;
            return sq::expr::column(x.name);
        }
        [[nodiscard]] bool learns() const override { return false; }
        [[nodiscard]] bool declares_both_kinds() const override { return true; }
    };
    const Fake first(stable(named("age")));
    const Both both;
    const std::array<const sq::step::Step *, 2> chain{&first, &both};
    Inspections memory;
    try {
        (void)plan_runs(input(), chain, memory, connected.context());
        FAIL("planned a step declaring both kinds");
    } catch (const sq::core::StepError &error) {
        CHECK(error.step() == "both");
        CHECK(error.position() == 2);
    }
}

TEST_CASE("a stop inside a step's method passes through the planner", "[compose][plan]") {
    Spec stops = stable(named("age"));
    stops.gives = Gives::stops;
    CHECK_THROWS_AS(plan({stops}), sq::core::Stop);
    // An undeclared one too: never read as "it cannot be applied".
    stops.declared = std::nullopt;
    CHECK_THROWS_AS(plan({stops}), sq::core::Stop);
    // A stop inside `inputs`, declared or not.
    Spec choosing = stable(named("age"));
    choosing.inputs_stop = true;
    CHECK_THROWS_AS(plan({choosing}), sq::core::Stop);
    choosing.declared = std::nullopt;
    CHECK_THROWS_AS(plan({choosing}), sq::core::Stop);
}

TEST_CASE("an empty chain is one run", "[compose][plan]") {
    const auto runs = plan({});
    CHECK(runs.steps.empty());
    CHECK(runs.count == 1);
}

TEST_CASE("a dynamic step over no columns is planned", "[compose][plan]") {
    // Nothing to read or write: it learns in run 0, and the output, of no
    // column, is fed in run 0, one run in all.
    const Connected connected;
    const Fake step(dynamic(std::nullopt, duckdb::LogicalType::INTEGER));
    const std::array<const sq::step::Step *, 1> chain{&step};
    Inspections memory;
    const auto runs = plan_runs({}, chain, memory, connected.context());
    CHECK(learn_runs(runs) == std::vector{0});
    CHECK(apply_runs(runs) == std::vector{1});
    CHECK(runs.feed_run == 0);
    CHECK(runs.count == 1);
}

TEST_CASE("a dynamic step with no cols takes away the unknown group it reads", "[compose][plan]") {
    // The first encoder's text group is read by the second, which has no
    // cols, and taken away with every other column: only the second's
    // integers reach the text selector, which reads nothing and learns in run
    // 0. It depends on both, which took away the text columns it would have
    // read. Left in place, the first group (ready in run 1) would make it
    // wait.
    const auto runs =
        plan({dynamic(named("city"), duckdb::LogicalType::VARCHAR),
              dynamic(std::nullopt, duckdb::LogicalType::INTEGER), stable(Selector::string())});
    CHECK(learn_runs(runs) == std::vector{0, 1, 0});
    CHECK(runs.steps.at(2).depends_on == std::vector{0, 1});
    CHECK(runs.count == 3);
}

TEST_CASE("a column qualified by a name is of a type not known", "[compose][plan]") {
    // `age.age` is a struct's field, never the column itself: its type is
    // not known without data, so a text selector after it reads it and
    // depends on the step.
    Spec field = stable(named("age"));
    field.gives = Gives::qualified;
    const auto runs = plan({field, stable(Selector::string())});
    CHECK(learn_runs(runs) == std::vector{0, 0});
    CHECK(runs.steps.at(1).depends_on == std::vector{0});
}

TEST_CASE("a declared static step whose to_apply raises on a known column is refused",
          "[compose][plan]") {
    Spec raises = stable(named("age"));
    raises.gives = Gives::raises;
    try {
        (void)plan({stable(named("income")), raises});
        FAIL("planned a declared static step whose to_apply raised");
    } catch (const sq::core::StepError &error) {
        CHECK(std::string(error.what()) == "stable (step 2) failed in its to_apply() with "
                                           "ValueError: no.");
        CHECK(error.step() == "stable");
        CHECK(error.position() == 2);
    }
}

TEST_CASE("a declared static step raising on a column of a type not known is planned",
          "[compose][plan]") {
    // `age` cast is of a type not known, shown to `to_apply` as SQLNULL: a
    // failure there is the planner's guess, never raised, and the column is
    // planned as one output that learning will find.
    Spec cast = stable(named("age"));
    cast.gives = Gives::casts;
    Spec raises = stable(named("age"));
    raises.gives = Gives::raises_untyped;
    const auto runs = plan({cast, raises, stable(named("age"))});
    CHECK(learn_runs(runs) == std::vector{0, 0, 0});
    CHECK(runs.steps.at(2).depends_on == std::vector{0, 1});
}

namespace {

/// How a generated static step answers for a column.
enum class Answer : unsigned char {
    itself = 0, ///< The column itself, unchanged.
    cast = 1,   ///< The column cast to text: the name stays, the type is lost.
    split = 2,  ///< Two labelled outputs, `low` and `high`, replacing the column.
};

/// A generated step: its kind, what it reads, what it creates and how it
/// writes.
struct Drawn {
    bool is_dynamic = false;
    /// 0 every column; 1 to 4 one of the input's names, by place; 5 the
    /// numeric columns; 6 the text ones.
    int reads = 0;
    /// What a dynamic step creates: 0 any type, 1 INTEGER, 2 VARCHAR. What
    /// the labelled outputs of a static step are.
    int creates = 0;
    /// Keeps the columns it reads, adding its outputs beside them.
    bool keep = false;
    /// A dynamic step writing each input back under its own name.
    bool keeps_inputs = false;
    /// A dynamic step, with `keep`, adding a copy of each input.
    bool copies_inputs = false;
    /// A static step's answer for a column (`Answer`).
    int answer = 0;
};

/// A column as the oracle sees it: its name (empty for a group not known),
/// its type (nothing for any), the run it is ready in and the steps it comes
/// from, ascending.
struct Seen {
    std::string name;
    std::optional<duckdb::LogicalType> type;
    int ready = 0;
    std::vector<int> from;
};

/// Return whether a type is numeric, as `numeric()` chooses.
/// @param type The type.
/// @return True for DOUBLE and INTEGER, the only ones drawn.
bool numeric(const duckdb::LogicalType &type) {
    return type == duckdb::LogicalType::DOUBLE || type == duckdb::LogicalType::INTEGER;
}

/// The input's names, by place, as a drawn step names one.
constexpr std::array<std::string_view, 4> drawn_names{"age", "income", "city", "town"};

/// Return the type a drawn step creates.
/// @param step The step.
/// @return INTEGER, VARCHAR, or nothing for any type.
std::optional<duckdb::LogicalType> created(const Drawn &step) {
    if (step.creates == 1) {
        return duckdb::LogicalType::INTEGER;
    }
    if (step.creates == 2) {
        return duckdb::LogicalType::VARCHAR;
    }
    return std::nullopt;
}

/// Return whether a drawn step reads a column: every column with no cols; a
/// name, and every unknown group when the name is not known; or the columns
/// of a kind, and every unknown group that may be of it.
/// @param step The step.
/// @param column The column.
/// @param columns Every column reaching it.
/// @return Whether it reads it.
bool reads(const Drawn &step, const Seen &column, const std::vector<Seen> &columns) {
    if (step.reads == 0) {
        return true;
    }
    if (step.reads <= 4) {
        const std::string_view name = drawn_names.at(static_cast<std::size_t>(step.reads - 1));
        if (!column.name.empty()) {
            return column.name == name;
        }
        return std::ranges::none_of(columns, [&](const Seen &other) { return other.name == name; });
    }
    if (!column.type) {
        return true;
    }
    return step.reads == 5 ? numeric(*column.type) : *column.type == duckdb::LogicalType::VARCHAR;
}

/// Return the union of two ascending sets of steps.
/// @param left One set.
/// @param right The other.
/// @return Their union, ascending.
std::vector<int> united(const std::vector<int> &left, const std::vector<int> &right) {
    std::vector<int> out;
    std::ranges::set_union(left, right, std::back_inserter(out));
    return out;
}

/// What the oracle says of a chain.
struct Expected {
    std::vector<int> learn;
    std::vector<std::vector<int>> depends;
    int feed = 0;
};

/// The chain as the oracle walks it: the columns reaching the next step and
/// those a dynamic step took away.
struct Walk {
    std::vector<Seen> columns;
    std::vector<Seen> removed;
};

/// Write what a dynamic step makes of one column it reads, beside the column
/// itself (kept by the caller with `keep`).
/// @param step The step.
/// @param column The column.
/// @param ready The run its outputs are ready in.
/// @param from The steps they come from.
/// @param walk The chain: the columns taken away are added to it.
/// @return The columns after the step it makes of this one.
std::vector<Seen> write_dynamic_column(const Drawn &step, const Seen &column, int ready,
                                       const std::vector<int> &from, Walk &walk) {
    std::vector<Seen> next;
    if (step.keeps_inputs) {
        if (!step.keep) {
            next.push_back(
                {.name = column.name, .type = column.type, .ready = ready, .from = from});
        }
    } else if (column.name.empty() && step.reads != 0) {
        // A selector may read only part of an unknown group: the rest stays.
        if (!step.keep) {
            next.push_back(column);
        }
    } else if (!step.keep) {
        walk.removed.push_back(
            {.name = column.name, .type = column.type, .ready = ready, .from = from});
    }
    if (step.keep && step.copies_inputs) {
        next.push_back({.name = "", .type = column.type, .ready = ready, .from = from});
    }
    return next;
}

/// Write a dynamic step: what it reads is taken away (kept with `keep`,
/// written again with `keeps_inputs`, copied with `keep` and `copies_inputs`),
/// except a part of an unknown group a selector may not read; then one unknown
/// group of the type it creates when it read anything.
/// @param step The step.
/// @param read Which columns it reads.
/// @param ready The run its outputs are ready in.
/// @param from The steps they come from.
/// @param walk The chain, rewritten.
void write_dynamic(const Drawn &step, const std::vector<bool> &read, int ready,
                   const std::vector<int> &from, Walk &walk) {
    std::vector<Seen> next;
    bool wrote = false;
    for (std::size_t c = 0; c < walk.columns.size(); ++c) {
        const Seen column = walk.columns.at(c);
        if (!read.at(c) || step.keep) {
            next.push_back(column);
        }
        if (read.at(c)) {
            wrote = true;
            std::ranges::move(write_dynamic_column(step, column, ready, from, walk),
                              std::back_inserter(next));
        }
    }
    if (wrote) {
        next.push_back({.name = "", .type = created(step), .ready = ready, .from = from});
    }
    walk.columns = std::move(next);
}

/// Write what a static step makes of one column it reads.
/// @param step The step.
/// @param column The column.
/// @param made The name of a column the step creates: empty when not known.
/// @param ready The run its outputs are ready in.
/// @param from The steps they come from.
/// @return The columns after the step it makes of this one.
std::vector<Seen> write_static_column(const Drawn &step, const Seen &column,
                                      const std::string &made, int ready,
                                      const std::vector<int> &from) {
    std::vector<Seen> next;
    const auto answer = static_cast<Answer>(step.answer);
    if (column.name.empty()) {
        next.push_back({.name = "", .type = std::nullopt, .ready = ready, .from = from});
    } else if (answer == Answer::split) {
        next.push_back({.name = made, .type = created(step), .ready = ready, .from = from});
        next.push_back({.name = made, .type = created(step), .ready = ready, .from = from});
    } else {
        const auto type = answer == Answer::itself ? column.type : std::nullopt;
        next.push_back(
            {.name = step.keep ? made : column.name, .type = type, .ready = ready, .from = from});
    }
    return next;
}

/// Write a static step: each column it reads is replaced by its answer (an
/// unknown group by one of a type now unknown), kept beside its outputs with
/// `keep`. A column it creates is known by its name only when every column
/// reaching the step is.
/// @param step The step.
/// @param read Which columns it reads.
/// @param ready The run its outputs are ready in.
/// @param from The steps they come from.
/// @param walk The chain, rewritten.
void write_static(const Drawn &step, const std::vector<bool> &read, int ready,
                  const std::vector<int> &from, Walk &walk) {
    const bool known =
        std::ranges::none_of(walk.columns, [](const Seen &column) { return column.name.empty(); });
    const std::string made = known ? "made" : "";
    std::vector<Seen> next;
    for (std::size_t c = 0; c < walk.columns.size(); ++c) {
        if (!read.at(c) || step.keep) {
            next.push_back(walk.columns.at(c));
        }
        if (read.at(c)) {
            std::ranges::move(write_static_column(step, walk.columns.at(c), made, ready, from),
                              std::back_inserter(next));
        }
    }
    walk.columns = std::move(next);
}

/// Work out what a drawn step reads, the run it learns in and the steps it
/// depends on: those its read columns come from, every step before it with no
/// cols, and those that took away a column its selector may have read.
/// @param step The step.
/// @param at Its place in the chain.
/// @param walk The chain so far.
/// @param read Set to which columns it reads.
/// @param learn Set to the run it learns in.
/// @return The steps it depends on, ascending.
std::vector<int> depending(const Drawn &step, std::size_t at, const Walk &walk,
                           std::vector<bool> &read, int &learn) {
    std::vector<int> depends;
    for (std::size_t c = 0; c < walk.columns.size(); ++c) {
        read.at(c) = reads(step, walk.columns.at(c), walk.columns);
        if (read.at(c)) {
            learn = std::max(learn, walk.columns.at(c).ready);
            depends = united(depends, walk.columns.at(c).from);
        }
    }
    if (step.reads == 0) {
        depends.clear();
        for (std::size_t before = 0; before < at; ++before) {
            depends.push_back(static_cast<int>(before));
        }
        return depends;
    }
    for (const Seen &gone : walk.removed) {
        if (reads(step, gone, walk.columns)) {
            depends = united(depends, gone.from);
        }
    }
    return depends;
}

/// The rule, written once (ADR 0074): a step learns in the run after the
/// last dynamic step it reads from, through any chain of static ones, so the
/// runs are the longest chain of dependent dynamic steps; it depends on the
/// steps its read columns come from (every step before it with no cols, and
/// the steps that took away a column its selector may have read); the output
/// needs every column, so the count is one more than the last run a column
/// reaching it is ready in.
/// @param drawn The chain.
/// @return Each step's learn run and dependencies, and the run feeding the output.
Expected oracle(const std::vector<Drawn> &drawn) {
    Walk walk;
    for (const Field &field : input()) {
        walk.columns.push_back({.name = field.name, .type = field.type, .ready = 0, .from = {}});
    }
    Expected expected;
    for (std::size_t at = 0; at < drawn.size(); ++at) {
        const Drawn &step = drawn.at(at);
        std::vector<bool> read(walk.columns.size());
        int learn = 0;
        const std::vector<int> depends = depending(step, at, walk, read, learn);
        expected.learn.push_back(learn);
        expected.depends.push_back(depends);
        const int ready = learn + (step.is_dynamic ? 1 : 0);
        const std::vector<int> from = united(depends, {static_cast<int>(at)});
        if (step.is_dynamic) {
            write_dynamic(step, read, ready, from, walk);
        } else {
            write_static(step, read, ready, from, walk);
        }
    }
    for (const Seen &column : walk.columns) {
        expected.feed = std::max(expected.feed, column.ready);
    }
    return expected;
}

/// Return the test step a drawn step stands for.
/// @param step The drawn step.
/// @return Its spec.
Spec spec_of(const Drawn &step) {
    std::optional<Selector> cols;
    if (step.reads >= 1 && step.reads <= 4) {
        cols = named(std::string(drawn_names.at(static_cast<std::size_t>(step.reads - 1))));
    } else if (step.reads == 5) {
        cols = Selector::numeric();
    } else if (step.reads == 6) {
        cols = Selector::string();
    }
    Spec spec = step.is_dynamic ? dynamic(cols, created(step)) : stable(cols);
    spec.keep = step.keep;
    spec.keeps_inputs = step.keeps_inputs;
    spec.copies_inputs = step.copies_inputs;
    if (!step.is_dynamic) {
        spec.creates = created(step);
        spec.gives = step.answer == static_cast<int>(Answer::cast)    ? Gives::casts
                     : step.answer == static_cast<int>(Answer::split) ? Gives::outputs
                                                                      : Gives::expression;
    }
    return spec;
}

} // namespace

TEST_CASE("the runs are the longest chain of dependent dynamic steps", "[compose][plan][slow]") {
    rc::prop("the runs are the longest chain of dependent dynamic steps", [] {
        // Up to 8 steps, each choice at full size so every kind is as likely
        // in the first cases as in the last.
        const auto choice = [](int count) {
            return rc::gen::resize(rc::kNominalSize, rc::gen::inRange(0, count));
        };
        const auto flag = [] {
            return rc::gen::resize(rc::kNominalSize, rc::gen::arbitrary<bool>());
        };
        const auto length = static_cast<std::size_t>(*choice(9));
        const auto drawn = *rc::gen::container<std::vector<Drawn>>(
            length, rc::gen::build<Drawn>(rc::gen::set(&Drawn::is_dynamic, flag()),
                                          rc::gen::set(&Drawn::reads, choice(7)),
                                          rc::gen::set(&Drawn::creates, choice(3)),
                                          rc::gen::set(&Drawn::keep, flag()),
                                          rc::gen::set(&Drawn::keeps_inputs, flag()),
                                          rc::gen::set(&Drawn::copies_inputs, flag()),
                                          rc::gen::set(&Drawn::answer, choice(3))));
        std::vector<Spec> specs;
        specs.reserve(drawn.size());
        for (const Drawn &step : drawn) {
            specs.push_back(spec_of(step));
        }
        const auto want = oracle(drawn);
        const auto runs = plan(specs);
        RC_ASSERT(runs.steps.size() == drawn.size());
        for (std::size_t at = 0; at < drawn.size(); ++at) {
            const auto &got = runs.steps.at(at);
            RC_ASSERT(got.learn_run == want.learn.at(at));
            RC_ASSERT(got.apply_run == want.learn.at(at) + (drawn.at(at).is_dynamic ? 1 : 0));
            RC_ASSERT(got.depends_on == want.depends.at(at));
        }
        // The output needs every column, so it is fed in the last run any is
        // ready in, and that is the last run: the oracle's own, not a count
        // read back from the planner.
        RC_ASSERT(runs.feed_run == want.feed);
        RC_ASSERT(runs.count == want.feed + 1);
    });
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
