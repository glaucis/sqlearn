"""The private hand-over (#82, G4): a relation's features as one float64
matrix numpy owns, and its target as DuckDB's own array, from one run of its
query (spec §4.2, §4.3, §4.6 and §4.7 of
docs/specs/native-engine-g4-hand-overs.md)."""

import gc
import threading

import duckdb
import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import sqlearn as sq
from sqlearn.errors import InternalError, SqlearnError
from tests.library._contract import (
    engine,
    finishes_within,
    fresh_session,  # noqa: F401 - autouse fixture
)


def relation(sql):
    """Return a relation of the session's connection."""
    return engine._connection().sql(sql)


def hand_over(sql, columns, target=None, **named):
    """Hand the rows of a query over as numpy, which has no categories."""
    x, y, categories = engine._hand_over(
        relation(sql), "numpy", columns, target, **named
    )
    assert categories == {}
    return x, y


def count_calls(name):
    """Add `name(x)`, which gives x back, to the session's connection; return
    the list holding every x it was called with."""
    calls: list[int] = []

    def call(x: int) -> int:
        calls.append(x)
        return x

    engine._connection().create_function(name, call, ["BIGINT"], "BIGINT")
    return calls


def test_the_features_are_one_float_matrix():
    """An integer, a DOUBLE and a BOOLEAN column, in the order asked, as one
    row-major float64 matrix that may be written to; a NULL is NaN."""
    x, y = hand_over(
        "SELECT * FROM (VALUES (1, 2.5::DOUBLE, true), (3, NULL, false)) v(a, b, c)",
        ["b", "a", "c"],
    )
    assert y is None
    assert x.dtype == "float64"
    assert x.flags.c_contiguous
    assert x.flags.writeable
    assert not x.flags.owndata  # the engine's memory, not a copy of it
    assert x.shape == (2, 3)
    np.testing.assert_array_equal(x, [[2.5, 1.0, 1.0], [np.nan, 3.0, 0.0]])


@pytest.mark.parametrize(
    ("rows", "columns"), [(0, ["a", "b"]), (3, [])], ids=["no rows", "no columns"]
)
def test_an_empty_matrix_keeps_its_shape(rows, columns):
    """No rows, or no features, is a matrix of that shape, and the target
    has a value for each row."""
    x, y = hand_over(
        f"SELECT i AS a, i AS b, i AS y FROM range({rows}) r(i)", columns, "y"
    )
    assert x.shape == (rows, len(columns))
    assert x.dtype == "float64"
    assert y.dtype == "int64"
    assert y.tolist() == list(range(rows))


@pytest.mark.parametrize(
    ("values", "dtype", "expected"),
    [
        ("(3::BIGINT), (1), (2)", "int64", [3, 1, 2]),
        ("(0.5::DOUBLE), (-1.5), (2)", "float64", [0.5, -1.5, 2.0]),
        ("(true), (false), (true)", "bool", [True, False, True]),
        ("('yes'), ('no'), ('é')", "object", ["yes", "no", "é"]),
    ],
    ids=["BIGINT", "DOUBLE", "BOOLEAN", "VARCHAR"],
)
def test_the_target_is_duckdbs_array(values, dtype, expected):
    """The target arrives as `fetchnumpy` gives that column, never masked,
    in the rows' order."""
    x, y = hand_over(f"SELECT 1 AS a, y FROM (VALUES {values}) v(y)", ["a"], "y")
    assert x.shape == (3, 1)
    assert type(y) is np.ndarray
    assert y.dtype == dtype
    assert y.tolist() == expected


def test_an_enum_target_is_text_without_pandas():
    """`fetchnumpy` needs pandas for an ENUM; the target arrives as text, so
    a child process with pandas blocked gets it."""
    finishes_within(
        """
import sys
sys.modules["pandas"] = None
con.execute("CREATE TYPE mood AS ENUM ('sad', 'ok')")
rows = con.sql("SELECT i AS a, (CASE WHEN i = 1 THEN 'sad' ELSE 'ok' END)::mood AS y "
               "FROM range(3) r(i)")
x, y, _ = engine._hand_over(rows, "numpy", ["a"], "y")
import numpy
assert type(y) is numpy.ndarray, type(y)
assert y.dtype == object, y.dtype
assert y.tolist() == ["ok", "sad", "ok"], y
assert x.tolist() == [[0.0], [1.0], [2.0]], x
""",
        60,
    )


