/// @file
/// The memory sizes DuckDB reads and the memory limit of a connection.
#include "session/session.hpp"

#include "core/error.hpp"
#include "memory/memory.hpp"

#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <cstdint>
// std::default_delete, the deleter of a DuckDB: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <vector>

namespace {

using sq::core::UserError;
using sq::session::memory_limit;
using sq::session::parse_size;
using sq::session::set_memory_limit;

constexpr std::uint64_t giga = 1'000'000'000;

/// The old text of a size that is not a size, for `text`.
std::string refusal(const std::string &text) {
    return "'" + text +
           "' is not a size. Why: A memory size is a number of bytes or a number with a unit "
           "DuckDB reads. Fix: Pass bytes (8_000_000_000) or a string such as '8GB' or '512MiB' "
           "(KB, MB, GB, TB in powers of 1000; KiB, MiB, GiB, TiB in powers of 1024).";
}

} // namespace

TEST_CASE("a size DuckDB reads is its bytes", "[session]") {
    CHECK(parse_size("8GB") == 8 * giga);
    CHECK(parse_size("1 KiB") == 1024);
    CHECK(parse_size("512MiB") == 512ULL * 1024 * 1024);
    CHECK(parse_size("61.0 MiB") == 63963136);
    CHECK(parse_size("2 gigabytes") == 2 * giga);
}

TEST_CASE("what is not a size is refused", "[session]") {
    for (const std::string text : {"0GB", "8 XB", "", "-1GB", "none", "null", "GB"}) {
        CAPTURE(text);
        try {
            static_cast<void>(parse_size(text));
            FAIL("no refusal");
        } catch (const UserError &error) {
            CHECK(error.message() == refusal(text));
        }
    }
}

TEST_CASE("a connection's limit reads back as set", "[session]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    set_memory_limit(con, giga);
    const auto read = memory_limit(*con.context);
    CHECK(read >= giga);
    CHECK(read <= giga + giga / 100);
}

TEST_CASE("a connection without a limit reads as unlimited", "[session]") {
    duckdb::DuckDB db(nullptr);
    duckdb::Connection con(db);
    REQUIRE(con.Query("SET memory_limit = '-1'")->HasError() == false);
    CHECK(memory_limit(*con.context) == sq::memory::unlimited);
}

TEST_CASE("any text is a size or a refusal", "[session]") {
    rc::prop("parse_size answers over 0 or refuses with a UserError", [] {
        const std::vector<std::string> pieces = {"0",  "1",   "8",    "512",  ".",    "5",     "e",
                                                 "E",  "-",   " ",    "\t",   "k",    "KB",    "MB",
                                                 "gb", "GiB", "TiB",  "b",    "byte", "bytes", "B",
                                                 "%",  "x",   "none", "null", "XB",   "+"};
        const auto text =
            *rc::gen::map(rc::gen::container<std::vector<std::string>>(rc::gen::elementOf(pieces)),
                          [](const std::vector<std::string> &parts) {
                              std::string joined;
                              for (const auto &part : parts) {
                                  joined += part;
                              }
                              return joined;
                          });
        try {
            RC_ASSERT(parse_size(text) > 0);
        } catch (const UserError &error) {
            RC_ASSERT(error.message() == refusal(text));
        }
    });
}
