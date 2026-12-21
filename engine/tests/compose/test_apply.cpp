/// @file
/// The apply query: each step's `to_apply` with its learned values written in
/// as constants, its outputs named as ADR 0035 says, the columns it does not
/// touch passed through in their order, and no learn stage. Its text, printed
/// once by DuckDB, reads back as the same query.
#include "compose/compose.hpp"
#include "compose/diagnose.hpp"
#include "memory/memory.hpp"

#include "core/error.hpp"
#include "expr/helpers.hpp"
#include "expr/tree.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include "duckdb/common/enums/cte_materialize.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"                     // IWYU pragma: keep
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/expression/constant_expression.hpp"
#include "duckdb/parser/literal.hpp"
#include "duckdb/parser/parsed_data/copy_info.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/parser_options.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/sql_statement.hpp"
#include "duckdb/parser/statement/copy_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp" // IWYU pragma: keep
#include "duckdb/parser/tableref/emptytableref.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <format>
#include <limits>
#include <optional>
// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

namespace {

using sq::compose::Input;
using sq::step::Applied;
using sq::step::Field;
using sq::step::Learned;
using sq::step::Learns;
using sq::step::Output;
using sq::step::Schema;
using sq::step::Values;

/// A call of two arguments.
sq::expr::Tree binary(std::string_view function, sq::expr::Tree left, sq::expr::Tree right) {
    std::vector<sq::expr::Tree> args;
    args.push_back(std::move(left));
    args.push_back(std::move(right));
    return sq::expr::call(function, std::move(args));
}

/// A step over the columns it is given that replaces each by its learned
/// value `v`, or, given an offset, by `x + v`.
class Written final : public sq::step::Step {
public:
    Written(std::vector<std::string> names, bool offset)
        : names_(std::move(names)), offset_(offset) {}

