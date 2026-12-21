/// @file
/// The hand-over's reader: a query run once, its rows given in batches of the
/// size asked for.
#include "core/error.hpp"
#include "feed/feed.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/column/column_data_collection_iterators.hpp" // IWYU pragma: keep
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/types/vector.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp" // IWYU pragma: keep
#include "duckdb/common/vector/vector_iterator.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <array>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstddef> // IWYU pragma: keep
#include <cstdint>
#include <cstdlib>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <format>
#include <limits>
#include <memory> // IWYU pragma: keep
#include <new>
#include <optional> // IWYU pragma: keep
#include <span>     // IWYU pragma: keep
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>

namespace {

/// Return the size from which an allocation of this thread's by `new` fails, as
/// when memory runs out; 0 when none does.
std::size_t &failing_size() {
    static thread_local std::size_t size = 0;
    return size;
}

} // namespace

// The program's own allocation, so that a test can have one fail. The array
// forms call these.
// NOLINTBEGIN(cppcoreguidelines-no-malloc, cppcoreguidelines-owning-memory)
void *operator new(std::size_t size) {
    if (failing_size() > 0 && size >= failing_size()) {
        throw std::bad_alloc();
    }
    void *memory = std::malloc(size > 0 ? size : 1);
    if (memory == nullptr) {
        throw std::bad_alloc();
    }
    return memory;
}
void operator delete(void *memory) noexcept {
    std::free(memory);
}
void operator delete(void *memory, std::size_t /*size*/) noexcept {
    std::free(memory);
}
// NOLINTEND(cppcoreguidelines-no-malloc, cppcoreguidelines-owning-memory)

namespace {

using sq::core::UserError;
using sq::feed::Features;
using sq::feed::Reader;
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
        REQUIRE(!result->HasError());
        return result;
    }
};

/// Return the last column held, the row numbers.
std::vector<std::int64_t> numbers_of(const Taken &taken) {
    std::vector<std::int64_t> numbers;
    for (auto &chunk : taken.aside->Chunks()) {
        const auto source = chunk.data.back().Values<std::int64_t>();
        for (std::size_t row = 0; row < chunk.size(); ++row) {
            numbers.push_back(source.GetValueUnsafe(row));
        }
    }
    return numbers;
}

/// Drop a reader after a task failed behind it, the failure unread.
/// @return False when the read itself met the failure each time, or none came:
///         nothing was shown.
bool dropped_before_its_failure(Fixture &f) {
    constexpr std::size_t rounds = 20;
    constexpr std::size_t rows = 2048;
    // A small buffer, which DuckDB's other threads fill behind the reader.
    f.run("SET threads = 4");
    f.run("SET max_streaming_buffer_size = '64KB'");
    const std::string sql = "SELECT CAST(CASE WHEN i = 60000 THEN 'x' ELSE i::VARCHAR END "
                            "AS INTEGER) AS n FROM range(100000) t(i)";
    for (std::size_t round = 0; round < rounds; ++round) {
        f.run("BEGIN");
        f.run("CREATE TABLE kept AS SELECT 7 AS a");
        try {
            Reader reader(f.con, sql, Names{"n"}, {}, Features::matrix);
            while (reader.next(rows)) {
                std::this_thread::sleep_for(std::chrono::milliseconds(1));
                // The task that failed stopped the others.
                if (f.con.context->IsInterrupted()) {
                    return true;
                }
            }
        } catch (const UserError &) {
            // The failure was met by the read itself, which aborts the
            // transaction, as DuckDB's own read does: again.
            CHECK(f.con.Query("SELECT 1")->HasError());
        }
        f.run("ROLLBACK");
    }
    return false;
}

/// Check that the transaction with the table `kept` goes on, and is committed.
void check_kept(Fixture &f) {
    f.run("SELECT a FROM kept");
    f.run("COMMIT");
    f.run("SELECT a FROM kept");
}

/// Return the values' bits, so that a NaN equals itself.
std::vector<std::uint64_t> bits(const std::vector<double> &values) {
    std::vector<std::uint64_t> all;
    all.reserve(values.size());
    for (const double value : values) {
        all.push_back(std::bit_cast<std::uint64_t>(value));
    }
    return all;
}

