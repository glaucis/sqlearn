/// @file
/// The one-hot encoder, `sq.encode.onehot` (spec §4.6 of
/// docs/specs/archived/native-engine-g3-steps.md): it learns each column's sorted
/// categories, NULL apart and NaN among them, and whether NULL occurs; it
/// replaces the column by one 0/1 INTEGER column a category, in sorted label
/// order, then `<column>_NULL` where NULL was seen; an unseen value gives
/// zeros; names that clash are numbered (ADR 0035), never refused; it
/// declares itself dynamic and refuses a `suffix`.
#include "steps/onehot.hpp"

#include "compose/compose.hpp"
#include "core/error.hpp"
#include "select/select.hpp"
#include "step/step.hpp"

#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <cstddef>
// std::default_delete, the deleter of a DuckDB result: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::compose::Input;
using sq::steps::OneHot;
using Names = std::vector<std::string>;

/// Return the encoder over chosen columns.
OneHot chosen(std::vector<std::string> cols) {
    return {sq::select::Selector::cols(std::move(cols)), false};
}

/// Return what a step learned from a query.
sq::step::Values learned_from(duckdb::Connection &con, std::string_view sql,
                              const sq::step::Step &step) {
    const Input input = sq::compose::input(con, sql);
    const std::vector<const sq::step::Step *> steps{&step};
    sq::compose::Inspections memory;
    return sq::compose::learn_chain(con, input, steps, memory).values.front();
}

/// Return one column's learned value.
duckdb::Value learned(const sq::step::Values &values, std::string_view column,
                      std::string_view name) {
    const auto found = std::ranges::find(values, column, &sq::step::ColumnValues::column);
    REQUIRE(found != values.end());
    const auto value =
        std::ranges::find(found->values, name, &std::pair<std::string, duckdb::Value>::first);
    REQUIRE(value != found->values.end());
    return value->second;
}

/// What applying a step gave: each column's name and type, and each row.
struct Applied {
    Names names;
    std::vector<duckdb::LogicalType> types;
    std::vector<std::vector<duckdb::Value>> rows;
};

/// Return what a step, learned from one query, applied to another gives.
Applied applied(duckdb::Connection &con, std::string_view learn, std::string_view apply,
                const sq::step::Step &step) {
    const std::vector<sq::step::Values> all{learned_from(con, learn, step)};
    const Input input = sq::compose::input(con, apply);
    const std::vector<const sq::step::Step *> steps{&step};
    const auto statement = sq::compose::apply_chain(con, input, steps, all);
    REQUIRE(statement);
    const auto result = con.Query(sq::compose::apply_sql(*statement, con));
    // REQUIRE_FALSE's flags read as out of range to the analyser.
    REQUIRE(!result->HasError());
    Applied out{
        .names = {}, .types = {result->GetTypes().begin(), result->GetTypes().end()}, .rows = {}};
    for (const auto &name : result->GetNames()) {
        out.names.push_back(name.GetIdentifierName());
    }
    while (const auto chunk = result->Fetch()) {
        for (std::size_t row = 0; row < chunk->size(); ++row) {
            std::vector<duckdb::Value> one;
            one.reserve(chunk->ColumnCount());
            for (std::size_t column = 0; column < chunk->ColumnCount(); ++column) {
                one.push_back(chunk->GetValue(column, row));
            }
            out.rows.push_back(std::move(one));
        }
    }
    return out;
}

/// Return what a step, learned from a query, applied to it gives.
Applied applied(duckdb::Connection &con, std::string_view sql, const sq::step::Step &step) {
    return applied(con, sql, sql, step);
}

/// Return each row of what applying gave as INTEGERs, from a column on.
std::vector<std::vector<int>> ints(const Applied &out, std::size_t from = 0) {
    std::vector<std::vector<int>> rows;
    for (const auto &row : out.rows) {
        std::vector<int> one;
        for (std::size_t at = from; at < row.size(); ++at) {
            one.push_back(row.at(at).GetValue<int>());
        }
        rows.push_back(std::move(one));
    }
    return rows;
}

