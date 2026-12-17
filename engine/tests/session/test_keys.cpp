/// @file
/// The data keys: the content hash, the keys of files, and the tables of a
/// database file, on DuckDB connections.
#include "core/error.hpp"
#include "session/facts.hpp"
#include "session/session.hpp"
#include "session/signs.hpp"

#include "duckdb.h"
#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/appender.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <catch2/matchers/catch_matchers.hpp>
#include <catch2/matchers/catch_matchers_string.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <filesystem>
#include <format>
#include <fstream>
#include <functional>
// std::ios: misc-include-cleaner counts it used, include-what-you-use takes it
// from <fstream>.
#include <ios> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <system_error>
#include <thread>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <numeric>
#include <optional>
// std::ostream, showValue's stream: misc-include-cleaner counts it used,
// include-what-you-use takes it from another header.
#include <ostream> // IWYU pragma: keep
#include <utility>
#include <vector>

namespace {

using sq::core::UserError;
using sq::session::content_key;
using sq::session::file_facts;
using sq::session::file_key;
using sq::session::file_table;
using sq::session::full_reads;
using sq::session::key_named;
using sq::session::Named;
using sq::session::notice_edit;
using sq::session::storage;

/// An in-memory DuckDB and its connection.
struct Fixture {
    duckdb::DuckDB db{nullptr};
    duckdb::Connection con{db};
};

/// A folder of its own, removed with it.
struct Folder {
    std::filesystem::path path;
    Folder() {
        static std::atomic<int> counter = 0;
        path = std::filesystem::temp_directory_path() /
               ("sqlearn_keys_" +
                std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()) + "_" +
                std::to_string(counter++));
        std::filesystem::create_directories(path);
    }
    Folder(const Folder &) = delete;
    Folder(Folder &&) = delete;
    Folder &operator=(const Folder &) = delete;
    Folder &operator=(Folder &&) = delete;
    ~Folder() {
        std::error_code ec;
        std::filesystem::remove_all(path, ec);
    }
};

/// A database file with one table, `customers`, of 5000 doubles, checkpointed.
struct Shop {
    Folder folder;
    duckdb::DuckDB db;
    duckdb::Connection con;
    Shop() : db((folder.path / "shop.duckdb").string()), con(db) {
        con.Query("CREATE TABLE customers AS SELECT range::DOUBLE AS x FROM range(5000)");
        con.Query("CHECKPOINT");
    }

    /// Read the table as a learning read does.
    /// @return What it is keyed by and the warning it gave.
    std::pair<std::vector<std::int64_t>, std::optional<std::string>> read() {
        const auto table = file_table(con, "customers").value_or(sq::session::FileTable{});
        const auto key = content_key(con, "SELECT * FROM " + table.sql_name);
        const auto st = storage(con, table.sql_name);
        auto warning = notice_edit(table, key.rows, key.schema, st);
        auto blocks = st.blocks;
        blocks.insert(blocks.end(), st.edited_groups.begin(), st.edited_groups.end());
        blocks.push_back(st.unwritten);
        return {blocks, warning};
    }
};

/// A C API result, destroyed on every path.
struct Result {
    duckdb_result value{};
    Result() = default;
    Result(const Result &) = delete;
    Result(Result &&) = delete;
    Result &operator=(const Result &) = delete;
    Result &operator=(Result &&) = delete;
    ~Result() { duckdb_destroy_result(&value); }
};

/// A C API appender, destroyed on every path.
struct Appender {
    duckdb_appender value = nullptr;
    Appender() = default;
    Appender(const Appender &) = delete;
    Appender(Appender &&) = delete;
    Appender &operator=(const Appender &) = delete;
    Appender &operator=(Appender &&) = delete;
    ~Appender() { duckdb_appender_destroy(&value); }
};

/// The content key of a table `t` of `x` holding exactly these rows, built in
/// a database of its own, so no key under test is ever its own oracle.
/// @param rows The rows of `t`, in order.
/// @return The key of `SELECT * FROM t` there.
sq::session::ContentKey key_of_rows(const std::vector<std::int32_t> &rows) {
    Fixture oracle;
    oracle.con.Query("CREATE TABLE t (x INTEGER)");
    for (const auto row : rows) {
        oracle.con.Query("INSERT INTO t VALUES (" + std::to_string(row) + ")");
    }
    return content_key(oracle.con, "SELECT * FROM t");
}

} // namespace

TEST_CASE("a changed value, a moved row or a renamed column changes the content key", "[keys]") {
    Fixture f;
    const auto base = content_key(f.con, "SELECT * FROM (VALUES (1, 'a'), (2, 'b')) v(i, s)");
    CHECK(base.rows == 2);
    CHECK(base.schema == sq::session::Schema{{"i", "INTEGER"}, {"s", "VARCHAR"}});
    CHECK(base.hash ==
          content_key(f.con, "SELECT * FROM (VALUES (1, 'a'), (2, 'b')) v(i, s)").hash);
    CHECK(base.hash !=
          content_key(f.con, "SELECT * FROM (VALUES (1, 'a'), (2, 'c')) v(i, s)").hash);
    CHECK(base.hash !=
          content_key(f.con, "SELECT * FROM (VALUES (2, 'b'), (1, 'a')) v(i, s)").hash);
    const auto renamed = content_key(f.con, "SELECT * FROM (VALUES (1, 'a'), (2, 'b')) v(j, s)");
    CHECK(renamed.schema != base.schema);
    CHECK(content_key(f.con, "SELECT 1 AS a WHERE false").rows == 0);
    CHECK(content_key(f.con, "SELECT 1 AS a WHERE false").hash == 0);
}

TEST_CASE("an UPDATE keeping the row count changes the content key", "[keys]") {
    Fixture f;
    f.con.Query("CREATE TABLE t AS SELECT range AS x FROM range(100)");
    f.con.Query("CREATE VIEW v AS SELECT * FROM t");
    const auto table = content_key(f.con, "SELECT * FROM t");
    const auto view = content_key(f.con, "SELECT * FROM v");
    f.con.Query("UPDATE t SET x = x + 1 WHERE x = 5");
    const auto table_after = content_key(f.con, "SELECT * FROM t");
    const auto view_after = content_key(f.con, "SELECT * FROM v");
    CHECK(table_after.rows == table.rows);
    CHECK(table_after.hash != table.hash);
    CHECK(view_after.hash != view.hash);
}

TEST_CASE("equal data on two connections has one content key", "[keys]") {
    Fixture a;
    Fixture b;
    const std::string sql = "SELECT i, i::VARCHAR AS s FROM range(50) t(i)";
    const auto first = content_key(a.con, sql);
    const auto second = content_key(b.con, sql);
    CHECK(first.rows == second.rows);
    CHECK(first.hash == second.hash);
    CHECK(first.schema == second.schema);
}

TEST_CASE("a query DuckDB refuses is named", "[keys]") {
    Fixture f;
    CHECK_THROWS_AS(content_key(f.con, "SELECT * FROM nowhere"), UserError);
}

