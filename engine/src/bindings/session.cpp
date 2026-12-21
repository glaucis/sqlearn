/// @file
/// The process's one session and the functions of sqlearn._native that read
/// and change it: `set_config`, `get_config` and their test hooks.
#include "bindings/session.hpp"

#include "bindings/guard.hpp"
#include "bindings/warn.hpp"
#include "core/error.hpp"
#include "memory/memory.hpp"
#include "session/session.hpp"
#include "session/signs.hpp"
#include "session/writes.hpp"

// After the session's own headers, which declare DuckDB's classes ahead:
// the compositor's header, read first, defines them, and include-what-you-use
// would then ask those headers to include DuckDB's.
#include "compose/compose.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb_python/engine/connection.hpp"
#include "duckdb_python/pyconnection/pyconnection.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>
// nanobind's type casters, which the bindings below use through templates,
// so no symbol of theirs is named here.
#include <nanobind/stl/shared_ptr.h> // IWYU pragma: keep
#include <nanobind/stl/string.h>     // IWYU pragma: keep
#include <nanobind/stl/vector.h>     // IWYU pragma: keep

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <exception>
#include <format>
#include <memory>
#include <mutex>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

using PyConnection = std::shared_ptr<duckdb::DuckDBPyConnection>;

/// Return the connection a Python object holds.
/// @param object A `duckdb.DuckDBPyConnection`, not null.
/// @return Its shared pointer.
PyConnection connection_of(const nb::object &object) {
    return nb::cast<PyConnection>(object);
}

/// Open sqlearn's own connection: an in-memory database duckdb-python makes,
/// so that it has duckdb-python's replacement scan, which reads Python
/// objects (spec §4.1). Through `_duckdb.connect`, the binding of
/// `DuckDBPyConnection::Connect`: MSVC's link does not resolve a call of
/// `Connect` itself from sqlearn's objects (Windows arm64, the module's
/// link), so every place opens it the one way that links on all of them.
/// @return The connection, as a Python object.
nb::object open_own() {
    return nb::module_::import_("_duckdb").attr("connect")(nb::str(":memory:"));
}

/// Say whether a connection held is closed, so it must be opened again.
/// @param object A `duckdb.DuckDBPyConnection`, or null.
/// @return True for a closed one, false for none or an open one.
bool closed(const nb::object &object) {
    return object.is_valid() && connection_of(object)->con.ConnectionIsClosed();
}

/// Install the write count (#115) on a connection's database instance, so a
/// table nobody wrote to is keyed without reading it. The instance is reached
/// through header-inline members alone, as MSVC links no other of
/// duckdb-python's: `ConnectionGuard::GetConnection`, `Connection::context`
/// and `ClientContext::db`. A closed connection gets nothing: no read runs on
/// it. Nor does a busy one (running a query, or called back from one): it is
/// taken all the same, and without the count every read of its tables is in
/// doubt and hashed, never a stale key.
/// @param con The connection.
void count_writes(duckdb::DuckDBPyConnection &con) {
    if (con.con.ConnectionIsClosed()) {
        return;
    }
    try {
        const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(con);
        session::install_write_count(*con.con.GetConnection().context->db);
    } catch (const duckdb::ResourceInUseException &) {
        return; // busy: the count is installed by a later set_config, if any
    }
}

/// Whether the over-half warning has been given, once for the process.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<bool> warned_over_half{false};

} // namespace

void warn_over_half_once(std::uint64_t limit, std::uint64_t budget) {
    // Set before the warning is raised: the user's filters may turn it into an
    // error, and it is still given once.
    if (warned_over_half.exchange(true)) {
        return;
    }
    warn(core::WarningKind::general, memory::over_half_warning(limit, budget));
}

Session::Session() : inspections_(std::make_unique<compose::Inspections>()) {}

Session::~Session() {
    // At the process's end, after the interpreter is gone, nothing can drop
    // a Python object: what is still held is left. The atexit hook
    // add_session registers lets everything go before that.
    if (Py_IsInitialized() == 0) {
        (void)out_.release();
        (void)user_.release();
        (void)own_.release();
        return;
    }
    const nb::gil_scoped_acquire gil;
    out_.reset();
    user_.reset();
    own_.reset();
}