/// Cities, one NULL among them, learned unsorted.
constexpr std::string_view cities =
    "SELECT * FROM (VALUES ('rome'), ('oslo'), (NULL), ('rome'), ('lima')) v(city)";

} // namespace

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): each value is read off
// the rows its test writes.

TEST_CASE("the categories are sorted, NULL apart", "[steps][onehot]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const OneHot step(std::nullopt, false);
    const auto values = learned_from(con, cities, step);
    const auto categories = learned(values, "city", "categories");
    CHECK(categories.ToString() == "[lima, oslo, rome]");
    CHECK(learned(values, "city", "has_null") == duckdb::Value::BOOLEAN(true));
    const auto plain =
        learned_from(con, "SELECT * FROM (VALUES ('b'), ('a'), ('b')) v(city)", step);
    CHECK(learned(plain, "city", "categories").ToString() == "[a, b]");
    CHECK(learned(plain, "city", "has_null") == duckdb::Value::BOOLEAN(false));
    // A column of NULL alone has no category, an empty list, not NULL.
    const auto none = learned_from(con, "SELECT NULL::VARCHAR AS city FROM range(3)", step);
    const auto empty = learned(none, "city", "categories");
    CHECK_FALSE(empty.IsNull());
    CHECK(empty.ToString() == "[]");
}

TEST_CASE("NaN is a category", "[steps][onehot]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const std::string_view sql = "SELECT * FROM (VALUES (2.0::DOUBLE), ('nan'::DOUBLE), (NULL), "
                                 "(1.0), ('nan'::DOUBLE)) v(x)";
    const auto values = learned_from(con, sql, chosen({"x"}));
    CHECK(learned(values, "x", "categories").ToString() == "[1.0, 2.0, nan]");
    const Applied out = applied(con, sql, chosen({"x"}));
    CHECK(out.names == Names{"x_1.0", "x_2.0", "x_nan", "x_NULL"});
    CHECK(ints(out) == std::vector<std::vector<int>>{
                           {0, 1, 0, 0}, {0, 0, 1, 0}, {0, 0, 0, 1}, {1, 0, 0, 0}, {0, 0, 1, 0}});
}

TEST_CASE("one 0/1 column per category, in sorted label order", "[steps][onehot]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);

    SECTION("each an INTEGER, NULL's last, the column replaced") {
        const Applied out = applied(con, cities, OneHot(std::nullopt, false));
        CHECK(out.names == Names{"city_lima", "city_oslo", "city_rome", "city_NULL"});
        CHECK(std::ranges::all_of(out.types, [](const duckdb::LogicalType &type) {
            return type == duckdb::LogicalType::INTEGER;
        }));
        CHECK(ints(out) ==
              std::vector<std::vector<int>>{
                  {0, 0, 1, 0}, {0, 1, 0, 0}, {0, 0, 0, 1}, {0, 0, 1, 0}, {1, 0, 0, 0}});
    }
    SECTION("a value unseen at learn, and NULL unseen, give zeros, and no NULL column") {
        const Applied out =
            applied(con, "SELECT * FROM (VALUES ('oslo'), ('rome')) v(city)",
                    "SELECT * FROM (VALUES ('paris'), (NULL), ('rome')) v(city)", chosen({"city"}));
        CHECK(out.names == Names{"city_oslo", "city_rome"});
        CHECK(ints(out) == std::vector<std::vector<int>>{{0, 0}, {0, 0}, {0, 1}});
    }
    SECTION("names equal but for case are numbered in sorted label order") {
        const Applied out = applied(
            con, "SELECT * FROM (VALUES ('oslo'), ('Oslo'), ('rome')) v(city)", chosen({"city"}));
        CHECK(out.names == Names{"city_Oslo", "city_oslo_2", "city_rome"});
        CHECK(ints(out) == std::vector<std::vector<int>>{{0, 1, 0}, {1, 0, 0}, {0, 0, 1}});
    }
    SECTION("the text 'NULL' beside a real NULL: the text's first") {
        const Applied out = applied(con, "SELECT * FROM (VALUES ('NULL'), (NULL), ('a')) v(city)",
                                    chosen({"city"}));
        CHECK(out.names == Names{"city_NULL", "city_a", "city_NULL_2"});
        CHECK(ints(out) == std::vector<std::vector<int>>{{1, 0, 0}, {0, 0, 1}, {0, 1, 0}});
    }
    SECTION("an input column is never renamed: a created name it holds is numbered") {
        const Applied out =
            applied(con, "SELECT * FROM (VALUES ('oslo', 7), ('rome', 8)) v(city, city_oslo)",
                    chosen({"city"}));
        CHECK(out.names == Names{"city_oslo_2", "city_rome", "city_oslo"});
        CHECK(out.rows.at(0).at(2) == duckdb::Value::INTEGER(7));
    }
    SECTION("a number column is named by its text") {
        const Applied out =
            applied(con, "SELECT * FROM (VALUES (1), (10), (2)) v(n)", chosen({"n"}));
        CHECK(out.names == Names{"n_1", "n_2", "n_10"});
        const Applied doubles =
            applied(con, "SELECT * FROM (VALUES (1.0::DOUBLE), (2.5)) v(x)", chosen({"x"}));
        CHECK(doubles.names == Names{"x_1.0", "x_2.5"});
    }
    SECTION("keep keeps the column, the 0/1 columns beside it") {
        const Applied out = applied(con, "SELECT * FROM (VALUES ('a', 1), ('b', 2)) v(city, n)",
                                    OneHot(std::nullopt, true));
        CHECK(out.names == Names{"city", "city_a", "city_b", "n"});
        CHECK(out.rows.at(1).at(0) == duckdb::Value("b"));
    }
}

TEST_CASE("the text columns by default", "[steps][onehot]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Input input = sq::compose::input(
        con, "SELECT 1.5 AS n, 'x' AS city, 'a'::ENUM('a', 'b') AS e, DATE '2020-01-01' AS day");
    CHECK(OneHot(std::nullopt, false).inputs(input.schema) == Names{"city", "e"});
    CHECK(chosen({"n"}).inputs(input.schema) == Names{"n"});
}

