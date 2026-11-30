/// @file
/// The debug heap's leak check for MSVC's debug flavour (spec §3.2 of
/// docs/specs/native-engine-phase-1.md; docs/specs/windows.md §4.6): a
/// Catch2 listener that takes the C runtime's debug heap's state when the
/// run starts and again when it ends, and fails the program, listing the
/// blocks, when more normal blocks are alive at the end than at the start.
/// Every test program of that flavour links it (engine/cmake/groups.cmake).
/// Allocations made before the run and freed after it (Catch2's own, the
/// runtime's) are outside the window, so they do not count.
#include <catch2/reporters/catch_reporter_event_listener.hpp>
#include <catch2/reporters/catch_reporter_registrars.hpp>

#include <crtdbg.h>

#include <cstdio>
#include <cstdlib>

namespace {

/// The listener: one checkpoint at the run's start, one at its end.
class LeakCheck final : public Catch::EventListenerBase {
public:
    using Catch::EventListenerBase::EventListenerBase;

    /// Take the heap's state before the first test.
    /// @param info The run, unused.
    void testRunStarting(const Catch::TestRunInfo &info) override {
        (void)info;
        _CrtMemCheckpoint(&start_);
    }

    /// Fail the program when blocks allocated during the run are alive.
    /// @param stats The run's totals, unused.
    void testRunEnded(const Catch::TestRunStats &stats) override {
        (void)stats;
        _CrtMemState end{};
        _CrtMemState difference{};
        _CrtMemCheckpoint(&end);
        if (_CrtMemDifference(&difference, &start_, &end) != 0 &&
            difference.lCounts[_NORMAL_BLOCK] > 0) {
            std::fprintf(stderr,
                         "sqlearn: the tests leaked %ld blocks, %zu bytes, of the debug heap:\n",
                         static_cast<long>(difference.lCounts[_NORMAL_BLOCK]),
                         difference.lSizes[_NORMAL_BLOCK]);
            (void)_CrtSetReportMode(_CRT_WARN, _CRTDBG_MODE_FILE);
            (void)_CrtSetReportFile(_CRT_WARN, _CRTDBG_FILE_STDERR);
            _CrtMemDumpAllObjectsSince(&start_);
            (void)std::fflush(nullptr);
            std::_Exit(1);
        }
    }

private:
    _CrtMemState start_{};
};

} // namespace

CATCH_REGISTER_LISTENER(LeakCheck)
