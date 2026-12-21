/// @file
/// The hand-over's matrix: a query run once, its features row by row as
/// DuckDB's casts to DOUBLE, and the columns set aside beside it.
#include "core/error.hpp"
#include "feed/feed.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/optional_ptr.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/column/column_data_collection_iterators.hpp" // IWYU pragma: keep
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/types/vector.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp" // IWYU pragma: keep
#include "duckdb/common/vector/vector_iterator.hpp"
#include "duckdb/execution/expression_executor_state.hpp"
#include "duckdb/function/replacement_scan.hpp"
#include "duckdb/function/scalar_function.hpp"
#include "duckdb/main/client_config.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/parsed_data/create_scalar_function_info.hpp"
#include "duckdb/parser/parser.hpp"
#include "duckdb/parser/sql_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp"
#include "duckdb/parser/tableref/subqueryref.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <atomic>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <span>   // IWYU pragma: keep
#include <string>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>

namespace {

using sq::core::UserError;
using sq::feed::take;
using sq::feed::Taken;
using Names = std::vector<std::string>;

/// An in-memory DuckDB and its connection.
struct Fixture {
    duckdb::DuckDB db{nullptr};
    duckdb::Connection con{db};

    /// Run a statement that must work, and return its result.
    duckdb::unique_ptr<duckdb::QueryResult> run(const std::string &sql) {
        auto result = con.Query(sql);
        INFO((result->HasError() ? result->GetError() : ""));
        // REQUIRE_FALSE's flags read as out of range to the analyser.
        REQUIRE(!result->HasError());
        return result;
    }

    /// Return the message of the UserError `take` refuses with.
    std::string refusal(std::string_view sql, const Names &columns, const Names &aside = {}) {
        try {
            (void)take(con, sql, columns, aside, 0);
        } catch (const UserError &error) {
            return error.message();
        }
        return "not refused";
    }
};

/// Return a column set aside, read chunk by chunk.
template <class T> std::vector<T> read(const Taken &taken, std::size_t column) {
    REQUIRE(taken.aside != nullptr);
    std::vector<T> values;
    for (auto &chunk : taken.aside->Chunks()) {
        const auto source = chunk.data.at(column).template Values<T>();
        for (std::size_t row = 0; row < chunk.size(); ++row) {
            values.push_back(source.GetValueUnsafe(row));
        }
    }
    return values;
}

/// Return the message refusing a column of a type that is not text.
std::string no_number(std::string_view column, std::string_view type) {
    return "column '" + std::string(column) + "' reaches the model as " + std::string(type) +
           ", not as a number. Why: a numpy matrix holds numbers only. Fix: cast it to a number, "
           "or leave it out of the data.";
}

/// Return the message refusing a text column of a type.
std::string not_a_number(std::string_view column, std::string_view type) {
    return "column '" + std::string(column) + "' reaches the model as " + std::string(type) +
           ", not as a number. Why: a numpy matrix holds numbers only. Fix: encode it with a "
           "step (sq.encode.onehot()), hand the model text as categories (feed=\"pandas\"), or "
           "leave it out of the data.";
}

/// Return the message refusing a name that fits several columns.
std::string fits_several(std::string_view name, std::string_view fitting) {
    return "the name '" + std::string(name) +
           "' fits more than one column of the data: " + std::string(fitting) +
           ". Why: DuckDB reads names that differ only in case as one, so which of them is meant "
           "cannot be told. Fix: rename one of them in the query the data comes from.";
}

/// What the table `changing` is, bind after bind: as when another connection
/// or program changes the data between two statements.
struct Changing : duckdb::ReplacementScanData {
    explicit Changing(Names queries) : queries_(std::move(queries)) {}

