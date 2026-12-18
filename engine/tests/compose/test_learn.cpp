/// @file
/// The compositor's learn query: a chain of steps over an input built into
/// one statement of DuckDB's own trees (a CTE map of data and learn stages)
/// and run as a tree, one row back holding every learned value.
#include "compose/compose.hpp"

#include "core/error.hpp"
#include "expr/aggregates.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/enums/cte_materialize.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"                     // IWYU pragma: keep
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/config.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/parser_extension.hpp"
#include "duckdb/parser/parser_options.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <atomic>
#include <cstddef>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::compose::Input;
using sq::core::StepError;
using sq::step::Applied;
using sq::step::Field;
using sq::step::Learned;
using sq::step::Learns;
using sq::step::Schema;
using sq::step::Values;

/// The columns a stub reads: those named, or every column when none is.
std::vector<std::string> chosen(const std::vector<std::string> &names, const Schema &schema) {
    if (!names.empty()) {
        return names;
    }
    std::vector<std::string> all;
    all.reserve(schema.size());
    for (const Field &field : schema) {
        all.push_back(field.name);
    }
    return all;
}

/// A step learning each chosen column's mean, `favg(present(x))`, and
/// applying `x - mean`; it keeps what `after_learn` was told.
class Mean final : public sq::step::Step {
public:
    explicit Mean(std::vector<std::string> names = {}, std::vector<const Mean *> *order = nullptr)
        : names_(std::move(names)), order_(order) {}

    [[nodiscard]] std::string name() const override { return "mean"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        return chosen(names_, schema);
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        learns.push_back({.name = "mean", .aggregate = sq::expr::call("favg", [&] {
                                              std::vector<sq::expr::Tree> args;
                                              args.push_back(
                                                  sq::expr::present(sq::expr::column(x.name)));
                                              return args;
                                          }())});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        std::vector<sq::expr::Tree> args;
        args.push_back(sq::expr::column(x.name));
        args.push_back(learned["mean"].Copy());
        return sq::expr::call("-", std::move(args));
    }

    void after_learn(const Values &values) const override {
        told_.push_back(values);
        if (order_ != nullptr) {
            order_->push_back(this);
        }
    }

    [[nodiscard]] bool learns() const override { return true; }

    /// Return what `after_learn` was told, once a call.
    [[nodiscard]] const std::vector<Values> &told() const { return told_; }

private:
    std::vector<std::string> names_;
    std::vector<const Mean *> *order_;
    mutable std::vector<Values> told_;
};

/// A step reading every column and learning the mean of one alone, as an
/// imputer with a dict of one aggregate and constants does.
class MeanOfOne final : public sq::step::Step {
public:
    explicit MeanOfOne(std::string learned) : learned_(std::move(learned)) {}

    [[nodiscard]] std::string name() const override { return "mean_of_one"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        return chosen({}, schema);
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        Learns learns;
        if (x.name == learned_) {
            std::vector<sq::expr::Tree> args;
            args.push_back(sq::expr::present(sq::expr::column(x.name)));
            learns.push_back(
                {.name = "mean", .aggregate = sq::expr::call("favg", std::move(args))});
        }
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    void after_learn(const Values &values) const override { told_ = values; }

    [[nodiscard]] bool learns() const override { return true; }

    /// Return what `after_learn` was told.
    [[nodiscard]] const Values &told() const { return told_; }

private:
    std::string learned_;
    mutable Values told_;
};

/// A step that learns nothing: it applies `x + 1`.
class AddOne final : public sq::step::Step {
public:
    explicit AddOne(std::vector<std::string> names = {}) : names_(std::move(names)) {}

    [[nodiscard]] std::string name() const override { return "add_one"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        return chosen(names_, schema);
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        (void)x;
        return {};
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        std::vector<sq::expr::Tree> args;
        args.push_back(sq::expr::column(x.name));
        args.push_back(sq::expr::constant(duckdb::Value::INTEGER(1)));
        return sq::expr::call("+", std::move(args));
    }