    [[nodiscard]] std::string name() const override { return "written"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return names_;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        std::vector<sq::expr::Tree> args;
        args.push_back(sq::expr::column(x.name));
        Learns learns;
        learns.push_back({.name = "v", .aggregate = sq::expr::call("any_value", std::move(args))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        if (offset_) {
            return binary("+", sq::expr::column(x.name), learned["v"].Copy());
        }
        return learned["v"].Copy();
    }

    [[nodiscard]] bool learns() const override { return true; }

private:
    std::vector<std::string> names_;
    bool offset_;
};

/// A step learning nothing that gives, for each column it reads, one output
/// a label, each the column itself.
class Labelled final : public sq::step::Step {
public:
    Labelled(std::vector<std::string> names, std::vector<std::string> labels)
        : names_(std::move(names)), labels_(std::move(labels)) {}

    [[nodiscard]] std::string name() const override { return "labelled"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return names_;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        (void)x;
        return {};
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        std::vector<Output> outputs;
        outputs.reserve(labels_.size());
        for (const std::string &label : labels_) {
            outputs.push_back({.label = label, .expression = sq::expr::column(x.name)});
        }
        return outputs;
    }

    [[nodiscard]] bool learns() const override { return false; }

private:
    std::vector<std::string> names_;
    std::vector<std::string> labels_;
};

/// A step learning `v` over `x` that declares the kind it is given, or
/// none, and keeps whether `to_apply` was handed its values as values.
class Kinded final : public sq::step::Step {
public:
    explicit Kinded(std::optional<sq::step::Kind> kind) : kind_(kind) {}

    [[nodiscard]] std::string name() const override { return "kinded"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {"x"};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        std::vector<sq::expr::Tree> args;
        args.push_back(sq::expr::column(x.name));
        Learns learns;
        learns.push_back({.name = "v", .aggregate = sq::expr::call("max", std::move(args))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        as_values_ = learned.as_values();
        (void)x;
        return learned["v"].Copy();
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<sq::step::Kind> declared() const override { return kind_; }

    /// Return whether the last `to_apply` took its values as values.
    [[nodiscard]] bool as_values() const { return as_values_; }

private:
    std::optional<sq::step::Kind> kind_;
    mutable bool as_values_ = false;
};

/// A step learning nothing whose output is the expression it is given, as
/// a broken step of ADR 0075 writes one: a column the data lacks, or a
/// function DuckDB lacks.
class Broken final : public sq::step::Step {
public:
    explicit Broken(sq::expr::Tree output) : output_(std::move(output)) {}

    [[nodiscard]] std::string name() const override { return "broken"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {"x"};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        (void)x;
        return {};
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)x;
        (void)learned;
        return output_->Copy();
    }

    [[nodiscard]] bool learns() const override { return false; }

    /// A user's step: its failure is its own.
    [[nodiscard]] bool built_in() const override { return false; }

private:
    sq::expr::Tree output_;
};

/// A step learning nothing that adds one to each column it reads, with the
/// `keep` and `suffix` it is given.
class Kept final : public sq::step::Step {
public:
    Kept(std::vector<std::string> names, bool keep, std::optional<std::string> suffix)
        : names_(std::move(names)), keep_(keep), suffix_(std::move(suffix)) {}

    [[nodiscard]] std::string name() const override { return "kept"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return names_;
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        (void)x;
        return {};
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)learned;
        return binary("+", sq::expr::column(x.name), sq::expr::constant(duckdb::Value::INTEGER(1)));
    }

    [[nodiscard]] bool learns() const override { return false; }

    [[nodiscard]] bool keep() const override { return keep_; }

    [[nodiscard]] std::optional<std::string> suffix() const override { return suffix_; }

private:
    std::vector<std::string> names_;
    bool keep_;
    std::optional<std::string> suffix_;
};

/// Return a query result's first row.
std::vector<duckdb::Value> row_of(duckdb::QueryResult &result) {
    const auto chunk = result.Fetch();
    REQUIRE(chunk);
    std::vector<duckdb::Value> row;
    row.reserve(chunk->ColumnCount());
    for (std::size_t column = 0; column < chunk->ColumnCount(); ++column) {
        row.push_back(chunk->GetValue(column, 0));
    }
    return row;
}

/// Return the value of a one-value query.
duckdb::Value value_of(duckdb::Connection &con, const std::string &sql) {
    INFO(sql);
    const auto result = con.Query("SELECT " + sql);
    REQUIRE_FALSE(result->HasError());
    return row_of(*result).at(0);
}

/// Return the names of a statement's stages, in order.
std::vector<std::string> stages_of(const duckdb::SelectStatement &statement) {
    std::vector<std::string> stages;
    for (const auto &[name, info] : statement.node->cte_map.map) {
        stages.push_back(name.GetIdentifierName());
    }
    return stages;
}

/// Return the column names of a query's result.
std::vector<std::string> names_of(duckdb::QueryResult &result) {
    std::vector<std::string> names;
    for (const auto &name : result.GetNames()) {
        names.push_back(name.GetIdentifierName());
    }
    return names;
}

/// Return the apply query of one step over a query, as text.
std::string apply_text(duckdb::Connection &con, std::string_view sql, const sq::step::Step &step,
                       std::span<const Values> values) {
    const Input input = sq::compose::input(con, sql);
    const std::vector<const sq::step::Step *> steps{&step};
    const auto statement = sq::compose::apply_chain(con, input, steps, values);
    REQUIRE(statement);
    return sq::compose::apply_sql(*statement, con);
}

} // namespace

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each value is read off
// the rows its test writes.

TEST_CASE("a learned value written into the apply query reads back as the same type",
          "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query("CREATE TYPE mood AS ENUM ('sad', 'ok', 'it''s')")->HasError());

    std::vector<duckdb::Value> cases;
    for (const std::string sql : {
             "true",
             "CAST(-128 AS TINYINT)",
             "CAST(-32768 AS SMALLINT)",
             "CAST(-2147483648 AS INTEGER)",
             "CAST(-9223372036854775808 AS BIGINT)",
             "CAST('-170141183460469231731687303715884105728' AS HUGEINT)",
             "CAST(255 AS UTINYINT)",
             "CAST(65535 AS USMALLINT)",
             "CAST(4294967295 AS UINTEGER)",
             "CAST('18446744073709551615' AS UBIGINT)",
             "CAST('340282366920938463463374607431768211455' AS UHUGEINT)",
             "CAST(1.5 AS FLOAT)",
             "CAST('NaN' AS FLOAT)",
             "CAST('-0.0' AS FLOAT)",
             "CAST(0.1 AS DOUBLE)",
             "CAST('NaN' AS DOUBLE)",
             "CAST('-0.0' AS DOUBLE)",
             "CAST('-inf' AS DOUBLE)",
             "CAST(1.7976931348623157e308 AS DOUBLE)",
             "CAST('-123456789012345.678' AS DECIMAL(18,3))",
             "CAST('-1234567890123456789012345678.0123456789' AS DECIMAL(38,10))",
             "CAST(NULL AS INTEGER)",
             "DATE '2024-02-29'",
             "TIME '23:59:59.999999'",
             "TIMESTAMP '2024-02-29 23:59:59.999999'",
             "CAST('2024-02-29 23:59:59.123456789' AS TIMESTAMP_NS)",
             "CAST('2024-02-29 12:00:00+05' AS TIMESTAMPTZ)",
             "INTERVAL '-1 month 2 days 3 microseconds'",
             "CAST('a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11' AS UUID)",
             "CAST('ok' AS ENUM('sad', 'ok'))",
             "CAST('it''s' AS mood)",
             "CAST([1, 2, NULL] AS TINYINT[])",
             "CAST([] AS TINYINT[])",
             "CAST([[1], [2, 3], []] AS TINYINT[][])",
             "{'a': CAST(1 AS TINYINT), 'b': 'x', 'c': CAST([1] AS TINYINT[])}",
             "MAP {CAST(1 AS TINYINT): CAST(2 AS TINYINT), CAST(3 AS TINYINT): NULL}",
             "CAST([1, 2, 3] AS TINYINT[3])",
             "CAST([0.5, -0.0] AS DOUBLE[2])",
             "CAST('23:59:59.999999+05:30' AS TIMETZ)",
             "CAST('2024-02-29 23:59:59' AS TIMESTAMP_S)",
             "CAST('2024-02-29 23:59:59.123' AS TIMESTAMP_MS)",
             "CAST('23:59:59.123456789' AS TIME_NS)",
             "CAST('0101100' AS BIT)",
             "CAST('-123456789012345678901234567890123456789012345678901234567890' AS BIGNUM)",
             "CAST(union_value(k := CAST(2 AS TINYINT)) AS UNION(n VARCHAR, k TINYINT))",
             "CAST(union_value(n := 'it''s') AS UNION(n VARCHAR, k TINYINT))",
             "CAST(union_value(k := CAST(2 AS TINYINT)) AS UNION(k TINYINT))",
             "CAST(NULL AS UNION(n VARCHAR, k TINYINT))",
         }) {
        cases.push_back(value_of(con, sql));
    }
    cases.push_back(duckdb::Value::FLOAT(std::numeric_limits<float>::denorm_min()));
    cases.push_back(duckdb::Value::DOUBLE(std::numeric_limits<double>::denorm_min()));
    cases.emplace_back("it's a \\ back-slash, ünïcödé, 日本, \"quoted\"");
    cases.push_back(duckdb::Value::BLOB_RAW(std::string("\0\xff'\\\"", 5)));

    const Written step({"x"}, false);
    for (const duckdb::Value &value : cases) {
        INFO(value.type().ToString() << " " << value.ToString());
        const std::vector<Values> values{{{.column = "x", .values = {{"v", value}}}}};
        const std::string text = apply_text(con, "SELECT 1 AS x", step, values);
        INFO(text);
        const auto result = con.Query(text);
        REQUIRE_FALSE(result->HasError());
        CHECK(result->GetTypes().at(0) == value.type());
        const duckdb::Value back = row_of(*result).at(0);
        CHECK(back.type() == value.type());
        CHECK(back.IsNull() == value.IsNull());
        CHECK(back.ToString() == value.ToString());
    }
}

TEST_CASE("a learned value nested 250 levels deep reads back, written in time short of cubic "
          "in its depth",
          "[compose][apply][slow]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Written step({"x"}, false);
    // A TINYINT leaf (G2's case of a text that did not read back) inside
    // lists and structs, one level each in turn.
    const auto nested = [](std::size_t depth) {
        duckdb::Value value = duckdb::Value::TINYINT(-7);
        for (std::size_t level = 0; level < depth; ++level) {
            if (level % 2 == 0) {
                value = duckdb::Value::LIST(value.type(), {value});
            } else {
                duckdb::child_list_t<duckdb::Value> fields;
                fields.emplace_back("a", value);
                value = duckdb::Value::STRUCT(std::move(fields));
            }
        }
        return value;
    };
    const duckdb::Value deep = nested(250);
    {
        const std::vector<Values> values{{{.column = "x", .values = {{"v", deep}}}}};
        const std::string text = apply_text(con, "SELECT 1 AS x", step, values);
        INFO(text);
        const auto result = con.Query(text);
        REQUIRE_FALSE(result->HasError());
        CHECK(result->GetTypes().at(0) == deep.type());
        CHECK(row_of(*result).at(0).ToString() == deep.ToString());
    }

    // The compositor's own work, the apply statement built with the value
    // written in and printed, timed apart from DuckDB's binding of the text:
    // that grows about seven times a doubling for any value of so deep a
    // type, a prepared parameter's too (0.012 s at 125 levels, 0.11 s at 250,
    // on the Mac), and is DuckDB's, not the constant's. The fastest of 20 runs
    // of 10 statements each.
    const Input input = sq::compose::input(con, "SELECT 1 AS x");
    const std::vector<const sq::step::Step *> steps{&step};
    const auto seconds = [&](const duckdb::Value &value) {
        const std::vector<Values> values{{{.column = "x", .values = {{"v", value}}}}};
        auto fastest = std::chrono::steady_clock::duration::max();
        std::size_t printed = 0;
        for (int run = 0; run < 20; ++run) {
            const auto start = std::chrono::steady_clock::now();
            for (int statement = 0; statement < 10; ++statement) {
                printed += sq::compose::apply_chain(con, input, steps, values)->ToString().size();
            }
            fastest = std::min(fastest, std::chrono::steady_clock::now() - start);
        }
        CHECK(printed > 0);
        return std::chrono::duration<double>(fastest).count();
    };
    const double half = seconds(nested(125));
    const double full = seconds(deep);
    INFO("125 levels " << half << " s, 250 levels " << full << " s");
    // G2's cost, cubic, gave eight times a doubling. DuckDB's own
    // ConstantExpression::FromValue and ToString, which write and print the
    // value, each look at a level's whole type or text, so the doubling
    // takes about three to four times (3.0 on the Mac at these depths): six
    // is the bound, between the two, with room for a slow runner's noise.
    CHECK(full < 6 * half);
}

TEST_CASE("untouched columns pass through in their order", "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Written step({"x"}, true);
    const std::vector<Values> values{
        {{.column = "x", .values = {{"v", duckdb::Value::DOUBLE(0.5)}}}}};
    const std::string text =
        apply_text(con, R"(SELECT 'a' AS "A", 1.0 AS x, 2 AS "my col", 3 AS a_1)", step, values);
    const auto result = con.Query(text);
    REQUIRE_FALSE(result->HasError());
    CHECK(names_of(*result) == std::vector<std::string>{"A", "x", "my col", "a_1"});
    const auto row = row_of(*result);
    CHECK(row.at(0) == duckdb::Value("a"));
    CHECK(row.at(1).GetValue<double>() == 1.5);
    CHECK(row.at(2) == duckdb::Value::INTEGER(2));
    CHECK(row.at(3) == duckdb::Value::INTEGER(3));
}

TEST_CASE("Age, age and age_1 come back under their own names and values", "[compose][apply]") {
    // A stage holds age, beside Age, under a name of its own that must never
    // be a column of the data's; the last select names each column back.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Written step({"age"}, true);
    const std::vector<Values> values{
        {{.column = "age", .values = {{"v", duckdb::Value::DOUBLE(0.5)}}}}};
    const std::string text =
        apply_text(con, R"(SELECT 1.0 AS "Age", 10.0 AS "age", 100.0 AS "age_1")", step, values);
    INFO(text);
    const auto result = con.Query(text);
    REQUIRE_FALSE(result->HasError());
    CHECK(names_of(*result) == std::vector<std::string>{"Age", "age", "age_1"});
    const auto row = row_of(*result);
    CHECK(row.at(0).GetValue<double>() == 1.0);
    CHECK(row.at(1).GetValue<double>() == 10.5);
    CHECK(row.at(2).GetValue<double>() == 100.0);
}

TEST_CASE("apply has no learn stage", "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x, 2.0 AS y");
    const Written first({"x"}, true);
    const Written second({"y"}, true);
    const std::vector<const sq::step::Step *> steps{&first, &second};
    const std::vector<Values> values{
        {{.column = "x", .values = {{"v", duckdb::Value::DOUBLE(10.0)}}}},
        {{.column = "y", .values = {{"v", duckdb::Value::DOUBLE(20.0)}}}}};
    const auto statement = sq::compose::apply_chain(con, input, steps, values);
    REQUIRE(statement);
    CHECK(stages_of(*statement) ==
          std::vector<std::string>{"source", "s01_written", "s02_written"});
    for (const auto &[name, info] : statement->node->cte_map.map) {
        CHECK(info->materialized != duckdb::CTEMaterialize::CTE_MATERIALIZE_ALWAYS);
    }
    const auto result = con.Query(sq::compose::apply_sql(*statement, con));
    REQUIRE_FALSE(result->HasError());
    CHECK(names_of(*result) == std::vector<std::string>{"x", "y"});
    const auto row = row_of(*result);
    CHECK(row.at(0).GetValue<double>() == 11.0);
    CHECK(row.at(1).GetValue<double>() == 22.0);
}

TEST_CASE("a created column clashing without regard to case is numbered, as ADR 0035 says",
          "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const std::vector<Values> none{{}};

    // Numbered in the sorted order of the labels: NULL, Oslo, oslo.
    const Labelled cities({"city"}, {"Oslo", "oslo", "NULL"});
    const auto first = con.Query(apply_text(con, "SELECT 'Oslo' AS city", cities, none));
    REQUIRE_FALSE(first->HasError());
    CHECK(names_of(*first) == std::vector<std::string>{"city_Oslo", "city_oslo_2", "city_NULL"});

    // An input column is never renamed: the created one is.
    const Labelled kept({"x"}, {"", "a", "A"});
    const auto second =
        con.Query(apply_text(con, "SELECT 1 AS x, 2 AS x_a, 3 AS x_a_2", kept, none));
    REQUIRE_FALSE(second->HasError());
    CHECK(names_of(*second) == std::vector<std::string>{"x", "x_a_4", "x_A_3", "x_a", "x_a_2"});

    // The next step sees the same names: it reads city_oslo_2, which a
    // column that does not reach it would refuse.
    const Input input = sq::compose::input(con, "SELECT 'Oslo' AS city");
    const Labelled after({"city_oslo_2"}, {""});
    const std::vector<const sq::step::Step *> steps{&cities, &after};
    const std::vector<Values> nothing{{}, {}};
    const auto statement = sq::compose::apply_chain(con, input, steps, nothing);
    const auto chained = con.Query(sq::compose::apply_sql(*statement, con));
    REQUIRE_FALSE(chained->HasError());
    CHECK(names_of(*chained) == std::vector<std::string>{"city_Oslo", "city_oslo_2", "city_NULL"});
}

TEST_CASE("keep keeps the column under its own name and adds the output beside it",
          "[compose][apply][keep]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const std::vector<Values> none{{}};

    // The output is named after the step, the column kept as it was.
    const Kept named({"age"}, true, std::nullopt);
    const auto first = con.Query(apply_text(con, "SELECT 1 AS age, 7 AS other", named, none));
    REQUIRE_FALSE(first->HasError());
    CHECK(names_of(*first) == std::vector<std::string>{"age", "age_kept", "other"});
    const auto row = row_of(*first);
    CHECK(row.at(0).GetValue<int>() == 1);
    CHECK(row.at(1).GetValue<int>() == 2);
    CHECK(row.at(2).GetValue<int>() == 7);

    // A suffix names it instead.
    const Kept suffixed({"age"}, true, "z");
    const auto second = con.Query(apply_text(con, "SELECT 1 AS age", suffixed, none));
    REQUIRE_FALSE(second->HasError());
    CHECK(names_of(*second) == std::vector<std::string>{"age", "age_z"});

    // A clash with a column the data has is numbered; the data's keeps its name.
    const auto third = con.Query(apply_text(con, "SELECT 1 AS age, 5 AS AGE_Z", suffixed, none));
    REQUIRE_FALSE(third->HasError());
    CHECK(names_of(*third) == std::vector<std::string>{"age", "age_z_2", "AGE_Z"});
}

TEST_CASE("a suffix without keep is refused, naming the step and its position",
          "[compose][apply][keep]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1 AS age");
    const Kept step({"age"}, false, "z");
    const std::vector<const sq::step::Step *> steps{&step};
    const std::vector<Values> none{{}};
    try {
        (void)sq::compose::apply_chain(con, input, steps, none);
        FAIL("apply did not refuse a suffix without keep");
    } catch (const sq::core::StepError &error) {
        CHECK(error.step() == "kept");
        CHECK(error.position() == 1);
    }
}

TEST_CASE("a step reads a column whatever the case it names it in, under the data's spelling",
          "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // DuckDB finds `age` for `AGE`: the step reads the column the data has.
    const Input input = sq::compose::input(con, "SELECT 1 AS age, 2 AS other");
    const Kept step({"AGE"}, false, std::nullopt);
    const std::vector<const sq::step::Step *> steps{&step};
    const std::vector<Values> none{{}};
    const auto statement = sq::compose::apply_chain(con, input, steps, none);
    const auto result = con.Query(sq::compose::apply_sql(*statement, con));
    REQUIRE_FALSE(result->HasError());
    CHECK(names_of(*result) == std::vector<std::string>{"age", "other"});
    const auto row = row_of(*result);
    CHECK(row.at(0).GetValue<int>() == 2);
    CHECK(row.at(1).GetValue<int>() == 2);
    // A column the data lacks in any case is still refused.
    const Kept absent({"gone"}, false, std::nullopt);
    const std::vector<const sq::step::Step *> missing{&absent};
    CHECK_THROWS_AS(sq::compose::apply_chain(con, input, missing, none), sq::core::StepError);
}

/// A step choosing columns by the names written in a selector.
class Choosing final : public sq::step::Step {
public:
    explicit Choosing(sq::select::Selector cols) : cols_(std::move(cols)) {}