TEST_CASE("every content hash is one full read", "[keys]") {
    Fixture f;
    f.con.Query("CREATE TABLE counted AS SELECT range::BIGINT AS x FROM range(100)");
    const auto before = full_reads();
    static_cast<void>(content_key(f.con, "SELECT * FROM counted"));
    static_cast<void>(content_key(f.con, "SELECT * FROM counted"));
    CHECK(full_reads() == before + 2);
    CHECK_THROWS_AS(content_key(f.con, "SELECT * FROM nowhere"), UserError);
    CHECK(full_reads() == before + 2);
}

TEST_CASE("a file's key is its facts, sorted by path", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto b = folder.path / "b.csv";
    const auto a = folder.path / "a.csv";
    std::ofstream(b) << "x\n1\n2\n";
    std::ofstream(a) << "x\n1\n";
    // A moment past the margin: the files, just written, are not too fresh.
    const auto later = std::chrono::system_clock::now() + std::chrono::minutes(1);
    const auto keys = file_key(f.con, (folder.path / "*.csv").string(), later);
    REQUIRE(keys.size() == 2);
    CHECK(keys.at(0).facts == file_facts(a));
    CHECK(keys.at(1).facts == file_facts(b));
    CHECK(keys.at(0).facts.path == std::filesystem::canonical(a).string());
    CHECK(keys.at(1).facts.path == std::filesystem::canonical(b).string());
    CHECK(keys.at(0).facts.size == 4);
    CHECK(keys.at(1).facts.size == 6);
    CHECK_FALSE(keys.at(0).bytes.has_value());
    CHECK(keys.at(0).facts.mtime_ns > 1'000'000'000LL * 1'000'000'000LL);
    CHECK(keys.at(0).facts == file_key(f.con, a.string(), later).at(0).facts);
    std::filesystem::last_write_time(a,
                                     std::filesystem::last_write_time(a) + std::chrono::hours(1));
    CHECK(file_key(f.con, a.string()).at(0).facts.mtime_ns != keys.at(0).facts.mtime_ns);
}

TEST_CASE("a glob matching nothing is named", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto pattern = (folder.path / "*.parquet").string();
    CHECK_THROWS_WITH(file_key(f.con, pattern),
                      Catch::Matchers::ContainsSubstring("No file matches '" + pattern + "'"));
    const auto missing = (folder.path / "missing.csv").string();
    CHECK_THROWS_WITH(file_key(f.con, missing),
                      Catch::Matchers::ContainsSubstring("No file matches '" + missing + "'"));
}

TEST_CASE("a table of a database file is found, a temporary or in-memory one is not", "[keys]") {
    Shop shop;
    const auto table = file_table(shop.con, "customers").value_or(sq::session::FileTable{});
    CHECK(table.file == std::filesystem::canonical(shop.folder.path / "shop.duckdb").string());
    CHECK(table.qualified == "main.customers");
    CHECK(table.sql_name == "\"shop\".\"main\".\"customers\"");
    CHECK(file_table(shop.con, "main.customers").has_value());
    CHECK(file_table(shop.con, "shop.customers").has_value());
    CHECK(file_table(shop.con, "shop.main.customers").has_value());
    CHECK_FALSE(file_table(shop.con, "a.b.c.d").has_value());
    CHECK_FALSE(file_table(shop.con, "customers.").has_value());
    CHECK_FALSE(file_table(shop.con, "nothing").has_value());
    shop.con.Query("CREATE VIEW v AS SELECT * FROM customers");
    CHECK_FALSE(file_table(shop.con, "v").has_value());
    shop.con.Query("CREATE TEMP TABLE customers AS SELECT 1 AS x");
    CHECK_FALSE(file_table(shop.con, "customers").has_value());
    Fixture memory;
    memory.con.Query("CREATE TABLE m AS SELECT 1 AS x");
    CHECK_FALSE(file_table(memory.con, "m").has_value());
}

TEST_CASE("a table updated in place gets a new key", "[keys]") {
    Shop shop;
    const auto [first, none] = shop.read();
    CHECK_FALSE(none.has_value());
    shop.con.Query("UPDATE customers SET x = x * 2");
    shop.con.Query("CHECKPOINT");
    const auto [second, warning] = shop.read();
    CHECK(second != first);
    REQUIRE(warning.has_value());
    CHECK_THAT(warning.value_or(""),
               Catch::Matchers::ContainsSubstring("main.customers in shop.duckdb"));
    CHECK_THAT(warning.value_or(""), Catch::Matchers::ContainsSubstring("Fix: nothing to do"));
}

TEST_CASE("an unchanged table keeps its key", "[keys]") {
    Shop shop;
    const auto first = shop.read();
    shop.con.Query("CHECKPOINT");
    const auto second = shop.read();
    CHECK(second.first == first.first);
    CHECK_FALSE(second.second.has_value());
}

TEST_CASE("a new table written at its first checkpoint is not warned about", "[keys]") {
    Folder folder;
    duckdb::DuckDB db((folder.path / "new.duckdb").string());
    duckdb::Connection con(db);
    con.Query("CREATE TABLE customers AS SELECT range::DOUBLE AS x FROM range(5000)");
    const auto read = [&] {
        const auto table = file_table(con, "customers").value_or(sq::session::FileTable{});
        const auto key = content_key(con, "SELECT * FROM " + table.sql_name);
        const auto st = storage(con, table.sql_name);
        return std::pair{st, notice_edit(table, key.rows, key.schema, st)};
    };
    const auto first = read();
    CHECK(first.first.unwritten > 0);
    con.Query("CHECKPOINT");
    const auto second = read();
    CHECK(second.first != first.first);
    CHECK_FALSE(second.second.has_value());
}

TEST_CASE("an edit before a checkpoint gets a new key", "[keys]") {
    Shop shop;
    shop.con.Query("CREATE TABLE other AS SELECT 1 AS a");
    shop.con.Query("CHECKPOINT");
    const auto first = shop.read();
    shop.con.Query("UPDATE other SET a = 2"); // another table: no new key
    CHECK(shop.read().first == first.first);
    shop.con.Query("UPDATE customers SET x = -x WHERE x = 3");
    const auto edited = shop.read();
    CHECK(edited.first != first.first);
    REQUIRE(edited.second.has_value());
    CHECK_THAT(edited.second.value_or(""),
               Catch::Matchers::ContainsSubstring("changed since sqlearn last"));
    shop.con.Query("CHECKPOINT"); // writes the edit seen above: said once only
    const auto written = shop.read();
    CHECK(written.first != edited.first);
    CHECK_FALSE(written.second.has_value());
    CHECK_FALSE(shop.read().second.has_value());
}

TEST_CASE("a checkpoint writing inserted rows is not warned about", "[keys]") {
    Shop shop;
    CHECK_FALSE(shop.read().second.has_value());
    shop.con.Query("INSERT INTO customers VALUES (1)");
    CHECK_FALSE(shop.read().second.has_value()); // more rows: a new key, said by it
    shop.con.Query("CHECKPOINT");
    CHECK_FALSE(shop.read().second.has_value());
}

