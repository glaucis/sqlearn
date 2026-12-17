/// @file
/// The sign of a table, a view or a relation's query: a DuckDB table nobody
/// wrote to since its last key, or a view or query nobody wrote under whose
/// plan holds only what the allowed list holds, the local files it reads
/// unchanged, with the connection's settings and variables as they were, is
/// keyed with no read of its data; anything else is hashed, and a key read in
/// doubt is never remembered. Every key is compared with a fresh full read.
#include "session/facts.hpp"
#include "session/session.hpp"
#include "session/signs.hpp"
#include "session/sources.hpp"
#include "session/writes.hpp"

#include "duckdb/common/helper.hpp"
#include "duckdb/common/optional_ptr.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/function/replacement_scan.hpp"
#include "duckdb/main/client_config.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/config.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/parser.hpp"
#include "duckdb/parser/sql_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp"
#include "duckdb/parser/tableref/subqueryref.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <functional>
// std::ios: misc-include-cleaner counts it used, include-what-you-use takes it
// from <fstream>.
#include <ios> // IWYU pragma: keep
#include <iterator>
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
using sq::session::set_after_hash_hook;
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

/// Read a table by name as `read` does, with no oracle: for a read during
/// which the tests' hooks change what the name gives, so no read after it
/// can equal it.
/// @param con The connection.
/// @param name The table's name.
/// @return The full reads it took.
std::uint64_t read_racing(duckdb::Connection &con, const std::string &name) {
    const auto before = full_reads();
    const auto named = key_named(con, Named::table, name, false, false);
    REQUIRE(named.content.has_value());
    return full_reads() - before;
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
    // A table's sign counts its own database alone (ruling 9): nobody wrote
    // to the real one, so its key is recalled.
    const auto again = read(x.con, "t");
    CHECK(again.reads == 0);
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
    // USE is a setting's statement: it moves the settings generation
    // (ruling 8), so the first read back hashes once, with the first key.
    const auto back = read(x.con, "t");
    CHECK(back.reads == 1);
    CHECK(same(back.key, one.key));
    CHECK(read(x.con, "t").reads == 0);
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

TEST_CASE("a view nobody wrote under is keyed with no read", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT range AS x, range % 3 AS g FROM range(10)");
    run(x.con, "CREATE TABLE u AS SELECT range AS g, 'n' || range AS name FROM range(3)");
    run(x.con, "CREATE VIEW v AS SELECT * FROM t");
    run(x.con, "CREATE VIEW swapped(g, x) AS SELECT x, g FROM t");
    // Every allowed node and a built-in consistent function on the way.
    run(x.con, "CREATE VIEW wide AS "
               "WITH m AS MATERIALIZED (SELECT g, sum(x) AS s FROM t GROUP BY g) "
               "SELECT DISTINCT m.g, m.s, u.name, abs(m.s - 4) AS d, "
               "row_number() OVER (ORDER BY m.g) AS r "
               "FROM m JOIN u ON m.g = u.g WHERE m.s > 0 "
               "UNION ALL SELECT 9, 9, 'z', 0, 0 FROM t WHERE x IN (SELECT g FROM u) "
               "ORDER BY 1, 3 LIMIT 20");
    const auto table = read(x.con, "t");
    for (const std::string name : {"v", "swapped", "wide"}) {
        INFO(name);
        CHECK(read(x.con, name).reads == 1);
        CHECK(read(x.con, name).reads == 0);
    }
    // A view renaming or reordering its table's columns never shares the
    // table's entry.
    const auto swapped = read(x.con, "swapped");
    CHECK(swapped.reads == 0);
    CHECK_FALSE(same(swapped.key, table.key));
    CHECK(read(x.con, "t").reads == 0);
    // A write under the view moves its sign.
    run(x.con, "INSERT INTO t VALUES (100, 1)");
    for (const std::string name : {"v", "swapped", "wide"}) {
        INFO(name);
        CHECK(read(x.con, name).reads == 1);
        CHECK(read(x.con, name).reads == 0);
    }
}

TEST_CASE("a view redefined in another database is hashed", "[sources]") {
    // The view `o.w` holds no table of `o`: only its database's count, from
    // the binder's list of databases read (the trial's T7), sees it change.
    Counted x;
    run(x.con, "ATTACH ':memory:' AS o");
    run(x.con, "CREATE TABLE t AS SELECT range AS x FROM range(5)");
    run(x.con, "CREATE VIEW o.main.w AS SELECT x FROM memory.main.t");
    run(x.con, "CREATE VIEW v AS SELECT * FROM o.main.w");
    const auto first = read(x.con, "v");
    CHECK(first.reads == 1);
    CHECK(read(x.con, "v").reads == 0);
    run(x.con, "CREATE OR REPLACE VIEW o.main.w AS SELECT x + 1 AS x FROM memory.main.t");
    const auto after = read(x.con, "v");
    CHECK(after.reads == 1);
    CHECK_FALSE(same(after.key, first.key));
    CHECK(read(x.con, "v").reads == 0);

    SECTION("and a macro redefined in another database") {
        run(x.con, "CREATE MACRO o.main.bump(a) AS a + 1");
        run(x.con, "CREATE VIEW vm AS SELECT o.main.bump(x) AS y FROM t");
        const auto before = read(x.con, "vm");
        CHECK(read(x.con, "vm").reads == 0);
        run(x.con, "CREATE OR REPLACE MACRO o.main.bump(a) AS a + 2");
        const auto moved = read(x.con, "vm");
        CHECK(moved.reads == 1);
        CHECK_FALSE(same(moved.key, before.key));
        CHECK(read(x.con, "vm").reads == 0);
    }
}

TEST_CASE("a view holding random(), now(), nextval or a Python function is hashed on every read",
          "[sources]") {
    // The Python function is in the Python tests; here what DuckDB itself
    // gives. Each answer is made constant, so the oracle can compare.
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT range AS x FROM range(3)");
    run(x.con, "CREATE SEQUENCE s");
    run(x.con, "CREATE VIEW vr AS SELECT x, random() < 2 AS b FROM t");
    run(x.con, "CREATE VIEW vn AS SELECT x, now() IS NOT NULL AS b FROM t");
    run(x.con, "CREATE VIEW vs AS SELECT x, nextval('s') > 0 AS b FROM t");
    run(x.con, "CREATE VIEW vf AS SELECT * FROM range(3)");
    run(x.con, "CREATE MACRO tm() AS TABLE SELECT * FROM t");
    run(x.con, "CREATE VIEW vt AS SELECT * FROM tm()");
    for (const std::string name : {"vr", "vn", "vs", "vf", "vt"}) {
        INFO(name);
        CHECK(read(x.con, name).reads == 1);
        CHECK(read(x.con, name).reads == 1);
    }
}

TEST_CASE("a setting or a variable changed under a view hashes it", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT * FROM (VALUES (2019), (2021), (2025)) v(year)");

    SECTION("a variable, folded into a constant at bind (the trial's T8)") {
        run(x.con, "CREATE VIEW v AS SELECT year FROM t WHERE year >= getvariable('from_year')");
        run(x.con, "SET VARIABLE from_year = 2024");
        const auto first = read(x.con, "v");
        CHECK(read(x.con, "v").reads == 0);
        run(x.con, "SET VARIABLE from_year = 2020");
        const auto moved = read(x.con, "v");
        CHECK(moved.reads == 1);
        CHECK_FALSE(same(moved.key, first.key));
        CHECK(read(x.con, "v").reads == 0);
        // The same text, another type: another column.
        run(x.con, "CREATE VIEW k AS SELECT year, getvariable('k') AS k FROM t");
        run(x.con, "SET VARIABLE k = 1");
        const auto integer = read(x.con, "k");
        CHECK(read(x.con, "k").reads == 0);
        run(x.con, "SET VARIABLE k = '1'");
        const auto text = read(x.con, "k");
        CHECK(text.reads == 1);
        CHECK_FALSE(same(text.key, integer.key));
        // NULL is not the text 'NULL'.
        run(x.con, "SET VARIABLE k = 'NULL'");
        const auto word = read(x.con, "k");
        run(x.con, "SET VARIABLE k = NULL::VARCHAR");
        const auto null = read(x.con, "k");
        CHECK(null.reads == 1);
        CHECK_FALSE(same(null.key, word.key));
    }
    SECTION("a setting") {
        run(x.con, "SET TimeZone = 'UTC'");
        // The struct's timestamp is hashed through its text, which follows
        // the time zone. (A cast to TIMESTAMPTZ in the view itself would be
        // a doubt: ICU's cast is not CONSISTENT.)
        run(x.con, "CREATE TABLE z AS SELECT {'a': TIMESTAMPTZ '2024-01-01 00:00:00+00'} AS s");
        run(x.con, "CREATE VIEW vz AS SELECT year, s FROM t, z");
        const auto utc = read(x.con, "vz");
        CHECK(read(x.con, "vz").reads == 0);
        run(x.con, "SET TimeZone = 'Asia/Tokyo'");
        const auto tokyo = read(x.con, "vz");
        CHECK(tokyo.reads == 1);
        CHECK_FALSE(same(tokyo.key, utc.key));
        CHECK(read(x.con, "vz").reads == 0);
    }
    SECTION("a variable changed during a read and changed back") {
        // The hook sets the variable between the sign and the hash: the key
        // hashed under 2020 must not be filed under the sign holding 2024.
        run(x.con, "CREATE VIEW v AS SELECT year FROM t WHERE year >= getvariable('from_year')");
        run(x.con, "SET VARIABLE from_year = 2024");
        set_before_hash_hook([&] { run(x.con, "SET VARIABLE from_year = 2020"); });
        const auto during = read(x.con, "v");
        set_before_hash_hook({});
        CHECK(during.reads == 1);
        run(x.con, "SET VARIABLE from_year = 2024");
        CHECK(read(x.con, "v").reads == 1);
        CHECK(read(x.con, "v").reads == 0);
    }
}

TEST_CASE("two connections with different TimeZone keep two entries", "[sources]") {
    Counted x;
    duckdb::Connection other(x.db);
    run(x.con, "CREATE TABLE t AS SELECT {'a': TIMESTAMPTZ '2024-01-01 00:00:00+00'} AS s");
    run(x.con, "CREATE VIEW v AS SELECT * FROM t");
    run(x.con, "SET TimeZone = 'UTC'");
    run(other, "SET TimeZone = 'Asia/Tokyo'");
    const auto entries = sq::session::signs().size();
    const auto utc = read(x.con, "v");
    const auto tokyo = read(other, "v");
    CHECK(utc.reads == 1);
    CHECK(tokyo.reads == 1);
    CHECK_FALSE(same(tokyo.key, utc.key));
    CHECK(sq::session::signs().size() == entries + 2);
    // Each connection recalls its own, in either order.
    CHECK(read(x.con, "v").reads == 0);
    CHECK(read(other, "v").reads == 0);
    CHECK(read(x.con, "v").reads == 0);
}

TEST_CASE("two connections with different TimeZone keep two entries of a plain table",
          "[sources]") {
    Counted x;
    duckdb::Connection other(x.db);
    duckdb::Connection same_zone(x.db);
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    run(x.con, "SET TimeZone = 'UTC'");
    run(other, "SET TimeZone = 'Asia/Tokyo'");
    run(same_zone, "SET TimeZone = 'UTC'");
    CHECK(read(x.con, "t").reads == 1);
    CHECK(read(other, "t").reads == 1);
    // Each connection recalls its own, alternating, in either order.
    CHECK(read(x.con, "t").reads == 0);
    CHECK(read(other, "t").reads == 0);
    CHECK(read(x.con, "t").reads == 0);
    // A connection with equal settings shares the first one's entry.
    CHECK(read(same_zone, "t").reads == 0);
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
    // The table's own database alone (ruling 9), the settings generation,
    // and every setting of the connection.
    CHECK(std::ranges::count_if(parts, [](const auto &p) { return p.starts_with("db:"); }) == 1);
    CHECK(std::ranges::count_if(
              parts, [](const auto &p) { return p.starts_with("settings-generation:"); }) == 1);
    CHECK(std::ranges::any_of(parts,
                              [](const auto &p) { return p.starts_with("setting:TimeZone="); }));
}

TEST_CASE("what the allowed list holds is no doubt", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    run(x.con, "CREATE VIEW v AS SELECT * FROM t");
    for (const std::string sql :
         {"SELECT * FROM t WHERE x > 0", "SELECT x + 1 FROM t", "SELECT * FROM v",
          "SELECT * FROM (SELECT * FROM t)", "SELECT x, count(*) FROM t GROUP BY x",
          "SELECT DISTINCT x FROM t ORDER BY x LIMIT 3",
          "SELECT x, sum(x) OVER (ORDER BY x) FROM t", "SELECT * FROM t UNION SELECT * FROM t",
          "SELECT * FROM t a JOIN t b USING (x)", "SELECT * FROM t, t AS b",
          "WITH c AS MATERIALIZED (SELECT * FROM t) SELECT * FROM c",
          "SELECT x::VARCHAR, CASE WHEN x BETWEEN 0 AND 2 THEN 1 END FROM t"}) {
        INFO(sql);
        const auto resolved = resolve(*x.con.context, sql);
        CHECK(resolved.doubts.empty());
        for (const auto &doubt : resolved.doubts) {
            INFO(doubt);
            CHECK(false);
        }
    }
}

TEST_CASE("anything outside the allowed list is a doubt, by name", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    run(x.con, "CREATE SEQUENCE s");
    for (const std::string sql :
         {"SELECT * FROM range(3)", "SELECT random() AS r FROM t", "SELECT now() FROM t",
          "SELECT nextval('s') FROM t", "SELECT current_setting('TimeZone') FROM t",
          "SELECT * FROM t USING SAMPLE 1", "SELECT 1", "SELECT ?::INTEGER FROM t",
          "SELECT * FROM no_such_table", "SELECT * FROM t LIMIT (random() * 2)::INTEGER"}) {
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

TEST_CASE("an object made during a read on the search path and dropped after is never recalled",
          "[sources]") {
    // `t` resolves to `memory.main.t` before the read; another connection
    // makes `o.main.t`, first on the search path, during it, and drops it
    // after. A table is hashed by its resolved name (ruling 9), so its key is
    // `memory.main.t`'s whatever the name means meanwhile; a view rebinds
    // its names, so its sign counts every database (ruling 7) and the next
    // read misses.
    Counted x;
    duckdb::Connection other(x.db);
    run(x.con, "ATTACH ':memory:' AS o");
    run(x.con, "SET search_path = 'o.main,memory.main'");
    run(x.con, "CREATE TABLE memory.main.t AS SELECT range AS x FROM range(5)");
    run(x.con, "CREATE VIEW memory.main.v AS SELECT x FROM t");

    for (const std::string name : {"t", "v"}) {
        INFO(name);
        set_before_hash_hook([&] { run(other, "CREATE TABLE o.main.t AS SELECT 42 AS x"); });
        CHECK(read_racing(x.con, name) == 1);
        set_before_hash_hook({});
        run(other, "DROP TABLE o.main.t");
        // Nobody wrote to `memory.main.t`: recalled, its own key.
        CHECK(read(x.con, "memory.main.t").reads == 0);
        // `t` shares its entry; `v` saw `o`'s count move twice.
        CHECK(read(x.con, name).reads == (name == "t" ? 0U : 1U));
        CHECK(read(x.con, name).reads == 0);
    }
}

TEST_CASE("a global setting changed and changed back during one read is never recalled",
          "[sources]") {
    // Ruling 8: the values before and after the hash are equal, but the hash
    // ran under the other time zone; the settings generation moved.
    Counted x;
    duckdb::Connection other(x.db);
    run(x.con, "SET GLOBAL TimeZone = 'UTC'");
    run(x.con, "CREATE TABLE t AS SELECT {'a': TIMESTAMPTZ '2024-01-01 00:00:00+00'} AS s");
    run(x.con, "CREATE VIEW v AS SELECT * FROM t");
    for (const std::string name : {"t", "v"}) {
        INFO(name);
        set_before_hash_hook([&] { run(other, "SET GLOBAL TimeZone = 'Asia/Tokyo'"); });
        set_after_hash_hook([&] { run(other, "SET GLOBAL TimeZone = 'UTC'"); });
        CHECK(read_racing(x.con, name) == 1);
        set_before_hash_hook({});
        set_after_hash_hook({});
        CHECK(read(x.con, name).reads == 1);
        CHECK(read(x.con, name).reads == 0);
    }
}

TEST_CASE("a variable's part tells NULL from the text 'NULL'", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    const auto variable_parts = [&] {
        const auto sign = sign_of(*x.con.context, resolve(*x.con.context, "SELECT * FROM t"));
        REQUIRE(sign.has_value());
        std::vector<std::string> parts;
        std::ranges::copy_if(sign.value_or(sq::session::Sign{}).parts, std::back_inserter(parts),
                             [](const std::string &p) { return p.starts_with("variable:"); });
        return parts;
    };
    run(x.con, "SET VARIABLE k = NULL::VARCHAR");
    const auto null = variable_parts();
    run(x.con, "SET VARIABLE k = 'NULL'");
    const auto word = variable_parts();
    REQUIRE(null.size() == 1);
    CHECK(null != word);
}

TEST_CASE("a variable a table's generated column reads hashes the table", "[sources]") {
    Counted x;
    run(x.con, "SET VARIABLE k = 1");
    run(x.con, "CREATE TABLE g (a INTEGER, b INTEGER AS (a + getvariable('k')))");
    run(x.con, "INSERT INTO g (a) VALUES (1), (2)");
    const auto first = read(x.con, "g");
    CHECK(read(x.con, "g").reads == 0);
    // Set from C++, with no statement: no generation moves, the value tells.
    constexpr std::int32_t five = 5;
    duckdb::ClientConfig::GetConfig(*x.con.context)
        .SetUserVariable("k", duckdb::Value::INTEGER(five));
    const auto moved = read(x.con, "g");
    CHECK(moved.reads == 1);
    CHECK_FALSE(same(moved.key, first.key));
    CHECK(read(x.con, "g").reads == 0);
}

TEST_CASE("two connections reading one table share its entry", "[sources]") {
    // Each connection has a temporary database of its own; a table's sign
    // counts its own database alone (ruling 9), so neither undoes the other.
    Counted x;
    duckdb::Connection other(x.db);
    run(x.con, "CREATE TABLE t AS SELECT range AS x FROM range(5)");
    CHECK(read(x.con, "t").reads == 1);
    for (int round = 0; round < 3; ++round) {
        CHECK(read(other, "t").reads == 0);
        CHECK(read(x.con, "t").reads == 0);
    }
}

TEST_CASE("a write to another database leaves a table recalled", "[sources]") {
    // As sqlearn's own copy of a stream into `__sqlearn_feed` does.
    Counted x;
    run(x.con, "ATTACH ':memory:' AS feed");
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    CHECK(read(x.con, "t").reads == 1);
    run(x.con, "CREATE TABLE feed.copy AS SELECT 2 AS y");
    run(x.con, "DROP TABLE feed.copy");
    CHECK(read(x.con, "t").reads == 0);
}

TEST_CASE("an option set without a statement and set back during one read is never recalled",
          "[sources]") {
    // Ruling 12: no statement moves the settings generation; DuckDB's own
    // version of its global settings moves.
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    auto &config = duckdb::DBConfig::GetConfig(*x.db.instance);
    // Set once first, so its text after the read is the text before it.
    config.SetOptionByName("default_order", duckdb::Value("asc"));
    set_before_hash_hook([&] { config.SetOptionByName("default_order", duckdb::Value("desc")); });
    set_after_hash_hook([&] { config.SetOptionByName("default_order", duckdb::Value("asc")); });
    CHECK(read(x.con, "t").reads == 1);
    set_before_hash_hook({});
    set_after_hash_hook({});
    CHECK(read(x.con, "t").reads == 1);
    CHECK(read(x.con, "t").reads == 0);
}

TEST_CASE("a lambda's body is walked as any expression", "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT range AS x FROM range(3)");
    run(x.con, "CREATE MACRO plus(a) AS a + 1");
    run(x.con, "CREATE VIEW built AS SELECT list_transform([x], lambda z: z * 2) AS y FROM t");
    run(x.con, "CREATE VIEW macro AS SELECT list_transform([x], lambda z: plus(z)) AS y FROM t");
    run(x.con,
        "CREATE VIEW moving AS SELECT list_transform([x], lambda z: random() < 2) AS y FROM t");
    CHECK(read(x.con, "built").reads == 1);
    CHECK(read(x.con, "built").reads == 0);
    const auto first = read(x.con, "macro");
    CHECK(read(x.con, "macro").reads == 0);
    run(x.con, "CREATE OR REPLACE MACRO plus(a) AS a + 2");
    const auto moved = read(x.con, "macro");
    CHECK(moved.reads == 1);
    CHECK_FALSE(same(moved.key, first.key));
    CHECK(read(x.con, "moving").reads == 1);
    CHECK(read(x.con, "moving").reads == 1);
    const auto resolved = resolve(*x.con.context, "SELECT * FROM moving");
    CHECK(std::ranges::find(resolved.doubts, std::string("function random")) !=
          resolved.doubts.end());
}

TEST_CASE("a table whose generated column calls a macro elsewhere counts every database",
          "[sources]") {
    // The generated expression is bound again at every read: a macro it
    // calls in another database, a temporary one, or one a name finds first
    // on the search path changes the answer with no write to the table's
    // own database (ruling 9, narrowed).
    Counted x;
    run(x.con, "ATTACH ':memory:' AS o");

    SECTION("a macro in another database, redefined") {
        run(x.con, "CREATE MACRO o.main.m(v) AS v + 1");
        run(x.con, "CREATE TABLE g (a INTEGER, b INTEGER AS (o.main.m(a)))");
        run(x.con, "INSERT INTO g (a) VALUES (1), (2)");
        const auto first = read(x.con, "g");
        CHECK(read(x.con, "g").reads == 0);
        run(x.con, "CREATE OR REPLACE MACRO o.main.m(v) AS v + 100");
        const auto moved = read(x.con, "g");
        CHECK(moved.reads == 1);
        CHECK_FALSE(same(moved.key, first.key));
        CHECK(read(x.con, "g").reads == 0);
    }
    SECTION("a temporary macro, redefined") {
        run(x.con, "CREATE TEMP MACRO tm(v) AS v + 1");
        run(x.con, "CREATE TABLE g (a INTEGER, b INTEGER AS (tm(a)))");
        run(x.con, "INSERT INTO g (a) VALUES (1), (2)");
        const auto first = read(x.con, "g");
        CHECK(read(x.con, "g").reads == 0);
        run(x.con, "CREATE OR REPLACE TEMP MACRO tm(v) AS v + 100");
        const auto moved = read(x.con, "g");
        CHECK(moved.reads == 1);
        CHECK_FALSE(same(moved.key, first.key));
        CHECK(read(x.con, "g").reads == 0);
    }
    SECTION("a macro made first on the search path") {
        run(x.con, "CREATE MACRO memory.main.m(v) AS v + 1");
        run(x.con, "SET search_path = 'o.main,memory.main'");
        run(x.con, "CREATE TABLE memory.main.g (a INTEGER, b INTEGER AS (m(a)))");
        run(x.con, "INSERT INTO memory.main.g (a) VALUES (1), (2)");
        const auto first = read(x.con, "memory.main.g");
        CHECK(read(x.con, "memory.main.g").reads == 0);
        run(x.con, "CREATE MACRO o.main.m(v) AS v + 100");
        const auto moved = read(x.con, "memory.main.g");
        CHECK(moved.reads == 1);
        CHECK(read(x.con, "memory.main.g").reads == 0);
    }
    SECTION("a macro to a column, in another database, redefined") {
        // Expanded to a bare column reference: the plan alone looks bare.
        run(x.con, "CREATE MACRO o.main.p(v, w) AS v");
        run(x.con, "CREATE TABLE g (a INTEGER, c INTEGER, b AS (o.main.p(a, c)))");
        run(x.con, "INSERT INTO g (a, c) VALUES (1, 10), (2, 20)");
        const auto first = read(x.con, "g");
        CHECK(read(x.con, "g").reads == 0);
        run(x.con, "CREATE OR REPLACE MACRO o.main.p(v, w) AS w");
        const auto moved = read(x.con, "g");
        CHECK(moved.reads == 1);
        CHECK_FALSE(same(moved.key, first.key));
        CHECK(read(x.con, "g").reads == 0);
    }
    SECTION("a temporary macro to a column, redefined") {
        run(x.con, "CREATE TEMP MACRO tp(v, w) AS v");
        run(x.con, "CREATE TABLE g (a INTEGER, c INTEGER, b AS (tp(a, c)))");
        run(x.con, "INSERT INTO g (a, c) VALUES (1, 10), (2, 20)");
        const auto first = read(x.con, "g");
        CHECK(read(x.con, "g").reads == 0);
        run(x.con, "CREATE OR REPLACE TEMP MACRO tp(v, w) AS w");
        const auto moved = read(x.con, "g");
        CHECK(moved.reads == 1);
        CHECK_FALSE(same(moved.key, first.key));
        CHECK(read(x.con, "g").reads == 0);
    }
    SECTION("two connections keep an entry each") {
        // Its sign holds each connection's temporary database; its filing
        // keeps the two apart, so neither undoes the other.
        duckdb::Connection other(x.db);
        run(x.con, "CREATE MACRO o.main.m(v) AS v + 1");
        run(x.con, "CREATE TABLE g (a INTEGER, b INTEGER AS (o.main.m(a)))");
        run(x.con, "INSERT INTO g (a) VALUES (1), (2)");
        CHECK(read(x.con, "g").reads == 1);
        CHECK(read(other, "g").reads == 1);
        for (int round = 0; round < 3; ++round) {
            CHECK(read(x.con, "g").reads == 0);
            CHECK(read(other, "g").reads == 0);
        }
    }
}

TEST_CASE("a plain table's sign counts its own database alone", "[sources]") {
    Counted x;
    run(x.con, "ATTACH ':memory:' AS o");
    run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
    const auto resolved = resolve(*x.con.context, "SELECT * FROM t");
    CHECK(resolved.bare);
    const auto sign = sign_of(*x.con.context, resolved);
    REQUIRE(sign.has_value());
    const auto parts = sign.value_or(sq::session::Sign{}).parts;
    CHECK(std::ranges::count_if(parts, [](const auto &p) { return p.starts_with("db:"); }) == 1);
    run(x.con, "CREATE TABLE g (a INTEGER, b AS (a))");
    CHECK_FALSE(resolve(*x.con.context, "SELECT * FROM g").bare);
}

namespace {

/// Run statements on a database file in an instance of its own, closed
/// after: another process's writes, as the file sees them.
/// @param path The file.
/// @param statements What to run.
void write_file(const std::string &path, const std::vector<std::string> &statements) {
    duckdb::DuckDB db(path);
    duckdb::Connection con(db);
    for (const auto &sql : statements) {
        run(con, sql);
    }
}

} // namespace

// A file attached again is another database: its key is never recalled from
// an earlier attachment (the spec's A2, withdrawn 2026-12-17), so whatever
// happened to the file in between, its first read hashes.

TEST_CASE("a file attached again is hashed once, then keyed with no read", "[sources]") {
    Folder folder;
    const auto path = (folder.path / "f.duckdb").string();
    write_file(path, {"CREATE TABLE t AS SELECT range AS x FROM range(10)"});
    Counted x;
    run(x.con, "ATTACH '" + path + "' AS f");
    const auto first = read(x.con, "f.t");
    CHECK(first.reads == 1);
    run(x.con, "DETACH f");
    run(x.con, "ATTACH '" + path + "' AS f");
    const auto again = read(x.con, "f.t");
    CHECK(again.reads == 1);
    CHECK(same(again.key, first.key));
    CHECK(read(x.con, "f.t").reads == 0);
}

TEST_CASE("a file written by another instance between two attachments is hashed", "[sources]") {
    Folder folder;
    const auto path = (folder.path / "f.duckdb").string();
    write_file(path, {"CREATE TABLE t AS SELECT range::INTEGER AS x FROM range(10)"});
    Counted x;
    run(x.con, "ATTACH '" + path + "' AS f");
    const auto first = read(x.con, "f.t");
    run(x.con, "DETACH f");

    SECTION("a write") {
        write_file(path, {"INSERT INTO t VALUES (100)"});
    }
    SECTION("a rewrite of the same size, its modification time set back") {
        // The file's size alternates between two with each checkpoint of an
        // update here, so two give it back.
        const auto size = std::filesystem::file_size(path);
        const auto modified = std::filesystem::last_write_time(path);
        write_file(path, {"UPDATE t SET x = 98 WHERE x = 3"});
        write_file(path, {"UPDATE t SET x = 99 WHERE x = 4"});
        REQUIRE(std::filesystem::file_size(path) == size);
        std::filesystem::last_write_time(path, modified);
    }
    run(x.con, "ATTACH '" + path + "' AS f");
    const auto after = read(x.con, "f.t");
    CHECK(after.reads == 1);
    CHECK_FALSE(same(after.key, first.key));
}

TEST_CASE("a copy of the same database moved over the path while attached is hashed", "[sources]") {
    // The review's probe: two copies of one database, the same identifier
    // and checkpoint iteration, edited apart. The facts at the path would be
    // the second copy's while DuckDB reads the first, open; attached again,
    // the second is read, and only a hash tells.
    Folder folder;
    const auto base = (folder.path / "base.duckdb").string();
    const auto a = (folder.path / "a.duckdb").string();
    const auto b = (folder.path / "b.duckdb").string();
    const auto path = (folder.path / "p.duckdb").string();
    write_file(base, {"CREATE TABLE t AS SELECT range::INTEGER AS x FROM range(10)"});
    std::filesystem::copy_file(base, a);
    std::filesystem::copy_file(base, b);
    write_file(a, {"UPDATE t SET x = 98 WHERE x = 3"});
    write_file(b, {"UPDATE t SET x = 77 WHERE x = 3"});
    // Older than any margin of freshness, as files left alone for a while.
    const auto old = std::filesystem::file_time_type::clock::now() - std::chrono::hours(1);
    std::filesystem::last_write_time(a, old);
    std::filesystem::last_write_time(b, old);
    std::filesystem::rename(a, path);
    Counted x;
    run(x.con, "ATTACH '" + path + "' AS f");
    std::filesystem::rename(b, path);
    const auto first = read(x.con, "f.t");
    CHECK(first.reads == 1);
    run(x.con, "DETACH f");
    run(x.con, "ATTACH '" + path + "' AS f");
    const auto again = read(x.con, "f.t");
    CHECK(again.reads == 1);
    CHECK_FALSE(same(again.key, first.key));
}

TEST_CASE("an in-memory database attached again is hashed", "[sources]") {
    Counted x;
    for (int round = 0; round < 2; ++round) {
        run(x.con, "ATTACH ':memory:' AS m");
        run(x.con, "CREATE TABLE m.t AS SELECT range AS x FROM range(10)");
        CHECK(read(x.con, "m.t").reads == 1);
        run(x.con, "DETACH m");
    }
}

namespace {

using sq::session::byte_reads;
using sq::session::footer_reads;
using sq::session::forget_all_signs;
using sq::session::key_relation;
using sq::session::kFreshMargin;
using sq::session::set_fresh_margin;

/// Read a relation's query as `read` does, and check its key against a fresh
/// full read of the same query: never stale, whatever the memories held.
/// @param con The connection.
/// @param sql The relation's query.
/// @return Its key and the full reads it took.
Read read_relation(duckdb::Connection &con, const std::string &sql) {
    const auto before = full_reads();
    const auto key = key_relation(con, sql);
    const auto reads = full_reads() - before;
    INFO(sql);
    REQUIRE(key.has_value());
    const ContentKey got = key.value_or(ContentKey{-1, 0, {}});
    CHECK(same(got, content_key(con, sql)));
    return {.key = got, .reads = reads};
}

/// While alive, no file written in the past is too fresh: its facts alone
/// decide, as for a file left alone for a while.
struct FactsAlone {
    FactsAlone() { set_fresh_margin(std::chrono::nanoseconds(0)); }
    FactsAlone(const FactsAlone &) = delete;
    FactsAlone(FactsAlone &&) = delete;
    FactsAlone &operator=(const FactsAlone &) = delete;
    FactsAlone &operator=(FactsAlone &&) = delete;
    ~FactsAlone() { set_fresh_margin(kFreshMargin); }
};

/// Write a file's text whole.
void write_text(const std::filesystem::path &file, const std::string &text) {
    std::ofstream out(file, std::ios::binary | std::ios::trunc);
    out << text;
}

} // namespace

// Broken by: `key_relation` hashing on every read (no sign); a sign leaving
// out a file's facts, so the rewritten CSV, or the Parquet file under the
// view, is recalled stale.
TEST_CASE("a relation over an unchanged table and file is keyed with no read", "[sources]") {
    Counted x;
    const Folder folder;
    const FactsAlone facts;
    forget_all_signs();
    const auto parquet = (folder.path / "p.parquet").string();
    const auto csv = folder.path / "c.csv";
    run(x.con, "COPY (SELECT range AS x, range * 10 AS y FROM range(5)) TO '" + parquet + "'");
    write_text(csv, "x,z\n0,a\n1,b\n2,c\n");
    run(x.con, "CREATE TABLE t AS SELECT range AS x FROM range(5)");
    run(x.con, "CREATE VIEW vp AS FROM read_parquet('" + parquet + "')");
    const std::string sql = "WITH c AS (FROM '" + csv.string() +
                            "') SELECT t.x, vp.y, c.z FROM t JOIN vp ON t.x = vp.x "
                            "JOIN c ON t.x = c.x ORDER BY t.x";
    const auto first = read_relation(x.con, sql);
    CHECK(first.reads == 1);
    const auto bytes = byte_reads();
    const auto footers = footer_reads();
    const auto again = read_relation(x.con, sql);
    CHECK(again.reads == 0);
    CHECK(byte_reads() == bytes);
    CHECK(footer_reads() == footers);
    CHECK(same(again.key, first.key));
    // A write to its table moves its sign.
    run(x.con, "INSERT INTO t VALUES (7)");
    CHECK(read_relation(x.con, sql).reads == 1);
    CHECK(read_relation(x.con, sql).reads == 0);
    // A file rewritten moves its facts: another size, so no test rests on
    // two writes getting two times.
    const auto csv_before = sq::session::file_facts(csv);
    write_text(csv, "x,z\n0,a\n1,bb\n2,c\n");
    REQUIRE(sq::session::file_facts(csv) != csv_before);
    const auto moved = read_relation(x.con, sql);
    CHECK(moved.reads == 1);
    CHECK_FALSE(same(moved.key, first.key));
    CHECK(read_relation(x.con, sql).reads == 0);
    // The Parquet file under the view, written again with another row
    // count, so another size.
    const auto parquet_before = sq::session::file_facts(parquet);
    run(x.con, "COPY (SELECT range AS x, range * 100 AS y FROM range(6)) TO '" + parquet + "'");
    REQUIRE(sq::session::file_facts(parquet) != parquet_before);
    const auto under = read_relation(x.con, sql);
    CHECK(under.reads == 1);
    CHECK_FALSE(same(under.key, moved.key));
    CHECK(read_relation(x.con, sql).reads == 0);
}

// Broken by: a sign taking the file list as the text names it (the glob),
// not as DuckDB expands it, so a file added is recalled stale.
TEST_CASE("a relation over a glob that gains a file is hashed", "[sources]") {
    Counted x;
    const Folder folder;
    const FactsAlone facts;
    write_text(folder.path / "a1.csv", "x\n1\n");
    const std::string sql =
        "SELECT * FROM read_csv('" + (folder.path / "*.csv").string() + "') ORDER BY ALL";
    const auto first = read_relation(x.con, sql);
    CHECK(first.reads == 1);
    CHECK(read_relation(x.con, sql).reads == 0);
    write_text(folder.path / "a2.csv", "x\n2\n");
    const auto gained = read_relation(x.con, sql);
    CHECK(gained.reads == 1);
    CHECK_FALSE(same(gained.key, first.key));
    CHECK(read_relation(x.con, sql).reads == 0);
    std::filesystem::remove(folder.path / "a2.csv");
    const auto lost = read_relation(x.con, sql);
    CHECK(lost.reads == 1);
    CHECK(same(lost.key, first.key));
}

// Broken by: a file too fresh keyed by its facts alone (a rewrite in the
// same clock tick keeps every fact), or a reader off the short list allowed.
TEST_CASE("a relation over a file too fresh, or another reader, is in doubt", "[sources]") {
    Counted x;
    const Folder folder;
    const auto csv = (folder.path / "c.csv").string();
    write_text(csv, "x\n1\n");
    const auto before = full_reads();
    // Just written: too fresh by the default margin.
    CHECK_FALSE(key_relation(x.con, "SELECT * FROM '" + csv + "'").has_value());
    const FactsAlone facts;
    CHECK_FALSE(key_relation(x.con, "SELECT * FROM read_blob('" + csv + "')").has_value());
    CHECK_FALSE(key_relation(x.con, "SELECT * FROM read_text('" + csv + "')").has_value());
    CHECK_FALSE(key_relation(x.con, "SELECT * FROM range(3)").has_value());
    // A query that does not bind, and one with a marker for a value.
    CHECK_FALSE(key_relation(x.con, "SELECT * FROM missing_table").has_value());
    CHECK_FALSE(key_relation(x.con, "SELECT $1 AS a").has_value());
    // In doubt, nothing is read.
    CHECK(full_reads() == before);
    CHECK(key_relation(x.con, "SELECT * FROM '" + csv + "'").has_value());
}

// Broken by: filing a relation by its text alone, or counting the table's
// own database alone (a bare scan's sign), so the temporary table made after
// the key is never seen.
TEST_CASE("a relation's name follows a temporary table made after it", "[sources]") {
    for (const std::string sql : {"SELECT x FROM t", "SELECT x FROM main.t"}) {
        INFO(sql);
        Counted x;
        run(x.con, "CREATE TABLE t AS SELECT 1 AS x");
        const auto first = read_relation(x.con, sql);
        CHECK(first.reads == 1);
        CHECK(read_relation(x.con, sql).reads == 0);
        run(x.con, "CREATE TEMP TABLE t AS SELECT 2 AS x");
        const auto moved = read_relation(x.con, sql);
        CHECK(moved.reads == 1);
        CHECK_FALSE(same(moved.key, first.key));
        CHECK(read_relation(x.con, sql).reads == 0);
    }
}

// Broken by: filing a relation by its text alone, so two connections with
// other variables replace each other's entry and each read hashes.
TEST_CASE("the same text with other variables is another entry", "[sources]") {
    Counted x;
    duckdb::Connection other(x.db);
    run(x.con, "CREATE TABLE t AS SELECT range AS x FROM range(5)");
    run(x.con, "SET VARIABLE lo = 1");
    run(other, "SET VARIABLE lo = 3");
    const std::string sql = "SELECT x FROM t WHERE x >= getvariable('lo')";
    const auto mine = read_relation(x.con, sql);
    const auto theirs = read_relation(other, sql);
    CHECK(mine.reads == 1);
    CHECK(theirs.reads == 1);
    CHECK_FALSE(same(mine.key, theirs.key));
    CHECK(read_relation(x.con, sql).reads == 0);
    CHECK(read_relation(other, sql).reads == 0);
}

namespace {

/// A replacement scan of the test's own, as duckdb-python's lookup of
/// Python's variables is: `ghost` names a subquery over the table `t`.
duckdb::unique_ptr<duckdb::TableRef> ghost_scan(duckdb::ClientContext &context,
                                                duckdb::ReplacementScanInput &input,
                                                duckdb::optional_ptr<duckdb::ReplacementScanData>) {
    if (input.table_name != "ghost") {
        return nullptr;
    }
    duckdb::Parser parser(context);
    parser.ParseQuery("SELECT x FROM t");
    return duckdb::make_uniq<duckdb::SubqueryRef>(
        duckdb::unique_ptr_cast<duckdb::SQLStatement, duckdb::SelectStatement>(
            std::move(parser.statements.front())));
}

} // namespace

// Broken by: no watch around the bind, so the subquery the scan gives (a
// plan of tables alone) is trusted, and the name bound again elsewhere is
// recalled stale; or a watch left in the connection's list after the bind.
TEST_CASE("a name resolved outside the catalog and DuckDB's file readers is in doubt",
          "[sources]") {
    Counted x;
    run(x.con, "CREATE TABLE t AS SELECT range AS x FROM range(3)");
    auto &scans = x.con.context->config.replacement_scans;
    scans.push_back(duckdb::make_shared_ptr<duckdb::ReplacementScan>(ghost_scan));
    const auto count = scans.size();
    const auto before = full_reads();
    CHECK_FALSE(key_relation(x.con, "SELECT * FROM ghost").has_value());
    CHECK(full_reads() == before);
    CHECK(scans.size() == count);
    // The bind itself is unchanged: the name still reads its subquery.
    CHECK(content_key(x.con, "SELECT * FROM ghost").rows == 3);
    // A name the catalog holds is never asked of a scan.
    CHECK(read_relation(x.con, "SELECT * FROM t").reads == 1);
    CHECK(read_relation(x.con, "SELECT * FROM t").reads == 0);
    CHECK(scans.size() == count);
}