nb::object Session::out() const {
    const std::lock_guard lock(mutex_);
    return out_.is_valid() ? out_ : nb::none();
}

std::optional<std::uint64_t> Session::memory() const {
    const std::lock_guard lock(mutex_);
    return memory_;
}

PyConnection Session::user_connection() const {
    nb::object user;
    {
        const std::lock_guard lock(mutex_);
        user = user_;
    }
    return user.is_valid() ? connection_of(user) : nullptr;
}

PyConnection Session::connection() {
    nb::object chosen;
    bool users = false;
    {
        const std::lock_guard lock(mutex_);
        users = user_.is_valid();
        chosen = users ? user_ : own_;
    }
    // The user's is theirs, closed or not; sqlearn's own is opened again.
    if (users || (chosen.is_valid() && !closed(chosen))) {
        return connection_of(chosen);
    }
    // Opened, and its limit set, without the lock: opening releases the GIL.
    nb::object opened = open_own();
    count_writes(*connection_of(opened));
    follow_budget(*connection_of(opened), 0);
    // Every object the lock block lets go of is held by a local declared
    // before it, so none is dropped under the lock: a connection's
    // destructor releases the GIL.
    nb::object dropped;
    nb::object result;
    {
        const std::lock_guard lock(mutex_);
        if (user_.is_valid()) {
            // The user passed a connection meanwhile: theirs wins.
            result = user_;
        } else if (own_.is_valid() && !closed(own_)) {
            // Another thread opened one meanwhile: the first one stays.
            result = own_;
        } else {
            dropped = std::exchange(own_, opened);
            result = own_;
        }
    }
    return connection_of(result);
}

void Session::set(std::optional<nb::object> out, std::optional<PyConnection> connection,
                  std::optional<std::optional<std::uint64_t>> memory) {
    nb::object user;
    if (connection.has_value() && *connection != nullptr) {
        user = nb::cast(*connection);
    }
    // A new budget is applied to sqlearn's own connection before anything is
    // stored, so a refusal (a busy connection) changes nothing.
    nb::object own;
    std::uint64_t applied = 0;
    if (memory.has_value()) {
        {
            const std::lock_guard lock(mutex_);
            own = own_;
        }
        if (own.is_valid() && !closed(own)) {
            applied = own_limit(*memory);
            apply_limit(*connection_of(own), applied);
        }
    }
    // The values replaced, dropped after the lock is let go.
    nb::object old_out;
    nb::object old_user;
    {
        const std::lock_guard lock(mutex_);
        if (out.has_value()) {
            old_out = std::exchange(out_, out->is_none() ? nb::object() : std::move(*out));
        }
        if (connection.has_value()) {
            old_user = std::exchange(user_, std::move(user));
        }
        if (memory.has_value()) {
            memory_ = *memory;
        }
    }
    if (applied != 0) {
        // Again only if another thread changed the budget meanwhile.
        follow_budget(*connection_of(own), applied);
    }
}

void Session::reset() {
    nb::object old_out;
    nb::object old_user;
    nb::object old_own;
    {
        const std::lock_guard lock(mutex_);
        old_out = std::exchange(out_, nb::object());
        old_user = std::exchange(user_, nb::object());
        old_own = std::exchange(own_, nb::object());
        memory_.reset();
    }
    warned_over_half = false;
    // What was recalled under the old session is not carried into the next.
    session::forget_all_signs();
    inspections_->clear();
}

Session::Snapshot Session::snapshot() const {
    const std::lock_guard lock(mutex_);
    return {.out = out_, .connection = user_, .memory = memory_};
}

std::uint64_t Session::own_limit(std::optional<std::uint64_t> memory) {
    return std::max<std::uint64_t>(memory::budget(memory, memory::physical()) / 2, 1);
}

void Session::apply_limit(duckdb::DuckDBPyConnection &own, std::uint64_t bytes) {
    const duckdb::DuckDBPyConnection::ConnectionLockGuard guard(own);
    auto &con = own.con.GetConnection();
    const nb::gil_scoped_release release;
    session::set_memory_limit(con, bytes);
}

