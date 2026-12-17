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
#include "duckdb/common/types.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"

#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <array>
#include <cstddef>
#include <deque>
#include <exception>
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
    expression, ///< One expression: the column itself.
    outputs,    ///< Two outputs, labelled `low` and `high`.
    stops,      ///< A stop the bindings raise for Python's KeyboardInterrupt.
    casts,      ///< The column cast to VARCHAR.
    category,   ///< One output, the empty category: `<column>_`.
};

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
    // Steps neither move nor copy: a deque keeps each where it was made.
    std::deque<Fake> steps;
    std::vector<const sq::step::Step *> chain;
    chain.reserve(specs.size());
    for (const Spec &spec : specs) {
        chain.push_back(&steps.emplace_back(spec));
    }
    Inspections memory;
    return plan_runs(input(), chain, memory);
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
        (void)plan_runs(input(), chain, memory);
        FAIL("planned a step whose inputs refused");
    } catch (const sq::core::StepError &error) {
        CHECK(std::string(error.what()) == "cannot scale column 'city', which is VARCHAR.");
        CHECK(error.position() == 2);
    }
}

TEST_CASE("a static step's to_apply is called once a column it reads", "[compose][plan]") {
    const Fake step(stable(Selector::numeric()));
    const std::array<const sq::step::Step *, 1> chain{&step};
    Inspections memory;
    (void)plan_runs(input(), chain, memory);
    CHECK(step.calls() == 2);
}

TEST_CASE("an undeclared user's step is planned by its inspection", "[compose][plan]") {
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
    const auto runs = plan_runs(input(), chain, memory);
    CHECK(runs.steps.at(0).kind == Kind::dynamic);
    CHECK(runs.steps.at(1).kind == Kind::stable);
    CHECK(learn_runs(runs) == std::vector{0, 0, 1});
    CHECK(apply_runs(runs) == std::vector{1, 0, 1});
    // Each answer is remembered for the session.
    CHECK(memory.size() == 2);
}

TEST_CASE("a step declaring both kinds is refused by the planner", "[compose][plan]") {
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
        (void)plan_runs(input(), chain, memory);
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

namespace {

/// A generated step: its kind, what it reads, and what it creates.
struct Drawn {
    bool is_dynamic = false;
    /// 0 every column; 1 to 4 one of the input's names, by place; 5 the
    /// numeric columns; 6 the text ones.
    int reads = 0;
    /// What a dynamic step creates: 0 any type, 1 INTEGER, 2 VARCHAR.
    int creates = 0;
};

/// A column as the oracle sees it: its name (empty when not known), its
/// type (nothing for any) and the step that last wrote it (-1 the input).
struct Seen {
    std::string name;
    std::optional<duckdb::LogicalType> type;
    int writer = -1;
};

/// Return whether a type is numeric, as `numeric()` chooses.
/// @param type The type.
/// @return True for DOUBLE and INTEGER, the only ones drawn.
bool numeric(const duckdb::LogicalType &type) {
    return type == duckdb::LogicalType::DOUBLE || type == duckdb::LogicalType::INTEGER;
}

/// The input's names, by place, as a drawn step names one.
constexpr std::array<std::string_view, 4> drawn_names{"age", "income", "city", "town"};

/// Return the type a drawn dynamic step creates.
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

/// Return the columns after a drawn step: a static step rewrites what it
/// reads in place (an unknown group then of any type); a dynamic step takes away what it certainly
/// reads (a selector may read only part of an unknown group, whose rest stays), then adds one
/// unknown group of the type it creates when it read anything.
/// @param step The step.
/// @param me Its index.
/// @param columns The columns reaching it.
/// @param read Which of them it reads.
/// @return The columns after it.
std::vector<Seen> after(const Drawn &step, int me, const std::vector<Seen> &columns,
                        const std::vector<bool> &read) {
    std::vector<Seen> next;
    next.reserve(columns.size() + 1);
    bool any = false;
    for (std::size_t c = 0; c < columns.size(); ++c) {
        any = any || read.at(c);
        Seen column = columns.at(c);
        if (read.at(c) && !step.is_dynamic) {
            column.writer = me;
            if (column.name.empty()) {
                // A static step may change an unknown group's type.
                column.type = std::nullopt;
            }
        }
        const bool taken =
            read.at(c) && step.is_dynamic && (!column.name.empty() || step.reads == 0);
        if (!taken) {
            next.push_back(column);
        }
    }
    if (step.is_dynamic && any) {
        next.push_back({.name = "", .type = created(step), .writer = me});
    }
    return next;
}

/// The rule, written once (ADR 0074): a step learns in the run after the
/// last dynamic step it reads from, through any chain of static ones, so the
/// runs are the longest chain of dependent dynamic steps; the output needs
/// every column, so the count is one more than the last such chain ending
/// in a column that reaches it.
/// @param drawn The chain.
/// @return Each step's learn run, then the count, last.
std::vector<int> oracle(const std::vector<Drawn> &drawn) {
    std::vector<Seen> columns;
    for (const Field &field : input()) {
        columns.push_back({.name = field.name, .type = field.type, .writer = -1});
    }
    // The run each step's outputs are ready in: its learn run, or the run
    // after for a dynamic step, the end of the chain of dynamic steps
    // behind it.
    std::vector<int> ready;
    std::vector<int> learn;
    for (std::size_t at = 0; at < drawn.size(); ++at) {
        std::vector<bool> read(columns.size());
        int run = 0;
        for (std::size_t c = 0; c < columns.size(); ++c) {
            read.at(c) = reads(drawn.at(at), columns.at(c), columns);
            const int writer = columns.at(c).writer;
            if (read.at(c) && writer >= 0) {
                run = std::max(run, ready.at(static_cast<std::size_t>(writer)));
            }
        }
        learn.push_back(run);
        ready.push_back(run + (drawn.at(at).is_dynamic ? 1 : 0));
        columns = after(drawn.at(at), static_cast<int>(at), columns, read);
    }
    int feed = 0;
    for (const Seen &column : columns) {
        if (column.writer >= 0) {
            feed = std::max(feed, ready.at(static_cast<std::size_t>(column.writer)));
        }
    }
    learn.push_back(feed + 1);
    return learn;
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
    return step.is_dynamic ? dynamic(cols, created(step)) : stable(cols);
}

} // namespace

TEST_CASE("the runs are the longest chain of dependent dynamic steps", "[compose][plan]") {
    rc::prop("the runs are the longest chain of dependent dynamic steps", [] {
        // Up to 8 steps, each choice at full size so every kind is as likely
        // in the first cases as in the last.
        const auto choice = [](int count) {
            return rc::gen::resize(rc::kNominalSize, rc::gen::inRange(0, count));
        };
        const auto length = static_cast<std::size_t>(*choice(9));
        const auto drawn = *rc::gen::container<std::vector<Drawn>>(
            length,
            rc::gen::build<Drawn>(rc::gen::set(&Drawn::is_dynamic, rc::gen::arbitrary<bool>()),
                                  rc::gen::set(&Drawn::reads, choice(7)),
                                  rc::gen::set(&Drawn::creates, choice(3))));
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
            RC_ASSERT(got.learn_run == want.at(at));
            RC_ASSERT(got.apply_run == want.at(at) + (drawn.at(at).is_dynamic ? 1 : 0));
        }
        RC_ASSERT(runs.count == want.back());
        RC_ASSERT(runs.feed_run == runs.count - 1);
    });
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
