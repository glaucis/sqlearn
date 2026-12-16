/// @file
/// The write count: each committed write moves its database's count by one,
/// nothing else moves it, and a database's identity is never used again.
#include "session/writes.hpp"

#include "duckdb.h"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/optional_ptr.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/appender.hpp"
#include "duckdb/main/attached_database.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/database_manager.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <functional>
// std::default_delete, the deleter of a query result: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <system_error>
#include <vector>

namespace {

using sq::session::install_write_count;
using sq::session::write_count;
using sq::session::WriteCount;

/// A folder of its own, removed with it.
struct Folder {
    std::filesystem::path path;
    Folder() {
        static std::atomic<int> counter = 0;
        path = std::filesystem::temp_directory_path() /
               ("sqlearn_writes_" +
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

/// The write count of the database `name` names on `con`.
std::optional<WriteCount> written(duckdb::Connection &con, const std::string &name) {
    duckdb::optional_ptr<duckdb::AttachedDatabase> attached;
    con.context->RunFunctionInTransaction([&] {
        attached = duckdb::DatabaseManager::Get(*con.context)
                       .GetDatabase(*con.context, duckdb::Identifier(name));
    });
    INFO(name);
    REQUIRE(attached);
    return write_count(*con.context, *attached);
}

/// The write count of the database `name` names on `con`, the hook installed.
/// @throws std::logic_error When the hook is not installed, which fails the
///         case.
WriteCount counted(duckdb::Connection &con, const std::string &name) {
    if (const auto found = written(con, name)) {
        return *found;
    }
    throw std::logic_error("the write count is not installed");
}

/// The count alone, the hook installed.
std::uint64_t count(duckdb::Connection &con, const std::string &name = "memory") {
    return counted(con, name).count;
}

/// A fresh in-memory database, its connection opened before the hook is
/// installed, holding `t` with one row, an attached file `f` holding `t`, an
/// empty attached file `e`, and a sequence `s`.
struct Fixture {
    Folder folder;
    duckdb::DuckDB db{nullptr};
    duckdb::Connection con{db};
    Fixture() {
        install_write_count(*db.instance);
        run(con, "CREATE TABLE t (a INTEGER)");
        run(con, "INSERT INTO t VALUES (1)");
        run(con, "CREATE SEQUENCE s");
        run(con, "ATTACH '" + (folder.path / "f.duckdb").string() + "' AS f");
        run(con, "CREATE TABLE f.t (a INTEGER)");
        run(con, "INSERT INTO f.t VALUES (1)");
        run(con, "ATTACH '" + (folder.path / "e.duckdb").string() + "' AS e");
    }
};

/// One way to act on a database, and the database whose count it is read on.
struct Row {
    const char *what;
    const char *database;
    std::uint64_t moves;
    std::function<void(Fixture &)> act;
};

} // namespace

TEST_CASE("each committed write moves its database's write count", "[writes]") {
    const std::vector<Row> rows = {
        {"INSERT", "memory", 1, [](auto &x) { run(x.con, "INSERT INTO t VALUES (2)"); }},
        {"UPDATE", "memory", 1, [](auto &x) { run(x.con, "UPDATE t SET a = 5"); }},
        {"UPDATE of no row", "memory", 1,
         [](auto &x) { run(x.con, "UPDATE t SET a = 5 WHERE false"); }},
        {"DELETE", "memory", 1, [](auto &x) { run(x.con, "DELETE FROM t"); }},
        {"TRUNCATE", "memory", 1, [](auto &x) { run(x.con, "TRUNCATE t"); }},
        {"ALTER TABLE RENAME", "memory", 1,
         [](auto &x) { run(x.con, "ALTER TABLE t RENAME TO u"); }},
        {"DROP then CREATE under the same name", "memory", 2,
         [](auto &x) {
             run(x.con, "DROP TABLE t");
             run(x.con, "CREATE TABLE t (a INTEGER)");
         }},
        {"CREATE OR REPLACE VIEW", "memory", 1,
         [](auto &x) { run(x.con, "CREATE OR REPLACE VIEW v AS SELECT 2 AS a"); }},
        {"COPY FROM", "memory", 1,
         [](auto &x) {
             const auto csv = x.folder.path / "rows.csv";
             {
                 std::ofstream out(csv);
                 out << "a\n7\n8\n";
             }
             run(x.con, "COPY t FROM '" + csv.string() + "' (HEADER)");
         }},
        {"MERGE", "memory", 1,
         [](auto &x) {
             run(x.con, "MERGE INTO t USING (SELECT 1 AS a) s ON t.a = s.a WHEN MATCHED THEN "
                        "UPDATE SET a = 9 WHEN NOT MATCHED THEN INSERT VALUES (s.a)");
         }},
        {"C++ Appender", "memory", 1,
         [](auto &x) {
             duckdb::Appender appender(x.con, "t");
             appender.AppendRow(3);
             appender.Close();
         }},
        {"C API duckdb_query", "memory", 1,
         [](auto &x) {
             // A duckdb_connection is a Connection *, as the C API makes it.
             // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast)
             auto *handle = reinterpret_cast<duckdb_connection>(&x.con);
             duckdb_result result;
             REQUIRE(duckdb_query(handle, "INSERT INTO t VALUES (4)", &result) == DuckDBSuccess);
             duckdb_destroy_result(&result);
         }},
        {"C API appender", "memory", 1,
         [](auto &x) {
             // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast)
             auto *handle = reinterpret_cast<duckdb_connection>(&x.con);
             duckdb_appender appender = nullptr;
             REQUIRE(duckdb_appender_create(handle, nullptr, "t", &appender) == DuckDBSuccess);
             REQUIRE(duckdb_appender_begin_row(appender) == DuckDBSuccess);
             REQUIRE(duckdb_append_int32(appender, 6) == DuckDBSuccess);
             REQUIRE(duckdb_appender_end_row(appender) == DuckDBSuccess);
             REQUIRE(duckdb_appender_destroy(&appender) == DuckDBSuccess);
         }},
        {"BEGIN, two inserts, COMMIT", "memory", 1,
         [](auto &x) {
             run(x.con, "BEGIN");
             run(x.con, "INSERT INTO t VALUES (2)");
             run(x.con, "INSERT INTO t VALUES (3)");
             run(x.con, "COMMIT");
         }},
        {"a second connection", "memory", 1,
         [](auto &x) {
             duckdb::Connection other(x.db);
             run(other, "INSERT INTO t VALUES (2)");
         }},
        {"CREATE INDEX", "memory", 1, [](auto &x) { run(x.con, "CREATE INDEX i ON t (a)"); }},
        {"ALTER TABLE ADD COLUMN", "memory", 1,
         [](auto &x) { run(x.con, "ALTER TABLE t ADD COLUMN c INTEGER"); }},
        {"INSERT into an attached file", "f", 1,
         [](auto &x) { run(x.con, "INSERT INTO f.t VALUES (2)"); }},
        {"UPDATE of an attached file", "f", 1, [](auto &x) { run(x.con, "UPDATE f.t SET a = 3"); }},
        {"IMPORT DATABASE", "memory", 1,
         [](auto &x) {
             const auto exported = x.folder.path / "exported";
             {
                 duckdb::DuckDB source(nullptr);
                 duckdb::Connection from(source);
                 run(from, "CREATE TABLE imported AS SELECT 1 AS a");
                 run(from, "EXPORT DATABASE '" + exported.string() + "'");
             }
             run(x.con, "IMPORT DATABASE '" + exported.string() + "'");
         }},
        {"nextval in a SELECT, a sequence's write", "memory", 1,
         [](auto &x) { run(x.con, "SELECT nextval('s')"); }},
        {"COPY FROM DATABASE", "e", 1,
         [](auto &x) { run(x.con, "COPY FROM DATABASE memory TO e"); }},
    };
    for (const auto &row : rows) {
        DYNAMIC_SECTION(row.what) {
            Fixture x;
            const auto before = count(x.con, row.database);
            row.act(x);
            CHECK(count(x.con, row.database) == before + row.moves);
        }
    }
}

TEST_CASE("no read, setting, variable, rollback, failed or uncommitted write moves it",
          "[writes]") {
    const std::vector<Row> rows = {
        {"CHECKPOINT", "memory", 0, [](auto &x) { run(x.con, "CHECKPOINT"); }},
        {"SELECT", "memory", 0, [](auto &x) { run(x.con, "SELECT * FROM t"); }},
        {"BEGIN, INSERT, ROLLBACK", "memory", 0,
         [](auto &x) {
             run(x.con, "BEGIN");
             run(x.con, "INSERT INTO t VALUES (2)");
             run(x.con, "ROLLBACK");
         }},
        {"SET", "memory", 0, [](auto &x) { run(x.con, "SET threads = 2"); }},
        {"SET VARIABLE", "memory", 0, [](auto &x) { run(x.con, "SET VARIABLE k = 1"); }},
        {"a failed INSERT", "memory", 0,
         [](auto &x) {
             auto result = x.con.Query("INSERT INTO t VALUES ('not a number')");
             REQUIRE(result->HasError());
         }},
        {"a failed write alone in an explicit transaction, committed", "memory", 0,
         [](auto &x) {
             run(x.con, "BEGIN");
             auto result = x.con.Query("INSERT INTO t VALUES ('not a number')");
             REQUIRE(result->HasError());
             run(x.con, "COMMIT");
         }},
        {"CHECKPOINT of an attached file with nothing new", "f", 0,
         [](auto &x) { run(x.con, "CHECKPOINT f"); }},
        {"SELECT from an attached file", "f", 0, [](auto &x) { run(x.con, "SELECT * FROM f.t"); }},
        {"a write to another database", "memory", 0,
         [](auto &x) { run(x.con, "INSERT INTO f.t VALUES (2)"); }},
    };
    for (const auto &row : rows) {
        DYNAMIC_SECTION(row.what) {
            Fixture x;
            const auto before = count(x.con, row.database);
            row.act(x);
            CHECK(count(x.con, row.database) == before + row.moves);
        }
    }
    SECTION("a write not yet committed, read from a connection opened after the install") {
        Fixture x;
        duckdb::Connection reader(x.db);
        const auto before = count(reader);
        run(x.con, "BEGIN");
        run(x.con, "INSERT INTO t VALUES (2)");
        CHECK(count(reader) == before);
        CHECK(count(x.con) == before);
        run(x.con, "COMMIT");
        CHECK(count(reader) == before + 1);
    }
}

TEST_CASE("a temporary table's write moves its own connection's temp alone", "[writes]") {
    Fixture x;
    duckdb::Connection other(x.db);
    const auto memory = count(x.con);
    const auto temp = count(x.con, "temp");
    const auto others = count(other, "temp");
    run(x.con, "CREATE TEMP TABLE x (a INTEGER)");
    run(x.con, "INSERT INTO x VALUES (1)");
    CHECK(count(x.con, "temp") == temp + 2);
    CHECK(count(x.con) == memory);
    CHECK(count(other, "temp") == others);
    run(x.con, "SELECT * FROM x");
    CHECK(count(x.con, "temp") == temp + 2);

    SECTION("a temporary and a real write in one transaction, rolled back, move neither") {
        run(x.con, "BEGIN");
        run(x.con, "INSERT INTO t VALUES (2)");
        run(x.con, "INSERT INTO x VALUES (2)");
        run(x.con, "ROLLBACK");
        CHECK(count(x.con, "temp") == temp + 2);
        CHECK(count(x.con) == memory);
    }
    SECTION("each connection's temp has its own identity") {
        CHECK(counted(x.con, "temp").id != counted(other, "temp").id);
    }
}

TEST_CASE("an attachment never shares its identity, an address may", "[writes]") {
    SECTION("twenty rounds of DETACH and ATTACH under one name") {
        Fixture x;
        constexpr std::size_t rounds = 20;
        std::set<sq::session::DatabaseId> ids;
        for (std::size_t round = 0; round < rounds; ++round) {
            const auto file = x.folder.path / ("round" + std::to_string(round) + ".duckdb");
            run(x.con, "ATTACH '" + file.string() + "' AS d");
            run(x.con, "CREATE TABLE d.t (a INTEGER)");
            const auto found = counted(x.con, "d");
            CHECK(found.count == 1); // a new attachment starts from zero
            ids.insert(found.id);
            run(x.con, "DETACH d");
        }
        CHECK(ids.size() == rounds);
    }
    SECTION("five database instances in a row") {
        constexpr std::size_t made = 5;
        std::set<std::uint64_t> instances;
        std::set<sq::session::DatabaseId> ids;
        for (std::size_t i = 0; i < made; ++i) {
            duckdb::DuckDB db(nullptr);
            duckdb::Connection con(db);
            install_write_count(*db.instance);
            const auto found = counted(con, "memory");
            instances.insert(found.id.instance);
            ids.insert(found.id);
        }
        CHECK(instances.size() == made);
        CHECK(ids.size() == made);
    }
}

TEST_CASE("install twice counts once", "[writes]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    CHECK(!written(con, "memory").has_value());
    install_write_count(*db.instance);
    install_write_count(*db.instance);
    duckdb::Connection later(db);
    const auto before = count(con);
    run(con, "CREATE TABLE t (a INTEGER)");
    run(later, "INSERT INTO t VALUES (1)");
    CHECK(count(con) == before + 2);
}