    [[nodiscard]] bool learns() const override { return false; }

private:
    std::vector<std::string> names_;
};

/// A step learning each column's mean that refuses whatever it learned.
class Refuse final : public sq::step::Step {
public:
    [[nodiscard]] std::string name() const override { return "refuse"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        return chosen({}, schema);
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override { return Mean().to_learn(x); }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    void after_learn(const Values &values) const override {
        (void)values;
        throw StepError("refuse refuses what it learned.", "it always does.", "none.", "refuse", 2);
    }

    [[nodiscard]] bool learns() const override { return true; }
};

/// A step reading `Age` that learns and applies through lambdas: `outer`
/// reads the column `age` from a lambda's body, `own` a parameter named
/// `age`, which is the lambda's, never the column.
class Lambdas final : public sq::step::Step {
public:
    [[nodiscard]] std::string name() const override { return "lambdas"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {"Age"};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        (void)x;
        Learns learns;
        learns.push_back({.name = "outer",
                          .aggregate = sq::expr::parse(
                              R"(favg(list_sum(list_transform([0.0], lambda v: v + "age"))))")});
        learns.push_back({.name = "own",
                          .aggregate = sq::expr::parse(
                              R"(favg(list_sum(list_transform([5.0], lambda age: age))))")});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)x;
        (void)learned;
        return sq::expr::parse(R"(list_sum(list_transform([0.0], lambda v: v + "age")))");
    }

    [[nodiscard]] bool learns() const override { return true; }
};

/// A step reading `Age` that applies nested lambdas: the outer's parameter
/// `p` is read from the inner's body, the inner's `q` beside the column
/// `age`, and the input holds columns named `p` and `q` too.
class NestedLambdas final : public sq::step::Step {
public:
    [[nodiscard]] std::string name() const override { return "nested"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {"Age"};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        (void)x;
        return {};
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)x;
        (void)learned;
        return sq::expr::parse(R"(list_sum(list_transform([1.0, 2.0], lambda p: )"
                               R"(list_sum(list_transform([10.0], lambda q: p + q + "age")))))");
    }

    [[nodiscard]] bool learns() const override { return false; }
};

/// A step whose `to_apply` reads a learned name `to_learn` never gave.
class Misread final : public sq::step::Step {
public:
    [[nodiscard]] std::string name() const override { return "misread"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        return chosen({}, schema);
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override { return Mean().to_learn(x); }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)x;
        return learned["spread"].Copy();
    }

    [[nodiscard]] bool learns() const override { return true; }
};

/// Return the value a step learned for a column under a name.
/// @param values What the step learned.
/// @param column The column.
/// @param name The learned name.
/// @return The value; fails the test when there is none.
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

/// Place steps over an input and learn them.
std::vector<Values> learn_chain(duckdb::Connection &con, const Input &input,
                                std::span<const sq::step::Step *const> steps) {
    sq::compose::Inspections memory;
    return sq::compose::learn_chain(con, input, steps, memory).values;
}

/// A counter of the calls of DuckDB's parser, as a parser extension that
/// overrides nothing: DuckDB asks it first for every text it parses on a
/// connection, then parses the text itself.
struct ParserCalls : duckdb::ParserExtensionInfo {
    std::atomic<std::size_t> calls{0};
};

duckdb::ParserOverrideResult count_parse(duckdb::ParserExtensionInfo *info,
                                         const std::string &query, duckdb::ParserOptions &options) {
    (void)query;
    (void)options;
    ++info->Cast<ParserCalls>().calls;
    return duckdb::ParserOverrideResult();
}

} // namespace

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each mean is read off
// the rows its test writes.

TEST_CASE("a step alone learns in one statement", "[compose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT * FROM (VALUES (1.0), (2.0), (3.0)) t(x)");
    REQUIRE(input.schema.size() == 1);
    CHECK(input.schema.front().name == "x");

    const Mean mean;
    const std::vector<const sq::step::Step *> steps{&mean};
    sq::compose::Inspections memory;
    const auto values = sq::compose::learn_chain(con, input, steps, memory).values;
    REQUIRE(values.size() == 1);
    REQUIRE(values.front().size() == 1);
    CHECK(values.front().front().column == "x");
    CHECK(learned_value(values.front(), "x", "mean") == duckdb::Value::DOUBLE(2.0));
    REQUIRE(mean.told().size() == 1);
    CHECK(learned_value(mean.told().front(), "x", "mean") == duckdb::Value::DOUBLE(2.0));
}

TEST_CASE("two steps learn in one statement, the second from the first's output", "[compose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT * FROM (VALUES (1.0), (2.0), (3.0)) t(x)");
    const AddOne add_one;
    const Mean mean;
    const std::vector<const sq::step::Step *> steps{&add_one, &mean};
    const auto values = learn_chain(con, input, steps);
    REQUIRE(values.size() == 2);
    CHECK(values.at(0).empty());
    CHECK(learned_value(values.at(1), "x", "mean") == duckdb::Value::DOUBLE(3.0));
}

