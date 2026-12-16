"""Tests of reading inputs and keying them for the store."""

import gc
import os
import subprocess
import sys
import warnings
import weakref

import duckdb
import pandas as pd
import pytest

import sqlearn as sq
from sqlearn import _config
from sqlearn import _inputs as inputs
from sqlearn._inputs import read
from sqlearn._store import STORE
from sqlearn.errors import SqlearnError, SqlearnWarning


def _write(path, text, mtime_ns=None):
    path.write_text(text)
    if mtime_ns is not None:
        os.utime(path, ns=(mtime_ns, mtime_ns))


def test_a_relation_is_read_through_a_view_released_with_the_source():
    """A relation becomes a temporary view, dropped at the call after the source."""
    rel = _config.connection().sql("SELECT 1 AS a")
    source = read(rel)
    views = [v for v in _views() if v.startswith("_sqlearn_relation_")]
    assert len(views) == 1
    assert source.relation.sql_query() == f'SELECT * FROM "{views[0]}"'
    del source
    gc.collect()
    _next_call()
    assert not any(v.startswith("_sqlearn_relation_") for v in _views())


@pytest.mark.parametrize("kind", ["table", "frame", "relation", "file"])
def test_swapped_columns_are_learned_again():
    """A frame with the names swapped is learned, not found in the store."""
    df = pd.DataFrame({"a": [1.0, 2.0, 4.0], "b": [50.0, 60.0, 70.0]})
    swapped = pd.DataFrame({"b": [1.0, 2.0, 4.0], "a": [50.0, 60.0, 70.0]})
    pipe = sq.Pipeline([("s", sq.scale.standard())]).learn(df)
    pipe.learn(swapped)
    assert pipe["s"].center_ == {"a": 60.0, "b": pytest.approx(7 / 3)}
    renamed = df.rename(columns={"a": "z"})
    assert pipe.learn(renamed)["s"].center_ == {"z": pytest.approx(7 / 3), "b": 60.0}


def _views():
    rows = _config.connection().sql("SELECT view_name FROM duckdb_views()")
    return [r[0] for r in rows.fetchall()]


def _next_call():
    """Make a public call that registers nothing: it releases what is pending."""
    con = _config.connection()
    con.execute("CREATE OR REPLACE TABLE _next AS SELECT 1.0 AS x")
    sq.Pipeline([("s", sq.scale.standard())]).learn("_next")


class _Model:
    """A model that predicts 0 for every row."""

    def fit(self, x, y):
        """Learn nothing."""
        return self

    def predict(self, x):
        """Predict 0."""
        return [0] * len(x)


def test_a_finaliser_never_calls_the_connection(monkeypatch):
    """With the collector firing all the time, nothing is raised, and nothing
    stays registered or alive after the next call."""
    raised = []
    monkeypatch.setattr(sys, "unraisablehook", raised.append)
    refs = []
    threshold = gc.get_threshold()
    gc.set_threshold(1, 1, 1)
    try:
        for _ in range(3):
            df = pd.DataFrame({"city": ["a", "b"], "x": [1.0, 2.0], "city_a": [0, 1]})
            refs.append(weakref.ref(df))
            pipe = sq.Pipeline(
                [("oh", sq.encode.onehot(["city"])), ("model", _Model())]
            )
            try:
                pipe.train(df, target="city_a")
            except (
                sq.errors.StepError
            ) as exc:  # its traceback holds the source in a cycle
                assert "city_a" in str(exc)  # noqa: PT017
            del df
            big = pd.DataFrame({"x": range(200_000), "y": [0, 1] * 100_000})
            big["c"] = big["y"].astype(str)  # scanning text calls into Python
            steps = [
                ("s", sq.scale.standard()),
                ("o", sq.encode.ordinal()),
                ("model", _Model()),
            ]
            pipe = sq.Pipeline(steps)
            pipe.train(big, target="y").predict(big).fetchall()
            sq.Pipeline([("s", sq.scale.standard())]).learn(big).apply(big).fetchall()
            del big, pipe
    finally:
        gc.set_threshold(*threshold)
    gc.collect()
    _next_call()
    assert raised == []
    assert not any(v.startswith("_sqlearn_") for v in _views())
    assert all(r() is None for r in refs)


def test_a_frame_is_not_copied_in_the_normal_case(monkeypatch):
    """A normal frame is registered itself, not a copy of it."""
    registered = []
    real = _config.connection()

    class Spy:
        def register(self, name, obj):
            registered.append(obj)
            return real.register(name, obj)

        def __getattr__(self, attr):
            return getattr(real, attr)

    monkeypatch.setattr(inputs, "connection", Spy)
    df = pd.DataFrame({"a": [1, 2]})
    source = read(df)
    assert len(registered) == 1
    assert registered[0] is df
    assert source.relation.fetchall() == [(1,), (2,)]


def _stable(data):
    """Return the stable key of an input that has one."""
    stable = read(data).stable_key()
    assert stable is not None
    return stable


def test_a_frame_stable_key_is_its_content_in_any_process():
    """A frame's stable key is its content, the same in any process."""
    frame_code = "pd.DataFrame({'x': [1.0, 2.0], 's': ['a', 'b']})"
    frame = pd.DataFrame({"x": [1.0, 2.0], "s": ["a", "b"]})
    code = (
        "import pandas as pd\nfrom sqlearn._inputs import read\n"
        f"print(repr(read({frame_code}).stable_key()))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == repr(read(frame).stable_key())
    assert _stable(frame)[0] == "frame"


def test_an_input_names_where_it_comes_from(tmp_path, monkeypatch):
    """A file, a glob or a table of a database file names its origin."""
    _write(tmp_path / "d1.csv", "a\n1\n", 1_000_000_000)
    _write(tmp_path / "d2.csv", "a\n2\n", 1_000_000_000)
    monkeypatch.chdir(tmp_path)
    real = os.path.realpath(tmp_path)
    assert read("d1.csv").origin == ("file", real, "d1.csv")
    assert read(str(tmp_path / "d*.csv")).origin == ("file", real, "d*.csv")
    con = duckdb.connect(str(tmp_path / "db.duckdb"))
    con.execute("CREATE TABLE t AS SELECT 1 AS a")
    sq.set_config(connection=con)
    assert read("t").origin == (
        "table", os.path.realpath(tmp_path / "db.duckdb"), "main.t",
    )  # fmt: skip
    assert read(pd.DataFrame({"a": [1]})).origin is None
    assert read(con.sql("SELECT 1 AS a")).origin is None