void Session::follow_budget(duckdb::DuckDBPyConnection &own, std::uint64_t applied) {
    while (true) {
        std::optional<std::uint64_t> memory;
        {
            const std::lock_guard lock(mutex_);
            memory = memory_;
        }
        const auto wanted = own_limit(memory);
        if (wanted == applied) {
            return;
        }
        apply_limit(own, wanted);
        applied = wanted;
    }
}

Session &session() {
    static Session one;
    return one;
}

namespace {

/// What every refusal of a nested run says, after what was called.
constexpr std::string_view reentered_rule = "a step's method may not run sqlearn, or a query on "
                                            "its connection, while sqlearn runs it.";
constexpr std::string_view reentered_why =
    "sqlearn calls a step's methods in the middle of its own run, holding its connection, so a "
    "run or a query started from inside one would meet that connection in the middle of a "
    "statement.";
constexpr std::string_view reentered_fix =
    "build what the step needs from x and its learned values (sq.agg, sq.fn), and learn, apply "
    "or query anything else before or after this step's learn or apply, or on a connection of "
    "its own (con.cursor()).";

/// What every refusal of a model that ran sqlearn says, after what it did.
constexpr std::string_view model_rule =
    "a model may not run sqlearn, or a query on the connection its rows are read from, while "
    "sqlearn reads them.";
constexpr std::string_view model_why =
    "sqlearn reads a model's rows in batches and calls the model between two of them, so that "
    "connection has a query open until the last batch.";
constexpr std::string_view model_fix =
    "compute what the model needs before it is given the rows, or query a connection of its own "
    "inside it, one for each thread (con.cursor()).";

/// What sqlearn says of a connection DuckDB refuses as busy (`refuse_busy`),
/// known by it again when a method lets that refusal out (`take_reentered`).
constexpr std::string_view connection_in_use =
    "sqlearn's connection is in use, so sqlearn cannot run its queries on it.";

/// How duckdb-python names a connection holding an `execute()` result left
/// unfinished, among its refusals of one in use.
constexpr std::string_view unfinished_execute = "unfinished result from execute()";

/// How DuckDB itself names one holding any other result left open, a relation's
/// Arrow reader for one.
constexpr std::string_view open_result = "connection has an open result";

/// The run this thread is in: one a thread.
struct RunState {
    bool inside = false;  ///< the thread holds the run's lock
    bool refused = false; ///< a call was refused since last asked
    int marked = 0;       ///< connections marked (`RunConnection`)
    /// The model's method whose code runs; empty in a run of sqlearn's.
    std::string_view model;
};

/// Return this thread's run.
/// @return It.
RunState &run_state() {
    thread_local RunState state;
    return state;
}

} // namespace

void refuse_inside_run() {
    if (!run_state().inside) {
        return;
    }
    run_state().refused = true;
    if (const auto model = run_state().model; !model.empty()) {
        throw core::UserError(
            std::format("sqlearn was called from inside the model's {}: {}", model, model_rule),
            std::string(model_why), std::string(model_fix));
    }
    throw core::UserError(
        std::format("sqlearn was called from inside a step's method: {}", reentered_rule),
        std::string(reentered_why), std::string(reentered_fix));
}

// Asked by running `SELECT 1` through the Python connection, whose refusal
// (`ResourceInUseException`) leaves the result alone; duckdb-python's own check
// is defined in its sources, which do not all link under MSVC. The same
// exception says the connection is busy on another thread, or used from inside
// its own query: told apart by its message, as duckdb-python names them. A
// connection whose transaction failed refuses every statement until it is
// rolled back (`TransactionException`): that one's fix is the rollback.
void refuse_busy(const nb::object &py_con) {
    try {
        (void)py_con.attr("sql")("SELECT 1").attr("fetchall")();
    } catch (nb::python_error &e) {
        const nb::module_ duckdb_module = nb::module_::import_("_duckdb");
        if (e.matches(duckdb_module.attr("TransactionException"))) {
            throw core::UserError(
                "sqlearn's connection is in a transaction DuckDB will not go on with, so sqlearn "
                "cannot run its queries on it.",
                printable(nb::str(e.value())),
                "roll the transaction back with con.rollback() (or ROLLBACK) first, or give "
                "sqlearn a connection of its own with sq.set_config(connection=con.cursor()).");
        }
        if (!e.matches(duckdb_module.attr("ResourceInUseException"))) {
            throw;
        }
        const auto reason = printable(nb::str(e.value()));
        if (reason.contains(unfinished_execute)) {
            throw core::UserError(
                "sqlearn's connection has an unfinished result from execute(), so sqlearn "
                "cannot run its queries on it.",
                "DuckDB runs one statement at a time on a connection and refuses another while a "
                "result is still to be fetched; that result is kept.",
                "fetch the rest of it or call abort() on the connection first, or give sqlearn a "
                "connection of its own with sq.set_config(connection=con.cursor()).");
        }
        std::throw_with_nested(core::UserError(
            std::string(connection_in_use), reason,
            "give sqlearn a connection of its own with sq.set_config(connection=con.cursor()), "
            "and call sqlearn outside the connection's own queries."));
    }
}