    [[nodiscard]] std::string name() const override { return "choosing"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        return cols_.resolve(sq::step::selectable(schema));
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

    [[nodiscard]] std::optional<sq::select::Selector> cols() const override { return cols_; }

private:
    sq::select::Selector cols_;
};

TEST_CASE("a name matching two columns by case alone is refused as ambiguous, one written in a "
          "rule that matches none is refused as missing",
          "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // A schema given directly: DuckDB renames such twins in a relation.
    Input input = sq::compose::input(con, "SELECT 1 AS age, 2 AS other");
    input.schema = {{.name = "age", .type = duckdb::LogicalType::INTEGER},
                    {.name = "Age", .type = duckdb::LogicalType::INTEGER}};
    const Choosing twins(sq::select::Selector::cols({"AGE"}));
    const std::vector<const sq::step::Step *> ambiguous{&twins};
    const std::vector<Values> none{{}};
    try {
        (void)sq::compose::apply_chain(con, input, ambiguous, none);
        FAIL("apply did not refuse an ambiguous name");
    } catch (const sq::core::StepError &error) {
        CHECK(error.message() ==
              "choosing reads the column 'AGE', which matches more than one column by case: "
              "'age', 'Age'. Why: DuckDB finds a column whatever the case, and cannot tell which "
              "of these is meant. Fix: write the name exactly, as one of them.");
        CHECK(error.step() == "choosing");
        CHECK(error.position() == 1);
    }
    // Exactly named, it is read; a name inside a rule that matches none is refused.
    const Choosing exact(sq::select::Selector::cols({"Age"}));
    const std::vector<const sq::step::Step *> fine{&exact};
    CHECK_NOTHROW(sq::compose::apply_chain(con, input, fine, none));
    const Choosing missing(sq::select::Selector::cols({"gone"}) | sq::select::Selector::numeric());
    const std::vector<const sq::step::Step *> absent{&missing};
    CHECK_THROWS_AS(sq::compose::apply_chain(con, input, absent, none), sq::core::StepError);
}

TEST_CASE("apply refuses in learn's order: every step's settings before any column",
          "[compose][apply][keep]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1 AS age");
    // Step 1 reads a column the data lacks; step 2 has a suffix without keep.
    // Learning refuses the settings of every step before it reads a column,
    // so apply names step 2, as learn does.
    const Kept absent({"gone"}, false, std::nullopt);
    const Kept suffixed({"age"}, false, "z");
    const std::vector<const sq::step::Step *> steps{&absent, &suffixed};
    const std::vector<Values> none{{}, {}};
    try {
        (void)sq::compose::apply_chain(con, input, steps, none);
        FAIL("apply did not refuse");
    } catch (const sq::core::StepError &error) {
        CHECK(error.step() == "kept");
        CHECK(error.position() == 2);
    }
}

TEST_CASE("a marker in a step's to_apply is a bug", "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // A step's to_apply holding a marker is a bug: markers are learned.
    class Marked final : public sq::step::Step {
    public:
        [[nodiscard]] std::string name() const override { return "marked"; }
        [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
            (void)schema;
            return {"x"};
        }
        [[nodiscard]] Learns to_learn(const Field &x) const override {
            (void)x;
            return {};
        }
        [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
            (void)learned;
            std::vector<sq::expr::Tree> args;
            args.push_back(sq::expr::column(x.name));
            return sq::expr::call("__sqlearn_std", std::move(args));
        }
        [[nodiscard]] bool learns() const override { return false; }
    };
    const Marked marked;
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    const std::vector<const sq::step::Step *> steps{&marked};
    const std::vector<Values> none{{}};
    CHECK_THROWS_AS(sq::compose::apply_chain(con, input, steps, none), sq::core::Error);
}

TEST_CASE("an apply query whose text reads back as another type is refused", "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // A constant's literal holds no type: DuckDB binds a BOOLEAN literal by
    // its kind and prints its text, so one whose text is "1" binds as
    // BOOLEAN in the tree and reads back as INTEGER. No learned value is
    // written so (FromValue never is); it shows the guard firing.
    // The column first, then after one that reads back as it is: every
    // column is checked.
    for (const bool after_another : {false, true}) {
        INFO(after_another);
        auto node = duckdb::make_uniq<duckdb::SelectNode>();
        if (after_another) {
            auto plain = sq::expr::constant(duckdb::Value::INTEGER(1));
            plain->SetAlias(duckdb::Identifier("a"));
            node->select_list.push_back(std::move(plain));
        }
        auto constant = duckdb::ConstantExpression::FromLiteral(
            duckdb::Literal(duckdb::LiteralKind::BOOLEAN, "1"));
        constant->SetAlias(duckdb::Identifier("flag"));
        node->select_list.push_back(std::move(constant));
        node->from_table = duckdb::make_uniq<duckdb::EmptyTableRef>();
        duckdb::SelectStatement statement;
        statement.node = std::move(node);
        try {
            (void)sq::compose::apply_sql(statement, con);
            FAIL("apply_sql did not refuse a text that reads back as INTEGER");
        } catch (const sq::core::Error &error) {
            const std::string message = error.what();
            INFO(message);
            CHECK(message ==
                  "the apply query's column 'flag' of type BOOLEAN reads back as 'flag' of type "
                  "INTEGER");
        }
    }
}

/// Return the apply statement of a step adding one to `a`, over a row whose
/// text holds a quote.
duckdb::unique_ptr<duckdb::SelectStatement> plus_one(duckdb::Connection &con) {
    const Kept kept({"a"}, false, std::nullopt);
    const Input input = sq::compose::input(con, "SELECT 1 AS a, 'it''s' AS b");
    const std::vector<const sq::step::Step *> steps{&kept};
    const std::vector<Values> none{{}};
    return sq::compose::apply_chain(con, input, steps, none);
}

/// Return the options a copy statement gives a format, by name.
std::vector<std::string> option_names(const duckdb::CopyInfo &info) {
    std::vector<std::string> names;
    for (const auto &[name, values] : info.options) {
        (void)values;
        names.push_back(name.GetIdentifierName());
    }
    return names;
}

/// A folder of its own under the system's temporary folder, removed with
/// everything in it when the test ends.
class Folder {
public:
    Folder()
        : path_(std::filesystem::temp_directory_path() /
                std::format("sqlearn-copy-{}",
                            std::chrono::steady_clock::now().time_since_epoch().count())) {
        std::filesystem::create_directories(path_);
    }
    Folder(const Folder &) = delete;
    Folder(Folder &&) = delete;
    Folder &operator=(const Folder &) = delete;
    Folder &operator=(Folder &&) = delete;
    ~Folder() {
        std::error_code ignored;
        std::filesystem::remove_all(path_, ignored);
    }

