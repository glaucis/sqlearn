/// @file
/// The crash group's program on Windows (docs/specs/windows.md §4.5): an
/// unhandled exception or an abort after install() leaves a local report,
/// and what was there before still runs. Windows has no fork, so each crash
/// is a child process: the program starts itself again with the case's
/// name as Catch2's filter and SQ_CRASH_CHILD set, and the case's body runs
/// at once in the child. The scratch directory goes to the child in
/// SQ_CRASH_DIR. The cases tagged [dies] crash on purpose: under MSVC's
/// AddressSanitizer, whose runtime takes a fault before any filter, they
/// are left out (engine/CMakeLists.txt).
#include "core/version.hpp"
#include "crash/handler.hpp"

#include <catch2/catch_test_macros.hpp>
#include <catch2/interfaces/catch_interfaces_capture.hpp>
#include <cpptrace/basic.hpp>
#include <cpptrace/forward.hpp>

#include <windows.h>

#include <crtdbg.h>

#include <array>
#include <atomic>
#include <csignal>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <ios>
#include <sstream>
#include <string>
#include <string_view>
#include <system_error>
#include <vector>

namespace {

namespace fs = std::filesystem;

/// The exit code of a child whose body returned instead of crashing.
constexpr DWORD returned = 99;
/// The exit code the test's own previous filter leaves.
constexpr DWORD previous_code = 7;
/// The exit code of an access violation nothing handled.
constexpr DWORD access_violation = 0xC0000005;
/// The exit code of a stack overflow nothing handled.
constexpr DWORD stack_overflow = 0xC00000FD;
/// The exit code abort() leaves under MSVC's runtime.
constexpr DWORD aborted = 3;
/// The longest a child may take; a hung one fails its test.
constexpr DWORD child_milliseconds = 60'000;

/// Return the environment variable `name`, or empty.
/// @param name Its name.
/// @return Its value.
std::wstring variable(const wchar_t *name) {
    const DWORD needed = ::GetEnvironmentVariableW(name, nullptr, 0);
    if (needed == 0) {
        return {};
    }
    std::wstring value(needed, L'\0');
    const DWORD got = ::GetEnvironmentVariableW(name, value.data(), needed);
    value.resize(got < needed ? got : 0);
    return value;
}

/// Whether this process is a case's child.
/// @return True when SQ_CRASH_CHILD is set.
bool is_child() {
    return !variable(L"SQ_CRASH_CHILD").empty();
}

/// Keep Windows and the C runtime from opening a dialog for the crash: on a
/// runner a dialog waits for ever, and the job with it.
void quiet() {
    ::SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX);
    // The debug runtime's report functions; in the release runtime they are
    // macros of nothing, so they are named without the global scope.
    (void)_set_abort_behavior(0, _WRITE_ABORT_MSG | _CALL_REPORTFAULT);
    for (const int kind : {_CRT_WARN, _CRT_ERROR, _CRT_ASSERT}) {
        (void)kind; // read by nothing in the release runtime
        (void)_CrtSetReportMode(kind, _CRTDBG_MODE_FILE);
        (void)_CrtSetReportFile(kind, _CRTDBG_FILE_STDERR);
    }
}

/// A scratch directory, removed with everything in it at the end of a test;
/// in a child, the parent's, which the parent removes.
class ScratchDir {
public:
    /// Make a fresh, empty directory under the system's temporary one, or
    /// take the parent's in a child.
    ScratchDir() {
        if (is_child()) {
            path_ = fs::path(variable(L"SQ_CRASH_DIR"));
            owned_ = false;
            return;
        }
        static std::atomic<int> count{0};
        path_ = fs::temp_directory_path() / ("sq-crash-" + std::to_string(::GetCurrentProcessId()) +
                                             "-" + std::to_string(count++));
        fs::remove_all(path_);
        fs::create_directories(path_);
    }
    ScratchDir(const ScratchDir &) = delete;
    ScratchDir &operator=(const ScratchDir &) = delete;
    ScratchDir(ScratchDir &&) = delete;
    ScratchDir &operator=(ScratchDir &&) = delete;
    /// Remove the directory and its files, when this process made it.
    ~ScratchDir() {
        if (owned_) {
            std::error_code ignored;
            fs::remove_all(path_, ignored);
        }
    }
    /// The directory's path.
    /// @return It.
    [[nodiscard]] const fs::path &path() const { return path_; }

private:
    fs::path path_;
    bool owned_ = true;
};

/// How a child process ended.
struct Ending {
    DWORD pid = 0;         ///< The child's process id.
    DWORD code = returned; ///< Its exit code.
    bool finished = false; ///< False when it outlived child_milliseconds.
};

