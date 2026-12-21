/// @file
/// A model's predictions kept in DuckDB: each answer beside its row whatever
/// the user's settings, columns widened as a later batch needs, and the table
/// gone with what holds it.
#include "core/error.hpp"
#include "feed/predictions.hpp"
#include "feed/tables.hpp"

#include "duckdb/common/allocator.hpp"
#include "duckdb/common/enums/memory_tag.hpp" // IWYU pragma: keep
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/optional_ptr.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp" // IWYU pragma: keep
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/value.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/common/weak_ptr_ipp.hpp"
#include "duckdb/function/replacement_scan.hpp"
#include "duckdb/main/client_context.hpp" // IWYU pragma: keep
#include "duckdb/main/config.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/tableref.hpp" // IWYU pragma: keep
#include "duckdb/parser/tableref/column_data_ref.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <catch2/catch_translate_exception.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <array>
#include <atomic>
#include <chrono>
#include <cstddef> // IWYU pragma: keep
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <format>
#include <memory>
#include <span> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>

namespace {

using sq::core::UserError;
using sq::feed::Predictions;
using Rows = duckdb::ColumnDataCollection;
using Names = std::vector<std::string>;

constexpr const char *method = "LogisticRegression.predict";

/// Run a statement that must work, and return its result.
duckdb::unique_ptr<duckdb::QueryResult> run(duckdb::Connection &con, const std::string &sql) {
    auto result = con.Query(sql);
    INFO(sql);
    INFO((result->HasError() ? result->GetError() : ""));
    REQUIRE(!result->HasError());
    return result;
}

/// Return every value of a query as text, a row a line.
std::string shown(duckdb::Connection &con, const std::string &sql) {
    std::string text;
    const auto result = run(con, sql);
    const auto rows = result->Collection().GetRows();
    for (std::size_t row = 0; row < rows.size(); ++row) {
        for (std::size_t column = 0; column < result->ColumnCount(); ++column) {
            text += (column == 0 ? "" : "|") + rows.GetValue(column, row).ToString();
        }
        text += '\n';
    }
    return text;
}

/// Return the first value of a query.
std::int64_t number(duckdb::Connection &con, const std::string &sql) {
    return run(con, sql)->Collection().GetRows().GetValue(0, 0).GetValue<std::int64_t>();
}

/// A user's DuckDB, a connection of theirs, and predictions kept in it.
struct Fixture {
    duckdb::DuckDB db{nullptr};
    duckdb::Connection con{db};

    /// Return a query's rows, held.
    std::unique_ptr<Rows> held(const std::string &sql) {
        const auto result = run(con, sql);
        auto rows =
            std::make_unique<Rows>(duckdb::Allocator::DefaultAllocator(), result->GetTypes());
        rows->Append(result->Collection());
        return rows;
    }

    /// Keep a batch: its answers a query, its rows numbered from `first`.
    void append(Predictions &kept, const std::string &answers, std::size_t first,
                const Names &outputs = {"prediction"}) {
        const auto count = number(con, "SELECT count(*) FROM (" + answers + ")");
        const auto rows = held(
            std::format("SELECT i + {0}, i + {0} FROM range({1}) t(i) ORDER BY i", first, count));
        kept.append(*rows, "(" + answers + ")", outputs);
    }

    /// Return how many tables the private database holds.
    std::int64_t tables() {
        return number(con, "SELECT count(*) FROM duckdb_tables() WHERE database_name = "
                           "'__sqlearn_feed'");
    }