    /// Return the query it is at this bind: the last one from then on.
    const std::string &next() { return queries_.at(std::min(binds_++, queries_.size() - 1)); }

private:
    Names queries_;
    std::size_t binds_ = 0;
};

/// The replacement scan that resolves `changing`.
duckdb::unique_ptr<duckdb::TableRef>
changing_scan(duckdb::ClientContext &context, duckdb::ReplacementScanInput &input,
              duckdb::optional_ptr<duckdb::ReplacementScanData> data) {
    if (input.table_name != "changing") {
        return nullptr;
    }
    duckdb::Parser parser(context);
    parser.ParseQuery(data->Cast<Changing>().next());
    return duckdb::make_uniq<duckdb::SubqueryRef>(
        duckdb::unique_ptr_cast<duckdb::SQLStatement, duckdb::SelectStatement>(
            std::move(parser.statements.front())));
}

/// Make `changing` the queries given, one a bind.
void change(duckdb::Connection &con, Names queries) {
    auto &scans = con.context->config.replacement_scans;
    scans.clear();
    scans.push_back(duckdb::make_shared_ptr<duckdb::ReplacementScan>(
        changing_scan, duckdb::make_uniq<Changing>(std::move(queries))));
}

/// Say whether `begins`, a function of a test's query, has run.
std::atomic<bool> &began() {
    static std::atomic<bool> flag{false};
    return flag;
}

/// Add a scalar function from BIGINT to BIGINT to a connection's DuckDB.
void add_function(duckdb::Connection &con, const std::string &name,
                  const duckdb::scalar_function_t &run) {
    duckdb::ScalarFunction function(duckdb::Identifier(name), {duckdb::LogicalType::BIGINT},
                                    duckdb::LogicalType::BIGINT, run);
    duckdb::CreateScalarFunctionInfo info(function);
    con.context->RegisterFunction(info);
}

} // namespace

TEST_CASE("a matrix is row by row, in the columns' order", "[feed]") {
    constexpr double first = 2.5;
    constexpr double second = 4.5;
    Fixture f;
    const auto taken =
        take(f.con, "SELECT * FROM (VALUES (1, 2.5), (3, 4.5)) v(a, b)", Names{"b", "a"}, {}, 2);
    CHECK(taken.features.values == std::vector<double>{first, 1, second, 3});
    CHECK(taken.features.rows == 2);
    CHECK(taken.features.columns == 2);
    CHECK(taken.aside == nullptr);
}

TEST_CASE("every numeric type and BOOLEAN is DuckDB's cast to DOUBLE", "[feed]") {
    Fixture f;
    f.run("CREATE TABLE t AS SELECT 127::TINYINT AS i8, 32767::SMALLINT AS i16, "
          "2147483647::INTEGER AS i32, 9223372036854775807::BIGINT AS i64, "
          "170141183460469231731687303715884105727::HUGEINT AS i128, 255::UTINYINT AS u8, "
          "65535::USMALLINT AS u16, 4294967295::UINTEGER AS u32, "
          "18446744073709551615::UBIGINT AS u64, "
          "340282366920938463463374607431768211455::UHUGEINT AS u128, "
          "9999999999999999999999999999.9999999999::DECIMAL(38, 10) AS dec, 0.1::FLOAT AS f32, "
          "0.1::DOUBLE AS f64, true AS yes, false AS no");
    const Names columns = {"i8",  "i16",  "i32", "i64", "i128", "u8",  "u16", "u32",
                           "u64", "u128", "dec", "f32", "f64",  "yes", "no"};
    const auto taken = take(f.con, "SELECT * FROM t", columns, {}, 1);
    REQUIRE(taken.features.values.size() == columns.size());
    for (std::size_t at = 0; at < columns.size(); ++at) {
        INFO(columns.at(at));
        const auto cast = f.run("SELECT CAST(" + columns.at(at) + " AS DOUBLE) FROM t");
        const auto expected = cast->Fetch()->GetValue(0, 0).GetValue<double>();
        CHECK(std::bit_cast<std::uint64_t>(taken.features.values.at(at)) ==
              std::bit_cast<std::uint64_t>(expected));
    }
}

