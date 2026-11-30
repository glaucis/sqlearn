/// @file
/// The debug heap's leak check for MSVC's debug flavour (spec §3.2 of
/// docs/specs/native-engine-phase-1.md; docs/specs/windows.md §4.10). Every
/// test program of that flavour links it (engine/cmake/groups.cmake).
///
/// Its object is built in the library initialisation segment, before any
/// object of the program or its libraries (Catch2's, RapidCheck's), so the
/// exit handler it registers runs after all of theirs are destroyed. That
/// handler asks the debug heap for every block still allocated
/// (_CrtDumpMemoryLeaks), which it lists on standard error, and fails the
/// program when there is one. Two earlier forms failed (the findings,
/// §3.7): a check between the test run's start and end listed Catch2's and
/// RapidCheck's own blocks, and the runtime's own check at exit
/// (_CRTDBG_LEAK_CHECK_DF) never ran.
#include <crtdbg.h>

#include <cstdio>
#include <cstdlib>

// The library segment: initialised before the user segment, where every
// other object of the program is.
#pragma warning(disable : 4073)
#pragma init_seg(lib)

namespace {

/// The exit handler: list the blocks never freed, and fail when any is.
void check_leaks() {
    (void)_CrtSetReportMode(_CRT_WARN, _CRTDBG_MODE_FILE);
    (void)_CrtSetReportFile(_CRT_WARN, _CRTDBG_FILE_STDERR);
    if (_CrtDumpMemoryLeaks() != 0) {
        (void)std::fputs("sqlearn: the debug heap found blocks never freed (listed above)\n",
                         stderr);
        (void)std::fflush(nullptr);
        std::_Exit(1);
    }
}

/// Registers the handler when the program starts.
struct Armed {
    Armed() noexcept { (void)std::atexit(check_leaks); }
};

// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables,cert-err58-cpp): armed at start
const Armed armed;

} // namespace