    /// Return a file's path in it, as UTF-8 text.
    [[nodiscard]] std::string file(std::string_view name) const {
        const auto utf8 = (path_ / std::filesystem::path(name)).u8string();
        return {utf8.begin(), utf8.end()};
    }

private:
    std::filesystem::path path_;
};

TEST_CASE("a copy statement writes the apply query to a file, its path a string of the tree",
          "[compose][apply][copy]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const auto statement = plus_one(con);
    const std::string path = "it's here.out";
    for (const auto format : {sq::compose::FileFormat::parquet, sq::compose::FileFormat::csv,
                              sq::compose::FileFormat::json}) {
        const auto copy = sq::compose::copy_statement(*statement, path, format);
        REQUIRE(copy->info);
        const duckdb::CopyInfo &info = *copy->info;
        const std::string name(sq::compose::format_name(format));
        INFO(name);
        CHECK(!info.is_from);
        CHECK(info.file_path == path);
        CHECK(info.file_path_expression == nullptr);
        CHECK(info.format == name);
        CHECK(!info.is_format_auto_detected);
        REQUIRE(info.select_statement);
        CHECK(info.select_statement->Equals(statement->node.get()));
        if (format == sq::compose::FileFormat::csv) {
            CHECK(option_names(info) == std::vector<std::string>{"header"});
            CHECK(info.options.at(duckdb::Identifier("header")).at(0) ==
                  duckdb::Value::BOOLEAN(true));
        } else if (format == sq::compose::FileFormat::json) {
            CHECK(option_names(info) == std::vector<std::string>{"array"});
            CHECK(info.options.at(duckdb::Identifier("array")).at(0) ==
                  duckdb::Value::BOOLEAN(false));
        } else {
            CHECK(option_names(info).empty());
        }
    }
    CHECK(std::string(sq::compose::format_name(sq::compose::FileFormat::parquet)) == "parquet");
    CHECK(std::string(sq::compose::format_name(sq::compose::FileFormat::csv)) == "csv");
    CHECK(std::string(sq::compose::format_name(sq::compose::FileFormat::json)) == "json");
}

TEST_CASE("write has DuckDB write each file, which reads back as the rows applied",
          "[compose][apply][copy]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const auto statement = plus_one(con);
    const Folder folder;
    const std::vector<std::pair<sq::compose::FileFormat, std::string>> readers{
        {sq::compose::FileFormat::parquet, "read_parquet"},
        {sq::compose::FileFormat::csv, "read_csv"},
        {sq::compose::FileFormat::json, "read_json"},
    };
    for (const auto &[format, reader] : readers) {
        const std::string path = folder.file(std::format("it's {}.out", reader));
        INFO(path);
        sq::compose::write(con, *statement, path, format);
        const auto result =
            con.Query(std::format("SELECT a, b FROM {}($1)", reader), duckdb::Value(path));
        INFO(result->GetError());
        REQUIRE_FALSE(result->HasError());
        const auto row = row_of(*result);
        CHECK(row.at(0).GetValue<std::int64_t>() == 2);
        CHECK(row.at(1).ToString() == "it's");
    }
}

TEST_CASE("write refuses a folder that does not exist, naming the path", "[compose][apply][copy]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const auto statement = plus_one(con);
    const Folder folder;
    const std::string path = folder.file("missing/it.parquet");
    try {
        sq::compose::write(con, *statement, path, sq::compose::FileFormat::parquet);
        FAIL("write did not refuse a folder that does not exist");
    } catch (const sq::core::UserError &error) {
        const std::string message = error.message();
        INFO(message);
        CHECK(message.starts_with(std::format("DuckDB could not write the file '{}'.", path)));
        CHECK(message.contains("Fix: "));
    }
}

/// Return a SELECT statement parsed from text.
duckdb::unique_ptr<duckdb::SelectStatement> select_of(duckdb::Connection &con,
                                                      const std::string &sql) {
    auto statements = con.ExtractStatements(sql);
    REQUIRE(statements.size() == 1);
    return duckdb::unique_ptr_cast<duckdb::SQLStatement, duckdb::SelectStatement>(
        std::move(statements.front()));
}

TEST_CASE("a copy refused at bind says so, its fix not about the folder",
          "[compose][apply][copy]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // DuckDB's binder refuses the select inside the COPY: no folder is at fault.
    const auto statement = select_of(con, "SELECT missing_column");
    const Folder folder;
    const std::string path = folder.file("bound.parquet");
    try {
        sq::compose::write(con, *statement, path, sq::compose::FileFormat::parquet);
        FAIL("write did not refuse a select DuckDB cannot bind");
    } catch (const sq::compose::Refused &error) {
        const std::string message = error.message();
        INFO(message);
        CHECK(message.starts_with(std::format("DuckDB could not write the file '{}'.", path)));
        CHECK(message.contains("refused before it ran"));
        CHECK_FALSE(message.substr(message.find("Fix: ")).contains("folder"));
    }
}

TEST_CASE("a copy failing while running has its own fix", "[compose][apply][copy]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // The conversion fails on the second row, while the COPY runs.
    const auto statement =
        select_of(con, "SELECT CAST(x AS INTEGER) AS n FROM (VALUES ('1'), ('a')) v(x)");
    const Folder folder;
    const std::string path = folder.file("running.parquet");
    try {
        sq::compose::write(con, *statement, path, sq::compose::FileFormat::parquet);
        FAIL("write did not fail on a value it cannot convert");
    } catch (const sq::compose::Refused &error) {
        const std::string message = error.message();
        INFO(message);
        CHECK(message.starts_with(std::format("DuckDB could not write the file '{}'.", path)));
        CHECK(message.contains("failed while running"));
        CHECK_FALSE(message.substr(message.find("Fix: ")).contains("folder"));
    }
}

TEST_CASE("write out of memory says the steps were applying", "[compose][apply][copy]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Kept kept({"a"}, false, std::nullopt);
    const Input input = sq::compose::input(
        con, "SELECT i AS a, repeat(chr(65 + (i % 26)::INT), 1000) AS s FROM range(300000) r(i)");
    const std::vector<const sq::step::Step *> steps{&kept};
    const std::vector<Values> none{{}};
    const auto statement = sq::compose::apply_chain(con, input, steps, none);
    // A Parquet row group of 1,000-character texts, past a 32 MB limit with
    // nowhere to spill.
    for (const char *setting :
         {"SET threads = 1", "SET temp_directory = ''", "SET memory_limit = '32MB'"}) {
        REQUIRE_FALSE(con.Query(setting)->HasError());
    }
    const Folder folder;
    try {
        sq::compose::write(con, *statement, folder.file("wide.parquet"),
                           sq::compose::FileFormat::parquet);
        FAIL("write did not run out of memory");
    } catch (const sq::compose::OutOfMemory &failed) {
        CHECK(failed.applying());
        CHECK(failed.learning().empty());
        CHECK(!failed.sorts());
        CHECK(failed.duckdb().starts_with("Out of Memory Error: "));
    }
}

TEST_CASE("a step's created outputs keep their learned names, and data holding one is refused",
          "[compose][apply]") {
    // #128: an output keeps the name it took at learn, matched by what it
    // stands for; a column reaching the step with that name is refused.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Labelled step({"x"}, {"c", "d"});
    const std::vector<const sq::step::Step *> steps{&step};
    const std::vector<Values> none{{}};
    std::vector<sq::compose::CreatedNames> given;
    sq::compose::Created learned_on{.learned = {}, .given = &given};
    const Input learn = sq::compose::input(con, "SELECT 1.0 AS x, 5 AS x_c");
    (void)sq::compose::apply_chain(con, learn, steps, none, false, nullptr, {}, nullptr,
                                   &learned_on);
    REQUIRE(given.size() == 1);
    CHECK(given.front() == sq::compose::CreatedNames{{"x_c", "x_c_2"}, {"x_d", "x_d"}});

    // Without x_c now, the output keeps x_c_2, the name it learned.
    sq::compose::Created check{.learned = given, .given = nullptr};
    const Input plain = sq::compose::input(con, "SELECT 2.0 AS x");
    const auto statement =
        sq::compose::apply_chain(con, plain, steps, none, false, nullptr, {}, nullptr, &check);
    const auto result = con.Query(sq::compose::apply_sql(*statement, con));
    REQUIRE_FALSE(result->HasError());
    CHECK(names_of(*result) == std::vector<std::string>{"x_c_2", "x_d"});

    const Input clash = sq::compose::input(con, "SELECT 2.0 AS x, 5 AS X_D");
    try {
        (void)sq::compose::apply_chain(con, clash, steps, none, false, nullptr, {}, nullptr,
                                       &check);
        FAIL("the clash was not refused");
    } catch (const sq::core::StepError &error) {
        CHECK(error.step() == "labelled");
        CHECK(error.position() == 1);
        CHECK(std::string(error.what()) ==
              "the data to apply holds 'X_D', named as 'x_d', a column labelled (step 1) "
              "creates.");
    }
}

TEST_CASE("an aggregate in a step's output is refused, a window function is not",
          "[compose][apply]") {
    // #126: to_apply applies a step to each row; an aggregate there would
    // collapse the rows to one, silently. Found by DuckDB's catalogue.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT * FROM (VALUES (1.0), (3.0)) t(x)");
    const std::vector<Values> none{{}};
    std::vector<sq::expr::Tree> args;
    args.push_back(sq::expr::column("x"));
    const Broken aggregate(sq::expr::call("max", std::move(args)));
    const std::vector<const sq::step::Step *> steps{&aggregate};
    try {
        (void)sq::compose::apply_chain(con, input, steps, none);
        FAIL("the aggregate was not refused");
    } catch (const sq::core::StepError &error) {
        CHECK(error.step() == "broken");
        CHECK(error.position() == 1);
        CHECK(std::string(error.what()) == "broken (step 1) returns an aggregate from its "
                                           "to_apply(), max(), which would collapse the rows "
                                           "to one.");
    }

    auto window = sq::expr::parse("sum(x) OVER ()", duckdb::ParserOptions::Builtin());
    const Broken windowed(std::move(window));
    const std::vector<const sq::step::Step *> allowed{&windowed};
    const auto statement = sq::compose::apply_chain(con, input, allowed, none);
    REQUIRE(statement);
    CHECK_NOTHROW(sq::compose::apply_sql(*statement, con));
}

TEST_CASE("an aggregate or a marker deep inside a step's output is refused", "[compose][apply]") {
    // The whole tree is walked, not its top alone.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT * FROM (VALUES (1.0), (3.0)) t(x)");
    const std::vector<Values> none{{}};
    const auto plus = [](std::string_view function) {
        std::vector<sq::expr::Tree> inner;
        inner.push_back(sq::expr::column("x"));
        std::vector<sq::expr::Tree> args;
        args.push_back(sq::expr::column("x"));
        args.push_back(sq::expr::call(function, std::move(inner)));
        return sq::expr::call("+", std::move(args));
    };

    const Broken aggregate(plus("max"));
    const std::vector<const sq::step::Step *> steps{&aggregate};
    try {
        (void)sq::compose::apply_chain(con, input, steps, none);
        FAIL("the aggregate was not refused");
    } catch (const sq::core::StepError &error) {
        CHECK(std::string(error.what()) == "broken (step 1) returns an aggregate from its "
                                           "to_apply(), max(), which would collapse the rows "
                                           "to one.");
    }

    const Broken marked(plus(sq::expr::std_marker));
    const std::vector<const sq::step::Step *> marker{&marked};
    try {
        (void)sq::compose::apply_chain(con, input, marker, none);
        FAIL("the marker was not refused");
    } catch (const sq::core::Error &error) {
        CHECK(std::string(error.what()) ==
              "broken (step 1) applies __sqlearn_std, a marker only a learned value holds");
        CHECK(error.why() == "a marker stands for a value learned from the whole column; "
                             "to_apply reads it through learned, never builds it");
        CHECK(error.fix() == sq::core::report_line());
    }
}

TEST_CASE("a step's output DuckDB refuses is named once the apply query is refused",
          "[compose][apply]") {
    // The apply query is prepared whole; only after DuckDB refuses it is each
    // step's stage bound alone, the last included, to name the step.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x, 'a' AS city");
    const Kept first({"x"}, false, std::nullopt);
    std::vector<sq::expr::Tree> args;
    args.push_back(sq::expr::column("x"));
    const Broken function(sq::expr::call("no_such_function", std::move(args)));
    const Broken column(sq::expr::column("no_such_column"));
    const std::vector<Values> none{{}, {}};

    const std::vector<const sq::step::Step *> calls{&first, &function};
    const auto statement = sq::compose::apply_chain(con, input, calls, none);
    REQUIRE(statement);
    REQUIRE_THROWS_AS(sq::compose::apply_sql(*statement, con), sq::core::UserError);
    try {
        (void)sq::compose::apply_chain(con, input, calls, none, true);
        FAIL("the refused step was not named");
    } catch (const sq::core::StepError &error) {
        CHECK(error.step() == "broken");
        CHECK(error.position() == 2);
        CHECK(std::string(error.what()) == "broken (step 2) builds SQL that DuckDB refuses.");
        CHECK(error.why() == "DuckDB says: Catalog Error: Scalar Function with name "
                             "no_such_function does not exist!");
        CHECK(error.fix() ==
              "check that the step's to_learn and to_apply suit the columns it is given.");
    }

    const std::vector<const sq::step::Step *> reads{&column, &first};
    try {
        (void)sq::compose::apply_chain(con, input, reads, none);
        FAIL("the missing column was not named");
    } catch (const sq::core::StepError &error) {
        CHECK(error.step() == "broken");
        CHECK(error.position() == 1);
        CHECK(std::string(error.what()) ==
              "broken (step 1) reads column 'no_such_column', which is not in the data "
              "reaching it.");
        CHECK(error.why() == "DuckDB says: Binder Error: Referenced column \"no_such_column\" "
                             "not found in FROM clause!");
        CHECK(error.fix() == "read only columns that reach the step, or add an earlier step that "
                             "makes the column.");
    }

    // A chain DuckDB takes is bound whole as before: nothing to name.
    const std::vector<const sq::step::Step *> fine{&first};
    const std::vector<Values> one{{}};
    REQUIRE(sq::compose::apply_chain(con, input, fine, one, true));
}

TEST_CASE("a dynamic step's to_apply takes its values as values, a static step's as constants",
          "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    const std::vector<Values> values{
        {{.column = "x", .values = {{"v", duckdb::Value::DOUBLE(2.0)}}}}};
    for (const auto kind : {sq::step::Kind::stable, sq::step::Kind::dynamic}) {
        const Kinded step(kind);
        const std::vector<const sq::step::Step *> steps{&step};
        REQUIRE(sq::compose::apply_chain(con, input, steps, values));
        CHECK(step.as_values() == (kind == sq::step::Kind::dynamic));
    }
}

