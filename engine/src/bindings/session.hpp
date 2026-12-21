/// @file
/// The process's one session (the old `_config.py`): the configuration
/// `sq.set_config` changes (`out`, `connection`, `memory`) and sqlearn's own
/// connection, under one lock; and the inspections of undeclared steps it
/// remembers (ADR 0075).
#pragma once

#include "core/error.hpp"

#include <nanobind/nanobind.h>

#include <cstdint>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>

namespace duckdb {
class DuckDBPyConnection;
namespace engine {
class CallbackScope;
} // namespace engine
} // namespace duckdb

namespace sq::compose {
class Inspections;
} // namespace sq::compose

namespace sq::bindings {

/// The configuration and sqlearn's own connection, one for the process.
/// Every member function is called with the GIL held, as every binding holds
/// it. The lock guards only reads and swaps of what is held: a Python object
/// is never dropped, and the GIL never released, while it is held, so a
/// thread waiting for it while holding the GIL cannot deadlock against one
/// that needs the GIL back (G1's notes, spec §4.1). Python objects still held
/// when the interpreter is gone are left, not dropped.
class Session {
public:
    Session();
    Session(const Session &) = delete;
    Session(Session &&) = delete;
    Session &operator=(const Session &) = delete;
    Session &operator=(Session &&) = delete;
    ~Session();

    /// Return the default output kind.
    /// @return As `set` was given it; None by default.
    [[nodiscard]] nanobind::object out() const;

    /// Return the configured memory budget.
    /// @return Bytes, or nothing for the default (80% of physical memory).
    [[nodiscard]] std::optional<std::uint64_t> memory() const;

    /// Return the connection the user passed.
    /// @return It, or null when the user passed none.
    [[nodiscard]] std::shared_ptr<duckdb::DuckDBPyConnection> user_connection() const;

    /// Return the connection to compute in: the user's, else sqlearn's own,
    /// one in-memory duckdb-python connection opened on first use (and again
    /// once closed) and reused, its `memory_limit` half the budget.
    /// @return The connection.
    [[nodiscard]] std::shared_ptr<duckdb::DuckDBPyConnection> connection();

    /// Change the fields given; a field left out keeps its value. A new
    /// budget is applied to sqlearn's own connection, never to the user's,
    /// before anything is stored, so when that fails nothing changes.
    /// @param out The default output kind, None for the library's default.
    /// @param connection The user's connection, null for sqlearn's own.
    /// @param memory The budget in bytes, nothing for the default.
    void set(std::optional<nanobind::object> out,
             std::optional<std::shared_ptr<duckdb::DuckDBPyConnection>> connection,
             std::optional<std::optional<std::uint64_t>> memory);

    /// Restore the defaults, let sqlearn's own connection go, and forget
    /// every inspection.
    void reset();

    /// Return the session's inspections: each undeclared step's kind, by its
    /// identity, remembered until `reset`. Safe to use without the GIL.
    /// @return Them.
    [[nodiscard]] compose::Inspections &inspections() { return *inspections_; }

    /// The three fields, read at one time.
    struct Snapshot {
        nanobind::object out;                // null for None
        nanobind::object connection;         // the user's, null for none
        std::optional<std::uint64_t> memory; // nothing for the default
    };

    /// Return the three fields under one lock, so they agree.
    /// @return Them.
    [[nodiscard]] Snapshot snapshot() const;

private:
    /// Return the limit sqlearn's own connection takes for a budget: half
    /// of it, at least a byte.
    /// @param memory The configured budget, nothing for the default.
    /// @return Bytes.
    [[nodiscard]] static std::uint64_t own_limit(std::optional<std::uint64_t> memory);

    /// Set sqlearn's own connection's `memory_limit`, under its lock, the
    /// GIL released. Called without the session's lock.
    /// @param own sqlearn's own connection.
    /// @param bytes The limit.
    static void apply_limit(duckdb::DuckDBPyConnection &own, std::uint64_t bytes);

    /// Give sqlearn's own connection half the budget as its `memory_limit`,
    /// again until the limit it applied is the session's budget's (another
    /// thread may change it meanwhile). Called without the lock.
    /// @param own sqlearn's own connection.
    /// @param applied The limit already applied, 0 for none.
    void follow_budget(duckdb::DuckDBPyConnection &own, std::uint64_t applied);

