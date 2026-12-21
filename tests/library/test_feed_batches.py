"""The read held open (#82, G4): a query's rows read in batches on the
session's connection, a model's own Python run between them, by the private
seam `_read_batches_for_test` (spec §4.4 and §4.7 of
docs/specs/native-engine-g4-hand-overs.md)."""

import importlib.util
import itertools
import subprocess
import sys
import textwrap
import threading

import duckdb
import numpy as np
import pytest

import sqlearn as sq
from sqlearn.errors import SqlearnError
from tests.library._contract import (
    engine,
    fresh_session,  # noqa: F401 - autouse fixture
)

# DuckDB makes Polars' and Arrow's forms through pyarrow, which has no Windows
# arm64 wheel: only there are their cases left out, rather than skipped.
FRAMES = (
    ("pandas",)
    if sys.platform == "win32" and importlib.util.find_spec("pyarrow") is None
    else ("pandas", "polars", "arrow")
)

each_frame = pytest.mark.parametrize("form", FRAMES)
each_form = pytest.mark.parametrize("form", ["numpy", *FRAMES])

# What a child Python runs first: a session on a table of 400,000 rows written
# out of order, and `batches`, which reads it whole through a model, checks
# every row it was given and says how the read ended. A hang prints every
# thread's place and ends the child by itself, daemons included.
CHILD = """
import faulthandler, signal, sys, threading, time
faulthandler.dump_traceback_later(25, exit=True)
import _duckdb
import duckdb
import numpy as np
import sqlearn as sq
from sqlearn import _native
engine = _native.load(_duckdb.__file__)
ROWS = 400_000
con = duckdb.connect()
con.execute(f"CREATE TABLE t AS SELECT range AS i, range * 2.0::DOUBLE AS d "
            f"FROM range({ROWS}) ORDER BY hash(range)")
sq.set_config(connection=con)

def batches(model, sql="SELECT * FROM t ORDER BY i"):
    seen = []
    def call(x, rows):
        seen.append((x[:, 0].copy(), rows))
        model(len(seen))
    error = None
    try:
        engine._read_batches_for_test(con.sql(sql), "numpy", ["d"], "i", 65_536, call)
    except Exception as raised:
        error = raised
    read = np.concatenate([np.array(rows) for _, rows in seen])
    assert (read == np.arange(len(read))).all(), "a wrong row"
    assert (np.concatenate([d for d, _ in seen]) == 2.0 * read).all(), "a wrong value"
    assert error is not None or len(read) == ROWS, f"cut short at {len(read)}"
    return error

def usable():
    assert con.execute("SELECT 7").fetchall() == [(7,)]
    sq.scale.standard("d").learn("t")
"""


