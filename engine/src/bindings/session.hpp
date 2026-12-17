/// @file
/// The process's one session (the old `_config.py`): the configuration
/// `sq.set_config` changes (`out`, `connection`, `memory`) and sqlearn's own
/// connection, under one lock; and the inspections of undeclared steps it
/// remembers (ADR 0075).
#pragma once

#include <nanobind/nanobind.h>

#include <cstdint>
#include <memory>
#include <mutex>
#include <optional>

namespace duckdb {
class DuckDBPyConnection;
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

/// Add `set_config`, `get_config`, `UNSET` (the "left out" sentinel), and the
/// test hooks `_reset_session`, `_connection`, `_memory_limit`,
/// `_memory_allowance` and `_memory_check` to the module.
/// @param m The _native module.
void add_session(nanobind::module_ &m);

} // namespace sq::bindings
