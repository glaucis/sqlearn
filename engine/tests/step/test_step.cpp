/// @file
/// The step contract: a learned value as `to_apply` sees it, a reference to
/// its slot while a chain learns and a constant once known, and the guard
/// that refuses a step defining sqlearn's own `learn` or `apply`.
#include "step/step.hpp"

#include "core/error.hpp"
#include "expr/tree.hpp"

#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cstdint>
#include <optional>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::core::StepError;
using sq::step::Applied;
using sq::step::ColumnValues;
using sq::step::labelled;
using sq::step::Learned;
using sq::step::Output;
using sq::step::refuse_builtin_method;
using sq::step::refuse_builtin_subclass;
using sq::step::refuse_reserved;
using sq::step::refuse_suffix_without_keep;

/// A mean, as a step learns one.
constexpr double mean = 41.2;

/// A DECIMAL(5, 2), 41.20: its unscaled value, width and scale.
constexpr std::int64_t unscaled = 4120;
constexpr std::uint8_t width = 5;
constexpr std::uint8_t scale = 2;

/// Return the value DuckDB gives an expression's SQL text when it runs it.
/// @param sql The expression.
/// @return The one value of `SELECT <sql>`, with the type DuckDB gives it.
duckdb::Value value_of(const std::string &sql) {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection connection(db);
    const auto result = connection.Query("SELECT " + sql);
    REQUIRE(result->HasError() == false);
    const auto chunk = result->Fetch();
    REQUIRE(chunk);
    return chunk->GetValue(0, 0);
}

/// Return the labels of what `labelled` gives.
/// @param applied What `to_apply` gave.
/// @param keep The `keep` setting.
/// @param suffix The `suffix` setting.
/// @return Each output's label, in order.
std::vector<std::string> labels_of(Applied applied, bool keep,
                                   const std::optional<std::string> &suffix) {
    std::vector<std::string> labels;
    auto given = labelled(std::move(applied), "scale", keep, suffix);
    labels.reserve(given.size());
    for (const Output &output : given) {
        labels.push_back(output.label);
    }
    return labels;
}

/// Return outputs of the given labels, each the column `a`.
/// @param labels The labels.
/// @return The outputs.
Applied outputs(const std::vector<std::string> &labels) {
    std::vector<Output> out;
    out.reserve(labels.size());
    for (const std::string &label : labels) {
        out.push_back({.label = label, .expression = sq::expr::column("a")});
    }
    return out;
}

} // namespace

TEST_CASE("a learned value is a reference to its slot while a chain learns", "[step]") {
    const std::array<std::pair<std::string, std::string>, 2> slots{{
        {"center", "v0"},
        {"scale", "v1"},
    }};
    const auto learned = Learned::references("l01_scale", slots);
    CHECK(sq::expr::to_sql(learned["center"]) == "l01_scale.v0");
    CHECK(sq::expr::to_sql(learned["scale"]) == "l01_scale.v1");
    CHECK(learned.value("center") == nullptr);
    CHECK(learned.names() == std::vector<std::string>{"center", "scale"});
}

TEST_CASE("a learned value is a constant once known", "[step]") {
    ColumnValues values{.column = "age", .values = {}};
    values.values.emplace_back("mean", duckdb::Value::DOUBLE(mean));
    values.values.emplace_back("rounded", duckdb::Value::DECIMAL(unscaled, width, scale));
    values.values.emplace_back(
        "cities", duckdb::Value::LIST(duckdb::LogicalType::VARCHAR,
                                      {duckdb::Value("Oslo"), duckdb::Value("Bergen")}));
    const auto learned = Learned::constants(values);

    const std::string mean_sql = sq::expr::to_sql(learned["mean"]);
    const duckdb::Value mean_read = value_of(mean_sql);
    CHECK(mean_read.type() == duckdb::LogicalType::DOUBLE);
    CHECK(mean_read == duckdb::Value::DOUBLE(mean));

    const std::string rounded = sq::expr::to_sql(learned["rounded"]);
    const duckdb::Value rounded_read = value_of(rounded);
    CHECK(rounded_read.type() == duckdb::LogicalType::DECIMAL(width, scale));
    CHECK(rounded_read == duckdb::Value::DECIMAL(unscaled, width, scale));

    const duckdb::Value *cities = learned.value("cities");
    REQUIRE(cities != nullptr);
    CHECK(cities->type() == duckdb::LogicalType::LIST(duckdb::LogicalType::VARCHAR));
    CHECK(*cities == values.values.at(2).second);
    REQUIRE(learned.value("mean") != nullptr);
    CHECK(*learned.value("mean") == duckdb::Value::DOUBLE(mean));
    CHECK(learned.names() == std::vector<std::string>{"mean", "rounded", "cities"});
}

TEST_CASE("a name nothing learned is refused", "[step]") {
    const std::array<std::pair<std::string, std::string>, 1> slots{{{"center", "v0"}}};
    const auto learned = Learned::references("l01_scale", slots);
    try {
        (void)learned["scale"];
        FAIL("learned[\"scale\"] did not throw");
    } catch (const StepError &error) {
        CHECK(std::string(error.what()) == "nothing named 'scale' was learned.");
        CHECK(error.why() == "the names learned are: center.");
        CHECK(error.fix() == "read a name to_learn returns, or learn scale in to_learn.");
    }
    CHECK(learned.value("scale") == nullptr);
}