TEST_CASE("a reused block list with other data is a new key", "[keys]") {
    // DuckDB hands out the smallest free block id, so after enough updates and
    // checkpoints a table's block list repeats with other values in it (the
    // research of #115, e1). The key must not repeat with it.
    Folder folder;
    duckdb::DuckDB db((folder.path / "reuse.duckdb").string());
    duckdb::Connection con(db);
    con.Query("CREATE TABLE t AS SELECT range AS a FROM range(300000)");
    con.Query("CHECKPOINT");
    constexpr int most_steps = 8;
    constexpr int first_row = 5;
    std::vector<std::pair<std::vector<std::int64_t>, std::uint64_t>> seen;
    bool repeated = false;
    for (int step = 0; step < most_steps && !repeated; ++step) {
        con.Query("UPDATE t SET a = -" + std::to_string(step + 1) +
                  " WHERE a = " + std::to_string(step + first_row));
        con.Query("CHECKPOINT");
        const auto table = file_table(con, "t").value_or(sq::session::FileTable{});
        const auto blocks = storage(con, table.sql_name).blocks;
        const auto named = key_named(con, Named::table, "t", false, false);
        REQUIRE(named.content.has_value());
        const auto now = named.content.value_or(sq::session::ContentKey{-1, 0, {}}).hash;
        for (const auto &[earlier, hash] : seen) {
            if (earlier == blocks) {
                repeated = true;
                CHECK(hash != now);
            }
        }
        seen.emplace_back(blocks, now);
    }
    CHECK(repeated);
}

TEST_CASE("0.0 and -0.0 are different content", "[keys]") {
    Fixture f;
    const auto key = [&](const std::string &sql) { return content_key(f.con, sql).hash; };
    CHECK(key("SELECT 0.0::DOUBLE AS x") != key("SELECT -0.0::DOUBLE AS x"));
    CHECK(key("SELECT 0.0::FLOAT AS x") != key("SELECT -0.0::FLOAT AS x"));
    CHECK(key("SELECT 0.0::DOUBLE AS x") == key("SELECT 0.0::DOUBLE AS x"));
    CHECK(key("SELECT 1::INTEGER AS i, 0.0::DOUBLE AS x") !=
          key("SELECT 1::INTEGER AS i, -0.0::DOUBLE AS x"));
    // A zero in a list or a struct: the sign is folded in by the same rule.
    CHECK(key("SELECT [1.0, 0.0::DOUBLE] AS x") != key("SELECT [1.0, -0.0::DOUBLE] AS x"));
    CHECK(key("SELECT {'a': 0.0::DOUBLE} AS x") != key("SELECT {'a': -0.0::DOUBLE} AS x"));
}

TEST_CASE("every NaN is one value to the key", "[keys]") {
    // DuckDB treats all NaNs as one value (so a NaN with another payload is no
    // stale answer: nothing computed in DuckDB tells them apart).
    Fixture f;
    CHECK(content_key(f.con, "SELECT 'nan'::DOUBLE AS x").hash ==
          content_key(f.con, "SELECT -'nan'::DOUBLE AS x").hash);
}

TEST_CASE("values DuckDB's hash folds together are different content", "[keys]") {
    // DuckDB hashes an INTERVAL as the XOR of its three parts' hashes, and a
    // 128-bit value (HUGEINT, UHUGEINT, UUID, a DECIMAL past 18 digits) as
    // the XOR of its halves': a permutation of the parts, or two equal halves,
    // gives one hash. The key reads such values as their text.
    Fixture f;
    const auto key = [&](const std::string &value) {
        return content_key(f.con, "SELECT " + value + " AS x").hash;
    };
    const auto differ = [&](const std::string &a, const std::string &b) {
        INFO(a << " against " << b);
        CHECK(key(a) != key(b));
    };
    differ("INTERVAL '3 months 2 days'", "INTERVAL '2 months 3 days'");
    const std::string swapped_a = "(2 * 18446744073709551616 + 1)";
    const std::string swapped_b = "(18446744073709551616 + 2)";
    differ(swapped_a + "::HUGEINT", swapped_b + "::HUGEINT");
    differ(swapped_a + "::UHUGEINT", swapped_b + "::UHUGEINT");
    differ(swapped_a + "::DECIMAL(38, 0)", swapped_b + "::DECIMAL(38, 0)");
    // Equal halves hash to 0 whatever they hold.
    differ("'80000000-0000-0001-0000-000000000001'::UUID",
           "'80000000-0000-0002-0000-000000000002'::UUID");
    // Inside a list, a struct, a map or an array, by the same rule.
    differ("[INTERVAL '3 months 2 days']", "[INTERVAL '2 months 3 days']");
    differ("{'a': " + swapped_a + "::HUGEINT}", "{'a': " + swapped_b + "::HUGEINT}");
    differ("MAP {1: " + swapped_a + "::UHUGEINT}", "MAP {1: " + swapped_b + "::UHUGEINT}");
    differ("[" + swapped_a + "::DECIMAL(38, 0)]::DECIMAL(38, 0)[1]",
           "[" + swapped_b + "::DECIMAL(38, 0)]::DECIMAL(38, 0)[1]");
    // A type of the user's own over one of them.
    f.con.Query("CREATE TYPE big AS HUGEINT");
    differ(swapped_a + "::big", swapped_b + "::big");
    // Equal values keep one key.
    CHECK(key("INTERVAL '3 months 2 days'") == key("INTERVAL '3 months 2 days'"));
    CHECK(key(swapped_a + "::HUGEINT") == key(swapped_a + "::HUGEINT"));
}

TEST_CASE("an empty or NULL nested value is different content", "[keys]") {
    // DuckDB hashes an empty list, a NULL list, an empty map and a NULL map
    // alike, and a struct of NULLs as a NULL struct; past the first column
    // an empty or NULL list adds nothing at all. The key reads every nested
    // column's text.
    Fixture f;
    const auto key = [&](const std::string &select) {
        return content_key(f.con, "SELECT " + select).hash;
    };
    const auto differ = [&](const std::string &a, const std::string &b) {
        INFO(a << " against " << b);
        CHECK(key(a) != key(b));
    };
    differ("[]::INTEGER[] AS x", "NULL::INTEGER[] AS x");
    differ("1 AS i, []::INTEGER[] AS x", "1 AS i, NULL::INTEGER[] AS x");
    differ("[[]]::INTEGER[][] AS x", "[NULL]::INTEGER[][] AS x");
    differ("MAP {}::MAP(INTEGER, INTEGER) AS x", "NULL::MAP(INTEGER, INTEGER) AS x");
    differ("{'a': NULL::INTEGER} AS x", "NULL::STRUCT(a INTEGER) AS x");
}