TEST_CASE("an apply query whose text reads back as another number of columns is refused",
          "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // As above, a literal's text holds no type, nor its count: a BOOLEAN
    // literal whose text is "1, 2" binds as one column in the tree and
    // reads back as two.
    auto node = duckdb::make_uniq<duckdb::SelectNode>();
    auto constant = duckdb::ConstantExpression::FromLiteral(
        duckdb::Literal(duckdb::LiteralKind::BOOLEAN, "1, 2"));
    constant->SetAlias(duckdb::Identifier("flag"));
    node->select_list.push_back(std::move(constant));
    node->from_table = duckdb::make_uniq<duckdb::EmptyTableRef>();
    duckdb::SelectStatement statement;
    statement.node = std::move(node);
    try {
        (void)sq::compose::apply_sql(statement, con);
        FAIL("apply_sql did not refuse a text that reads back as two columns");
    } catch (const sq::core::Error &error) {
        CHECK(std::string(error.what()) == "the apply query's text reads back 2 columns, not 1");
    }
}

TEST_CASE("a step's values are handed as it learned, else as declared, else as inspected",
          "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    const std::vector<Values> values{
        {{.column = "x", .values = {{"v", duckdb::Value::DOUBLE(2.0)}}}}};
    // Learned as dynamic, though declared static: as it learned.
    const Kinded declared(sq::step::Kind::stable);
    const std::vector<const sq::step::Step *> one{&declared};
    const std::vector<std::optional<sq::step::Kind>> learned_as{sq::step::Kind::dynamic};
    REQUIRE(sq::compose::apply_chain(con, input, one, values, false, nullptr, learned_as));
    CHECK(declared.as_values());
    // Declaring nothing and learned in no run seen here: as inspected, a
    // step writing its learned value into SQL is static.
    const Kinded undeclared(std::nullopt);
    const std::vector<const sq::step::Step *> other{&undeclared};
    sq::compose::Inspections memory;
    REQUIRE(sq::compose::apply_chain(con, input, other, values, false, &memory));
    CHECK_FALSE(undeclared.as_values());
}

