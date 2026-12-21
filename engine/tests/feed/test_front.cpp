/// @file
/// The rows a model predicts for, by number: numbered apart or refused, and the
/// columns handed back before the predictions beside their own rows alone.
#include "core/error.hpp"
#include "feed/front.hpp"
#include "feed/tables.hpp"

#include "duckdb/common/allocator.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/value.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <cstddef>
#include <memory>
#include <span> // IWYU pragma: keep
#include <string>
#include <string_view> // IWYU pragma: keep
#include <vector>

namespace {

using sq::core::UserError;
using sq::feed::RowNumbers;
using Rows = duckdb::ColumnDataCollection;
using Names = std::vector<std::string>;

/// A user's DuckDB, a connection of theirs, and predictions `p` of `count` rows
/// numbered from 0.
struct Fixture {
    duckdb::DuckDB db{nullptr};
    duckdb::Connection con{db};

    explicit Fixture(int count = 0) {
        run("CREATE TABLE p AS SELECT i AS __sqlearn_row, i * 10 AS prediction FROM range(" +
            std::to_string(count) + ") t(i)");
    }

    duckdb::unique_ptr<duckdb::QueryResult> run(const std::string &sql) {
        auto result = con.Query(sql);
        INFO(sql);
        INFO((result->HasError() ? result->GetError() : ""));
        REQUIRE(!result->HasError());
        return result;
    }

    /// Return a query's rows as numbers a read gives.
    std::unique_ptr<Rows> held(const std::string &sql) {
        const auto result = run(sql);
        auto rows =
            std::make_unique<Rows>(duckdb::Allocator::DefaultAllocator(), result->GetTypes());
        rows->Append(result->Collection());
        return rows;
    }

    /// Return every value of a query as text, a row a line.
    std::string shown(const std::string &sql) {
        std::string text;
        const auto result = run(sql);
        const auto rows = result->Collection().GetRows();
        for (std::size_t row = 0; row < rows.size(); ++row) {
            for (std::size_t column = 0; column < result->ColumnCount(); ++column) {
                text += (column == 0 ? "" : "|") + rows.GetValue(column, row).ToString();
            }
            text += '\n';
        }
        return text;
    }

    /// Return how many tables the private database holds.
    std::string tables() {
        return shown("SELECT count(*) FROM duckdb_tables() WHERE database_name = "
                     "'__sqlearn_feed'");
    }
};

/// Return what a refusal says; it must come.
template <typename Refused, typename Work> std::string refusal(const Work &work) {
    try {
        work();
    } catch (const Refused &error) {
        return error.what();
    }
    FAIL("nothing was refused");
    return {};
}

} // namespace

TEST_CASE("rows numbered apart pass in any order, two of one number are refused", "[front]") {
    struct Case {
        std::vector<std::string> batches; ///< each batch's numbers
        std::string refused;              ///< empty when they pass
    };
    const std::vector<Case> cases{
        {{"SELECT i FROM range(5000) t(i)", "SELECT i + 5000 FROM range(3) t(i)"}, ""},
        {{"SELECT 5000 - i FROM range(5000) t(i)"}, ""},
        {{"SELECT i FROM range(3, 6) t(i)", "SELECT i FROM range(3) t(i)"}, ""},
        {{"SELECT i::INTEGER FROM range(3) t(i)"}, ""},
        {{"SELECT NULL::BIGINT WHERE false"}, ""},
        {{"SELECT i FROM range(4) t(i)", "SELECT i + 3 FROM range(4) t(i)"},
         "rows to predict share a number (numbers shared: 1)"},
        {{"SELECT i % 2 FROM range(4) t(i)"}, "rows to predict share a number (numbers shared: 2)"},
        {{"SELECT (i % 3)::INTEGER FROM range(4) t(i)"},
         "rows to predict share a number (numbers shared: 1)"},
    };
    for (const Case &one : cases) {
        INFO(one.batches.front());
        Fixture f;
        f.run("DROP TABLE p");
        f.run("CREATE TABLE p (__sqlearn_row BIGINT)");
        RowNumbers numbers;
        for (const std::string &batch : one.batches) {
            numbers.add(*f.held(batch));
            f.run("INSERT INTO p " + batch);
        }
        if (one.refused.empty()) {
            CHECK_NOTHROW(numbers.check(f.con, "p"));
        } else {
            CHECK(refusal<sq::core::Error>([&] { numbers.check(f.con, "p"); }) == one.refused);
        }
    }
}

TEST_CASE("a row without a number is refused, of any type, wherever it is", "[front]") {
    Fixture f;
    for (const std::string sql :
         {"SELECT nullif(i, 2999) FROM range(3000) t(i)", "SELECT NULL::BIGINT",
          "SELECT CASE WHEN i <> 1 THEN 'a' || i END FROM range(3) t(i)"}) {
        INFO(sql);
        RowNumbers numbers;
        CHECK(refusal<sq::core::Error>([&] { numbers.add(*f.held(sql)); }) ==
              "a row to predict has no number");
    }
}

TEST_CASE("the front is beside its own rows, whatever is written after", "[front]") {
    Fixture f(3);
    f.run("CREATE TABLE t AS SELECT 2 - i AS row, 'v' || (2 - i) AS \"a b\", i AS c0 "
          "FROM range(-2, 3) t(i)");
    const Names columns{"C0", "a b"};
    const auto front = sq::feed::copy_front(f.con, "SELECT * FROM t -- a comment", "ROW", columns);
    f.run("DELETE FROM t");
    CHECK_NOTHROW(sq::feed::check_front(f.con, front->name(), columns, "p", Names{"prediction"}));
    f.run("SET default_order = 'DESC'");
    CHECK(f.shown(sq::feed::predictions_query("p", Names{"prediction"}, front->name(), columns)) ==
          "2|v0|0\n1|v1|10\n0|v2|20\n");
    CHECK(f.shown(sq::feed::predictions_query("p", Names{"prediction"}, "", {})) == "0\n10\n20\n");
}

TEST_CASE("a front that cannot be read is refused and leaves no table", "[front]") {
    Fixture f(3);
    const Names columns{"a"};
    CHECK(refusal<UserError>([&] {
              (void)sq::feed::copy_front(f.con, "SELECT 1 AS row, 2 AS b", "row", columns);
          }).contains("'a'"));
    CHECK(refusal<UserError>([&] {
              (void)sq::feed::copy_front(f.con, "SELECT 1 AS row, 2 AS a, 3 AS A", "row", columns);
          }).contains("'a'"));
    CHECK(refusal<UserError>([&] {
              (void)sq::feed::copy_front(
                  f.con,
                  "SELECT i AS row, CASE WHEN i < 5000 THEN i ELSE error('broken') END AS a "
                  "FROM range(6000) t(i)",
                  "row", columns);
          }) == "DuckDB failed while it read the columns to hand back with the predictions.");
    CHECK(f.tables() == "0\n");
}
