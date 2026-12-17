"""The global configuration: `sq.set_config`, `sq.get_config` and the session
the engine keeps them in."""

import threading

import _duckdb
import duckdb
import duckdb.sqltypes
import pandas
import pytest

import sqlearn as sq
from sqlearn import _native
from sqlearn.errors import SqlearnError

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


@pytest.fixture(autouse=True)
def _fresh_session():
    """Each test starts and leaves the session at its defaults."""
    engine._reset_session()
    yield
    engine._reset_session()


def limit(con):
    """Return a connection's memory_limit as DuckDB prints it."""
    return con.sql("SELECT current_setting('memory_limit')").fetchall()[0][0]


def test_connection_is_opened_once_and_reused():
    """Without a configured connection, one in-memory connection is reused."""
    assert engine._connection() is engine._connection()
    assert sq.get_config().connection is None


def test_set_config_connection_is_used():
    """A configured connection is the one the session computes in."""
    con = duckdb.connect()
    sq.set_config(connection=con)
    assert engine._connection() is con
    assert sq.get_config().connection is con


def test_set_config_out_keeps_the_connection():
    """Setting one field leaves the other as it was."""
    con = duckdb.connect()
    sq.set_config(connection=con)
    sq.set_config(out="pandas")
    assert sq.get_config().out == "pandas"
    assert engine._connection() is con


def test_config_is_reset_between_tests():
    """The autouse fixture leaves a fresh config for each test."""
    assert sq.get_config() == sq.Config()
    assert sq.get_config().out is None
    assert sq.get_config().connection is None
    assert sq.get_config().memory is None


def test_out_is_kept_as_given():
    """`out` is stored and given back as it was passed, whatever it is."""
    marker = object()
    sq.set_config(out=marker)
    assert sq.get_config().out is marker
    sq.set_config(out=None)
    assert sq.get_config().out is None


def test_memory_is_kept_in_bytes():
    """`memory=` takes bytes or a string DuckDB reads; None is the default."""
    sq.set_config(memory=2_000_000)
    assert sq.get_config().memory == 2_000_000
    sq.set_config(memory="8GB")
    assert sq.get_config().memory == 8 * 10**9
    sq.set_config(memory="512MiB")
    assert sq.get_config().memory == 512 * 2**20
    sq.set_config(memory=None)
    assert sq.get_config().memory is None


@pytest.mark.parametrize("memory", [True, 0, -1, 1.5, "0GB", "lots"])
def test_memory_that_is_not_a_size_is_refused(memory):
    """Not a positive number of bytes nor a size string: refused, naming the forms."""
    sq.set_config(memory="4GB")
    with pytest.raises(SqlearnError, match="8GB"):
        sq.set_config(memory=memory)
    assert sq.get_config().memory == 4 * 10**9


def test_memory_that_is_not_a_size_keeps_the_old_words():
    """A value that is no str nor int is named, with the old reason and fix."""
    with pytest.raises(SqlearnError) as raised:
        sq.set_config(memory=1.5)
    assert str(raised.value) == (
        "memory=1.5 is not a size. Why: The budget is a positive number of "
        "bytes. Fix: Pass bytes (8_000_000_000) or a string such as '8GB', or "
        "None for the default."
    )


def test_a_connection_that_is_not_duckdb_is_refused():
    """`connection=` takes a DuckDB connection or None, nothing else."""
    with pytest.raises(TypeError, match="DuckDBPyConnection"):
        sq.set_config(connection="memory")
    assert sq.get_config().connection is None


def test_a_passed_connection_is_never_changed():
    """sqlearn reads a passed connection's settings and never sets them."""
    con = duckdb.connect()
    con.execute("SET memory_limit = '1GB'")
    tables = con.sql("SELECT * FROM duckdb_tables()").fetchall()
    settings = con.sql("SELECT name, value FROM duckdb_settings()").fetchall()
    sq.set_config(connection=con, memory="4GB")
    engine._connection()
    sq.set_config(memory="8GB")
    assert limit(con) == "953.6 MiB"
    assert con.sql("SELECT * FROM duckdb_tables()").fetchall() == tables
    assert con.sql("SELECT name, value FROM duckdb_settings()").fetchall() == settings


def test_the_shared_connection_takes_half_the_budget():
    """sqlearn's own connection is opened with half the budget as its limit."""
    sq.set_config(connection=None, memory="4GB")
    assert engine._memory_limit(engine._connection()) == 2 * 10**9


def test_the_shared_connection_follows_a_new_budget():
    """Changing the budget re-applies the limit on the shared connection (R3)."""
    default = engine._memory_limit(engine._connection())
    con = engine._connection()
    sq.set_config(memory="2GB")
    assert engine._memory_limit(con) == 10**9
    sq.set_config(memory=None)
    assert engine._memory_limit(con) == default


def test_a_budget_the_shared_connection_refuses_changes_nothing():
    """While sqlearn's own connection runs a query, a new budget is refused
    there, and the session keeps the old one."""
    sq.set_config(memory="4GB")
    con = engine._connection()
    entered, release = threading.Event(), threading.Event()

    def wait(x: int) -> int:
        entered.set()
        release.wait(30)
        return x

    con.create_function("wait", wait, return_type=duckdb.sqltypes.BIGINT)
    query = threading.Thread(target=lambda: con.sql("SELECT wait(1)").fetchall())
    query.start()
    try:
        assert entered.wait(30)
        with pytest.raises(duckdb.Error):
            sq.set_config(memory="2GB")
        assert sq.get_config().memory == 4 * 10**9
    finally:
        release.set()
        query.join()
    assert engine._memory_limit(con) == 2 * 10**9


def test_a_busy_connection_is_taken_without_its_write_count():
    """A connection running a query is taken all the same; the write count
    (#115) is not installed on it then, so every read of its tables hashes:
    in doubt, never a stale key."""
    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT 1 AS x")
    entered, release = threading.Event(), threading.Event()

    def wait(x: int) -> int:
        entered.set()
        release.wait(30)
        return x

    con.create_function("wait", wait, return_type=duckdb.sqltypes.BIGINT)
    query = threading.Thread(target=lambda: con.sql("SELECT wait(1)").fetchall())
    query.start()
    try:
        assert entered.wait(30)
        sq.set_config(connection=con)
        assert sq.get_config().connection is con
    finally:
        release.set()
        query.join()
    start = engine._full_reads()
    first = _native.read("t").key
    second = _native.read("t").key
    assert engine._full_reads() - start == 2
    assert first == second == engine._fresh_key("t")
    engine._reset_session()
    con.close()


def test_the_shared_connection_reads_python_objects():
    """sqlearn's own connection is duckdb-python's, so it reads a Python
    object by its name (its replacement scan)."""
    numbers = pandas.DataFrame({"x": [42]})  # noqa: F841
    assert engine._connection().sql("SELECT x FROM numbers").fetchall() == [(42,)]


def test_config_from_another_thread_is_seen():
    """A thread's `set_config` is seen by the main thread: one session a process."""
    con = duckdb.connect()

    def configure():
        sq.set_config(out="polars", connection=con, memory="3GB")

    thread = threading.Thread(target=configure)
    thread.start()
    thread.join()
    assert sq.get_config() == sq.Config(out="polars", connection=con, memory=3 * 10**9)
    assert engine._connection() is con


def test_the_config_is_frozen():
    """`Config` is a value: its fields cannot be set."""
    with pytest.raises(AttributeError):
        sq.get_config().out = "pandas"  # ty: ignore[invalid-assignment]