@pytest.mark.parametrize(
    ("named", "shown"), [({}, "churned"), ({"named": "Churned?"}, "Churned?")]
)
def test_a_missing_target_is_refused_naming_it(named, shown):
    """A NULL in the target is refused, counted, under the name the caller
    gives it, else the column's own."""
    with pytest.raises(SqlearnError) as caught:
        hand_over(
            "SELECT * FROM (VALUES (1, 'a'), (2, NULL), (3, NULL)) v(a, churned)",
            ["a"],
            "churned",
            **named,
        )
    assert str(caught.value) == (
        f"the target '{shown}' is missing in 2 row(s). Why: a model learns only from "
        "rows whose answer is known. Fix: leave those rows out of the data passed to "
        "train."
    )


def test_a_nan_target_is_not_missing():
    """A NaN is a value: it reaches the model."""
    _, y = hand_over(
        "SELECT * FROM (VALUES (1, 'nan'::DOUBLE), (2, 0.5)) v(a, y)", ["a"], "y"
    )
    assert type(y) is np.ndarray
    np.testing.assert_array_equal(y, [np.nan, 0.5])


def test_data_that_does_not_fit_is_refused_before_it_is_read():
    """3,000,000 DOUBLEs are 24 MB, over the 15 MB a budget of 30 MB leaves
    the hand-over: refused with the stream as a way out, no row computed."""
    sq.set_config(memory="30MB")
    calls = count_calls("probe")
    with pytest.raises(SqlearnError, match='feed="stream"'):
        hand_over("SELECT probe(i)::DOUBLE AS a FROM range(3000000) r(i)", ["a"])
    assert calls == []


def test_the_array_outlives_the_relation_and_the_session():
    """The arrays own their memory: the relation dropped and the session
    reset, they are read and written."""
    rows = relation("SELECT i AS a, i::VARCHAR AS y FROM range(100000) r(i)")
    x, y, _ = engine._hand_over(rows, "numpy", ["a"], "y")
    del rows
    engine._reset_session()
    gc.collect()
    view = x[1:]
    del x
    gc.collect()
    view += 1.0
    np.testing.assert_array_equal(view[:, 0], np.arange(2.0, 100001.0))
    assert y[[0, 99999]].tolist() == ["0", "99999"]


@pytest.mark.parametrize(
    "setting",
    ["preserve_insertion_order = false", "default_order = 'DESC'"],
)
def test_the_target_stays_beside_its_row_whatever_the_users_settings(setting):
    """DuckDB may give held rows back in another order under these settings:
    a target equal to the feature stays equal in every row."""
    con = engine._connection()
    con.execute(f"SET {setting}")
    x, y = hand_over("SELECT i AS a, i AS y FROM range(500000) r(i)", ["a"], "y")
    assert x.shape == (500000, 1)
    np.testing.assert_array_equal(x[:, 0], y)


def test_columns_of_any_name_are_handed_over():
    """Names that need quoting, a NUL-free Unicode one, and a feature named
    as the hand-over's own row numbers; a column may be both feature and
    target."""
    x, y = hand_over(
        """SELECT 1 AS "a ""b", 2 AS "__sqlearn_row", 3 AS "é" """,
        ['a "b', "__sqlearn_row", "é"],
        "é",
    )
    assert x.tolist() == [[1.0, 2.0, 3.0]]
    assert y.tolist() == [3]


def test_a_name_a_join_repeats_is_refused_and_the_others_are_handed_over():
    """A join gives `id` and `v` twice: neither is read as the first of the
    two, while a column only one table has is, whatever stands around it."""
    con = engine._connection()
    con.execute(
        "CREATE TABLE l AS SELECT i AS id, 10 * i AS v, i AS a FROM range(3) t(i)"
    )
    con.execute(
        "CREATE TABLE r AS SELECT i AS id, 20 * i AS v, -i AS y FROM range(3) t(i)"
    )
    join = "SELECT * FROM l JOIN r ON l.id = r.id ORDER BY l.id"
    for columns, target in ((["v"], "y"), (["a"], "V")):
        name = target if target == "V" else "v"
        with pytest.raises(SqlearnError) as caught:
            hand_over(join, columns, target)
        assert str(caught.value) == (
            f"the name '{name}' fits more than one column of the data: 'v' and 'v'. "
            "Why: DuckDB reads names that differ only in case as one, so which of them "
            "is meant cannot be told. Fix: rename one of them in the query the data "
            "comes from."
        )
    x, y = hand_over(join, ["a"], "y")
    assert x.tolist() == [[0.0], [1.0], [2.0]]
    assert y.tolist() == [0, -1, -2]