TEST_CASE("an ENUM column's categories are its values seen, in its order", "[steps][onehot]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const Applied out =
        applied(con, "SELECT e::ENUM('z', 'a', 'm') AS e FROM (VALUES ('a'), ('z'), ('a')) v(e)",
                OneHot(std::nullopt, false));
    CHECK(out.names == Names{"e_z", "e_a"});
    CHECK(ints(out) == std::vector<std::vector<int>>{{0, 1}, {1, 0}, {0, 1}});
}

TEST_CASE("clashing names are numbered in their labels' sorted order, not the categories'",
          "[steps][onehot]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // The ENUM's categories are b, B (its declared order); the labels sort
    // B, b, so B keeps the plain name and b is numbered (ADR 0035).
    const Applied out = applied(
        con, "SELECT e::ENUM('b', 'B') AS e FROM (VALUES ('b'), ('B')) v(e)", chosen({"e"}));
    CHECK(out.names == Names{"e_b_2", "e_B"});
    CHECK(ints(out) == std::vector<std::vector<int>>{{1, 0}, {0, 1}});
}

TEST_CASE("the encoder declares itself dynamic, creating INTEGER columns", "[steps][onehot]") {
    const OneHot step(std::nullopt, false);
    CHECK(step.name() == "onehot");
    CHECK(step.learns());
    CHECK(step.declared() == sq::step::Kind::dynamic);
    CHECK(step.creates() == duckdb::LogicalType::INTEGER);
    CHECK_FALSE(step.keeps_inputs());
    CHECK_FALSE(step.copies_inputs());
    CHECK_FALSE(step.suffix().has_value());
    CHECK_FALSE(step.cols().has_value());
    CHECK(chosen({"city"}).cols() == sq::select::Selector::cols({"city"}));
    CHECK(OneHot(std::nullopt, true).keep());
}

