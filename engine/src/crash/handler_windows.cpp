/// @file
/// The crash handler on Windows (docs/specs/windows.md §4.5). Windows has
/// no fatal signals: a crash is an exception nothing handled, which reaches
/// the process's unhandled exception filter, and abort() raises the C
/// runtime's SIGABRT. The handler is both, each chained to what it
/// replaced. Everything it reads is prepared by install(), in fixed
/// storage, so the filter allocates nothing: it calls CreateFileW,
/// WriteFile, CloseHandle, GetCurrentProcessId, GetSystemTimeAsFileTime
/// and the stack walk. The installing thread is guaranteed stack enough to
/// run it after a stack overflow.
#include "crash/handler.hpp"

#include "core/version.hpp"
#include "raw/fd_writer.hpp"
#include "raw/fixed_text.hpp"
#include "raw/images.hpp"
#include "raw/stack_walk.hpp"

#include <windows.h>

#include <array>
#include <atomic>
#include <csignal>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <mutex>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <system_error>

namespace sq::crash {

namespace {

namespace fs = std::filesystem;

/// The deepest stack a report prints.
constexpr std::size_t max_frames = 128;
/// The most images a report can name.
constexpr std::size_t max_images = 1024;
/// The longest directory path a report can go to, with its file's name.
constexpr std::size_t max_path = 1024;
/// Room for the file name after that prefix (see handler.cpp).
constexpr std::size_t max_name = 48;
/// The longest build line a report keeps whole.
constexpr std::size_t max_build = 512;
/// The room for the images' paths, copied at install.
constexpr std::size_t max_names = 262'144;
/// The stack Windows keeps for the installing thread's filter after a
/// stack overflow: the filter's frames, a CONTEXT and the walk fit.
constexpr ULONG overflow_stack = 65'536;
/// A C++ exception thrown by MSVC's runtime ("msc" in ASCII after 0xE0):
/// one nothing caught ends in std::terminate, which aborts, so the abort's
/// report is its report.
constexpr DWORD cpp_exception = 0xE06D7363;
/// The fail-fast code of a stack buffer overrun (/GS), and of a heap the
/// runtime found corrupt: ntstatus.h's, which windows.h leaves out.
constexpr DWORD stack_buffer_overrun = 0xC0000409;
/// See stack_buffer_overrun.
constexpr DWORD heap_corruption = 0xC0000374;

/// What the filter reads, prepared by install(). Trivially destructible.
struct State {
    raw::FixedText<max_path> prefix; ///< "<dir>\sqlearn-crash-", narrow, for the message.
    std::array<wchar_t, max_path> wide_prefix{};            ///< The same, as Windows' own path.
    std::size_t wide_length = 0;                            ///< Its length, without the NUL.
    raw::FixedText<max_build> build;                        ///< core::describe's line.
    std::array<raw::Image, max_images> images;              ///< The images at install.
    std::size_t image_count = 0;                            ///< How many of them.
    std::array<char, max_names> names{};                    ///< Their paths, copied.
    LPTOP_LEVEL_EXCEPTION_FILTER previous_filter = nullptr; ///< The filter before ours.
    void (*previous_abort)(int) = nullptr;                  ///< SIGABRT's handler before ours.
};

// NOLINTBEGIN(cppcoreguidelines-avoid-non-const-global-variables)
constinit State state{};
/// Set once the handlers are installed.
constinit std::atomic<bool> installed{false};
/// Set by the first crash to report, so a second writes nothing.
constinit std::atomic<bool> reporting{false};
// NOLINTEND(cppcoreguidelines-avoid-non-const-global-variables)

/// Return an exception code's name, or null for one not named here.
/// @param code The exception's code.
/// @return Its name in winnt.h.
const char *exception_name(DWORD code) noexcept {
    switch (code) {
    case EXCEPTION_ACCESS_VIOLATION:
        return "EXCEPTION_ACCESS_VIOLATION";
    case EXCEPTION_STACK_OVERFLOW:
        return "EXCEPTION_STACK_OVERFLOW";
    case EXCEPTION_ILLEGAL_INSTRUCTION:
        return "EXCEPTION_ILLEGAL_INSTRUCTION";
    case EXCEPTION_PRIV_INSTRUCTION:
        return "EXCEPTION_PRIV_INSTRUCTION";
    case EXCEPTION_INT_DIVIDE_BY_ZERO:
        return "EXCEPTION_INT_DIVIDE_BY_ZERO";
    case EXCEPTION_INT_OVERFLOW:
        return "EXCEPTION_INT_OVERFLOW";
    case EXCEPTION_IN_PAGE_ERROR:
        return "EXCEPTION_IN_PAGE_ERROR";
    case EXCEPTION_DATATYPE_MISALIGNMENT:
        return "EXCEPTION_DATATYPE_MISALIGNMENT";
    case EXCEPTION_ARRAY_BOUNDS_EXCEEDED:
        return "EXCEPTION_ARRAY_BOUNDS_EXCEEDED";
    case stack_buffer_overrun:
        return "STATUS_STACK_BUFFER_OVERRUN";
    case heap_corruption:
        return "STATUS_HEAP_CORRUPTION";
    default:
        return nullptr;
    }
}

/// Write `address` and the image it falls in, then end the line.
/// @param out The report.
/// @param address A code address.
void write_place(raw::FdWriter &out, std::uintptr_t address) noexcept {
    out.hex(address);
    const raw::Image *image =
        raw::image_of(std::span(state.images).first(state.image_count), address);
    if (image == nullptr) {
        out.text(" (in no image loaded when the handler was installed)\n");
        return;
    }
    out.text(" ").text(image->path != nullptr ? std::string_view(image->path) : "(the program)");
    out.text(" (load address ").hex(image->load).text(")\n");
}

/// Write the faulting instruction and the stack, innermost first.
/// @param out The report.
/// @param context The thread's context at the crash, or null.
void write_stack(raw::FdWriter &out, const CONTEXT *context) noexcept {
    out.text("symbolise an address with its module's map: just crash-report <report> --map "
             "<map>\n");
    if (const std::uintptr_t pc = raw::context_pc(context); pc != 0) {
        out.text("pc ");
        write_place(out, pc);
    }
    std::array<std::uintptr_t, max_frames> frames{};
    const std::size_t count = raw::walk_stack(context, frames);
    if (count == 0) {
        out.text("stack: none (no context to walk)\n");
        return;
    }
    out.text("stack, innermost first:\n");
    std::uintmax_t index = 0;
    for (const std::uintptr_t address : std::span(frames).first(count)) {
        out.text("#").decimal(index++).text(" ");
        write_place(out, address);
    }
}

/// The seconds since 1970, from the system's time: async-safe enough, it
/// reads the shared page.
/// @return Seconds since the Unix epoch.
std::uintmax_t unix_seconds() noexcept {
    FILETIME now{};
    ::GetSystemTimeAsFileTime(&now);
    const std::uint64_t ticks =
        (static_cast<std::uint64_t>(now.dwHighDateTime) << 32U) | now.dwLowDateTime;
    // FILETIME counts 100 ns from 1601; Unix seconds from 1970.
    constexpr std::uint64_t to_1970 = 116'444'736'000'000'000ULL;
    constexpr std::uint64_t per_second = 10'000'000ULL;
    return ticks < to_1970 ? 0 : (ticks - to_1970) / per_second;
}

/// Append `value`'s decimal digits to the wide path `path` after `length`.
/// @param path The path's room.
/// @param length Its length, moved past the digits.
/// @param value The number.
/// @return False when it does not fit.
bool append_wide(std::array<wchar_t, max_path + max_name> &path, std::size_t &length,
                 std::uintmax_t value) noexcept {
    raw::FixedText<24> digits;
    digits.append_number(value);
    for (const char c : digits.view()) {
        if (length + 1 >= path.size()) {
            return false;
        }
        path.at(length++) = static_cast<wchar_t>(c);
    }
    return true;
}

/// Write the report to `<dir>\sqlearn-crash-<pid>-<seconds>.txt` and say
/// where on standard error.
/// @param kind "exception" or "signal".
/// @param name The exception's or signal's name, or null.
/// @param code Its number.
/// @param fault The faulting address, for an access violation.
/// @param context The thread's context, or null.
void report(std::string_view kind, const char *name, std::uintmax_t code, std::uintptr_t fault,
            const CONTEXT *context) noexcept {
#if defined(SQ_CRASH_TEST_HOOKS)
    if (detail::fault_in_report != nullptr) {
        detail::fault_in_report();
    }
#endif
    const std::uintmax_t pid = ::GetCurrentProcessId();
    const std::uintmax_t seconds = unix_seconds();
    std::array<wchar_t, max_path + max_name> wide{};
    std::size_t length = state.wide_length;
    for (std::size_t i = 0; i < length; ++i) {
        wide.at(i) = state.wide_prefix.at(i);
    }
    constexpr std::wstring_view dash = L"-";
    constexpr std::wstring_view txt = L".txt";
    bool fits = append_wide(wide, length, pid);
    for (const wchar_t c : dash) {
        wide.at(length++) = c;
    }
    fits = fits && append_wide(wide, length, seconds);
    for (const wchar_t c : txt) {
        if (length + 1 >= wide.size()) {
            fits = false;
            break;
        }
        wide.at(length++) = c;
    }
    if (!fits) {
        return;
    }
    wide.at(length) = L'\0';
    HANDLE file = ::CreateFileW(wide.data(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                                FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) {
        return;
    }
    raw::FdWriter out(file);
#if defined(SQ_CRASH_TEST_HOOKS)
    if (detail::while_reporting != nullptr) {
        detail::while_reporting();
    }
#endif
    out.text("sqlearn crash report\n");
    out.text(kind).text(": ");
    if (name != nullptr) {
        out.text(name).text(" (");
        if (kind == "signal") {
            out.decimal(code);
        } else {
            out.hex(static_cast<std::uintptr_t>(code));
        }
        out.text(")\n");
    } else {
        out.hex(static_cast<std::uintptr_t>(code)).text("\n");
    }
    out.text("fault address: ").hex(fault).text("\n");
    out.text("pid: ").decimal(pid).text("\n");
    out.text("build: ").text(state.build.view()).text("\n");
    out.text("This file stays on this machine: sqlearn sends nothing anywhere.\n");
    out.text("The handler that was there before sqlearn's runs after this report and may\n"
             "have handled the crash: if the process went on, this was no crash.\n"
             "sqlearn's handler reports once a process.\n");
    write_stack(out, context);
    out.text("end of report\n");
    ::CloseHandle(file);
    if (out.ok()) {
        raw::FixedText<max_path + max_name> path;
        path.append(state.prefix.view())
            .append_number(pid)
            .append("-")
            .append_number(seconds)
            .append(".txt");
        raw::FdWriter(raw::standard_error())
            .text("sqlearn: ")
            .text(name != nullptr ? std::string_view(name) : std::string_view("an exception"))
            .text(" reached sqlearn's handler; a report is in ")
            .text(path.view())
            .text("\n");
    }
}

/// The unhandled exception filter: report once, then hand the exception to
/// the filter that was there before, or to Windows, which ends the process.
/// @param info The exception and the thread's context.
/// @return What the previous filter returns, else EXCEPTION_CONTINUE_SEARCH.
LONG WINAPI on_exception(EXCEPTION_POINTERS *info) {
    const EXCEPTION_RECORD *record = info != nullptr ? info->ExceptionRecord : nullptr;
    if (record != nullptr && record->ExceptionCode != cpp_exception && !reporting.exchange(true)) {
        // An access violation's second parameter is the address it touched.
        const std::uintptr_t fault =
            record->ExceptionCode == EXCEPTION_ACCESS_VIOLATION && record->NumberParameters >= 2
                ? static_cast<std::uintptr_t>(record->ExceptionInformation[1])
                : 0;
        report("exception", exception_name(record->ExceptionCode), record->ExceptionCode, fault,
               info->ContextRecord);
    }
    if (state.previous_filter != nullptr) {
        return state.previous_filter(info);
    }
    return EXCEPTION_CONTINUE_SEARCH;
}

/// The C runtime's SIGABRT handler: report once, then run the handler that
/// was there before. The runtime has put SIGABRT's default back before it
/// calls this; when this returns, abort() goes on and ends the process with
/// exit code 3.
/// @param signo SIGABRT.
void on_abort(int signo) {
    if (!reporting.exchange(true)) {
        CONTEXT context{};
        ::RtlCaptureContext(&context);
        report("signal", "SIGABRT", static_cast<std::uintmax_t>(signo), 0, &context);
    }
    void (*previous)(int) = state.previous_abort;
    if (previous != nullptr && previous != SIG_DFL && previous != SIG_IGN) {
        previous(signo);
    }
}

/// Serialises install().
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables): install()'s lock
std::mutex installing;

/// Fill the state the filter reads, for reports in `dir`.
/// @param dir The report directory, which this creates when missing.
/// @return False when it cannot be created or its path is too long.
/// @throws std::bad_alloc when the paths or the build's line cannot be made.
bool prepare(const fs::path &dir) {
    std::error_code error;
    const fs::path absolute = fs::absolute(dir, error);
    if (error) {
        return false;
    }
    fs::create_directories(absolute, error);
    if (error || !fs::is_directory(absolute, error)) {
        return false;
    }
    const fs::path prefix = absolute / "sqlearn-crash-";
    const std::wstring wide = prefix.wstring();
    if (wide.size() + 1 > state.wide_prefix.size()) {
        return false;
    }
    for (std::size_t i = 0; i < wide.size(); ++i) {
        state.wide_prefix.at(i) = wide[i];
    }
    state.wide_length = wide.size();
    state.prefix = {};
    state.prefix.append(prefix.string());
    state.build = {};
    state.build.append(core::describe(core::build_identity()));
    state.image_count = raw::loaded_images(state.images, state.names);
    ULONG guarantee = overflow_stack;
    (void)::SetThreadStackGuarantee(&guarantee);
    return !state.prefix.truncated();
}

} // namespace

#if defined(SQ_CRASH_TEST_HOOKS)
// NOLINTBEGIN(cppcoreguidelines-avoid-non-const-global-variables): the tests' hooks
void (*detail::fault_in_report)() = nullptr;
void (*detail::before_default)() = nullptr;
void (*detail::while_reporting)() = nullptr;
// NOLINTEND(cppcoreguidelines-avoid-non-const-global-variables)
#endif

bool install(const fs::path &dir) noexcept {
    try {
        const std::scoped_lock lock(installing);
        if (installed.load()) {
            return true;
        }
        if (!prepare(dir)) {
            return false;
        }
        state.previous_filter = ::SetUnhandledExceptionFilter(on_exception);
        state.previous_abort = std::signal(SIGABRT, on_abort);
        if (state.previous_abort == SIG_ERR) {
            state.previous_abort = nullptr;
        }
        installed.store(true);
        return true;
    } catch (...) {
        return false;
    }
}

bool install_default() noexcept {
    try {
        // The process's environment, Windows' own: read once, at the
        // module's load. The first call gives the length with its NUL.
        std::wstring local;
        const DWORD needed = ::GetEnvironmentVariableW(L"LOCALAPPDATA", nullptr, 0);
        if (needed > 1) {
            local.resize(needed);
            const DWORD got = ::GetEnvironmentVariableW(L"LOCALAPPDATA", local.data(), needed);
            local.resize(got < needed ? got : 0);
        }
        const auto dir = report_directory("", "", fs::path(local), System::windows);
        return dir.has_value() && install(*dir);
    } catch (...) {
        return false;
    }
}

} // namespace sq::crash
