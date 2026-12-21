"""The private chain runner, ``chain_learn`` and ``chain_apply`` (spec §4.4 of
docs/specs/archived/native-engine-g3-steps.md): a list of steps learned in runs, its
runs and passes reported, and applied as one query; `learn` and `apply` of a
step alone are a chain of one.
"""

import copy
import subprocess
import sys
from typing import Any, ClassVar

import _duckdb
import duckdb
import numpy as np
import pytest
from duckdb import sqltypes

import sqlearn as sq
from sqlearn import _native
from sqlearn.errors import SqlearnError, SqlearnWarning, StepError

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


@pytest.fixture(autouse=True)
def _fresh_session():
    """Each test starts and leaves the session at its defaults."""
    engine._reset_session()
    yield
    engine._reset_session()


def relation(result: object) -> duckdb.DuckDBPyRelation:
    """Return what `apply` handed back with no `out=`: DuckDB's lazy
    relation, as the session's default is."""
    assert isinstance(result, duckdb.DuckDBPyRelation)
    return result


def table() -> str:
    """Write a table with missing values and return its name."""
    engine._connection().execute(
        "CREATE TABLE t AS SELECT * FROM (VALUES (1.0::DOUBLE, 5.0::DOUBLE), "
        "(NULL, 1.0), (2.0, 2.0), (7.0, NULL), (4.0, 9.0)) v(x, y)"
    )
    return "t"


def logged(run) -> list[str]:
    """Return the messages of DuckDB's query log while `run` runs."""
    con = engine._connection()
    con.execute("CALL truncate_duckdb_logs()")
    con.execute("CALL enable_logging('QueryLog')")
    try:
        run()
        return [
            message
            for (message,) in con.sql(
                "SELECT message FROM duckdb_logs WHERE type = 'QueryLog'"
            ).fetchall()
        ]
    finally:
        con.execute("CALL disable_logging()")


def test_a_chain_learns_and_applies_as_its_steps_one_by_one():
    """Imputing the median then scaling, as a chain, learns and applies what
    each step learns alone on the previous one's applied output, written to
    a table. Break: the scaler learns from the raw column: its centre moves."""
    source = table()
    imputer, scaler = sq.impute.median(), sq.scale.standard()
    engine.chain_learn([imputer, scaler], source)

    alone = sq.impute.median().learn(source)
    relation(alone.apply(source)).create("imputed")
    scaled = sq.scale.standard().learn("imputed")
    assert imputer.learned.value == alone.learned.value == {"x": 3.0, "y": 3.5}
    assert scaler.learned.center == scaled.learned.center
    assert scaler.learned.scale == scaled.learned.scale

    chained = relation(engine.chain_apply([imputer, scaler], source))
    by_hand = relation(scaled.apply("imputed"))
    assert chained.columns == by_hand.columns == ["x", "y"]
    assert chained.fetchall() == by_hand.fetchall()


def test_the_chain_reports_its_runs_and_passes():
    """One run for two static steps, each read of the data named with its
    reason: the median's learn stage, its tally and its sort; the scaler's
    mean and rows read with its first pass, then its second pass.
    Break: the sort left out of the passes: four, not five."""
    report = engine.chain_learn([sq.impute.median(), sq.scale.standard()], table())
    assert report == {
        "runs": 1,
        "passes": [
            (0, 1, "median", "l01_median", "the learn stage"),
            (
                0,
                1,
                "median",
                "l01_median_quantile_tally",
                "the exact quantiles' counts",
            ),
            (0, 1, "median", "l01_median_quantile", "the exact quantiles' sort"),
            (0, 2, "standard", "l02_standard_mean", "the learn stage"),
            (
                0,
                2,
                "standard",
                "l02_standard_var",
                "the standard deviation's second pass",
            ),
        ],
    }


def test_learning_a_step_alone_still_runs_one_query():
    """A step alone, and a chain of two static steps, each learn in one
    query: the learn statement runs as a tree, which has no text; besides it
    only the busy check and the input's bind run, no copy, no second read.
    Break: a chain bound by preparing its stages: each bind logs a query."""
    data = engine._connection().sql(f"SELECT * FROM {table()}")
    for run in (
        lambda: sq.scale.standard().learn(data),
        lambda: engine.chain_learn([sq.scale.standard()], data),
        lambda: engine.chain_learn([sq.impute.median(), sq.scale.standard()], data),
    ):
        messages = logged(run)
        assert messages.count("") == 1, messages
        others = [m for m in messages if m and m != "SELECT 1"]
        assert all(m.startswith('SELECT * FROM "__duckdb_source_') for m in others), (
            messages
        )
        assert len(others) <= 1, messages


def cities() -> str:
    """Write a table of a number and a city with a missing value, and return
    its name."""
    engine._connection().execute(
        "CREATE TABLE c AS SELECT * FROM (VALUES (1.0::DOUBLE, 'oslo'), "
        "(4.0, 'rome'), (2.0, NULL), (9.0, 'oslo')) v(x, city)"
    )
    return "c"


def test_a_scaler_with_no_cols_after_onehot_scales_its_columns():
    """A scaler with no `cols` after a one-hot reads every column reaching
    it, the 0/1 columns included: it waits for the encoder's run, two runs,
    and scales each created column by its own mean and spread (numpy's).
    Break: the scaler learns in run 0 on the columns known before: the
    created columns pass through unscaled."""
    source = cities()
    onehot, scaler = sq.encode.onehot("city"), sq.scale.standard()
    report = engine.chain_learn([onehot, scaler], source)
    assert report["runs"] == 2
    assert [p[:3] for p in report["passes"]] == [
        (0, 1, "onehot"),
        (1, 2, "standard"),
        (1, 2, "standard"),
    ]
    out = engine.chain_apply([onehot, scaler], source, "numpy")
    assert list(out) == ["x", "city_oslo", "city_rome", "city_NULL"]
    raw = {
        "x": np.array([1.0, 4.0, 2.0, 9.0]),
        "city_oslo": np.array([1.0, 0.0, 0.0, 1.0]),
        "city_rome": np.array([0.0, 1.0, 0.0, 0.0]),
        "city_NULL": np.array([0.0, 0.0, 1.0, 0.0]),
    }
    for name, values in raw.items():
        expected = (values - values.mean()) / values.std()
        np.testing.assert_allclose(out[name], expected, rtol=1e-15, atol=1e-15)


class Spread(sq.Step):
    """Divide a column by its standard deviation, unless that is zero: the
    step needs the learned value's truth, so it is dynamic. It keeps what
    each call was given."""

    given: ClassVar[list[object]] = []

    def to_learn(self, x):
        """Learn the column's standard deviation."""
        return {"std": sq.agg.std(x)}

    def to_apply(self, x, learned):
        """Leave a constant column at zero; divide the others."""
        type(self).given.append(learned.std)
        if learned.std == 0:
            return x - x
        return x / learned.std