TEST_CASE("a NULL is NaN, and NaN, -0.0 and infinities stay", "[feed]") {
    Fixture f;
    // Two NULLs, an integer's and a double's, among values.
    const auto taken = take(f.con,
                            "SELECT * FROM (VALUES (1, NULL::DOUBLE), (NULL, 'nan'::DOUBLE), "
                            "(2, '-0.0'::DOUBLE), (3, 'inf'::DOUBLE), (4, '-inf'::DOUBLE)) v(i, d)",
                            Names{"i", "d"}, {}, 5);
    const auto &values = taken.features.values;
    REQUIRE(values.size() == 10);
    CHECK(values.at(0) == 1);
    CHECK(std::isnan(values.at(1)));
    CHECK(std::isnan(values.at(2)));
    CHECK(std::isnan(values.at(3)));
    CHECK(values.at(4) == 2);
    CHECK(values.at(5) == 0);
    CHECK(std::signbit(values.at(5)));
    CHECK(values.at(7) == std::numeric_limits<double>::infinity());
    CHECK(values.at(9) == -std::numeric_limits<double>::infinity());
}

TEST_CASE("no rows is a matrix of no rows", "[feed]") {
    Fixture f;
    const auto taken =
        take(f.con, "SELECT 1 AS a, 2 AS b, 'x' AS y WHERE false", Names{"a", "b"}, Names{"y"}, 0);
    CHECK(taken.features.values.empty());
    CHECK(taken.features.rows == 0);
    CHECK(taken.features.columns == 2);
    REQUIRE(taken.aside != nullptr);
    CHECK(taken.aside->Count() == 0);
    CHECK(taken.aside->ColumnCount() == 2);
}

TEST_CASE("no features is a matrix of rows with no columns", "[feed]") {
    Fixture f;
    const auto taken = take(f.con, "SELECT i FROM range(3000) t(i)", {}, {}, 3000);
    CHECK(taken.features.values.empty());
    CHECK(taken.features.rows == 3000);
    CHECK(taken.features.columns == 0);
}

TEST_CASE("the rows counted may be too few or too many", "[feed]") {
    Fixture f;
    for (const std::uint64_t expected :
         {std::uint64_t{0}, std::uint64_t{10}, std::uint64_t{1'000'000},
          std::numeric_limits<std::uint64_t>::max()}) {
        INFO(expected);
        const auto taken =
            take(f.con, "SELECT i, -i AS n FROM range(5000) t(i)", Names{"i", "n"}, {}, expected);
        CHECK(taken.features.rows == 5000);
        REQUIRE(taken.features.values.size() == 10'000);
        CHECK(taken.features.values.at(9998) == 4999);
        CHECK(taken.features.values.at(9999) == -4999);
    }
}

TEST_CASE("the order of ORDER BY is kept", "[feed]") {
    Fixture f;
    constexpr std::size_t rows = 1'000'000;
    const auto taken =
        take(f.con, "SELECT i FROM range(1000000) t(i) ORDER BY i DESC", Names{"i"}, {}, rows);
    REQUIRE(taken.features.values.size() == rows);
    std::size_t misplaced = 0;
    double expected = rows;
    for (const double value : taken.features.values) {
        expected -= 1;
        misplaced += value == expected ? 0 : 1;
    }
    CHECK(misplaced == 0);
}

TEST_CASE("quoted names and names differing in case", "[feed]") {
    Fixture f;
    const auto taken =
        take(f.con, R"(SELECT 1 AS "a b", 2 AS "say ""hi""", 3 AS "y ""x""", 4::BIGINT AS "Y")",
             Names{"a b", R"(say "hi")", R"(y "x")"}, Names{"Y"}, 1);
    CHECK(taken.features.values == std::vector<double>{1, 2, 3});
    CHECK(read<std::int64_t>(taken, 0) == std::vector<std::int64_t>{4});
    // A name in another case is the column, as DuckDB finds it.
    const auto upper = take(f.con, "SELECT 5 AS a, 6::BIGINT AS y", Names{"A"}, Names{"Y"}, 1);
    CHECK(upper.features.values == std::vector<double>{5});
    CHECK(read<std::int64_t>(upper, 0) == std::vector<std::int64_t>{6});
}