    /// Return the predictions kept, and their type, by row.
    std::string answers(const Predictions &kept) {
        return shown(con, "SELECT any_value(typeof(prediction)) FROM " + kept.table()) +
               shown(con, "SELECT prediction FROM " + kept.table() + " ORDER BY __sqlearn_row ASC");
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

/// Return a folder of the test's own, not made.
std::filesystem::path temporary(const char *name) {
    const char *given = std::getenv("TEST_TMPDIR"); // NOLINT(concurrency-mt-unsafe)
    return (given != nullptr ? std::filesystem::path(given)
                             : std::filesystem::temp_directory_path()) /
           name;
}

/// Collections the test's connections read by name, as duckdb-python's source
/// registry gives them.
struct Registered : duckdb::ReplacementScanData {
    std::shared_ptr<Rows> rows;
};

duckdb::unique_ptr<duckdb::TableRef>
find_registered(duckdb::ClientContext & /*context*/, duckdb::ReplacementScanInput &input,
                duckdb::optional_ptr<duckdb::ReplacementScanData> data) {
    if (input.table_name != "registered") {
        return nullptr;
    }
    return duckdb::make_uniq<duckdb::ColumnDataRef>(
        *dynamic_cast<Registered &>(*data).rows,
        duckdb::vector<duckdb::Identifier>{duckdb::Identifier("prediction")});
}

/// Keep five batches that all answer `model`, and return what was kept: how
/// many, the least and the greatest; or what was refused.
std::string kept_alone(duckdb::DatabaseInstance &instance, Rows &rows, std::size_t model) {
    constexpr std::size_t batches = 5;
    try {
        Predictions kept(instance, method);
        const auto source =
            std::format("(SELECT {} AS prediction FROM range({}))", model, rows.Count());
        for (std::size_t batch = 0; batch < batches; ++batch) {
            kept.append(rows, source, Names{"prediction"});
        }
        const auto result = kept.connection().Query(
            "SELECT concat_ws(' ', count(*), min(prediction), max(prediction)) FROM " +
            kept.table());
        return result->HasError() ? result->GetError()
                                  : result->Collection().GetRows().GetValue(0, 0).ToString();
    } catch (const UserError &error) {
        return error.message();
    }
}

} // namespace

// What an error nobody expected says in full.
CATCH_TRANSLATE_EXCEPTION(const sq::core::Error &error) {
    return std::string(error.what()) + " Why: " + error.why();
}
CATCH_TRANSLATE_EXCEPTION(const UserError &error) {
    return error.message();
}

TEST_CASE("each prediction stays beside its row whatever the user's settings", "[predictions]") {
    // Large enough for every thread to have a part: copied without a position,
    // most of these rows move.
    constexpr std::size_t many = 1'000'000;
    for (const bool optimizer : {true, false}) {
        for (const std::size_t count : std::array<std::size_t, 3>{1, 65'536, many}) {
            Fixture f;
            run(f.con, "SET threads = 8");
            run(f.con, "CREATE TABLE answers AS SELECT i * 3 AS prediction FROM range(" +
                           std::to_string(count) + ") t(i) ORDER BY i ASC");
            run(f.con, "CREATE VIEW seen AS SELECT prediction FROM answers");
            run(f.con,
                "CREATE VIEW joined AS SELECT prediction FROM answers WHERE prediction < 30000"
                " UNION ALL SELECT prediction FROM answers WHERE prediction >= 30000");
            auto registered = duckdb::make_uniq<Registered>();
            registered->rows = f.held("SELECT prediction FROM answers");
            // The caller's numbers are in an order of their own, and the rows
            // are held out of the order they are counted in.
            const auto rows = f.held(
                std::format("SELECT {0} - i, i FROM range({0}) t(i) ORDER BY hash(i)", count));
            duckdb::DBConfig::GetConfig(*f.db.instance)
                .replacement_scans.emplace_back(find_registered, std::move(registered));
            run(f.con, "SET GLOBAL preserve_insertion_order = false");
            run(f.con, "SET GLOBAL default_order = 'DESC'");
            if (!optimizer) {
                run(f.con, "SET GLOBAL enable_optimizer = false");
            }
            for (const std::string source : {"answers", "seen", "joined", "registered"}) {
                INFO(source << " of " << count << (optimizer ? "" : ", not optimised"));
                Predictions kept(*f.db.instance, method);
                kept.append(*rows, source, Names{"prediction"});
                CHECK(number(f.con, "SELECT count(*) FROM " + kept.table()) ==
                      static_cast<std::int64_t>(count));
                CHECK(number(f.con, std::format("SELECT count(*) FROM {} WHERE prediction IS "
                                                "DISTINCT FROM ({} - __sqlearn_row) * 3",
                                                kept.table(), count)) == 0);
            }
        }
    }
}

TEST_CASE("batches of any size keep every prediction beside its row", "[predictions]") {
    Fixture f;
    run(f.con, "SET GLOBAL preserve_insertion_order = false");
    rc::prop("the table holds each row once, with its own answer", [&f] {
        const auto sizes = *rc::gen::resize(12, rc::gen::container<std::vector<std::size_t>>(
                                                    rc::gen::inRange<std::size_t>(0, 5000)));
        Predictions kept(*f.db.instance, method);
        std::size_t first = 0;
        for (const std::size_t size : sizes) {
            f.append(kept,
                     std::format("SELECT i * 7 AS prediction FROM range({}, {}) t(i)", first,
                                 first + size),
                     first);
            first += size;
        }
        if (!sizes.empty()) {
            RC_ASSERT(number(f.con, "SELECT count(DISTINCT __sqlearn_row) FROM " + kept.table()) ==
                      static_cast<std::int64_t>(first));
            RC_ASSERT(number(f.con, "SELECT count(*) FROM " + kept.table() +
                                        " WHERE prediction IS DISTINCT FROM __sqlearn_row * 7") ==
                      0);
        }
    });
}

TEST_CASE("a column widens to hold a later batch, the earlier rows kept", "[predictions]") {
    struct Case {
        std::string earlier;
        std::string later;
        std::string kept; ///< the type, then each value
    };
    const std::vector<Case> cases{
        {"1::BIGINT", "0.5::DOUBLE", "DOUBLE\n1.0\n0.5\n"},
        {"0.5::DOUBLE", "1::BIGINT", "DOUBLE\n0.5\n1.0\n"},
        {"9007199254740992::BIGINT", "0.5::DOUBLE", "DOUBLE\n9007199254740992.0\n0.5\n"},
        // As DuckDB's UNION ALL: past 2^53 a DOUBLE holds the nearest number.
        {"9007199254740993::BIGINT", "0.5::DOUBLE", "DOUBLE\n9007199254740992.0\n0.5\n"},
        {"9223372036854775807::BIGINT", "18446744073709551615::UBIGINT",
         "HUGEINT\n9223372036854775807\n18446744073709551615\n"},
        {"170141183460469231731687303715884105727::HUGEINT", "1::TINYINT",
         "HUGEINT\n170141183460469231731687303715884105727\n1\n"},
        {"0.1::FLOAT", "0.1::DOUBLE", "DOUBLE\n0.10000000149011612\n0.1\n"},
        {"1.25::DECIMAL(5, 2)", "9223372036854775807::BIGINT",
         "DECIMAL(21,2)\n1.25\n9223372036854775807.00\n"},
        {"1.25::DECIMAL(5, 2)", "1.0625::DECIMAL(9, 4)", "DECIMAL(9,4)\n1.2500\n1.0625\n"},
        {"true", "7::BIGINT", "BIGINT\n1\n7\n"},
        {"true", "0.5::DOUBLE", "DOUBLE\n1.0\n0.5\n"},
        {"0.5::DOUBLE", "true", "DOUBLE\n0.5\n1.0\n"},
        {"true", "2.5::DECIMAL(5, 2)", "DECIMAL(5,2)\n1.00\n2.50\n"},
        {"DATE '2026-12-21'", "TIMESTAMP '2026-12-21 10:11:12.123456'",
         "TIMESTAMP\n2026-12-21 00:00:00\n2026-12-21 10:11:12.123456\n"},
        {"TIMESTAMP '2026-12-21 10:11:12.123456'", "TIMESTAMP_NS '2026-12-21 10:11:12.123456789'",
         "TIMESTAMP_NS\n2026-12-21 10:11:12.123456\n2026-12-21 10:11:12.123456789\n"},
        // Past 2^24 a FLOAT holds no whole number exactly.
        {"16777217::BIGINT", "0.5::FLOAT", "DOUBLE\n16777217.0\n0.5\n"},
        {"0.5::FLOAT", "16777217::BIGINT", "DOUBLE\n0.5\n16777217.0\n"},
        {"7::TINYINT", "0.5::FLOAT", "DOUBLE\n7.0\n0.5\n"},
        {"16777217.5::DECIMAL(9, 1)", "0.5::FLOAT", "DOUBLE\n16777217.5\n0.5\n"},
        {"0.5::FLOAT", "16777217.5::DECIMAL(9, 1)", "DOUBLE\n0.5\n16777217.5\n"},
        {"true", "0.5::FLOAT", "FLOAT\n1.0\n0.5\n"},
        {"0.5::FLOAT", "true", "FLOAT\n0.5\n1.0\n"},
        // 28 whole digits and 10 more fit a DECIMAL; 29 and 10 do not.
        {"1.25::DECIMAL(20, 10)", "3::DECIMAL(28, 0)",
         "DECIMAL(38,10)\n1.2500000000\n3.0000000000\n"},
        {"1.25::DECIMAL(20, 10)", "3::DECIMAL(29, 0)", "DOUBLE\n1.25\n3.0\n"},
        {"1.25::DECIMAL(10, 5)", "3::DECIMAL(38, 0)", "DOUBLE\n1.25\n3.0\n"},
        {"3::DECIMAL(38, 0)", "1.25::DECIMAL(10, 5)", "DOUBLE\n3.0\n1.25\n"},
        // A BIGNUM holds whole numbers alone.
        {"3::BIGNUM", "0.5::FLOAT", "DOUBLE\n3.0\n0.5\n"},
        {"0.5::FLOAT", "3::BIGNUM", "DOUBLE\n0.5\n3.0\n"},
        {"3::BIGNUM", "0.5::DOUBLE", "DOUBLE\n3.0\n0.5\n"},
        {"3::BIGNUM", "4::BIGINT", "BIGNUM\n3\n4\n"},
        {"'a'", "'a text longer than twelve bytes'",
         "VARCHAR\na\na text longer than twelve bytes\n"},
        {"'a'::ENUM('a')", "'b'::ENUM('b', 'c')", "VARCHAR\na\nb\n"},
    };
    Fixture f;
    for (const Case &one : cases) {
        INFO(one.earlier << " then " << one.later);
        Predictions kept(*f.db.instance, method);
        f.append(kept, "SELECT " + one.earlier + " AS prediction", 0);
        f.append(kept, "SELECT " + one.later + " AS prediction", 1);
        CHECK(f.answers(kept) == one.kept);
    }
}

TEST_CASE("three batches of three types are kept in the one that holds them all", "[predictions]") {
    Fixture f;
    struct Case {
        std::array<std::string, 3> batches;
        std::string type;
    };
    const std::vector<Case> cases{
        {{"7::TINYINT", "16777217::BIGINT", "0.5::FLOAT"}, "DOUBLE"},
        {{"16777217::BIGINT", "0.5::FLOAT", "7::TINYINT"}, "DOUBLE"},
        {{"0.5::FLOAT", "7::TINYINT", "16777217::BIGINT"}, "DOUBLE"},
        // Beside the first type alone the last would narrow the second.
        {{"7::TINYINT", "16777217::BIGINT", "300::SMALLINT"}, "BIGINT"},
    };
    for (const Case &one : cases) {
        INFO(one.batches.front() << ", " << one.batches.at(1) << ", " << one.batches.back());
        Predictions kept(*f.db.instance, method);
        std::string values;
        for (std::size_t at = 0; at < one.batches.size(); ++at) {
            f.append(kept, "SELECT " + one.batches.at(at) + " AS prediction", at);
            values += shown(f.con, "SELECT CAST(" + one.batches.at(at) + " AS " + one.type + ")");
        }
        CHECK(f.answers(kept) == one.type + "\n" + values);
    }
}

TEST_CASE("a batch of missing values alone fits any type", "[predictions]") {
    Fixture f;
    for (const std::string missing : {"NULL", "NULL::DOUBLE", "NULL::DATE", "NULL::VARCHAR"}) {
        for (const auto &[value, type, text] :
             std::vector<std::array<std::string, 3>>{{"'yes'", "VARCHAR", "yes"},
                                                     {"7::BIGINT", "BIGINT", "7"},
                                                     {"0.5::DOUBLE", "DOUBLE", "0.5"},
                                                     {"DATE '2026-12-21'", "DATE", "2026-12-21"}}) {
            INFO(missing << " and " << value);
            Predictions before(*f.db.instance, method);
            f.append(before, "SELECT " + missing + " AS prediction", 0);
            f.append(before, "SELECT " + value + " AS prediction", 1);
            CHECK(f.answers(before) == std::format("{}\nNULL\n{}\n", type, text));
            Predictions after(*f.db.instance, method);
            f.append(after, "SELECT " + value + " AS prediction", 0);
            f.append(after, "SELECT " + missing + " AS prediction", 1);
            f.append(after, "SELECT " + value + " AS prediction", 2);
            CHECK(f.answers(after) == std::format("{0}\n{1}\nNULL\n{1}\n", type, text));
        }
    }
}

TEST_CASE("predictions that share no type but text are refused, naming both", "[predictions]") {
    Fixture f;
    for (const auto &[earlier, later, types] : std::vector<std::array<std::string, 3>>{
             {"1::BIGINT", "'a'", "BIGINT for earlier rows and VARCHAR"},
             {"'a'", "1::BIGINT", "VARCHAR for earlier rows and BIGINT"},
             {"'a'", "0.5::DOUBLE", "VARCHAR for earlier rows and DOUBLE"},
             {"true", "'a'", "BOOLEAN for earlier rows and VARCHAR"},
             {"DATE '2026-12-21'", "'a'", "DATE for earlier rows and VARCHAR"},
             {"DATE '2026-12-21'", "1::BIGINT", "DATE for earlier rows and BIGINT"},
             // A zone given to a time without one would move it.
             {"TIMESTAMP '2026-12-21 10:11:12'", "TIMESTAMPTZ '2026-12-21 12:00:00+02'",
              "TIMESTAMP for earlier rows and TIMESTAMP WITH TIME ZONE"},
             {"TIMESTAMPTZ '2026-12-21 12:00:00+02'", "TIMESTAMP '2026-12-21 10:11:12'",
              "TIMESTAMP WITH TIME ZONE for earlier rows and TIMESTAMP"},
             {"TIMESTAMP_NS '2026-12-21 10:11:12'", "TIMESTAMPTZ '2026-12-21 12:00:00+02'",
              "TIMESTAMP_NS for earlier rows and TIMESTAMP WITH TIME ZONE"},
             {"DATE '2026-12-21'", "TIMESTAMPTZ '2026-12-21 12:00:00+02'",
              "DATE for earlier rows and TIMESTAMP WITH TIME ZONE"},
             {"TIME '10:11:12'", "TIMETZ '12:00:00+02'",
              "TIME for earlier rows and TIME WITH TIME ZONE"}}) {
        for (const std::string old : {"false", "true"}) {
            run(f.con, "SET GLOBAL old_implicit_casting = " + old);
            INFO(earlier << " then " << later << ", old casts " << old);
            Predictions kept(*f.db.instance, method);
            f.append(kept, "SELECT " + earlier + " AS prediction", 0);
            CHECK(f.tables() == 1);
            CHECK(refusal<UserError>([&] {
                      f.append(kept, "SELECT " + later + " AS prediction", 1);
                  }) == "LogisticRegression.predict returned " + types +
                            " for later ones, which share no type but text.");
            CHECK(f.tables() == 0);
        }
    }
}

TEST_CASE("the columns of probabilities widen apart", "[predictions]") {
    Fixture f;
    const Names outputs{std::string(sq::feed::proba_prefix) + "0",
                        std::string(sq::feed::proba_prefix) + "1"};
    Predictions kept(*f.db.instance, "LogisticRegression.predict_proba");
    CHECK(kept.outputs().empty());
    // By name, not by place: the source holds them the other way round.
    f.append(kept, "SELECT 1::BIGINT AS __sqlearn_proba_1, 2::INTEGER AS __sqlearn_proba_0", 0,
             outputs);
    f.append(kept, "SELECT 0.5::DOUBLE AS __sqlearn_proba_1, 3::INTEGER AS __sqlearn_proba_0", 1,
             outputs);
    CHECK(kept.outputs() == outputs);
    CHECK(shown(f.con, "SELECT *, typeof(COLUMNS('proba')) FROM " + kept.table() +
                           " ORDER BY __sqlearn_row ASC") ==
          "0|2|1.0|INTEGER|DOUBLE\n1|3|0.5|INTEGER|DOUBLE\n");
}

TEST_CASE("columns beside the rows are kept with them, of their own types", "[predictions]") {
    Fixture f;
    run(f.con, "CREATE SCHEMA own");
    run(f.con, "CREATE TYPE own.mood AS ENUM ('sad', 'ok', 'never')");
    run(f.con, "SET GLOBAL preserve_insertion_order = false");
    run(f.con, "SET threads = 8");
    constexpr std::size_t count = 200'000;
    run(f.con, std::format("CREATE TABLE t AS SELECT {0} - i AS given, "
                           "(CASE WHEN i % 2 = 0 THEN 'ok' ELSE 'sad' END)::own.mood AS m, "
                           "('N' || i) COLLATE NOCASE AS n, [i, NULL] AS l, i AS number "
                           "FROM range({0}) t(i)",
                           count));
    const Names front{"__sqlearn_row", "A name", "__sqlearn_front_0"};
    Predictions kept(*f.db.instance, method);
    for (const std::size_t batch : std::array<std::size_t, 2>{0, 1}) {
        // The rows held out of the order they are counted in.
        const auto rows = f.held(
            std::format("SELECT * FROM t WHERE number % 2 = {} ORDER BY hash(number) ASC", batch));
        kept.append(*rows,
                    std::format("(SELECT number * 3 AS prediction FROM t WHERE number % 2 = {} "
                                "ORDER BY number ASC)",
                                batch),
                    Names{"prediction"});
    }
    CHECK(kept.outputs() == Names{"prediction"});
    run(f.con, "SET default_order = 'DESC'");
    const auto sql = sq::feed::predictions_query(kept.table(), kept.outputs(), front);
    CHECK(shown(f.con, "DESCRIBE " + sql).contains("ENUM('sad', 'ok', 'never')"));
    // The collation is the column's still.
    CHECK(number(f.con, "SELECT count(*) FROM (" + sql + ") WHERE \"A name\" = 'n7'") == 1);
    CHECK(number(f.con, "SELECT count(*) FROM (" + sql +
                            ") WHERE \"A name\" <> 'N' || (prediction // 3) OR "
                            "__sqlearn_front_0[1] <> prediction // 3 OR "
                            "(__sqlearn_row = 'ok') <> (prediction % 2 = 0)") == 0);
    // Sorted by the rows' numbers, though a column handed back has their name.
    CHECK(shown(f.con, "SELECT prediction FROM (" + sql + ") LIMIT 2") ==
          std::format("{}\n{}\n", (count - 1) * 3, (count - 2) * 3));
}

TEST_CASE("a front asked twice, or of a prediction's name, is refused", "[predictions]") {
    CHECK_NOTHROW(sq::feed::refuse_front(Names{"a", "__sqlearn_proba_0"}, false));
    CHECK_NOTHROW(sq::feed::refuse_front(Names{"a", "prediction"}, true));
    CHECK(refusal<UserError>([] { sq::feed::refuse_front(Names{"a", "PREDICTION"}, false); }) ==
          "the column 'PREDICTION' cannot be handed back with the predictions.");
    CHECK(refusal<UserError>([] { sq::feed::refuse_front(Names{"__SQLEARN_Proba_7"}, true); }) ==
          "the column '__SQLEARN_Proba_7' cannot be handed back with the predictions.");
    CHECK(refusal<sq::core::Error>([] { sq::feed::refuse_front(Names{"a", "A"}, false); }) ==
          "sqlearn was asked to hand the column 'A' back twice");
}

TEST_CASE("another count of predictions than of rows is refused", "[predictions]") {
    Fixture f;
    for (const std::string count : {"0", "2", "4"}) {
        for (const bool first : {true, false}) {
            INFO(count << (first ? " in the first batch" : " in the second"));
            Predictions kept(*f.db.instance, method);
            if (!first) {
                f.append(kept, "SELECT 1 AS prediction", 0);
            }
            const auto rows = f.held("SELECT i, i FROM range(3) t(i)");
            CHECK(refusal<sq::core::Error>([&] {
                      kept.append(*rows, "(SELECT i AS prediction FROM range(" + count + ") t(i))",
                                  Names{"prediction"});
                  }) == "sqlearn was to keep " + count +
                            " predictions of LogisticRegression.predict for 3 rows");
            CHECK(f.tables() == 0);
        }
    }
}

TEST_CASE("a batch that fails leaves no table, and nothing is kept after it", "[predictions]") {
    Fixture f;
    Predictions kept(*f.db.instance, method);
    f.append(kept, "SELECT 170141183460469231731687303715884105727::HUGEINT AS prediction", 0);
    // Their common type, DECIMAL(38,2), cannot hold the earlier row.
    try {
        f.append(kept, "SELECT 1.25::DECIMAL(5, 2) AS prediction", 1);
        FAIL("the batch was kept");
    } catch (const UserError &error) {
        CHECK(std::string(error.what()) ==
              "DuckDB could not keep what LogisticRegression.predict returned.");
        CHECK_FALSE(error.why().empty());
        CHECK_FALSE(error.why().contains('\n'));
        CHECK(error.fix() == "make the model return one kind of value, one DuckDB can hold.");
    }
    CHECK(f.tables() == 0);
    CHECK_FALSE(kept.connection().HasActiveTransaction());
    CHECK_THROWS_AS(f.append(kept, "SELECT 1 AS prediction", 1), sq::core::PreconditionError);
    CHECK_THROWS_AS(kept.release(), sq::core::PreconditionError);
    // A source that fails part-way.
    Predictions other(*f.db.instance, method);
    f.append(other, "SELECT 1::BIGINT AS prediction", 0);
    const auto rows = f.held("SELECT i, i FROM range(100000) t(i)");
    CHECK_THROWS_AS(other.append(*rows,
                                 "(SELECT CASE WHEN i = 99999 THEN error('x') ELSE i END AS "
                                 "prediction FROM range(100000) t(i))",
                                 Names{"prediction"}),
                    UserError);
    CHECK(f.tables() == 0);
}

TEST_CASE("a failure that is not the model's does not blame it", "[predictions]") {
    const std::string fix = "mend what DuckDB names, then predict again.";
    Fixture f;
    const auto folder = temporary("sqlearn_predictions_attach");
    std::filesystem::create_directories(folder);
    const auto file = (folder / "taken.db").string();
    run(f.con, "ATTACH '" + file + "' AS made");
    run(f.con, "DETACH made");
    // The user has a database of the private one's name, read-only.
    run(f.con, "ATTACH '" + file + "' AS __sqlearn_feed (READ_ONLY)");
    try {
        const Predictions kept(*f.db.instance, method);
        FAIL("the database was attached");
    } catch (const UserError &error) {
        CHECK(std::string(error.what()) ==
              "DuckDB could not keep what LogisticRegression.predict returned.");
        CHECK(error.fix() == fix);
    }
    run(f.con, "DETACH __sqlearn_feed");
    // The answers' source fails by itself.
    Predictions kept(*f.db.instance, method);
    const auto rows = f.held("SELECT 1::BIGINT, 1::BIGINT");
    try {
        kept.append(*rows, "(SELECT error('x')::BIGINT AS prediction)", Names{"prediction"});
        FAIL("the batch was kept");
    } catch (const UserError &error) {
        CHECK(error.fix() == fix);
    }
}

TEST_CASE("predictions with no memory or disk left for them are refused as such", "[predictions]") {
    Fixture f;
    run(f.con, "SET threads = 1");
    run(f.con, "SET temp_directory = ''");
    Predictions kept(*f.db.instance, method);
    constexpr std::size_t count = 400'000;
    const auto rows = f.held(std::format("SELECT i, i FROM range({}) t(i)", count));
    run(f.con, "SET memory_limit = '16MB'");
    try {
        kept.append(*rows,
                    std::format("(SELECT md5(i::VARCHAR) || md5((i + 1)::VARCHAR) AS prediction "
                                "FROM range({}) t(i))",
                                count),
                    Names{"prediction"});
        FAIL("the batch was kept");
    } catch (const UserError &error) {
        CHECK(std::string(error.what()) ==
              "DuckDB ran out of memory while keeping what LogisticRegression.predict returned.");
        CHECK(error.why() == "DuckDB's memory_limit, or the disk space it may spill to, is too "
                             "small for the predictions.");
        CHECK(error.fix().starts_with("give DuckDB more memory with sq.set_config(memory=...), or "
                                      "predict fewer rows at a time. DuckDB says: "));
        CHECK_FALSE(error.fix().contains('\n'));
    }
    CHECK(f.tables() == 0);
}

TEST_CASE("an interrupt stops a batch and drops the table", "[predictions]") {
    Fixture f;
    Predictions kept(*f.db.instance, method);
    f.append(kept, "SELECT 1::BIGINT AS prediction", 0);
    const auto rows = f.held("SELECT 1::BIGINT, 1::BIGINT");
    std::atomic<bool> ended{false};
    constexpr std::chrono::milliseconds pause{5};
    std::thread stopper([&] {
        while (!ended) {
            kept.connection().Interrupt();
            std::this_thread::sleep_for(pause);
        }
    });
    bool interrupted = false;
    try {
        // Hours of work, were it not stopped.
        kept.append(*rows,
                    "(SELECT sum(a.i * b.i)::BIGINT AS prediction FROM range(10000000) a(i), "
                    "range(10000000) b(i))",
                    Names{"prediction"});
    } catch (const duckdb::InterruptException &) {
        interrupted = true;
    }
    ended = true;
    stopper.join();
    CHECK(interrupted);
    CHECK(f.tables() == 0);
}

TEST_CASE("the table goes with its predictions, or with what they gave it to", "[predictions]") {
    Fixture f;
    {
        Predictions kept(*f.db.instance, method);
        CHECK(f.tables() == 0);
        CHECK_THROWS_AS(kept.release(), sq::core::PreconditionError);
        f.append(kept, "SELECT 1 AS prediction", 0);
        CHECK(f.tables() == 1);
    }
    CHECK(f.tables() == 0);
    std::unique_ptr<sq::feed::FeedTable> table;
    {
        Predictions kept(*f.db.instance, method);
        f.append(kept, "SELECT 1 AS prediction", 0);
        table = kept.release();
        CHECK(table->name() == kept.table());
        CHECK_THROWS_AS(f.append(kept, "SELECT 1 AS prediction", 1), sq::core::PreconditionError);
    }
    CHECK(f.tables() == 1);
    CHECK(shown(f.con, "SELECT * FROM " + table->name()) == "0|1\n");
    // On a thread of its own, while a transaction of the user's reads it.
    run(f.con, "BEGIN");
    run(f.con, "SELECT * FROM " + table->name());
    std::thread([&table] { table.reset(); }).join();
    run(f.con, "COMMIT");
    CHECK(f.tables() == 0);
    // Nothing is left behind to drop.
    sq::feed::drop_pending();
    CHECK(f.tables() == 0);
}

TEST_CASE("the table goes whatever its connection is in the middle of", "[predictions]") {
    Fixture f;
    for (const std::string left :
         {"BEGIN; ALTER TABLE {} ALTER COLUMN prediction TYPE DOUBLE", "BEGIN; SELECT 1 FROM {}",
          "BEGIN; INSERT INTO {} VALUES (1, 1)"}) {
        INFO(left);
        {
            Predictions kept(*f.db.instance, method);
            f.append(kept, "SELECT 1::BIGINT AS prediction", 0);
            run(kept.connection(), std::vformat(left, std::make_format_args(kept.table())));
        }
        CHECK(f.tables() == 0);
    }
    {
        // An open result, read by nobody.
        Predictions kept(*f.db.instance, method);
        f.append(kept, "SELECT 1::BIGINT AS prediction", 0);
        const auto open =
            kept.connection().Submit("SELECT * FROM range(100000000), " + kept.table());
        REQUIRE(!open->HasError());
    }
    CHECK(f.tables() == 0);
}

TEST_CASE("predictions outlive the user's connections, and go with the instance", "[predictions]") {
    auto db = std::make_unique<duckdb::DuckDB>(nullptr);
    const duckdb::weak_ptr<duckdb::DatabaseInstance> instance = db->instance;
    std::unique_ptr<sq::feed::FeedTable> table;
    {
        Predictions kept(*db->instance, method);
        Rows rows(duckdb::Allocator::DefaultAllocator(),
                  {duckdb::LogicalType::BIGINT, duckdb::LogicalType::BIGINT});
        db.reset();
        kept.append(rows, "(SELECT 1 AS prediction WHERE false)", Names{"prediction"});
        CHECK(number(kept.connection(), "SELECT count(*) FROM " + kept.table()) == 0);
        table = kept.release();
        CHECK_FALSE(instance.expired());
    }
    // The table's hold does not keep it open.
    CHECK(instance.expired());
    table.reset();
}

TEST_CASE("predictions of two models at once do not meet", "[predictions]") {
    constexpr std::size_t models = 8;
    constexpr std::size_t rounds = 10;
    for (std::size_t round = 0; round < rounds; ++round) {
        // A new instance each time: the models attach the database at once.
        Fixture f;
        std::array<std::string, models> found;
        const auto rows = f.held("SELECT i, i FROM range(1000) t(i)");
        std::vector<std::thread> threads;
        threads.reserve(models);
        for (std::size_t model = 0; model < models; ++model) {
            threads.emplace_back(
                [&, model] { found.at(model) = kept_alone(*f.db.instance, *rows, model); });
        }
        for (std::thread &thread : threads) {
            thread.join();
        }
        for (std::size_t model = 0; model < models; ++model) {
            CHECK(found.at(model) == std::format("5000 {0} {0}", model));
        }
        CHECK(f.tables() == 0);
    }
}

TEST_CASE("the user's open transaction and settings are left as they are", "[predictions]") {
    Fixture f;
    run(f.con, "CREATE TABLE mine AS SELECT 1 AS a");
    const std::string settings = "SELECT name, value FROM duckdb_settings() ORDER BY name ASC";
    const auto before = shown(f.con, settings);
    const auto rows = f.held("SELECT 0, 0::BIGINT");
    run(f.con, "BEGIN");
    run(f.con, "INSERT INTO mine VALUES (2)");
    run(f.con, "ALTER TABLE mine ADD COLUMN b INTEGER");
    {
        // Neither waits for it.
        Predictions kept(*f.db.instance, method);
        kept.append(*rows, "(SELECT 1::BIGINT AS prediction)", Names{"prediction"});
        kept.append(*rows, "(SELECT 0.5::DOUBLE AS prediction)", Names{"prediction"});
        CHECK(number(kept.connection(), "SELECT count(*) FROM " + kept.table()) == 2);
    }
    CHECK(number(f.con, "SELECT count(*) FROM mine") == 2);
    run(f.con, "COMMIT");
    CHECK(shown(f.con, settings) == before);
    CHECK(shown(f.con, "SELECT current_database(), current_schema()") == "memory|main\n");
}

TEST_CASE("predictions larger than DuckDB's memory spill", "[predictions]") {
    // 16 batches of 65,536 rows, 96 bytes of text that does not compress and
    // the row's number each: about 110 MB, in 48 MB.
    constexpr std::size_t batches = 16;
    constexpr std::size_t size = 65'536;
    constexpr std::int64_t spilled = 30'000'000;
    const Names outputs{"prediction", "__sqlearn_proba_1"};
    Fixture f;
    const auto folder = temporary("sqlearn_predictions_spill");
    run(f.con, "SET threads = 2");
    run(f.con, "SET temp_directory = '" + folder.string() + "'");
    run(f.con, "SET max_temp_directory_size = '1GB'");
    run(f.con, "SET memory_limit = '48MB'");
    {
        Predictions kept(*f.db.instance, method);
        const auto answer = [](const std::string &row) {
            return std::format("md5({0}::VARCHAR) || md5(({0} + 1)::VARCHAR) || "
                               "md5(({0} + 2)::VARCHAR)",
                               row);
        };
        for (std::size_t batch = 0; batch < batches; ++batch) {
            // The last widens a column of every row, spilled or not.
            f.append(kept,
                     std::format("SELECT {} AS prediction, {} AS __sqlearn_proba_1 "
                                 "FROM range({}, {}) t(i)",
                                 answer("i"), batch + 1 < batches ? "i" : "i::DOUBLE", batch * size,
                                 (batch + 1) * size),
                     batch * size, outputs);
        }
        CHECK(number(f.con, "SELECT sum(size) FROM duckdb_temporary_files()") > spilled);
        CHECK(shown(f.con, "SELECT count(*), any_value(typeof(__sqlearn_proba_1)) FROM " +
                               kept.table()) == std::format("{}|DOUBLE\n", batches * size));
        CHECK(number(f.con, "SELECT count(*) FROM " + kept.table() + " WHERE prediction <> " +
                                answer("__sqlearn_row") +
                                " OR __sqlearn_proba_1 <> __sqlearn_row") == 0);
    }
    CHECK(f.tables() == 0);
}