/// A user's step declared dynamic whose `to_apply` answers a new constant on
/// each call, as a step drawing a random number would.
class Drawing final : public sq::step::Step {
public:
    [[nodiscard]] std::string name() const override { return "drawing"; }

    [[nodiscard]] std::vector<std::string> inputs(const Schema &schema) const override {
        (void)schema;
        return {"x"};
    }

    [[nodiscard]] Learns to_learn(const Field &x) const override {
        std::vector<sq::expr::Tree> args;
        args.push_back(sq::expr::column(x.name));
        Learns learns;
        learns.push_back({.name = "v", .aggregate = sq::expr::call("max", std::move(args))});
        return learns;
    }

    [[nodiscard]] Applied to_apply(const Field &x, const Learned &learned) const override {
        (void)x;
        (void)learned;
        return sq::expr::constant(duckdb::Value::INTEGER(++draws_));
    }

    [[nodiscard]] bool learns() const override { return true; }

    [[nodiscard]] std::optional<sq::step::Kind> declared() const override {
        return sq::step::Kind::dynamic;
    }

    [[nodiscard]] bool built_in() const override { return false; }

private:
    mutable int draws_ = 0;
};

TEST_CASE("an apply keeping its answers asks a user's dynamic step its stand-ins twice first",
          "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    const std::vector<Values> values{
        {{.column = "x", .values = {{"v", duckdb::Value::DOUBLE(2.0)}}}}};
    const Drawing step;
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;
    std::vector<sq::compose::Answers> answers(1);
    try {
        (void)sq::compose::apply_chain(con, input, steps, values, false, &memory, {}, &answers);
        FAIL("the stand-ins' two answers were not compared");
    } catch (const sq::core::StepError &error) {
        CHECK(std::string(error.what()) == "drawing (step 1) gave two different answers from its "
                                           "to_apply() to the same learned values.");
        CHECK(error.position() == 1);
    }
}