TEST_CASE("a refusal of a name lists every name learned, or none", "[step]") {
    const std::array<std::string, 2> two{"center", "scale"};
    CHECK(sq::step::nothing_learned("x", two).why() == "the names learned are: center, scale.");
    CHECK(sq::step::nothing_learned("x", {}).why() == "the names learned are: none.");
}

TEST_CASE("reading a learned value is recorded, by name or by value", "[step]") {
    ColumnValues values{.column = "age", .values = {}};
    values.values.emplace_back("mean", duckdb::Value::DOUBLE(mean));
    const auto by_name = Learned::constants(values);
    CHECK_FALSE(by_name.was_read());
    (void)by_name["mean"];
    CHECK(by_name.was_read());
    const auto by_value = Learned::constants(values);
    (void)by_value.value("mean");
    CHECK(by_value.was_read());
}

TEST_CASE("constants are handed to to_apply as values only when asked", "[step]") {
    const ColumnValues values{.column = "age", .values = {}};
    CHECK_FALSE(Learned::constants(values).as_values());
    CHECK(Learned::constants(values, true).as_values());
}

TEST_CASE("a stand-in is its constant where one is given, else its slot", "[step]") {
    const std::array<std::pair<std::string, std::string>, 3> slots{{
        {"center", "v0"},
        {"scale", "v1"},
        {"range", "v2"},
    }};
    // A constant for the first, none for the second, and the list ends
    // before the third.
    const std::array<std::optional<duckdb::Value>, 2> constants{duckdb::Value::DOUBLE(mean),
                                                                std::nullopt};
    const auto learned = Learned::stand_ins("l01_scale", slots, constants);
    REQUIRE(learned.value("center") != nullptr);
    CHECK(*learned.value("center") == duckdb::Value::DOUBLE(mean));
    CHECK(value_of(sq::expr::to_sql(learned["center"])) == duckdb::Value::DOUBLE(mean));
    CHECK(learned.value("scale") == nullptr);
    CHECK(sq::expr::to_sql(learned["scale"]) == "l01_scale.v1");
    CHECK(learned.value("range") == nullptr);
    CHECK(sq::expr::to_sql(learned["range"]) == "l01_scale.v2");
}

TEST_CASE("a step declared static that needs a learned value says how it read it", "[step]") {
    for (const bool loops : {false, true}) {
        try {
            sq::step::refuse_declared_static("Step", 2, sq::step::NeedsLearned("cities", loops));
            FAIL("refuse_declared_static did not throw");
        } catch (const StepError &error) {
            CHECK(std::string(error.what()) ==
                  std::string("Step (step 2) is declared static, but its to_apply() ") +
                      (loops ? "loops over" : "uses") +
                      " learned.cities, which is only known after learning.");
            CHECK(error.position() == 2);
        }
    }
}

TEST_CASE("a subclass of sqlearn's own step is refused when its class is made", "[step]") {
    try {
        refuse_builtin_subclass("MyScale", "Scale");
        FAIL("refuse_builtin_subclass did not throw");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "MyScale subclasses Scale, a step of sqlearn's own. Why: a step of sqlearn's own "
              "learns and applies in sqlearn's engine, so no method a subclass defines would be "
              "called. Fix: subclass sq.Step, with to_learn and to_apply of your own.");
        CHECK(error.step() == "MyScale");
        CHECK(error.position() == 0);
    }
}

TEST_CASE("sqlearn's own step refuses a method asked of it from Python", "[step]") {
    try {
        refuse_builtin_method("standard", "to_apply");
        FAIL("refuse_builtin_method did not throw");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "standard.to_apply cannot be called: standard is a step of sqlearn's own. Why: a "
              "step of sqlearn's own learns and applies in sqlearn's engine, not through Python "
              "methods. Fix: use learn(data), apply(data) and .learned; for a step of your own, "
              "subclass sq.Step.");
        CHECK(error.step() == "standard");
        CHECK(error.position() == 0);
    }
}

TEST_CASE("a step defining learn is refused when its class is made", "[step]") {
    const std::array<std::string, 3> defined{"to_learn", "learn", "apply"};
    try {
        refuse_reserved("Clip", defined);
        FAIL("refuse_reserved did not throw");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "Clip defines learn, which reads data and is sqlearn's own. Why: inside a step, "
              "what to learn is to_learn, and how to apply it is to_apply. Fix: rename learn to "
              "to_learn.");
        CHECK(error.fix() == "rename learn to to_learn.");
        CHECK(error.step() == "Clip");
    }
}

TEST_CASE("a step defining apply is refused too", "[step]") {
    const std::array<std::string, 2> defined{"to_learn", "apply"};
    try {
        refuse_reserved("Clip", defined);
        FAIL("refuse_reserved did not throw");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "Clip defines apply, which reads data and is sqlearn's own. Why: inside a step, "
              "what to learn is to_learn, and how to apply it is to_apply. Fix: rename apply to "
              "to_apply.");
    }
    const std::array<std::string, 2> allowed{"to_learn", "to_apply"};
    CHECK_NOTHROW(refuse_reserved("Clip", allowed));
}