TEST_CASE("text changed only in letter case is different content under any collation", "[keys]") {
    // DuckDB's hash of a VARCHAR follows its collation: under NOCASE 'A' and
    // 'a' hash alike. The key reads the text's bytes.
    Fixture f;
    const auto key = [&](const std::string &select) {
        return content_key(f.con, "SELECT " + select).hash;
    };
    f.con.Query("SET default_collation = 'nocase'");
    CHECK(key("'A' AS s") != key("'a' AS s"));
    CHECK(key("['A'] AS s") != key("['a'] AS s"));
    CHECK(key("{'f': 'A'} AS s") != key("{'f': 'a'} AS s"));
    f.con.Query("SET default_collation = 'binary'");
    f.con.Query("CREATE TABLE named (s VARCHAR COLLATE NOCASE)");
    f.con.Query("INSERT INTO named VALUES ('A')");
    const auto before = key("* FROM named");
    f.con.Query("UPDATE named SET s = 'a'");
    CHECK(key("* FROM named") != before);
}

// Broken by: the hash fixed at 0 with the row count kept in `content_key`.
TEST_CASE("a write through the C++ appender gives a new content key", "[keys]") {
    Fixture f;
    f.con.Query("CREATE TABLE t (x INTEGER)");
    f.con.Query("INSERT INTO t VALUES (1), (2)");
    const auto before = content_key(f.con, "SELECT * FROM t");
    CHECK(before.hash == key_of_rows({1, 2}).hash);
    {
        duckdb::Appender appender(f.con, "t");
        appender.AppendRow(3);
        appender.Close();
    }
    const auto after = content_key(f.con, "SELECT * FROM t");
    CHECK(after.rows == 3);
    CHECK(after.hash != before.hash);
    const auto expected = key_of_rows({1, 2, 3});
    CHECK(after.hash == expected.hash);
    CHECK(after.schema == expected.schema);
}

// Broken by: the hash fixed at 0 with the row count kept in `content_key`.
TEST_CASE("a write through the C API's duckdb_query and appender gives a new content key",
          "[keys]") {
    Fixture f;
    f.con.Query("CREATE TABLE t (x INTEGER)");
    f.con.Query("INSERT INTO t VALUES (1), (2)");
    // A duckdb_connection is a Connection *, as the C API makes it.
    // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast)
    auto *handle = reinterpret_cast<duckdb_connection>(&f.con);
    const auto before = content_key(f.con, "SELECT * FROM t");

    {
        // duckdb_query fills the result even when it fails, so the guard owns it first.
        Result result;
        REQUIRE(duckdb_query(handle, "INSERT INTO t VALUES (3)", &result.value) == DuckDBSuccess);
    }
    const auto by_query = content_key(f.con, "SELECT * FROM t");
    CHECK(by_query.rows == 3);
    CHECK(by_query.hash != before.hash);
    CHECK(by_query.hash == key_of_rows({1, 2, 3}).hash);

    {
        Appender appender;
        REQUIRE(duckdb_appender_create(handle, nullptr, "t", &appender.value) == DuckDBSuccess);
        REQUIRE(duckdb_appender_begin_row(appender.value) == DuckDBSuccess);
        REQUIRE(duckdb_append_int32(appender.value, 4) == DuckDBSuccess);
        REQUIRE(duckdb_appender_end_row(appender.value) == DuckDBSuccess);
        REQUIRE(duckdb_appender_flush(appender.value) == DuckDBSuccess);
    }
    const auto by_appender = content_key(f.con, "SELECT * FROM t");
    CHECK(by_appender.rows == 4);
    CHECK(by_appender.hash != by_query.hash);
    CHECK(by_appender.hash == key_of_rows({1, 2, 3, 4}).hash);
}

// Broken by: the row count fixed at 0 in `content_key` (the hash fixed at 0
// is not caught here: every allowed key then has one hash, and only the
// rows tell them apart).
TEST_CASE("a write from a thread during a read gives the key of one content, never a third",
          "[keys]") {
    constexpr std::int32_t writes = 5;
    constexpr std::int32_t initial = 1000;
    Fixture f;
    f.con.Query("CREATE TABLE t AS SELECT range::INTEGER AS x FROM range(" +
                std::to_string(initial) + ")");
    std::vector<std::int32_t> rows(initial);
    std::iota(rows.begin(), rows.end(), 0);
    // The keys of the contents the table passes through, one per write.
    std::vector<sq::session::ContentKey> allowed{key_of_rows(rows)};
    for (std::int32_t i = 0; i < writes; ++i) {
        rows.push_back(initial + i);
        allowed.push_back(key_of_rows(rows));
    }

    std::atomic<bool> reading = false;
    std::atomic<bool> done = false;
    std::exception_ptr writer_failure;
    std::thread writer([&] {
        try {
            // Starts once the reader has begun, so a write overlaps a read.
            while (!reading) {
                std::this_thread::yield();
            }
            duckdb::Connection other(f.db);
            for (std::int32_t i = 0; i < writes; ++i) {
                other.Query("INSERT INTO t VALUES (" + std::to_string(initial + i) + ")");
            }
        } catch (...) {
            writer_failure = std::current_exception();
        }
        done = true;
    });
    std::vector<sq::session::ContentKey> seen;
    std::exception_ptr reader_failure;
    reading = true;
    try {
        while (!done) {
            seen.push_back(content_key(f.con, "SELECT * FROM t"));
        }
    } catch (...) {
        reader_failure = std::current_exception();
    }
    writer.join();
    if (writer_failure) {
        std::rethrow_exception(writer_failure);
    }
    if (reader_failure) {
        std::rethrow_exception(reader_failure);
    }
    seen.push_back(content_key(f.con, "SELECT * FROM t"));

    for (const auto &key : seen) {
        const bool one_of_them = std::ranges::any_of(
            allowed, [&](const auto &ok) { return ok.rows == key.rows && ok.hash == key.hash; });
        CHECK(one_of_them);
    }
    CHECK(seen.back().rows == initial + writes);
    CHECK(seen.back().hash == allowed.back().hash);
}

namespace {

/// One generated write to `t`: an insert, an update or a delete of a value,
/// each perhaps inside a transaction rolled back.
struct Write {
    int kind = 0; // 0 insert, 1 update, 2 delete
    std::int32_t value = 0;
    std::int32_t other = 0;
    bool rolled_back = false;
};

/// Apply a write to the model of `t`'s rows, in the order DuckDB keeps them:
/// an insert appends, an update changes rows in place, a delete removes.
void apply(std::vector<std::int32_t> &rows, const Write &write) {
    if (write.rolled_back) {
        return;
    }
    if (write.kind == 0) {
        rows.push_back(write.value);
    } else if (write.kind == 1) {
        std::ranges::replace(rows, write.value, write.other);
    } else {
        std::erase(rows, write.value);
    }
}

/// The statement of a write.
std::string statement(const Write &write) {
    const auto value = std::to_string(write.value);
    if (write.kind == 0) {
        return "INSERT INTO t VALUES (" + value + ")";
    }
    if (write.kind == 1) {
        return "UPDATE t SET x = " + std::to_string(write.other) + " WHERE x = " + value;
    }
    return "DELETE FROM t WHERE x = " + value;
}

/// Show a write as its statement in a falsifying case.
/// @param write The write.
/// @param os Where it is shown.
void showValue(const Write &write, std::ostream &os) {
    os << statement(write) << (write.rolled_back ? " (rolled back)" : "");
}

} // namespace