def test_too_little_memory_to_order_the_target_is_refused_with_the_fixes():
    """The matrix streams, but putting the target back in order takes
    DuckDB's memory: running out there is refused as anywhere in the
    hand-over, never DuckDB's own error."""
    con = duckdb.connect()
    con.execute("SET memory_limit = '40MB'")
    con.execute("SET temp_directory = ''")
    con.execute("SET threads = 1")
    sq.set_config(connection=con)
    with pytest.raises(SqlearnError) as caught:
        hand_over("SELECT i AS a, i AS y FROM range(6000000) r(i)", ["a"], "y")
    message = str(caught.value)
    assert message.startswith(
        "DuckDB ran out of memory while reading the data for the model. Why: "
    )
    assert "DuckDB says: Out of Memory Error: could not" in message
    assert hand_over("SELECT 1 AS a, 2 AS y", ["a"], "y")[1].tolist() == [2]


def test_duckdbs_internal_error_while_the_target_is_read_back_is_a_bug(monkeypatch):
    """DuckDB's internal error while it converts the target is raised as the
    engine's, as while the matrix fills, never as DuckDB's own. No query
    makes DuckDB fail so there: its conversion is made to."""

    def fail(self):
        raise duckdb.InternalException("INTERNAL Error: broken\nStack Trace: ...")

    rows = relation("SELECT 1 AS a, 2 AS y")
    with monkeypatch.context() as patched:
        patched.setattr(type(rows), "fetchnumpy", fail)
        with pytest.raises(InternalError) as caught:
            engine._hand_over(rows, "numpy", ["a"], "y")
    message = str(caught.value)
    assert message.startswith(
        "DuckDB failed with an internal error while reading the data for the model"
    )
    assert "DuckDB says: INTERNAL Error: broken\n" in message
    assert engine._hand_over(rows, "numpy", ["a"], "y")[1].tolist() == [2]


# A connection whose memory_limit is over half the budget is warned of, once:
# the user's own hook runs then, in the middle of the hand-over.
HOOK = """
import threading
import warnings
import _duckdb
import duckdb
import sqlearn as sq
from sqlearn import _native
engine = _native.load(_duckdb.__file__)
own = duckdb.connect()
own.execute("SET memory_limit = '1GB'")
sq.set_config(connection=own, memory="1GB")
inner = []
def hand():
    rows = own.sql("SELECT 1 AS a, 2 AS y")
    inner.append(engine._hand_over(rows, "numpy", ["a"], "y"))
def show(*args, **kwargs):
    if THREAD:
        thread = threading.Thread(target=hand)
        thread.start()
        thread.join()
    else:
        hand()
warnings.showwarning = show
x, y, _ = engine._hand_over(own.sql("SELECT 3 AS a, 4 AS y"), "numpy", ["a"], "y")
assert (x.tolist(), y.tolist()) == ([[3.0]], [4])
assert [(x.tolist(), y.tolist()) for x, y, _ in inner] == [([[1.0]], [2])]
"""


@pytest.mark.parametrize("thread", [True, False], ids=["another thread", "its own"])
def test_a_warnings_hook_may_hand_over_itself(thread, tmp_path):
    """The user's `showwarning` hands rows over, on a thread it joins or on
    its own: both hand-overs give their arrays, with no hang. The code is a
    module of its own: in code given to `python -c`, Python fails to place a
    warning of sqlearn's."""
    (tmp_path / "hook.py").write_text(f"THREAD = {thread}\n" + HOOK, encoding="utf-8")
    finishes_within(
        f"import sys\nsys.path.insert(0, {str(tmp_path)!r})\nimport hook\n", 60
    )


# The hook lowers the budget while the hand-over it interrupts has read the
# old one: 3,000,000 rows take 99 MB, which 1 GB holds and 8 MB does not.
LOWERED = """
import warnings
import _duckdb
import duckdb
import sqlearn as sq
from sqlearn import _native
engine = _native.load(_duckdb.__file__)
own = duckdb.connect()
own.execute("SET memory_limit = '1GB'")
sq.set_config(connection=own, memory="1GB")
warned = []
def show(*args, **kwargs):
    warned.append(args)
    sq.set_config(memory="8MB")
warnings.showwarning = show
rows = own.sql("SELECT i AS a, i AS y FROM range(3000000) r(i)")
try:
    engine._hand_over(rows, "numpy", ["a"], "y")
except sq.errors.SqlearnError as error:
    said = str(error)
else:
    said = "not refused"
assert len(warned) == 1, warned
assert "sq.set_config(memory=" in said, said
"""