TEST_CASE("a name that fits more than one column is refused before the query runs", "[feed]") {
    Fixture f;
    const std::string cased = R"(SELECT 1.0 AS a, 2.0 AS "A", 3.0 AS b)";
    CHECK(f.refusal(cased, {"a"}, {"A"}) == fits_several("a", "'a' and 'A'"));
    CHECK(f.refusal(cased, {"A"}) == fits_several("A", "'a' and 'A'"));
    CHECK(f.refusal(cased, {"b"}, {"A"}) == fits_several("A", "'a' and 'A'"));
    CHECK(f.refusal(R"(SELECT 1 AS a, 2 AS "A", 3 AS b, 4 AS a)", {"a"}) ==
          fits_several("a", "'a', 'A' and 'a'"));
    // Text among them: the name is refused, not the type.
    CHECK(f.refusal("SELECT 'x' AS a, 1 AS a", {"a"}) == fits_several("a", "'a' and 'a'"));
    // The sequence gives its first value after: no row was read.
    f.run("CREATE SEQUENCE s");
    CHECK(f.refusal("SELECT nextval('s') AS b, 2 AS v, 3 AS v FROM range(3)", {"b"}, {"v"}) ==
          fits_several("v", "'v' and 'v'"));
    CHECK(f.run("SELECT nextval('s')")->Fetch()->GetValue(0, 0).GetValue<std::int64_t>() == 1);
}

TEST_CASE("the columns beside a repeated name nobody asked for are read right", "[feed]") {
    Fixture f;
    // A join's columns: id, v, id, w, u.
    const std::string join = "SELECT * FROM (VALUES (1, 10)) l(id, v) JOIN "
                             "(VALUES (1, 20, 30::BIGINT)) r(id, w, u) ON l.id = r.id";
    const auto taken = take(f.con, join, Names{"w", "v"}, Names{"u"}, 1);
    CHECK(taken.features.values == std::vector<double>{20, 10});
    CHECK(read<std::int64_t>(taken, 0) == std::vector<std::int64_t>{30});
}

TEST_CASE("a column named as DuckDB renames a repeated one is itself", "[feed]") {
    Fixture f;
    // Inside a query of its own DuckDB would call these a, A_1 and A_1_1.
    const std::string after = R"(SELECT 1 AS a, 2 AS "A", 3::BIGINT AS "A_1")";
    const auto last = take(f.con, after, Names{"A_1"}, Names{"a_1"}, 1);
    CHECK(last.features.values == std::vector<double>{3});
    CHECK(read<std::int64_t>(last, 0) == std::vector<std::int64_t>{3});
    // And these A_1, a and A_2.
    const std::string before = R"(SELECT 3 AS "A_1", 1 AS a, 2 AS "A")";
    CHECK(take(f.con, before, Names{"A_1"}, {}, 1).features.values == std::vector<double>{3});
    // Names only DuckDB's renaming would make are no columns.
    CHECK(f.refusal(R"(SELECT 1 AS a, 2 AS "A")", {"A_1"})
              .starts_with("the column 'A_1' is not in the data."));
}

TEST_CASE("columns that move between the bind and the run are still read by name", "[feed]") {
    Fixture f;
    const std::string before = "SELECT 1 AS a, 2 AS b, 3::BIGINT AS y";
    for (const std::string after : {"SELECT 2 AS b, 3::BIGINT AS y, 1 AS a",
                                    "SELECT 9 AS z, 1 AS a, 2 AS b, 3::BIGINT AS y"}) {
        INFO(after);
        change(f.con, {before, after});
        const auto taken = take(f.con, "SELECT * FROM changing", Names{"a", "b"}, Names{"y"}, 1);
        CHECK(taken.features.values == std::vector<double>{1, 2});
        CHECK(read<std::int64_t>(taken, 0) == std::vector<std::int64_t>{3});
    }
    // Beside a repeated name, bound twice before the run.
    const std::string repeated = "SELECT 1 AS a, 7 AS v, 2 AS b";
    change(f.con, {repeated, repeated, "SELECT 7 AS v, 2 AS b, 1 AS a"});
    CHECK(take(f.con, "SELECT 8 AS v, * FROM changing", Names{"a", "b"}, {}, 1).features.values ==
          std::vector<double>{1, 2});
}