// Broken by: `content_key` hashing nothing (`SELECT count(*), 0`: the
// schema and the row count alone): an update keeping the row count then
// keeps the key.
TEST_CASE("generated writes and rollbacks give the key of the same rows built from scratch, "
          "and a new key exactly when the rows change",
          "[keys]") {
    rc::prop("the content key equals the key of a database holding the same rows", [] {
        const auto writes = *rc::gen::container<std::vector<Write>>(
            rc::gen::build<Write>(rc::gen::set(&Write::kind, rc::gen::inRange(0, 3)),
                                  rc::gen::set(&Write::value, rc::gen::inRange(0, 4)),
                                  rc::gen::set(&Write::other, rc::gen::inRange(0, 4)),
                                  rc::gen::set(&Write::rolled_back, rc::gen::arbitrary<bool>())));
        Fixture f;
        f.con.Query("CREATE TABLE t (x INTEGER)");
        std::vector<std::int32_t> rows;
        auto last = content_key(f.con, "SELECT * FROM t");
        for (const auto &write : writes) {
            const auto before = rows;
            if (write.rolled_back) {
                f.con.Query("BEGIN");
            }
            const auto result = f.con.Query(statement(write));
            RC_ASSERT(!result->HasError());
            if (write.rolled_back) {
                f.con.Query("ROLLBACK");
            }
            apply(rows, write);
            const auto key = content_key(f.con, "SELECT * FROM t");
            const auto expected = key_of_rows(rows);
            RC_ASSERT(key.rows == expected.rows);
            RC_ASSERT(key.schema == expected.schema);
            RC_ASSERT(key.hash == expected.hash);
            // Other rows, or the same in another order, are another key.
            RC_ASSERT((key.hash != last.hash || key.rows != last.rows) == (rows != before));
            last = key;
        }
    });
}

namespace {

using sq::session::byte_reads;
using sq::session::file_signs;
using sq::session::footer_reads;
using sq::session::set_after_bytes_hook;
using sq::session::SignBypass;

/// A moment `offset` after a file's modification time.
/// @param file The file.
/// @param offset How long after its modification time.
/// @return The moment, as `file_key` takes it.
std::chrono::sys_time<std::chrono::nanoseconds> after_written(const std::filesystem::path &file,
                                                              std::chrono::nanoseconds offset) {
    const auto facts = file_facts(file);
    return std::chrono::sys_time<std::chrono::nanoseconds>(
        std::chrono::nanoseconds(std::max(facts.mtime_ns, facts.ctime_ns)) + offset);
}

/// The lowercase hex SHA-256 of a file's bytes, as DuckDB's `sha256` gives it.
/// @param f The connection.
/// @param file The file.
/// @return The hash.
std::string sha256_of(Fixture &f, const std::filesystem::path &file) {
    const auto result =
        f.con.Query("SELECT sha256(content) FROM read_blob('" + file.string() + "')");
    REQUIRE_FALSE(result->HasError());
    const auto chunk = result->Fetch();
    REQUIRE(chunk);
    return chunk->GetValue(0, 0).ToString();
}

/// Clears the tests' hook on every path.
struct HookCleared {
    HookCleared() = default;
    HookCleared(const HookCleared &) = delete;
    HookCleared(HookCleared &&) = delete;
    HookCleared &operator=(const HookCleared &) = delete;
    HookCleared &operator=(HookCleared &&) = delete;
    ~HookCleared() { set_after_bytes_hook({}); }
};

} // namespace

// Broken by: `file_key` taking no file as fresh (the margin 0): the fresh
// read's key has no bytes; or recalling a fresh entry with no hash, so the
// read once no longer fresh hashes nothing.
TEST_CASE("a fresh file is hashed until it is not fresh, then known by its facts", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto file = folder.path / "d.csv";
    std::ofstream(file) << "x\n1\n";
    file_signs().forget_all();
    const auto fresh = after_written(file, std::chrono::seconds(1));
    const auto old = after_written(file, std::chrono::seconds(11));
    const auto hash = sha256_of(f, file);

    // Fresh: every read hashes its bytes, which its key holds.
    auto start = byte_reads();
    const auto first = file_key(f.con, file.string(), fresh);
    REQUIRE(first.size() == 1);
    CHECK(first.at(0).bytes == hash);
    CHECK(first.at(0).facts == file_facts(file));
    CHECK(file_key(f.con, file.string(), fresh).at(0).bytes == hash);
    CHECK(byte_reads() == start + 2);
    // A time in the future is fresh too.
    start = byte_reads();
    CHECK(
        file_key(f.con, file.string(), after_written(file, -std::chrono::seconds(5))).at(0).bytes ==
        hash);
    CHECK(byte_reads() == start + 1);

    // No longer fresh: hashed once more, then its key, bytes and all, from
    // the memory with no read.
    start = byte_reads();
    CHECK(file_key(f.con, file.string(), old).at(0).bytes == hash);
    CHECK(byte_reads() == start + 1);
    CHECK(file_key(f.con, file.string(), old).at(0).bytes == hash);
    CHECK(file_key(f.con, file.string(), old).at(0).bytes == hash);
    CHECK(byte_reads() == start + 1);

    // The oracle and a new process know it by its facts alone.
    {
        const SignBypass bypass;
        CHECK_FALSE(file_key(f.con, file.string(), old).at(0).bytes.has_value());
    }
    file_signs().forget_all();
    CHECK_FALSE(file_key(f.con, file.string(), old).at(0).bytes.has_value());
    CHECK(byte_reads() == start + 1);
}

// Broken by: the memory recalling an entry remembered fresh when its facts
// come back no longer fresh, without hashing again: a write in the same tick
// after the fresh read keeps the old bytes' hash.
TEST_CASE("a file rewritten in its tick after a fresh read is hashed again once not fresh",
          "[keys]") {
    Fixture f;
    const Folder folder;
    const auto file = folder.path / "d.csv";
    std::ofstream(file) << "x\n1\n";
    file_signs().forget_all();
    const auto first = file_key(f.con, file.string(), after_written(file, std::chrono::seconds(1)));
    REQUIRE(first.at(0).bytes.has_value());
    // A coarse clock (Windows') ties a rewrite's every fact with the first
    // write's; here the memory is given the first bytes under the facts of
    // the rewrite, as such a tie would leave it.
    std::ofstream(file) << "x\n2\n";
    const auto now = file_facts(file);
    file_signs().forget_all();
    file_signs().remember(
        "file:" + now.path, now,
        sq::session::FileMemo{.bytes = first.at(0).bytes.value_or(std::string{}), .fresh = true});
    const auto start = byte_reads();
    const auto later =
        file_key(f.con, file.string(), after_written(file, std::chrono::seconds(11)));
    CHECK(later.at(0).bytes == sha256_of(f, file));
    CHECK(later.at(0).bytes != first.at(0).bytes);
    CHECK(byte_reads() == start + 1);
    // The new bytes, confirmed with the file no longer fresh, are known from
    // then on with no read.
    CHECK(
        file_key(f.con, file.string(), after_written(file, std::chrono::seconds(12))).at(0).bytes ==
        sha256_of(f, file));
    CHECK(byte_reads() == start + 1);
}