TEST_CASE("the created names are written at each step's place, the rest of the list kept",
          "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    const std::vector<Values> values{
        {{.column = "x", .values = {{"v", duckdb::Value::DOUBLE(2.0)}}}}};
    const Kinded step(sq::step::Kind::stable);
    const std::vector<const sq::step::Step *> steps{&step};
    std::vector<sq::compose::CreatedNames> given(3, {{"kept", "kept"}});
    sq::compose::Created created{.learned = {}, .given = &given};
    REQUIRE(
        sq::compose::apply_chain(con, input, steps, values, false, nullptr, {}, nullptr, &created));
    REQUIRE(given.size() == 3);
    CHECK(given.at(0).empty());
    CHECK(given.at(2) == sq::compose::CreatedNames{{"kept", "kept"}});
}

TEST_CASE("an apply given values of another number of steps is sqlearn's bug", "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    const Kinded step(sq::step::Kind::stable);
    const std::vector<const sq::step::Step *> two{&step, &step};
    const std::vector<Values> one{{}};
    try {
        (void)sq::compose::apply_chain(con, input, two, one);
        FAIL("the values of another number of steps were taken");
    } catch (const sq::core::Error &error) {
        CHECK(std::string(error.what()) ==
              "an apply query was given values of 1 steps for a chain of 2");
    }
}