TEST_CASE("a column named with a quote, a space or a reserved word is learned under its own name",
          "[compose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input =
        sq::compose::input(con, R"(SELECT 1.0 AS "a""b", 2.0 AS "my col", 3.0 AS "order")");
    REQUIRE(input.schema.size() == 3);
    CHECK(input.schema.at(0).name == "a\"b");
    CHECK(input.schema.at(1).name == "my col");
    CHECK(input.schema.at(2).name == "order");

    const AddOne add_one;
    const Mean mean;
    const std::vector<const sq::step::Step *> steps{&add_one, &mean};
    const auto values = learn_chain(con, input, steps);
    REQUIRE(values.size() == 2);
    CHECK(learned_value(values.at(1), "a\"b", "mean") == duckdb::Value::DOUBLE(2.0));
    CHECK(learned_value(values.at(1), "my col", "mean") == duckdb::Value::DOUBLE(3.0));
    CHECK(learned_value(values.at(1), "order", "mean") == duckdb::Value::DOUBLE(4.0));
}

TEST_CASE("Age and age are two columns", "[compose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input =
        sq::compose::input(con, R"(SELECT 1.0 AS "Age", 10.0 AS "age" UNION ALL SELECT 3.0, 30.0)");
    REQUIRE(input.schema.size() == 2);
    CHECK(input.schema.at(0).name == "Age");
    CHECK(input.schema.at(1).name == "age");

    // The first step touches age alone, so each column's mean shows which
    // one each stage read.
    const AddOne add_one({"age"});
    const Mean mean;
    const std::vector<const sq::step::Step *> steps{&add_one, &mean};
    const auto values = learn_chain(con, input, steps);
    REQUIRE(values.size() == 2);
    REQUIRE(values.at(1).size() == 2);
    CHECK(values.at(1).at(0).column == "Age");
    CHECK(values.at(1).at(1).column == "age");
    CHECK(learned_value(values.at(1), "Age", "mean") == duckdb::Value::DOUBLE(2.0));
    CHECK(learned_value(values.at(1), "age", "mean") == duckdb::Value::DOUBLE(21.0));
}

TEST_CASE("Age, age and age_1 are three columns", "[compose]") {
    // The name a stage holds age under, beside Age, must never be a column
    // of the data's own.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input =
        sq::compose::input(con, R"(SELECT 1.0 AS "Age", 10.0 AS "age", 100.0 AS "age_1" UNION ALL )"
                                R"(SELECT 3.0, 30.0, 300.0)");
    const AddOne add_one({"age_1"});
    const Mean mean;
    const Mean age_1({"age_1"});
    const std::vector<const sq::step::Step *> steps{&add_one, &mean};
    const auto values = learn_chain(con, input, steps);
    REQUIRE(values.at(1).size() == 3);
    CHECK(learned_value(values.at(1), "Age", "mean") == duckdb::Value::DOUBLE(2.0));
    CHECK(learned_value(values.at(1), "age", "mean") == duckdb::Value::DOUBLE(20.0));
    CHECK(learned_value(values.at(1), "age_1", "mean") == duckdb::Value::DOUBLE(201.0));

    const std::vector<const sq::step::Step *> alone{&age_1};
    const auto read = learn_chain(con, input, alone);
    REQUIRE(read.front().size() == 1);
    CHECK(learned_value(read.front(), "age_1", "mean") == duckdb::Value::DOUBLE(200.0));
}

TEST_CASE("two columns of exactly one name are refused", "[compose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    try {
        (void)sq::compose::input(con, "SELECT 1 AS a, 2 AS a");
        FAIL("input did not refuse two columns named a");
    } catch (const sq::core::UserError &error) {
        CHECK(error.message() ==
              "the data has two columns named 'a'. Why: a step reads a column by its name, so "
              "the second could never be told apart. Fix: rename one, such as with AS in the "
              "query.");
    }
}

TEST_CASE("after_learn is told last step first, once every value is read", "[compose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT * FROM (VALUES (1.0), (2.0), (3.0)) t(x)");
    std::vector<const Mean *> order;
    const Mean first({}, &order);
    const AddOne add_one;
    const Mean second({}, &order);
    const std::vector<const sq::step::Step *> steps{&first, &add_one, &second};
    const auto values = learn_chain(con, input, steps);
    CHECK(order == std::vector<const Mean *>{&second, &first});
    REQUIRE(first.told().size() == 1);
    REQUIRE(second.told().size() == 1);
    CHECK(learned_value(first.told().front(), "x", "mean") == duckdb::Value::DOUBLE(2.0));
    // The second mean reads the first's output, x - 2, plus one.
    CHECK(learned_value(second.told().front(), "x", "mean") == duckdb::Value::DOUBLE(1.0));
    CHECK(values.at(1).empty());
}

