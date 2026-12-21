/// @file
/// The estimate of a fetch and the check before it, on a DuckDB connection.
#include "core/error.hpp"
#include "session/session.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/optional_ptr.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/types/vector.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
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
#include <cstddef>
#include <cstdint>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>

namespace {

using sq::core::UserError;
using sq::session::check;
using Names = std::vector<std::string>;

/// The bytes the estimate of a fetch gives, with nothing set aside.
std::uint64_t estimate(duckdb::Connection &con, std::string_view sql, const Names &features,
                       std::string_view feed) {
    return sq::session::estimate(con, sql, features, {}, feed).bytes;
}

/// The bytes the estimate of a fetch gives, with columns set aside.
std::uint64_t estimate(duckdb::Connection &con, std::string_view sql, const Names &features,
                       const Names &aside, std::string_view feed) {
    return sq::session::estimate(con, sql, features, aside, feed).bytes;
}

constexpr std::uint64_t mega = 1'000'000;
constexpr std::uint64_t five = 5 * mega;
constexpr std::uint64_t giga = 1'000 * mega;

/// An in-memory DuckDB and its connection.
struct Fixture {
    duckdb::DuckDB db{nullptr};
    duckdb::Connection con{db};
};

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

TEST_CASE("a fetch of numbers needs only the count", "[session]") {
    Fixture f;
    const std::vector<std::string> columns = {"a", "b"};
    const std::string query = "SELECT i::DOUBLE AS a, i AS b FROM range(1000) t(i)";
    CHECK(estimate(f.con, query, columns, "pandas") == 1000 * 2 * 16);
    CHECK(estimate(f.con, query, columns, "numpy") == 1000 * 2 * 8);
    CHECK(estimate(f.con, query, columns, "stream") == 1000 * 2 * 8);
    CHECK(estimate(f.con, query, columns, "arrow") == 1000 * 2 * 16);
}

TEST_CASE("a column set aside is counted twice, and the rows' numbers beside it", "[session]") {
    Fixture f;
    const Names features = {"a"};
    const Names aside = {"b"};
    const std::string query = "SELECT i::DOUBLE AS a, i AS b FROM range(1000) t(i)";
    // numpy and the stream hold a feature once; the target twice, with a mask;
    // beside it the rows' numbers, 8 bytes each.
    CHECK(estimate(f.con, query, features, aside, "numpy") == 1000 * (8 + 17 + 8));
    CHECK(estimate(f.con, query, features, aside, "stream") == 1000 * (8 + 17 + 8));
    // The numbers are one column, however many are set aside.
    CHECK(estimate(f.con, query, {}, Names{"a", "b"}, "numpy") == 1000 * (17 + 17 + 8));
    // The other forms count it as a feature.
    CHECK(estimate(f.con, query, features, aside, "pandas") == 1000 * 2 * 16);
    CHECK(estimate(f.con, query, features, aside, "arrow") == 1000 * 2 * 16);
    // Only a target, and the rows' numbers.
    CHECK(estimate(f.con, query, {}, aside, "numpy") == 1000 * (17 + 8));
}

TEST_CASE("the rows counted come with the size", "[session]") {
    Fixture f;
    const Names columns = {"a", "b"};
    const auto size = sq::session::estimate(
        f.con, "SELECT i::DOUBLE AS a, i AS b FROM range(1000) t(i)", columns, {}, "numpy");
    CHECK(size.rows == 1000);
    CHECK(size.bytes == 1000 * 2 * 8);
    CHECK(
        sq::session::estimate(f.con, "SELECT 1.0 AS a WHERE false", Names{"a"}, {}, "numpy").rows ==
        0);
}

TEST_CASE("a nested or text feature of a numpy fetch is counted as text", "[session]") {
    Fixture f;
    const std::string query = "SELECT [1, 2, 3] AS l, 1.0 AS a FROM range(10)";
    // [1, 2, 3] is 9 characters: twice with its mask byte, beside 8 once.
    CHECK(estimate(f.con, query, Names{"l", "a"}, "numpy") == 10 * (8 + (2 * (64 + 9) + 1)));
}

TEST_CASE("an ENUM set aside is counted as the text numpy receives", "[session]") {
    Fixture f;
    CHECK(!f.con.Query("CREATE TYPE mood AS ENUM ('happy', 'sad', 'in between')")->HasError());
    const std::string rows = "FROM (VALUES ('happy'), ('sad'), ('in between'), ('happy')) v(m)";
    const std::string as_enum = "SELECT 1.0 AS a, m::mood AS m " + rows;
    const std::string as_text = "SELECT 1.0 AS a, m::VARCHAR AS m " + rows;
    for (const std::string_view feed : {"numpy", "stream"}) {
        INFO(feed);
        const auto text = estimate(f.con, as_text, Names{"a"}, Names{"m"}, feed);
        // Text of 5, 3, 10 and 5 characters averages 5.75: 8 + 2 * 69.75 + 1 = 148.5 a
        // row, and 8 for its number.
        CHECK(text == 626);
        CHECK(estimate(f.con, as_enum, Names{"a"}, Names{"m"}, feed) == text);
    }
    // The other forms hold an ENUM as they always did: as a number.
    for (const std::string_view feed : {"pandas", "arrow"}) {
        INFO(feed);
        CHECK(estimate(f.con, as_enum, Names{"a"}, Names{"m"}, feed) == 4 * 2 * 16);
    }
    // As a feature of the other forms it is a number as well.
    CHECK(estimate(f.con, as_enum, Names{"m"}, "pandas") == 4 * 2 * 8);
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

TEST_CASE("a column is found ignoring case, as DuckDB finds it", "[session]") {
    Fixture f;
    const std::string query = "SELECT 1.0 AS a, 'xy' AS s FROM range(4)";
    CHECK(estimate(f.con, query, Names{"A"}, "pandas") == 4 * 2 * 8);
    CHECK(estimate(f.con, query, Names{"A"}, Names{"S"}, "numpy") ==
          4 * (8 + (2 * (64 + 2) + 1) + 8));
    // The query's own alias `t` and its fields are no column.
    CHECK_THROWS_AS(estimate(f.con, "SELECT {'q': 1} AS s", Names{"t"}, "pandas"), UserError);
    CHECK_THROWS_AS(estimate(f.con, "SELECT 1 AS a, {'user': 1} AS t", Names{"user"}, "pandas"),
                    UserError);
}

TEST_CASE("a name that fits more than one column is refused before the count", "[session]") {
    Fixture f;
    const auto refusal = [&f](const std::string &query, const Names &features, const Names &aside,
                              std::string_view feed) {
        try {
            (void)estimate(f.con, query, features, aside, feed);
        } catch (const UserError &error) {
            return error.message();
        }
        return std::string("not refused");
    };
    const std::string why = ". Why: DuckDB reads names that differ only in case as one, so which "
                            "of them is meant cannot be told. Fix: rename one of them in the "
                            "query the data comes from.";
    CHECK(!f.con.Query("CREATE SEQUENCE s")->HasError());
    // Counting its rows would move the sequence.
    const std::string query = "SELECT 1.0 AS a, 2.0 AS \"A\", 3.0 AS b FROM range(3) t(i) "
                              "WHERE nextval('s') > 0";
    for (const std::string_view feed : {"numpy", "pandas"}) {
        INFO(feed);
        CHECK(refusal(query, {"a"}, {"b"}, feed) ==
              "the name 'a' fits more than one column of the data: 'a' and 'A'" + why);
        CHECK(refusal(query, {"b"}, {"A"}, feed) ==
              "the name 'A' fits more than one column of the data: 'a' and 'A'" + why);
    }
    CHECK(f.con.Query("SELECT nextval('s')")->Fetch()->GetValue(0, 0).ToString() == "1");
}

TEST_CASE("the columns beside a repeated name nobody asked for are counted", "[session]") {
    Fixture f;
    // Inside a query of its own DuckDB would call these a, A_1 and A_1_1.
    const std::string query = "SELECT 'x' AS a, 'xy' AS \"A\", 'xyz' AS \"A_1\", 1.0 AS b";
    CHECK(estimate(f.con, query, Names{"A_1", "b"}, "pandas") == 2 * (64 + 3 + 8));
}

TEST_CASE("the estimate counts by name columns that move after the bind", "[session]") {
    Fixture f;
    change(f.con, {"SELECT 'x' AS s, 'four' AS z", "SELECT 'four' AS z, 'x' AS s"});
    CHECK(estimate(f.con, "SELECT * FROM changing", Names{"s"}, "pandas") == 2 * (64 + 1));
    // Dropped, another in its place: never counted as that one.
    change(f.con, {"SELECT 'x' AS s, 1 AS a", "SELECT 'four' AS z, {'s': 'x'} AS t"});
    CHECK_THROWS_AS(estimate(f.con, "SELECT * FROM changing", Names{"s"}, "pandas"), UserError);
}

TEST_CASE("the estimate of a query ending in a comment is made", "[session]") {
    Fixture f;
    CHECK(estimate(f.con, "SELECT 'x' AS s -- the end", Names{"s"}, "pandas") == 2 * (64 + 1));
}

TEST_CASE("a column set aside the query lacks is refused", "[session]") {
    Fixture f;
    CHECK_THROWS_AS(estimate(f.con, "SELECT 1.0 AS a", Names{"a"}, Names{"nope"}, "numpy"),
                    UserError);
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
    CHECK_THROWS_AS(check(f.con, query, columns, {}, "pandas", 30 * mega, false), UserError);
    CHECK_THROWS_AS(check(f.con, query, columns, {}, "pandas", 30 * mega, true), UserError);
    CHECK_NOTHROW(check(f.con, query, columns, {}, "pandas", 40 * mega, false));
    CHECK_NOTHROW(check(f.con, query, columns, {}, "pandas", 40 * mega, true));
    // A limit below half the budget leaves the hand-over the rest: 30 - 5 = 25 MB.
    sq::session::set_memory_limit(f.con, five);
    CHECK_NOTHROW(check(f.con, query, columns, {}, "pandas", 30 * mega, false));
    CHECK_THROWS_AS(check(f.con, query, columns, {}, "pandas", 20 * mega, false), UserError);
}

TEST_CASE("the check gives back what the estimate read", "[session]") {
    Fixture f;
    const Names features = {"a"};
    const Names aside = {"b"};
    const std::string query = "SELECT i::DOUBLE AS a, i AS b FROM range(1000) t(i)";
    sq::session::set_memory_limit(f.con, giga);
    const auto size = check(f.con, query, features, aside, "numpy", 40 * mega, false);
    CHECK(size.rows == 1000);
    CHECK(size.bytes == 1000 * (8 + 17 + 8));
    // A numpy matrix of a million numbers is 8 MB: it passes a room that
    // twice that would not.
    const std::string big = "SELECT i::DOUBLE AS a FROM range(1000000) t(i)";
    CHECK_NOTHROW(check(f.con, big, features, {}, "numpy", 30 * mega, false));
    CHECK_THROWS_AS(check(f.con, big, features, {}, "pandas", 20 * mega, false), UserError);
}

TEST_CASE("a query DuckDB refuses while it runs is the data's, with its reason", "[session]") {
    Fixture f;
    // The text that is no number comes long after the first rows.
    const std::string query =
        "SELECT n FROM (SELECT CAST(CASE WHEN i = 400000 THEN 'x' ELSE "
        "i::VARCHAR END AS INTEGER) AS n FROM range(500000) t(i)) WHERE n >= 0";
    try {
        (void)estimate(f.con, query, Names{"n"}, "numpy");
        FAIL("not refused");
    } catch (const UserError &error) {
        CHECK(error.why().contains("Could not convert string 'x' to INT32"));
        CHECK(error.fix() == "check the columns asked for, the data, and the query, view or file "
                             "it comes from.");
    }
    // The task that failed stopped the others by the interrupt flag, which a
    // later read would take for a Ctrl-C nobody pressed.
    CHECK_FALSE(f.con.context->IsInterrupted());
}

TEST_CASE("running out of memory is refused with the memory's fixes", "[session]") {
    Fixture f;
    CHECK(!f.con.Query("SET threads = 1")->HasError());
    CHECK(!f.con.Query("SET temp_directory = ''")->HasError());
    CHECK(!f.con.Query("SET memory_limit = '64MB'")->HasError());
    try {
        (void)estimate(f.con, "SELECT DISTINCT hash(i) AS i FROM range(30000000) t(i)", Names{"i"},
                       "numpy");
        FAIL("not refused");
    } catch (const UserError &error) {
        CHECK(std::string(error.what()) ==
              "DuckDB ran out of memory while reading the data for the model.");
        CHECK(error.fix().contains("sq.set_config(memory=...)"));
    }
    CHECK_FALSE(f.con.context->IsInterrupted());
}

TEST_CASE("DuckDB's internal error is no mistake of the user's", "[session]") {
    Fixture f;
    add_function(f.con, "breaks",
                 [](duckdb::DataChunk &, duckdb::ExpressionState &, duckdb::Vector &) {
                     throw duckdb::InternalException("a broken promise");
                 });
    try {
        (void)estimate(f.con, "SELECT i AS a FROM range(10) t(i) WHERE breaks(i) > 0", Names{"a"},
                       "numpy");
        FAIL("not refused");
    } catch (const sq::core::Error &error) {
        CHECK(error.why().contains("a broken promise"));
        CHECK(error.fix().starts_with(sq::core::report_line()));
    } catch (const UserError &error) {
        FAIL("blamed on the user: " << error.message());
    }
}

TEST_CASE("an interrupt while the estimate runs is no mistake of the user's", "[session]") {
    Fixture f;
    began().store(false);
    add_function(f.con, "begins",
                 [](duckdb::DataChunk &args, duckdb::ExpressionState &, duckdb::Vector &result) {
                     began().store(true);
                     began().notify_all();
                     result.Reference(args.data.at(0));
                 });
    const std::jthread asking([&f] {
        began().wait(false);
        f.con.Interrupt();
    });
    CHECK_THROWS_AS(estimate(f.con,
                             "SELECT a.i AS s FROM range(10000000) a(i), range(10000000) b(i) "
                             "WHERE begins(a.i) + b.i >= 0",
                             Names{"s"}, "numpy"),
                    duckdb::InterruptException);
    // Had the query failed before `begins` ran, the thread would wait for
    // ever: let it go, so a regression fails here instead of timing out.
    const bool ran = began().exchange(true);
    began().notify_all();
    CHECK(ran);
}