    mutable std::mutex mutex_;
    nanobind::object out_;  // null for None
    nanobind::object user_; // the user's connection, null for none
    nanobind::object own_;  // sqlearn's own connection, null until opened
    std::optional<std::uint64_t> memory_;
    std::unique_ptr<compose::Inspections> inspections_;
};

/// Return the process's one session.
/// @return It, made on first use and never destroyed before the process ends.
[[nodiscard]] Session &session();

/// Warn, once per process, that a connection the user passed has a
/// `memory_limit` over its share of the budget (`memory::over_half_warning`).
/// It is called when the allowance is read on that connection. `_reset_session`
/// lets it warn again. The GIL must be held.
/// @param limit The connection's `memory_limit`, in bytes.
/// @param budget The memory budget, in bytes.
void warn_over_half_once(std::uint64_t limit, std::uint64_t budget);

/// What the memory check needs of a connection, read at one time.
struct Room {
    std::uint64_t budget = 0; ///< the memory budget, in bytes
    std::uint64_t limit = 0;  ///< the connection's `memory_limit`, in bytes
    bool users = false;       ///< whether the user passed the connection
};

/// Read the budget and a connection's limit, under the connection's lock; no
/// Python code of the user's runs. The GIL must be held.
/// @param con The connection the data is computed in.
/// @return Them.
[[nodiscard]] Room room_of(const std::shared_ptr<duckdb::DuckDBPyConnection> &con);

/// Warn, once per process, when a connection is the user's and its limit is
/// over half the budget (`warn_over_half_once`). It runs the user's own
/// Python (a `showwarning`, a logging handler), which may run sqlearn: never
/// call it while holding a lock, `RunLock` among them. The GIL must be held.
/// @param room What `room_of` read of the connection.
void warn_if_over_half(const Room &room);

/// Refuse a connection DuckDB refuses to run sqlearn's queries on: one holding
/// the user's unfinished `execute()` result, which is left alone, one busy, or
/// one whose transaction failed. Every run asks it once it has its turn. The
/// GIL must be held, and the connection's own lock not.
/// @param con The session's connection, a `duckdb.DuckDBPyConnection`.
/// @throws core::UserError When it is refused so, with what to do.
void refuse_busy(const nanobind::object &con);

/// Refuse a call that runs sqlearn, or reaches its connection, made on a
/// thread that is running sqlearn: a step's method calling it in the middle
/// of a run (#126's G6), or a model's while its rows are read, each named so.
/// Called with the GIL held, before anything is locked or the connection
/// touched; another thread passes (and waits for the run's lock, as before).
/// @throws core::UserError On a thread inside a run; the refusal is
///     remembered for the run (`take_reentered`).
void refuse_inside_run();

/// Mark the calling thread as running sqlearn while it lives: one run a
/// thread, made after `refuse_inside_run` passed. In a run the run's lock is
/// held beside it (`RunLock`); while a model's code runs between two batches
/// of its rows the mark is alone, and no lock is held. Dropped, it gives the
/// thread back the mark it had before.
class InsideRun {
public:
    /// Mark a run of sqlearn's, whose Python code is a step's.
    InsideRun() noexcept;
    /// Mark a model's code, called between two batches.
    /// @param method The model's method, as a refusal names it; it outlives
    ///        the mark.
    explicit InsideRun(std::string_view method) noexcept;
    InsideRun(const InsideRun &) = delete;
    InsideRun(InsideRun &&) = delete;
    InsideRun &operator=(const InsideRun &) = delete;
    InsideRun &operator=(InsideRun &&) = delete;
    ~InsideRun();

private:
    // The mark before this one.
    bool outer_inside_;
    bool outer_refused_;
    std::string_view outer_model_;
};

/// Hold the lock every `learn`, `apply` and hand-over holds from its read to
/// its last call on the session's connection: duckdb-python refuses a
/// connection used by two threads at once instead of waiting, so sqlearn's
/// own runs wait for each other here. It is waited for with the GIL
/// released, so a thread holding the lock can always take the GIL back; a
/// free one is taken with the GIL held, since a thread that lets go of it at
/// every call of a loop starves the others of it. It marks the thread as
/// running sqlearn (`InsideRun`). A step's method on the same thread asking for
/// it again is refused first (`refuse_inside_run`), before anything is locked;
/// another thread waits.
/// Made and dropped with the GIL held. The user's Python run under it hangs
/// when it waits for a thread that runs sqlearn, so a hand-over warns before
/// it takes the lock. A Python function DuckDB calls in a run's own
/// statement cannot be moved out and still runs under it.
class RunLock {
public:
    /// Wait for the lock and take it.
    /// @throws core::UserError On a thread inside a run.
    RunLock();
    RunLock(const RunLock &) = delete;
    RunLock(RunLock &&) = delete;
    RunLock &operator=(const RunLock &) = delete;
    RunLock &operator=(RunLock &&) = delete;
    ~RunLock();

private:
    std::unique_lock<std::mutex> lock_;
    std::optional<InsideRun> inside_; // after the lock, so dropped before it
};

/// Mark the run's connection while it lives, so duckdb-python refuses this
/// thread's own calls on it (a query a step's method runs on it), before
/// they touch it. Made after the connection's lock is taken, with the GIL
/// held. `CallbackScope` is out of line in duckdb-python (MSVC's link does
/// not resolve every such function, as `open_own` says of `Connect`); it is
/// compiled into the same object (`engine/connection.cpp`) as
/// `ConnectionState::ThrowIfBusy`, which `ConnectionLockGuard`'s inline
/// constructor already calls on every place, Windows included, so it links
/// where that does.
class RunConnection {
public:
    /// Mark the connection.
    /// @param con The connection, open.
    explicit RunConnection(duckdb::DuckDBPyConnection &con);
    /// Mark a connection claimed (`ConnectionClaim`), which duckdb-python
    /// gives to nobody, its claimant included.
    /// @param scope The scope of its context, which outlives it.
    explicit RunConnection(std::unique_ptr<duckdb::engine::CallbackScope> scope) noexcept;
    RunConnection(const RunConnection &) = delete;
    RunConnection(RunConnection &&) = delete;
    RunConnection &operator=(const RunConnection &) = delete;
    RunConnection &operator=(RunConnection &&) = delete;
    ~RunConnection();

private:
    std::unique_ptr<duckdb::engine::CallbackScope> scope_;
};

/// Return, and forget, whether a call made on this thread while it runs
/// sqlearn was refused since last asked: by `refuse_inside_run`, or, while
/// its connection is marked, by duckdb-python (`ResourceInUseException`, but
/// for one of a result left open, which is another connection's), or by
/// sqlearn's own refusal of a busy connection (`refuse_busy`). DuckDB says
/// "busy" alike of the run's connection and of another, so that one counts. An
/// exception raised from any of them is its raiser's own, and does not. The GIL
/// must be held.
/// @param error What a step's method raised, or null when it returned.
/// @return Whether it was.
[[nodiscard]] bool take_reentered(const nanobind::python_error *error);

/// The refusal of a run whose step's method ran sqlearn, as
/// `refuse_inside_run` words it, for the step named and its position.
/// @param step The step's name.
/// @param position Its position, from 1.
/// @param method The method that ran sqlearn.
/// @return The error, to throw.
[[nodiscard]] core::StepError reentered_error(std::string step, int position,
                                              std::string_view method);

/// The refusal of a run whose step's own code, read by sqlearn outside its
/// methods (its attributes, its name), ran sqlearn, for the step named and
/// its position.
/// @param step The step's name.
/// @param position Its position, from 1.
/// @return The error, to throw.
[[nodiscard]] core::StepError reentered_reading_error(std::string step, int position);

/// Refuse a model whose code ran sqlearn, or let out duckdb-python's refusal
/// of a busy connection, while its rows were read (`take_reentered`); any other
/// outcome returns. Called on the model's thread, its marks still on, with the
/// GIL held, and for an error while it is being handled: it is the cause.
/// @param method The model's method, as the refusal names it.
/// @param error What the method raised, or null when it returned.
/// @throws core::UserError Naming the method.
void refuse_models_reentry(std::string_view method, const nanobind::python_error *error);

/// Refuse a run during which a call was refused on its thread that no step's
/// method reported (one the code caught, outside `to_learn`, `to_apply` and
/// `after_learn`), so the run never ends as if nothing happened.
/// @throws core::UserError When one was.
void refuse_if_reentered();

/// Add `set_config`, `get_config`, `UNSET` (the "left out" sentinel), and the
/// test hooks `_reset_session`, `_connection`, `_memory_limit`,
/// `_memory_allowance` and `_memory_check` to the module.
/// @param m The _native module.
void add_session(nanobind::module_ &m);

} // namespace sq::bindings