TEST_CASE("a whole apply statement DuckDB refuses to bind is refused, not read as a stop",
          "[compose][apply]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const auto statement = select_of(con, "SELECT no_such_column FROM (SELECT 1 AS a)");
    CHECK_THROWS_AS(sq::compose::bind_whole(con, *statement), sq::compose::Refused);
}

TEST_CASE("a stop is asked only of a watched run, and watching again forgets it",
          "[compose][apply]") {
    sq::compose::watch_runs(false);
    sq::compose::request_interrupt();
    CHECK_FALSE(sq::compose::interrupt_requested());
    sq::compose::watch_runs(true);
    CHECK_FALSE(sq::compose::interrupt_requested());
    sq::compose::request_interrupt();
    CHECK(sq::compose::interrupt_requested());
    sq::compose::watch_runs(true);
    CHECK_FALSE(sq::compose::interrupt_requested());
    sq::compose::request_interrupt();
    sq::compose::watch_runs(false);
    CHECK_FALSE(sq::compose::interrupt_requested());
}

TEST_CASE("a stop asked before a write begins writes nothing", "[compose][apply][copy]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const auto statement = plus_one(con);
    const Folder folder;
    const std::string path = folder.file("stopped.parquet");
    sq::compose::watch_runs(true);
    sq::compose::request_interrupt();
    CHECK_THROWS_AS(sq::compose::write(con, *statement, path, sq::compose::FileFormat::parquet),
                    duckdb::InterruptException);
    sq::compose::watch_runs(false);
    CHECK_FALSE(std::filesystem::exists(path));
}

TEST_CASE("a chain past max_expression_depth is refused at the step that passes it, before "
          "DuckDB binds it",
          "[compose][apply][depth]") {
    // At 50 levels: the input, one stage a step and DuckDB's two levels
    // beyond reach 50 at step 47 (#132).
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE_FALSE(con.Query("SET max_expression_depth = 50")->HasError());
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    std::vector<std::unique_ptr<Written>> made;
    std::vector<const sq::step::Step *> steps;
    std::vector<Values> values;
    for (int at = 0; at < 60; ++at) {
        made.push_back(std::make_unique<Written>(std::vector<std::string>{"x"}, true));
        steps.push_back(made.back().get());
        values.push_back({{.column = "x", .values = {{"v", duckdb::Value::DOUBLE(1.0)}}}});
    }
    const auto statement = sq::compose::apply_chain(
        con, input, std::span<const sq::step::Step *const>(steps).first(46),
        std::span<const Values>(values).first(46), true);
    const auto result = con.Query(sq::compose::apply_sql(*statement, con));
    REQUIRE_FALSE(result->HasError());
    CHECK(row_of(*result).at(0).GetValue<double>() == 47.0);
    try {
        (void)sq::compose::apply_chain(con, input, steps, values);
        FAIL("apply did not refuse a chain past max_expression_depth");
    } catch (const sq::core::StepError &error) {
        CHECK(error.step() == "written");
        CHECK(error.position() == 47);
        CHECK(std::string_view(error.what()).contains("max_expression_depth, 50 levels"));
        CHECK(std::string_view(error.fix()).contains("SET max_expression_depth = 100"));
    }
}

TEST_CASE("the stack a level of an apply statement takes to bind is measured and printed",
          "[compose][apply][depth][slow]") {
    // The facts the stack bounds rest on (#132), for the build it runs in:
    // the deepest a thread of a 16 MiB stack goes binding the apply
    // statement of 50 and of 150 steps.
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(con, "SELECT 1.0 AS x");
    const auto deepest = [&](std::size_t count) {
        std::vector<std::unique_ptr<Written>> made;
        std::vector<const sq::step::Step *> steps;
        std::vector<Values> values;
        for (std::size_t at = 0; at < count; ++at) {
            made.push_back(std::make_unique<Written>(std::vector<std::string>{"x"}, true));
            steps.push_back(made.back().get());
            values.push_back({{.column = "x", .values = {{"v", duckdb::Value::DOUBLE(1.0)}}}});
        }
        return sq::memory::deepest_on_a_stack(std::size_t{16} << 20U, [&] {
            const auto statement = sq::compose::apply_chain(con, input, steps, values);
            (void)con.context->BindStatement(statement->Copy());
        });
    };
    const std::size_t low = deepest(50).value_or(0);
    const std::size_t high = deepest(150).value_or(0);
    REQUIRE(low > 0);
    REQUIRE(high > low);
    WARN("[stack] apply statement bind: " << low << " bytes at 50 steps, " << high
                                          << " at 150: " << (high - low) / 100 << " bytes a level");
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