TEST_CASE("a column dropped between the bind and the run is refused, never another", "[feed]") {
    Fixture f;
    const std::string before = "SELECT 1 AS a, 2 AS b, {'b': 9} AS __sqlearn_data";
    // Another in its place; a STRUCT with a field of its name, named as a
    // query's alias might be.
    for (const std::string after :
         {"SELECT 1 AS a, 9 AS c, 9 AS d", "SELECT 1 AS a, {'b': 9} AS t, 9 AS d",
          "SELECT 1 AS a, 9 AS c, {'b': 9} AS __sqlearn_data"}) {
        INFO(after);
        change(f.con, {before, after});
        const auto said = f.refusal("SELECT * FROM changing", {"a", "b"});
        CHECK(said.starts_with("DuckDB failed while it read the data for the model."));
        CHECK(said.contains("\"b\""));
        change(f.con, {before, after});
        CHECK(f.refusal("SELECT * FROM changing", {"a"}, {"b"}).contains("\"b\""));
    }
}

TEST_CASE("data that changes while a repeated name is looked up is refused", "[feed]") {
    Fixture f;
    change(f.con, {"SELECT 1 AS a, 2 AS v", "SELECT 9 AS z, 1 AS a, 2 AS v"});
    CHECK(f.refusal("SELECT 3 AS v, * FROM changing", {"a"}) ==
          "the data changed while sqlearn was reading its columns: it had 3, then 4. Why: "
          "another connection or program wrote to it meanwhile. Fix: run it again once the data "
          "is no longer being written.");
}

TEST_CASE("columns that do not repeat are read among thousands that do", "[feed]") {
    constexpr std::size_t pairs = 1000;
    constexpr std::size_t every = 100;
    Fixture f;
    std::string sql = "SELECT 0 AS first";
    Names columns{"first"};
    std::vector<double> expected{0};
    for (std::size_t at = 0; at < pairs; ++at) {
        const auto number = std::to_string(at);
        sql.append(", -1 AS v").append(number).append(", -2 AS V").append(number);
        if (at % every == 0) {
            sql.append(", ").append(number).append(" AS u").append(number);
            columns.push_back("U" + number);
            expected.push_back(static_cast<double>(at));
        }
    }
    CHECK(take(f.con, sql, columns, {}, 1).features.values == expected);
}

TEST_CASE("a query ending in a comment is read", "[feed]") {
    Fixture f;
    const auto taken =
        take(f.con, "SELECT 1 AS a, 2::BIGINT AS y -- the end", Names{"a"}, Names{"y"}, 1);
    CHECK(taken.features.values == std::vector<double>{1});
    CHECK(read<std::int64_t>(taken, 0) == std::vector<std::int64_t>{2});
    CHECK(take(f.con, "SELECT 1 AS a, 2 AS v, 3 AS v -- the end", Names{"a"}, {}, 1)
              .features.values == std::vector<double>{1});
}

TEST_CASE("text, dates and lists are refused, naming the column and its type", "[feed]") {
    Fixture f;
    CHECK(f.refusal("SELECT 1 AS a, 'Kaunas' AS city", {"a", "city"}) ==
          not_a_number("city", "VARCHAR"));
    CHECK(f.refusal("SELECT 'ok'::ENUM('sad', 'ok') AS mood", {"mood"}) ==
          not_a_number("mood", "ENUM('sad', 'ok')"));
    // No text: no step encodes it and no form makes categories of it.
    CHECK(f.refusal("SELECT DATE '2026-12-21' AS day", {"day"}) == no_number("day", "DATE"));
    CHECK(f.refusal("SELECT [1, 2] AS l", {"l"}) == no_number("l", "INTEGER[]"));
    CHECK(f.refusal("SELECT ['a'] AS l", {"l"}) == no_number("l", "VARCHAR[]"));
    // Text set aside is no feature.
    CHECK(f.refusal("SELECT 1 AS a, 'Kaunas' AS city", {"a"}, {"city"}) == "not refused");
}

TEST_CASE("a refused column's query is not run", "[feed]") {
    Fixture f;
    // Its rows would fail: 'x0' is no number.
    CHECK(f.refusal("SELECT CAST(CAST('x' || i AS INTEGER) AS VARCHAR) AS city FROM range(3) t(i)",
                    {"city"}) == not_a_number("city", "VARCHAR"));
    // Nor is one that would work: the sequence gives its first value after.
    f.run("CREATE SEQUENCE s");
    CHECK(f.refusal("SELECT nextval('s') AS n, 'x' AS city FROM range(3)", {"n", "city"}) ==
          not_a_number("city", "VARCHAR"));
    CHECK(f.run("SELECT nextval('s')")->Fetch()->GetValue(0, 0).GetValue<std::int64_t>() == 1);
}