// Broken by: `file_key` remembering a fresh file without reading its facts
// again after the hash (or ignoring that they differ).
TEST_CASE("a file changed during its read is not remembered", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto file = folder.path / "d.csv";
    std::ofstream(file) << "x\n1\n";
    file_signs().forget_all();
    const auto fresh = after_written(file, std::chrono::seconds(1));
    const HookCleared cleared;
    set_after_bytes_hook([&file] { std::ofstream(file) << "x\n1\n2\n"; });
    const auto key = file_key(f.con, file.string(), fresh);
    REQUIRE(key.size() == 1);
    CHECK(key.at(0).bytes.has_value());
    CHECK(file_signs().size() == 0);
    // Unchanged during its read, it is remembered.
    set_after_bytes_hook({});
    static_cast<void>(file_key(f.con, file.string(), after_written(file, std::chrono::seconds(1))));
    CHECK(file_signs().size() == 1);
    file_signs().forget_all();
}

// Broken by: `file_key` hashing every match's bytes (every file taken as
// fresh), or reading each match's data (`full_reads`).
TEST_CASE("a glob of 10,000 files none fresh reads no byte", "[keys]") {
    Fixture f;
    const Folder folder;
    constexpr int kFiles = 10'000;
    const auto past = std::filesystem::file_time_type::clock::now() - std::chrono::hours(1);
    for (int i = 0; i < kFiles; ++i) {
        const auto file = folder.path / std::format("f{:05}.csv", i);
        std::ofstream(file) << "x\n" << i << "\n";
        std::filesystem::last_write_time(file, past);
    }
    // The change time moved with the write: the margin is taken from a moment
    // past it.
    const auto now = after_written(folder.path / "f09999.csv", std::chrono::seconds(11));
    const auto bytes = byte_reads();
    const auto full = full_reads();
    const auto keys = file_key(f.con, (folder.path / "*.csv").string(), now);
    CHECK(keys.size() == kFiles);
    CHECK(std::ranges::none_of(keys, [](const auto &key) { return key.bytes.has_value(); }));
    CHECK(byte_reads() == bytes);
    CHECK(full_reads() == full);
    file_signs().forget_all();
}

// Broken by: `hash_bytes` letting its error out of `file_key` (catching
// nothing), so an unreadable fresh file fails the read instead of keying
// the whole input by its content.
TEST_CASE("a fresh file whose bytes cannot be read keys the whole input by its content", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto file = folder.path / "d.csv";
    std::ofstream(file) << "x\n1\n";
    std::filesystem::permissions(file, std::filesystem::perms::none);
    const bool readable = std::ifstream(file).is_open(); // root reads anything
    const auto start = byte_reads();
    const auto keys = file_key(f.con, file.string(), after_written(file, std::chrono::seconds(1)));
    std::filesystem::permissions(file, std::filesystem::perms::owner_all);
    if (!readable) {
        CHECK(keys.empty());
        CHECK(byte_reads() == start);
    }
}

namespace {

/// Write a Parquet file of 1000 rows and a few NULLs through DuckDB.
/// @param f The connection.
/// @param file Where.
/// @param offset Added to every value, so two files differ in statistics.
void write_parquet(Fixture &f, const std::filesystem::path &file, int offset) {
    const auto result = f.con.Query(
        std::format("COPY (SELECT range + {} AS a, CASE WHEN range % 10 = 0 THEN NULL ELSE "
                    "'t' || range END AS b FROM range(1000)) TO '{}' (FORMAT parquet)",
                    offset, file.string()));
    REQUIRE(!result->HasError());
}

} // namespace

/// The footer of a file of `write_parquet`'s rows with `offset`, written in a
/// folder of its own.
/// @param f The connection.
/// @param offset As `write_parquet` takes it.
/// @return The footer its key holds.
sq::session::Footer footer_of_rows(Fixture &f, int offset) {
    const Folder folder;
    const auto file = folder.path / "reference.parquet";
    write_parquet(f, file, offset);
    const auto keys = file_key(f.con, file.string());
    REQUIRE(keys.size() == 1);
    REQUIRE(keys.at(0).footer.has_value());
    return keys.at(0).footer.value_or(sq::session::Footer{});
}

// Broken by: `file_key` giving no footer, or reading it for a file that is
// not Parquet.
TEST_CASE("a Parquet file's key holds its row count and its footer's digest", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto file = folder.path / "d.parquet";
    write_parquet(f, file, 0);
    const auto keys = file_key(f.con, file.string());
    REQUIRE(keys.size() == 1);
    REQUIRE(keys.at(0).footer.has_value());
    const auto footer = keys.at(0).footer.value_or(sq::session::Footer{});
    constexpr std::size_t kHexDigest = 64;
    CHECK(footer.rows == 1000);
    CHECK(footer.digest.size() == kHexDigest);
    CHECK(footer.digest.find_first_not_of("0123456789abcdef") == std::string::npos);
    // The same rows written elsewhere have the same footer.
    CHECK(footer == footer_of_rows(f, 0));

    const auto csv = folder.path / "d.csv";
    std::ofstream(csv) << "x\n1\n";
    CHECK_FALSE(file_key(f.con, csv.string()).at(0).footer.has_value());
}

// Broken by: the footer read taking its file's name as a glob: `a[1].parquet`
// then matches `a1.parquet` and not itself.
TEST_CASE("a Parquet file whose name holds glob characters is read as itself", "[keys]") {
    Fixture f;
    const Folder folder;
    constexpr int kOther = 5000;
#ifdef _WIN32
    const std::string name = "a[1].parquet"; // Windows forbids * and ? in a name
#else
    const std::string name = "a[1]*?.parquet";
    write_parquet(f, folder.path / "a1xy.parquet", kOther);
#endif
    write_parquet(f, folder.path / "a1.parquet", kOther);
    write_parquet(f, folder.path / name, 0);
    // The user's glob finds the file (`[[]` is a literal bracket); its footer
    // must then be read from that file, not from what its name would match.
    const auto keys = file_key(f.con, (folder.path / "a[[]1]*").string());
    REQUIRE(keys.size() == 1);
    const auto footer = keys.at(0).footer.value_or(sq::session::Footer{});
    CHECK(footer == footer_of_rows(f, 0));
    CHECK(footer != footer_of_rows(f, kOther));
}