TEST_CASE("one expression replaces the column, or with keep is labelled by the step's name",
          "[step][keep]") {
    CHECK(labels_of(sq::expr::column("a"), false, std::nullopt) == std::vector<std::string>{""});
    CHECK(labels_of(sq::expr::column("a"), true, std::nullopt) ==
          std::vector<std::string>{"scale"});
}

TEST_CASE("with keep a suffix labels the output in place of the step's name", "[step][keep]") {
    CHECK(labels_of(sq::expr::column("a"), true, "z") == std::vector<std::string>{"z"});
    // Outputs keep their own labels; the column itself's becomes the suffix.
    CHECK(labels_of(outputs({"", "low"}), true, "z") == std::vector<std::string>{"z", "low"});
    CHECK(labels_of(outputs({"", "low"}), false, std::nullopt) ==
          std::vector<std::string>{"", "low"});
}

TEST_CASE("a suffix without keep is refused", "[step][keep]") {
    try {
        refuse_suffix_without_keep("scale", false, "z");
        FAIL("refuse_suffix_without_keep did not throw");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "scale has suffix='z' without keep=True. Why: suffix names the column keep adds "
              "beside each column it reads; without keep the output replaces the column under "
              "its own name, so the suffix would be ignored. Fix: pass keep=True to keep the "
              "column and add the output beside it, or leave suffix out.");
        CHECK(error.position() == 0);
    }
    CHECK_NOTHROW(refuse_suffix_without_keep("scale", true, "z"));
    CHECK_NOTHROW(refuse_suffix_without_keep("scale", false, std::nullopt));
}

TEST_CASE("an empty suffix is refused", "[step][keep]") {
    // An empty label means the column itself, so an empty suffix would give
    // the column twice; it names nothing, with keep or without.
    for (const bool keep : {true, false}) {
        try {
            refuse_suffix_without_keep("scale", keep, "");
            FAIL("refuse_suffix_without_keep did not throw");
        } catch (const StepError &error) {
            CHECK(error.message() ==
                  "scale has suffix='', an empty name. Why: suffix names the column keep adds "
                  "beside each column it reads, <column>_<suffix>; an empty suffix names "
                  "nothing. Fix: give suffix a name of its own, or leave it out and the "
                  "step's name labels the column.");
            CHECK(error.position() == 0);
        }
    }
}

namespace {

/// A step overriding nothing it need not: what a step declares by default.
class Plain final : public sq::step::Step {
public:
    [[nodiscard]] std::string name() const override { return "plain"; }

    [[nodiscard]] std::vector<std::string> inputs(const sq::step::Schema &schema) const override {
        (void)schema;
        return {};
    }

    [[nodiscard]] sq::step::Learns to_learn(const sq::step::Field &x) const override {
        (void)x;
        return {};
    }

    [[nodiscard]] Applied to_apply(const sq::step::Field &x,
                                   const Learned &learned) const override {
        (void)learned;
        return sq::expr::column(x.name);
    }

    [[nodiscard]] bool learns() const override { return false; }
};

} // namespace

TEST_CASE("a step declares nothing unless it says so", "[step][declarations]") {
    const Plain plain;
    CHECK_FALSE(plain.declared().has_value());
    CHECK_FALSE(plain.creates().has_value());
    CHECK_FALSE(plain.keeps_inputs());
    CHECK_FALSE(plain.copies_inputs());
    CHECK_FALSE(plain.identity().has_value());
    CHECK_FALSE(plain.declares_both_kinds());
}

TEST_CASE("declaring both kinds is refused with the step's name and position",
          "[step][declarations]") {
    try {
        sq::step::refuse_both_kinds("both", 2);
        FAIL("refuse_both_kinds did not throw");
    } catch (const StepError &error) {
        CHECK(error.message() ==
              "both (step 2) declares both static=True and dynamic=True, which contradict each "
              "other. Why: static says its outputs never depend on what it learns, dynamic that "
              "they do. Fix: declare one, or neither (sqlearn will then detect it).");
        CHECK(error.step() == "both");
        CHECK(error.position() == 2);
    }
}

TEST_CASE("a category's label is never the column itself, kept or not", "[step]") {
    // An encoder's empty category is `<column>_`, never the column: `keep`
    // leaves its label alone, and it keeps its mark (ADR 0035, rule 4).
    for (const bool keep : {false, true}) {
        std::vector<Output> given;
        given.push_back({.label = "", .expression = sq::expr::column("a"), .category = true});
        given.push_back({.label = "b", .expression = sq::expr::column("a"), .category = true});
        const auto out = labelled(std::move(given), "onehot", keep, std::nullopt);
        REQUIRE(out.size() == 2);
        CHECK(out.at(0).label.empty());
        CHECK(out.at(0).category);
        CHECK(out.at(1).label == "b");
    }
}