def test_an_undeclared_step_needing_real_values_learns_right():
    """An undeclared step testing `learned.std == 0` is inspected dynamic,
    once per class and settings in a session, and its `to_apply` is then
    given the real values, once a column: a constant column becomes zeros,
    another is divided by its spread (numpy's).
    Break: hand it the learned values as expressions: `if` raises."""
    engine._connection().execute(
        "CREATE TABLE s AS SELECT * FROM (VALUES (1.0::DOUBLE, 5.0::DOUBLE), "
        "(3.0, 5.0), (8.0, 5.0)) v(x, y)"
    )
    Spread.given = []
    spread = Spread()
    report = engine.chain_learn([spread], "s")
    assert report["runs"] == 2
    out = engine.chain_apply([spread], "s", "numpy")
    x = np.array([1.0, 3.0, 8.0])
    np.testing.assert_allclose(out["x"], x / x.std(), rtol=1e-15)
    assert out["y"].tolist() == [0.0, 0.0, 0.0]
    # Learned and applied again, by another step of the class and settings.
    again = Spread()
    engine.chain_learn([again], "s")
    engine.chain_apply([again], "s")
    placeholders = [g for g in Spread.given if isinstance(g, duckdb.Expression)]
    values = [g for g in Spread.given if not isinstance(g, duckdb.Expression)]
    # The inspection's references, twice: its raise is a doubt, asked again.
    assert len(placeholders) == 2, Spread.given
    assert len(values) == 4, Spread.given
    assert all(isinstance(v, float) for v in values)