TEST_CASE("a later step's refusal leaves no earlier step told", "[compose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT * FROM (VALUES (1.0), (2.0), (3.0)) t(x)");
    const Mean first;
    const Refuse second;
    const std::vector<const sq::step::Step *> steps{&first, &second};
    CHECK_THROWS_AS(learn_chain(con, input, steps), StepError);
    // The second refused what it learned, so the chain learned nothing: the
    // first was never told.
    CHECK(first.told().empty());
}

TEST_CASE("a step learning from no rows is refused", "[compose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x WHERE false");
    const AddOne add_one;
    const Mean mean;
    const std::vector<const sq::step::Step *> steps{&add_one, &mean};
    try {
        (void)learn_chain(con, input, steps);
        FAIL("learn did not throw");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "mean (step 2) learned from no rows. Why: the data reaching it is empty, so there "
              "is nothing to learn. Fix: pass data with at least one row.");
        CHECK(error.step() == "mean");
        CHECK(error.position() == 2);
    }
    CHECK(mean.told().empty());
}

TEST_CASE("every column a step reads has its values, one that learned nothing too", "[compose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x, 3.0 AS y, 'a' AS z");
    const MeanOfOne step("y");
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;
    const auto values = sq::compose::learn_chain(con, input, steps, memory).values;
    REQUIRE(values.size() == 1);
    for (const Values &learned : {values.front(), step.told()}) {
        REQUIRE(learned.size() == 3);
        CHECK(learned.at(0).column == "x");
        CHECK(learned.at(0).values.empty());
        CHECK(learned.at(1).column == "y");
        CHECK(learned_value(learned, "y", "mean") == duckdb::Value::DOUBLE(3.0));
        CHECK(learned.at(2).column == "z");
        CHECK(learned.at(2).values.empty());
    }
}

TEST_CASE("a step learning nothing on any column it reads keeps each column's entry", "[compose]") {
    // #126: with no learn stage, the columns it learned on were none, so
    // `apply` passed every column through unchanged.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x, 3.0 AS y");
    const MeanOfOne step("none of them");
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;
    const auto values = sq::compose::learn_chain(con, input, steps, memory).values;
    REQUIRE(values.size() == 1);
    REQUIRE(values.front().size() == 2);
    CHECK(values.front().at(0).column == "x");
    CHECK(values.front().at(0).values.empty());
    CHECK(values.front().at(1).column == "y");
    CHECK(values.front().at(1).values.empty());
}

TEST_CASE("a step that learns nothing has no learn stage", "[compose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT * FROM (VALUES (1.0), (2.0)) t(x)");
    const AddOne add_one;
    const Mean mean;
    const std::vector<const sq::step::Step *> steps{&add_one, &mean};
    sq::compose::Inspections memory;
    const auto statement = sq::compose::learn_statement(con, input, steps, memory);
    REQUIRE(statement);
    std::vector<std::string> stages;
    for (const auto &[name, info] : statement->node->cte_map.map) {
        stages.push_back(name.GetIdentifierName());
        const bool learning = name.GetIdentifierName().starts_with('l');
        CHECK((info->materialized == duckdb::CTEMaterialize::CTE_MATERIALIZE_ALWAYS) == learning);
    }
    CHECK(stages == std::vector<std::string>{"source", "s01_add_one", "l02_mean"});

    // A chain where nothing learns has no learn statement, and learns
    // nothing without running a query.
    const std::vector<const sq::step::Step *> idle{&add_one};
    CHECK_FALSE(sq::compose::learn_statement(con, input, idle, memory));
    const auto values = sq::compose::learn_chain(con, input, idle, memory).values;
    REQUIRE(values.size() == 1);
    CHECK(values.front().empty());
}

TEST_CASE("a step's own error names its step and its position", "[compose]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    const AddOne add_one;
    const Misread misread;
    const Mean mean;
    const std::vector<const sq::step::Step *> steps{&add_one, &misread, &mean};
    try {
        (void)learn_chain(con, input, steps);
        FAIL("learn did not throw");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "nothing named 'spread' was learned. Why: the names learned are: mean. Fix: read "
              "a name to_learn returns, or learn spread in to_learn.");
        CHECK(error.step() == "misread");
        CHECK(error.position() == 2);
    }
}

