/// @file
/// The sign of a table: a DuckDB table nobody wrote to since its last key is
/// keyed with no read of its data; anything else is hashed, and a key read in
/// doubt is never remembered. Every key is compared with a fresh full read.
#include "session/session.hpp"
#include "session/signs.hpp"
#include "session/sources.hpp"
#include "session/writes.hpp"

#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <functional>
// std::default_delete, the deleter of a query result: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

namespace {

using sq::session::content_key;
using sq::session::ContentKey;
using sq::session::full_reads;
using sq::session::install_write_count;
using sq::session::key_named;
using sq::session::Named;
using sq::session::remote_database_path;
using sq::session::resolve;
using sq::session::set_before_hash_hook;
using sq::session::settings_unchanged;
using sq::session::sign_of;

/// A folder of its own, removed with it.
struct Folder {
    std::filesystem::path path;
    Folder() {
        static std::atomic<int> counter = 0;
        path = std::filesystem::temp_directory_path() /
               ("sqlearn_sources_" +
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

/// Run a statement that must succeed.
void run(duckdb::Connection &con, const std::string &sql) {
    auto result = con.Query(sql);
    INFO(sql);
    REQUIRE(!result->HasError());
}

/// An in-memory DuckDB with the write count installed, and its connection.
struct Counted {
    duckdb::DuckDB db{nullptr};
    duckdb::Connection con{db};
    Counted() { install_write_count(*db.instance); }
};

/// Whether two content keys are one.
bool same(const ContentKey &a, const ContentKey &b) {
    return a.rows == b.rows && a.hash == b.hash && a.schema == b.schema;
}

/// One read of a table by name, measured.
struct Read {
    ContentKey key;
    /// The full reads the read made: 1 hashed, 0 recalled.
    std::uint64_t reads = 0;
};

/// Read a table by name as `read` does, and check its key against a fresh
/// full read of the same query: never stale, whatever the memory held.
/// @param con The connection.
/// @param name The table's name.
/// @return Its key and the full reads it took.
Read read(duckdb::Connection &con, const std::string &name) {
    const auto before = full_reads();
    const auto named = key_named(con, Named::table, name, false, false);
    const auto reads = full_reads() - before;
    REQUIRE(named.content.has_value());
    const ContentKey key = named.content.value_or(ContentKey{-1, 0, {}});
    INFO(name);
    CHECK(same(key, content_key(con, named.from)));
    return {.key = key, .reads = reads};
}

/// The sum of `t`'s `x` on a connection, which also starts its snapshot.
std::string sum_of_t(duckdb::Connection &con) {
    return con.Query("SELECT sum(x) FROM t")->Fetch()->GetValue(0, 0).ToString();
}

} // namespace

TEST_CASE("a table nobody wrote to is keyed with no read", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT range AS x FROM range(10)");
    const auto first = read(x.con, "t");
    CHECK(first.reads == 1);
    const auto second = read(x.con, "t");
    CHECK(second.reads == 0);
    CHECK(same(second.key, first.key));
}

TEST_CASE("a write to another table of its database hashes it once, with the same key",
          "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT range AS x FROM range(10)");
    run(x.con, "CREATE TABLE u (x INTEGER)");
    const auto first = read(x.con, "t");
    run(x.con, "INSERT INTO u VALUES (1)");
    const auto after = read(x.con, "t");
    CHECK(after.reads == 1);
    CHECK(same(after.key, first.key));
    CHECK(read(x.con, "t").reads == 0);
}

TEST_CASE("a write to the table itself hashes it, with the new key", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT range AS x FROM range(10)");
    const auto first = read(x.con, "t");
    run(x.con, "UPDATE t SET x = 99 WHERE x = 3");
    const auto after = read(x.con, "t");
    CHECK(after.reads == 1);
    CHECK_FALSE(same(after.key, first.key));
    CHECK(read(x.con, "t").reads == 0);
}

TEST_CASE("a read inside an open transaction is hashed and nothing is remembered", "[sources]") {
    Counted x;
    duckdb::Connection other(x.db);
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    CHECK(read(x.con, "t").reads == 1);

    SECTION("another connection's commit the snapshot does not see") {
        // The trial's T6: the count read through the old snapshot is the new
        // one, the data the old one; kept under that count, the key would be
        // stale once the transaction ends.
        run(x.con, "BEGIN");
        CHECK(sum_of_t(x.con) == "1");
        run(other, "INSERT INTO t VALUES (100)");
        const auto inside = read(x.con, "t");
        CHECK(inside.reads == 1);
        CHECK(read(x.con, "t").reads == 1);
        run(x.con, "COMMIT");
        CHECK(sum_of_t(x.con) == "101");
        const auto after = read(x.con, "t");
        CHECK(after.reads == 1);
        CHECK_FALSE(same(after.key, inside.key));
        CHECK(read(x.con, "t").reads == 0);
    }
    SECTION("its own write, rolled back") {
        // A write not yet committed moves no count; kept under the count, its
        // key would outlive the rollback.
        run(x.con, "BEGIN");
        run(x.con, "INSERT INTO t VALUES (7)");
        const auto inside = read(x.con, "t");
        CHECK(inside.reads == 1);
        run(x.con, "ROLLBACK");
        const auto after = read(x.con, "t");
        CHECK(after.reads == 0); // the key remembered before the transaction
        CHECK_FALSE(same(after.key, inside.key));
    }
}

TEST_CASE("a temporary table over a real one is another entry", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    const auto real = read(x.con, "t");
    run(x.con, "CREATE TEMP TABLE t AS SELECT 8 AS x");
    const auto shadow = read(x.con, "t");
    CHECK(shadow.reads == 1);
    CHECK_FALSE(same(shadow.key, real.key));
    CHECK(read(x.con, "t").reads == 0);
    run(x.con, "DROP TABLE temp.main.t");
    const auto again = read(x.con, "t");
    CHECK(again.reads == 0); // nobody wrote to the real one
    CHECK(same(again.key, real.key));
}

TEST_CASE("USE resolves to another entry", "[sources]") {
    Counted x;
    run(x.con, "CREATE SCHEMA s1");
    run(x.con, "CREATE SCHEMA s2");
    run(x.con, "CREATE TABLE s1.t AS SELECT 1 AS x");
    run(x.con, "CREATE TABLE s2.t AS SELECT 2 AS x");
    run(x.con, "USE s1");
    const auto one = read(x.con, "t");
    run(x.con, "USE s2");
    const auto two = read(x.con, "t");
    CHECK(two.reads == 1);
    CHECK_FALSE(same(two.key, one.key));
    run(x.con, "USE s1");
    const auto back = read(x.con, "t");
    CHECK(back.reads == 0);
    CHECK(same(back.key, one.key));
}

TEST_CASE("a file detached and another attached under its name is hashed", "[sources]") {
    Folder folder;
    const auto one = (folder.path / "one.duckdb").string();
    const auto two = (folder.path / "two.duckdb").string();
    for (const auto &[path, value] : {std::pair{one, 1}, std::pair{two, 2}}) {
        duckdb::DuckDB db(path);
        duckdb::Connection con(db);
        run(con, "CREATE TABLE t AS SELECT " + std::to_string(value) + " AS x");
    }
    Counted x;
    run(x.con, "ATTACH '" + one + "' AS f");
    const auto first = read(x.con, "f.t");
    CHECK(first.reads == 1);
    CHECK(read(x.con, "f.t").reads == 0);
    run(x.con, "DETACH f");
    run(x.con, "ATTACH '" + two + "' AS f");
    const auto other = read(x.con, "f.t");
    CHECK(other.reads == 1);
    CHECK_FALSE(same(other.key, first.key));
    run(x.con, "DETACH f");
    run(x.con, "ATTACH '" + one + "' AS f");
    const auto back = read(x.con, "f.t");
    CHECK(back.reads == 1); // attached again: another database
    CHECK(same(back.key, first.key));
}

TEST_CASE("a view is hashed at every read", "[sources]") {
    // Until views are trusted by their sources: a view renaming or reordering
    // its table's columns must never share the table's entry.
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x, 2 AS y");
    run(x.con, "CREATE VIEW v AS SELECT * FROM t");
    run(x.con, "CREATE VIEW swapped(x, y) AS SELECT y, x FROM t");
    CHECK(read(x.con, "t").reads == 1);
    CHECK(read(x.con, "v").reads == 1);
    CHECK(read(x.con, "v").reads == 1);
    const auto table = read(x.con, "t");
    CHECK(table.reads == 0);
    const auto view = read(x.con, "swapped");
    CHECK(view.reads == 1);
    CHECK_FALSE(same(view.key, table.key));
}

TEST_CASE("without the write count every read hashes", "[sources]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    run(con, "CREATE TABLE t AS SELECT 1 AS x");
    CHECK(read(con, "t").reads == 1);
    CHECK(read(con, "t").reads == 1);
}

TEST_CASE("a query reading a table resolves to it, with no doubt", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    const auto resolved = resolve(*x.con.context, "SELECT * FROM t");
    CHECK(resolved.doubts.empty());
    REQUIRE(resolved.tables.size() == 1);
    CHECK(resolved.tables.front().schema == "main");
    CHECK(resolved.tables.front().table == "t");
    REQUIRE(resolved.read_databases.size() == 1);
    CHECK(resolved.read_databases.front() == resolved.tables.front().db);
    const auto sign = sign_of(*x.con.context, resolved);
    REQUIRE(sign.has_value());
    const auto parts = sign.value_or(sq::session::Sign{}).parts;
    // One database, and every setting of the connection.
    CHECK(std::ranges::count_if(parts, [](const auto &p) { return p.starts_with("db:"); }) == 1);
    CHECK(std::ranges::any_of(parts,
                              [](const auto &p) { return p.starts_with("setting:TimeZone="); }));
}

TEST_CASE("anything but a table under a projection of its columns is a doubt, by name",
          "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    run(x.con, "CREATE VIEW v AS SELECT * FROM t");
    for (const std::string sql :
         {"SELECT * FROM t WHERE x > 0", "SELECT x + 1 FROM t", "SELECT * FROM range(3)",
          "SELECT * FROM v", "SELECT * FROM (SELECT * FROM t)", "SELECT random() AS r",
          "SELECT * FROM no_such_table"}) {
        INFO(sql);
        const auto resolved = resolve(*x.con.context, sql);
        CHECK_FALSE(resolved.doubts.empty());
        CHECK_FALSE(sign_of(*x.con.context, resolved).has_value());
    }
}

TEST_CASE("a read in an open transaction has no sign", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    run(x.con, "BEGIN");
    const auto resolved = resolve(*x.con.context, "SELECT * FROM t");
    CHECK(resolved.doubts.empty());
    CHECK_FALSE(sign_of(*x.con.context, resolved).has_value());
    run(x.con, "ROLLBACK");
}

TEST_CASE("a setting the key reads is in a table's sign", "[sources]") {
    // A struct's timestamp is hashed through its text, which follows the
    // time zone: the same rows, another key.
    Counted x;
    run(x.con, "SET TimeZone = 'UTC'");
    run(x.con, "CREATE TABLE t AS SELECT {'a': TIMESTAMPTZ '2024-01-01 00:00:00+00'} AS s");
    const auto utc = read(x.con, "t");
    CHECK(read(x.con, "t").reads == 0);
    run(x.con, "SET TimeZone = 'Asia/Tokyo'");
    const auto tokyo = read(x.con, "t");
    CHECK(tokyo.reads == 1);
    CHECK_FALSE(same(tokyo.key, utc.key));
    CHECK(read(x.con, "t").reads == 0);
}

TEST_CASE("an unrelated setting hashes a table once, with the same key", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT range AS x FROM range(10)");
    const auto first = read(x.con, "t");
    run(x.con, "SET enable_progress_bar = true");
    const auto after = read(x.con, "t");
    CHECK(after.reads == 1);
    CHECK(same(after.key, first.key));
    CHECK(read(x.con, "t").reads == 0);
}

TEST_CASE("a write to a temporary table after its key is remembered hashes it", "[sources]") {
    Counted x;
    run(x.con, "CREATE TEMP TABLE t AS SELECT 1 AS x");
    const auto first = read(x.con, "t");
    CHECK(read(x.con, "t").reads == 0);
    run(x.con, "INSERT INTO t VALUES (2)");
    const auto after = read(x.con, "t");
    CHECK(after.reads == 1);
    CHECK_FALSE(same(after.key, first.key));
    CHECK(read(x.con, "t").reads == 0);
}

TEST_CASE("a database file at a remote path is told from a local one", "[sources]") {
    for (const std::string path :
         {"s3://bucket/f.duckdb", "https://host/f.duckdb", "http://host/f.duckdb",
          "hf://datasets/x/f.duckdb", "gs://b/f.duckdb", "az://c/f.duckdb", "md://x", "S3://B/F"}) {
        INFO(path);
        CHECK(remote_database_path(path));
    }
    for (const std::string path :
         {"", ":memory:", "/tmp/f.duckdb", "f.duckdb", "./dir/f.duckdb", "C://data/f.duckdb",
          "C:\\data\\f.duckdb", "file:///tmp/f.duckdb"}) {
        INFO(path);
        CHECK_FALSE(remote_database_path(path));
    }
}

TEST_CASE("a setting changed during a read and changed back is never recalled stale", "[sources]") {
    // The sign's settings are read before the hash; another connection
    // changes a global setting between the sign and the hash, then puts it
    // back. The key hashed under the other value must not be filed under the
    // sign holding the first.
    Counted x;
    duckdb::Connection other(x.db);
    run(x.con, "SET GLOBAL TimeZone = 'UTC'");
    run(x.con, "CREATE TABLE t AS SELECT {'a': TIMESTAMPTZ '2024-01-01 00:00:00+00'} AS s");
    set_before_hash_hook([&] { run(other, "SET GLOBAL TimeZone = 'Asia/Tokyo'"); });
    const auto during = read(x.con, "t");
    set_before_hash_hook({});
    CHECK(during.reads == 1);
    run(other, "SET GLOBAL TimeZone = 'UTC'");
    const auto back = read(x.con, "t");
    CHECK(back.reads == 1);
    CHECK(read(x.con, "t").reads == 0);
}

TEST_CASE("settings read twice tell a change between them", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    const auto sign = sign_of(*x.con.context, resolve(*x.con.context, "SELECT * FROM t"));
    REQUIRE(sign.has_value());
    const auto held = sign.value_or(sq::session::Sign{});
    CHECK(settings_unchanged(*x.con.context, held));
    run(x.con, "SET enable_progress_bar = true");
    CHECK_FALSE(settings_unchanged(*x.con.context, held));
}