class Top(sq.Step):
    """Declared dynamic: one 0/1 column named by the learned most common
    value, as a dynamic step may build its names from real values."""

    dynamic = True

    def to_learn(self, x):
        """Learn the most common value."""
        return {"top": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """Flag the rows holding it, under its name."""
        name = f"is_{learned.top}"
        return {name: (x == sq.fn.const(str(learned.top))).cast(sqltypes.INTEGER)}


def test_a_dynamic_steps_to_apply_gets_real_values_on_its_one_call():
    """A dynamic step builds its names and SQL from the real values on the
    first call: `city_is_a`, flagging the rows holding 'a'.
    Break: give the values as expressions first: the name is
    `city_is_'a'`, and every flag 0."""
    data = engine._connection().sql(
        "SELECT * FROM (VALUES ('b'), ('a'), ('a')) v(city)"
    )
    top = Top().learn(data)
    out = relation(top.apply(data))
    assert out.columns == ["city_is_a"]
    assert out.fetchall() == [(0,), (1,), (1,)]


class Failing(sq.Step):
    """Declared dynamic, with a genuine mistake in `to_apply`; it counts its
    calls."""

    dynamic = True
    calls = 0

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """Read a name that does not exist."""
        type(self).calls += 1
        return x + undefined_name  # noqa: F821  # ty: ignore[unresolved-reference]


def test_a_mistake_in_to_apply_reaches_the_user_from_one_call():
    """A NameError in a dynamic step's `to_apply` reaches the caller of
    `learn` as the step's error, the NameError its cause, from its one call
    with the real values, when learn freezes its answer, after the repeat's
    two calls on stand-ins (#126: two raises are one answer). Break: call it
    again with other values after a failure: four calls."""
    data = engine._connection().sql("SELECT * FROM (VALUES (1), (2)) v(n)")
    Failing.calls = 0
    with pytest.raises(StepError) as raised:
        Failing().learn(data)
    assert type(raised.value.__cause__) is NameError
    assert Failing.calls == 3


class Selective(sq.Step):
    """Undeclared: it learns nothing on `a`, so the inspection, on the first
    column, finds it static; on `b` it learns a spread and tests its truth,
    so learning finds it dynamic there."""

    def to_learn(self, x):
        """Learn nothing on `a`, the spread elsewhere."""
        return {} if str(x) == '"a"' else {"std": sq.agg.std(x)}

    def to_apply(self, x, learned):
        """Keep `a`; divide the others by their spread, unless it is zero."""
        if str(x) == '"a"':
            return x
        if learned.std == 0:
            return x - x
        return x / learned.std


def test_a_step_found_dynamic_while_learning_applies_as_it_learned():
    """A step inspected static that learning finds dynamic on the real
    columns is applied as it learned: its `to_apply` gets the real values.
    Break: apply by the inspection's kind: `if learned.std == 0` raises on
    a constant expression."""
    data = engine._connection().sql(
        "SELECT * FROM (VALUES (1.0::DOUBLE, 1.0::DOUBLE), (2.0, 3.0), (3.0, 8.0)) "
        "v(a, b)"
    )
    assert engine._step_kind(Selective(), data) == "static"
    step = Selective()
    engine.chain_learn([step], data)
    out = engine.chain_apply([step], data, "numpy")
    b = np.array([1.0, 3.0, 8.0])
    assert out["a"].tolist() == [1.0, 2.0, 3.0]
    np.testing.assert_allclose(out["b"], b / b.std(), rtol=1e-15)


class Mistaken(sq.Step):
    """Undeclared, with a genuine mistake in `to_apply`; it counts its
    calls."""

    calls = 0

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """Read a name that does not exist."""
        type(self).calls += 1
        return x + undefined_name  # noqa: F821  # ty: ignore[unresolved-reference]


def test_an_undeclared_steps_mistake_is_called_twice_to_inspect_and_once_to_freeze():
    """The inspection calls `to_apply` and, as it raised (a doubt), once
    more to see it raise again, so it is dynamic, not refused; learning a
    dynamic step does not apply it; freezing its answer at the end of
    `learn` calls it once, with the real values, and its NameError reaches
    the user. Break: skip the repeat on a failure: two calls in all; retry
    every failed call: four."""
    data = engine._connection().sql("SELECT * FROM (VALUES (1), (2)) v(n)")
    Mistaken.calls = 0
    with pytest.raises(StepError) as raised:
        Mistaken().learn(data)
    assert str(raised.value).startswith(
        "step (step 1) failed in its to_apply() with NameError: name "
        "'undefined_name' is not defined."
    )
    assert type(raised.value.__cause__) is NameError
    assert Mistaken.calls == 3


def test_an_indicator_keeps_its_input_so_a_later_encoder_waits_for_the_fill():
    """The imputer with its indicator is dynamic and keeps each column it
    reads (keeps_inputs): a one-hot of the text columns after it knows the
    filled city is still text, so it waits for the fill and learns once,
    in run 1, no NULL category among the cities.
    Break: turn keeps_inputs off: the imputer writes the city back while
    saying it is gone, refused as sqlearn's bug (#126 G4)."""
    engine._connection().execute(
        "CREATE TABLE p AS SELECT * FROM (VALUES (1.0::DOUBLE, 'oslo', 'ann'), "
        "(4.0, 'rome', 'bob'), (2.0, NULL, 'ann'), (9.0, 'oslo', 'cy')) "
        "v(x, city, name)"
    )
    imputer = sq.impute.mode("city", indicator=True)
    onehot = sq.encode.onehot(cols=sq.cols.string())
    report = engine.chain_learn([imputer, onehot], "p")
    assert report == {
        "runs": 3,
        "passes": [
            (0, 1, "mode", "l01_mode", "the learn stage"),
            (0, 1, "mode", "l01_mode_mode", "the mode's counts"),
            (1, 2, "onehot", "l02_onehot", "the learn stage"),
        ],
    }
    assert onehot.learned.categories == {
        "city": ["oslo", "rome"],
        "name": ["ann", "bob", "cy"],
    }
    out = relation(engine.chain_apply([imputer, onehot], "p"))
    assert out.columns == [
        "x",
        "city_oslo",
        "city_rome",
        "city_missing",
        "name_ann",
        "name_bob",
        "name_cy",
    ]
    assert out.fetchall()[2] == (2.0, 1, 0, 1, 1, 0, 0)


class Picky(sq.Step):
    """Undeclared: it centres each column by its mean, but on `b` alone it
    reads the mean as a real number, so it needs real values there only."""

    def to_learn(self, x):
        """Learn the column's mean."""
        return {"mean": sq.agg.mean(x)}

    def to_apply(self, x, learned):
        """Centre `a` by the expression; `b` by the mean as a float."""
        if str(x) == '"b"':
            return x - sq.fn.const(float(learned.mean))
        return x - learned.mean


def test_a_step_learned_with_real_values_applies_with_them_in_a_later_run():
    """A step learning in run 0 beside a one-hot, found to need real values
    on `b` though nothing in its run read it, is applied in run 1 (where
    the scaler learns after the encoder) with the real values, as in the
    chain's own apply: the scaler's values are those learned step by step.
    Break: give it the values as expressions in run 1: `float()` raises on
    a constant expression."""
    engine._connection().execute(
        "CREATE TABLE k AS SELECT * FROM (VALUES (1.0::DOUBLE, 2.0::DOUBLE, 'u'), "
        "(4.0, 6.0, 'v'), (7.0, 1.0, 'u')) v(a, b, c)"
    )
    onehot, picky, scaler = (
        sq.encode.onehot("c"),
        Picky(cols=["a", "b"]),
        sq.scale.standard(),
    )
    engine.chain_learn([onehot, picky, scaler], "k")

    one = sq.encode.onehot("c").learn("k")
    relation(one.apply("k")).create("k1")
    two = Picky(cols=["a", "b"]).learn("k1")
    relation(two.apply("k1")).create("k2")
    three = sq.scale.standard().learn("k2")
    assert picky.learned.mean == two.learned.mean == {"a": 4.0, "b": 3.0}
    assert scaler.learned.center == three.learned.center
    assert scaler.learned.scale == three.learned.scale
    chained = engine.chain_apply([onehot, picky, scaler], "k", "numpy")
    by_hand = engine.chain_apply([three], "k2", "numpy")
    assert list(chained) == list(by_hand)
    for name in chained:
        np.testing.assert_allclose(chained[name], by_hand[name], rtol=1e-15)


class Numbered(sq.Step):
    """Learns the largest value of the columns it is given read as a
    number, which fails while running on a text that is no number."""

    def to_learn(self, x):
        """Learn the largest value as a DOUBLE."""
        return {"high": sq.agg.max(x.cast(sqltypes.DOUBLE))}


def test_the_second_failing_step_of_a_run_is_named():
    """Two steps learning in one run, the second's cast failing on `word`:
    the second is named, not the first. Break: blame the first step of the
    failed run."""
    data = engine._connection().sql(
        "SELECT * FROM (VALUES ('1', 'one'), ('2', 'two')) v(num, word)"
    )
    with pytest.raises(StepError) as raised:
        engine.chain_learn([Numbered(cols="num"), Numbered(cols="word")], data)
    assert (raised.value.step, raised.value.position) == ("step", 2)
    assert str(raised.value) == (
        "step (step 2) fails while running. Why: DuckDB says: Conversion Error: "
        "Could not convert string 'one' to DOUBLE when casting from source column "
        "word Fix: check that the step's "
        "to_learn and to_apply suit the values in the data."
    )


@pytest.mark.parametrize(
    "chain",
    [
        lambda: [sq.scale.standard("x"), sq.impute.mean("x")],
        lambda: [sq.scale.standard("x") for _ in range(3)],
    ],
    ids=["scale-then-impute", "three-scalers"],
)
def test_the_first_step_whose_data_is_refused_is_named_with_its_own_fault(chain):
    """Steps learning in one run, each refusing what it learned: the first in
    the chain is named, with the fault of the data itself (infinity), not
    what a later step sees of it. Break: check last step first: the scaler
    then imputer names step 2, three scalers name step 3 "every value is
    missing"."""
    data = {"x": np.array([1.0, np.inf, 3.0])}
    with pytest.raises(StepError) as raised:
        engine.chain_learn(chain(), data)
    assert (raised.value.step, raised.value.position) == ("standard", 1)
    assert str(raised.value) == (
        "cannot learn from column 'x': it contains infinity. Why: infinity makes "
        "what is learned meaningless. Fix: replace the infinite values with NULL "
        "before this step."
    )


UNREADABLE = (
    "the data fails while it is read, before any step. "
    "Why: DuckDB says: Conversion Error: "
)
UNREADABLE_FIX = (
    " Fix: check the data and where it comes from: a value it holds, or the "
    "query, view or file that makes it, fails as DuckDB reads it whole."
)


def failing_relation() -> Any:
    """A relation whose own query fails once read: a text that is no number,
    cast."""
    return engine._connection().sql(
        "SELECT CAST(word AS DOUBLE) AS x FROM (VALUES ('1'), ('one')) v(word)"
    )


def test_data_failing_while_it_is_read_is_the_fault_of_the_data_at_learn():
    """The relation itself fails once read: the input is read alone first,
    so the error is the data's, naming no step. Break: skip the input's
    read, so the scaler, the first step to read x, is blamed."""
    with pytest.raises(SqlearnError) as raised:
        sq.scale.standard().learn(failing_relation())
    assert not isinstance(raised.value, StepError)
    assert str(raised.value).startswith(UNREADABLE)
    assert str(raised.value).endswith(UNREADABLE_FIX)


def test_data_failing_while_it_is_read_is_the_fault_of_the_data_at_apply():
    """As at learn, when the rows applied are handed over (a numpy array):
    the data's error, naming no step."""
    step = sq.scale.standard().learn({"x": np.array([1.0, 2.0, 3.0])})
    with pytest.raises(SqlearnError) as raised:
        step.apply(failing_relation(), out="numpy")
    assert not isinstance(raised.value, StepError)
    assert str(raised.value).startswith(UNREADABLE)
    assert str(raised.value).endswith(UNREADABLE_FIX)


def test_the_same_step_object_twice_in_a_chain_is_refused():
    """A step keeps what it learned on itself, so one object at two
    positions would give both the second's values (#126 G1). Refused before
    anything runs, naming the step and both positions; the Fix differs by
    side. Break: no check: the chain learns and the second overwrites the
    first."""
    source = table()
    shared = sq.scale.standard()
    with pytest.raises(SqlearnError) as raised:
        engine.chain_learn([shared, sq.scale.standard(), shared], source)
    message = str(raised.value)
    assert "The same step object (standard) is at positions 1 and 3" in message
    assert "Why:" in message
    assert message.endswith(
        "Fix: use two objects, such as copy.copy(step) for the second."
    )
    # Two objects are fine, as the Fix says.
    engine.chain_learn([shared, copy.copy(shared)], source)


def test_a_step_not_learned_in_a_chain_is_refused_at_its_position():
    """Applying a chain whose second step has not learned names that step
    at position 2, in the text and the error. Break: every unlearned step
    placed at position 1, as a step alone is."""
    source = table()
    imputer = sq.impute.median().learn(source)
    with pytest.raises(StepError) as raised:
        engine.chain_apply([imputer, sq.scale.standard()], source)
    assert (raised.value.step, raised.value.position) == ("standard", 2)
    assert str(raised.value) == (
        "standard (step 2) has not learned yet. Why: apply writes in the values "
        "learn computes. Fix: standard.learn(data) first."
    )


class Plus(sq.Step):
    """Declared static, learning nothing: the column plus 1."""

    static = True

    def to_apply(self, x, learned):
        """The column plus 1."""
        return x + 1


def test_a_chain_past_max_expression_depth_is_refused_at_learn_naming_the_step():
    """#132: on a connection of max_expression_depth 100, 96 static steps
    learn and apply, and a 97th is refused at learn, naming it, the
    setting and the fixes, never learned and then refused at apply.
    Break: no depth check at learn: learn succeeds and apply is refused
    naming no step."""
    con = duckdb.connect()
    try:
        con.execute("SET max_expression_depth = 100")
        con.execute("CREATE TABLE d AS SELECT 1.0::DOUBLE AS a")
        sq.set_config(connection=con)
        fits = [Plus(["a"]) for _ in range(96)]
        engine.chain_learn(fits, "d")
        # 99 levels: past what a 1 MiB thread reads, warned of.
        with pytest.warns(SqlearnWarning, match="1 MiB stack"):
            applied = relation(engine.chain_apply(fits, "d"))
        assert applied.fetchall() == [(97.0,)]
        with pytest.raises(StepError) as raised:
            engine.chain_learn([*[Plus(["a"]) for _ in range(96)], Plus(["a"])], "d")
        assert (raised.value.step, raised.value.position) == ("step", 97)
        assert str(raised.value) == (
            "step (step 97) takes the chain past DuckDB's max_expression_depth, 100 "
            "levels. Why: DuckDB binds the steps of a chain one within the other, and "
            "counts the levels against max_expression_depth: with this step the "
            "statement is 100 levels deep. Fix: run the chain on a connection with a "
            "larger limit, passed to sq.set_config(connection=...) after SET "
            "max_expression_depth = 200, or split the chain before step 97 and apply "
            "its parts in turn."
        )
    finally:
        sq.set_config(connection=None)
        con.close()


# A chain of 600 static steps learned on a thread of a 1 MiB stack, as a
# program's main thread on Windows has: DuckDB binds it by recursion.
SMALL_STACK = """
import threading

import _duckdb
import sqlearn as sq
from sqlearn import _native
from sqlearn.errors import StepError

engine = _native.load(_duckdb.__file__)
engine._connection().execute("CREATE TABLE d AS SELECT 1.0::DOUBLE AS a")


class Plus(sq.Step):
    static = True

    def to_apply(self, x, learned):
        return x + 1


said = []


def work():
    try:
        engine.chain_learn([Plus(["a"]) for _ in range(600)], "d")
    except StepError as error:
        said.append((error.position, str(error)))


threading.stack_size(1 << 20)
thread = threading.Thread(target=work)
thread.start()
thread.join()
print(said[0][0])
print(said[0][1])
"""


def test_a_chain_deeper_than_its_threads_stack_is_refused_not_a_crash():
    """#132 and ADR 0065: 600 static steps learned on a thread of a 1 MiB
    stack are refused at the step past what the stack binds, naming it and
    the fixes, and the process lives. Break: no stack check: DuckDB's
    binder overflows the stack and the process dies."""
    done = subprocess.run(
        [sys.executable, "-c", SMALL_STACK],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, (done.returncode, done.stderr)
    position, message = done.stdout.split("\n", 1)
    assert 1 < int(position) < 600
    assert message.startswith(
        f"step (step {position}) takes the chain deeper than this thread's stack "
        "can bind:"
    )
    assert "threading.stack_size(...)" in message


def test_the_same_learned_step_twice_at_apply_says_to_copy_before_learning():
    """At apply the step is already learned, and a copy made now carries the
    first place's values, so the Fix says to copy before learning and learn
    again (a silent wrong answer otherwise). Break: the learn-side Fix text
    at apply."""
    source = table()
    shared = sq.scale.standard()
    engine.chain_learn([shared], source)
    with pytest.raises(SqlearnError) as raised:
        engine.chain_apply([shared, shared], source)
    message = str(raised.value)
    assert "(standard) is at positions 1 and 2" in message
    assert message.endswith(
        "Fix: use two objects, copy.copy(step) made before learning, and learn the "
        "chain again: a copy made now carries the first place's learned values."
    )


def test_two_objects_of_one_setting_are_no_repeat():
    """Equal steps are fine: only the same object is refused."""
    source = table()
    engine.chain_learn([sq.scale.standard(), sq.scale.standard()], source)


def places() -> str:
    """Write a table of a city and a number, and return its name."""
    engine._connection().execute(
        "CREATE TABLE c AS SELECT * FROM (VALUES ('oslo', 1.0::DOUBLE), "
        "('rome', 2.0), ('oslo', 2.0)) v(city, n)"
    )
    return "c"


class Labelled(sq.Step):
    """Declared dynamic, creating INTEGER: a text label named by the
    learned most common value, so it creates VARCHAR, not what it says."""

    dynamic = True
    creates = "INTEGER"

    def to_learn(self, x):
        """Learn the most common value."""
        return {"top": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """Label each row with it, as text."""
        return {"label": sq.fn.const(f"v{learned.top}")}


def test_a_dynamic_step_creating_another_type_than_it_declares_is_refused():
    """#126 G3: the planner trusts `creates` to place a text encoder after
    it; a step that says INTEGER and makes VARCHAR is refused once its
    column is known, naming the step, its position and the column, with
    both types. Break: no check: the encoder learns, then learns again."""
    with pytest.raises(StepError) as raised:
        engine.chain_learn(
            [Labelled(cols="n"), sq.encode.onehot(cols=sq.cols.string())], places()
        )
    assert (raised.value.step, raised.value.position) == ("step", 1)
    assert str(raised.value) == (
        "step (step 1) made the column 'n_label' of type VARCHAR, but declares "
        "that it creates INTEGER. Why: the planner chooses which later steps "
        "read a dynamic step's columns by the type it declares in creates: it "
        "declared INTEGER and made VARCHAR. Fix: declare creates as VARCHAR, the "
        "type it makes, or leave creates unset so its columns may be of any type."
    )


class Flag(sq.Step):
    """Declared dynamic: a 0/1 flag of the rows holding the learned most
    common value, of the type its `creates` names."""

    dynamic = True

    def __init__(self, cols=None, creates="INTEGER"):
        """Keep the spelling of the type it declares."""
        super().__init__(cols=cols)
        self.creates = creates

    def to_learn(self, x):
        """Learn the most common value."""
        return {"top": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """Flag the rows holding it."""
        return {"top": (x == sq.fn.const(learned.top)).cast(sqltypes.INTEGER)}


@pytest.mark.parametrize(
    "creates", ["INTEGER", "integer", "INT", "int4", sqltypes.INTEGER]
)
def test_a_dynamic_step_declaring_the_type_it_makes_learns_as_before(creates):
    """The type is compared as DuckDB reads it, never as text: every spelling
    of INTEGER is the INTEGER made, and the chain learns in its planned runs,
    the scaler once, in run 1, on the flag. Break: compare the names' text:
    'INT' is refused."""
    flag, scaler = Flag(cols="n", creates=creates), sq.scale.standard()
    report = engine.chain_learn([flag, scaler], places())
    assert report["runs"] == 2
    assert [p[:3] for p in report["passes"]] == [
        (0, 1, "step"),
        (0, 1, "step"),
        (1, 2, "standard"),
        (1, 2, "standard"),
    ]
    # The mode of [1, 2, 2] is 2: flags [0, 1, 1], mean 2/3.
    assert scaler.learned.center == {"n_top": pytest.approx(2 / 3)}


class Doubled(sq.Step):
    """Declared dynamic, writing its column back doubled under its own
    name (the label ''), with what it says of that set per test."""

    dynamic = True

    def to_learn(self, x):
        """Learn the most common value."""
        return {"top": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """The column doubled, under its own name."""
        return {"": x * 2}


class SaysGone(Doubled):
    """Says each column it reads is gone once it applies, and writes it
    back."""

    keeps_inputs = False


def test_a_dynamic_step_writing_back_what_it_says_is_gone_is_refused():
    """#126 G4: `keeps_inputs = False` stated, and `n` written back: a later
    reader of `n` would be planned on its being gone. Refused, naming the
    column. Break: no check: it learns."""
    with pytest.raises(StepError) as raised:
        engine.chain_learn([SaysGone(cols="n"), sq.scale.standard(cols="n")], places())
    assert (raised.value.step, raised.value.position) == ("step", 1)
    assert str(raised.value).startswith(
        "step (step 1) writes the column 'n' back under its own name, but "
        "declares keeps_inputs = False. Why:"
    )


def test_a_dynamic_step_leaving_keeps_inputs_unset_may_write_a_column_back():
    """Unset is no statement (ASSUMPTION: the planner's default is a guess,
    not the user's word): the column written back is one it creates, and
    the scaler learns on the doubled `n`, mean 10/3. Break: read unset as a
    stated False: refused."""
    scaler = sq.scale.standard(cols="n")
    engine.chain_learn([Doubled(cols="n"), scaler], places())
    assert scaler.learned.center == {"n": pytest.approx(10 / 3)}


class Copying(sq.Step):
    """Declared dynamic with keep, saying it copies each column it reads,
    but its one new column is text."""

    dynamic = True
    creates = "VARCHAR"
    copies_inputs = True

    def to_learn(self, x):
        """Learn the most common value."""
        return {"top": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """A text of the value, beside the column."""
        return {"text": x.cast(sqltypes.VARCHAR)}


def test_a_dynamic_step_saying_it_copies_without_a_copy_is_refused():
    """`copies_inputs = True` with keep and no new column of `n`'s type:
    refused, naming the column and its type. Break: no check: it learns."""
    with pytest.raises(StepError) as raised:
        engine.chain_learn(
            [Copying(cols="n", keep=True), sq.scale.standard()], places()
        )
    assert (raised.value.step, raised.value.position) == ("step", 1)
    assert str(raised.value).startswith(
        "step (step 1) declares copies_inputs = True, but made no copy of the "
        "column 'n', of type DOUBLE. Why:"
    )


# Each type a built-in dynamic step may read: its SQL type, and four
# values, the third missing.
TYPED = {
    "INTEGER": ("INTEGER", ["1", "2", "NULL", "4"]),
    "BIGINT": ("BIGINT", ["1", "2", "NULL", "4"]),
    "DECIMAL": ("DECIMAL(4,1)", ["1.5", "2.0", "NULL", "4.5"]),
    "FLOAT": ("FLOAT", ["1.5", "2.0", "NULL", "4.5"]),
    "DOUBLE": ("DOUBLE", ["1.5", "2.0", "NULL", "4.5"]),
    "VARCHAR": ("VARCHAR", ["'a'", "'b'", "NULL", "'a'"]),
    "ENUM": ("ENUM('a', 'b')", ["'a'", "'b'", "NULL", "'a'"]),
}
NUMBERS = ("INTEGER", "BIGINT", "DECIMAL", "FLOAT", "DOUBLE")
TEXTS = ("VARCHAR", "ENUM")

# Each built-in dynamic step, and the types it reads.
DYNAMIC = {
    "mean": (lambda keep: sq.impute.mean(cols="v", indicator=True, keep=keep), NUMBERS),
    "median": (
        lambda keep: sq.impute.median(cols="v", indicator=True, keep=keep),
        NUMBERS,
    ),
    "mode": (
        lambda keep: sq.impute.mode(cols="v", indicator=True, keep=keep),
        NUMBERS + TEXTS,
    ),
    "constant 0": (
        lambda keep: sq.impute.constant(0, cols="v", indicator=True, keep=keep),
        NUMBERS,
    ),
    "constant 'a'": (
        lambda keep: sq.impute.constant("a", cols="v", indicator=True, keep=keep),
        TEXTS,
    ),
    "indicator": (
        lambda keep: sq.impute.indicator(cols="v", keep=keep),
        NUMBERS + TEXTS,
    ),
    "onehot": (lambda keep: sq.encode.onehot(cols="v", keep=keep), TEXTS),
}


def typed_table(kind: str) -> str:
    """Write a table of `v` of a type, one value missing, beside a DOUBLE
    `w`, and return its name."""
    sql_type, values = TYPED[kind]
    rows = ", ".join(
        f"({value}::{sql_type}, {w}::DOUBLE)"
        for value, w in zip(values, ["1.0", "3.0", "4.0", "8.0"], strict=True)
    )
    engine._connection().execute(
        f"CREATE TABLE src AS SELECT * FROM (VALUES {rows}) t(v, w)"
    )
    return "src"


# Each built-in dynamic step over two columns side by side.
PAIRED = {
    "indicator": lambda keep: sq.impute.indicator(cols=["v", "u"], keep=keep),
    "mean": lambda keep: sq.impute.mean(cols=["v", "u"], indicator=True, keep=keep),
    "onehot": lambda keep: sq.encode.onehot(cols=["v", "u"], keep=keep),
}


@pytest.mark.parametrize("keep", [False, True], ids=["replace", "keep"])
@pytest.mark.parametrize("name", list(PAIRED))
def test_a_built_in_dynamic_step_over_two_columns_side_by_side_learns_right(name, keep):
    """Two read columns next to each other, each with missing values: each
    output is checked against the column it comes from, so the chain learns
    what the steps learn one by one. Break: split the outputs by name and
    order: `u`'s outputs given to `v`, refused as sqlearn's bug."""
    kinds = ("DOUBLE", "DOUBLE") if name == "mean" else ("VARCHAR", "VARCHAR")
    v = TYPED[kinds[0]][1]
    u = list(reversed(TYPED[kinds[1]][1]))
    rows = ", ".join(
        f"({a}::{kinds[0]}, {b}::{kinds[1]}, {w}::DOUBLE)"
        for a, b, w in zip(v, u, ["1.0", "3.0", "4.0", "8.0"], strict=True)
    )
    engine._connection().execute(
        f"CREATE TABLE pair AS SELECT * FROM (VALUES {rows}) t(v, u, w)"
    )
    make = PAIRED[name]
    first, scaler = make(keep), sq.scale.standard()
    engine.chain_learn([first, scaler], "pair")

    alone = make(keep).learn("pair")
    relation(alone.apply("pair")).create("one")
    after = sq.scale.standard().learn("one")
    assert str(first.learned) == str(alone.learned)
    assert scaler.learned.center == after.learned.center
    assert scaler.learned.scale == after.learned.scale
    chained = relation(engine.chain_apply([first, scaler], "pair"))
    by_hand = relation(after.apply("one"))
    assert chained.columns == by_hand.columns
    assert chained.fetchall() == by_hand.fetchall()


@pytest.mark.parametrize("keep", [False, True], ids=["replace", "keep"])
@pytest.mark.parametrize(
    ("name", "kind"),
    [(name, kind) for name, (_, kinds) in DYNAMIC.items() for kind in kinds],
)
def test_a_built_in_dynamic_step_learns_as_its_steps_one_by_one(name, kind, keep):
    """Every built-in dynamic step's declarations are true on every type it
    reads (#126 G3, G4): followed by a scaler of the numeric columns, the
    chain learns and applies what each step learns alone on the previous
    one's output written to a table. Break: the imputer declaring its
    numeric fill written back of the column's own type: refused as
    sqlearn's bug on INTEGER, BIGINT, DECIMAL and FLOAT."""
    make = DYNAMIC[name][0]
    source = typed_table(kind)
    first, scaler = make(keep), sq.scale.standard()
    engine.chain_learn([first, scaler], source)

    alone = make(keep).learn(source)
    relation(alone.apply(source)).create("one")
    after = sq.scale.standard().learn("one")
    assert str(first.learned) == str(alone.learned)
    assert scaler.learned.center == after.learned.center
    assert scaler.learned.scale == after.learned.scale

    chained = relation(engine.chain_apply([first, scaler], source))
    by_hand = relation(after.apply("one"))
    assert chained.columns == by_hand.columns
    assert chained.types == by_hand.types
    assert chained.fetchall() == by_hand.fetchall()


class Matching(sq.Step):
    """Undeclared: a 0/1 flag of the rows holding the most common value. On
    `a` it compares with the learned value as an expression (static there);
    on `b` it needs the value as a Python str, so it is dynamic there, found
    only while learning."""

    def to_learn(self, x):
        """Learn the most common value."""
        return {"top": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """Flag the rows holding it."""
        if str(x) == '"b"':
            if not isinstance(learned.top, str):
                raise TypeError("b needs the value itself")
            return (x == sq.fn.const(learned.top)).cast(sqltypes.INTEGER)
        return (x == learned.top).cast(sqltypes.INTEGER)


def test_a_step_found_dynamic_while_learning_lets_a_later_reader_learn_again():
    """A step inspected static on its first column, dynamic on its second,
    turns its text columns into numbers: the planner, taking `b` for text
    still, lets a numeric scaler learn in run 0 on `n` alone; once the step
    applies in run 1 the scaler reads `a`, `b` and `n`, so it learns again
    there (the relearn, ADR 0074: a wrong guess costs a run), and its values
    are those learned step by step. Break: keep the scaler's run-0 values:
    it has no entry for `a` or `b`."""
    engine._connection().execute(
        "CREATE TABLE m AS SELECT * FROM (VALUES ('x', 'u', 1.0::DOUBLE), "
        "('y', 'u', 2.0), ('x', 'v', 6.0)) t(a, b, n)"
    )
    step, scaler = Matching(cols=["a", "b"]), sq.scale.standard(cols=sq.cols.numeric())
    report = engine.chain_learn([step, scaler], "m")
    assert [p[:3] for p in report["passes"] if p[2] == "standard"] == [
        (0, 2, "standard"),
        (0, 2, "standard"),
        (1, 2, "standard"),
        (1, 2, "standard"),
    ]

    alone = Matching(cols=["a", "b"]).learn("m")
    relation(alone.apply("m")).create("m1")
    after = sq.scale.standard(cols=sq.cols.numeric()).learn("m1")
    # a flags [1, 0, 1], b flags [1, 1, 0]: both mean 2/3; n mean 3.
    assert scaler.learned.center == after.learned.center
    assert scaler.learned.center == pytest.approx({"a": 2 / 3, "b": 2 / 3, "n": 3.0})
    assert scaler.learned.scale == after.learned.scale


class Shadowing(sq.Step):
    """Declared dynamic, creating INTEGER: its output for `a` is labelled
    `b`, so it would be named `a_b`, the name of a column it does not read,
    and is text."""

    dynamic = True
    creates = "INTEGER"

    def to_learn(self, x):
        """Learn the most common value."""
        return {"top": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """A text output, labelled `b`."""
        return {"b": x.cast(sqltypes.VARCHAR)}


def test_a_created_column_named_as_a_column_it_does_not_read_is_checked():
    """A created name equal to an unread input's (`a_b`) is never taken for
    that column: the compositor's naming makes it `a_b_2` (ADR 0035), a
    created column, so its type is checked against `creates` and refused.
    Break: count a column whose name reached the step as not created: its
    VARCHAR would pass unchecked."""
    engine._connection().execute(
        "CREATE TABLE s AS SELECT * FROM (VALUES (1.0::DOUBLE, 2.0::DOUBLE)) t(a, a_b)"
    )
    with pytest.raises(StepError) as raised:
        engine.chain_learn([Shadowing(cols="a"), sq.scale.standard()], "s")
    assert str(raised.value).startswith(
        "step (step 1) made the column 'a_b_2' of type VARCHAR, but declares that "
        "it creates INTEGER. Why:"
    )


def by_hand(steps: list[Any], source: str) -> tuple[list[Any], duckdb.DuckDBPyRelation]:
    """Learn each step alone on the previous one's output written to a
    table; return the steps learned and the last output."""
    learned, current = [], source
    for at, step in enumerate(steps):
        learned.append(step.learn(current))
        relation(step.apply(current)).create(f"hand_{at}")
        current = f"hand_{at}"
    return learned, engine._connection().sql(f"SELECT * FROM {current}")


# Chains of two built-in dynamic steps, the second over the first's output,
# then a scaler: each a factory of fresh steps, and the type of `v`.
TWO_DYNAMIC = {
    "indicator then onehot": (
        lambda keep: [
            sq.impute.indicator(cols="v", keep=keep),
            sq.encode.onehot(cols=sq.cols.string()),
            sq.scale.standard(),
        ],
        "VARCHAR",
    ),
    "mode then onehot": (
        lambda keep: [
            sq.impute.mode(cols="v", indicator=True, keep=keep),
            sq.encode.onehot(cols=sq.cols.string()),
            sq.scale.standard(),
        ],
        "ENUM",
    ),
    "mean then onehot of its indicator": (
        lambda keep: [
            sq.impute.mean(cols="v", indicator=True, keep=keep),
            sq.encode.onehot(cols="v_missing"),
            sq.scale.standard(),
        ],
        "INTEGER",
    ),
}


@pytest.mark.parametrize("keep", [False, True], ids=["replace", "keep"])
@pytest.mark.parametrize("name", list(TWO_DYNAMIC))
def test_two_built_in_dynamic_steps_in_a_row_learn_as_one_by_one(name, keep):
    """Two dynamic built-in steps, the second reading what the first makes,
    then a scaler: the chain learns and applies what each learns alone on
    the previous one's output written to a table. Break: the imputer's
    numeric fill declared of the column's own type: raised as sqlearn's
    bug."""
    make, kind = TWO_DYNAMIC[name]
    source = typed_table(kind)
    chain = make(keep)
    engine.chain_learn(chain, source)
    alone, output = by_hand(make(keep), source)
    for chained, one in zip(chain, alone, strict=True):
        assert str(chained.learned) == str(one.learned)
    applied = relation(engine.chain_apply(chain, source))
    assert applied.columns == output.columns
    assert applied.types == output.types
    assert applied.fetchall() == output.fetchall()


# The learn-time check of a static step (#126 G5, G7): once learned, its
# `to_apply` with references is compared with `to_apply` with its real values
# on every column it read; a different answer makes it dynamic, learned again,
# or, declared static, refused.


class TextOnSecond(sq.Step):
    """Pass `a` through; compare `b` to the text of its learned largest value:
    static on the first column, not on the second."""

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """`a` itself; 1.0 where `b` is the text of its top, else 0.0."""
        if str(x) == '"a"':
            return x
        return (x == sq.fn.const(str(learned.top))).cast(sqltypes.DOUBLE)


def two_columns() -> duckdb.DuckDBPyRelation:
    """Return `a` (numbers) and `b` (text), two rows."""
    con: duckdb.DuckDBPyConnection = engine._connection()
    data = con.sql("SELECT * FROM (VALUES (1.0::DOUBLE, 'x'), (2.0, 'y')) v(a, b)")
    assert data is not None
    return data


def test_a_step_static_on_one_column_and_not_another_applies_as_learned():
    """Inspected on `a`, it is static; learned, its answer on `b` differs
    with the real value 'y', so it is dynamic and `b` is 1.0 where 'y'.
    Break: check the first column only: `b` compares to "'y'", all 0.0."""
    step = TextOnSecond()
    assert engine._step_kind(step, two_columns()) == "static"
    engine.chain_learn([step], two_columns())
    out = relation(engine.chain_apply([step], two_columns()))
    assert out.fetchall() == [(1.0, 0.0), (2.0, 1.0)]


class SpecialLow(sq.Step):
    """Python logic on the learned value's text: a smallest value of -5
    multiplies by 100, any other is subtracted. -5 is no stand-in an
    inspection gives (a reference, 1, NULL, 0, the largest INTEGER), so
    only the real value shows it dynamic."""

    def to_learn(self, x):
        """Learn the smallest value."""
        return {"low": sq.agg.min(x)}

    def to_apply(self, x, learned):
        """x * 100 when low is -5, else x - low."""
        if str(learned.low) == "-5":
            return x * 100
        return x - learned.low


def test_a_step_whose_logic_turns_on_the_learned_value_matches_step_by_step():
    """Its stand-ins give one answer, its real value -5 another: learned as
    dynamic, the scaler after it learns on -500 and 500, centre 0 and spread
    500, as learning each step alone gives. Break: trust the inspection: the
    scaler learns on x + 5, centre 5. The first attempt's three reads ran
    and stay in the report, in run 0; the relearn is run 1, the scaler's
    learn run 2: three statements, three runs. Break: drop a relearn's
    reads, or give the redo the same run: runs 2, three passes."""
    data = engine._connection().sql("SELECT * FROM (VALUES (-5), (5)) v(age)")
    steps = [SpecialLow(), sq.scale.standard()]
    report = engine.chain_learn(steps, data)
    assert report == {
        "runs": 3,
        "passes": [
            (0, 1, "step", "l01_step", "the learn stage"),
            (0, 2, "standard", "l02_standard_mean", "the learn stage"),
            (
                0,
                2,
                "standard",
                "l02_standard_var",
                "the standard deviation's second pass",
            ),
            (1, 1, "step", "l01_step", "the learn stage"),
            (2, 2, "standard", "l02_standard_mean", "the learn stage"),
            (
                2,
                2,
                "standard",
                "l02_standard_var",
                "the standard deviation's second pass",
            ),
        ],
    }
    out = relation(engine.chain_apply(steps, data))
    assert out.fetchall() == [(-1.0,), (1.0,)]


def test_two_steps_found_dynamic_relearn_once_each():
    """Two steps the real values show dynamic, then a scaler over both: each
    is found once and learned again once, five statements in all, and the
    answer is learning each step alone: a * 100 and b * 100, each scaled to
    -1 and 1. Break: forget a step found dynamic on the next relearn: it is
    found again, without end, or the scaler learns on x + 5."""
    data = engine._connection().sql("SELECT * FROM (VALUES (-5, -5), (5, 15)) v(a, b)")
    steps = [SpecialLow(["a"]), SpecialLow(["b"]), sq.scale.standard()]
    report = engine.chain_learn(steps, data)
    var = "the standard deviation's second pass"
    assert report == {
        "runs": 5,
        "passes": [
            (0, 1, "step", "l01_step", "the learn stage"),
            (0, 2, "step", "l02_step", "the learn stage"),
            (0, 3, "standard", "l03_standard_mean", "the learn stage"),
            (0, 3, "standard", "l03_standard_var", var),
            (1, 1, "step", "l01_step", "the learn stage"),
            (2, 2, "step", "l02_step", "the learn stage"),
            (2, 3, "standard", "l03_standard_mean", "the learn stage"),
            (2, 3, "standard", "l03_standard_var", var),
            (3, 2, "step", "l02_step", "the learn stage"),
            (4, 3, "standard", "l03_standard_mean", "the learn stage"),
            (4, 3, "standard", "l03_standard_var", var),
        ],
    }
    out = relation(engine.chain_apply(steps, data))
    assert out.fetchall() == [(-1.0, -1.0), (1.0, 1.0)]


class SpecialKeepsNothing(SpecialLow):
    """SpecialLow saying it keeps none of its inputs, though it writes its
    column back: a declaration only a dynamic step's planning trusts."""

    keeps_inputs = False


def test_a_step_found_dynamic_is_not_held_to_a_dynamic_steps_declarations():
    """Found dynamic only when it learned, it was planned static: the
    planner trusted none of a dynamic step's declarations for it, and after
    its relearn every later step reads its real columns, so its
    `keeps_inputs` is not checked (#126 G4's check is for steps planned
    dynamic). Break: check every step dynamic as it learned: refused as a
    keeps_inputs lie."""
    data = engine._connection().sql("SELECT * FROM (VALUES (-5), (5)) v(age)")
    steps = [SpecialKeepsNothing(), sq.scale.standard()]
    engine.chain_learn(steps, data)
    out = relation(engine.chain_apply(steps, data))
    assert out.fetchall() == [(-1.0,), (1.0,)]


class DeclaredTextOnSecond(TextOnSecond):
    """TextOnSecond declared static, which it is not on `b`."""

    static = True


def test_a_declared_static_step_lying_on_a_later_column_is_refused():
    """The check on the first column passes; learned, `b`'s answer differs
    with its real value: refused naming the value (G5). Break: check the
    first column only: it learns and applies all 0.0, silently."""
    with pytest.raises(StepError) as raised:
        engine.chain_learn([sq.Step(), DeclaredTextOnSecond()], two_columns())
    assert (raised.value.step, raised.value.position) == ("step", 2)
    assert str(raised.value) == (
        "step (step 2) is declared static, but its to_apply() uses learned.top, "
        "which is only known after learning. Why: a step that needs learned values "
        "to write its SQL is dynamic. Fix: remove static=True (sqlearn will then "
        "detect it), or set dynamic=True."
    )


class OtherColumn(sq.Step):
    """Learn from another column: the largest `b`, subtracted from `a`."""

    def to_learn(self, x):
        """Learn the largest `b`."""
        return {"m": sq.agg.max(duckdb.ColumnExpression("b"))}

    def to_apply(self, x, learned):
        """x - m, as a double."""
        return x - learned.m.cast(sqltypes.DOUBLE)


def test_a_step_learning_from_another_column_is_static():
    """Its stand-ins are typed by binding over every column reaching it, so
    `max(b)` binds and the step is static; it applies a - 4. Break: bind over
    the inspected column alone: dynamic, and `.cast` on a Python value
    raises."""
    data = engine._connection().sql(
        "SELECT * FROM (VALUES (1.0::DOUBLE, 3), (2.0, 4)) v(a, b)"
    )
    assert engine._step_kind(OtherColumn(cols="a"), data) == "static"
    step = OtherColumn(cols="a")
    engine.chain_learn([step], data)
    out = relation(engine.chain_apply([step], data))
    assert out.fetchall() == [(-3.0, 3), (-2.0, 4)]


class Centred(sq.Step):
    """Static: the column less its mean."""

    def to_learn(self, x):
        """Learn the mean."""
        return {"mean": sq.agg.mean(x)}

    def to_apply(self, x, learned):
        """x - mean."""
        return x - learned.mean


class Below(sq.Step):
    """Declared dynamic: a 0/1 column named by the learned largest value,
    1.0 below it."""

    dynamic = True

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """`below_<top rounded>`: whether the row is below the top."""
        below = (x < sq.fn.const(learned.top)).cast(sqltypes.DOUBLE)
        return {f"below_{round(learned.top)}": below}


def test_a_mixed_chain_gives_the_step_by_step_answer():
    """Users' and built-in steps mixed, a user's static and dynamic step
    each between built-ins: the chain, its user steps frozen at learn,
    learns and applies what each step learns alone on the previous one's
    output written to a table. Break: freeze every step as static: the
    dynamic step's `to_apply` gets an expression for its top, and
    `sq.fn.const` refuses it."""
    source = table()

    def fresh():
        return [sq.impute.median(), Centred(), Below(), sq.scale.standard()]

    chain = fresh()
    engine.chain_learn(chain, source)
    alone, expected = by_hand(fresh(), source)
    assert chain[1].learned.mean == alone[1].learned.mean
    assert chain[2].learned.top == alone[2].learned.top
    assert chain[3].learned.center == alone[3].learned.center
    assert chain[3].learned.scale == alone[3].learned.scale
    out = relation(engine.chain_apply(chain, source))
    assert out.columns == expected.columns == ["x_below_4", "y_below_5"]
    np.testing.assert_allclose(
        np.array(out.fetchall()), np.array(expected.fetchall()), rtol=0, atol=0
    )