TEST_CASE("the learn statement is a tree, not text", "[compose]") {
    // DuckDB asks a parser extension's override first for every text it
    // parses on a connection (Parser::ParseQuery), so one that counts and
    // overrides nothing counts every parse; "fallback" lets DuckDB's own
    // parser go on.
    duckdb::DBConfig config;
    auto counter = duckdb::make_shared_ptr<ParserCalls>();
    duckdb::ParserExtension extension;
    extension.parser_override = count_parse;
    extension.parser_info = counter;
    duckdb::ParserExtension::Register(config, std::move(extension));
    duckdb::DuckDB db(nullptr, &config);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query("SET allow_parser_override_extension = 'fallback'")->HasError());

    const Input input = sq::compose::input(con, "SELECT * FROM (VALUES (1.0), (2.0), (3.0)) t(x)");
    CHECK(counter->calls > 0);
    const AddOne add_one;
    const Mean mean;
    const std::vector<const sq::step::Step *> steps{&add_one, &mean};

    counter->calls = 0;
    const auto values = learn_chain(con, input, steps);
    CHECK(counter->calls == 0);
    CHECK(learned_value(values.at(1), "x", "mean") == duckdb::Value::DOUBLE(3.0));

    // The counter sees a text query on the same connection.
    REQUIRE_FALSE(con.Query("SELECT 1")->HasError());
    CHECK(counter->calls > 0);
}

TEST_CASE("a lambda's column references point at the stage", "[compose]") {
    // Age beside age: a stage holds age under a name of its own (age_1), so
    // "age" left unpointed in a lambda's body would bind, without regard to
    // case, to Age. A parameter keeps its name, even one a column has.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input =
        sq::compose::input(con, R"(SELECT 1.0 AS "Age", 10.0 AS "age" UNION ALL SELECT 3.0, 30.0)");
    const Lambdas lambdas;
    const std::vector<const sq::step::Step *> steps{&lambdas};
    const auto values = learn_chain(con, input, steps);
    REQUIRE(values.size() == 1);
    CHECK(learned_value(values.front(), "Age", "outer") == duckdb::Value::DOUBLE(20.0));
    CHECK(learned_value(values.front(), "Age", "own") == duckdb::Value::DOUBLE(5.0));

    const auto statement = sq::compose::apply_chain(con, input, steps, values);
    REQUIRE(statement);
    const auto result = con.Query(sq::compose::apply_sql(*statement, con));
    INFO((result->HasError() ? result->GetError() : std::string()));
    REQUIRE(!result->HasError());
    std::vector<double> ages;
    while (const auto chunk = result->Fetch()) {
        for (std::size_t row = 0; row < chunk->size(); ++row) {
            ages.push_back(chunk->GetValue(0, row).GetValue<double>());
        }
    }
    // Age replaced by age's values, age passed through.
    std::ranges::sort(ages);
    CHECK(ages == std::vector<double>{10.0, 30.0});
}

TEST_CASE("nested lambdas keep their parameters and point their columns", "[compose]") {
    // The input holds columns named like both parameters. Each parameter
    // keeps its name in every lambda inside its own, so `p` read from
    // the inner body is the parameter, not the column of 100; the column
    // `age` is pointed at the stage, not at `Age`.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input =
        sq::compose::input(con, R"(SELECT 1.0 AS "Age", 10.0 AS "age", 100.0 AS "p", 1000.0 AS "q")"
                                R"( UNION ALL SELECT 3.0, 30.0, 100.0, 1000.0)");
    const NestedLambdas nested;
    const std::vector<const sq::step::Step *> steps{&nested};
    const auto values = learn_chain(con, input, steps);
    const auto statement = sq::compose::apply_chain(con, input, steps, values);
    REQUIRE(statement);
    const auto result = con.Query(sq::compose::apply_sql(*statement, con));
    INFO((result->HasError() ? result->GetError() : std::string()));
    REQUIRE(!result->HasError());
    std::vector<double> sums;
    while (const auto chunk = result->Fetch()) {
        for (std::size_t row = 0; row < chunk->size(); ++row) {
            sums.push_back(chunk->GetValue(0, row).GetValue<double>());
        }
    }
    // The sum over p in {1, 2} of p + 10 + age: 23 + 2 * age.
    std::ranges::sort(sums);
    CHECK(sums == std::vector<double>{43.0, 83.0});
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
