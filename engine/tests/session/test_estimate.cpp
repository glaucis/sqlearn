/// @file
/// The estimate of a fetch and the check before it, on a DuckDB connection.
#include "core/error.hpp"
#include "session/session.hpp"

#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"

#include <catch2/catch_test_macros.hpp>

#include <cstdint>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace {

using sq::core::UserError;
using sq::session::check;
using sq::session::estimate;

constexpr std::uint64_t mega = 1'000'000;
constexpr std::uint64_t five = 5 * mega;
constexpr std::uint64_t giga = 1'000 * mega;

/// An in-memory DuckDB and its connection.
struct Fixture {
    duckdb::DuckDB db{nullptr};
    duckdb::Connection con{db};
};

} // namespace

TEST_CASE("a fetch of numbers needs only the count", "[session]") {
    Fixture f;
    const std::vector<std::string> columns = {"a", "b"};
    const std::string query = "SELECT i::DOUBLE AS a, i AS b FROM range(1000) t(i)";
    CHECK(estimate(f.con, query, columns, "pandas") == 1000 * 2 * 16);
    CHECK(estimate(f.con, query, columns, "numpy") == 1000 * 2 * (16 + 1));
    CHECK(estimate(f.con, query, columns, "stream") == 1000 * 2 * (16 + 1));
    CHECK(estimate(f.con, query, columns, "arrow") == 1000 * 2 * 16);
}

TEST_CASE("a text column counts its average length", "[session]") {
    Fixture f;
    const std::vector<std::string> both = {"a", "s"};
    CHECK(estimate(f.con, "SELECT 1.0 AS a, 'abcd' AS s", both, "pandas") == 152);
    // A NULL counts in the rows and not in the average: (2 + 4) / 2 = 3.
    const std::string nulls =
        "SELECT * FROM (VALUES ('ab', 1.0), ('abcd', 2.0), (NULL, 3.0)) v(s, a)";
    const std::vector<std::string> swapped = {"s", "a"};
    CHECK(estimate(f.con, nulls, swapped, "pandas") == 3 * 2 * (64 + 3) + 3 * 16);
}

TEST_CASE("a nested column is counted as its text", "[session]") {
    Fixture f;
    const std::string query =
        "SELECT [1, 2, 3] AS l, {'q': 10} AS st, 'ab'::BLOB AS bl FROM range(10)";
    // [1, 2, 3] and {'q': 10} are 9 characters, the blob 'ab' 2.
    CHECK(estimate(f.con, query, std::vector<std::string>{"l"}, "pandas") == 10 * 2 * (64 + 9));
    CHECK(estimate(f.con, query, std::vector<std::string>{"st"}, "pandas") == 10 * 2 * (64 + 9));
    CHECK(estimate(f.con, query, std::vector<std::string>{"bl"}, "pandas") == 10 * 2 * (64 + 2));
}

TEST_CASE("no rows or no columns is no bytes", "[session]") {
    Fixture f;
    CHECK(estimate(f.con, "SELECT 'x' AS s, 1.0 AS a WHERE false",
                   std::vector<std::string>{"s", "a"}, "numpy") == 0);
    CHECK(estimate(f.con, "SELECT 1.0 AS a", std::vector<std::string>{}, "numpy") == 0);
}

TEST_CASE("a column's name is quoted, whatever it holds", "[session]") {
    Fixture f;
    const std::string query = "SELECT 1.0 AS \"a b\", 'xy' AS \"say \"\"hi\"\"\"";
    CHECK(estimate(f.con, query, std::vector<std::string>{"a b", "say \"hi\""}, "pandas") ==
          2 * (8 + 64 + 2));
}

TEST_CASE("a column the query lacks is refused", "[session]") {
    Fixture f;
    CHECK_THROWS_AS(estimate(f.con, "SELECT 1.0 AS a", std::vector<std::string>{"nope"}, "pandas"),
                    UserError);
    CHECK_THROWS_AS(estimate(f.con, "NOT SQL AT ALL", std::vector<std::string>{"a"}, "pandas"),
                    UserError);
}

TEST_CASE("a fetch over the allowance is refused, one within it passes", "[session]") {
    Fixture f;
    const std::vector<std::string> columns = {"a"};
    // A million numbers estimate 16 MB. A limit above half the budget counts
    // as half, so the room is half the budget: 15 MB refuses, 20 MB passes.
    const std::string query = "SELECT i::DOUBLE AS a FROM range(1000000) t(i)";
    sq::session::set_memory_limit(f.con, giga);
    CHECK_THROWS_AS(check(f.con, query, columns, "pandas", 30 * mega, false), UserError);
    CHECK_THROWS_AS(check(f.con, query, columns, "pandas", 30 * mega, true), UserError);
    CHECK_NOTHROW(check(f.con, query, columns, "pandas", 40 * mega, false));
    CHECK_NOTHROW(check(f.con, query, columns, "pandas", 40 * mega, true));
    // A limit below half the budget leaves the hand-over the rest: 30 - 5 = 25 MB.
    sq::session::set_memory_limit(f.con, five);
    CHECK_NOTHROW(check(f.con, query, columns, "pandas", 30 * mega, false));
    CHECK_THROWS_AS(check(f.con, query, columns, "pandas", 20 * mega, false), UserError);
}