Room room_of(const PyConnection &con) {
    const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
    return {.budget = memory::budget(session().memory(), memory::physical()),
            .limit = session::memory_limit(*con->con.GetConnection().context),
            .users = session().user_connection() == con};
}

void warn_if_over_half(const Room &room) {
    // Read limits are rounded up a little: over_half has 1% of slack.
    if (room.users && memory::over_half(room.limit, room.budget)) {
        warn_over_half_once(room.limit, room.budget);
    }
}

InsideRun::InsideRun() noexcept : InsideRun(std::string_view{}) {}

InsideRun::InsideRun(std::string_view method) noexcept
    : outer_inside_(run_state().inside), outer_refused_(run_state().refused),
      outer_model_(run_state().model) {
    run_state() = {.inside = true, .refused = false, .marked = run_state().marked, .model = method};
}

InsideRun::~InsideRun() {
    run_state().inside = outer_inside_;
    run_state().refused = outer_refused_;
    run_state().model = outer_model_;
}

namespace {

/// Return the lock `RunLock` holds.
/// @return The process's one lock.
std::mutex &runs() {
    static std::mutex lock;
    return lock;
}

} // namespace

RunLock::RunLock() : lock_(runs(), std::defer_lock) {
    refuse_inside_run();
    // Free, it is taken without letting the GIL go: a thread that lets go and
    // takes it back in a loop keeps the others from ever getting it.
    if (!lock_.try_lock()) {
        const nb::gil_scoped_release release;
        lock_.lock();
    }
    inside_.emplace();
}

RunLock::~RunLock() = default;

RunConnection::RunConnection(duckdb::DuckDBPyConnection &con)
    : RunConnection(
          std::make_unique<duckdb::engine::CallbackScope>(*con.con.GetConnection().context)) {}

RunConnection::RunConnection(std::unique_ptr<duckdb::engine::CallbackScope> scope) noexcept
    : scope_(std::move(scope)) {
    ++run_state().marked;
}

RunConnection::~RunConnection() {
    --run_state().marked;
}

bool take_reentered(const nb::python_error *error) {
    if (std::exchange(run_state().refused, false)) {
        return true;
    }
    if (error == nullptr || run_state().marked == 0) {
        return false;
    }
    // The text of DuckDB's and sqlearn's own classes alone: a user's may raise.
    const auto is = [&](const char *module, const char *name) {
        return error->type().is(nb::module_::import_(module).attr(name));
    };
    const auto message = [&] { return printable(nb::str(error->value())); };
    if (is("_duckdb", "ResourceInUseException")) {
        // The run's connection is busy or inside its query before DuckDB looks
        // for a result left open: that one is on another connection.
        const std::string said = message();
        return !said.contains(unfinished_execute) && !said.contains(open_result);
    }
    return is("sqlearn.errors", "SqlearnError") && message().starts_with(connection_in_use);
}

core::StepError reentered_error(std::string step, int position, std::string_view method) {
    auto what = std::format("{} (step {}) ran sqlearn from its {}(): {}", step, position, method,
                            reentered_rule);
    return {std::move(what), std::string(reentered_why), std::string(reentered_fix),
            std::move(step), position};
}

core::StepError reentered_reading_error(std::string step, int position) {
    auto what = std::format("{} (step {}) ran sqlearn while sqlearn read it: {}", step, position,
                            reentered_rule);
    return {std::move(what), std::string(reentered_why), std::string(reentered_fix),
            std::move(step), position};
}