// Broken by: a footer read on a recall, so a glob of many files costs a
// query a file on every read with nothing changed.
TEST_CASE("a recalled Parquet key reads no footer", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto file = folder.path / "d.parquet";
    write_parquet(f, file, 0);
    file_signs().forget_all();
    auto start = footer_reads();
    const auto first = file_key(f.con, file.string(), after_written(file, std::chrono::seconds(1)));
    CHECK(footer_reads() == start + 1);
    // No longer fresh: confirmed once more, and remembered so.
    const auto old = after_written(file, std::chrono::seconds(11));
    const auto second = file_key(f.con, file.string(), old);
    CHECK(footer_reads() == start + 2);
    start = footer_reads();
    const auto bytes = byte_reads();
    const auto third = file_key(f.con, file.string(), old);
    CHECK(footer_reads() == start);
    CHECK(byte_reads() == bytes);
    CHECK(third.at(0).footer == first.at(0).footer);
    CHECK(third.at(0).footer == second.at(0).footer);
    CHECK(third.at(0).footer.has_value());
}

// Broken by: a file never learned fresh not being remembered, so an old
// Parquet file reads its footer on every read.
TEST_CASE("an old Parquet file's footer is read once, then recalled", "[keys]") {
    Fixture f;
    const Folder folder;
    constexpr int kFiles = 5;
    for (int i = 0; i < kFiles; ++i) {
        write_parquet(f, folder.path / std::format("p{}.parquet", i), i);
    }
    file_signs().forget_all();
    const auto old = after_written(folder.path / "p4.parquet", std::chrono::seconds(11));
    const auto pattern = (folder.path / "*.parquet").string();
    const auto footers = footer_reads();
    const auto bytes = byte_reads();
    const auto first = file_key(f.con, pattern, old);
    CHECK(footer_reads() == footers + kFiles);
    const auto second = file_key(f.con, pattern, old);
    CHECK(footer_reads() == footers + kFiles); // recalled: no footer read
    CHECK(byte_reads() == bytes);
    REQUIRE(second.size() == kFiles);
    for (std::size_t i = 0; i < second.size(); ++i) {
        CHECK(second.at(i).footer.has_value());
        CHECK(second.at(i).footer == first.at(i).footer);
        CHECK(second.at(i).facts == first.at(i).facts);
        CHECK_FALSE(second.at(i).bytes.has_value());
    }
    // The oracle, which remembers nothing, gives the same key.
    const SignBypass bypass;
    const auto oracle = file_key(f.con, pattern, old);
    for (std::size_t i = 0; i < oracle.size(); ++i) {
        CHECK(oracle.at(i).footer == second.at(i).footer);
    }
}

// Broken by: the footer read reaching beyond the file's end (the data pages).
TEST_CASE("a Parquet footer is one read at the file's end", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto file = folder.path / "d.parquet";
    write_parquet(f, file, 0);
    REQUIRE(!f.con.Query("CALL enable_logging('FileSystem')")->HasError());
    static_cast<void>(file_key(f.con, file.string()));
    const auto logged = f.con.Query(
        "SELECT count(*), max(CAST(regexp_extract(message, '\"bytes\":\"(\\d+)\"', 1) AS "
        "BIGINT)), max(CAST(regexp_extract(message, '\"pos\":\"(\\d+)\"', 1) AS BIGINT)) "
        "FROM duckdb_logs WHERE type = 'FileSystem' AND message LIKE '%\"op\":\"READ\"%'");
    REQUIRE(!logged->HasError());
    const auto chunk = logged->Fetch();
    REQUIRE(chunk);
    const auto size = static_cast<std::int64_t>(std::filesystem::file_size(file));
    const auto reads = chunk->GetValue(0, 0).GetValue<std::int64_t>();
    const auto bytes = chunk->GetValue(1, 0).GetValue<std::int64_t>();
    const auto pos = chunk->GetValue(2, 0).GetValue<std::int64_t>();
    CHECK(reads == 1);
    CHECK(bytes <= 262144);
    CHECK(pos + bytes == size); // it ends at the file's end
}

// Broken by: the footer read taking the data pages: a file whose data pages
// are destroyed and footer intact would then fail to key.
TEST_CASE("a Parquet file's footer is read without its data pages", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto file = folder.path / "d.parquet";
    write_parquet(f, file, 0);
    const auto before = file_key(f.con, file.string()).at(0);
    const auto size = std::filesystem::file_size(file);
    constexpr std::streamoff kPastMagic = 8;
    constexpr std::size_t kDamaged = 64;
    {
        // Destroy the first bytes, the data pages, past the 4-byte magic.
        std::fstream out(file, std::ios::in | std::ios::out | std::ios::binary);
        out.seekp(kPastMagic);
        out << std::string(kDamaged, '\x7f');
    }
    REQUIRE(std::filesystem::file_size(file) == size);
    const auto fulls = full_reads();
    const auto bytes = byte_reads();
    const auto after = file_key(f.con, file.string());
    REQUIRE(after.size() == 1);
    CHECK(after.at(0).footer == before.footer);
    CHECK(full_reads() == fulls);
    CHECK(byte_reads() == bytes + 1); // fresh: its bytes, never its footer, are the read
}

// Broken by: two Parquet files of one size and times keyed alike whatever
// their statistics.
TEST_CASE("Parquet files of other statistics have other footers", "[keys]") {
    constexpr int kOtherRange = 5000;
    Fixture f;
    const Folder folder;
    write_parquet(f, folder.path / "a.parquet", 0);
    write_parquet(f, folder.path / "b.parquet", kOtherRange);
    const auto a = file_key(f.con, (folder.path / "a.parquet").string()).at(0);
    const auto b = file_key(f.con, (folder.path / "b.parquet").string()).at(0);
    CHECK(a.footer != b.footer);
}

// Broken by: a file named `.parquet` that is not Parquet failing the read, or
// being keyed by its facts alone.
TEST_CASE("a .parquet file whose footer cannot be read keys the whole input by its content",
          "[keys]") {
    Fixture f;
    const Folder folder;
    const auto file = folder.path / "d.parquet";
    std::ofstream(file) << "not parquet at all\n";
    CHECK(file_key(f.con, file.string()).empty());
}

// Broken by: the key holding the footer's whole text, which grows with the
// row groups and columns (2.5 MB for one large file).
TEST_CASE("a Parquet file's key holds its footer's digest, small whatever its columns", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto file = folder.path / "wide.parquet";
    constexpr int kColumns = 200;
    constexpr std::size_t kHexDigest = 64;
    std::string columns;
    for (int i = 0; i < kColumns; ++i) {
        columns += std::format("{}'text' || range AS c{}", i == 0 ? "" : ", ", i);
    }
    REQUIRE_FALSE(
        f.con
            .Query(std::format("COPY (SELECT {} FROM range(100)) TO '{}' (FORMAT parquet)", columns,
                               file.string()))
            ->HasError());
    const auto keys = file_key(f.con, file.string());
    REQUIRE(keys.size() == 1);
    REQUIRE(keys.at(0).footer.has_value());
    CHECK(keys.at(0).footer.value_or(sq::session::Footer{}).rows == 100);
    CHECK(keys.at(0).footer.value_or(sq::session::Footer{}).digest.size() == kHexDigest);
}