def test_a_budget_lowered_while_the_hand_over_waits_is_the_one_checked(tmp_path):
    """The budget is read again once the hand-over has its turn: one lowered
    meanwhile, here by the user's `showwarning`, refuses the rows it does not
    hold. A module of its own, as the hook's above."""
    (tmp_path / "lowered.py").write_text(LOWERED, encoding="utf-8")
    finishes_within(
        f"import sys\nsys.path.insert(0, {str(tmp_path)!r})\nimport lowered\n", 60
    )


def test_two_threads_hand_over_one_after_the_other():
    """Two threads handing over on the one connection wait for each other:
    each gets its own rows, its target beside them, every time."""
    con = engine._connection()
    rows = [
        con.sql(f"SELECT i AS a, i AS y FROM range({start}, {start + 50000}) r(i)")
        for start in (0, 1000000)
    ]
    errors: list[BaseException] = []
    barrier = threading.Barrier(2, timeout=30)

    def work(at: int) -> None:
        try:
            barrier.wait()
            for _ in range(20):
                x, y, _ = engine._hand_over(rows[at], "numpy", ["a"], "y")
                assert x.shape == (50000, 1)
                assert y[0] == at * 1000000
                np.testing.assert_array_equal(x[:, 0], y)
        except BaseException as error:  # noqa: BLE001 - shown after the join
            errors.append(error)

    # Daemons: one that hangs fails the test and does not keep pytest from ending.
    threads = [threading.Thread(target=work, args=(at,), daemon=True) for at in (0, 1)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads), "a thread hangs"
    assert not errors, errors


def test_a_hand_over_from_inside_a_steps_method_is_refused():
    """A step's method runs in the middle of sqlearn's own run: a hand-over
    there is refused as sqlearn's, before the connection is touched, and the
    learn names the step."""
    rows = relation("SELECT 1.0::DOUBLE AS a")
    said: list[str] = []

    class Handing(sq.Step):
        """Hands rows over while it learns."""

        def to_learn(self, x):
            """Hand over, keeping the refusal."""
            try:
                engine._hand_over(rows, "numpy", ["a"], None)
            except Exception as error:
                said.append(str(error))
                raise
            return {"top": sq.agg.max(x)}

        def to_apply(self, x, learned):
            """The column less its top."""
            return x - learned.top

    with pytest.raises(
        SqlearnError, match=r"step \(step 1\) ran sqlearn from its to_learn"
    ):
        Handing(["a"]).learn(rows)
    assert said
    assert said[0].startswith("sqlearn was called from inside a step's method")


def test_a_feature_that_is_no_number_is_refused_before_the_query_runs():
    """Text is refused naming the column and its type, and no row is
    computed, not even to count them."""
    calls = count_calls("probe")
    with pytest.raises(
        SqlearnError,
        match="column 'city' reaches the model as VARCHAR, not as a number",
    ):
        hand_over(
            "SELECT probe(i)::VARCHAR AS city FROM range(3) r(i) WHERE probe(i) >= 0",
            ["city"],
        )
    assert calls == []


@pytest.mark.parametrize("form", ["stream", "NumPy"])
def test_a_form_never_handed_over_whole_is_the_engines_error(form):
    """The stream is read in batches, and `sq.Model` has checked a form's
    name, so asking for either is no mistake of the user's."""
    with pytest.raises(InternalError, match=f"the hand-over was asked for '{form}'"):
        engine._hand_over(relation("SELECT 1 AS a"), form, ["a"], None)


# A real SIGINT, raised by DuckDB calling `stop` for the query's first row:
# the memory check's count does not compute that column, so it lands while
# the matrix fills.
CTRL_C = """
import signal
calls = []
def stop(x):
    calls.append(x)
    if len(calls) == 1:
        signal.raise_signal(signal.SIGINT)
    return x
con.create_function("stop", stop, ["BIGINT"], "BIGINT")
con.execute("SET threads = 1")
rows = con.sql(f"SELECT stop(i) AS a, i AS y FROM range({ROWS}) r(i)")
try:
    engine._hand_over(rows, "numpy", ["a"], "y")
except KeyboardInterrupt:
    pass
else:
    raise AssertionError("not interrupted")
assert 0 < len(calls) < 1_000_000, len(calls)
x, y, _ = engine._hand_over(con.sql("SELECT 1 AS a, 2 AS y"), "numpy", ["a"], "y")
assert (x.tolist(), y.tolist()) == ([[1.0]], [2])
"""