TEST_CASE("a suffix is refused", "[steps][onehot]") {
    // NOLINTNEXTLINE(bugprone-unused-raii): the constructor is what refuses.
    REQUIRE_THROWS_AS(OneHot(std::nullopt, true, std::string("z")), sq::core::UserError);
    try {
        [[maybe_unused]] const OneHot step(std::nullopt, true, std::string("z"));
    } catch (const sq::core::UserError &error) {
        CHECK(std::string(error.what()) ==
              "sq.encode.onehot got suffix='z', which an encoder does not take.");
        CHECK(error.why() == "an encoder gives one column a category, named "
                             "<column>_<category> by it; suffix= names the one column a "
                             "scaler or an imputer adds with keep=True.");
        CHECK(error.fix() == "leave suffix out.");
    }
}

TEST_CASE("an empty category is named <column>_, never the column itself", "[steps][onehot]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    const std::string_view sql = "SELECT * FROM (VALUES (''), ('a'), ('')) v(x)";
    const Applied out = applied(con, sql, chosen({"x"}));
    CHECK(out.names == Names{"x_", "x_a"});
    CHECK(ints(out) == std::vector<std::vector<int>>{{1, 0}, {0, 1}, {1, 0}});
    const Applied kept = applied(con, sql, OneHot(sq::select::Selector::cols({"x"}), true));
    CHECK(kept.names == Names{"x", "x_", "x_a"});
    CHECK(ints(kept, 1) == std::vector<std::vector<int>>{{1, 0}, {0, 1}, {1, 0}});
}

TEST_CASE("a boolean column is named True and False, a FLOAT by DuckDB's text", "[steps][onehot]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // As Python's str() and scikit-learn's get_feature_names_out name them.
    const Applied flags =
        applied(con, "SELECT * FROM (VALUES (true), (false)) v(b)", chosen({"b"}));
    CHECK(flags.names == Names{"b_False", "b_True"});
    CHECK(ints(flags) == std::vector<std::vector<int>>{{0, 1}, {1, 0}});
    // A FLOAT keeps DuckDB's shortest text (Tomas's ruling, ADR 0103), not
    // Python's float64 `0.10000000149011612`.
    const Applied floats =
        applied(con, "SELECT * FROM (VALUES (0.1::FLOAT), (2.0::FLOAT)) v(f)", chosen({"f"}));
    CHECK(floats.names == Names{"f_0.1", "f_2.0"});
}

TEST_CASE("TIMESTAMPTZ and BLOB categories are named by DuckDB's text", "[steps][onehot]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    // DuckDB's own text of each value (a TIMESTAMPTZ in UTC, a BLOB with its
    // bytes escaped), sorted as the categories are.
    const Applied stamps = applied(con,
                                   "SELECT * FROM (VALUES (TIMESTAMPTZ '2021-06-15 12:30:00+00'), "
                                   "(TIMESTAMPTZ '2020-01-01 00:00:00+00')) v(t)",
                                   chosen({"t"}));
    CHECK(stamps.names == Names{"t_2020-01-01 00:00:00+00", "t_2021-06-15 12:30:00+00"});
    CHECK(ints(stamps) == std::vector<std::vector<int>>{{0, 1}, {1, 0}});
    const Applied blobs = applied(
        con, "SELECT * FROM (VALUES ('abc'::BLOB), ('\\x00\\xFF'::BLOB)) v(b)", chosen({"b"}));
    CHECK(blobs.names == Names{"b_\\x00\\xFF", "b_abc"});
    CHECK(ints(blobs) == std::vector<std::vector<int>>{{0, 1}, {1, 0}});
}

TEST_CASE("a learned value missing is a bug, categories and has_null alike", "[steps][onehot]") {
    const OneHot step(std::nullopt, false);
    const sq::step::Field x{.name = "x", .type = duckdb::LogicalType::VARCHAR};
    const auto list = duckdb::Value::LIST(duckdb::LogicalType::VARCHAR, {duckdb::Value("a")});
    const sq::step::ColumnValues no_null{.column = "x", .values = {{"categories", list}}};
    const sq::step::ColumnValues no_categories{
        .column = "x", .values = {{"has_null", duckdb::Value::BOOLEAN(false)}}};
    CHECK_THROWS_AS(step.to_apply(x, sq::step::Learned::constants(no_null)),
                    sq::core::PreconditionError);
    CHECK_THROWS_AS(step.to_apply(x, sq::step::Learned::constants(no_categories)),
                    sq::core::PreconditionError);
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
