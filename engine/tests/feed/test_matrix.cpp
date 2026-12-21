/// @file
/// The hand-over's matrix: a query run once, its features row by row as
/// DuckDB's casts to DOUBLE, and the columns set aside beside it.
#include "core/error.hpp"
#include "feed/feed.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/column/column_data_collection_iterators.hpp" // IWYU pragma: keep
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/types/vector.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp" // IWYU pragma: keep
#include "duckdb/common/vector/vector_iterator.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <bit>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <span>   // IWYU pragma: keep
#include <stop_token>
#include <string>
#include <string_view>
#include <thread>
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

/// Return the message refusing a column of a type.
std::string not_a_number(std::string_view column, std::string_view type) {
    return "column '" + std::string(column) + "' reaches the model as " + std::string(type) +
           ", not as a number. Why: a numpy matrix holds numbers only. Fix: encode it with a "
           "step (sq.encode.onehot()), hand the model text as categories (feed=\"pandas\"), or "
           "leave it out of the data.";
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
    for (const std::uint64_t expected : {0U, 10U, 1'000'000U}) {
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
}

TEST_CASE("text, dates and lists are refused, naming the column and its type", "[feed]") {
    Fixture f;
    CHECK(f.refusal("SELECT 1 AS a, 'Kaunas' AS city", {"a", "city"}) ==
          not_a_number("city", "VARCHAR"));
    CHECK(f.refusal("SELECT DATE '2026-12-21' AS day", {"day"}) == not_a_number("day", "DATE"));
    CHECK(f.refusal("SELECT [1, 2] AS l", {"l"}) == not_a_number("l", "INTEGER[]"));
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
        CHECK(error.fix() == "Fix the query the data comes from.");
    }
    // The connection reads on.
    CHECK(take(f.con, "SELECT 7 AS a", Names{"a"}, {}, 1).features.values ==
          std::vector<double>{7});
}

TEST_CASE("a column the query lacks is refused with DuckDB's reason", "[feed]") {
    Fixture f;
    const std::string sql = "SELECT 1 AS a";
    CHECK(f.refusal(sql, {"nope"}).contains("\"nope\" not found"));
    CHECK(f.refusal(sql, {"a"}, {"nope"}).contains("\"nope\" not found"));
}

TEST_CASE("an interrupt is no mistake of the user's", "[feed]") {
    Fixture f;
    // DuckDB forgets an interrupt when a statement begins, so it is asked
    // again until one meets the query, which would not end by itself.
    const std::jthread asking([&f](const std::stop_token &stop) {
        while (!stop.stop_requested()) {
            f.con.Interrupt();
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
    });
    CHECK_THROWS_AS(take(f.con,
                         "SELECT sum(a.i + b.i) AS s FROM range(10000000) a(i), "
                         "range(10000000) b(i)",
                         Names{"s"}, {}, 1),
                    duckdb::InterruptException);
}
