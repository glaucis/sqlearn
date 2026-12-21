"""A step alone, ``sq.Step``: `learn` computes its values, `apply` writes them
in, and `.learned` gives them (spec §4.1, §4.2 of
docs/specs/archived/native-engine-g3-steps.md).

Each step here is a user's own, in Python; its `to_learn` and `to_apply`
are called by the engine through the bindings, which build the SQL in C++.
"""

import contextlib
import copy
import datetime
import decimal
import gc
import math
import signal
import subprocess
import sys
import threading
import warnings
from typing import ClassVar, cast

import _duckdb
import duckdb
import pandas as pd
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


class Clip(sq.Step):
    """Clip a column to the range it was learned on (spec §4.2's example,
    with min and max until the quantiles arrive in Part 2)."""

    def default_name(self):
        """Name the step "clip"."""
        return "clip"

    def to_learn(self, x):
        """Learn the column's smallest and largest values."""
        return {"low": sq.agg.min(x), "high": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """Clip the column to them."""
        return sq.fn.least(sq.fn.greatest(x, learned.low), learned.high)


def relation(result: object) -> duckdb.DuckDBPyRelation:
    """Return what `apply` handed back with no `out=`: DuckDB's lazy
    relation, as the session's default is."""
    assert isinstance(result, duckdb.DuckDBPyRelation)
    return result


def ages(*values: int) -> duckdb.DuckDBPyRelation:
    """Return a relation of one column `age`, on the session's connection."""
    rows = ", ".join(f"({v})" for v in values)
    con: duckdb.DuckDBPyConnection = engine._connection()
    relation = con.sql(f"SELECT * FROM (VALUES {rows}) v(age)")
    assert relation is not None
    return relation


def test_a_user_step_learns_and_applies():
    """A Clip learns its range from (1), (50), (100) and clips other data to it.
    Break: `apply` writes in a learned value as NULL: every row is NULL.
    """
    clip = Clip(["age"]).learn(ages(1, 50, 100))
    out = clip.apply(ages(-5, 50, 500))
    assert isinstance(out, duckdb.DuckDBPyRelation)
    assert out.columns == ["age"]
    assert out.fetchall() == [(1,), (50,), (100,)]


def test_learn_returns_the_step():
    """`learn` returns the step itself, so calls chain."""
    clip = Clip(["age"])
    assert clip.learn(ages(1, 2)) is clip


def test_learned_by_name_gives_every_column():
    """`learned.<name>` gathers one value over every column, keyed by column."""
    data = engine._connection().sql(
        "SELECT * FROM (VALUES (1, 10.5), (3, 2.5)) v(a, b)"
    )
    clip = Clip().learn(data)
    assert clip.learned.low == {"a": 1, "b": 2.5}
    assert clip.learned.high == {"a": 3, "b": 10.5}
    assert sorted(dir(clip.learned)) == ["high", "low"]


def test_learned_by_column_gives_python_values():
    """`learned["<column>"]` gives that column's values, each a Python value:
    an int, a float, a str, and a zoned timestamp in UTC.
    """
    data = engine._connection().sql(
        "SELECT * FROM (VALUES"
        " (1, 2.5::DOUBLE, 'b', TIMESTAMPTZ '2024-01-02 03:04:05+02'),"
        " (3, 0.5::DOUBLE, 'a', TIMESTAMPTZ '2024-05-06 07:08:09+00')) v(i, f, s, t)"
    )
    step = sq.Step(to_learn=lambda x: {"top": duckdb.FunctionExpression("max", x)})
    learned = step.learn(data).learned
    assert learned["i"].top == 3
    assert learned["f"].top == 2.5
    assert learned["s"].top == "b"
    top = learned["t"].top
    assert isinstance(top, datetime.datetime)
    assert top.isoformat() == "2024-05-06T07:08:09+00:00"
    assert type(learned["f"].top) is float


def test_a_name_nothing_learned_is_an_attribute_error():
    """Reading a name nothing learned raises AttributeError, so `hasattr` and
    `getattr` with a default work, as the old `Learned`."""
    learned = Clip(["age"]).learn(ages(1, 2)).learned
    with pytest.raises(AttributeError) as raised:
        _ = learned.mean
    assert str(raised.value) == (
        "nothing named 'mean' was learned. Why: the names learned are: low, high. "
        "Fix: read a name to_learn returns, or learn mean in to_learn."
    )
    assert not hasattr(learned["age"], "mean")
    assert getattr(learned, "mean", None) is None


def test_inside_to_apply_a_learned_value_is_an_expression():
    """Inside `to_apply` each learned value is a `duckdb.Expression`, read
    once a column, both while learning and once learned."""
    seen: list[object] = []

    class Seen(Clip):
        def to_apply(self, x, learned):
            seen.append(learned.low)
            return super().to_apply(x, learned)

    Seen(["age"]).learn(ages(1, 2)).apply(ages(5))
    assert seen
    assert all(isinstance(value, duckdb.Expression) for value in seen)


def test_a_step_defining_learn_is_refused_when_its_class_is_made():
    """A subclass defining `learn` is refused when the class is made."""
    with pytest.raises(StepError) as raised:

        class Bad(sq.Step):
            def learn(self, x):  # ty: ignore[invalid-method-override]
                return {}

    assert str(raised.value) == (
        "Bad defines learn, which reads data and is sqlearn's own. Why: inside a "
        "step, what to learn is to_learn, and how to apply it is to_apply. Fix: "
        "rename learn to to_learn."
    )
    assert raised.value.step == "Bad"
    assert raised.value.position == 0


def test_a_guard_checks_every_class_of_the_mro():
    """A mixin defining `apply` is refused when a step's class takes it in,
    named as the class defining it, whatever the mixin's place in the MRO.
    Break: the guard reads the new class's own `__dict__` alone."""

    class Mixin:
        def apply(self, data):
            return data

    # ASSUMPTION: after sq.Step too, where sq.Step's own apply shadows it:
    # every class but sq.Step is checked, wherever it stands.
    for bases in [(Mixin, sq.Step), (sq.Step, Mixin)]:
        with pytest.raises(StepError) as raised:
            type("Clipped", bases, {})
        assert str(raised.value) == (
            "Mixin defines apply, which reads data and is sqlearn's own. Why: "
            "inside a step, what to learn is to_learn, and how to apply it is "
            "to_apply. Fix: rename apply to to_apply."
        )
        assert raised.value.step == "Mixin"
        assert raised.value.position == 0


def test_apply_before_learn_is_refused():
    """A step that learns, applied before `learn`, is refused."""
    with pytest.raises(StepError) as raised:
        Clip(["age"]).apply(ages(1, 2))
    assert str(raised.value) == (
        "clip (step 1) has not learned yet. Why: apply writes in the values learn "
        "computes. Fix: clip.learn(data) first."
    )


def test_a_step_that_learns_nothing_applies_without_learn():
    """A step with no `to_learn` applies straight away; its `learned` is empty."""
    upper = sq.Step(to_apply=lambda x: sq.fn.upper(x))
    data = engine._connection().sql("SELECT * FROM (VALUES ('a'), ('b')) v(name)")
    assert relation(upper.apply(data)).fetchall() == [("A",), ("B",)]
    assert dir(upper.learned) == []
    assert "learns nothing" in repr(upper.learned)


def test_learning_from_another_steps_apply_is_one_query():
    """A step learning from another step's `apply` reads it in one query: the
    upper-casing is a stage of the learn query, not a copy.
    Break: `learn` runs the learn statement twice: two queries are logged.
    """
    con = engine._connection()
    upper = sq.Step(to_apply=lambda x: sq.fn.upper(x))
    top = sq.Step(to_learn=lambda x: {"top": sq.agg.max(x)})
    data = con.sql("SELECT * FROM (VALUES ('ant'), ('zebra'), ('bee')) v(name)")
    upper_cased = upper.apply(data)
    con.execute("CALL enable_logging('QueryLog')")
    try:
        top.learn(upper_cased)
        logged = [
            message
            for (message,) in con.sql(
                "SELECT message FROM duckdb_logs WHERE type = 'QueryLog'"
            ).fetchall()
        ]
    finally:
        con.execute("CALL disable_logging()")
    assert top.learned.top == {"name": "ZEBRA"}
    # The learn query runs as a tree, which has no text; besides it only the
    # busy check and the input's bind ran: no copy, no second read.
    assert logged.count("") == 1, logged
    others = [m for m in logged if m and m != "SELECT 1"]
    assert all(m.startswith('SELECT * FROM "__duckdb_source_') for m in others), logged
    assert len(others) <= 1, logged


def test_extra_and_reordered_columns_pass_through():
    """Columns the step did not learn on pass through, in the data's order."""
    clip = Clip(["age"]).learn(ages(1, 100))
    data = engine._connection().sql(
        "SELECT * FROM (VALUES ('x', 500, 7)) v(name, age, extra)"
    )
    out = relation(clip.apply(data))
    assert out.columns == ["name", "age", "extra"]
    assert out.fetchall() == [("x", 100, 7)]


def test_a_learned_column_missing_from_the_data_is_refused():
    """A column the step learned on and the data to apply lacks is refused,
    naming it."""
    clip = Clip().learn(engine._connection().sql("SELECT 1 AS a, 2 AS b"))
    with pytest.raises(StepError) as raised:
        clip.apply(engine._connection().sql("SELECT 1 AS a"))
    assert str(raised.value) == (
        "clip (step 1) learned on the column 'b', which the data to apply lacks. Why: "
        "apply writes in the values learned for each column. Fix: pass data with "
        "every column the step learned on: a, b."
    )
    assert raised.value.step == "clip"
    assert raised.value.position == 1


def test_to_learn_returning_no_mapping_is_a_step_error():
    """`to_learn` returning anything but a mapping is the step's error,
    naming the step and the method."""

    class Listed(sq.Step):
        def to_learn(self, x):
            return [sq.agg.min(x)]

    with pytest.raises(StepError) as raised:
        Listed().learn(ages(1, 2))
    assert str(raised.value) == (
        "Listed.to_learn returned a list, not a mapping. Why: to_learn says what "
        "to learn from a column: each learned name and the aggregate computing it. "
        "Fix: return a dict, such as {'low': sq.agg.min(x)}."
    )
    assert raised.value.step == "step"
    assert raised.value.position == 1


def test_two_threads_learn_their_own_steps():
    """Two threads learning at once each get their own step's values."""
    results: dict[int, object] = {}
    errors: list[BaseException] = []

    def learn(n: int) -> None:
        try:
            clip = Clip(["age"])
            for _ in range(20):
                clip.learn(pd.DataFrame({"age": [n, n * 10]}))
            results[n] = clip.learned.high
        except BaseException as error:  # noqa: BLE001 - shown after the join
            errors.append(error)

    threads = [threading.Thread(target=learn, args=(n,)) for n in (2, 3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors, errors
    assert results == {2: {"age": 20}, 3: {"age": 30}}


class RefusalError(Exception):
    """A user's own error, raised by a step's own method."""


class Flaky(Clip):
    """A Clip whose `to_learn`, `after_learn` or `to_apply` raises a
    `RefusalError` while `failing` names it."""

    failing = ""

    def to_learn(self, x):
        """Raise while failing, else learn as Clip does."""
        if self.failing == "to_learn":
            raise RefusalError("to_learn says no")
        return super().to_learn(x)

    def after_learn(self, learned):
        """Raise while failing, else accept what was learned."""
        if self.failing == "after_learn":
            raise RefusalError("after_learn says no")

    def to_apply(self, x, learned):
        """Raise while failing, else apply as Clip does."""
        if self.failing == "to_apply":
            raise RefusalError("to_apply says no")
        return super().to_apply(x, learned)


def in_another_thread(work) -> None:
    """Run `work` in another thread, bounded: a lock left held by the failed
    call makes it wait, and the wait is a failure here, not a hang."""
    errors: list[BaseException] = []

    def run() -> None:
        try:
            work()
        except BaseException as error:  # noqa: BLE001 - shown after the join
            errors.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout=60)
    assert not thread.is_alive(), "the session's connection is still held"
    assert not errors, errors


RAISED_FIX = (
    " Why: the step's own code raised it. Fix: correct the step's code; sqlearn "
    "calls to_apply with SQL expressions for a static step and with Python values "
    "for a dynamic one."
)


@pytest.mark.parametrize("method", ["to_learn", "after_learn"])
def test_a_method_raising_in_learn_reaches_the_caller(method):
    """What `to_learn` or `after_learn` raises reaches the caller as the
    step's error, its own error the cause, through the engine's released GIL
    and its lock on the connection, and the step learns again afterwards: no
    lock is left held. Break: the bindings drop the cause: the user's own
    error is lost."""
    flaky = Flaky(["age"])
    flaky.failing = method
    with pytest.raises(StepError) as raised:
        flaky.learn(ages(1, 100))
    assert str(raised.value) == (
        f"clip (step 1) failed in its {method}() with RefusalError: {method} says no."
        + RAISED_FIX
    )
    assert isinstance(raised.value.__cause__, RefusalError)
    flaky.failing = ""

    def learn_again() -> None:
        flaky.learn(ages(2, 50))
        assert flaky.learned.high == {"age": 50}

    in_another_thread(learn_again)
    flaky.learn(ages(3, 40))
    assert flaky.learned.high == {"age": 40}


def test_a_step_whose_to_learn_raises_is_named():
    """A `to_learn` that raises is named with its step's position, the
    method, the error's type and first line, why and the fix; the error
    raised is its cause. Break: let the Python error through: no step is
    named."""
    flaky = Flaky(["age"])
    flaky.failing = "to_learn"
    with pytest.raises(StepError) as raised:
        engine.chain_learn([sq.Step(), flaky], ages(1, 100))
    assert (raised.value.step, raised.value.position) == ("clip", 2)
    assert str(raised.value) == (
        "clip (step 2) failed in its to_learn() with RefusalError: to_learn says no."
        + RAISED_FIX
    )
    assert type(raised.value.__cause__) is RefusalError
    assert str(raised.value.__cause__) == "to_learn says no"


def test_a_step_whose_to_apply_raises_is_named():
    """A `to_apply` that raises when `learn` freezes the step's answers is
    named with its position, the method and the error; the error raised is
    its cause. Break: let the Python error through: no step is named."""
    flaky = Flaky(["age"])
    flaky.failing = "to_apply"
    with pytest.raises(StepError) as raised:
        engine.chain_learn([sq.Step(), flaky], ages(1, 100))
    assert (raised.value.step, raised.value.position) == ("clip", 2)
    assert str(raised.value) == (
        "clip (step 2) failed in its to_apply() with RefusalError: to_apply says no."
        + RAISED_FIX
    )
    assert type(raised.value.__cause__) is RefusalError


def test_to_apply_raising_reaches_the_caller():
    """What `to_apply` raises reaches the caller of `learn` as the step's
    error, and the step learns and applies again afterwards: no lock is left
    held. Break: the bindings drop the cause: the user's own error is lost."""
    flaky = Flaky(["age"])
    flaky.failing = "to_apply"
    with pytest.raises(StepError) as raised:
        flaky.learn(ages(1, 100))
    assert isinstance(raised.value.__cause__, RefusalError)
    flaky.failing = ""

    def apply_again() -> None:
        flaky.learn(ages(1, 100))
        assert relation(flaky.apply(ages(500))).fetchall() == [(100,)]

    in_another_thread(apply_again)
    assert relation(flaky.apply(ages(-5))).fetchall() == [(1,)]


class AsNumber(sq.Step):
    """Learns the largest value of its column read as a number, and applies
    the column read as a number: both fail while running on a text that is
    no number."""

    def default_name(self):
        """Name the step "as_number"."""
        return "as_number"

    def to_learn(self, x):
        """Learn the largest value as a DOUBLE."""
        return {"high": sq.agg.max(x.cast(sqltypes.DOUBLE))}

    def to_apply(self, x, learned):
        """The column as a DOUBLE."""
        return x.cast(sqltypes.DOUBLE)


def texts(*values: str) -> duckdb.DuckDBPyRelation:
    """Return a relation of one text column `word`, on the session's
    connection."""
    rows = ", ".join(f"('{v}')" for v in values)
    con: duckdb.DuckDBPyConnection = engine._connection()
    relation = con.sql(f"SELECT * FROM (VALUES {rows}) v(word)")
    assert relation is not None
    return relation


RUNNING_FIX = (
    " Fix: check that the step's to_learn and to_apply suit the values in the data."
)


def test_a_step_whose_learn_fails_while_running_is_named():
    """A learn stage DuckDB fails while running (a text that is no number
    cast to DOUBLE) is traced to its step, with DuckDB's first line, why and
    the fix. Break: no diagnosis: DuckDB's error names no step."""
    with pytest.raises(StepError) as raised:
        engine.chain_learn([sq.Step(), AsNumber()], texts("1", "a"))
    assert (raised.value.step, raised.value.position) == ("as_number", 2)
    assert str(raised.value) == (
        "as_number (step 2) fails while running. Why: DuckDB says: Conversion "
        "Error: Could not convert string 'a' to DOUBLE when casting from source "
        "column word" + RUNNING_FIX
    )


def test_a_step_whose_apply_fails_while_writing_a_file_is_named(tmp_path):
    """An apply DuckDB fails while writing a file is traced to its step.
    Break: report the write's error: the folder is blamed, no step named."""
    step = AsNumber().learn(texts("1", "2"))
    path = tmp_path / "out.parquet"
    with pytest.raises(StepError) as raised:
        engine.chain_apply([sq.Step(), step], texts("1", "a"), sq.out.parquet(path))
    assert (raised.value.step, raised.value.position) == ("as_number", 2)
    assert str(raised.value) == (
        "as_number (step 2) fails while running. Why: DuckDB says: Conversion "
        "Error: Could not convert string 'a' to DOUBLE when casting from source "
        "column word" + RUNNING_FIX
    )


def test_a_step_whose_apply_fails_while_handing_over_a_frame_is_named():
    """An apply DuckDB fails while handing a pandas frame over is traced to
    its step, as a file's is. Break: let DuckDB's error through: no step is
    named."""
    step = AsNumber().learn(texts("1", "2"))
    with pytest.raises(StepError) as raised:
        engine.chain_apply([sq.Step(), step], texts("1", "a"), "pandas")
    assert (raised.value.step, raised.value.position) == ("as_number", 2)
    assert str(raised.value).startswith("as_number (step 2) fails while running.")


class CountedApply(sq.Step):
    """Learns nothing and applies the column as it is, counting its
    `to_apply` calls."""

    calls = 0

    def to_apply(self, x, learned):
        """The column itself, counted."""
        type(self).calls += 1
        return x


def test_a_file_failing_for_its_folder_runs_no_diagnosis(tmp_path):
    """A write that fails for its folder is no step's failure: the chain is
    not built or run again, one read a step, before the error is raised.
    Break: diagnose every refused write: to_apply is called again."""
    step = CountedApply()
    step.apply(texts("1"), out=sq.out.parquet(tmp_path / "warm.parquet"))
    CountedApply.calls = 0
    step.apply(texts("1"), out=sq.out.parquet(tmp_path / "ok.parquet"))
    calls = CountedApply.calls
    CountedApply.calls = 0
    with pytest.raises(SqlearnError) as raised:
        step.apply(texts("1"), out=sq.out.parquet(tmp_path / "missing" / "o.parquet"))
    assert not isinstance(raised.value, StepError)
    assert str(raised.value).startswith("DuckDB could not write the file ")
    assert CountedApply.calls == calls


def test_a_relation_handed_back_fails_in_duckdb_unchanged():
    """`apply` handing back a relation is lazy: a failure while the user
    reads it is DuckDB's own, unchanged. Break: run the apply to check it:
    the relation is no longer lazy, and the error is sqlearn's."""
    step = AsNumber().learn(texts("1", "2"))
    out = relation(step.apply(texts("1", "a")))
    with pytest.raises(
        duckdb.ConversionException, match="Could not convert string 'a'"
    ):
        out.fetchall()


def test_learn_takes_no_content_key():
    """`learn` reads the data once, for its values: no full read for a key.
    Break: `learn` calls `read` keyed: one full read of the frame.
    """
    frame = pd.DataFrame({"age": [1, 2, 3]})
    start = engine._full_reads()
    Clip(["age"]).learn(frame)
    assert engine._full_reads() == start


def test_no_learned_object_outlives_its_last_reference():
    """Every `Learned` is freed when Python drops it: nanobind's leak report
    has none of sqlearn's types to report."""
    gc.collect()
    before = engine._live_learned()
    clip = Clip(["age"]).learn(ages(1, 2))
    made = [clip.learned["age"] for _ in range(100)]
    assert engine._live_learned() >= before + 100
    del made, clip
    gc.collect()
    assert engine._live_learned() == before


def test_keep_adds_the_output_beside_the_column_named_by_the_step():
    """`keep=True` keeps the column under its own name and adds the output
    beside it, named after the step's `default_name()` (ADR 0035, rule 5).
    Break: `Stages::apply` labels with keep false: the output replaces `age`.
    """
    clip = Clip(["age"], keep=True).learn(ages(1, 100))
    out = relation(
        clip.apply(engine._connection().sql("SELECT 500 AS age, 7 AS other"))
    )
    assert out.columns == ["age", "age_clip", "other"]
    assert out.fetchall() == [(500, 100, 7)]


def test_a_suffix_names_the_kept_output():
    """`suffix="z"` names the output `keep` adds `<column>_z`."""
    clip = Clip(["age"], keep=True, suffix="z").learn(ages(1, 100))
    out = relation(clip.apply(ages(500)))
    assert out.columns == ["age", "age_z"]
    assert out.fetchall() == [(500, 100)]


def test_a_kept_output_clashing_with_a_column_is_numbered():
    """A kept output whose name the data has is numbered; the data's column
    keeps its name (ADR 0035, rule 1). Learned on data holding it too: data
    to apply newly holding it is refused (#128,
    test_contract_columns.py)."""
    clip = Clip(["age"], keep=True, suffix="z").learn(
        engine._connection().sql(
            "SELECT * FROM (VALUES (1, 3), (100, 3)) v(age, AGE_Z)"
        )
    )
    out = relation(
        clip.apply(engine._connection().sql("SELECT 500 AS age, 3 AS AGE_Z"))
    )
    assert out.columns == ["age", "age_z_2", "AGE_Z"]
    assert out.fetchall() == [(500, 100, 3)]


def test_a_suffix_without_keep_is_refused():
    """A suffix names the output `keep` adds: alone it is refused, not
    ignored."""
    with pytest.raises(StepError) as raised:
        Clip(["age"], suffix="z").learn(ages(1, 100))
    assert str(raised.value).startswith("clip has suffix='z' without keep=True.")
    assert raised.value.position == 1


def test_an_empty_suffix_is_refused():
    """An empty suffix names nothing: refused with its own message, not as
    the column given twice.
    Break: "" read as no suffix's label: the output is the column itself."""
    with pytest.raises(StepError) as raised:
        Clip(["age"], keep=True, suffix="").learn(ages(1, 100))
    assert str(raised.value).startswith("clip has suffix='', an empty name.")
    assert "Fix: give suffix a name of its own" in str(raised.value)
    assert raised.value.position == 1


def test_a_missing_file_is_refused_as_any_read_refuses_it():
    """A string naming no table and no file is refused with G2's message, by
    `learn` as by every read.
    Break: the unkeyed read writes `SELECT * FROM` itself: DuckDB's IOException.
    """
    with pytest.raises(sq.errors.SqlearnError) as raised:
        Clip(["age"]).learn("missing.csv")
    assert str(raised.value).startswith(
        "'missing.csv' is not a file or a table on the connection."
    )


def test_learning_from_a_database_files_table_edited_in_place_warns(tmp_path):
    """`learn` reads its input unkeyed, and still gives G2's warning when a
    table of a database file changed in place since it last learned from it:
    its rows and columns the same, its storage not.
    Break: the unkeyed read drops `check_named`'s warning: no warning.
    """
    con = duckdb.connect(str(tmp_path / "shop.duckdb"))
    try:
        con.execute(
            "CREATE TABLE customers AS SELECT range::DOUBLE AS age FROM range(5000)"
        )
        con.execute("CHECKPOINT")
        sq.set_config(connection=con)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            Clip(["age"]).learn("customers")
        con.execute("UPDATE customers SET age = -age WHERE age = 3")
        con.execute("CHECKPOINT")
        with pytest.warns(SqlearnWarning) as warned:
            clip = Clip(["age"]).learn("customers")
        assert [str(w.message) for w in warned] == [
            "the table main.customers in shop.duckdb changed since sqlearn "
            "last learned from it; what was learned or prepared from it before is "
            "not reused. Why: its storage differs from what was read then, so its "
            "values may differ though its rows and columns do not. Fix: nothing to "
            "do; to have every edit seen, run CHECKPOINT after editing the table."
        ]
        assert clip.learned["age"].low == -3.0
    finally:
        con.close()


def test_a_plain_steps_kept_output_is_named_step():
    """A step that does not name itself is "step", as the old base step:
    its kept output is `<column>_step`.
    Break: the bindings name a step by its class: `age_Step`.
    """
    step = sq.Step(to_apply=lambda x: x + 1, keep=True)
    assert step.default_name() == "step"
    out = relation(step.apply(ages(1)))
    assert out.columns == ["age", "age_step"]
    assert out.fetchall() == [(1, 2)]


def test_a_default_name_that_is_not_a_str_is_refused_naming_the_class():
    """A `default_name()` returning anything but a str is the step's error,
    naming its class.
    Break: the bindings convert the return with `utf8` alone: a bare
    TypeError that names no class.
    """

    class Numbered(sq.Step):
        def default_name(self):
            return 7

    with pytest.raises(StepError) as raised:
        Numbered(to_apply=lambda x: x).apply(ages(1))
    assert str(raised.value) == (
        "Numbered (step 1): Numbered.default_name returned an int, not a str. "
        "Why: a step's name labels the output keep adds and names the step in "
        'its errors. Fix: return a str, such as "clip".'
    )
    assert raised.value.step == "Numbered"
    # A step alone is a chain of one, at 1 (#126: every refusal names the
    # step's position).
    assert raised.value.position == 1


def test_a_default_name_that_raises_passes_its_error_through():
    """What `default_name()` raises reaches the caller unchanged, as what
    `to_learn` raises does."""

    class Broken(sq.Step):
        def default_name(self):
            raise ValueError("no name")

    with pytest.raises(ValueError, match="no name"):
        Broken(to_apply=lambda x: x).apply(ages(1))


class Raising(sq.Step):
    """A step whose `to_apply` raises: inspecting it would fail."""

    def to_apply(self, x, learned):
        """Refuse to build anything."""
        raise RuntimeError("to_apply was called")


class Counted(sq.Step):
    """A step that needs its learned value's truth (`if learned.low == 0`),
    so an inspection fails on a placeholder; it counts its `to_apply` calls."""

    calls = 0

    def to_learn(self, x):
        """Learn the column's smallest value."""
        return {"low": sq.agg.min(x)}

    def to_apply(self, x, learned):
        """Shift the column by its smallest value, unless that is zero."""
        type(self).calls += 1
        if learned.low == 0:
            return x
        return x - learned.low


class Settled(sq.Step):
    """A step whose kind a setting decides, on the instance."""

    def __init__(self, cols=None, *, labels=False):
        super().__init__(cols)
        self.labels = labels
        if labels:
            self.dynamic = True
            self.creates = sqltypes.INTEGER

    def to_apply(self, x, learned):
        """Raise: a declared step is never inspected."""
        raise RuntimeError("to_apply was called")


def test_a_step_declares_static_as_an_attribute():
    """`static = True` on the class is trusted: the step is not inspected.
    Break: inspect a declared step: its `to_apply` raises, so it is dynamic.
    """
    declared = type("Declared", (Raising,), {"static": True})
    assert engine._step_kind(declared(), ages(1)) == "static"
    assert engine._step_declarations(declared()) == ("static", None, False, False)
    # Undeclared, the same step is inspected, and its failure makes it dynamic.
    assert engine._step_kind(Raising(), ages(1)) == "dynamic"
    assert engine._step_declarations(Raising()) == (None, None, False, False)


def test_an_instance_attribute_overrides_the_class_declaration():
    """An attribute set on the instance wins over the class's: a class with
    `static = True` whose instance says it is not static is dynamic, and one
    whose instance sets `dynamic = True` over `static = None` is too.
    Break: read the declarations from the class: both stay static.
    """

    class Declared(Raising):
        static = True

        def __init__(self, **own):
            super().__init__()
            vars(self).update(own)

    assert engine._step_kind(Declared(), ages(1)) == "static"
    not_static = Declared(static=False)
    assert engine._step_kind(not_static, ages(1)) == "dynamic"
    assert engine._step_declarations(not_static)[0] == "dynamic"
    dynamic = Declared(static=None, dynamic=True)
    assert engine._step_kind(dynamic, ages(1)) == "dynamic"
    assert engine._step_declarations(dynamic)[0] == "dynamic"


def test_a_setting_may_decide_the_declaration():
    """An instance attribute set in `__init__` declares, over the class's."""
    assert engine._step_kind(Settled(labels=True), ages(1)) == "dynamic"
    assert engine._step_declarations(Settled(labels=True)) == (
        "dynamic",
        "INTEGER",
        False,
        False,
    )
    # Undeclared, it is inspected, and its to_apply raises.
    assert engine._step_kind(Settled(), ages(1)) == "dynamic"
    assert engine._step_declarations(Settled()) == (None, None, False, False)


def test_creates_takes_a_type_name():
    """`creates` is a DuckDB type or its name, parsed by DuckDB."""
    kind = type(
        "Encoder",
        (sq.Step,),
        {"dynamic": True, "creates": "decimal(18, 3)", "keeps_inputs": True},
    )
    assert engine._step_declarations(kind()) == (
        "dynamic",
        "DECIMAL(18,3)",
        True,
        False,
    )
    nested = type("Nested", (sq.Step,), {"creates": "STRUCT(a INTEGER, b VARCHAR[])"})
    assert engine._step_declarations(nested())[1] == "STRUCT(a INTEGER, b VARCHAR[])"
    wrong = type("Wrong", (sq.Step,), {"creates": "no such type"})
    with pytest.raises(StepError, match=r"Wrong\.creates is 'no such type'"):
        engine._step_declarations(wrong())


def test_declaring_static_and_dynamic_is_refused():
    """Both declared contradict each other: refused when the step is placed,
    in the old text."""
    both = type("Both", (sq.Step,), {"static": True, "dynamic": True})
    with pytest.raises(StepError) as raised:
        both().apply(ages(1))
    assert (raised.value.step, raised.value.position) == ("step", 1)
    assert str(raised.value) == (
        "step (step 1) declares both static=True and dynamic=True, which contradict "
        "each other. Why: static says its outputs never depend on what it learns, "
        "dynamic that they do. Fix: declare one, or neither (sqlearn will then "
        "detect it)."
    )


def test_an_undeclared_step_is_inspected_once_a_session():
    """The inspection's answer is remembered by class and settings until the
    session is reset. Break: forget the answer: three inspections, not one.
    """
    # Its to_apply raises on references, a doubt: asked twice, the second
    # time to see it raise again (the same answer), each inspection.
    Counted.calls = 0
    for _ in range(3):
        assert engine._step_kind(Counted(["age"]), ages(1)) == "dynamic"
    assert Counted.calls == 2
    # Other settings are another identity.
    assert engine._step_kind(Counted(["age"], keep=True), ages(1)) == "dynamic"
    assert Counted.calls == 4
    engine._reset_session()
    assert engine._step_kind(Counted(["age"]), ages(1)) == "dynamic"
    assert Counted.calls == 6


def test_a_step_with_a_function_setting_is_inspected_each_time():
    """A function's repr holds an address a later function may reuse, so a
    step with one is never remembered."""
    calls = []

    def shift(x, learned):
        calls.append(1)
        return x

    for _ in range(2):
        assert engine._step_kind(sq.Step(to_apply=shift), ages(1)) == "static"
    assert len(calls) == 2


def test_two_classes_of_one_name_are_two_identities():
    """Classes made by `type` under one name keep their own answers."""
    first = type("Twin", (sq.Step,), {"to_apply": lambda self, x, learned: x})
    second = type(
        "Twin", (sq.Step,), {"to_apply": lambda self, x, learned: {"a": x, "b": x}}
    )
    assert engine._step_kind(first(), ages(1)) == "static"
    assert engine._step_kind(second(), ages(1)) == "dynamic"


class Interrupted(sq.Step):
    """A step whose `to_apply` is interrupted, as by Ctrl-C."""

    calls = 0

    def to_apply(self, x, learned):
        """Raise KeyboardInterrupt."""
        type(self).calls += 1
        raise KeyboardInterrupt


def test_an_interrupt_during_an_inspection_reaches_the_user():
    """A KeyboardInterrupt in `to_apply` stops the inspection, and is not
    remembered as dynamic. Break: catch it as any failure: dynamic is
    returned, and the second call answers from memory.
    """
    Interrupted.calls = 0
    for _ in range(2):
        with pytest.raises(KeyboardInterrupt):
            engine._step_kind(Interrupted(["age"]), ages(1))
    assert Interrupted.calls == 2


class Signalled(sq.Step):
    """Learns the top of `signalled(x)`, a Python function DuckDB runs in
    the learn statement, whose first call sends this process a real SIGINT,
    as a Ctrl-C does."""

    def to_learn(self, x):
        """The largest value through the function."""
        return {"top": sq.agg.max(duckdb.FunctionExpression("signalled", x))}

    def to_apply(self, x, learned):
        """The column less its top."""
        return x - learned.top


def signalling() -> list[int]:
    """Register `signalled(x)` on sqlearn's connection: its first call
    raises SIGINT. Return the list its calls are counted in."""
    calls: list[int] = []

    def signalled(value: float) -> float:
        calls.append(1)
        if len(calls) == 1:
            signal.raise_signal(signal.SIGINT)
        return value

    engine._connection().create_function("signalled", signalled, ["DOUBLE"], "DOUBLE")
    return calls


def test_a_ctrl_c_while_duckdb_runs_a_learn_raises_keyboardinterrupt():
    """A real SIGINT while DuckDB runs the learn statement (sent from a
    Python function DuckDB runs) reaches the caller as KeyboardInterrupt,
    whatever DuckDB's error says, the step left unlearned, and the session
    learns after. Break: no watcher: the SIGINT is DuckDB's InvalidInput
    error, refused as the step failing while running."""
    signalling()
    step = Signalled(["age"])
    with pytest.raises(KeyboardInterrupt):
        engine.chain_learn([sq.scale.standard(), step], ages(1, 5))
    with pytest.raises(StepError, match="has not learned yet"):
        step.apply(ages(1, 2))
    assert relation(Clip(["age"]).learn(ages(1, 5)).apply(ages(1, 9))).fetchall() == [
        (1,),
        (5,),
    ]


def test_a_users_own_sigint_handler_is_kept_while_sqlearn_learns():
    """With a SIGINT handler of the user's own, a SIGINT during a learn is
    the handler's: it runs, nothing interrupts DuckDB, and the learn ends
    with its values. Break: watch whatever Python's handler: DuckDB is
    interrupted and the learn refused."""
    signalling()
    called: list[int] = []
    before = signal.signal(signal.SIGINT, lambda number, frame: called.append(number))
    try:
        step = Signalled(["age"]).learn(ages(1, 5))
    finally:
        signal.signal(signal.SIGINT, before)
    assert called == [signal.SIGINT]
    assert step.learned.top == {"age": 5}


# The SIGINT watcher's handler left in place with no run watched, as a
# SIGINT landing while a watcher ends could leave it on Windows; then a
# learn (a watcher's whole life), then a SIGINT.
LEFT_IN_PLACE = """
import signal

import _duckdb
import sqlearn as sq
from sqlearn import _native

engine = _native.load(_duckdb.__file__)
engine._connection().execute("CREATE TABLE d AS SELECT 1.0::DOUBLE AS a")
engine._leave_sigint_watcher_installed_for_test()
sq.scale.standard().learn("d")
try:
    signal.raise_signal(signal.SIGINT)
except KeyboardInterrupt:
    print("KeyboardInterrupt")
"""


def test_a_sigint_watcher_left_in_place_never_calls_itself():
    """A watcher's handler already in place when a run starts is not taken
    for the handler before it: after the run Python's own is back, and a
    SIGINT raises KeyboardInterrupt, in a process of its own. Break: keep
    whatever handler was there as the one before: the watcher calls itself
    until the stack overflows."""
    done = subprocess.run(
        [sys.executable, "-c", LEFT_IN_PLACE],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert (done.returncode, done.stdout) == (0, "KeyboardInterrupt\n"), done.stderr


class Asking(sq.Step):
    """Declared dynamic: its `to_apply`, called with the real values between
    the first run and the next, asks the run to stop, as a SIGINT landing
    between two statements does."""

    dynamic = True

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """Ask to stop, then the column less its top."""
        engine._request_interrupt_for_test()
        return x - sq.fn.const(float(learned.top))


class CountedRead(sq.Step):
    """Learns the top of `counted(x)`, a Python function DuckDB runs in its
    learn statement, counting its calls."""

    def to_learn(self, x):
        """The largest value through the function."""
        return {"top": sq.agg.max(duckdb.FunctionExpression("counted", x))}

    def to_apply(self, x, learned):
        """The column less its top."""
        return x - learned.top


def test_a_stop_asked_between_two_statements_runs_no_more():
    """A stop asked between a learn's first statement and its next (DuckDB
    forgets an interrupt when a statement begins) runs no next statement:
    KeyboardInterrupt, the learn statement of the second run never run, no
    step learned. Break: no check before each statement: the second run
    reads the data (the function called) and the learn ends."""
    calls: list[int] = []

    def counted(value: float) -> float:
        calls.append(1)
        return value

    engine._connection().create_function("counted", counted, ["DOUBLE"], "DOUBLE")
    first, second = Asking(["age"]), CountedRead(["age"])
    with pytest.raises(KeyboardInterrupt):
        engine.chain_learn([first, second], ages(1, 5))
    assert calls == []
    for step in (first, second):
        with pytest.raises(StepError, match="has not learned yet"):
            step.apply(ages(1, 2))


def test_a_stop_asked_with_no_run_watched_stops_no_later_run():
    """A stop asked while no run is watched (a SIGINT under a user's own
    handler, or none in progress) is no stop: a later learn, on another
    thread (never watched) or on the main thread, learns. Break: keep the
    request: the next run fails with DuckDB's InterruptException."""
    engine._request_interrupt_for_test()
    done: list[object] = []
    thread = threading.Thread(
        target=lambda: done.append(bounded(lambda: Clip(["age"]).learn(ages(1, 5))))
    )
    thread.start()
    thread.join(timeout=60)
    assert done == [None]
    assert Clip(["age"]).learn(ages(1, 5)).learned.high == {"age": 5}


class Stopped(sq.Step):
    """Declared dynamic: its `to_apply`, between runs, asks the run to stop,
    then raises the user's own interrupt."""

    dynamic = True

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """Ask to stop, then raise."""
        engine._request_interrupt_for_test()
        raise KeyboardInterrupt("mine")


def test_the_users_interrupt_with_a_stop_asked_is_the_one_raised():
    """A step's own KeyboardInterrupt, raised once a stop was asked, reaches
    the caller as raised, its arguments its own, never one made afresh.
    Break: raise a new KeyboardInterrupt whenever a stop was asked."""
    with pytest.raises(KeyboardInterrupt) as raised:
        engine.chain_learn([Stopped(["age"]), sq.scale.standard(["age"])], ages(1, 5))
    assert raised.value.args == ("mine",)


class StopsAtApply(sq.Step):
    """Learns nothing, so `apply` calls its `to_apply`: it asks the run to
    stop, as a Ctrl-C just before the hand-over would."""

    def to_apply(self, x, learned):
        """Ask to stop, then the column through `handed(x)`, a Python
        function DuckDB runs only when it hands the frame over."""
        engine._request_interrupt_for_test()
        return duckdb.FunctionExpression("handed", x)


def test_a_stop_asked_before_a_frame_is_handed_over_hands_none_over():
    """A stop asked while `apply` builds, before DuckDB hands the frame
    over: KeyboardInterrupt, and DuckDB never runs the statement (the
    function in it never called). Break: no check before the hand-over: the
    frame is made, then the interrupt raised."""
    calls: list[int] = []

    def handed(value: int) -> int:
        calls.append(1)
        return value

    engine._connection().create_function("handed", handed, ["INTEGER"], "INTEGER")
    with pytest.raises(KeyboardInterrupt):
        StopsAtApply(["age"]).apply(ages(1, 5), out="numpy")
    assert calls == []


class Encoder(sq.Step):
    """A step keeping its setting under another name, `_mode`, whose kind
    the setting decides."""

    calls = 0

    def __init__(self, cols=None, *, mode="fixed"):
        super().__init__(cols)
        self._mode = mode

    def to_apply(self, x, learned):
        """One expression for "fixed", outputs for "onehot"."""
        type(self).calls += 1
        if self._mode == "fixed":
            return x
        return {"a": x, "b": x}


def test_a_setting_kept_under_another_name_leaves_no_identity():
    """`mode` is not in the instance's attributes, so it cannot key the
    answer: each step is inspected, and each gets its own kind. Break: key
    by the parameter's default: "onehot" recalls "fixed"'s static.
    """
    Encoder.calls = 0
    assert engine._step_kind(Encoder(["age"], mode="fixed"), ages(1)) == "static"
    assert engine._step_kind(Encoder(["age"], mode="onehot"), ages(1)) == "dynamic"
    assert engine._step_kind(Encoder(["age"], mode="onehot"), ages(1)) == "dynamic"
    assert Encoder.calls == 3


class Gathered(sq.Step):
    """A step taking its setting through `**settings` or `*args`, whose kind
    the setting decides: no parameter names it, so the signature cannot
    say where it is held."""

    def __init__(self, *args, **settings):
        super().__init__(["age"])
        self.mode = settings.get("mode", args[0] if args else "fixed")

    def to_apply(self, x, learned):
        """One expression for "fixed", outputs for any other mode."""
        if self.mode == "fixed":
            return x
        return {"a": x, "b": x}


@pytest.mark.parametrize(
    "onehot",
    [lambda: Gathered(mode="onehot"), lambda: Gathered("onehot")],
    ids=["**settings", "*args"],
)
def test_a_setting_gathered_by_star_arguments_leaves_no_identity(onehot):
    """A setting reaching the step through `*args` or `**kwargs` cannot key
    the answer: each step is inspected, and each gets its own kind. Break:
    skip the starred parameters and key by the rest: the "onehot" step
    recalls "fixed"'s static."""
    assert engine._step_kind(Gathered(), ages(1)) == "static"
    assert engine._step_kind(onehot(), ages(1)) == "dynamic"


# ADR 0075's deliberately broken steps, each with the exact message it gets
# (the old Python's tests/src/sqlearn/broken_steps.py, renamed by ADR 0102).


def people() -> duckdb.DuckDBPyRelation:
    """Return a relation of two people: an age and a city each."""
    con: duckdb.DuckDBPyConnection = engine._connection()
    relation = con.sql("SELECT * FROM (VALUES (10.0, 'b'), (20.0, 'a')) t(age, city)")
    assert relation is not None
    return relation


class NeedsValues(sq.Step):
    """A step whose `to_apply` loops over a learned list to build its pairs:
    dynamic."""

    def to_learn(self, x):
        """Learn the distinct values."""
        return {"cities": sq.agg.distinct(x)}

    def to_apply(self, x, learned):
        """One 0/1 column per learned city, as (label, expression) pairs."""
        return [
            (c, (x == sq.fn.const(c)).cast(sqltypes.INTEGER)) for c in learned.cities
        ]


class DeclaredStaticNeedsValues(NeedsValues):
    """NeedsValues declared static, which it is not."""

    static = True


class BadSql(sq.Step):
    """Applies a function DuckDB does not have."""

    def to_apply(self, x, learned):
        """Call a function that does not exist."""
        return duckdb.FunctionExpression("no_such_function", x)


class MissingColumn(sq.Step):
    """Applies an expression over a column the data does not have."""

    def to_apply(self, x, learned):
        """Read a column that is not there."""
        return duckdb.ColumnExpression("no_such_column")


BAD_SQL_FIX = (
    " Fix: check that the step's to_learn and to_apply suit the columns it is given."
)


def test_a_step_declared_static_needing_learned_values_names_them():
    """A step declared static whose `to_apply` loops over `learned.cities`
    to build its pairs is refused while learning, naming the value and the
    fix. Break: trust the declaration: DuckDB's TypeError reaches the user
    with no step named."""
    steps = [sq.Step(), sq.Step(), DeclaredStaticNeedsValues(cols="city")]
    with pytest.raises(StepError) as raised:
        engine.chain_learn(steps, people())
    assert (raised.value.step, raised.value.position) == ("step", 3)
    assert str(raised.value) == (
        "step (step 3) is declared static, but its to_apply() loops over "
        "learned.cities, which is only known after learning. Why: a step that "
        "needs learned values to write its SQL is dynamic. Fix: remove static=True "
        "(sqlearn will then detect it), or set dynamic=True."
    )
    # Undeclared, the same step is inspected dynamic and learns right.
    step = NeedsValues(cols="city").learn(people())
    out = relation(step.apply(people()))
    assert out.columns == ["age", "city_a", "city_b"]
    assert out.fetchall() == [(10.0, 0, 1), (20.0, 1, 0)]


@pytest.mark.parametrize("learning", [False, True])
def test_to_apply_returning_sql_duckdb_refuses_names_the_step(learning):
    """A function DuckDB lacks is traced to the step that called it, last
    in the chain when applied, or before a step that learns from it.
    Break: leave the apply query's refusal unlocated: no step is named."""

    def run() -> None:
        """Learn the step before a scaler, or apply it after a step."""
        if learning:
            engine.chain_learn([BadSql(cols="age"), sq.scale.standard()], people())
        else:
            engine.chain_apply([sq.Step(), BadSql(cols="age")], people())

    with pytest.raises(StepError) as raised:
        run()
    position = 1 if learning else 2
    assert (raised.value.step, raised.value.position) == ("step", position)
    message = str(raised.value)
    assert message.startswith(
        f"step (step {position}) builds SQL that DuckDB refuses. Why: DuckDB says: "
        "Catalog Error: Scalar Function with name no_such_function does not exist!"
    )
    assert message.endswith(BAD_SQL_FIX)


def test_a_step_reading_a_missing_column_names_column_and_step():
    """A column the data lacks is named, with the step that reads it.
    Break: report it as any SQL DuckDB refuses: the column is not named."""
    with pytest.raises(StepError) as raised:
        MissingColumn(cols="age").apply(people())
    assert (raised.value.step, raised.value.position) == ("step", 1)
    assert str(raised.value) == (
        "step (step 1) reads column 'no_such_column', which is not in the data "
        "reaching it. Why: DuckDB says: Binder Error: Referenced column "
        '"no_such_column" not found in FROM clause! Fix: read only columns that '
        "reach the step, or add an earlier step that makes the column."
    )


def test_a_missing_column_follows_duckdbs_case_rule():
    """DuckDB finds a column whatever the case it is asked in, so data to
    apply holding `age` where the step learned on `Age` has the column,
    which is read under the data's own spelling; a column truly absent is
    still refused. Break: compare the names exactly: `Age` is refused as
    missing though DuckDB finds `age`."""
    learned_on = engine._connection().sql('SELECT * FROM (VALUES (1), (100)) v("Age")')
    clip = Clip().learn(learned_on)
    data = engine._connection().sql("SELECT 500 AS age, 7 AS other")
    out = relation(clip.apply(data))
    assert out.columns == ["age", "other"]
    assert out.fetchall() == [(100, 7)]
    with pytest.raises(StepError, match="which the data to apply lacks"):
        clip.apply(engine._connection().sql("SELECT 500 AS other"))


def test_learned_read_before_learn_says_learned():
    """`.learned` read before `learn` is refused in its own words, not as
    an `apply`. Break: the apply wording."""
    with pytest.raises(StepError) as raised:
        _ = Clip(["age"]).learned
    assert str(raised.value) == (
        "clip has not learned yet. Why: .learned holds the values learn computes. "
        "Fix: clip.learn(data) first."
    )
    assert raised.value.step == "clip"


def test_the_learned_table_is_padded_by_code_points():
    """A column name of accented letters is padded as it is shown: by its
    code points, not its UTF-8 bytes. Break: pad by bytes: the accented
    row's values start four columns early."""
    data = engine._connection().sql('SELECT 1 AS "a\u00f1o\u00f1o\u00f1o", 2 AS b')
    assert repr(Clip().learn(data).learned) == (
        "column   low  high\na\u00f1o\u00f1o\u00f1o  1    1\nb        2    2"
    )


def test_default_name_keeps_a_lone_surrogate_out():
    """A `default_name()` returning text with a lone surrogate (which UTF-8
    cannot hold) is the step's error, naming its class, as a non-str is.
    Break: let the conversion's own refusal through: it names no class and
    no position."""

    class Broken(sq.Step):
        def default_name(self):
            return "a\ud800"

    with pytest.raises(StepError) as raised:
        Broken(to_apply=lambda x: x).apply(ages(1))
    assert str(raised.value).startswith(
        "Broken (step 1): Broken.default_name returned text UTF-8 cannot hold. Why: "
    )
    assert raised.value.step == "Broken"
    assert raised.value.position == 1


def test_keep_is_refused_unless_a_bool():
    """`keep` is True or False, as `indicator` is: any other value, even a
    truthy one, is refused naming it, for a step of sqlearn's and a user's.
    Break: read it by its truth: 'yes' and 1 keep the column."""
    for make, who in (
        (lambda keep: sq.scale.standard(keep=keep), "sq.scale.standard"),
        (lambda keep: Clip(keep=keep), "Clip"),
    ):
        for given, shown in (("yes", "'yes'"), (1, "1"), (None, "None")):
            with pytest.raises(SqlearnError) as raised:
                make(given).learn(ages(1, 2))
            assert str(raised.value) == (
                f"{who} got keep={shown}, which is not True or False. Why: keep "
                "says whether to keep each column the step reads and add its "
                "output beside it. Fix: give keep=True or keep=False."
            )


def test_numpy_bools_are_bools():
    """numpy's booleans count as bools, as scikit-learn takes them: `keep`
    and `indicator` accept them. Break: only Python's own bool is one: both
    are refused."""
    import numpy as np

    yes, no = cast("bool", np.True_), cast("bool", np.False_)
    data = ages(1, 2, 3)
    kept = sq.scale.standard(keep=yes).learn(data)
    assert relation(kept.apply(data)).columns == ["age", "age_standard"]
    plain = sq.scale.standard(keep=no).learn(data)
    assert relation(plain.apply(data)).columns == ["age"]
    holes = engine._connection().sql("SELECT * FROM (VALUES (1.0), (NULL)) v(age)")
    imputer = sq.impute(indicator=yes).learn(holes)
    assert relation(imputer.apply(holes)).columns == ["age", "age_missing"]
    sq.impute(indicator=no).learn(holes)


def named(column: str, *values: int) -> duckdb.DuckDBPyRelation:
    """Return a relation of one column spelt as given."""
    rows = ", ".join(f"({v})" for v in values)
    made = engine._connection().sql(f'SELECT * FROM (VALUES {rows}) v("{column}")')
    assert isinstance(made, duckdb.DuckDBPyRelation)
    return made


def test_a_name_in_cols_learned_and_applied_in_another_case():
    """A literal name in `cols` matches the column it names exactly, else the
    one column DuckDB finds for it whatever the case: learned on `age` and
    applied to `Age`, learned on `Age` and applied to `age`, and `cols="Age"`
    learned on `age`. Break: match the name exactly: each learns or applies
    nothing, silently."""
    one = Clip(["age"]).learn(named("age", 1, 100))
    assert relation(one.apply(named("Age", 500))).fetchall() == [(100,)]
    other = Clip(["Age"]).learn(named("age", 1, 100))
    assert other.learned.low == {"age": 1}
    assert relation(other.apply(named("age", 500))).fetchall() == [(100,)]
    back = Clip("Age").learn(named("Age", 1, 100))
    assert relation(back.apply(named("age", 500))).fetchall() == [(100,)]


def test_a_step_that_learns_nothing_follows_the_case_rule_in_cols():
    """A step learning nothing, with `cols=["age"]`, applies to `Age`. Break:
    exact matching: the column comes back unchanged."""
    double = sq.Step(["age"], to_apply=lambda x: x * 2)
    assert relation(double.apply(named("Age", 4))).fetchall() == [(8,)]


def test_a_name_in_cols_matching_no_column_is_refused_naming_the_step():
    """A literal name matching no column, in any case, is refused at learn and
    at apply, naming the step and its position, not dropped in silence. Break:
    drop it: the step learns nothing and returns the data unchanged."""
    with pytest.raises(StepError) as raised:
        Clip(["gone"]).learn(named("age", 1, 2))
    assert (raised.value.step, raised.value.position) == ("clip", 1)
    assert "'gone', which does not reach it" in str(raised.value)
    learned = Clip(["age"]).learn(named("age", 1, 2))
    with pytest.raises(StepError) as raised:
        learned.apply(named("other", 3))
    assert raised.value.step == "clip"
    double = sq.Step(["gone"], to_apply=lambda x: x * 2)
    with pytest.raises(StepError) as raised:
        double.apply(named("age", 4))
    assert (raised.value.step, raised.value.position) == ("step", 1)
    assert "'gone', which does not reach it" in str(raised.value)


def test_a_name_written_in_a_selector_must_match_a_column():
    """A name written in `cols`, alone or inside `|` or `&`, must match a
    column, or the step is refused naming it; only a type selector may match
    nothing. Break: a name inside a combination is dropped: the step learns
    on the numeric columns and says nothing."""
    data = named("age", 1, 2)
    for rule in (
        sq.cols("gone") | sq.cols.numeric(),
        sq.cols.numeric() | sq.cols("gone"),
        sq.cols("gone") & sq.cols.numeric(),
        ~~sq.cols("gone"),
    ):
        with pytest.raises(StepError) as raised:
            Clip(rule).learn(data)
        assert (raised.value.step, raised.value.position) == ("clip", 1)
        assert "'gone', which does not reach it" in str(raised.value)
    learned = Clip(sq.cols.numeric() | sq.cols("age")).learn(data)
    assert learned.learned.low == {"age": 1}
    # A type selector that picks nothing stays silent, as before.
    none = Clip(sq.cols.string()).learn(data)
    assert repr(none.learned) == "clip learns nothing."


def test_a_name_taken_away_by_minus_that_is_absent_changes_nothing():
    """A name only excluded with `-`, absent from the data, changes nothing.
    ASSUMPTION: this is silent, for ADR 0103: excluding a column the data does
    not have excludes nothing, and refusing it would stop a rule written for
    data that sometimes lacks the column. Break: refused as missing."""
    data = named("age", 1, 2)
    learned = Clip(sq.cols.numeric() - sq.cols("gone")).learn(data)
    assert learned.learned.low == {"age": 1}
    # ASSUMPTION: the same under `~`: `~cols("gone")` on data without `gone`
    # selects every column, as before (a ruling for ADR 0103).
    kept = Clip(~sq.cols("gone")).learn(data)
    assert kept.learned.low == {"age": 1}
    # The name on the left of `-` is still written to match.
    with pytest.raises(StepError, match="'gone', which does not reach it"):
        Clip(sq.cols("gone") - sq.cols("age")).learn(data)


def test_a_name_missing_after_a_dynamic_step_is_refused_not_dropped():
    """A step that learns nothing, placed after a dynamic step, with a name
    that never appears is refused naming it when `learn` freezes the chain
    as it applies, not applied to nothing. Break: the chain's walk past an
    unapplied step lists no unmatched name."""
    holes = engine._connection().sql("SELECT * FROM (VALUES (1.0), (NULL)) v(age)")
    imputer = sq.impute(indicator=True)
    doubling = sq.Step(["gone"], to_apply=lambda x: x * 2)
    with pytest.raises(StepError) as raised:
        engine.chain_learn([imputer, doubling], holes)
    assert raised.value.position == 2
    assert "'gone', which does not reach it" in str(raised.value)


class Printed:
    """A setting whose class prints a constant, whatever it holds."""

    def __init__(self, dynamic: bool) -> None:
        """Hold whether a step using this setting is dynamic."""
        self.dynamic = dynamic

    def __repr__(self) -> str:
        """Print the same text for every object."""
        return "Printed"


class Holder(sq.Step):
    """A step whose kind a non-plain setting decides; counts its inspections."""

    calls = 0

    def __init__(self, cols=None, *, thing=None):
        super().__init__(cols)
        self.thing = thing

    def to_apply(self, x, learned):
        """One expression, or two outputs when the setting says so."""
        type(self).calls += 1
        if self.thing is not None and self.thing.dynamic:
            return {"a": x, "b": x}
        return x


def test_a_setting_printing_a_constant_gives_no_shared_inspection():
    """Two steps whose one setting prints the same text but differ in kind
    are each inspected on their own (#126 G2). Break: key by any repr: the
    second recalls the first's static."""
    Holder.calls = 0
    assert engine._step_kind(Holder(["age"], thing=Printed(False)), ages(1)) == "static"
    assert engine._step_kind(Holder(["age"], thing=Printed(True)), ages(1)) == "dynamic"
    assert Holder.calls == 2


class Tagged(sq.Step):
    """A step counting its inspections, with one setting."""

    calls = 0

    def __init__(self, cols=None, *, tag=None):
        super().__init__(cols)
        self.tag = tag

    def to_apply(self, x, learned):
        """Pass the column through."""
        type(self).calls += 1
        return x


PLAIN = [
    None,
    True,
    7,
    1.5,
    float("nan"),
    "text",
    b"bytes",
    decimal.Decimal("1.10"),
    datetime.datetime(2026, 1, 2, 3, 4, 5),
    datetime.datetime(2026, 1, 2, tzinfo=datetime.UTC),
    datetime.date(2026, 1, 2),
    datetime.time(3, 4),
    datetime.timedelta(days=2),
    (1, "a", None),
    [1, [2, (3,)]],
    {"k": [1, 2], "j": {"x": 1.5}},
    frozenset({1, 2, 3}),
    frozenset({"b", "a"}),
    sq.cols("age"),
    sq.cols.numeric(),
    sq.cols.numeric() - sq.cols("id"),
    ~sq.cols.string(),
]


@pytest.mark.parametrize("value", PLAIN, ids=repr)
def test_plain_settings_are_remembered(value):
    """A plain setting (and what holds only plain values) keys one inspection
    a class and settings, however many equal steps. Break: no identity for
    it: three inspections, not one."""
    Tagged.calls = 0
    for _ in range(3):
        assert engine._step_kind(
            Tagged(["age"], tag=copy.deepcopy(value)), ages(1)
        ) == ("static")
    assert Tagged.calls == 1


def test_settings_that_differ_in_type_or_container_are_other_identities():
    """1, True and 1.0 differ, so do a list, a tuple and a frozenset of the
    same item, -0.0 and 0.0, and a str and a bytes. Guards the direction
    where unequal settings must not share an answer. Break: key by equality
    or drop the container's class: they share."""
    Tagged.calls = 0
    distinct = [1, True, 1.0, [1], (1,), frozenset([1]), -0.0, 0.0, "a", b"a"]
    for value in distinct:
        engine._step_kind(Tagged(["age"], tag=value), ages(1))
    assert Tagged.calls == len(distinct)


def test_a_self_containing_setting_is_walked_without_recursion():
    """A list holding itself, and a list nested 100,000 deep, give an
    identity by an explicit stack (ADR 0098) and do not crash."""
    loop: list[object] = []
    loop.append(loop)
    deep: list[object] = []
    for _ in range(100_000):
        deep = [deep]
    Tagged.calls = 0
    for value in (loop, deep):
        for _ in range(2):
            engine._step_kind(Tagged(["age"], tag=value), ages(1))
    assert Tagged.calls == 2


def test_a_setting_of_another_class_is_inspected_each_time():
    """A numpy scalar, a set, a subclass of int and a naive-looking object
    are not plain: no identity. Break: key by repr: one inspection."""
    import enum

    import numpy as np

    class Colour(enum.IntEnum):
        RED = 1

    Tagged.calls = 0
    values = [np.float64(1.5), {1, 2}, Colour.RED, Printed(False)]
    for value in values:
        for _ in range(2):
            engine._step_kind(Tagged(["age"], tag=value), ages(1))
    assert Tagged.calls == 2 * len(values)


def test_equal_selectors_share_an_inspection_and_others_do_not():
    """`cols=sq.cols.numeric()` twice is one inspection; `numeric()` and
    `text()`-like `string()` are two; a name holding a comma is not two
    names. Break: no identity for selectors: three inspections for the
    first pair."""
    Tagged.calls = 0
    for _ in range(2):
        engine._step_kind(Tagged(sq.cols.numeric()), ages(1))
    assert Tagged.calls == 1
    engine._step_kind(Tagged(sq.cols.string()), ages(1))
    assert Tagged.calls == 2
    engine._step_kind(Tagged(sq.cols("a, b")), ages(1))
    engine._step_kind(Tagged(sq.cols("a", "b")), ages(1))
    assert Tagged.calls == 4


# A step is static only when two sets of stand-ins give one output (#126 G5,
# G7): `to_apply` is asked with references to the learned values, then with
# constants of the types `to_learn`'s aggregates bind to; the answers must be
# one tree once the references are read as those constants.


class TextOfTop(sq.Step):
    """Compare the column to the text of its learned largest value: the SQL
    holds the value's text, which only learning knows."""

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """1 where the row equals the text of the largest value, else 0."""
        return (x == sq.fn.const(str(learned.top))).cast(sqltypes.INTEGER)


def test_a_step_comparing_to_the_text_of_a_learned_value_is_dynamic():
    """The text of a reference and of a constant differ, so the two answers
    differ: dynamic, and `to_apply` gets the value itself, 'b'.
    Break: ask `to_apply` once, with references: static, and the apply
    compares to the constant's SQL text "'b'": every row 0."""
    assert engine._step_kind(TextOfTop(cols="city"), people()) == "dynamic"
    step = TextOfTop(cols="city").learn(people())
    out = relation(step.apply(people()))
    assert out.columns == ["age", "city"]
    assert out.fetchall() == [(10.0, 1), (20.0, 0)]


class PickedColumn(sq.Step):
    """Read the column whose name the data holds: the column's name comes
    from a learned value."""

    def to_learn(self, x):
        """Learn the name held."""
        return {"pick": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column named by the learned value."""
        return duckdb.ColumnExpression(str(learned.pick))


def test_a_step_naming_a_column_from_a_learned_value_is_dynamic():
    """A column named from a learned value's text is no static SQL: dynamic,
    and it reads `age`. Break: ask once, with references: static."""
    data = engine._connection().sql(
        "SELECT * FROM (VALUES (10.0, 'age'), (20.0, 'age')) t(age, which)"
    )
    assert engine._step_kind(PickedColumn(cols="which"), data) == "dynamic"
    step = PickedColumn(cols="which").learn(data)
    out = relation(step.apply(data))
    assert out.columns == ["age", "which"]
    assert out.fetchall() == [(10.0, 10.0), (20.0, 20.0)]


class Standardised(sq.Step):
    """Centre and scale by the learned mean and standard deviation."""

    def to_learn(self, x):
        """Learn the mean and the population standard deviation."""
        return {"mean": sq.agg.mean(x), "std": sq.agg.std(x)}

    def to_apply(self, x, learned):
        """(x - mean) / std."""
        return (x - learned.mean) / learned.std


def test_a_true_static_step_stays_static():
    """Its SQL is the same whatever the values: static, and it applies
    (1 - 3) / 2 and (5 - 3) / 2. Break: compare the answers before reading
    the references as the constants: every step is dynamic."""
    assert engine._step_kind(Standardised(["age"]), ages(1, 5)) == "static"
    step = Standardised(["age"]).learn(ages(1, 5))
    assert relation(step.apply(ages(1, 5))).fetchall() == [(-1.0,), (1.0,)]


class Branching(sq.Step):
    """Shift by the learned smallest value only when it is given a reference:
    a step that tells a reference from a constant (G7)."""

    def to_learn(self, x):
        """Learn the smallest value."""
        return {"low": sq.agg.min(x)}

    def to_apply(self, x, learned):
        """x - low for a reference, x itself otherwise."""
        if str(learned.low).startswith('"learn"'):
            return x - learned.low
        return x


def test_a_step_branching_on_reference_or_constant_is_dynamic():
    """Given a reference it shifts, given a constant it does not: the two
    answers differ, so it is dynamic, and applies as with the value, the
    column itself. Break: give the second set references too: static."""
    assert engine._step_kind(Branching(["age"]), ages(1, 5)) == "dynamic"
    step = Branching(["age"]).learn(ages(1, 5))
    assert relation(step.apply(ages(1, 5))).fetchall() == [(1,), (5,)]


class Shifted(sq.Step):
    """A static step that counts its `to_apply` calls."""

    calls = 0

    def to_learn(self, x):
        """Learn the smallest value."""
        return {"low": sq.agg.min(x)}

    def to_apply(self, x, learned):
        """x - low."""
        type(self).calls += 1
        return x - learned.low


def test_the_inspection_is_remembered_once_per_class_and_settings():
    """It reads its learned value, a doubt: the first inspection asks
    `to_apply` with references twice, then with constants, then with each
    extreme constant an INTEGER takes (NULL, 0, its largest), six calls;
    the same class and settings after it, not at all. Break: no stronger
    test: two calls; forget the answer: eighteen."""
    Shifted.calls = 0
    assert engine._step_kind(Shifted(["age"]), ages(1)) == "static"
    assert Shifted.calls == 6
    for _ in range(2):
        assert engine._step_kind(Shifted(["age"]), ages(1)) == "static"
    assert Shifted.calls == 6


class DeclaredTextOfTop(TextOfTop):
    """TextOfTop declared static, which it is not."""

    static = True


def test_a_declared_static_step_that_lies_is_refused():
    """A user's `static = True` is checked by the same two sets, once per
    class and settings: its SQL differs with the value, so it is refused
    naming the value (G5). Break: trust the declaration: it learns, and
    the apply compares to "'b'", every row 0, silently."""
    with pytest.raises(StepError) as raised:
        DeclaredTextOfTop(cols="city").learn(people())
    assert (raised.value.step, raised.value.position) == ("step", 1)
    assert str(raised.value) == (
        "step (step 1) is declared static, but its to_apply() uses learned.top, "
        "which is only known after learning. Why: a step that needs learned values "
        "to write its SQL is dynamic. Fix: remove static=True (sqlearn will then "
        "detect it), or set dynamic=True."
    )


# A user's step detected in levels (#126, Tomas's item of 2026-12-18): its
# declaration, checked; the remembered answer; the two sets of stand-ins; on
# doubt (the step raised, read a learned value, or gave different shapes),
# the stronger test: the same stand-ins twice, then extreme constants; the
# check on the real columns while learning. The check at `apply` is the next
# task's (a user's step frozen at learn).


class ZeroSpread(sq.Step):
    """Centre and scale, but only centre when the spread is zero: a branch
    on a learned value's own number, a constant's `.value` while static, the
    float itself while dynamic (a reference is neither)."""

    def to_learn(self, x):
        """Learn the mean and the population standard deviation."""
        return {"mean": sq.agg.mean(x), "std": sq.agg.std(x)}

    def to_apply(self, x, learned):
        """x - mean when the spread is zero, else (x - mean) / std."""
        # `.value` is duckdb's `Lit.value`: the 0 stand-in of a DOUBLE
        # reaches Python as a literal (`Lit`), so its number is readable;
        # a reference (`Col`) has none.
        spread = getattr(learned.std, "value", learned.std)
        if isinstance(spread, float) and spread == 0:
            return x - learned.mean
        return (x - learned.mean) / learned.std


def test_a_step_branching_on_a_zero_spread_is_found_dynamic():
    """References and small constants both take the second branch, one
    tree: only the extreme constant 0 shows the first, so it is dynamic,
    and on data of no spread it centres. Break: skip the extreme
    constants: static."""
    assert engine._step_kind(ZeroSpread(["age"]), ages(1, 5)) == "dynamic"
    step = ZeroSpread(["age"]).learn(ages(3, 3))
    assert relation(step.apply(ages(3, 3))).fetchall() == [(0.0,), (0.0,)]
    step = ZeroSpread(["age"]).learn(ages(1, 5))
    assert relation(step.apply(ages(1, 5))).fetchall() == [(-1.0,), (1.0,)]


class DeclaredZeroSpread(ZeroSpread):
    """ZeroSpread declared static, which it is not."""

    static = True


def test_a_declared_static_step_branching_on_a_zero_spread_is_refused():
    """A user's `static = True` meets the extreme constants too: its SQL
    changes at a zero spread, so it is refused naming the value, though the
    data learned on has a spread. Break: skip the extreme constants for a
    declared step: it learns and applies, silently wrong at a zero spread.
    """
    with pytest.raises(StepError) as raised:
        DeclaredZeroSpread(["age"]).learn(ages(1, 5))
    assert (raised.value.step, raised.value.position) == ("step", 1)
    assert str(raised.value) == (
        "step (step 1) is declared static, but its to_apply() uses learned.std, "
        "which is only known after learning. Why: a step that needs learned values "
        "to write its SQL is dynamic. Fix: remove static=True (sqlearn will then "
        "detect it), or set dynamic=True."
    )


class Alternating(sq.Step):
    """A step whose `to_apply` subtracts on odd calls and adds on even ones:
    no deterministic code."""

    calls = 0

    def to_learn(self, x):
        """Learn the smallest value."""
        return {"low": sq.agg.min(x)}

    def to_apply(self, x, learned):
        """x - low, then x + low, in turn."""
        type(self).calls += 1
        if type(self).calls % 2:
            return x - learned.low
        return x + learned.low


NONDETERMINISTIC = (
    "step (step 1) gave two different answers from its to_apply() to the same "
    "learned values. Why: sqlearn calls to_apply more than once while it learns "
    "(to inspect the step and to learn it), then keeps the answer it gives with "
    "the real values for apply, so its answer may depend only on the column, the "
    "learned values and the step's settings. Fix: build to_apply's answer "
    "from x, learned and the settings alone, keeping counters, random draws and "
    "the clock out of it; randomness the data needs belongs in the SQL it "
    "returns (DuckDB's random())."
)


def test_a_step_answering_differently_to_the_same_stand_ins_is_refused():
    """It reads a learned value, a doubt: the same references twice give
    x - low, then x + low, so it is refused naming the step, on every
    inspection (never remembered). Break: skip the second ask: dynamic,
    and it learns, its answer drifting by the call."""
    Alternating.calls = 0
    for _ in range(2):
        with pytest.raises(StepError) as raised:
            Alternating(["age"]).learn(ages(1, 5))
        assert (raised.value.step, raised.value.position) == ("step", 1)
        assert str(raised.value) == NONDETERMINISTIC
    with pytest.raises(StepError, match="two different answers"):
        engine._step_kind(Alternating(["age"]), ages(1, 5))


class RandomNames(sq.Step):
    """A step naming its one output by a counter: other names each call."""

    calls = 0

    def to_learn(self, x):
        """Learn the smallest value."""
        return {"low": sq.agg.min(x)}

    def to_apply(self, x, learned):
        """{"v<call>": x - low}."""
        type(self).calls += 1
        return {f"v{type(self).calls}": x - learned.low}


def test_a_step_naming_its_outputs_otherwise_on_each_call_is_refused():
    """Outputs make it dynamic, and its reading a learned value a doubt: the
    same references twice give the labels v1 and v2, refused. Break: ask
    twice only for one expression: it learns names that apply never
    makes."""
    RandomNames.calls = 0
    with pytest.raises(StepError) as raised:
        RandomNames(["age"]).learn(ages(1, 5))
    assert str(raised.value) == NONDETERMINISTIC


class RefusesNoSpread(sq.Step):
    """A step whose own code refuses a zero spread it can see."""

    def to_learn(self, x):
        """Learn the mean and the population standard deviation."""
        return {"mean": sq.agg.mean(x), "std": sq.agg.std(x)}

    def to_apply(self, x, learned):
        """(x - mean) / std; a ValueError for a known zero spread."""
        if getattr(learned.std, "value", None) == 0:
            raise ValueError("no spread to scale by")
        return (x - learned.mean) / learned.std


def test_a_step_raising_on_an_extreme_stand_in_is_dynamic_not_refused():
    """A raise in the stronger test is no proof of anything but a need for
    the value: dynamic, never refused, and it learns and applies. Break:
    read a raise there as a lie: refused."""
    assert engine._step_kind(RefusesNoSpread(["age"]), ages(1, 5)) == "dynamic"
    step = RefusesNoSpread(["age"]).learn(ages(1, 5))
    assert relation(step.apply(ages(1, 5))).fetchall() == [(-1.0,), (1.0,)]


class ReadsNothing(sq.Step):
    """A step that learns a value its `to_apply` never reads; it counts its
    calls."""

    calls = 0

    def to_learn(self, x):
        """Learn the smallest value."""
        return {"low": sq.agg.min(x)}

    def to_apply(self, x, learned):
        """Twice the column."""
        type(self).calls += 1
        return x * 2


def test_a_step_in_no_doubt_is_asked_once_a_set_once_a_session():
    """Reading no learned value and agreeing under both sets, it is in no
    doubt: two calls, then remembered. Break: take every step as in doubt:
    six calls (the repeat, and NULL, 0 and the largest INTEGER)."""
    ReadsNothing.calls = 0
    for _ in range(3):
        assert engine._step_kind(ReadsNothing(["age"]), ages(1)) == "static"
    assert ReadsNothing.calls == 2


class InfiniteTop(sq.Step):
    """Branch on whether the learned largest value is infinite, read from
    the constant's `.value` where it has one."""

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column itself for an infinite top, else x - top."""
        top = getattr(learned.top, "value", None)
        if isinstance(top, float) and math.isinf(top):
            return x
        return x - learned.top


def test_a_branch_on_an_infinity_read_through_value_is_not_seen():
    """The extremes reach a branch on the expression's text or tree, and on
    `.value` only where the constant reaches Python as a literal: NaN
    crosses as a cast and the infinities as written SQL, with no `.value`,
    so this step is inspected static (and learns and applies by the same
    path, so its answer is not wrong for finite data). Break: hand the
    infinities over as literals: dynamic.
    ASSUMPTION: the handover is left as it is (the controller's ruling of
    2026-12-18, for ADR 0103)."""
    assert engine._step_kind(InfiniteTop(["age"]), ages(1, 5)) == "static"
    step = InfiniteTop(["age"]).learn(ages(1, 5))
    assert relation(step.apply(ages(1, 5))).fetchall() == [(-4,), (0,)]


# Frozen at learn (#126, Tomas's item of 2026-12-18): a user's step's
# `to_apply` is called during `learn` with the real values, and `apply`
# builds from the expressions it gave then, calling no code of the user's.

SHIFT = {"by": 1}


class GlobalShift(sq.Step):
    """Static: the column plus its learned largest value times a shift read
    from a global when `to_apply` runs."""

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """x + top * the global shift."""
        return x + learned.top * sq.fn.const(SHIFT["by"])


class Counting(sq.Step):
    """Static: the column plus a setting the user changes after `learn`."""

    def __init__(self, cols=None, *, by=1):
        super().__init__(cols)
        self.by = by

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """x + top * by."""
        return x + learned.top * sq.fn.const(self.by)


class Clock:
    """A clock the test moves by hand."""

    def __init__(self):
        self.day = datetime.date(2026, 1, 1)


CLOCK = Clock()


class Dated(sq.Step):
    """Dynamic: one output named by the learned largest value and the
    clock's day, as a dynamic step may build its names from both."""

    dynamic = True

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """`<column>_<top>_<day>`: the column minus the top."""
        return {f"{learned.top}_{CLOCK.day.day}": x - sq.fn.const(learned.top)}


def change_shift():
    """Move the global shift."""
    SHIFT["by"] = 100


def change_setting(step):
    """Count the step's own setting up."""
    step.by += 99


def move_clock():
    """Move the clock a day on."""
    CLOCK.day = datetime.date(2026, 1, 2)


@pytest.mark.parametrize(
    ("make", "change", "columns", "rows"),
    [
        (GlobalShift, lambda step: change_shift(), ["age"], [(4,), (13,)]),
        (Counting, change_setting, ["age"], [(4,), (13,)]),
        (Dated, lambda step: move_clock(), ["age_3_1"], [(-2,), (7,)]),
    ],
    ids=["a global", "its own setting", "the clock"],
)
def test_a_step_changing_after_learn_applies_what_it_learned(
    make, change, columns, rows
):
    """Learned on (1), (3), each step's output is fixed then: a global, its
    own setting or the clock changed before `apply` changes nothing.
    Break: call `to_apply` again at `apply`: the shift is 100 (`age` + 300),
    the column named `age_3_2`."""
    SHIFT["by"] = 1
    CLOCK.day = datetime.date(2026, 1, 1)
    try:
        step = make(["age"]).learn(ages(1, 3))
        change(step)
        out = relation(step.apply(ages(1, 10)))
        assert out.columns == columns
        assert out.fetchall() == rows
    finally:
        SHIFT["by"] = 1
        CLOCK.day = datetime.date(2026, 1, 1)


class Watched(sq.Step):
    """Counts every call of its `to_learn` and `to_apply`; static or
    dynamic by its `outputs` setting."""

    calls = 0

    def __init__(self, cols=None, *, outputs=False):
        super().__init__(cols)
        self.outputs = outputs

    def to_learn(self, x):
        """Learn the largest value, counted."""
        type(self).calls += 1
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """x - top, or the outputs `low` and `high`, counted."""
        type(self).calls += 1
        if self.outputs:
            return {"low": x - learned.top, "high": x + learned.top}
        return x - learned.top


class WatchedNothing(sq.Step):
    """Learns nothing; counts its `to_apply` calls."""

    calls = 0

    def to_apply(self, x, learned):
        """x + 1, counted."""
        type(self).calls += 1
        return x + 1


def test_apply_calls_no_user_code(tmp_path):
    """Once learned, a chain of a static, a dynamic and a step that learns
    nothing applies with no call of theirs, to a relation, a frame and a
    file. Break: call `to_apply` at `apply`: three calls an apply."""
    steps = [
        Watched(["age"], outputs=True),
        Watched(["age_high"]),
        WatchedNothing(["age_low"]),
    ]
    engine.chain_learn(steps, ages(1, 3))
    Watched.calls = WatchedNothing.calls = 0
    rel = relation(engine.chain_apply(steps, ages(2, 4)))
    frame = engine.chain_apply(steps, ages(2, 4), "pandas")
    path = engine.chain_apply(
        steps, ages(2, 4), sq.out.parquet(tmp_path / "frozen.parquet")
    )
    assert Watched.calls == WatchedNothing.calls == 0
    # age_low = age - 3 + 1, age_high = age + 3 - 6.
    expected = [(0, -1), (2, 1)]
    assert rel.columns == ["age_low", "age_high"]
    assert rel.fetchall() == expected
    assert list(frame.itertuples(index=False, name=None)) == expected
    con = engine._connection()
    assert con.sql(f"SELECT * FROM '{path}'").fetchall() == expected
    assert Watched.calls == WatchedNothing.calls == 0


def test_a_learned_step_applied_to_a_retyped_column_is_refused_naming_it():
    """Learned on integers, `x - top` applied to text does not bind: the
    step is refused, named at its position, never built again for the new
    type. Break: let DuckDB's binder error through: no step is named."""
    step = Watched(["age"]).learn(ages(1, 3))
    with pytest.raises(StepError) as raised:
        step.apply(
            engine._connection().sql("SELECT * FROM (VALUES ('a'), ('b')) v(age)")
        )
    assert (raised.value.step, raised.value.position) == ("step", 1)
    assert str(raised.value).startswith("step (step 1) ")


def test_a_copy_of_a_learned_step_applies_what_it_learned():
    """`copy.copy` of a learned step shares its frozen answers, which nothing
    changes: the copy applies what the original learned, with no call of the
    user's, after the original's setting changed. Break: copy the step's
    Python state only and rebuild at `apply`: the shift is 100."""
    step = Counting(["age"]).learn(ages(1, 3))
    twin = cast(Counting, copy.copy(step))
    change_setting(step)
    twin.by = 7
    assert relation(twin.apply(ages(1, 10))).fetchall() == [(4,), (13,)]
    assert relation(step.apply(ages(1, 10))).fetchall() == [(4,), (13,)]


def test_a_learned_step_that_learns_nothing_applies_to_the_columns_it_was_frozen_on():
    """A step that learns nothing, once learned, is frozen on the columns it
    was applied to then: a column the data to apply adds is passed through,
    not given to `to_apply`. Break: resolve `cols` again at `apply`: `b` is
    incremented too.
    ASSUMPTION: freezing covers a step that learns nothing (for ADR 0103);
    one never learned still calls `to_apply` at `apply`."""
    con = engine._connection()
    step = WatchedNothing().learn(con.sql("SELECT 1 AS a"))
    out = relation(step.apply(con.sql("SELECT 1 AS a, 5 AS b")))
    assert out.columns == ["a", "b"]
    assert out.fetchall() == [(2, 5)]


class Tallied(sq.Step):
    """Declared dynamic: its one output adds 1000 times the number of its
    `to_apply` calls past the repeat's two on stand-ins, a different
    expression on every later call: nondeterminism only the real values
    see, which the repeat cannot (KNOWN, #134)."""

    dynamic = True
    calls = 0

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """`o`: x + 1000 * (calls - 2), never below x."""
        type(self).calls += 1
        return {"o": x + sq.fn.const(max(type(self).calls - 2, 0) * 1000)}


def test_a_step_answering_differently_each_call_keeps_its_first_real_answer():
    """Learned alone, its one call with the real values is the answer kept:
    two applies give x + 1000, and no call is made but that one.
    Break: call `to_apply` at `apply`: x + 2000 then x + 3000, five calls."""
    Tallied.calls = 0
    step = Tallied(["age"]).learn(ages(1, 3))
    first = relation(step.apply(ages(1, 3))).fetchall()
    second = relation(step.apply(ages(1, 3))).fetchall()
    assert first == second == [(1001,), (1003,)]
    # The repeat's two calls on stand-ins, then the one with real values.
    assert Tallied.calls == 3


def test_a_dynamic_step_in_a_chain_keeps_the_answer_the_next_step_learned_on():
    """A scaler after it learns on the dynamic step's one real-values answer,
    and `apply` applies that very answer: centred, (-1), (1).
    Break: keep a second call's answer: the scaler's centre 1002 meets
    x + 2000, (999), (1001), silently."""
    Tallied.calls = 0
    steps = [Tallied(["age"]), sq.scale.standard()]
    engine.chain_learn(steps, ages(1, 3))
    out = relation(engine.chain_apply(steps, ages(1, 3)))
    assert out.columns == ["age_o"]
    assert out.fetchall() == [(-1.0,), (1.0,)]
    assert Tallied.calls == 3


class Drifting(sq.Step):
    """Undeclared static: x - top, until its `to_apply` has been called
    `after` times; from then on x - top + 100."""

    calls = 0

    def __init__(self, cols=None, *, after=0):
        super().__init__(cols)
        self.after = after

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """x - top, drifting by 100 after `after` calls."""
        type(self).calls += 1
        if type(self).calls > self.after:
            return x - learned.top + 100
        return x - learned.top


@pytest.mark.parametrize("after", range(1, 13))
def test_a_static_step_drifting_on_a_later_call_never_applies_unlike_it_learned(after):
    """Whichever call it drifts on, the scaler after it learns on the answer
    that is applied: (-1), (1) (a shift does not move a scaled column).
    Drifting on the first call, the inspection's second ask of the same
    references differs, and the step is refused instead; drifting on the
    8th, the run's own answer to the references, the check finds it
    different and the step learns again as dynamic.
    Break: keep a fresh call's answer: on the 8th or 10th call the scaler's
    centre meets the drifted tree, (99), (101), silently."""
    Drifting.calls = 0
    steps = [Drifting(["age"], after=after), sq.scale.standard()]
    if after == 1:
        with pytest.raises(StepError, match="gave two different answers") as refused:
            engine.chain_learn(steps, ages(1, 3))
        assert (refused.value.step, refused.value.position) == ("step", 1)
        return
    engine.chain_learn(steps, ages(1, 3))
    out = relation(engine.chain_apply(steps, ages(1, 3)))
    assert out.fetchall() == [(-1.0,), (1.0,)]


def test_a_learned_step_applied_to_a_widened_column_applies_its_tree():
    """Learned on INTEGER, `x - top` applied to DOUBLE binds: DuckDB widens
    the constant, and the kept tree applies, not decided again.
    ASSUMPTION: a retype the kept tree binds to is applied, not refused (for
    ADR 0103). Break: refuse any type other than the one learned on."""
    step = Watched(["age"]).learn(ages(1, 3))
    con = engine._connection()
    out = relation(step.apply(con.sql("SELECT * FROM (VALUES (1.5::DOUBLE)) v(age)")))
    assert out.fetchall() == [(-1.5,)]


class FailsOnce(sq.Step):
    """Declared static: x - top, but its `to_apply` raises ValueError on
    call number `bad`, and answers x - top + 100 after it."""

    static = True
    calls = 0

    def __init__(self, cols=None, *, bad=0):
        super().__init__(cols)
        self.bad = bad

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """x - top; raise once on call `bad`; x - top + 100 after it."""
        type(self).calls += 1
        if type(self).calls == self.bad:
            raise ValueError("once")
        if type(self).calls > self.bad:
            return x - learned.top + 100
        return x - learned.top


@pytest.mark.parametrize(
    ("bad", "scaled"), [(8, False), (9, True)], ids=["alone", "before a scaler"]
)
def test_a_declared_static_step_whose_check_raised_is_refused_at_learn(bad, scaled):
    """Its one call with the real values, the check's, raised: `learn` raises
    the step's own error, the ValueError its cause, never asking again.
    Break: leave the failure to the freeze: a fresh call answers x - top +
    100, kept silently ((99), (101) after the scaler, whose centre is -1)."""
    FailsOnce.calls = 0
    steps = [FailsOnce(["age"], bad=bad)] + ([sq.scale.standard()] if scaled else [])
    with pytest.raises(StepError) as raised:
        engine.chain_learn(steps, ages(1, 3))
    assert (raised.value.step, raised.value.position) == ("step", 1)
    assert str(raised.value).startswith(
        "step (step 1) failed in its to_apply() with ValueError: once."
    )
    assert type(raised.value.__cause__) is ValueError
    assert FailsOnce.calls == bad


@pytest.mark.parametrize("bad", range(1, 12))
def test_a_declared_static_step_raising_once_is_refused_or_applies_as_learned(bad):
    """Whichever call raises, before a scaler: `learn` refuses the step, or
    the scaler learned on what is applied, (-1), (1).
    Break: leave a failed check to the freeze: on call 9, (99), (101)."""
    FailsOnce.calls = 0
    steps = [FailsOnce(["age"], bad=bad), sq.scale.standard()]
    try:
        engine.chain_learn(steps, ages(1, 3))
    except StepError as refused:
        assert refused.position == 1  # noqa: PT017
        return
    assert relation(engine.chain_apply(steps, ages(1, 3))).fetchall() == [
        (-1.0,),
        (1.0,),
    ]


class FloatMean(sq.Step):
    """Declared static, yet its `to_apply` needs the real mean."""

    static = True

    def to_learn(self, x):
        """Learn the mean."""
        return {"mean": sq.agg.mean(x)}

    def to_apply(self, x, learned):
        """x - the mean as a Python float."""
        return x - sq.fn.const(float(learned.mean))


def test_a_declared_static_step_needing_a_real_value_is_refused_at_learn():
    """`float(learned.mean)` cannot be built from a reference: the step is
    refused at learn as declared static, naming the value.
    Break: leave the failure to the freeze: a fresh call with a constant
    raises its TypeError instead."""
    with pytest.raises(StepError) as raised:
        FloatMean(["age"]).learn(ages(1, 3))
    assert str(raised.value).startswith(
        "step (step 1) is declared static, but its to_apply() loops over "
        "learned.mean, which is only known after learning."
    )


class Misspelt(sq.Step):
    """Declared static, with a NameError in `to_apply`; keeps the text of the
    learned value each call was given."""

    static = True
    seen: ClassVar[list[str]] = []

    def to_learn(self, x):
        """Learn the largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """Read a name that does not exist."""
        # Its table, which reads no value by name (that would be a use).
        type(self).seen.append(repr(learned))
        return x - undefined_name  # noqa: F821  # ty: ignore[unresolved-reference]


def test_a_declared_static_steps_name_error_is_its_own_error_at_learn():
    """Its NameError reaches the caller of `learn` as the step's own error,
    the NameError its cause, raised while its declaration is checked (it
    raises on every call, so the planner's repeat on doubt raises it): every
    call was given a placeholder, none the real value. A guard: it passed
    before this fix too. Break: trust a declaration whose check raised and
    leave the failure to the freeze: a last call given the real value, 3."""
    Misspelt.seen.clear()
    with pytest.raises(StepError) as raised:
        Misspelt(["age"]).learn(ages(1, 3))
    assert str(raised.value).startswith(
        "step (step 1) failed in its to_apply() with NameError: name "
        "'undefined_name' is not defined."
    )
    assert type(raised.value.__cause__) is NameError
    assert Misspelt.seen
    assert all('"learn"."v0"' in seen for seen in Misspelt.seen), Misspelt.seen


# A step's method running sqlearn while sqlearn runs it (#126's G6).

REENTERED = (
    "a step's method may not run sqlearn, or a query on its connection, while "
    "sqlearn runs it."
)
REENTERED_WHY_FIX = (
    " Why: sqlearn calls a step's methods in the middle of its own run, holding "
    "its connection, so a run or a query started from inside one would meet that "
    "connection in the middle of a statement. Fix: build what the step needs from "
    "x and its learned values (sq.agg, sq.fn), and learn, apply or query anything "
    "else before or after this step's learn or apply, or on a connection of its "
    "own (con.cursor())."
)


def bounded(work) -> BaseException | None:
    """Run `work` in another thread, bounded at 60 s: a nested run that waits
    on the connection the outer run holds is a failure here, not a hang.
    Return what it raised, or None."""
    errors: list[BaseException] = []

    def run() -> None:
        try:
            work()
        except BaseException as error:  # noqa: BLE001 - returned to the test
            errors.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout=60)
    assert not thread.is_alive(), "the nested call hangs"
    return errors[0] if errors else None


class Nesting(sq.Step):
    """A Clip whose method named by `where` runs `nested()` (sqlearn, or a
    query on its connection) inside the run; with `swallow`, it catches what
    that raised and carries on."""

    def __init__(self, cols=None, *, where="to_learn", nested=None, swallow=False):
        super().__init__(cols)
        self.where = where
        self.nested = nested
        self.swallow = swallow

    def default_name(self):
        """Name the step "nesting"."""
        return "nesting"

    def run_nested(self, method):
        """Run `nested` when `method` is the one named."""
        if self.where != method or self.nested is None:
            return
        try:
            self.nested()
        except Exception:
            if not self.swallow:
                raise

    def to_learn(self, x):
        """Learn the column's range, running `nested` first when asked."""
        self.run_nested("to_learn")
        return {"low": sq.agg.min(x), "high": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """Clip the column, running `nested` first when asked."""
        self.run_nested("to_apply")
        return sq.fn.least(sq.fn.greatest(x, learned.low), learned.high)

    def after_learn(self, learned):
        """Run `nested` when asked."""
        self.run_nested("after_learn")


def refused_nesting(raised, method: str, position: int = 1) -> None:
    """Assert `raised` is the refusal of a nested run, naming the step, its
    position and the method."""
    assert isinstance(raised, StepError), repr(raised)
    assert str(raised) == (
        f"nesting (step {position}) ran sqlearn from its {method}(): "
        + REENTERED
        + REENTERED_WHY_FIX
    )
    assert raised.step == "nesting"
    assert raised.position == position


def nested_calls():
    """The ways a step's method may run sqlearn, or a query on its
    connection, each a function of no argument."""
    data = ages(1, 5)
    learned = Clip(["age"]).learn(ages(0, 9))
    con: duckdb.DuckDBPyConnection = engine._connection()
    return {
        "learn": lambda: Clip(["age"]).learn(data),
        "apply": lambda: learned.apply(data),
        "kind": lambda: engine._step_kind(Clip(["age"]), data),
        "read": lambda: engine.read(data),
        "query": lambda: con.sql("SELECT 1").fetchall(),
        "set_config": lambda: sq.set_config(memory="1GB"),
        "reset": engine._reset_session,
        "connection": engine._connection,
    }


@pytest.mark.parametrize("method", ["to_learn", "to_apply", "after_learn"])
@pytest.mark.parametrize(
    "call",
    ["learn", "apply", "kind", "read", "query", "set_config", "reset", "connection"],
)
def test_a_step_running_sqlearn_from_its_method_is_refused(method, call):
    """A step's `to_learn`, `to_apply` or `after_learn` that learns or applies
    another step, reads data, runs a query on sqlearn's connection, or
    changes or resets the session while sqlearn learns it is refused as the
    step's error, naming the method, never a hang; the session is left
    usable. Break: let the run lock pass its own thread again (as it did):
    the nested call runs on the connection held mid-run and learn succeeds."""
    nesting = Nesting(["age"], where=method, nested=nested_calls()[call])
    raised = bounded(lambda: nesting.learn(ages(1, 100)))
    refused_nesting(raised, method)
    assert raised is not None
    assert isinstance(raised.__cause__, (SqlearnError, duckdb.Error))
    in_another_thread(lambda: Clip(["age"]).learn(ages(2, 50)))


@pytest.mark.parametrize("call", ["learn", "read", "query"])
def test_a_nested_run_the_step_swallows_is_still_refused(call):
    """A step that catches the refusal of its nested call and carries on is
    refused all the same, never silently. Break: refuse only what the
    method raises: learn succeeds."""
    nesting = Nesting(["age"], nested=nested_calls()[call], swallow=True)
    raised = bounded(lambda: nesting.learn(ages(1, 100)))
    if call == "query":
        # ASSUMPTION: DuckDB's own refusal of a query on the connection,
        # swallowed, leaves no trace sqlearn can read: the step learns, and
        # its query never ran.
        assert raised is None
        return
    refused_nesting(raised, "to_learn")


def test_a_nested_run_names_the_steps_position_in_a_chain():
    """The refusal names the step's position in the chain. Break: name
    position 1 for every step."""
    nesting = Nesting(["age"], nested=nested_calls()["learn"])
    raised = bounded(
        lambda: engine.chain_learn([sq.scale.standard(), nesting], ages(1, 100))
    )
    refused_nesting(raised, "to_learn", position=2)


def test_a_query_on_the_users_own_connection_is_refused():
    """With `sq.set_config(connection=con)`, a step's query on `con` while
    sqlearn learns on it is refused as the step's error; a query on a cursor
    of it, a connection of its own, runs. Break: mark only sqlearn's own
    connection as running."""
    con = duckdb.connect()
    try:
        sq.set_config(connection=con)
        data = con.sql("SELECT * FROM (VALUES (1), (100)) v(age)")
        nesting = Nesting(["age"], nested=lambda: con.sql("SELECT 1").fetchall())
        refused_nesting(bounded(lambda: nesting.learn(data)), "to_learn")
        cursor = con.cursor()
        own = Nesting(["age"], nested=lambda: cursor.sql("SELECT 1").fetchall())
        assert bounded(lambda: own.learn(data)) is None
    finally:
        sq.set_config(connection=None)
        con.close()


def test_a_step_learning_nothing_running_sqlearn_at_apply_is_refused():
    """A step that learns nothing calls `to_apply` at `apply`: a nested run
    there is refused as at learn. Break: refuse nested runs only while
    learning."""
    data = ages(1, 5)

    def to_apply(x):
        Clip(["age"]).learn(data)
        return x

    plain = sq.Step(["age"], to_apply=to_apply)
    raised = bounded(lambda: plain.apply(ages(1, 2)))
    assert isinstance(raised, StepError), repr(raised)
    assert str(raised) == (
        "step (step 1) ran sqlearn from its to_apply(): "
        + REENTERED
        + REENTERED_WHY_FIX
    )


def test_another_thread_waits_for_the_run_as_before():
    """Only the same thread's nested call is refused: a learn on another
    thread while a step's method runs waits for the run and then learns.
    Break: refuse every call while any run is in progress."""
    other: list[BaseException | None] = []

    def nested():
        thread = threading.Thread(
            target=lambda: other.append(
                bounded(lambda: Clip(["age"]).learn(ages(1, 2)))
            )
        )
        thread.start()
        return thread

    started: list[threading.Thread] = []
    nesting = Nesting(
        ["age"], where="after_learn", nested=lambda: started.append(nested())
    )
    assert bounded(lambda: nesting.learn(ages(1, 100))) is None
    started[0].join(timeout=60)
    assert other == [None]


class Peeking(Clip):
    """A Clip whose attribute reads, once `armed`, run `nested` first: user
    code that runs while sqlearn reads the step at `apply`, outside its
    methods."""

    armed = False
    swallow = False
    trigger = "_sqlearn_learned"

    def __getattribute__(self, name):
        """Run `nested` when armed and `trigger` is read, then read it."""
        if name == object.__getattribute__(self, "trigger") and object.__getattribute__(
            self, "armed"
        ):
            try:
                engine.read(ages(1, 2))
            except SqlearnError:
                if not object.__getattribute__(self, "swallow"):
                    raise
        return object.__getattribute__(self, name)


@pytest.mark.parametrize("swallow", [False, True])
def test_an_attribute_read_running_sqlearn_at_apply_is_refused(swallow):
    """A step whose `__getattribute__` runs sqlearn while `apply` reads what
    it learned is refused with the rule, whether the read let the refusal
    through or caught it, never read as "not learned" nor ignored.
    Break: drop the check after the attribute read: "step has not learned
    yet" (let through) or a silent apply (caught)."""
    peeking = Peeking(["age"])
    peeking.learn(ages(1, 5))
    peeking.armed = True
    peeking.swallow = swallow
    raised = bounded(lambda: engine.chain_apply([sq.Step(), peeking], ages(1, 2)))
    assert isinstance(raised, StepError), repr(raised)
    assert str(raised) == (
        "clip (step 2) ran sqlearn while sqlearn read it: "
        + REENTERED
        + REENTERED_WHY_FIX
    )
    assert (raised.step, raised.position) == ("clip", 2)


def test_an_attribute_read_running_sqlearn_in_step_kind_is_named():
    """The inspection's hook reads the step too: a nested run there names the
    step at position 1. Break: keep the unnamed form."""
    peeking = Peeking(["age"])
    peeking.trigger = "to_learn"
    peeking.armed = True
    raised = bounded(lambda: engine._step_kind(peeking, ages(1, 2)))
    assert isinstance(raised, StepError), repr(raised)
    assert str(raised) == (
        "clip (step 1) ran sqlearn while sqlearn read it: "
        + REENTERED
        + REENTERED_WHY_FIX
    )


class Setting(Clip):
    """A Clip whose `__setattr__`, once `armed`, reads data through sqlearn
    and swallows the refusal: user code that runs while `learn` keeps what
    the step learned on it."""

    armed = False

    def __setattr__(self, name, value):
        """Run sqlearn when armed, swallowing its refusal, then set."""
        if name == "_sqlearn_learned" and self.armed:
            with contextlib.suppress(SqlearnError):
                engine.read(ages(1, 2))
        object.__setattr__(self, name, value)


def test_a_setattr_running_sqlearn_while_learn_keeps_values_is_refused():
    """Learn keeps what each step learned on it last: a step's `__setattr__`
    running sqlearn then is refused even when it swallowed the refusal.
    Break: check for refusals before the values are kept: learn succeeds."""
    setting = Setting(["age"])
    setting.armed = True
    raised = bounded(lambda: setting.learn(ages(1, 5)))
    assert isinstance(raised, SqlearnError), repr(raised)
    assert str(raised) == (
        "sqlearn was called from a step while sqlearn ran it: "
        + REENTERED
        + REENTERED_WHY_FIX
    )


class Keeping(Clip):
    """A Clip whose `__setattr__`, once `armed`, runs `on_keep` when learn
    keeps what it learned on it."""

    armed = False

    def __init__(self, cols=None, *, on_keep=None):
        super().__init__(cols)
        self.on_keep = on_keep

    def __setattr__(self, name, value):
        """Run `on_keep` when armed and learn keeps its values, then set."""
        if name == "_sqlearn_learned" and self.armed and self.on_keep is not None:
            self.on_keep()
        object.__setattr__(self, name, value)


def swallowed_read() -> None:
    """Read data through sqlearn, swallowing its refusal."""
    with contextlib.suppress(SqlearnError):
        engine.read(ages(1, 2))


def interrupt() -> None:
    """Raise the user's interrupt."""
    raise KeyboardInterrupt


@pytest.mark.parametrize(
    ("on_keep", "expected"),
    [(swallowed_read, SqlearnError), (interrupt, KeyboardInterrupt)],
)
def test_a_failed_learn_changes_no_step(on_keep, expected):
    """A learn of three steps whose third, while learn keeps its values,
    runs sqlearn (refused) or raises the user's interrupt leaves every step
    as it was: one learned before keeps its old values, one never learned
    has none, and the error reaches the caller as raised. Break: keep each
    step's values as learned, with no putting back: steps 1 and 2 hold the
    new values."""
    learned_before = Clip(["age"]).learn(ages(0, 9))
    never = Clip(["age"])
    third = Keeping(["age"], on_keep=on_keep)
    third.armed = True
    raised = bounded(
        lambda: engine.chain_learn([learned_before, never, third], ages(1, 5))
    )
    assert isinstance(raised, expected), repr(raised)
    assert learned_before.learned.high == {"age": 9}
    assert learned_before.learned.low == {"age": 0}
    with pytest.raises(StepError, match="has not learned yet"):
        never.apply(ages(1, 2))
    with pytest.raises(StepError, match="has not learned yet"):
        third.apply(ages(1, 2))


def test_a_refusal_before_any_value_is_kept_changes_no_step():
    """A learn refused before it keeps any value (a step's method running
    sqlearn) leaves a step learned before with its old values. A guard: it
    held before. Break: keep values before the run's refusal."""
    learned_before = Clip(["age"]).learn(ages(0, 9))
    nesting = Nesting(["age"], nested=nested_calls()["read"])
    raised = bounded(lambda: engine.chain_learn([learned_before, nesting], ages(1, 5)))
    refused_nesting(raised, "to_learn", position=2)
    assert learned_before.learned.high == {"age": 9}


def test_after_learn_failing_changes_no_step():
    """`after_learn` runs before learn keeps any value: its failure leaves a
    step learned before with its old values. A guard: it held before.
    Break: keep values before calling after_learn."""
    learned_before = Clip(["age"]).learn(ages(0, 9))
    flaky = Flaky(["age"])
    flaky.failing = "after_learn"
    raised = bounded(lambda: engine.chain_learn([learned_before, flaky], ages(1, 5)))
    assert isinstance(raised, StepError), repr(raised)
    assert learned_before.learned.high == {"age": 9}