def child(code):
    """Run `code` after `CHILD` in a Python of its own, bounded at 30 s;
    return what it printed."""
    done = subprocess.run(
        [sys.executable, "-c", CHILD + textwrap.dedent(code)],
        check=False,
        timeout=30,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert done.returncode == 0, (
        f"the child exited {done.returncode}:\n{done.stdout}\n{done.stderr}"
    )
    return done.stdout


def read(sql, form, columns, call, *, rows=4, **known):
    """Read a query of the session's connection in batches of `rows` rows,
    numbered by its column `row`, and give each to `call`."""
    relation = engine._connection().sql(sql)
    engine._read_batches_for_test(relation, form, columns, "row", rows, call, **known)


def gathered(sql, form, columns, **options):
    """Return every batch of a read, as `(X, row numbers)`."""
    kept = []
    read(sql, form, columns, lambda *batch: kept.append(batch), **options)
    return kept


def lists_of(form, x, name):
    """Return a text feature's list of categories and its values."""
    if form == "pandas":
        values = x[name]
        assert values.dtype == "category", values.dtype
        plain = [None if v is np.nan or v != v else v for v in values]
        return values.cat.categories.tolist(), plain
    if form == "polars":
        return x[name].dtype.categories.to_list(), x[name].to_list()
    values = x.column(name).combine_chunks()
    return values.dictionary.to_pylist(), values.to_pylist()


def test_numpy_batches_are_float_matrices():
    """Ten rows in batches of four: each a float64 matrix of the model's own
    to write to, a NULL as NaN, beside the caller's own row numbers."""
    batches = gathered(
        "SELECT 100 - i AS row, CASE WHEN i <> 5 THEN i END AS a, i % 2 = 0 AS b "
        "FROM range(10) r(i) ORDER BY i",
        "numpy",
        ["b", "a"],
    )
    assert [x.shape for x, _ in batches] == [(4, 2), (4, 2), (2, 2)]
    for x, _ in batches:
        assert x.dtype == "float64"
        assert x.flags.c_contiguous
        assert x.flags.writeable
    np.testing.assert_array_equal(
        np.concatenate([x for x, _ in batches]),
        [[float(i % 2 == 0), np.nan if i == 5 else i] for i in range(10)],
    )
    assert [rows for _, rows in batches] == [
        [100, 99, 98, 97],
        [96, 95, 94, 93],
        [92, 91],
    ]


@each_frame
def test_batches_arrive_in_the_form(form):
    """Text is the form's categories in every batch: the known list first, so
    a known value's code never changes, then the batch's own new values, which
    the next batch does not keep; an ENUM keeps its declared list; JSON is
    text. The caller's lists are not changed."""
    con = engine._connection()
    # JSON would be an extension type of Arrow's own, no text.
    con.execute("SET arrow_lossless_conversion = true")
    con.execute("CREATE TYPE mood AS ENUM ('sad', 'ok', 'never')")
    known = {"c": ["b", "a"]}
    batches = gathered(
        "SELECT i AS row, c, n, m::mood AS m, j::JSON AS j FROM (VALUES "
        "(0, 'a', 1, 'ok', '1'), (1, 'z', 2, 'sad', '2'), (2, 'y', 3, NULL, '1'), "
        "(3, 'b', 4, 'ok', '1'), (4, 'a', 5, 'ok', '3')) v(i, c, n, m, j) ORDER BY i",
        form,
        ["n", "c", "m", "j"],
        rows=3,
        categories=known,
    )
    assert [rows for _, rows in batches] == [[0, 1, 2], [3, 4]]
    first, second = (x for x, _ in batches)
    for x in (first, second):
        names = x.column_names if form == "arrow" else x.columns
        assert list(names) == ["n", "c", "m", "j"]
        assert lists_of(form, x, "m")[0] == ["sad", "ok", "never"]
    assert lists_of(form, first, "c") == (["b", "a", "y", "z"], ["a", "z", "y"])
    assert lists_of(form, second, "c") == (["b", "a"], ["b", "a"])
    assert lists_of(form, first, "m")[1] == ["ok", "sad", None]
    assert lists_of(form, first, "j") == (["1", "2"], ["1", "2", "1"])
    assert lists_of(form, second, "j") == (["1", "3"], ["1", "3"])
    assert known == {"c": ["b", "a"]}


@each_frame
def test_batches_are_the_whole_frame_whatever_the_users_settings(form):
    """The batches together are the frame a hand-over gives, types included,
    under settings of the user's that reorder rows DuckDB holds or change what
    it converts to: a batch is converted on another connection, which has the
    user's session settings too."""
    con = engine._connection()
    con.execute("SET TimeZone = 'Asia/Tokyo'")
    con.execute("SET preserve_insertion_order = false")
    con.execute("SET default_order = 'DESC'")
    con.execute("SET arrow_large_buffer_size = true")
    sql = (
        "SELECT i AS row, i AS a, TIMESTAMPTZ '2026-01-01 00:00:00+00' "
        "+ to_seconds(i) AS t, [i, NULL] AS l FROM range(300000) r(i) ORDER BY i ASC"
    )
    columns = ["a", "t", "l"]
    batches = gathered(sql, form, columns, rows=100_000)
    whole, _, _ = engine._hand_over(con.sql(sql), form, columns, None)
    assert [rows[0] for _, rows in batches] == [0, 100_000, 200_000]
    for x, rows in batches:
        assert rows == list(range(rows[0], rows[0] + 100_000))
        if form == "pandas":
            import pandas as pd

            part = whole.iloc[rows].reset_index(drop=True)
            pd.testing.assert_frame_equal(x, part)
        else:
            assert x.schema == whole.schema
            assert x.equals(whole.slice(rows[0], 100_000))


@each_form
@pytest.mark.parametrize(
    ("rows", "columns", "sizes"),
    [(0, ["a"], [0]), (5, [], [4, 1]), (4, ["a"], [4])],
    ids=["no rows", "no columns", "one full batch"],
)
def test_the_edges_of_a_read(form, rows, columns, sizes):
    """No rows is one empty batch; no features are rows alone; a query whose
    rows fill the batch exactly gives no empty one after."""
    batches = gathered(
        f"SELECT i AS row, i AS a FROM range({rows}) r(i) ORDER BY i", form, columns
    )
    assert [len(numbers) for _, numbers in batches] == sizes
    for x, numbers in batches:
        width = x.shape[1]
        assert width == len(columns)
        if columns or form in ("numpy", "pandas"):
            assert x.shape[0] == len(numbers)


def test_pandas_batches_need_no_pyarrow():
    """With pyarrow blocked, which DuckDB's own Arrow form then shows, pandas'
    batches arrive with their categories."""
    child("""
    sys.modules["pyarrow"] = None
    try:
        con.sql("SELECT 1 AS a").to_arrow_table()
    except ImportError:
        pass
    else:
        raise AssertionError("pyarrow is not blocked")
    kept = []
    engine._read_batches_for_test(
        con.sql("SELECT i AS row, i AS a, 'v' || i % 2 AS c FROM range(5) r(i)"),
        "pandas", ["a", "c"], "row", 3, lambda x, rows: kept.append((x, rows)))
    assert [rows for _, rows in kept] == [[0, 1, 2], [3, 4]]
    assert [x["a"].tolist() for x, _ in kept] == [[0, 1, 2], [3, 4]]
    assert kept[1][0]["c"].tolist() == ["v1", "v0"]
    assert sys.modules["pyarrow"] is None
    """)


@each_form
def test_a_batch_kept_is_unchanged_by_the_next(form):
    """A model may keep what it was given: each batch has memory of its own,
    read after the read is over."""
    kept = gathered(
        "SELECT i AS row, i AS a FROM range(20000) r(i) ORDER BY i",
        form,
        ["a"],
        rows=5000,
    )
    for x, rows in kept:
        values = x[:, 0] if form == "numpy" else x["a"]
        assert np.asarray(values).tolist() == rows
    assert list(itertools.chain(*(rows for _, rows in kept))) == list(range(20000))


@pytest.mark.parametrize("who", ["its own thread", "a thread it joins"])
def test_a_model_using_the_connection_is_refused(who):
    """A model that runs a query, a relation, a learn, a hand-over or a close
    on the connection its rows are read from: refused naming its method when
    it lets the refusal through; when it hides it, every row still arrives, or
    the read ends naming it. Never a hang, never a wrong row, and the
    connection works after."""
    out = child(f"JOINS = {who == 'a thread it joins'}\n" + USES)
    assert out.split() == ["done"]


USES = """
old = con.sql("SELECT count(*) FROM t")
uses = {
    "execute": lambda: con.execute("SELECT 42").fetchall(),
    "sql": lambda: con.sql("SELECT 42").fetchall(),
    "relation": lambda: old.fetchall(),
    "drop": lambda: con.execute("DROP TABLE t"),
    "commit": lambda: con.commit(),
    "close": lambda: con.close(),
    "learn": lambda: sq.scale.standard("d").learn("t"),
    "hand over": lambda: engine._hand_over(old, "numpy", ["count_star()"], None),
}
sqlearns = {"learn", "hand over"}
for name, use in uses.items():
    for hides in (False, True):
        met = []
        def act():
            try:
                use()
            except Exception as error:
                met.append(error)
        def model(batch):
            if batch != 2:
                return
            if JOINS:
                thread = threading.Thread(target=act, daemon=True)
                thread.start()
                thread.join()
            else:
                act()
            if met and not hides:
                raise met[0]
        error = batches(model)
        case = (name, hides, error, met)
        assert len(met) == 1, case
        if JOINS or name not in sqlearns:
            busy = met[0].__cause__ if name in sqlearns else met[0]
            assert type(busy) is duckdb.ResourceInUseException, case
            assert "use a separate connection from cursor()" in str(met[0]), case
        else:
            assert "from inside the model's Model.predict" in str(met[0]), case
        if hides and (JOINS or name not in sqlearns):
            assert error is None, case
        else:
            assert type(error) is sq.errors.SqlearnError, case
            assert str(error).startswith("Model.predict ran sqlearn, or a query"), case
            assert "Why: " in str(error) and "con.cursor()" in str(error), case
            assert hides or error.__cause__ is met[0], case
        usable()
print("done")
"""


def test_a_model_may_use_its_own_connection():
    """A cursor of the connection being read, or a database of its own, is the
    model's to use, on its thread or another, writing included."""
    child("""
    other = duckdb.connect()
    counts = []
    def model(batch):
        def act():
            con.cursor().execute(f"CREATE TABLE made{batch} AS SELECT 1")
            counts.append(con.cursor().sql("SELECT count(*) FROM t").fetchall())
            counts.append(other.sql("SELECT count(*) FROM range(3)").fetchall())
        act()
        thread = threading.Thread(target=lambda: counts.append(
            con.cursor().sql("SELECT count(*) FROM t").fetchall()), daemon=True)
        thread.start()
        thread.join()
    assert batches(model) is None
    assert len(counts) == 21
    assert set(map(str, counts)) == {f"[({ROWS},)]", "[(3,)]"}
    usable()
    """)


def test_another_thread_may_learn_meanwhile_on_its_turn():
    """While the model runs, no lock of sqlearn's is held: another thread's
    learn on another connection ends though the model waits for it. On the
    connection being read it is refused by DuckDB's true words, and works once
    the read is over."""
    child("""
    other = duckdb.connect()
    other.execute("CREATE TABLE t AS SELECT 1.0 AS d UNION ALL SELECT 3.0")
    said, learned = [], []
    def learn():
        try:
            sq.scale.standard("d").learn("t")
        except sq.errors.SqlearnError as error:
            said.append(str(error))
        sq.set_config(connection=other)
        try:
            learned.append(sq.scale.standard("d").learn("t").learned)
        finally:
            sq.set_config(connection=con)
    def model(batch):
        thread = threading.Thread(target=learn, daemon=True)
        thread.start()
        thread.join()
    assert batches(model) is None
    assert len(learned) == 7, learned
    assert len(said) == 7 and all("connection is in use" in one for one in said), said
    usable()
    """)


@pytest.mark.parametrize("what", ["learn", "query"])
def test_a_thread_calling_without_a_pause_does_not_stop_the_read(what):
    """A thread that calls in a loop with no pause, each call refused, slows
    the read, as any busy Python thread does, but every row arrives."""
    out = child(f"WHAT = {what!r}\n" + SPIN)
    calls, seconds = out.split()
    assert int(calls) > 0
    assert float(seconds) < 20


SPIN = """
calls, stop = [0], threading.Event()
def spin():
    while not stop.is_set():
        try:
            if WHAT == "learn":
                sq.scale.standard("d").learn("t")
            else:
                con.execute("SELECT 42")
        except (duckdb.ResourceInUseException, sq.errors.SqlearnError):
            calls[0] += 1
spinning = threading.Thread(target=spin, daemon=True)
def model(batch):
    if batch == 1:
        spinning.start()
start = time.monotonic()
error = batches(model)
seconds = time.monotonic() - start
stop.set()
# A daemon inside DuckDB's Python as the interpreter ends may crash it (Linux).
spinning.join(10)
assert not spinning.is_alive()
assert error is None, error
print(calls[0], round(seconds, 3))
"""


@each_form
def test_the_models_error_passes_unchanged(form):
    """What the model raises, in any batch, is what the caller gets, the very
    object; the user's transaction and connection go on."""
    con = engine._connection()
    con.execute("BEGIN")
    con.execute("CREATE TABLE kept AS SELECT 7 AS a")
    raised = ZeroDivisionError("the model's own")
    calls = []

    def call(x, rows):
        calls.append(rows)
        if len(calls) == 2:
            raise raised

    with pytest.raises(ZeroDivisionError) as caught:
        read("SELECT i AS row, i AS a FROM range(1000000) r(i)", form, ["a"], call)
    assert caught.value is raised
    assert calls == [[0, 1, 2, 3], [4, 5, 6, 7]]
    assert con.sql("FROM kept").fetchall() == [(7,)]
    con.execute("COMMIT")
    assert gathered("SELECT 1 AS row, 2 AS a", form, ["a"])[0][1] == [1]


@pytest.fixture
def own():
    """A database of a model's own, with the refusals DuckDB gives on it:
    `own("unfinished")` after an `execute()` left unfinished, `own("reader")`
    while an Arrow reader is open, `own("busy")` while another thread's query
    runs on it."""
    con = duckdb.connect()
    held = []
    started, finish = threading.Event(), threading.Event()

    def hold(x):
        started.set()
        finish.wait(20)
        return x

    con.create_function("hold", hold, ["BIGINT"], "BIGINT")
    runner = threading.Thread(
        target=lambda: con.execute("SELECT hold(1)").fetchall(), daemon=True
    )

    def refusal(kind):
        if kind == "busy":
            runner.start()
            assert started.wait(20)
        elif kind == "reader":
            held.append(con.sql("FROM range(10000000)").to_arrow_reader(1000))
        else:
            con.execute("FROM range(10000000)").fetchone()
        try:
            con.sql("SELECT 1").fetchall()
        except duckdb.ResourceInUseException as error:
            return error
        raise AssertionError("not refused")

    yield refusal
    finish.set()
    if runner.ident is not None:
        runner.join(20)


@pytest.mark.parametrize(
    ("kind", "wrapped"),
    [
        ("unfinished", False),
        ("unfinished", True),
        ("busy", True),
        *([("reader", False), ("reader", True)] if "arrow" in FRAMES else []),
    ],
)
def test_a_models_error_of_its_own_database_passes_unchanged(own, kind, wrapped):
    """DuckDB's refusal on a database of the model's own is the model's error:
    raised bare, when DuckDB's words say it is not the connection being read,
    or behind an exception of the model's, the caller gets the very object."""
    refusal = raised = own(kind)
    if wrapped:
        raised = ValueError("mine")

    def call(x, rows):
        if wrapped:
            raise raised from refusal
        raise raised

    with pytest.raises(type(raised)) as caught:
        read("SELECT 1 AS row, 2 AS a", "numpy", ["a"], call)
    assert caught.value is raised
    assert caught.value.__cause__ is (refusal if wrapped else None)


def test_a_models_error_behind_sqlearns_refusal_passes_unchanged():
    """An exception of the model's own raised from a refusal of the connection
    being read is still its own."""
    con = engine._connection()
    raised = ValueError("mine")

    def call(x, rows):
        try:
            con.execute("SELECT 1")
        except duckdb.ResourceInUseException as error:
            raise raised from error

    with pytest.raises(ValueError, match="mine") as caught:
        read("SELECT 1 AS row, 2 AS a", "numpy", ["a"], call)
    assert caught.value is raised


def test_a_busy_connection_of_the_models_own_is_refused_in_words_true_of_it(own):
    """DuckDB says "busy" alike of the connection being read and of the
    model's own, so that one, bare, is refused naming the method, in words
    true of both, DuckDB's error as its cause."""
    refusal = own("busy")

    def call(x, rows):
        raise refusal

    with pytest.raises(SqlearnError, match="a query on a busy connection") as caught:
        read("SELECT 1 AS row, 2 AS a", "numpy", ["a"], call)
    assert caught.value.__cause__ is refusal


@each_frame
def test_a_batch_out_of_memory_is_not_told_to_stream(form):
    """DuckDB running out of memory while it converts a batch: the fixes are
    a read's own, which streams already."""
    con = engine._connection()
    con.execute("SET temp_directory = ''")
    con.execute("SET threads = 1")
    con.execute("SET max_streaming_buffer_size = '16KB'")

    def call(x, rows):
        con.cursor().execute("SET memory_limit = '1MB'")

    with pytest.raises(SqlearnError) as caught:
        read(
            "SELECT i AS row, i AS a, i::VARCHAR || repeat('x', 50) AS c "
            "FROM range(400000) r(i)",
            form,
            ["a", "c"],
            call,
            rows=100_000,
        )
    message = str(caught.value)
    assert message.startswith("DuckDB ran out of memory while reading the data")
    assert "hand over fewer rows or columns" in message
    assert "stream" not in message


@each_form
@pytest.mark.parametrize("way", ["in batches", "whole"])
def test_an_unfinished_execute_is_refused_as_it_is(form, way):
    """A connection holding the user's unfinished `execute()` is refused as a
    learn refuses it, saying what to do; the user's result is kept."""
    con = engine._connection()
    rows = con.sql("SELECT 1 AS row, 2 AS a")
    con.execute("FROM range(10000000)").fetchone()
    ways = {
        "whole": lambda: engine._hand_over(rows, form, ["a"], None),
        "in batches": lambda: engine._read_batches_for_test(
            rows, form, ["a"], "row", 4, lambda *_: pytest.fail("ran")
        ),
    }
    with pytest.raises(SqlearnError) as caught:
        ways[way]()
    message = str(caught.value)
    assert message.startswith("sqlearn's connection has an unfinished result from")
    assert "Fix: fetch the rest of it or call abort()" in message
    assert con.fetchone() == (1,)


@each_form
def test_a_close_as_the_read_opens_gives_whole_rows_or_an_error(form):
    """`con.close()` on another thread at every moment of a read's opening,
    one queued behind it among them: each read gives every row or fails with
    an error, never a crash, never a wrong row."""
    out = child(f"FORM = {form!r}\n" + CLOSES)
    # How many were met by a queued close is the machine's timing: printed
    # for a look, not asserted.
    assert int(out.split()[0]) > 0


# The closing threads are let go from `signal.getsignal`, which sqlearn asks
# just before it opens the read, each after a spin of its own.
CLOSES = """
import itertools
sys.setswitchinterval(1e-6)
gate = threading.Event()
THREADS = 6
getsignal = signal.getsignal
def asked(number):
    gate.set()
    return getsignal(number)
signal.getsignal = asked
expected, queued = list(range(3000)), 0
end = time.monotonic() + 4
for turn in itertools.count():
    if time.monotonic() > end:
        break
    one = duckdb.connect()
    sq.set_config(connection=one)
    relation = one.sql("SELECT i AS row, i AS a FROM range(3000) r(i)")
    gate.clear()
    closed, during, got = [], [], []
    def closing(spins):
        gate.wait(10)
        for _ in range(spins):
            pass
        try:
            one.close()
            closed.append(True)
        except duckdb.ResourceInUseException:
            pass
    threads = [
        threading.Thread(target=closing, args=(at * (turn % 10) * 5,), daemon=True)
        for at in range(THREADS)
    ]
    for thread in threads:
        thread.start()
    def call(x, rows):
        # The read holds the connection, so a close that is over was queued
        # behind its opening.
        during.extend(closed)
        got.extend(rows)
    try:
        engine._read_batches_for_test(relation, FORM, ["a"], "row", 1000, call)
    except (duckdb.Error, sq.errors.SqlearnError) as error:
        assert type(error) is not sq.errors.InternalError, error
        assert got == expected[:len(got)]
    else:
        assert got == expected
    gate.set()
    for thread in threads:
        thread.join(10)
        assert not thread.is_alive()
    queued += bool(during)
print(turn, queued)
"""


def test_a_models_mark_gives_the_outer_one_back():
    """A method that runs inside another's: once it is over, sqlearn called
    from the outer one is refused naming that one, never let in."""
    calls = []

    def outer():
        calls.append("outer")
        sq.set_config(out="numpy")

    with pytest.raises(SqlearnError) as caught:
        read(
            "SELECT 1 AS row, 2 AS a",
            "numpy",
            ["a"],
            lambda *_: calls.append("inner"),
            after=outer,
        )
    assert calls == ["inner", "outer"]
    assert str(caught.value).startswith("Model.partial_fit ran sqlearn")
    assert "inside the model's Model.partial_fit" in str(caught.value.__cause__)


def test_an_error_of_the_library_ends_the_read(monkeypatch):
    """What the form's library raises while a batch is made passes unchanged,
    and the connection is free."""
    import pandas as pd

    def fail(*args, **kwargs):
        raise ZeroDivisionError("the library's own")

    with monkeypatch.context() as patched:
        patched.setattr(pd, "Categorical", fail)
        with pytest.raises(ZeroDivisionError, match="the library's own"):
            gathered("SELECT 1 AS row, 'x' AS c", "pandas", ["c"])
    assert engine._connection().sql("SELECT 7").fetchall() == [(7,)]


@each_form
def test_a_query_failing_in_a_later_batch_is_refused(form):
    """DuckDB's failure after batches were given is the hand-over's refusal
    with its reason; the connection works after."""
    con = engine._connection()
    con.execute("SET threads = 1")
    con.execute("SET max_streaming_buffer_size = '16KB'")  # nothing read ahead
    calls = []
    with pytest.raises(SqlearnError) as caught:
        read(
            "SELECT i AS row, CASE WHEN i < 300000 THEN i ELSE error('broken') END "
            "AS a FROM range(400000) r(i)",
            form,
            ["a"],
            lambda x, rows: calls.append(len(rows)),
            rows=10_000,
        )
    message = str(caught.value)
    assert message.startswith("DuckDB failed while it read the data for the model. Why")
    assert "broken" in message
    # The last whole batch before it shares its chunk with the failing row.
    assert calls == [10_000] * 29
    assert con.sql("SELECT 7").fetchall() == [(7,)]


def test_a_feature_that_is_no_number_is_refused_before_the_model_runs():
    """Text in a numpy read is refused as a hand-over refuses it, and the
    connection is free after."""
    calls = []
    with pytest.raises(SqlearnError, match="column 'c' reaches the model as VARCHAR"):
        read("SELECT 1 AS row, 'x' AS c", "numpy", ["c"], lambda *_: calls.append(1))
    assert calls == []
    assert engine._connection().sql("SELECT 7").fetchall() == [(7,)]


def test_the_rows_read_may_be_made_by_python():
    """DuckDB's threads need the interpreter for a frame of Python objects and
    a Python function, while the model holds it and while the read is closed
    half-way: no hang, every row right."""
    child("""
    import pandas as pd
    frame = pd.DataFrame({"i": np.arange(300_000), "o": pd.Series(
        [str(i) for i in range(300_000)], dtype=object)})
    con.register("frame", frame)
    con.create_function("same", lambda x: x, ["VARCHAR"], "VARCHAR")
    def slow(x):  # a chunk of rows takes a while, on a clock of any grain
        if int(x) % 64 == 0:
            time.sleep(0.001)
        return x
    con.create_function("slow", slow, ["VARCHAR"], "VARCHAR")
    con.execute("SET max_streaming_buffer_size = '256KB'")
    def rows(call, name="same", size=50_000):
        engine._read_batches_for_test(
            con.sql(f"SELECT i, {name}(o) AS o FROM frame"), "pandas", ["o"], "i",
            size, call)
    got = []
    def model(x, numbers):
        sum(range(100_000))
        got.extend(x["o"].tolist())
    rows(model)
    assert got == [str(i) for i in range(300_000)]
    def stops(x, numbers):
        raise ZeroDivisionError
    for _ in range(3):
        try:
            rows(stops, "slow", 5000)
        except ZeroDivisionError:
            pass
        usable()
    """)


def test_an_interrupt_of_duckdbs_ends_the_read_as_duckdbs():
    """`con.interrupt()` is never refused: called by the model it ends the
    read with DuckDB's own exception, and the connection works after."""
    con = engine._connection()
    with pytest.raises(duckdb.InterruptException):
        read(
            "SELECT i AS row, i AS a FROM range(5000000) r(i)",
            "numpy",
            ["a"],
            lambda *_: con.interrupt(),
        )
    assert con.sql("SELECT 7").fetchall() == [(7,)]
    sq.scale.standard("a").learn(con.sql("SELECT 1.0 AS a"))


@pytest.mark.parametrize("where", ["the model", "the query", "between"])
def test_a_ctrl_c_between_and_inside_batches(where):
    """A Ctrl-C in the model's code, while DuckDB computes a batch, or while
    the read waits between two for its turn, is the user's KeyboardInterrupt,
    at once; the read is closed and the connection works after."""
    child(f"WHERE = {where!r}\n" + CTRL_C)


# "between": another thread learns on a connection of its own, and its step
# holds sqlearn's turn, so the read waits; the signal comes then. The next
# batch would take half a minute.
CTRL_C = """
def slow(x):
    if x == 5000 and WHERE == "the query":
        signal.raise_signal(signal.SIGINT)
    if x >= 5000:
        time.sleep(0.001)
    return x
con.create_function("slow", slow, ["BIGINT"], "BIGINT")
con.execute("SET threads = 1")
con.execute("SET max_streaming_buffer_size = '16KB'")  # nothing read ahead
other = duckdb.connect()
other.execute("CREATE TABLE t AS SELECT 1.0 AS d")
has_turn, sent = threading.Event(), []
class Holding(sq.Step):
    dynamic = True
    def to_learn(self, x):
        has_turn.set()
        time.sleep(0.5)
        sent.append(time.monotonic())
        signal.raise_signal(signal.SIGINT)
        time.sleep(0.2)
        return {"top": sq.agg.max(x)}
    def to_apply(self, x, learned):
        return x
def learn():
    sq.set_config(connection=other)
    Holding(["d"]).learn("t")
calls = []
threads = []
def call(x, rows):
    calls.append(len(rows))
    if WHERE == "the model" and len(calls) == 2:
        signal.raise_signal(signal.SIGINT)
    if WHERE == "between":
        threads.append(threading.Thread(target=learn, daemon=True))
        threads[0].start()
        assert has_turn.wait(20)
late = "slow(i)"
if WHERE == "between":  # DuckDB's own, which gives Python no chance to raise
    late = "CASE WHEN i < 5000 THEN i ELSE i + sleep_ms(10 + i % 2)::BIGINT END"
rows = con.sql(f"SELECT i, {late} AS a FROM range(60000) r(i)")
size = 4096 if WHERE == "between" else 1000
try:
    engine._read_batches_for_test(rows, "numpy", ["a"], "i", size, call)
except KeyboardInterrupt:
    caught = time.monotonic()
else:
    raise AssertionError("not interrupted")
if WHERE == "between":
    threads[0].join(20)
    assert calls == [4096], calls
    assert caught - sent[0] < 8, caught - sent[0]
    sq.set_config(connection=con)
elif WHERE == "the model":
    assert len(calls) == 2, calls
usable()
"""


def test_the_interpreter_may_end_while_a_model_runs():
    """The main thread ends while a daemon's model waits in the middle of a
    batch: the process ends by itself. (One that runs Python code just then may
    crash it on Linux before Python 3.14, as a step's method in a learn, or a
    query of duckdb's alone, does: Python ends such a thread inside C++.)"""
    child("""
    inside = threading.Event()
    def model(batch):
        inside.set()
        time.sleep(60)
    threading.Thread(target=batches, args=(model,), daemon=True).start()
    assert inside.wait(20)
    """)
