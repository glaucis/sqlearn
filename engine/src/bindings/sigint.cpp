/// @file
/// The SIGINT watcher of a run (sigint.hpp): a C-level handler, installed
/// over Python's for the run and chained to it, that interrupts DuckDB at
/// once (#126, #130).
#include "bindings/sigint.hpp"

#include "compose/compose.hpp"

#include "duckdb/main/client_context.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>
// Every binding file brings nanobind's string caster, or the generic one
// may win the link for the whole module (tests/engine/test_bound_types.py).
#include <nanobind/stl/string.h> // IWYU pragma: keep

#include <atomic>
#include <csignal>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

// A signal handler reaches no object but a global: the connection the run
// watched interrupts, and whether a SIGINT came, read and written by the
// handler, so lock-free atomics alone.
// NOLINTBEGIN(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<duckdb::ClientContext *> watched{nullptr};
std::atomic<bool> seen{false};
// NOLINTEND(cppcoreguidelines-avoid-non-const-global-variables)
static_assert(std::atomic<duckdb::ClientContext *>::is_always_lock_free);
static_assert(std::atomic<bool>::is_always_lock_free);

#if defined(_WIN32)
using Handler = PyOS_sighandler_t;
/// The handler before the watcher's: a global, for the handler.
Handler previous = SIG_DFL; // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)

extern "C" void on_sigint(int number);

/// Put a handler in place through Python's own C runtime: the module links
/// the static one (/MT), whose table of handlers is its own, so its
/// `signal` would never see the SIGINT Python's runtime delivers.
/// @param handler The handler.
/// @return The handler before.
Handler set_handler(Handler handler) {
    return PyOS_setsig(SIGINT, handler);
}

/// Mark, interrupt DuckDB, then call the handler before, which on Windows
/// puts itself back (the C runtime resets a handler to the default before
/// calling it). The watcher's own is put back after it only while a run is
/// watched; once none is (the watcher ending as the signal came), the
/// handler before is, so no handler is left calling itself.
extern "C" void on_sigint(int number) {
    seen.store(true);
    compose::request_interrupt();
    if (duckdb::ClientContext *context = watched.load(); context != nullptr) {
        context->Interrupt();
    }
    if (previous != SIG_DFL && previous != SIG_IGN && previous != SIG_ERR &&
        previous != on_sigint) {
        previous(number);
    }
    (void)set_handler(watched.load() != nullptr ? on_sigint : previous);
}

/// Put the watcher's handler in place, keeping the one before; one already
/// in place keeps the handler remembered before it.
/// @return Whether it is in place.
bool install() {
    const Handler before = set_handler(on_sigint);
    if (before == SIG_ERR) {
        return false;
    }
    if (before != on_sigint) {
        previous = before;
    }
    return true;
}

/// Put the handler before back.
/// @return Whether it is back.
bool uninstall() {
    return set_handler(previous) != SIG_ERR;
}
#else
/// The handler before the watcher's, as `sigaction` gave it: a global,
/// for the handler.
struct sigaction previous{}; // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)

extern "C" void on_sigint(int number, siginfo_t *info, void *context);

/// Return whether a handler is the watcher's own.
/// @param handler What `sigaction` gave.
/// @return True when it is.
bool is_watchers(const struct sigaction &handler) {
    return (static_cast<unsigned>(handler.sa_flags) & static_cast<unsigned>(SA_SIGINFO)) != 0U &&
           handler.sa_sigaction == on_sigint;
}

/// Mark, interrupt DuckDB, then call the handler before with what the
/// signal brought.
extern "C" void on_sigint(int number, siginfo_t *info, void *context) {
    seen.store(true);
    compose::request_interrupt();
    if (duckdb::ClientContext *watching = watched.load(); watching != nullptr) {
        watching->Interrupt();
    }
    if (is_watchers(previous)) {
        return; // never calls itself
    }
    if ((static_cast<unsigned>(previous.sa_flags) & static_cast<unsigned>(SA_SIGINFO)) != 0U) {
        if (previous.sa_sigaction != nullptr) {
            previous.sa_sigaction(number, info, context);
        }
    } else if (previous.sa_handler != SIG_DFL && previous.sa_handler != SIG_IGN) {
        previous.sa_handler(number);
    }
}

/// Put the watcher's handler in place, keeping the one before, with its
/// flags and mask; one already in place keeps the handler remembered
/// before it.
/// @return Whether it is in place.
bool install() {
    struct sigaction before{};
    if (sigaction(SIGINT, nullptr, &before) != 0) {
        return false;
    }
    if (is_watchers(before)) {
        return true;
    }
    struct sigaction mine = before;
    mine.sa_sigaction = on_sigint;
    mine.sa_flags = static_cast<int>(static_cast<unsigned>(before.sa_flags) |
                                     static_cast<unsigned>(SA_SIGINFO));
    previous = before;
    return sigaction(SIGINT, &mine, nullptr) == 0;
}

/// Put the handler before back.
/// @return Whether it is back.
bool uninstall() {
    return sigaction(SIGINT, &previous, nullptr) == 0;
}
#endif

/// Return whether the watcher may watch: on Python's main thread, while
/// Python's SIGINT handler is its default, which raises KeyboardInterrupt.
/// The GIL must be held.
/// @return True when it may.
bool may_watch() {
    const nb::module_ threading = nb::module_::import_("threading");
    if (!threading.attr("current_thread")().is(threading.attr("main_thread")())) {
        return false;
    }
    const nb::module_ signal = nb::module_::import_("signal");
    return signal.attr("getsignal")(signal.attr("SIGINT")).is(signal.attr("default_int_handler"));
}

} // namespace

InterruptWatch::InterruptWatch(duckdb::ClientContext &context) : context_(&context) {
    if (!may_watch()) {
        return;
    }
    seen.store(false);
    compose::clear_interrupt_request();
    watched.store(context_);
    watching_ = install();
    if (!watching_) {
        watched.store(nullptr);
    }
}

InterruptWatch::~InterruptWatch() {
    if (!watching_) {
        return;
    }
    // No run watched first: a SIGINT now puts the handler before back on
    // Windows, never the watcher's.
    watched.store(nullptr);
    // A restore refused leaves the watcher's handler, which with no run
    // watched only passes the signal on to the handler before.
    (void)uninstall();
    if (seen.load() || compose::interrupt_requested()) {
        // The statement it interrupted is over; the next must not read it.
        context_->ClearInterrupt();
    }
    compose::clear_interrupt_request();
}

bool InterruptWatch::tripped() const {
    return watching_ && (seen.load() || compose::interrupt_requested());
}

void InterruptWatch::raise() const {
    // Python's handler, still pending unless a step's own code ran it.
    if (PyErr_CheckSignals() != 0) {
        throw nb::python_error();
    }
    PyErr_SetNone(PyExc_KeyboardInterrupt);
    throw nb::python_error();
}

void leave_watcher_installed_for_test() {
    (void)install();
}

} // namespace sq::bindings
