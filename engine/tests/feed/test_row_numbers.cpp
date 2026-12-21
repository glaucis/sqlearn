/// @file
/// The rows a model predicts for, by number: numbered apart or refused.
#include "core/error.hpp"
#include "feed/row_numbers.hpp"

#include "duckdb/common/allocator.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/value.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <memory>
#include <span> // IWYU pragma: keep
#include <string>
#include <string_view> // IWYU pragma: keep
#include <vector>

namespace {

using sq::feed::RowNumbers;
using Rows = duckdb::ColumnDataCollection;

/// A user's DuckDB and a connection of theirs.
struct Fixture {
    duckdb::DuckDB db{nullptr};
    duckdb::Connection con{db};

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

TEST_CASE("rows numbered apart pass in any order, two of one number are refused", "[row_numbers]") {
    struct Case {
        std::vector<std::string> batches; ///< each batch's numbers
        std::string refused;              ///< empty when they pass
    };
    const std::vector<Case> cases{
        {{"SELECT i FROM range(5000) t(i)", "SELECT i + 5000 FROM range(3) t(i)"}, ""},
        {{"SELECT 5000 - i FROM range(5000) t(i)"}, ""},
        {{"SELECT i FROM range(3, 6) t(i)", "SELECT i FROM range(3) t(i)"}, ""},
        {{"SELECT NULL::BIGINT WHERE false"}, ""},
        {{"SELECT i FROM range(4) t(i)", "SELECT i + 3 FROM range(4) t(i)"},
         "rows to predict share a number (numbers shared: 1)"},
        {{"SELECT i % 2 FROM range(4) t(i)"}, "rows to predict share a number (numbers shared: 2)"},
    };
    for (const Case &one : cases) {
        INFO(one.batches.front());
        Fixture f;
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

TEST_CASE("a row without a number is refused wherever it is", "[row_numbers]") {
    Fixture f;
    for (const std::string sql :
         {"SELECT nullif(i, 2999) FROM range(3000) t(i)", "SELECT NULL::BIGINT"}) {
        INFO(sql);
        RowNumbers numbers;
        CHECK(refusal<sq::core::Error>([&] { numbers.add(*f.held(sql)); }) ==
              "a row to predict has no number");
    }
}

TEST_CASE("numbers that are no BIGINT are a precondition's failure", "[row_numbers]") {
    // 2^53 and 2^53 + 1 are one DOUBLE.
    Fixture f;
    for (const std::string sql : {"SELECT 1::DOUBLE", "SELECT 1::INTEGER", "SELECT '1'",
                                  "SELECT 1::HUGEINT", "SELECT NULL::DOUBLE WHERE false"}) {
        INFO(sql);
        RowNumbers numbers;
        CHECK_THROWS_AS(numbers.add(*f.held(sql)), sq::core::PreconditionError);
    }
}