namespace {

/// Write a Parquet file of the rows 0 to 998 and then `last`.
/// @param f The connection.
/// @param file Where.
/// @param last The last row's value.
void write_with_last(Fixture &f, const std::filesystem::path &file, int last) {
    const auto result = f.con.Query(
        std::format("COPY (SELECT CASE WHEN range = 999 THEN {} ELSE range END AS x FROM "
                    "range(1000)) TO '{}' (FORMAT parquet)",
                    last, file.string()));
    REQUIRE(!result->HasError());
}

} // namespace

// Broken by: a digest that leaves out a statistic: two files whose footers
// differ in one maximum alone would key alike.
TEST_CASE("a Parquet footer differing in one statistic has another digest", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto a = folder.path / "a.parquet";
    const auto b = folder.path / "b.parquet";
    // The same rows but the last, 999 or 1000: only the maximum differs.
    constexpr int kLast = 999;
    constexpr int kOtherLast = 1000;
    write_with_last(f, a, kLast);
    write_with_last(f, b, kOtherLast);
    const auto fa = file_key(f.con, a.string()).at(0).footer;
    const auto fb = file_key(f.con, b.string()).at(0).footer;
    REQUIRE(fa.has_value());
    REQUIRE(fb.has_value());
    CHECK(fa.value_or(sq::session::Footer{}).rows == fb.value_or(sq::session::Footer{}).rows);
    CHECK(fa != fb);
}

// Broken by: a glob of more old files than the memory holds remembering
// them: each read then thrashes the memory, forgetting every other file's
// entry, and pays every footer again anyway.
TEST_CASE("a glob past the memory's bound remembers none of its old files", "[keys]") {
    Fixture f;
    const Folder folder;
    const Folder elsewhere;
    constexpr std::size_t kMatches = sq::session::FileMemory::kBound + 1;
    const auto kept = elsewhere.path / "kept.parquet";
    write_parquet(f, kept, 0);
    const auto model = folder.path / "f00000.parquet";
    write_parquet(f, model, 0);
    for (std::size_t i = 1; i < kMatches; ++i) {
        std::filesystem::copy_file(model, folder.path / std::format("f{:05}.parquet", i));
    }
    const auto now = after_written(folder.path / std::format("f{:05}.parquet", kMatches - 1),
                                   std::chrono::seconds(11));
    const auto pattern = (folder.path / "*.parquet").string();
    file_signs().forget_all();
    // Another old file, remembered: recalled with no footer read.
    static_cast<void>(file_key(f.con, kept.string(), now));
    auto start = footer_reads();
    static_cast<void>(file_key(f.con, kept.string(), now));
    CHECK(footer_reads() == start);

    start = footer_reads();
    const auto first = file_key(f.con, pattern, now);
    CHECK(footer_reads() == start + kMatches);
    const auto second = file_key(f.con, pattern, now);
    CHECK(footer_reads() == start + 2 * kMatches);
    CHECK(file_signs().size() == 1); // the other file's entry alone
    REQUIRE(second.size() == kMatches);
    {
        const SignBypass bypass;
        const auto oracle = file_key(f.con, pattern, now);
        REQUIRE(oracle.size() == kMatches);
        for (std::size_t i = 0; i < kMatches; ++i) {
            CHECK(second.at(i).facts == oracle.at(i).facts);
            CHECK(second.at(i).bytes == oracle.at(i).bytes);
            CHECK(second.at(i).footer == oracle.at(i).footer);
        }
    }
    // The other file's entry survived both reads.
    start = footer_reads();
    static_cast<void>(file_key(f.con, kept.string(), now));
    CHECK(footer_reads() == start);
    file_signs().forget_all();
}

// Broken by: a match gone between the glob and its facts being skipped (the
// rest then keyed by facts though DuckDB reads another set of files), or its
// error leaving `file_key` (a failed read, or a crash).
TEST_CASE("a match gone after the glob keys the rest of the glob by its content", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto a = folder.path / "a.csv";
    const auto b = folder.path / "b.csv";
    std::ofstream(a) << "x\n1\n";
    std::ofstream(b) << "x\n2\n";
    file_signs().forget_all();
    const HookCleared cleared;
    // Run after the first match's bytes are hashed (both are fresh), so the
    // second is gone between the glob and its facts.
    set_after_bytes_hook([&b] { std::filesystem::remove(b); });
    const auto named = key_named(f.con, Named::file, (folder.path / "*.csv").string(), true, false);
    set_after_bytes_hook({});
    CHECK(named.files.empty());
    REQUIRE(named.content.has_value());
    const auto alone = content_key(f.con, "SELECT * FROM '" + a.string() + "'");
    CHECK(named.content.value_or(alone).rows == 1);
    CHECK(named.content.value_or(alone).hash == alone.hash);
    file_signs().forget_all();
}

// Broken by: the vanished matches' error reaching the user as anything but
// DuckDB's own refusal to read what no longer exists.
TEST_CASE("a glob whose every match is gone after the glob is refused, never a crash", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto a = folder.path / "a.csv";
    const auto b = folder.path / "b.csv";
    std::ofstream(a) << "x\n1\n";
    std::ofstream(b) << "x\n2\n";
    file_signs().forget_all();
    const HookCleared cleared;
    set_after_bytes_hook([&a, &b] {
        std::filesystem::remove(a);
        std::filesystem::remove(b);
    });
    CHECK_THROWS_AS(key_named(f.con, Named::file, (folder.path / "*.csv").string(), true, false),
                    UserError);
    set_after_bytes_hook({});
    file_signs().forget_all();
}

// Broken by: `file_stat` remembering every file whatever its caller says,
// so a query over more files than the memory holds pushes every entry out,
// its own included, on every read (part 4's rule for a glob).
TEST_CASE("a file of a list over the memory's bound is not remembered", "[keys]") {
    Fixture f;
    const Folder folder;
    const auto file = folder.path / "d.csv";
    std::ofstream(file) << "x\n1\n";
    const auto old = after_written(file, std::chrono::seconds(11));
    file_signs().forget_all();
    const auto unremembered = sq::session::file_stat(f.con, file, false, old);
    REQUIRE(unremembered.has_value());
    CHECK(file_signs().size() == 0);
    const auto remembered = sq::session::file_stat(f.con, file, true, old);
    REQUIRE(remembered.has_value());
    CHECK(file_signs().size() == 1);
    // Too fresh: nothing, whatever the caller says.
    CHECK_FALSE(
        sq::session::file_stat(f.con, file, true, after_written(file, std::chrono::seconds(1))));
}