void refuse_models_reentry(std::string_view method, const nb::python_error *error) {
    // The user's interrupt and the like pass whatever else happened.
    if (error != nullptr &&
        (!error->matches(PyExc_Exception) || error->matches(PyExc_MemoryError))) {
        return;
    }
    if (take_reentered(error)) {
        std::throw_with_nested(core::UserError(
            std::format("{} ran sqlearn, or a query on a busy connection, while sqlearn read its "
                        "rows: {}",
                        method, model_rule),
            std::string(model_why), std::string(model_fix)));
    }
}

void refuse_if_reentered() {
    if (std::exchange(run_state().refused, false)) {
        throw core::UserError(
            std::format("sqlearn was called from a step while sqlearn ran it: {}", reentered_rule),
            std::string(reentered_why), std::string(reentered_fix));
    }
}

namespace {

/// Return the sentinel `set_config` takes for a field left out: one object
/// for the process, so every load of the module gives the same. Never
/// dropped: it outlives the interpreter, as a type does.
/// @return It.
nb::handle unset() {
    static const nb::handle sentinel = nb::module_::import_("builtins").attr("object")().release();
    return sentinel;
}

/// The refusal of a `memory=` that is neither a size nor None, in the old
/// words, split into what, why and fix.
/// @param memory The value given.
/// @return The error.
core::UserError not_a_size(nb::handle memory) {
    return {std::format("memory={} is not a size.", repr_text(memory)),
            "The budget is a positive number of bytes.",
            "Pass bytes (8_000_000_000) or a string such as '8GB', or None for the default."};
}

/// Read `memory=` as the session holds it.
/// @param memory None, a positive int of bytes (never a bool), or a size
///        DuckDB reads.
/// @return The bytes, or nothing for the default.
/// @throws core::UserError When it is none of those.
std::optional<std::uint64_t> budget_of(nb::handle memory) {
    if (memory.is_none()) {
        return std::nullopt;
    }
    if (nb::isinstance<nb::str>(memory)) {
        return session::parse_size(utf8(memory, "memory size"));
    }
    if (PyLong_Check(memory.ptr()) != 0 && PyBool_Check(memory.ptr()) == 0) {
        const auto bytes = PyLong_AsUnsignedLongLong(memory.ptr());
        if (PyErr_Occurred() != nullptr) {
            PyErr_Clear(); // negative, or past 64 bits: refused below
        } else if (bytes > 0) {
            return static_cast<std::uint64_t>(bytes);
        }
    }
    throw not_a_size(memory);
}

/// Read `connection=` as the session holds it.
/// @param connection None or a `duckdb.DuckDBPyConnection` (a cursor too).
/// @return Its shared pointer, null for None.
/// @throws nanobind::type_error When it is neither.
PyConnection user_of(nb::handle connection) {
    if (connection.is_none()) {
        return nullptr;
    }
    PyConnection held;
    if (!nb::try_cast(connection, held) || held == nullptr) {
        const auto message =
            std::format("connection must be a duckdb.DuckDBPyConnection or None, not {}",
                        nb::cast<std::string>(nb::type_name(connection.type())));
        throw nb::type_error(message.c_str());
    }
    return held;
}

/// Change the fields given; one that is `UNSET` keeps its value. Each is
/// read, and a new budget applied to sqlearn's own connection, before
/// anything is stored, so a refusal changes nothing.
/// @param out The default output kind, kept as given.
/// @param connection None or the user's connection.
/// @param memory None, bytes or a size DuckDB reads.
void set_config(const nb::object &out, const nb::object &connection, const nb::object &memory) {
    guarded([&] {
        refuse_inside_run();
        const auto left_out = [](const nb::object &value) { return value.is(unset()); };
        std::optional<nb::object> new_out;
        if (!left_out(out)) {
            new_out = out;
        }
        std::optional<PyConnection> new_connection;
        if (!left_out(connection)) {
            new_connection = user_of(connection);
        }
        std::optional<std::optional<std::uint64_t>> new_memory;
        if (!left_out(memory)) {
            new_memory = budget_of(memory);
        }
        if (new_connection.has_value() && *new_connection != nullptr) {
            count_writes(**new_connection);
        }
        session().set(std::move(new_out), std::move(new_connection), new_memory);
    });
}

/// Return the configuration's three fields.
/// @return `(out, connection, memory)`, each None for its default.
nb::tuple get_config() {
    return guarded([] {
        const auto held = session().snapshot();
        return nb::make_tuple(held.out.is_valid() ? held.out : nb::none(),
                              held.connection.is_valid() ? held.connection : nb::none(),
                              held.memory.has_value() ? nb::cast(*held.memory) : nb::none());
    });
}

/// Restore the session's defaults, for tests.
void reset_session() {
    guarded([] {
        refuse_inside_run();
        session().reset();
    });
}

/// Return the connection the session computes in.
/// @return The user's, else sqlearn's own.
PyConnection connection() {
    return guarded([] {
        refuse_inside_run();
        return session().connection();
    });
}

/// Return a connection's `memory_limit`, exactly as DuckDB holds it.
/// @param con The connection.
/// @return Bytes; `memory::unlimited` for none.
std::uint64_t memory_limit_of(const PyConnection &con) {
    return guarded([&] {
        refuse_inside_run();
        const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
        return session::memory_limit(*con->con.GetConnection().context);
    });
}

/// Return the bytes a hand-over may hold on the session's connection.
/// @return The budget less DuckDB's share, which counts as at most half.
std::uint64_t memory_allowance() {
    return guarded([] {
        refuse_inside_run();
        const auto room = room_of(session().connection());
        warn_if_over_half(room);
        return memory::allowance(room.budget, room.limit);
    });
}

/// Refuse a fetch that would not fit in memory.
/// @param relation A `duckdb.DuckDBPyRelation` of the data to be fetched.
/// @param columns The columns that will be fetched as features.
/// @param feed The form fetched into.
/// @param aside The columns set aside beside them, such as the target.
/// @throws SqlearnError When the estimate is over the allowance.
void memory_check(const nb::object &relation, const std::vector<std::string> &columns,
                  const std::string &feed, const std::vector<std::string> &aside) {
    guarded([&] {
        refuse_inside_run();
        const auto sql = nb::cast<std::string>(relation.attr("sql_query")());
        const auto con = session().connection();
        const auto room = room_of(con);
        warn_if_over_half(room);
        const duckdb::DuckDBPyConnection::ConnectionLockGuard lock(*con);
        (void)session::check(con->con.GetConnection(), sql, columns, aside, feed, room.budget,
                             room.users);
    });
}

} // namespace