/// Return the next batch, which must come.
Taken batch_of(Reader &reader, std::size_t rows) {
    auto batch = reader.next(rows);
    if (!batch) {
        throw std::logic_error("the rows had come to their end");
    }
    return std::move(*batch);
}

/// Return the UserError the next batches are refused with, which must come.
UserError refusal(Reader &reader, std::size_t rows) {
    try {
        while (reader.next(rows)) {
        }
    } catch (const UserError &error) {
        return error;
    }
    throw std::logic_error("the rows came to their end");
}

} // namespace

TEST_CASE("every batch holds the rows asked for but the last", "[feed]") {
    constexpr std::size_t all = 100'000;
    constexpr double all_summed = 4'999'950'000;
    Fixture f;
    for (const std::size_t rows : std::array<std::size_t, 6>{1, 7, 2048, 65'536, all, 2 * all}) {
        INFO(rows);
        Reader reader(f.con, "SELECT i FROM range(100000) t(i)", Names{"i"}, {}, Features::matrix);
        std::size_t read = 0;
        std::size_t batches = 0;
        std::size_t wrong_size = 0;
        std::size_t misplaced = 0;
        double sum = 0;
        while (const auto batch = reader.next(rows)) {
            const auto &features = batch->features;
            const std::size_t expected = std::min(rows, all - read);
            wrong_size += features.rows == expected && features.values.size() == expected ? 0 : 1;
            for (const double value : features.values) {
                misplaced += value == static_cast<double>(read) ? 0 : 1;
                sum += value;
                ++read;
            }
            ++batches;
        }
        CHECK(read == all);
        CHECK(batches == (all + rows - 1) / rows);
        CHECK(wrong_size == 0);
        CHECK(misplaced == 0);
        CHECK(sum == all_summed);
        // The end stays the end.
        CHECK_FALSE(reader.next(rows).has_value());
    }
}

TEST_CASE("batches of any size hold the rows of one", "[feed]") {
    Fixture f;
    rc::prop("the batches joined are take's matrix", [&f] {
        const auto rows = *rc::gen::inRange<std::size_t>(0, 10'001);
        const auto size = *rc::gen::inRange<std::size_t>(1, 5001);
        const std::string sql =
            "SELECT CASE WHEN hash(i) % 5 = 0 THEN NULL ELSE i END AS a, "
            "CASE WHEN hash(i, 1) % 7 = 0 THEN NULL ELSE i / 3 END AS b, i AS y FROM range(" +
            std::to_string(rows) + ") t(i)";
        const Names columns{"b", "a"};
        const Names aside{"y"};
        const auto whole = take(f.con, sql, columns, aside, rows);
        Reader reader(f.con, sql, columns, aside, Features::matrix);
        std::vector<double> values;
        std::int64_t number = 0;
        while (const auto batch = reader.next(size)) {
            RC_ASSERT(batch->features.columns == columns.size());
            RC_ASSERT(batch->aside->Count() == batch->features.rows);
            values.insert(values.end(), batch->features.values.begin(),
                          batch->features.values.end());
            for (const std::int64_t given : numbers_of(*batch)) {
                RC_ASSERT(given == number);
                ++number;
            }
        }
        RC_ASSERT(whole.features.rows == rows);
        RC_ASSERT(bits(values) == bits(whole.features.values));
        RC_ASSERT(number == static_cast<std::int64_t>(rows));
    });
}

TEST_CASE("no rows gives one empty batch, then nothing", "[feed]") {
    Fixture f;
    const std::string sql = "SELECT 1 AS a, 'x' AS s, DATE '2026-12-21' AS d WHERE false";
    Reader reader(f.con, sql, Names{"a"}, Names{"s", "d"}, Features::matrix);
    const Taken batch = batch_of(reader, 10);
    CHECK(batch.features.rows == 0);
    CHECK(batch.features.columns == 1);
    REQUIRE(batch.aside != nullptr);
    CHECK(batch.aside->Count() == 0);
    CHECK(batch.aside->Types() == duckdb::vector<duckdb::LogicalType>{duckdb::LogicalType::VARCHAR,
                                                                      duckdb::LogicalType::DATE,
                                                                      duckdb::LogicalType::BIGINT});
    CHECK_FALSE(reader.next(10).has_value());
}

TEST_CASE("the columns' types are known before the first batch", "[feed]") {
    Fixture f;
    const std::string sql = "SELECT 1 AS a, 'ok'::mood AS mood, 'sad'::mood AS y";
    f.run("CREATE TYPE mood AS ENUM ('sad', 'ok')");
    {
        // By the names asked for, the features first.
        const Reader matrix(f.con, sql, Names{"A"}, Names{"y"}, Features::matrix);
        CHECK(matrix.types() == duckdb::child_list_t<duckdb::LogicalType>{
                                    {duckdb::Identifier("A"), duckdb::LogicalType::DOUBLE},
                                    {duckdb::Identifier("y"), matrix.types().at(1).second}});
        CHECK(matrix.types().at(1).second.ToString() == "ENUM('sad', 'ok')");
    }
    const Reader held(f.con, sql, Names{"mood", "a"}, Names{"y"}, Features::held);
    const auto &types = held.types();
    REQUIRE(types.size() == 3);
    CHECK(types.at(0).first == duckdb::Identifier("mood"));
    CHECK(types.at(0).second.ToString() == "ENUM('sad', 'ok')");
    CHECK(types.at(1).second == duckdb::LogicalType::INTEGER);
    CHECK(types.at(2).second.ToString() == "ENUM('sad', 'ok')");
}

TEST_CASE("a held batch keeps DuckDB's types", "[feed]") {
    constexpr std::size_t rows = 5000;
    Fixture f;
    // Text longer than a string_t holds in place; a NULL of each every 11 rows.
    f.run("CREATE TABLE t AS SELECT i, "
          "CASE WHEN i % 11 > 0 THEN 'a text longer than twelve bytes ' || i END AS s, "
          "CASE WHEN i % 11 > 0 THEN (CASE WHEN i % 2 = 0 THEN 'ok' ELSE 'sad' END)"
          "::ENUM('sad', 'ok') END AS e, "
          "CASE WHEN i % 11 > 0 THEN DATE '2026-12-21' + i::INTEGER END AS d, "
          "CASE WHEN i % 11 > 0 THEN [i, NULL, i + 1] END AS l, "
          "CASE WHEN i % 11 > 0 THEN (i / 4)::DECIMAL(20, 2) END AS n, "
          "CASE WHEN i % 11 > 0 THEN {'x': i, 'y': [i::VARCHAR]} END AS r, "
          "CASE WHEN i % 11 > 0 THEN [i, i + 1]::BIGINT[2] END AS p FROM range(5000) t(i)");
    const Names columns{"s", "e", "d", "l", "n", "r", "p"};
    const auto expected = f.run("SELECT s, e, d, l, n, r, p, e, i FROM t")->Collection().GetRows();
    Reader reader(f.con, "SELECT * FROM t", columns, Names{"e"}, Features::held);
    std::size_t read = 0;
    std::size_t different = 0;
    // No size of DuckDB's own: most batches cross a chunk's end.
    while (const auto batch = reader.next(777)) {
        CHECK(batch->features.values.empty());
        CHECK(batch->features.columns == 0);
        REQUIRE(batch->aside != nullptr);
        REQUIRE(batch->features.rows == batch->aside->Count());
        const auto &types = batch->aside->Types();
        REQUIRE(types.size() == columns.size() + 2);
        for (std::size_t at = 0; at < columns.size(); ++at) {
            CHECK(types.at(at) == reader.types().at(at).second);
        }
        CHECK(types.at(0) == duckdb::LogicalType::VARCHAR);
        CHECK(types.at(1).ToString() == "ENUM('sad', 'ok')");
        CHECK(types.at(2) == duckdb::LogicalType::DATE);
        CHECK(types.at(3).ToString() == "BIGINT[]");
        CHECK(types.at(4) == duckdb::LogicalType::DECIMAL(20, 2));
        CHECK(types.at(5).ToString() == "STRUCT(x BIGINT, y VARCHAR[])");
        CHECK(types.at(6).ToString() == "BIGINT[2]");
        // Set aside, an ENUM is one too.
        CHECK(types.at(7).ToString() == "ENUM('sad', 'ok')");
        const auto given = batch->aside->GetRows();
        for (std::size_t row = 0; row < given.size(); ++row) {
            for (std::size_t at = 0; at < types.size(); ++at) {
                different += duckdb::Value::NotDistinctFrom(given.GetValue(at, row),
                                                            expected.GetValue(at, read))
                                 ? 0
                                 : 1;
            }
            ++read;
        }
    }
    CHECK(read == rows);
    CHECK(different == 0);
}

TEST_CASE("a chunk's parts keep constants and repeated values", "[feed]") {
    constexpr std::size_t rows = 5000;
    Fixture f;
    // One value for every row, NULLs alone, and values a join repeats, nested
    // ones too: right however DuckDB holds them (its stream gives them flat).
    f.run("CREATE TABLE few AS SELECT j, 'a repeated text longer than twelve ' || j AS s, "
          "[j, NULL] AS l, {'x': ['v' || j]} AS r FROM range(3) t(j)");
    const std::string sql = "SELECT i, 7 AS c, NULL::INTEGER AS n, "
                            "'a constant text longer than twelve bytes' AS t, [1, NULL, 3] AS k, "
                            "{'x': [1, 2]} AS q, j, s, l, r "
                            "FROM range(5000) o(i) JOIN few ON j = i % 3";
    const Names aside{"c", "n", "t", "k", "q", "s", "l", "r", "i"};
    const Names columns{"c", "n", "j", "i"};
    Reader reader(f.con, sql, columns, aside, Features::matrix);
    std::vector<std::size_t> seen(rows);
    std::size_t wrong = 0;
    while (const auto batch = reader.next(777)) {
        const auto given = batch->aside->GetRows();
        const auto &values = batch->features.values;
        for (std::size_t row = 0; row < batch->features.rows; ++row) {
            const std::size_t at = row * columns.size();
            const auto i = static_cast<std::size_t>(values.at(at + 3));
            ++seen.at(i);
            const bool numbers = values.at(at) == 7 && std::isnan(values.at(at + 1)) &&
                                 values.at(at + 2) == static_cast<double>(i % 3);
            std::string shown;
            for (std::size_t column = 0; column < aside.size(); ++column) {
                shown += given.GetValue(column, row).ToString() + ";";
            }
            const std::string expected = std::format(
                "7;NULL;a constant text longer than twelve bytes;[1, NULL, 3];{{'x': [1, 2]}};"
                "a repeated text longer than twelve {0};[{0}, NULL];{{'x': [v{0}]}};{1};",
                i % 3, i);
            if (shown != expected) {
                UNSCOPED_INFO(shown);
            }
            wrong += numbers && shown == expected ? 0 : 1;
        }
    }
    CHECK(wrong == 0);
    CHECK(std::ranges::count(seen, 1U) == rows);
}

TEST_CASE("asking for more rows than there are takes no memory for them", "[feed]") {
    constexpr std::size_t most = 65'536;
    Fixture f;
    Reader reader(f.con, "SELECT i FROM range(3) t(i)", Names{"i"}, {}, Features::matrix);
    const Taken batch = batch_of(reader, std::numeric_limits<std::size_t>::max());
    CHECK(batch.features.values == std::vector<double>{0, 1, 2});
    CHECK(batch.features.values.capacity() <= most);
}

TEST_CASE("held features of no columns are rows alone", "[feed]") {
    Fixture f;
    Reader reader(f.con, "SELECT i FROM range(3000) t(i)", {}, {}, Features::held);
    const Taken first = batch_of(reader, 2900);
    CHECK(first.features.rows == 2900);
    CHECK(first.aside == nullptr);
    CHECK(batch_of(reader, 2900).features.rows == 100);
}

TEST_CASE("a reader dropped half-way leaves the connection usable", "[feed]") {
    Fixture f;
    f.run("BEGIN");
    f.run("CREATE TABLE kept AS SELECT 7 AS a");
    {
        // It would not end by itself.
        Reader reader(f.con, "SELECT a.i FROM range(10000000) a(i), range(10000000) b(i)",
                      Names{"i"}, {}, Features::matrix);
        REQUIRE(reader.next(3000).has_value());
    }
    CHECK_FALSE(f.con.context->IsInterrupted());
    // The user's transaction goes on.
    CHECK(take(f.con, "SELECT a FROM kept", Names{"a"}, {}, 1).features.values ==
          std::vector<double>{7});
    f.run("COMMIT");
}

TEST_CASE("a reader dropped before a failure it did not read leaves no interrupt", "[feed]") {
    Fixture f;
    REQUIRE(dropped_before_its_failure(f));
    CHECK_FALSE(f.con.context->IsInterrupted());
}

TEST_CASE("a reader dropped before a failure it did not read leaves the transaction", "[feed]") {
    Fixture f;
    REQUIRE(dropped_before_its_failure(f));
    check_kept(f);
}

TEST_CASE("a failure in a later batch is refused as in the first", "[feed]") {
    Fixture f;
    // One thread and a small buffer, so DuckDB does not reach the row that
    // fails before the first batches are given.
    f.run("SET threads = 1");
    f.run("SET max_streaming_buffer_size = '64KB'");
    const std::string sql = "SELECT CAST(CASE WHEN i = 400000 THEN 'x' ELSE i::VARCHAR END "
                            "AS INTEGER) AS n FROM range(500000) t(i)";
    Reader reader(f.con, sql, Names{"n"}, {}, Features::matrix);
    std::size_t good = 0;
    const auto read_all = [&] {
        while (const auto batch = reader.next(1000)) {
            good += batch->features.rows;
        }
    };
    std::string message;
    try {
        read_all();
    } catch (const UserError &error) {
        message = error.message();
        CHECK(std::string(error.what()) == "DuckDB failed while it read the data for the model.");
        CHECK(error.why().contains("Could not convert string 'x' to INT32"));
        CHECK(error.fix() == "check the columns asked for, the data, and the query, view or file "
                             "it comes from.");
    }
    // Every batch before the chunk that failed was given.
    CHECK(good > 390'000);
    CHECK(good <= 400'000);
    CHECK_FALSE(message.empty());
    CHECK_FALSE(f.con.context->IsInterrupted());
    // Asked again, it is no end of the rows: the same refusal.
    CHECK(refusal(reader, 1000).message() == message);
}

TEST_CASE("a reader keeps its connection busy, and reads on", "[feed]") {
    constexpr std::size_t all = 500'000;
    Fixture f;
    Reader reader(f.con, "SELECT i FROM range(500000) t(i)", Names{"i"}, {}, Features::matrix);
    std::size_t read = 0;
    while (const auto batch = reader.next(100'000)) {
        read += batch->features.rows;
        if (read < all) {
            CHECK(f.con.Query("SELECT 1")->HasError());
        }
    }
    CHECK(read == all);
    f.run("SELECT 1");
}

TEST_CASE("a reader whose result was closed under it is refused, never short", "[feed]") {
    Fixture f;
    Reader reader(f.con, "SELECT i FROM range(5000000) t(i)", Names{"i"}, {}, Features::matrix);
    REQUIRE(reader.next(10).has_value());
    // As closing the connection does.
    f.con.context->Destroy();
    CHECK(std::string(refusal(reader, 10'000).what()) ==
          "DuckDB failed while it read the data for the model.");
    // Asked again, the rows given already do not come back.
    CHECK_THROWS_AS(reader.next(1), UserError);
}

TEST_CASE("a reader reads on, refuses and is dropped after its connection is", "[feed]") {
    Fixture f;
    auto con = std::make_unique<duckdb::Connection>(f.db);
    Reader whole(*con, "SELECT i FROM range(5000) t(i)", Names{"i"}, {}, Features::matrix);
    REQUIRE(whole.next(10).has_value());
    con.reset();
    CHECK(whole.next(10'000).value_or(Taken{}).features.rows == 4990);

    con = std::make_unique<duckdb::Connection>(f.db);
    // Nothing read ahead: the failure is met by the second read.
    REQUIRE(!con->Query("SET threads = 1")->HasError());
    REQUIRE(!con->Query("SET max_streaming_buffer_size = '16KB'")->HasError());
    Reader failing(*con,
                   "SELECT CASE WHEN i < 300000 THEN i ELSE error('broken') END AS i "
                   "FROM range(400000) t(i)",
                   Names{"i"}, {}, Features::matrix);
    REQUIRE(failing.next(10).has_value());
    con.reset();
    CHECK(refusal(failing, 400'000).why().contains("broken"));

    con = std::make_unique<duckdb::Connection>(f.db);
    {
        Reader dropped(*con, "SELECT i FROM range(5000000) t(i)", Names{"i"}, {}, Features::matrix);
        REQUIRE(dropped.next(10).has_value());
        con.reset();
    }
}

TEST_CASE("an interrupt between two batches ends the reading as an interrupt", "[feed]") {
    Fixture f;
    Reader reader(f.con, "SELECT i FROM range(5000000) t(i)", Names{"i"}, {}, Features::matrix);
    REQUIRE(reader.next(10).has_value());
    f.con.Interrupt();
    CHECK_THROWS_AS(refusal(reader, 10'000), duckdb::InterruptException);
}

TEST_CASE("a reader dropped after an interrupt it did not read leaves it", "[feed]") {
    Fixture f;
    {
        Reader reader(f.con, "SELECT i FROM range(5000000) t(i)", Names{"i"}, {}, Features::matrix);
        REQUIRE(reader.next(10).has_value());
        f.con.Interrupt();
    }
    CHECK(f.con.context->IsInterrupted());
}

TEST_CASE("a reader dropped after an interrupt it did not read leaves the transaction", "[feed]") {
    Fixture f;
    f.run("BEGIN");
    f.run("CREATE TABLE kept AS SELECT 7 AS a");
    {
        Reader reader(f.con, "SELECT i FROM range(5000000) t(i)", Names{"i"}, {}, Features::matrix);
        REQUIRE(reader.next(10).has_value());
        f.con.Interrupt();
    }
    // The caller's part, once it has seen the interrupt.
    f.con.context->ClearInterrupt();
    check_kept(f);
}

TEST_CASE("a reader left part-way by an exception gives no more rows", "[feed]") {
    constexpr std::size_t large = std::size_t{256} * 1024;
    Fixture f;
    Reader reader(f.con, "SELECT i FROM range(500000) t(i)", Names{"i"}, Names{"i"},
                  Features::matrix);
    REQUIRE(reader.next(10).has_value());
    // The matrix grows as the rows come, until there is no memory.
    failing_size() = large;
    CHECK_THROWS_AS(reader.next(200'000, 1), std::bad_alloc);
    failing_size() = 0;
    CHECK_THROWS_AS(reader.next(10), sq::core::PreconditionError);
    CHECK_THROWS_AS(reader.next(10), sq::core::PreconditionError);
}

TEST_CASE("a batch of no rows is no batch to ask for", "[feed]") {
    Fixture f;
    Reader reader(f.con, "SELECT i FROM range(3) t(i)", Names{"i"}, {}, Features::matrix);
    CHECK_THROWS_AS(reader.next(0), sq::core::PreconditionError);
    // Refused before anything is read.
    CHECK(batch_of(reader, 3).features.values == std::vector<double>{0, 1, 2});
}

TEST_CASE("running out of memory is refused with the reader's own fixes", "[feed]") {
    constexpr std::array<std::string_view, 2> fixes{"close other programs", "predict fewer rows"};
    Fixture f;
    f.run("SET threads = 1");
    f.run("SET temp_directory = ''");
    f.run("SET memory_limit = '64MB'");
    Reader reader(f.con, "SELECT i FROM range(10000000) t(i) ORDER BY hash(i)", Names{"i"}, {},
                  Features::matrix, fixes);
    const UserError refused = refusal(reader, 1000);
    CHECK(std::string(refused.what()) ==
          "DuckDB ran out of memory while reading the data for the model.");
    CHECK(refused.fix().starts_with("close other programs, or predict fewer rows. DuckDB says: "));
}
