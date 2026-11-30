/// @file
/// Where crash reports go on each system (crash/handler.hpp's
/// report_directory): a pure choice of path, tested on every platform.
#include "crash/handler.hpp"

#include <catch2/catch_test_macros.hpp>

#include <filesystem>
#include <optional>
#include <string>
#include <string_view>

namespace {

namespace fs = std::filesystem;
using sq::crash::report_directory;
using sq::crash::System;

/// An absolute path on the system the test runs on, for the Windows cases:
/// what is absolute differs (C:/ on Windows, / elsewhere).
fs::path absolute(const char *tail) {
    return fs::temp_directory_path() / tail;
}

} // namespace

TEST_CASE("the report directory on macOS is the user's logs", "[crash]") {
    CHECK(report_directory("/home/a", "", {}, System::macos) ==
          fs::path("/home/a/Library/Logs/sqlearn"));
    CHECK(report_directory("/home/a", "/state", {}, System::macos) ==
          fs::path("/home/a/Library/Logs/sqlearn"));
    CHECK_FALSE(report_directory("", "", {}, System::macos).has_value());
}

TEST_CASE("the report directory elsewhere is XDG's state directory", "[crash]") {
    // An absolute XDG_STATE_HOME on the system the test runs on: "/state"
    // has no drive on Windows, so is not absolute there.
    const std::string state = absolute("state").string();
    CHECK(report_directory("/home/a", state, {}, System::other) == fs::path(state) / "sqlearn");
    CHECK(report_directory("/home/a", "", {}, System::other) ==
          fs::path("/home/a/.local/state/sqlearn"));
    // XDG's rule: a relative XDG_STATE_HOME is invalid and is ignored.
    CHECK(report_directory("/home/a", "rel", {}, System::other) ==
          fs::path("/home/a/.local/state/sqlearn"));
    CHECK_FALSE(report_directory("", "", {}, System::other).has_value());
    CHECK(report_directory("", state, {}, System::other) == fs::path(state) / "sqlearn");
}

TEST_CASE("the report directory on Windows is under the local application data", "[crash]") {
    const fs::path local = absolute("Local");
    CHECK(report_directory("", "", local, System::windows) == local / "sqlearn" / "CrashReports");
    // HOME and XDG_STATE_HOME mean nothing there.
    CHECK(report_directory("/home/a", "/state", local, System::windows) ==
          local / "sqlearn" / "CrashReports");
}

TEST_CASE("the report directory on Windows needs an absolute local application data", "[crash]") {
    CHECK_FALSE(report_directory("/home/a", "", {}, System::windows).has_value());
    CHECK_FALSE(report_directory("", "", fs::path("rel"), System::windows).has_value());
}
