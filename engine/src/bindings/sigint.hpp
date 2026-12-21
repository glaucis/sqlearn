/// @file
/// A Ctrl-C while sqlearn runs a statement of its own (#126, #130): a
/// watcher of SIGINT for the run, chained to the handler before it, that
/// interrupts DuckDB at once and lets the run raise the user's interrupt,
/// whatever DuckDB's error then says.
#pragma once

#include "core/error.hpp"

#include "duckdb/main/client_context.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>

#include <type_traits>

namespace sq::bindings {

/// Watch SIGINT while a run's statements run on `context`, for as long as
/// it lives. It watches only on Python's main thread, and only while
/// Python's own SIGINT handler is `signal.default_int_handler` (a user's
/// own handler, or SIGINT ignored, is left to Python alone); otherwise it
/// does nothing. A SIGINT seen marks it tripped and interrupts the
/// connection, then calls the handler before it, so Python's own flag is
/// set as it would have been. Made and dropped with the GIL held; the
/// handler before it is put back on every way out, and a connection
/// interrupted by it is cleared.
class InterruptWatch {
public:
    /// Watch, when the thread and Python's handler allow it.
    /// @param context The run's connection.
    explicit InterruptWatch(duckdb::ClientContext &context);
    InterruptWatch(const InterruptWatch &) = delete;
    InterruptWatch(InterruptWatch &&) = delete;
    InterruptWatch &operator=(const InterruptWatch &) = delete;
    InterruptWatch &operator=(InterruptWatch &&) = delete;
    ~InterruptWatch();

    /// Return whether a SIGINT came while it watched.
    /// @return True when one did.
    [[nodiscard]] bool tripped() const;

    /// Raise the user's interrupt, as Python would for the SIGINT seen:
    /// Python's pending handler run, else KeyboardInterrupt. The GIL must be
    /// held.
    /// @throws nanobind::python_error Always.
    [[noreturn]] void raise() const;

private:
    duckdb::ClientContext *context_;
    bool watching_ = false;
};

/// Run `work`, a run of sqlearn's statements: when a Ctrl-C came while it
/// ran and it failed, raise the user's interrupt in place of its failure,
/// whatever DuckDB's error says; the user's interrupt raised by a step's
/// own code passes unchanged (#126, #130). The GIL must be held on return.
/// @param watch The run's watcher.
/// @param work The run.
/// @return What `work` returns.
template <class Work>
auto watching(const InterruptWatch &watch, const Work &work) -> decltype(work()) {
    try {
        return work();
    } catch (const core::Stop &) {
        throw;
    } catch (const nanobind::python_error &error) {
        // The user's interrupt already raised keeps its traceback.
        if (watch.tripped() && !error.matches(PyExc_KeyboardInterrupt)) {
            watch.raise();
        }
        throw;
    } catch (...) {
        if (watch.tripped()) {
            watch.raise();
        }
        throw;
    }
}

/// Run `work`, a run of sqlearn's statements on a connection, as the user may
/// stop it: a Ctrl-C that comes while it runs is raised as theirs, when it
/// failed (`watching`) and when it ended as if none came: DuckDB forgets one
/// that arrives between two statements. The GIL must be held.
/// @param context The connection.
/// @param work The run.
/// @return What `work` returns.
template <class Work>
auto interruptibly(duckdb::ClientContext &context, const Work &work) -> decltype(work()) {
    const InterruptWatch watch(context);
    const auto check = [&watch] {
        if (watch.tripped()) {
            watch.raise();
        }
    };
    if constexpr (std::is_void_v<decltype(work())>) {
        watching(watch, work);
        check();
    } else {
        auto done = watching(watch, work);
        check();
        return done;
    }
}

/// Put the watcher's SIGINT handler in place with no run watched and leave
/// it there, as a SIGINT landing while a watcher ends could on Windows: a
/// private seam for the tests, which run it in a process of their own.
void leave_watcher_installed_for_test();

} // namespace sq::bindings