TEST_CASE("a column set aside comes from the same run", "[feed]") {
    Fixture f;
    f.run("CREATE SEQUENCE s");
    const auto taken = take(f.con, "SELECT random() AS r, nextval('s') AS n FROM range(10000)",
                            Names{"r", "n"}, Names{"r"}, 10'000);
    const auto aside = read<double>(taken, 0);
    REQUIRE(aside.size() == 10'000);
    std::size_t different = 0;
    for (std::size_t row = 0; row < aside.size(); ++row) {
        different += taken.features.values.at(row * 2) == aside.at(row) ? 0 : 1;
    }
    CHECK(different == 0);
    // The query ran once: the sequence moved once a row.
    CHECK(f.run("SELECT nextval('s')")->Fetch()->GetValue(0, 0).GetValue<std::int64_t>() == 10'001);
}

TEST_CASE("an ENUM set aside is text", "[feed]") {
    Fixture f;
    f.run("CREATE TYPE mood AS ENUM ('sad', 'ok')");
    const auto taken =
        take(f.con, "SELECT 1 AS a, 'ok'::mood AS m, NULL::mood AS n, DATE '2026-12-21' AS d",
             Names{"a"}, Names{"m", "n", "d"}, 1);
    REQUIRE(taken.aside != nullptr);
    const auto &types = taken.aside->Types();
    REQUIRE(types.size() == 4);
    CHECK(types.at(0) == duckdb::LogicalType::VARCHAR);
    CHECK(types.at(1) == duckdb::LogicalType::VARCHAR);
    // Any other type stays, and the rows' numbers come last.
    CHECK(types.at(2) == duckdb::LogicalType::DATE);
    CHECK(types.at(3) == duckdb::LogicalType::BIGINT);
    CHECK(taken.aside->GetValue(0, 0).ToString() == "ok");
    CHECK(taken.aside->GetValue(1, 0).IsNull());
}

TEST_CASE("the rows set aside are numbered as the matrix's", "[feed]") {
    Fixture f;
    f.run("SET preserve_insertion_order = false");
    f.run("CREATE TABLE t AS SELECT i AS __sqlearn_row, 'row number ' || i AS __SQLEARN_ROW_ "
          "FROM range(500000) t(i)");
    const auto taken = take(f.con, "SELECT * FROM t", Names{"__sqlearn_row"},
                            Names{"__SQLEARN_ROW_", "__sqlearn_row"}, 500'000);
    // Both names are taken, the second in another case.
    CHECK(taken.row == "__sqlearn_row__");
    const auto &values = taken.features.values;
    REQUIRE(values.size() == 500'000);
    const auto same = read<std::int64_t>(taken, 1);
    const auto numbers = read<std::int64_t>(taken, 2);
    REQUIRE(numbers.size() == 500'000);
    std::vector<bool> seen(numbers.size());
    std::size_t distinct = 0;
    std::size_t different = 0;
    for (std::size_t at = 0; at < numbers.size(); ++at) {
        const auto number = static_cast<std::size_t>(numbers.at(at));
        distinct += seen.at(number) ? 0 : 1;
        seen.at(number) = true;
        different += values.at(number) == static_cast<double>(same.at(at)) ? 0 : 1;
    }
    CHECK(different == 0);
    CHECK(distinct == 500'000);
}

TEST_CASE("the row column keeps its name when no column has it", "[feed]") {
    Fixture f;
    CHECK(take(f.con, "SELECT 1 AS a, 2 AS y", Names{"a"}, Names{"y"}, 1).row == "__sqlearn_row");
}

TEST_CASE("text set aside outlives the connection", "[feed]") {
    // Longer than a string_t holds in place, so it lives on a heap.
    constexpr std::size_t rows = 3000;
    Taken taken;
    {
        Fixture f;
        taken = take(f.con,
                     "SELECT i, 'a text longer than twelve bytes ' || i AS s "
                     "FROM range(3000) t(i)",
                     Names{"i"}, Names{"s"}, rows);
    }
    REQUIRE(taken.aside != nullptr);
    REQUIRE(taken.aside->Count() == rows);
    CHECK(taken.aside->GetValue(0, rows - 1).ToString() == "a text longer than twelve bytes 2999");
}

TEST_CASE("a query DuckDB refuses while it runs is a UserError with its reason", "[feed]") {
    Fixture f;
    // The text that is no number comes long after the first rows.
    const std::string sql = "SELECT CAST(CASE WHEN i = 400000 THEN 'x' ELSE i::VARCHAR END "
                            "AS INTEGER) AS n FROM range(500000) t(i)";
    try {
        (void)take(f.con, sql, Names{"n"}, {}, 0);
        FAIL("not refused");
    } catch (const UserError &error) {
        CHECK(std::string(error.what()) == "DuckDB failed while it read the data for the model.");
        CHECK(error.why().contains("Could not convert string 'x' to INT32"));
        CHECK(error.fix() == "check the columns asked for, the data, and the query, view or file "
                             "it comes from.");
    }
    // The task that failed stopped the others by the connection's interrupt
    // flag: left set, a later learn would report a Ctrl-C nobody pressed.
    CHECK_FALSE(f.con.context->IsInterrupted());
    // The connection reads on.
    CHECK(take(f.con, "SELECT 7 AS a", Names{"a"}, {}, 1).features.values ==
          std::vector<double>{7});
}

TEST_CASE("running out of memory is refused with the memory's fixes", "[feed]") {
    Fixture f;
    // Nothing spilled: the sort holds every row, far more than the limit.
    f.run("SET threads = 1");
    f.run("SET temp_directory = ''");
    f.run("SET memory_limit = '64MB'");
    try {
        (void)take(f.con, "SELECT i FROM range(10000000) t(i) ORDER BY hash(i)", Names{"i"}, {}, 0);
        FAIL("not refused");
    } catch (const UserError &error) {
        CHECK(std::string(error.what()) ==
              "DuckDB ran out of memory while reading the data for the model.");
        CHECK(error.why() ==
              "DuckDB's memory_limit is too small for the data and the query that makes it.");
        const std::string fix =
            "give DuckDB more memory with sq.set_config(memory=...), or with SET memory_limit = "
            "'...' on the connection passed to sq.set_config(connection=...), hand over fewer rows "
            "or columns, or use feed=\"stream\" on a model with partial_fit. DuckDB says: ";
        CHECK(error.fix().starts_with(fix));
        CHECK(error.fix().size() > fix.size());
    }
    CHECK_FALSE(f.con.context->IsInterrupted());
}

TEST_CASE("DuckDB's internal error is no mistake of the user's", "[feed]") {
    Fixture f;
    add_function(f.con, "breaks",
                 [](duckdb::DataChunk &, duckdb::ExpressionState &, duckdb::Vector &) {
                     throw duckdb::InternalException("a broken promise");
                 });
    try {
        (void)take(f.con, "SELECT breaks(i) AS a FROM range(10) t(i)", Names{"a"}, {}, 0);
        FAIL("not refused");
    } catch (const sq::core::Error &error) {
        CHECK(std::string(error.what()) ==
              "DuckDB failed with an internal error while reading the data for the model");
        CHECK(error.why().contains("a broken promise"));
        CHECK(error.fix().starts_with(sq::core::report_line()));
    } catch (const UserError &error) {
        FAIL("blamed on the user: " << error.message());
    }
}

TEST_CASE("a column the data lacks is refused, whatever else has its name", "[feed]") {
    Fixture f;
    // Asked of DuckDB by name alone, these would answer: the whole row (`t`),
    // the user's name, today's date.
    for (const std::string name : {"nope", "t", "user", "current_date"}) {
        INFO(name);
        const std::string message =
            "the column '" + name +
            "' is not in the data. Why: a column handed to the model must be one the data holds. "
            "Fix: name a column the data has, or check how it is spelt.";
        CHECK(f.refusal("SELECT 1 AS a, 2 AS b", {name}) == message);
        CHECK(f.refusal("SELECT 1 AS a, 2 AS b", {"a"}, {name}) == message);
        // Nor is a field of a STRUCT column named as the query's alias.
        CHECK(f.refusal("SELECT 1 AS a, {'nope': 1, 't': 2, 'user': 3, 'current_date': 4} AS s",
                        {"a"}, {name}) == message);
    }
    const std::string fields = "SELECT 1 AS a, {'user': 3, 'nope': 4} AS t";
    CHECK(f.refusal(fields, {"user"}).starts_with("the column 'user' is not in the data."));
    CHECK(f.refusal(fields, {"a"}, {"nope"}).starts_with("the column 'nope' is not in the data."));
}

TEST_CASE("columns named as SQL's own names are read", "[feed]") {
    Fixture f;
    const auto plain = take(f.con, "SELECT 1::BIGINT AS t, 2::BIGINT AS user, 3 AS current_date",
                            Names{"user", "t", "current_date"}, Names{"t", "user"}, 1);
    CHECK(plain.features.values == std::vector<double>{2, 1, 3});
    CHECK(read<std::int64_t>(plain, 0) == std::vector<std::int64_t>{1});
    CHECK(read<std::int64_t>(plain, 1) == std::vector<std::int64_t>{2});
    // A STRUCT column named t, with a field named as a column beside it.
    const auto nested = take(f.con, "SELECT {'user': 9::BIGINT} AS t, 2::BIGINT AS user",
                             Names{"user"}, Names{"user", "t"}, 1);
    CHECK(nested.features.values == std::vector<double>{2});
    CHECK(read<std::int64_t>(nested, 0) == std::vector<std::int64_t>{2});
    CHECK(nested.aside->GetValue(1, 0).ToString() == "{'user': 9}");
}

TEST_CASE("a query DuckDB does not bind is refused with its reason", "[feed]") {
    Fixture f;
    CHECK(f.refusal("SELECT a FROM no_such_table", {"a"}).contains("no_such_table"));
}

TEST_CASE("an interrupt while the query runs is no mistake of the user's", "[feed]") {
    Fixture f;
    began().store(false);
    add_function(f.con, "begins",
                 [](duckdb::DataChunk &args, duckdb::ExpressionState &, duckdb::Vector &result) {
                     began().store(true);
                     began().notify_all();
                     result.Reference(args.data.at(0));
                 });
    // Asked once the query's first rows are computed; it would not end by
    // itself.
    const std::jthread asking([&f] {
        began().wait(false);
        f.con.Interrupt();
    });
    CHECK_THROWS_AS(take(f.con,
                         "SELECT sum(begins(a.i) + b.i) AS s FROM range(10000000) a(i), "
                         "range(10000000) b(i)",
                         Names{"s"}, {}, 1),
                    duckdb::InterruptException);
    // Had the query failed before `begins` ran, the thread would wait for
    // ever: let it go, so a regression fails here instead of timing out.
    const bool ran = began().exchange(true);
    began().notify_all();
    CHECK(ran);
}

TEST_CASE("a missing target is refused, its NULLs counted in every chunk", "[feed]") {
    Fixture f;
    // 5,000 rows are three chunks of DuckDB's; a NULL every 1,000 rows.
    const auto taken = take(f.con,
                            "SELECT i AS a, CASE WHEN i % 1000 = 0 THEN NULL ELSE i END AS y "
                            "FROM range(5000) r(i)",
                            Names{"a"}, Names{"y"}, 5000);
    std::string said = "not refused";
    try {
        sq::feed::refuse_missing_target(taken, "churned");
    } catch (const UserError &error) {
        said = error.message();
    }
    CHECK(said == "the target 'churned' is missing in 5 row(s). Why: a model learns only from "
                  "rows whose answer is known. Fix: leave those rows out of the data passed to "
                  "train.");
}

TEST_CASE("a target of NaN, or of no rows, is not missing", "[feed]") {
    Fixture f;
    CHECK_NOTHROW(sq::feed::refuse_missing_target(
        take(f.con, "SELECT 1 AS a, 'nan'::DOUBLE AS y", Names{"a"}, Names{"y"}, 1), "y"));
    CHECK_NOTHROW(sq::feed::refuse_missing_target(
        take(f.con, "SELECT 1 AS a, NULL::VARCHAR AS y WHERE false", Names{"a"}, Names{"y"}, 0),
        "y"));
}