@pytest.mark.parametrize("rows", [1, 2_000_000])
def test_a_ctrl_c_while_the_matrix_fills_leaves_the_connection_usable(rows):
    """A Ctrl-C while the matrix fills raises KeyboardInterrupt, whether the
    query was stopped early or had given its last row, and the connection
    hands over after."""
    finishes_within(f"ROWS = {rows}\n" + CTRL_C, 100)


def test_without_numpy_the_refusal_says_to_install_it():
    """numpy missing (blocked in a child process) is refused with the
    command that installs it, before a row is computed."""
    finishes_within(
        """
import sys
calls = []
def probe(x):
    calls.append(x)
    return x
con.create_function("probe", probe, ["BIGINT"], "BIGINT")
rows = con.sql("SELECT probe(i) AS a FROM range(3) r(i)")
sys.modules["numpy"] = None
try:
    engine._hand_over(rows, "numpy", ["a"], None)
except sq.errors.SqlearnError as error:
    said = str(error)
else:
    raise AssertionError("not refused")
assert said.startswith("feed='numpy' needs numpy, which is not installed. Why: "), said
assert "Fix: install it (uv add numpy)" in said, said
assert calls == []
""",
        60,
    )


def whole(bits):
    """Return integers of a signed type of so many bits, its ends included."""
    return st.integers(-(2 ** (bits - 1)), 2 ** (bits - 1) - 1)


# Each type with the values drawn for it, written into SQL as text DuckDB
# casts to the type.
TYPES = {
    "TINYINT": whole(8),
    "BIGINT": whole(64),
    "HUGEINT": whole(128),
    "UBIGINT": st.integers(0, 2**64 - 1),
    "DECIMAL(18, 4)": st.decimals(-(10**13), 10**13, places=4),
    "FLOAT": st.floats(width=32),
    "DOUBLE": st.floats(),
    "BOOLEAN": st.booleans(),
}


@st.composite
def tables(draw):
    """Draw 1 to 5 columns' types and up to 20 rows of their values, NULLs
    among them."""
    types = draw(st.lists(st.sampled_from(list(TYPES)), min_size=1, max_size=5))
    row = st.tuples(*(st.none() | TYPES[one] for one in types))
    return types, draw(st.lists(row, max_size=20))


@settings(deadline=None, database=None, print_blob=True)
@given(tables())
def test_the_matrix_is_duckdbs_own_values(table):
    """Any table of numeric and BOOLEAN columns: the matrix is, bit for bit, the
    one built from DuckDB's cast of each value to DOUBLE."""
    types, rows = table
    names = [f"c{at}" for at in range(len(types))]
    con = engine._connection()
    con.execute(
        "CREATE OR REPLACE TABLE t ("
        + ", ".join(f"{name} {one}" for name, one in zip(names, types, strict=True))
        + ")"
    )
    if rows:
        con.execute(
            "INSERT INTO t VALUES "
            + ", ".join(
                "("
                + ", ".join("NULL" if value is None else f"'{value}'" for value in row)
                + ")"
                for row in rows
            )
        )
    cast = ", ".join(f"CAST({name} AS DOUBLE)" for name in names)
    fetched = con.execute(f"SELECT {cast} FROM t").fetchall()
    expected = np.array(
        [[np.nan if value is None else value for value in row] for row in fetched],
        dtype="float64",
    ).reshape(len(rows), len(names))
    x, _ = hand_over("SELECT * FROM t", names)
    assert x.shape == expected.shape
    assert x.tobytes() == expected.tobytes()


def test_a_ctrl_c_is_not_read_from_duckdbs_own_interrupt():
    """`con.interrupt()` while the matrix fills stays DuckDB's own
    InterruptException, as in a learn."""
    con = engine._connection()

    def stop(x: int) -> int:
        con.interrupt()
        return x

    con.create_function("stop", stop, ["BIGINT"], "BIGINT")
    with pytest.raises(duckdb.InterruptException):
        hand_over("SELECT stop(i) AS a FROM range(2000000) r(i)", ["a"])
    assert hand_over("SELECT 1 AS a", ["a"])[0].tolist() == [[1.0]]
