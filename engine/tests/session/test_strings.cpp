/// @file
/// The string rule: a string names a table if one exists, else what DuckDB
/// reads with `FROM '<string>'`.
#include "core/error.hpp"
#include "session/session.hpp"

#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <catch2/matchers/catch_matchers.hpp>
#include <catch2/matchers/catch_matchers_string.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <atomic>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <string>
#include <system_error>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string_view>
#include <vector>

namespace {

using sq::core::UserError;
using sq::session::classify;
using sq::session::content_key;
using sq::session::file_key;
using sq::session::file_table;
using sq::session::from_sql;
using sq::session::key_named;
using sq::session::Named;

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
               ("sqlearn_strings_" +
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

/// Run a statement that must work.
/// @param con The connection.
/// @param sql The statement.
void must(duckdb::Connection &con, const std::string &sql) {
    const auto result = con.Query(sql);
    INFO(sql << ": " << result->GetError());
    REQUIRE(!result->HasError());
}

/// Count the rows of what a string names, read as `from_sql` writes it.
/// @param con The connection.
/// @param text The string.
/// @return The rows.
std::int64_t rows_of(duckdb::Connection &con, const std::string &text) {
    const auto kind = classify(con, text, false);
    const auto result = con.Query("SELECT count(*) FROM " + from_sql(con, kind, text));
    INFO(text << ": " << result->GetError());
    REQUIRE(!result->HasError());
    return result->Fetch()->GetValue(0, 0).GetValue<std::int64_t>();
}

/// Return the content key of what was read, or a key of -1 rows when none
/// was set, which every check on it then fails.
/// @param named What `key_named` read.
/// @return Its content key.
sq::session::ContentKey content_of(const sq::session::NamedData &named) {
    return named.content.value_or(sq::session::ContentKey{-1, 0, {}});
}

} // namespace

TEST_CASE("a table wins over a file of the same name", "[strings]") {
    Fixture f;
    const Folder folder;
    const auto file = (folder.path / "data.csv").string();
    std::ofstream(file) << "x\n1\n2\n3\n";
    must(f.con, "CREATE TABLE \"" + file + "\" AS SELECT 1 AS x");
    CHECK(classify(f.con, file, false) == Named::table);
    CHECK(rows_of(f.con, file) == 1);
    CHECK(classify(f.con, file, true) == Named::file);
    // A path read as a file reads the file, though DuckDB's FROM '...' would
    // take the table first.
    const auto read = f.con.Query("SELECT count(*) FROM " + from_sql(f.con, Named::file, file));
    REQUIRE(!read->HasError());
    CHECK(read->Fetch()->GetValue(0, 0).GetValue<std::int64_t>() == 3);
    must(f.con, "CREATE TABLE \"data.csv\" AS SELECT 1 AS x");
    CHECK(from_sql(f.con, Named::file, "data.csv") == "'./data.csv'");
    CHECK(from_sql(f.con, Named::file, "other.csv") == "'other.csv'");
    must(f.con, "DROP TABLE \"" + file + "\"");
    CHECK(classify(f.con, file, false) == Named::file);
    CHECK(rows_of(f.con, file) == 3);
}

TEST_CASE("a table, a view and a temporary table are tables", "[strings]") {
    Fixture f;
    must(f.con, "CREATE TABLE t AS SELECT 1 AS x");
    must(f.con, "CREATE VIEW v AS SELECT * FROM t");
    must(f.con, "CREATE TEMP TABLE tmp AS SELECT 1 AS x");
    must(f.con, "CREATE SCHEMA s");
    must(f.con, "CREATE TABLE s.u AS SELECT 1 AS x");
    for (const auto *name :
         {"t", "T", "v", "tmp", "s.u", "main.t", "memory.main.t", "temp.main.tmp"}) {
        INFO(name);
        CHECK(classify(f.con, name, false) == Named::table);
        CHECK(rows_of(f.con, name) == 1);
    }
    CHECK(classify(f.con, "nothing", false) == Named::file);
    CHECK(classify(f.con, "", false) == Named::file);
    CHECK(classify(f.con, "a.b.c.d", false) == Named::file);
    CHECK(classify(f.con, "duckdb_tables", false) == Named::file);
}

TEST_CASE("a name with a quote or a space reaches DuckDB unchanged", "[strings]") {
    Fixture f;
    const Folder folder;
    must(f.con, "CREATE TABLE \"it's a table\" AS SELECT 1 AS x");
    must(f.con, "CREATE SCHEMA \"it's\"");
    must(f.con, "CREATE TABLE \"it's\".\"a b\" AS SELECT 1 AS x, 2 AS y");
    must(f.con, "CREATE TABLE \"my.table\" AS SELECT 1 AS x");
    CHECK(classify(f.con, "it's a table", false) == Named::table);
    CHECK(rows_of(f.con, "it's a table") == 1);
    CHECK(classify(f.con, "it's.a b", false) == Named::table);
    CHECK(rows_of(f.con, "it's.a b") == 1);
    CHECK(classify(f.con, "my.table", false) == Named::table);
    CHECK(rows_of(f.con, "my.table") == 1);
    // a file whose name holds a quote and a space
    const auto file = (folder.path / "it's a file.csv").string();
    std::ofstream(file) << "x\n1\n2\n";
    CHECK(classify(f.con, file, false) == Named::file);
    CHECK(from_sql(Named::file, file) == "'" + folder.path.string() + "/it''s a file.csv'");
    CHECK(rows_of(f.con, file) == 2);
    // the same through the keys
    const auto pattern = (folder.path / "it's *.csv").string();
    REQUIRE(file_key(f.con, pattern).size() == 1);
    CHECK(content_key(f.con, "SELECT * FROM " + from_sql(Named::file, file)).rows == 2);
    const auto table = file_table(f.con, "it's.a b");
    CHECK_FALSE(table.has_value()); // an in-memory database has no file
    CHECK(content_key(f.con, "SELECT * FROM " + from_sql(f.con, Named::table, "it's.a b")).rows ==
          1);
    must(f.con, "CREATE TABLE plain AS SELECT 1 AS x");
    must(f.con, "CREATE TABLE \"select\" AS SELECT 1 AS x");
    CHECK(from_sql(f.con, Named::table, "it's.a b") == "\"it's\".\"a b\"");
    CHECK(from_sql(f.con, Named::table, "plain") == "plain");
    CHECK(from_sql(f.con, Named::table, "select") == "\"select\"");
}

TEST_CASE("a path is a file even when a table has its name", "[strings]") {
    Fixture f;
    must(f.con, "CREATE TABLE \"data.csv\" AS SELECT 1 AS x");
    CHECK(classify(f.con, "data.csv", false) == Named::table);
    CHECK(classify(f.con, "data.csv", true) == Named::file);
    CHECK(classify(f.con, "https://x/y.parquet", true) == Named::remote_file);
}

TEST_CASE("a URL is a remote file", "[strings]") {
    Fixture f;
    CHECK(classify(f.con, "https://x/y.parquet", false) == Named::remote_file);
    CHECK(classify(f.con, "s3://b/k.csv", false) == Named::remote_file);
    CHECK(classify(f.con, "HTTP://x/y.csv", false) == Named::remote_file);
    CHECK(classify(f.con, "file:///tmp/y.csv", false) == Named::file);
    CHECK(classify(f.con, "FILE://tmp/y.csv", false) == Named::file);
    CHECK(classify(f.con, "://x", false) == Named::file);
    CHECK(classify(f.con, "1a://x", false) == Named::file);
    CHECK(classify(f.con, "gs+x://b", false) == Named::remote_file);
    CHECK(classify(f.con, "C:/dir/y.csv", false) == Named::file);
    CHECK(from_sql(Named::remote_file, "s3://b/k.csv") == "'s3://b/k.csv'");
}

TEST_CASE("a Windows drive is a local file, not a scheme", "[strings]") {
    Fixture f;
    CHECK(classify(f.con, "C:\\data\\x.csv", false) == Named::file);
    CHECK(classify(f.con, "C:/x", false) == Named::file);
    // A one-letter scheme is a drive far more likely than a URL.
    CHECK(classify(f.con, "C://x", false) == Named::file);
    CHECK(classify(f.con, "d://x/y.parquet", true) == Named::file);
    CHECK(classify(f.con, "ab://x", false) == Named::remote_file);
}

TEST_CASE("a table's name goes through the connection's from_sql", "[strings]") {
    // The two-argument form cannot tell main.t from a table named "main.t":
    // asking it for a table is sqlearn's bug.
    CHECK_THROWS_AS(from_sql(Named::table, "t"), sq::core::PreconditionError);
    CHECK(from_sql(Named::file, "t") == "'t'");
}

TEST_CASE("a name is matched without case in ASCII alone, as DuckDB's catalogue", "[strings]") {
    Fixture f;
    must(f.con, "CREATE TABLE \"\u00c9t\u00e9\" AS SELECT 1 AS x");
    CHECK(classify(f.con, "\u00c9t\u00e9", false) == Named::table);
    CHECK(rows_of(f.con, "\u00c9t\u00e9") == 1);
    // DuckDB's binder folds the case of ASCII letters alone, so the lookup
    // does too: SQL's lower() folds É to é, and would take a name the binder
    // then refuses.
    CHECK(classify(f.con, "\u00c9T\u00e9", false) == Named::table);
    CHECK(rows_of(f.con, "\u00c9T\u00e9") == 1);
    CHECK(classify(f.con, "\u00e9t\u00e9", false) == Named::file);
    CHECK(classify(f.con, "\u00c9T\u00c9", false) == Named::file);
    must(f.con, "ATTACH ':memory:' AS \"\u00c9\"");
    must(f.con, "CREATE TABLE \"\u00c9\".main.u AS SELECT 1 AS x");
    CHECK(classify(f.con, "\u00c9.U", false) == Named::table);
    CHECK(classify(f.con, "\u00e9.u", false) == Named::file);
}

TEST_CASE("a file DuckDB reads by its content", "[strings]") {
    Fixture f;
    const Folder folder;
    const auto tsv = (folder.path / "data.tsv").string();
    std::ofstream(tsv) << "a\tb\n1\t2\n3\t4\n";
    CHECK(classify(f.con, tsv, false) == Named::file);
    CHECK(rows_of(f.con, tsv) == 2);
    const auto parquet = (folder.path / "pq.parquet").string();
    must(f.con, "COPY (SELECT range AS x FROM range(7)) TO '" + parquet + "' (FORMAT parquet)");
    const auto bare = (folder.path / "no_suffix").string();
    std::filesystem::copy_file(parquet, bare);
    CHECK(rows_of(f.con, parquet) == 7);
    // DuckDB does not sniff a file's content for FROM '...': a Parquet file
    // without its suffix is DuckDB's refusal, not read as something else.
    CHECK(classify(f.con, bare, false) == Named::file);
    const auto refused = f.con.Query("SELECT count(*) FROM " + from_sql(Named::file, bare));
    REQUIRE(refused->HasError());
    CHECK_THAT(refused->GetError(), Catch::Matchers::ContainsSubstring("read_parquet"));
}

TEST_CASE("a file nothing matches is refused when read", "[strings]") {
    Fixture f;
    const auto missing = (std::filesystem::temp_directory_path() / "sqlearn_no_such.csv").string();
    CHECK(classify(f.con, missing, false) == Named::file);
    CHECK_THROWS_WITH(file_key(f.con, missing),
                      Catch::Matchers::ContainsSubstring("No file matches"));
}

TEST_CASE("any text is classified or refused, never a crash", "[strings]") {
    Fixture f;
    must(f.con, "CREATE TABLE t AS SELECT 1 AS x");
    rc::prop("classify answers a kind, from_sql a string", [&] {
        const std::vector<std::string> pieces = {"t",      ".",   "'",    "\"",   " ",  "main",
                                                 "memory", "://", "s3",   "file", "\\", "%",
                                                 "*",      "\n",  "temp", "a",    "é",  "--"};
        const auto parts =
            *rc::gen::container<std::vector<std::string>>(rc::gen::elementOf(pieces));
        std::string text;
        for (const auto &part : parts) {
            text += part;
        }
        const auto is_path = *rc::gen::arbitrary<bool>();
        std::optional<Named> kind;
        try {
            kind = classify(f.con, text, is_path);
        } catch (const UserError &error) {
            RC_ASSERT(!error.message().empty()); // refused, with a message
        }
        if (kind) {
            RC_ASSERT(kind == Named::table || kind == Named::file || kind == Named::remote_file);
            RC_ASSERT(text.empty() || !from_sql(f.con, *kind, text).empty());
        }
    });
}

TEST_CASE("a remote file is keyed by its content", "[strings]") {
    // No network: a local path driven through the remote branch, which
    // reads it as DuckDB reads any URL, FROM '<text>'.
    Fixture f;
    const Folder folder;
    const auto file = (folder.path / "remote.csv").string();
    std::ofstream(file) << "x\n1\n2\n";
    const auto named = key_named(f.con, Named::remote_file, file, false, false);
    REQUIRE(named.content.has_value());
    CHECK(named.files.empty());
    CHECK_FALSE(named.table.has_value());
    const auto first = content_of(named);
    CHECK(first.rows == 2);
    CHECK(first.schema.size() == 1);
    CHECK(content_of(key_named(f.con, Named::remote_file, file, false, false)).hash == first.hash);
    std::ofstream(file) << "x\n1\n3\n";
    const auto second = content_of(key_named(f.con, Named::remote_file, file, false, false));
    CHECK(second.rows == 2);
    CHECK(second.hash != first.hash);
}

TEST_CASE("a local file is keyed by its stat, a table by its content", "[strings]") {
    Fixture f;
    const Folder folder;
    const auto file = (folder.path / "local.csv").string();
    std::ofstream(file) << "x\n1\n";
    const auto local = key_named(f.con, Named::file, file, true, false);
    CHECK(local.files.size() == 1);
    CHECK_FALSE(local.content.has_value());
    must(f.con, "CREATE TABLE t AS SELECT 1 AS x");
    const auto table = key_named(f.con, Named::table, "t", false, false);
    CHECK(content_of(table).rows == 1);
    CHECK_FALSE(table.table.has_value()); // an in-memory database has no file
    CHECK_THROWS_WITH(key_named(f.con, Named::file, "nowhere", false, false),
                      Catch::Matchers::ContainsSubstring(
                          "'nowhere' is not a file or a table on the connection."));
    CHECK_THROWS_WITH(key_named(f.con, Named::file, "nowhere", true, false),
                      Catch::Matchers::ContainsSubstring("No file matches"));
}
