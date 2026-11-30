/// @file
/// The debug heap's leak check for MSVC's debug flavour (spec §3.2 of
/// docs/specs/native-engine-phase-1.md; docs/specs/windows.md §4.10). Every
/// test program of that flavour links it (engine/cmake/groups.cmake). It
/// arms the C runtime's own check at exit (_CRTDBG_LEAK_CHECK_DF), which
/// runs after every static object is destroyed and lists each block still
/// allocated, and it hooks the runtime's report so that the list fails the
/// program: the dump is written to standard error, then the process ends
/// with exit code 1. A check between the run's start and end instead listed
/// Catch2's and RapidCheck's own blocks, which live until exit (run
/// 46341343574).
#include <windows.h>

#include <crtdbg.h>

#include <cstdio>
#include <cstring>

namespace {

/// The runtime's report hook: when the leak dump ends, say so and end the
/// process as failed. Any other report goes on as the runtime writes it.
/// @param type The report's type.
/// @param message Its text.
/// @param result What the runtime returns, unused.
/// @return FALSE, so the runtime writes the report itself.
int __cdecl on_report(int type, char *message, int *result) {
    (void)result;
    if (type == _CRT_WARN && message != nullptr &&
        std::strstr(message, "Object dump complete") != nullptr) {
        (void)std::fputs("sqlearn: the debug heap found blocks never freed (listed above)\n",
                         stderr);
        (void)std::fflush(stderr);
        ::TerminateProcess(::GetCurrentProcess(), 1);
    }
    return FALSE;
}

/// Arms the check when the program starts, before main.
struct Armed {
    Armed() noexcept {
        (void)_CrtSetDbgFlag(_CrtSetDbgFlag(_CRTDBG_REPORT_FLAG) | _CRTDBG_ALLOC_MEM_DF |
                             _CRTDBG_LEAK_CHECK_DF);
        (void)_CrtSetReportMode(_CRT_WARN, _CRTDBG_MODE_FILE);
        (void)_CrtSetReportFile(_CRT_WARN, _CRTDBG_FILE_STDERR);
        (void)_CrtSetReportHook2(_CRT_RPTHOOK_INSTALL, on_report);
    }
};

// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables,cert-err58-cpp): armed at start
const Armed armed;

} // namespace