/// Run `body` in a child: in the parent, start this program again on the
/// running case alone, with `dir` for its scratch directory, and wait for
/// it; in the child, run `body` and end.
/// @param dir The case's scratch directory, or empty.
/// @param body What the child does; it should not return.
/// @return How the child ended.
template <typename Body> Ending in_child(const fs::path &dir, Body body) {
    if (is_child()) {
        quiet();
        body();
        ::ExitProcess(returned);
    }
    std::wstring program(32'768, L'\0');
    program.resize(
        ::GetModuleFileNameW(nullptr, program.data(), static_cast<DWORD>(program.size())));
    const std::string name = Catch::getResultCapture().getCurrentTestName();
    std::wstring command = L"\"" + program + L"\" \"";
    command += fs::path(name).wstring();
    command += L"\"";
    ::SetEnvironmentVariableW(L"SQ_CRASH_CHILD", L"1");
    ::SetEnvironmentVariableW(L"SQ_CRASH_DIR", dir.wstring().c_str());
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION child{};
    const BOOL started = ::CreateProcessW(nullptr, command.data(), nullptr, nullptr, FALSE, 0,
                                          nullptr, nullptr, &startup, &child);
    ::SetEnvironmentVariableW(L"SQ_CRASH_CHILD", nullptr);
    ::SetEnvironmentVariableW(L"SQ_CRASH_DIR", nullptr);
    Ending ending;
    if (started == 0) {
        return ending;
    }
    ending.pid = child.dwProcessId;
    if (::WaitForSingleObject(child.hProcess, child_milliseconds) == WAIT_OBJECT_0) {
        ending.finished = true;
        (void)::GetExitCodeProcess(child.hProcess, &ending.code);
    } else {
        (void)::TerminateProcess(child.hProcess, 1);
    }
    ::CloseHandle(child.hThread);
    ::CloseHandle(child.hProcess);
    return ending;
}

/// Write through a null pointer, which the compiler cannot see is null.
__declspec(noinline) void write_through_null() {
    static volatile std::uintptr_t zero = 0;
    // The crash under test: an address made from a number, then stored to.
    // NOLINTNEXTLINE(cppcoreguidelines-pro-type-reinterpret-cast,performance-no-int-to-ptr)
    auto *target = reinterpret_cast<volatile int *>(zero);
    *target = 1;
}

/// Never true: the recursion's way out, which the compiler cannot see is
/// never taken.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables): read through volatile
volatile bool stop_recursing = false;

/// The bytes each level of the recursion keeps on the stack.
constexpr std::size_t frame_bytes = 1024;

/// Call itself until the stack runs out.
/// @param depth How deep it is.
/// @return Never, in practice.
// NOLINTNEXTLINE(misc-no-recursion): the stack overflow under test
__declspec(noinline) std::size_t overflow_the_stack(std::size_t depth) {
    std::array<volatile char, frame_bytes> pad{};
    pad.at(depth % pad.size()) = 1;
    if (stop_recursing) {
        return depth;
    }
    return overflow_the_stack(depth + 1) + static_cast<unsigned char>(pad.at(0));
}

/// The test's own previous filter: it says so and ends the process.
/// @param info The exception.
/// @return Never.
LONG WINAPI previous_filter(EXCEPTION_POINTERS *info) {
    (void)info;
    ::ExitProcess(previous_code);
}

/// Return the reports a child left in `dir`: each named
/// sqlearn-crash-<pid>-<seconds>.txt.
/// @param dir The directory install() was given.
/// @param pid The child's process id.
/// @return Their paths.
std::vector<fs::path> reports(const fs::path &dir, DWORD pid) {
    const std::string prefix = "sqlearn-crash-" + std::to_string(pid) + "-";
    std::vector<fs::path> found;
    std::error_code error;
    for (const auto &entry : fs::directory_iterator(dir, error)) {
        const std::string name = entry.path().filename().string();
        if (name.starts_with(prefix) && name.ends_with(".txt")) {
            found.push_back(entry.path());
        }
    }
    return found;
}

/// Read the one report a crashed child left in `dir`.
/// @param dir The directory install() was given.
/// @param pid The child's process id.
/// @return The report's text, empty when there is not exactly one report.
std::string report(const fs::path &dir, DWORD pid) {
    const auto found = reports(dir, pid);
    if (found.size() != 1) {
        return {};
    }
    std::ifstream in(found.front(), std::ios::binary);
    std::ostringstream text;
    text << in.rdbuf();
    return text.str();
}

/// Return the addresses of a report's stack: each line "#<n> 0x<address>".
/// @param text The report.
/// @return Its frames' addresses.
std::vector<cpptrace::frame_ptr> stack(const std::string &text) {
    std::vector<cpptrace::frame_ptr> frames;
    std::istringstream lines(text);
    for (std::string line; std::getline(lines, line);) {
        const auto at = line.find(" 0x");
        if (!line.starts_with('#') || at == std::string::npos) {
            continue;
        }
        std::istringstream hex(line.substr(at + 3));
        cpptrace::frame_ptr address = 0;
        if (hex >> std::hex >> address) {
            frames.push_back(address);
        }
    }
    return frames;
}

/// Return whether one of `frames`' names, resolved in this process,
/// contains `part`: the child ran this same program, loaded at the same
/// address while the parent has it loaded.
/// @param frames Addresses from a child's report.
/// @param part What to look for.
/// @return True when one does.
bool any_named(const std::vector<cpptrace::frame_ptr> &frames, std::string_view part) {
    cpptrace::raw_trace raw;
    raw.frames = frames;
    for (const auto &frame : raw.resolve().frames) {
        if (frame.symbol.find(part) != std::string::npos) {
            return true;
        }
    }
    return false;
}

} // namespace