void add_session(nb::module_ &m) {
    // The session lets its Python objects go while the interpreter lives,
    // once, whichever load of the module comes first.
    static const bool registered = [] {
        nb::module_::import_("atexit").attr("register")(nb::cpp_function(&reset_session));
        return true;
    }();
    (void)registered;
    m.attr("UNSET") = unset();
    m.def("set_config", &set_config, nb::arg("out").none(), nb::arg("connection").none(),
          nb::arg("memory").none(),
          nb::sig("def set_config(out: object, connection: object, memory: object) -> None"),
          "Change the session's fields; one that is UNSET keeps its value.");
    m.def("get_config", &get_config,
          nb::sig("def get_config() -> tuple[object, _duckdb.DuckDBPyConnection | None, int | "
                  "None]"),
          "Return the session's (out, connection, memory), each None for its default.");
    m.def("_reset_session", &reset_session, "Restore the session's defaults, for tests.");
    m.def("_connection", &connection,
          "Return the connection the session computes in: the user's, else sqlearn's own.");
    m.def("_memory_limit", &memory_limit_of, nb::arg("con"),
          "Return a connection's memory_limit in bytes, exactly as DuckDB holds it.");
    m.def("_memory_allowance", &memory_allowance,
          "Return the bytes a hand-over may hold on the session's connection.");
    m.def("_memory_check", &memory_check, nb::arg("relation"), nb::arg("columns"), nb::arg("feed"),
          nb::arg("aside") = std::vector<std::string>{},
          "Refuse a fetch of columns of a relation that would not fit in memory.");
}

} // namespace sq::bindings