TEST_CASE("a null write leaves a report and ends the process by the exception", "[crash][dies]") {
    const ScratchDir dir;
    const auto ending = in_child(dir.path(), [&] {
        if (sq::crash::install(dir.path())) {
            write_through_null();
        }
    });
    REQUIRE(ending.finished);
    CHECK(ending.code == access_violation);
    const std::string text = report(dir.path(), ending.pid);
    REQUIRE_FALSE(text.empty());
    CHECK(text.find("exception: EXCEPTION_ACCESS_VIOLATION (0xc0000005)\n") != std::string::npos);
    CHECK(text.find("fault address: 0x0\n") != std::string::npos);
    CHECK(text.find("pid: " + std::to_string(ending.pid) + "\n") != std::string::npos);
    CHECK(text.find("build: " + sq::core::describe(sq::core::build_identity()) + "\n") !=
          std::string::npos);
    CHECK(text.ends_with("end of report\n"));
    CHECK(any_named(stack(text), "write_through_null"));
}

TEST_CASE("a stack overflow on the installing thread leaves a whole report", "[crash][dies]") {
    const ScratchDir dir;
    const auto ending = in_child(dir.path(), [&] {
        if (sq::crash::install(dir.path())) {
            (void)overflow_the_stack(0);
        }
    });
    REQUIRE(ending.finished);
    CHECK(ending.code == stack_overflow);
    const std::string text = report(dir.path(), ending.pid);
    REQUIRE_FALSE(text.empty());
    CHECK(text.find("exception: EXCEPTION_STACK_OVERFLOW (0xc00000fd)\n") != std::string::npos);
    CHECK(text.ends_with("end of report\n"));
}

TEST_CASE("the filter that was there before runs after the report", "[crash][dies]") {
    const ScratchDir dir;
    const auto ending = in_child(dir.path(), [&] {
        (void)::SetUnhandledExceptionFilter(previous_filter);
        if (sq::crash::install(dir.path())) {
            write_through_null();
        }
    });
    REQUIRE(ending.finished);
    CHECK(ending.code == previous_code);
    CHECK_FALSE(report(dir.path(), ending.pid).empty());
}

TEST_CASE("an abort leaves a report naming SIGABRT and still aborts", "[crash][dies]") {
    const ScratchDir dir;
    const auto ending = in_child(dir.path(), [&] {
        if (sq::crash::install(dir.path())) {
            std::abort();
        }
    });
    REQUIRE(ending.finished);
    CHECK(ending.code == aborted);
    const std::string text = report(dir.path(), ending.pid);
    REQUIRE_FALSE(text.empty());
    CHECK(text.find("signal: SIGABRT (" + std::to_string(SIGABRT) + ")\n") != std::string::npos);
    CHECK(text.ends_with("end of report\n"));
}

TEST_CASE("install refuses a directory it cannot create and leaves the filter", "[crash]") {
    const ScratchDir dir;
    const auto file = dir.path() / "a-file";
    if (!is_child()) {
        std::ofstream(file) << "not a directory\n";
    }
    const auto ending = in_child(dir.path(), [&] {
        (void)::SetUnhandledExceptionFilter(previous_filter);
        const bool installed = sq::crash::install(file / "below");
        const LPTOP_LEVEL_EXCEPTION_FILTER now = ::SetUnhandledExceptionFilter(nullptr);
        ::ExitProcess(!installed && now == previous_filter ? 0 : 1);
    });
    REQUIRE(ending.finished);
    CHECK(ending.code == 0);
}

TEST_CASE("install creates the report directory when it is missing", "[crash]") {
    const ScratchDir dir;
    const auto below = dir.path() / "a" / "b";
    const auto ending = in_child(dir.path(), [&] {
        // A second install changes nothing and says it is installed.
        ::ExitProcess(sq::crash::install(below) && sq::crash::install(below) ? 0 : 1);
    });
    REQUIRE(ending.finished);
    CHECK(ending.code == 0);
    CHECK(fs::is_directory(below));
}

TEST_CASE("install_default puts the reports under the local application data", "[crash]") {
    const ScratchDir dir;
    const auto ending = in_child(dir.path(), [&] {
        ::SetEnvironmentVariableW(L"LOCALAPPDATA", dir.path().wstring().c_str());
        ::ExitProcess(sq::crash::install_default() ? 0 : 1);
    });
    REQUIRE(ending.finished);
    CHECK(ending.code == 0);
    CHECK(fs::is_directory(dir.path() / "sqlearn" / "CrashReports"));
}

TEST_CASE("install_default installs nothing without a local application data", "[crash]") {
    const auto ending = in_child({}, [&] {
        ::SetEnvironmentVariableW(L"LOCALAPPDATA", nullptr);
        ::ExitProcess(sq::crash::install_default() ? 1 : 0);
    });
    REQUIRE(ending.finished);
    CHECK(ending.code == 0);
}
