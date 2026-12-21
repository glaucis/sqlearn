"""Predicting in batches (#82, G4): a trained model of another library given a
query's rows a batch at a time, its answers back in DuckDB as a lazy relation in
the rows' order, by the private seams `_predict` and `_predict_into` (spec §4.4
and §4.7 of docs/specs/native-engine-g4-hand-overs.md)."""

import array
import datetime
import decimal
import gc
import importlib.util
import subprocess
import sys
import textwrap
import threading
import weakref

import duckdb
import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LinearRegression, LogisticRegression

import sqlearn as sq
from sqlearn._native import WrongShapeError
from sqlearn.errors import InternalError, SqlearnError
from tests.library._contract import (
    engine,
    fresh_session,  # noqa: F401 - autouse fixture
)

# Polars and Arrow need pyarrow, which has no Windows arm64 wheel: only there
# are their cases left out, rather than skipped.
ARROW = not (sys.platform == "win32" and importlib.util.find_spec("pyarrow") is None)

BATCH = 65_536  # the rows of a batch (spec §4.4), unless `rows=` says fewer


class Answering:
    """A model whose methods answer with what `answer` gives for the features;
    the calls it had are kept."""

    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def fit(self, x, y):
        """Nothing: it is trained."""
        return self

    def predict(self, x):
        """Answer, keeping what was asked."""
        self.calls.append(x)
        return self.answer(x)

    predict_proba = predict


def predict(sql, answer, columns=("a",), row="row", *, feed="numpy", **options):
    """Predict a query of the session's connection with a model answering
    `answer`."""
    relation = engine._connection().sql(sql)
    model = sq.Model(Answering(answer), feed=feed)
    return engine._predict(relation, list(columns), row, model, **options)


def tables(con=None):
    """Return the tables of sqlearn's private database, seen by another
    connection of the session's instance, or by one made before."""
    return (
        (con or engine._connection().cursor())
        .execute(
            "SELECT table_name FROM duckdb_tables() "
            "WHERE database_name = '__sqlearn_feed'"
        )
        .fetchall()
    )


def answers(relation):
    """Return a relation's one column."""
    assert len(relation.columns) == 1
    return [value for (value,) in relation.fetchall()]


ROWS = "SELECT i AS row, i::DOUBLE AS a FROM range({}) r(i)"


def test_predictions_come_back_as_a_lazy_relation_in_the_rows_order():
    """Ten rows numbered backwards: one column, `prediction`, each answer at its
    row's place, on the session's connection."""
    out = predict(
        "SELECT 100 - i AS row, i AS a FROM range(10) r(i)", lambda x: x[:, 0] * 2
    )
    assert isinstance(out, duckdb.DuckDBPyRelation)
    assert out.columns == ["prediction"]
    assert out.types == ["DOUBLE"]
    assert answers(out) == [2.0 * i for i in reversed(range(10))]
    assert answers(out) == [2.0 * i for i in reversed(range(10))]  # read again


def test_the_batches_hold_65536_rows():
    """Every batch but the last has the spec's rows, each a matrix of its own."""
    model = Answering(lambda x: x[:, 0])
    relation = engine._connection().sql(ROWS.format(2 * BATCH + 5) + " ORDER BY i")
    out = engine._predict(relation, ["a"], "row", sq.Model(model))
    assert [x.shape for x in model.calls] == [(BATCH, 1), (BATCH, 1), (5, 1)]
    assert (
        np.asarray(out.fetchnumpy()["prediction"]) == np.arange(2 * BATCH + 5)
    ).all()


@pytest.mark.parametrize(
    "kind",
    ["numbers", "typed", "objects", "text"],
)
def test_predictions_line_up_with_shuffled_row_numbers(kind):
    """300,000 rows written and read out of order, under settings that let
    DuckDB reorder what it holds: every answer is its own row's, by the caller's
    number and in the relation's order, whatever array holds the answers."""
    con = engine._connection()
    count = 300_000
    con.execute(
        f"CREATE TABLE t AS SELECT i AS row, 3 * i AS a FROM range({count}) r(i) "
        "ORDER BY hash(i)"
    )
    con.execute("SET preserve_insertion_order = false")
    con.execute("SET default_order = 'DESC'")
    con.execute("SET threads = 8")
    answer = {
        "numbers": lambda x: x[:, 0],
        "typed": lambda x: x[:, 0].astype("datetime64[s]"),
        "objects": lambda x: x[:, 0].astype(int).astype(object),
        "text": lambda x: x[:, 0].astype(int).astype(str),
    }[kind]
    made = engine._predict_into(
        con.sql("SELECT row, a FROM t"), ["a"], "row", sq.Model(Answering(answer))
    )
    expected = {
        "typed": "make_timestamp(3000000 * {})",
        "text": "(3 * {})::VARCHAR",
    }.get(kind, "3 * {}")
    wrong = (
        f"SELECT count(*) FILTER (prediction IS DISTINCT FROM {expected}), count(*) "
        "FROM {}"
    )
    assert con.sql(wrong.format("__sqlearn_row", made.table)).fetchall() == [(0, count)]
    out = made.relation()  # noqa: F841 - DuckDB reads it by its name
    place = "(SELECT prediction, row_number() OVER () - 1 AS i FROM out)"
    con.execute("SET threads = 1")  # so the window numbers the rows as they come
    assert con.sql(wrong.format("i", place)).fetchall() == [(0, count)]


@pytest.fixture(scope="module")
def trained():
    """scikit-learn's own models, trained on arrays and frames made without
    sqlearn, and the frame they are asked about."""
    rng = np.random.default_rng(0)
    rows = 3000
    frame = pd.DataFrame(
        {
            "a": np.where(rng.random(rows) < 0.1, np.nan, rng.normal(size=rows)),
            "b": rng.integers(-5, 5, rows),
            "c": rng.choice(["x", "y", "z"], rows),
        }
    )
    y = np.nan_to_num(frame["a"]) * 2 + frame["b"] + (frame["c"] == "x") * 3
    numbers = frame[["a", "b"]].fillna(0.0).to_numpy(dtype=float)
    held = frame.assign(c=pd.Categorical(frame["c"], categories=["x", "y", "z"]))
    boosted = HistGradientBoostingRegressor(
        max_iter=10, categorical_features="from_dtype"
    ).fit(held, y)
    return (
        frame,
        numbers,
        held,
        {
            "linear": LinearRegression().fit(numbers, y),
            "logistic": LogisticRegression().fit(numbers, y > 0),
            "boosted": boosted,
        },
    )


@pytest.mark.parametrize(
    ("name", "method"),
    [
        ("linear", "predict"),
        ("logistic", "predict"),
        ("logistic", "predict_proba"),
        ("boosted", "predict"),
    ],
)
def test_batches_of_any_size_predict_as_one(trained, name, method):
    """Whatever the batches' size, the predictions are those scikit-learn gives,
    each at its row, bit for bit: the boosted trees' for the rows at once, a
    batch lacking some of the categories coding the others as in training; the
    linear models' for each batch's rows, as their own product of a matrix
    rounds a row by the rows beside it (BLAS), and for the rows at once within
    that rounding."""
    frame, numbers, held, models = trained
    model = models[name]
    ask = getattr(model, method)

    @settings(max_examples=12, deadline=None, database=None)
    @given(size=st.integers(1, 3500), rows=st.integers(1, 3000), seed=st.integers(0, 9))
    def predicts_as_one(size, rows, seed):
        order = np.random.default_rng(seed).permutation(rows)
        shuffled = frame.iloc[order].assign(row=order, place=np.arange(rows))
        if name == "boosted":
            columns, feed, select = ["a", "b", "c"], "pandas", "*"
        else:
            columns, feed, select = ["a", "b"], "numpy", "coalesce(a, 0) AS a, b, row"
        con = engine._connection()
        con.register("shuffled", shuffled)
        out = engine._predict(
            con.sql(f"SELECT {select} FROM shuffled ORDER BY place"),
            columns,
            "row",
            sq.Model(model, feed=feed),
            method,
            {"c": ["x", "y", "z"]},
            rows=size,
        )
        got = out.fetchnumpy()
        if method == "predict":
            assert list(got) == ["prediction"]
            made = np.asarray(got["prediction"])
        else:
            assert list(got) == ["__sqlearn_proba_0", "__sqlearn_proba_1"]
            made = np.column_stack([np.asarray(v) for v in got.values()])
        if name == "boosted":
            alone = ask(held.iloc[:rows])
        else:
            whole = ask(numbers[:rows])
            alone = np.empty_like(whole)
            for first in range(0, rows, size):
                batch = order[first : first + size]
                alone[batch] = ask(numbers[batch])
            if whole.dtype == float:
                np.testing.assert_allclose(made, whole, rtol=1e-12, atol=1e-12)
        assert made.dtype == alone.dtype
        assert made.tobytes() == alone.tobytes()

    predicts_as_one()


DAY = datetime.date(2026, 12, 21)
MOMENT = datetime.datetime(2026, 12, 21, 10, 11, 12)


class Fancy(np.ndarray):
    """An array of a subclass's."""


@pytest.mark.parametrize(
    ("returned", "kind", "values"),
    [
        (np.array([0.5, -0.0, np.inf], "float32"), "FLOAT", [0.5, -0.0, np.inf]),
        (np.array([1, -2, 127], "int8"), "TINYINT", [1, -2, 127]),
        (np.array([1, 2, 255], "uint8"), "UTINYINT", [1, 2, 255]),
        (np.array([1, 2, 2**15], "uint16"), "USMALLINT", [1, 2, 2**15]),
        (np.array([1, -2, 2**31 - 1], "int32"), "INTEGER", [1, -2, 2**31 - 1]),
        (np.array([1, -(2**63), 3], "int64"), "BIGINT", [1, -(2**63), 3]),
        (np.array([1, 2, 2**64 - 1], "uint64"), "UBIGINT", [1, 2, 2**64 - 1]),
        (np.array([True, False, True]), "BOOLEAN", [True, False, True]),
        (np.array([0.5, 1, 2], "float16"), "FLOAT", [0.5, 1.0, 2.0]),
        (np.array(["b", "a", "é"]), "VARCHAR", ["b", "a", "é"]),
        (np.array(["b", None, "a"], object), "VARCHAR", ["b", None, "a"]),
        (np.array([1, 2, 3], object), "INTEGER", [1, 2, 3]),
        (np.array([DAY] * 3, "datetime64[D]"), "DATE", [DAY] * 3),
        (np.array([MOMENT] * 3, "datetime64[us]"), "TIMESTAMP", [MOMENT] * 3),
        (np.array([DAY] * 3, object), "DATE", [DAY] * 3),
        (np.array(["2026-12"] * 3, "datetime64[M]"), "DATE", [DAY.replace(day=1)] * 3),
        (
            np.array([MOMENT] * 3, "datetime64[h]"),
            "TIMESTAMP_S",
            [MOMENT.replace(minute=0, second=0)] * 3,
        ),
        (
            np.array([1, 2, 3], "timedelta64[D]"),
            "INTERVAL",
            [datetime.timedelta(days=n) for n in (1, 2, 3)],
        ),
        ([1, 2, 3], "BIGINT", [1, 2, 3]),
        ((0.5, 1, 2), "DOUBLE", [0.5, 1.0, 2.0]),
        (["b", "a", None], "VARCHAR", ["b", "a", None]),
        (["b", "a", float("nan")], "VARCHAR", ["b", "a", None]),
        (array.array("h", [1, -2, 3]), "SMALLINT", [1, -2, 3]),
        (memoryview(b"\1\2\3"), "UTINYINT", [1, 2, 3]),
        (pd.Series([1.5, None, 2.0], index=[7, 7, 9]), "DOUBLE", [1.5, None, 2.0]),
        (pd.Series(["b", None, "a"]), "VARCHAR", ["b", None, "a"]),
        (pd.Series(["b", "a", "b"], dtype="category"), "VARCHAR", ["b", "a", "b"]),
        (np.array([1, 2, 3]).view(Fancy), "BIGINT", [1, 2, 3]),
        # Memory that is not one value after another, or of another machine's.
        (np.arange(9.0)[::3], "DOUBLE", [0.0, 3.0, 6.0]),
        (np.arange(3)[::-1], "BIGINT", [2, 1, 0]),
        (np.arange(9.0).reshape(3, 3)[:, 1], "DOUBLE", [1.0, 4.0, 7.0]),
        (np.array([0, 1, 2], ">f8"), "DOUBLE", [0.0, 1.0, 2.0]),
        (np.arange(9).astype(object)[::-4], "INTEGER", [8, 4, 0]),
        (np.array([DAY] * 6, "datetime64[D]")[::-2], "DATE", [DAY] * 3),
        (np.array([MOMENT] * 3, ">M8[us]"), "TIMESTAMP", [MOMENT] * 3),
        (
            np.array([(1, 0.5), (2, 1.5), (3, 2.5)], [("k", "i4"), ("v", "f8")])["v"],
            "DOUBLE",
            [0.5, 1.5, 2.5],
        ),
        (
            np.array([(1, MOMENT)] * 3, [("k", "i4"), ("v", "M8[us]")])["v"],
            "TIMESTAMP",
            [MOMENT] * 3,
        ),
        (np.broadcast_to(np.array(7), 3), "BIGINT", [7, 7, 7]),  # read-only
    ],
    ids=str,
)
def test_what_a_model_may_return(returned, kind, values):
    """One value a row, of any type DuckDB has, wherever its memory lies: kept
    as it is, a number bit for bit."""
    out = predict(ROWS.format(3), lambda x: returned)
    assert out.types == [kind]
    got = answers(out)
    assert got == values
    assert [str(v) for v in got] == [str(v) for v in values]  # -0.0


def test_polars_and_arrow_answers_may_be_returned():
    """A Polars Series or DataFrame, a pyarrow Array, whatever the form the
    model is given."""
    if not ARROW:
        return
    import polars as pl
    import pyarrow as pa

    for returned, values in [
        (pl.Series([1.5, None, 2.0]), [1.5, None, 2.0]),
        (pl.Series(["b", None, "a"]), ["b", None, "a"]),
        (pl.Series([DAY, None, DAY]), [DAY, None, DAY]),
        (pa.array([1, 2, 3]), [1, 2, 3]),
    ]:
        assert answers(predict(ROWS.format(3), lambda x, r=returned: r)) == values
    frame = pl.DataFrame({"no": [0.25, 0.5, 1.0], "yes": [0.75, 0.5, 0.0]})
    out = predict(ROWS.format(3), lambda x: frame, method="predict_proba")
    assert out.fetchall() == frame.rows()


@pytest.mark.parametrize(
    "make",
    [
        lambda p: p,
        lambda p: p.astype("float32"),
        lambda p: np.asfortranarray(p),
        lambda p: p[::-1][::-1],
        lambda p: pd.DataFrame(p, columns=["no", "yes"]),
        lambda p: p.tolist(),
        lambda p: p.astype(object),
        lambda p: np.array([[1, 0], [0, 1], [1, 1]], bool),
    ],
    ids=["array", "float32", "by column", "views", "frame", "lists", "objects", "bool"],
)
def test_probabilities_are_a_column_a_class(make):
    """`predict_proba`'s row a row becomes one column a class, in the classes'
    order, however the array is laid out."""
    given_back = make(np.array([[0.25, 0.75], [0.5, 0.5], [1.0, 0.0]]))
    out = predict(ROWS.format(3), lambda x: given_back, method="predict_proba")
    assert out.columns == ["__sqlearn_proba_0", "__sqlearn_proba_1"]
    expected = np.asarray(given_back).tolist()
    assert [list(row) for row in out.fetchall()] == expected


def test_a_models_own_memory_is_read_before_it_is_used_again():
    """A model that answers with its input's memory, a view of it, or one buffer
    it writes to at every call: each batch's answers are its own."""
    rows = BATCH + 1000
    buffer = np.empty(BATCH)

    def reused(x):
        buffer[: len(x)] = x[:, 0]
        return buffer[: len(x)]

    def frozen(x):
        view = x[:, 0]
        view.flags.writeable = False
        return view

    for answer in (lambda x: x[:, 0], reused, frozen):
        out = predict(ROWS.format(rows), answer)
        assert (np.asarray(out.fetchnumpy()["prediction"]) == np.arange(rows)).all()
    whole = predict(ROWS.format(rows), lambda x: x, method="predict_proba")
    assert (
        np.asarray(whole.fetchnumpy()["__sqlearn_proba_0"]) == np.arange(rows)
    ).all()


@pytest.mark.parametrize(
    ("returned", "values"),
    [
        (np.array([1.0, np.nan, 3.0]), [1.0, None, 3.0]),
        (np.array([1.0, np.nan, 3.0], "float32"), [1.0, None, 3.0]),
        ([1.0, None, 3.0], [1.0, None, 3.0]),
        (np.array([1.0, float("nan"), None], object), [1.0, None, None]),
        (np.array(["2026-12-21", "NaT", "NaT"], "datetime64[D]"), [DAY, None, None]),
        (np.array([pd.Timestamp(MOMENT), pd.NaT, None], object), [MOMENT, None, None]),
        (np.array(["a", pd.NA, float("nan")], object), ["a", None, None]),
        (pd.Series([1, pd.NA, 3], dtype="Int64"), [1, None, 3]),
        (np.array([np.nan] * 3), [None] * 3),
        # A masked value is a missing one, whatever is under the mask.
        (np.ma.array([1.0, 2.0, np.nan], mask=[0, 1, 0]), [1.0, None, None]),
        (np.ma.array([1, 2, 3], "int8", mask=[0, 1, 0]), [1, None, 3]),
        (np.ma.array([1, 2, 3], ">i4", mask=[1, 0, 0])[::-1], [3, 2, None]),
        (np.ma.array([True, False, True], mask=[1, 0, 0]), [None, False, True]),
        (np.ma.array(["a", "b", "c"], mask=[0, 0, 1]), ["a", "b", None]),
        (np.ma.array(["a", 1, None], object, mask=[0, 1, 0]), ["a", None, None]),
        (np.ma.array([DAY] * 3, "M8[D]", mask=[0, 1, 0]), [DAY, None, DAY]),
        (np.ma.array([1.0, 2.0, 3.0]), [1.0, 2.0, 3.0]),
    ],
    ids=str,
)
def test_a_nan_prediction_is_missing(returned, values):
    """A NaN, a None, a NaT and pandas' NA are a missing prediction."""
    out = predict(ROWS.format(3), lambda x: returned)
    assert answers(out) == values


@pytest.mark.parametrize("kind", ["float32", "int16", bool, object])
def test_a_masked_probability_is_missing(kind):
    """A mask is each column's own, and the type is the array's."""
    masked = np.ma.array([[1, 0], [0, 1], [1, 1]], kind, mask=[[0, 1], [0, 0], [1, 0]])
    out = predict(ROWS.format(3), lambda x: masked, method="predict_proba")
    plain = predict(ROWS.format(3), lambda x: masked.data, method="predict_proba")
    assert out.types == plain.types
    assert out.fetchall() == [(1, None), (0, 1), (None, 1)]


@pytest.mark.parametrize("batch", [1, 2])
@pytest.mark.parametrize(
    ("method", "make", "shape"),
    [
        ("predict", lambda n: np.zeros(n - 1), "({less},)"),
        ("predict", lambda n: np.zeros(n + 1), "({more},)"),
        ("predict", lambda n: np.zeros((n, 1)), "({rows}, 1)"),
        ("predict", lambda n: np.zeros((n, 2), object), "({rows}, 2)"),
        ("predict", lambda n: np.zeros((n, 1, 2)), "({rows}, 1, 2)"),
        ("predict", lambda n: 7, "()"),
        ("predict", lambda n: np.float64(7), "()"),
        ("predict", lambda n: None, "()"),
        ("predict", lambda n: "a" * n, "()"),
        ("predict", lambda n: b"a" * n, "()"),
        ("predict_proba", lambda n: np.zeros(n), "({rows},)"),
        ("predict_proba", lambda n: np.zeros((n - 1, 2)), "({less}, 2)"),
        ("predict_proba", lambda n: np.zeros((n, 0)), "({rows}, 0)"),
    ],
)
def test_the_wrong_shape_is_refused(method, make, shape, batch):
    """Anything but one answer a row, in the first batch or the second, is
    refused naming both shapes, by an error of its own; no table is left."""
    calls = []

    def answer(x):
        calls.append(len(x))
        if len(calls) == batch:
            return make(len(x))
        return np.zeros((len(x), 2)) if method == "predict_proba" else np.zeros(len(x))

    with pytest.raises(WrongShapeError) as caught:
        predict(ROWS.format(BATCH + 3), answer, method=method)
    rows = calls[-1]
    shown = shape.format(less=rows - 1, more=rows + 1, rows=rows)
    each = "one row of class probabilities" if method != "predict" else "one value"
    message = str(caught.value)
    assert message.startswith(
        f"the model's {method} returned an array of shape {shown}, not {each} for "
        f"each of the {rows} rows. Why: "
    )
    assert f"Fix: use a model whose {method} returns {each} per row." in message
    assert isinstance(caught.value, SqlearnError)
    assert len(calls) == batch
    assert tables() == []


def test_a_changing_number_of_classes_is_refused():
    """Two classes, then three: refused as the wrong shape is."""
    with pytest.raises(WrongShapeError, match="2 columns for earlier rows and 3 for"):
        predict(
            ROWS.format(BATCH + 3),
            lambda x: np.zeros((len(x), 2 if len(x) == BATCH else 3)),
            method="predict_proba",
        )
    assert tables() == []


@pytest.mark.parametrize(
    "returned",
    [
        np.zeros(3, complex),
        np.zeros(3, [("a", int)]),
        np.array([b"a", b"b", b"c"]),
        np.zeros(3, "datetime64[ps]"),
    ],
    ids=["complex", "records", "bytes", "picoseconds"],
)
def test_answers_duckdb_has_no_type_for_are_refused(returned):
    """What DuckDB cannot hold is the model's to mend, never sqlearn's bug."""
    with pytest.raises(SqlearnError) as caught:
        predict(ROWS.format(3), lambda x: returned)
    assert not isinstance(caught.value, InternalError)
    message = str(caught.value)
    assert message.startswith("DuckDB could not read what Answering.predict returned.")
    assert message.endswith(
        "Fix: make the model return one kind of value, one DuckDB can hold."
    )
    assert tables() == []


@pytest.mark.parametrize("method", ["predict", "predict_proba"])
@pytest.mark.parametrize(
    "make",
    [
        lambda n: [1, [2], *[3] * (n - 2)],
        lambda n: [[1, 2], [3], *[[4, 5]] * (n - 2)],
        lambda n: [[1, [2]]] * n,
        lambda n: [np.zeros(2), 1, *[1] * (n - 2)],
    ],
    ids=["mixed", "uneven", "deeper", "arrays"],
)
def test_a_list_of_values_and_rows_is_the_wrong_shape(make, method):
    """A list that is neither a value a row nor a row a row: refused by the
    error the wrong shape has, not numpy's own."""
    with pytest.raises(WrongShapeError, match="for each of the 3 rows"):
        predict(ROWS.format(3), lambda x: make(len(x)), method=method)
    assert tables() == []


def test_objects_past_duckdbs_sample_are_kept():
    """DuckDB types a column of objects by a thousand of them: an answer the
    sample missed is still kept, never lost or refused."""

    def answer(x):
        made = np.full(len(x), 1, dtype=object)
        made[4321] = 0.5
        return made

    out = predict(ROWS.format(20_000), answer)
    assert out.types == ["DOUBLE"]
    assert answers(out)[4320:4323] == [1.0, 0.5, 1.0]


def objects(*values):
    """Return an array of the objects given, a list among them one value."""
    made = np.empty(len(values), object)
    for at, value in enumerate(values):
        made[at] = value
    return made


SHARED = [np.int64(1)]
TENTH = 13421773 / 2**27  # the float32 nearest 0.1


@pytest.mark.parametrize("method", ["predict", "predict_proba"])
@pytest.mark.parametrize(
    ("returned", "kind", "values"),
    [
        (objects(np.int64(1), None), "INTEGER", [1, None]),
        (objects(np.uint64(2**64 - 1), None), "UBIGINT", [2**64 - 1, None]),
        (objects(np.float32("nan"), np.float32(0.1)), "DOUBLE", [None, TENTH]),
        (objects(np.float16("nan"), np.float16(1.5)), "DOUBLE", [None, 1.5]),
        (objects(np.int64(1), np.float32("nan")), "INTEGER", [1, None]),
        (objects(np.bool_(True), np.bool_(False)), "BOOLEAN", [True, False]),
        (
            objects(np.timedelta64(5, "s"), np.timedelta64("NaT", "ns")),
            "INTERVAL",
            [datetime.timedelta(seconds=5), None],
        ),
        # In a list, a tuple, a dict or an array, at any depth, as Python's own.
        (objects([np.int64(1), 2], None), "INTEGER[]", [[1, 2], None]),
        (objects((np.bool_(True),), None), "BOOLEAN[]", [[True], None]),
        (
            objects({"a": [np.float32(0.5)]}, None),
            "STRUCT(a DOUBLE[])",
            [{"a": [0.5]}, None],
        ),
        (objects([SHARED, SHARED], None), "INTEGER[][]", [[[1], [1]], None]),
        (objects(objects(np.int64(1), 2), None), "INTEGER[]", [[1, 2], None]),
        (
            np.ma.array(objects(np.int64(1), np.int64(2)), mask=[0, 1]),
            "INTEGER",
            [1, None],
        ),
        # Beside text, numpy makes the list an array of text.
        ([np.float32("nan"), "a"], "VARCHAR", [None, "a"]),
        ([np.int64(1), "a"], "VARCHAR", ["1", "a"]),
        # No Python value holds these: their text, but a NaN, which is missing.
        (objects(np.longdouble(1.5), np.longdouble("nan")), "VARCHAR", ["1.5", None]),
        (objects(np.timedelta64(5, "ns"), None), "VARCHAR", ["5 nanoseconds", None]),
        (
            objects(np.array([(1, 2.0)], "i4,f4")[0], None),
            "VARCHAR",
            ["(1, 2.0)", None],
        ),
    ],
    ids=str,
)
def test_a_numpy_scalar_among_objects_is_its_value(returned, kind, values, method):
    """numpy's own scalars in an array of objects are the values they hold, a
    NaN of theirs missing, never their text."""
    if method == "predict_proba":
        listed = isinstance(returned, list)
        returned = [[one] for one in returned] if listed else returned.reshape(-1, 1)
    out = predict(ROWS.format(2), lambda x: returned, method=method)
    assert out.types == [kind]
    assert answers(out) == values


def test_a_list_that_holds_itself_is_its_text():
    """DuckDB would follow it for ever; its text ends."""
    plain: list[object] = [1]
    scalars: list[object] = [np.int64(1)]
    plain.append(plain)
    scalars.append({"in": scalars})
    out = predict(ROWS.format(3), lambda x: objects(plain, scalars, None))
    assert answers(out) == [str(plain), str(scalars), None]


FEEDS = ["numpy", "pandas", *(["polars", "arrow"] if ARROW else [])]


@pytest.mark.parametrize("feed", FEEDS)
@pytest.mark.parametrize(
    "setting",
    [
        "lock_configuration = true",
        "arrow_lossless_conversion = true",
        "arrow_large_buffer_size = true",
        "arrow_output_version = '1.4'",
        "produce_arrow_string_view = true",
    ],
)
def test_predicting_under_the_users_settings(setting, feed):
    """Whatever the connection is set to, its configuration locked or Arrow's
    types others: each batch reaches the model and each answer its row."""
    con = engine._connection()
    con.execute(f"SET {setting}")
    columns = ["a"] if feed == "numpy" else ["a", "c"]

    def answer(x):
        if feed == "numpy":
            return x[:, 0].astype(int).astype(object)
        lists = {"pandas": list, "polars": list, "arrow": lambda one: one.to_pylist()}
        numbers, words = (lists[feed](x[name]) for name in columns)
        return [f"{word}{int(a)}" for a, word in zip(numbers, words, strict=True)]

    out = predict(
        "SELECT i AS row, i AS a, 'k' || i % 3 AS c FROM range(10) r(i)",
        answer,
        columns,
        feed=feed,
        rows=4,
    )
    expected = range(10) if feed == "numpy" else [f"k{i % 3}{i}" for i in range(10)]
    assert answers(out) == list(expected)


@pytest.mark.parametrize("feed", FEEDS[1:])
def test_a_feature_asked_for_twice_is_the_engines_error(feed):
    """A frame holds a name once: no caller of ours asks for one twice."""
    with pytest.raises(InternalError, match="asked for the feature 'a' twice"):
        predict(ROWS.format(3), lambda x: [0] * 3, ["a", "a"], feed=feed)
    assert tables() == []


def test_a_later_batch_widens_the_predictions():
    """Whole numbers in the first batch and fractions in the second are DOUBLE;
    text after numbers is refused naming both."""
    out = predict(
        ROWS.format(BATCH + 2),
        lambda x: x[:, 0].astype(int) if len(x) == BATCH else x[:, 0] + 0.5,
    )
    assert out.types == ["DOUBLE"]
    assert answers(out)[-3:] == [BATCH - 1.0, BATCH + 0.5, BATCH + 1.5]
    del out
    with pytest.raises(SqlearnError) as caught:
        predict(
            ROWS.format(BATCH + 2),
            lambda x: x[:, 0] if len(x) == BATCH else ["a"] * len(x),
        )
    assert "Answering.predict returned DOUBLE for earlier rows and VARCHAR" in str(
        caught.value
    )
    assert tables() == []


def test_predicting_in_an_open_transaction_is_refused():
    """Refused before the model is asked, saying to commit; the transaction goes
    on, and predicting works once it is over."""
    con = engine._connection()
    con.execute("CREATE TABLE t AS SELECT 1::BIGINT AS row, 2 AS a")
    con.execute("BEGIN")
    con.execute("INSERT INTO t VALUES (2, 3)")
    model = Answering(lambda x: x[:, 0])
    rows = con.sql("FROM t")
    with pytest.raises(SqlearnError) as caught:
        engine._predict(rows, ["a"], "row", sq.Model(model))
    message = str(caught.value)
    assert message.startswith("sqlearn cannot predict inside an open transaction. Why:")
    assert "Fix: commit the transaction first (con.commit())" in message
    assert model.calls == []
    con.execute("INSERT INTO t VALUES (3, 4)")
    con.execute("COMMIT")
    assert answers(engine._predict(rows, ["a"], "row", sq.Model(model))) == [2, 3, 4]


def test_the_table_is_dropped():
    """The table lives as long as what gives its rows, or anything derived from
    it, whatever goes first."""
    con = engine._connection()
    out = predict(ROWS.format(5), lambda x: x[:, 0])
    assert len(tables()) == 1
    del out
    assert tables() == []

    def read_by_name():
        # In a frame of its own: Python 3.12 keeps the locals DuckDB looks a
        # name up in as long as their frame.
        derived = predict(ROWS.format(5), lambda x: x[:, 0]).filter("prediction > 2")
        return derived, con.sql("SELECT count(*) FROM derived")

    derived, joined = read_by_name()
    gc.collect()
    assert len(tables()) == 1
    assert answers(derived) == [3.0, 4.0]
    del derived
    gc.collect()
    assert answers(joined) == [2]
    del joined
    assert tables() == []

    made = engine._predict_into(
        con.sql(ROWS.format(5)), ["a"], "row", sq.Model(Answering(lambda x: x[:, 0]))
    )
    assert made.outputs == ["prediction"]
    assert con.sql(f"SELECT max(prediction) FROM {made.table}").fetchall() == [(4.0,)]
    first, second = made.relation(), made.relation()
    del made, first
    assert answers(second) == [0.0, 1.0, 2.0, 3.0, 4.0]
    del second
    assert tables() == []


def test_a_view_keeps_the_table():
    """A view over the predictions keeps them once the relation is gone, and
    lets them go with it, dropped inside the user's transaction too."""
    con = engine._connection()
    out = predict(ROWS.format(5), lambda x: x[:, 0])
    out.create_view("seen")
    del out
    gc.collect()
    assert con.sql("SELECT sum(prediction) FROM seen").fetchall() == [(10.0,)]
    con.execute("BEGIN")
    con.execute("DROP VIEW seen")
    con.execute("COMMIT")
    con.execute("SELECT 1").fetchall()
    assert tables() == []


def test_a_view_in_a_file_is_refused(tmp_path):
    """The table goes with the process: DuckDB refuses to write a view over it
    into a file, where it would outlive it."""
    con = duckdb.connect(tmp_path / "d.duckdb")
    sq.set_config(connection=con)
    out = predict(ROWS.format(5), lambda x: x[:, 0])
    with pytest.raises(duckdb.InvalidInputException, match="Cannot create the view"):
        out.create_view("seen")
    assert answers(out) == [0.0, 1.0, 2.0, 3.0, 4.0]


@pytest.mark.parametrize(
    "raised",
    [ZeroDivisionError("mine"), GeneratorExit(), KeyboardInterrupt(), SystemExit(3)],
    ids=lambda error: type(error).__name__,
)
def test_a_model_failing_in_its_second_batch_leaves_no_table(raised):
    """What the model raises is what the caller gets, the very object, and the
    first batch's table is gone; the connection works."""
    met = []
    other = engine._connection().cursor()

    def answer(x):
        met.append(tables(other))
        if len(met) == 2:
            raise raised
        return x[:, 0]

    with pytest.raises(type(raised)) as caught:
        predict(ROWS.format(BATCH + 3), answer)
    assert caught.value is raised
    assert met[0] == []
    assert len(met[1]) == 1
    assert tables() == []
    assert engine._connection().sql("SELECT 7").fetchall() == [(7,)]
    assert answers(predict(ROWS.format(2), lambda x: x[:, 0])) == [0.0, 1.0]


# What a child Python runs first; a hang prints every thread's place and ends
# the child by itself.
CHILD = """
import faulthandler, signal, sys, threading, time
faulthandler.dump_traceback_later(SECONDS - 5, exit=True)
import _duckdb
import duckdb
import sqlearn as sq
from sqlearn import _native
engine = _native.load(_duckdb.__file__)
con = duckdb.connect()
sq.set_config(connection=con)

class Answering:
    def __init__(self, answer):
        self.predict = answer
    def fit(self, X, y):
        return self

def tables():
    return con.cursor().execute(
        "SELECT count(*) FROM duckdb_tables() WHERE database_name = '__sqlearn_feed'"
    ).fetchall()[0][0]

def predict(sql, answer, **options):
    return engine._predict(
        con.sql(sql), ["a"], "row", sq.Model(Answering(answer)), **options)
"""


def child(code, seconds=30):
    """Run `code` after `CHILD` in a Python of its own, bounded; return what it
    printed."""
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            f"SECONDS = {seconds}\n" + CHILD + textwrap.dedent(code),
        ],
        check=False,
        timeout=seconds,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert done.returncode == 0, (
        f"the child exited {done.returncode}:\n{done.stdout}\n{done.stderr}"
    )
    return done.stdout


@pytest.mark.parametrize("where", ["the model", "the answers"])
def test_a_ctrl_c_leaves_no_table(where):
    """A Ctrl-C while the model runs, or while DuckDB keeps its second batch of
    answers, is the user's KeyboardInterrupt; the table is gone and the
    connection works."""
    out = child(f"WHERE = {where!r}\n" + CTRL_C)
    assert out.split() == ["done"]


# "the answers": the signal comes from a thread that runs once the main one has
# left the model and let the interpreter go, which is while DuckDB keeps them.
CTRL_C = """
import numpy as np
calls = []
def answer(x):
    calls.append(len(x))
    if len(calls) == 2:
        if WHERE == "the model":
            signal.raise_signal(signal.SIGINT)
        sending.start()
    return np.array([str(i) * 50 for i in range(len(x))], dtype=object)
main = threading.main_thread()
def send():
    # While the main thread keeps the answers: DuckDB lets the interpreter go.
    end = time.monotonic() + 20
    while time.monotonic() < end:
        frame = sys._current_frames()[main.ident]
        if frame.f_code.co_name == "predict":
            signal.raise_signal(signal.SIGINT)
            return
        time.sleep(0.0005)
sending = threading.Thread(target=send, daemon=True)
try:
    predict("SELECT i AS row, i AS a FROM range(200000) r(i)", answer)
except KeyboardInterrupt:
    pass
else:
    raise AssertionError("not interrupted")
if WHERE == "the answers":
    sending.join(20)
assert len(calls) == 2, calls
assert tables() == 0
assert con.execute("SELECT 7").fetchall() == [(7,)]
print("done")
"""


def test_dropping_predictions_waits_for_nothing():
    """The predictions may be let go where the user's connection could not run
    the drop: in a transaction that read them, beside an unfinished `execute()`,
    inside another prediction's model, on another thread, and after the
    connection closed. No hang, no error, and the table is gone."""
    out = child("""
    def made():
        return predict("SELECT i AS row, i AS a FROM range(100000) r(i)",
                       lambda x: x[:, 0])
    one = made()
    con.execute("BEGIN")
    assert len(one.fetchall()) == 100000
    del one
    assert con.execute("SELECT 7").fetchall() == [(7,)]
    con.execute("COMMIT")
    assert tables() == 0

    one = made()
    con.execute("FROM range(10000000)").fetchone()
    del one
    assert tables() == 0
    assert con.fetchone() == (1,)
    con.abort()

    held = [made()]
    def answer(x):
        held.clear()
        assert tables() == 0 or len(seen) == 1
        seen.append(tables())
        return x[:, 0]
    seen = []
    assert len(predict("SELECT 1::BIGINT AS row, 2 AS a", answer).fetchall()) == 1
    assert tables() == 0

    held = [made()]
    def let_go():
        held.clear()
    thread = threading.Thread(target=let_go)
    thread.start()
    thread.join(20)
    assert not thread.is_alive()
    assert tables() == 0

    view = made()
    view.create_view("seen_by_all")
    del view
    con.execute("BEGIN")
    con.execute("DROP VIEW seen_by_all")
    con.execute("ROLLBACK")
    assert len(con.sql("FROM seen_by_all").fetchall()) == 100000
    con.execute("DROP VIEW seen_by_all")
    con.execute("SELECT 1").fetchall()
    assert tables() == 0

    last = made()
    con.close()
    del last
    print("done")
    """)
    assert out.split() == ["done"]


def test_a_reader_of_the_predictions_outlives_the_table():
    """Rows being read when the relation is let go still come, all of them and
    right: DuckDB keeps what a query reads."""
    con = engine._connection()
    out = predict(ROWS.format(300_000), lambda x: x[:, 0])
    cursor = con.cursor()
    made = engine._predict_into(
        con.sql(ROWS.format(300_000)),
        ["a"],
        "row",
        sq.Model(Answering(lambda x: x[:, 0])),
    )
    cursor.execute(f"SELECT __sqlearn_row, prediction FROM {made.table}")
    first = cursor.fetchmany(10)
    del out, made
    assert tables() == []
    predict(ROWS.format(300_000), lambda x: -x[:, 0])  # room taken by another's
    rows = first + cursor.fetchall()
    assert len(rows) == 300_000
    assert all(row == value for row, value in rows)


@pytest.mark.parametrize("fails", [False, True])
def test_nothing_of_the_models_is_kept(fails):
    """What the model was given and what it returned are let go with their
    batch, whether the answers were kept or refused."""
    seen = []

    def answer(x):
        made = np.array(["a", None] * (len(x) // 2), dtype=object)
        if fails and len(seen) == 2:
            made = np.zeros(len(x), complex)
        seen.extend([weakref.ref(x), weakref.ref(made)])
        return made

    if fails:
        with pytest.raises(SqlearnError):
            predict(ROWS.format(8), answer, rows=4)
    else:
        out = predict(ROWS.format(8), answer, rows=4)
        assert answers(out) == ["a", None] * 4
    gc.collect()
    assert [one() for one in seen] == [None] * 4


def test_no_prediction_outlives_its_last_reference():
    """Twenty predictions held, then let go: none is left, nor its table."""
    relation = engine._connection().sql(ROWS.format(2))
    model = sq.Model(Answering(lambda x: x[:, 0]))
    before = engine._live_predictions()
    held = [engine._predict_into(relation, ["a"], "row", model) for _ in range(20)]
    assert engine._live_predictions() == before + 20
    assert len(tables()) == 20
    held.clear()
    gc.collect()
    assert engine._live_predictions() == before
    assert tables() == []


def test_no_rows_asks_the_model_once():
    """A query of no rows: the model is given one empty batch, and the relation
    has its column and no rows."""
    model = Answering(lambda x: np.zeros(len(x), dtype="int32"))
    out = engine._predict(
        engine._connection().sql(ROWS.format(0)), ["a"], "row", sq.Model(model)
    )
    assert [x.shape for x in model.calls] == [(0, 1)]
    assert out.columns == ["prediction"]
    assert out.types == ["INTEGER"]
    assert out.fetchall() == []


def test_front_columns_come_first():
    """The columns asked for come before the predictions, under the names asked
    for and with the types the relation gives them, each beside its own row's,
    whatever settings let DuckDB reorder; a feature or the row column may be
    among them."""
    con = engine._connection()
    con.execute("CREATE TYPE mood AS ENUM ('sad', 'ok', 'never')")
    con.execute(
        "CREATE TABLE t AS SELECT i AS row, i * 1.5 AS a, "
        "CASE WHEN i <> 3 THEN 'v' || i END AS \"The target\", "
        "DATE '2026-12-21' + i::INTEGER AS day, "
        "(CASE WHEN i % 2 = 0 THEN 'ok' ELSE 'sad' END)::mood AS m, "
        "i::VARCHAR::JSON AS j, ('N' || i)::VARCHAR COLLATE NOCASE AS n, "
        "{'x': [i], 'y': i::DECIMAL(9, 1)} AS s "
        "FROM range(100000) r(i) ORDER BY hash(i)"
    )
    con.execute("SET preserve_insertion_order = false")
    con.execute("SET default_order = 'DESC'")
    relation = con.sql("FROM t")
    front = ["day", "The target", "m", "j", "n", "s", "a", "row"]
    out = engine._predict(
        relation,
        ["a"],
        "row",
        sq.Model(Answering(lambda x: np.column_stack([x[:, 0], -x[:, 0]]))),
        "predict_proba",
        front=front,
    )
    assert out.columns == [*front, "__sqlearn_proba_0", "__sqlearn_proba_1"]
    kinds = dict(zip(relation.columns, map(str, relation.types), strict=True))
    assert [str(t) for t in out.types[:-2]] == [kinds[name] for name in front]
    assert kinds["m"] == "ENUM('sad', 'ok', 'never')"
    assert kinds["j"] == "JSON"
    # The collation is the column's still.
    assert out.filter("n = 'n7'").project("row").fetchall() == [(7,)]
    rows = out.fetchall()
    assert len(rows) == 100_000
    day = datetime.timedelta(days=1)
    for i, row in enumerate(rows):
        assert row == (
            DAY + i * day,
            None if i == 3 else f"v{i}",
            "sad" if i % 2 else "ok",
            str(i),
            f"N{i}",
            {"x": [i], "y": decimal.Decimal(i)},
            i * 1.5,
            i,
            i * 1.5,
            -i * 1.5,
        )
    del out
    assert tables() == []


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT a, row_number() OVER () AS row FROM (SELECT a FROM t GROUP BY a)",
        "SELECT a, row_number() OVER () AS row FROM (SELECT a FROM t USING SAMPLE 50%)",
        "SELECT a, row_number() OVER () AS row FROM (FROM t ORDER BY random())",
    ],
    ids=["GROUP BY", "SAMPLE", "random"],
)
def test_the_front_is_beside_its_own_row_whatever_numbers_the_rows(sql):
    """A numbering that differs from one run of the query to the next, with
    nothing written to the data: the columns handed back are of the very rows
    predicted, since one run reads them all."""
    con = engine._connection()
    con.execute(
        "CREATE TABLE t AS SELECT (i % 400000)::DOUBLE AS a FROM range(600000) r(i)"
    )
    model = sq.Model(Answering(lambda x: x[:, 0]))
    out = engine._predict(con.sql(sql), ["a"], "row", model, front=["a"])
    wrong, rows = out.aggregate(
        "count(*) FILTER (a IS DISTINCT FROM prediction), count(*)"
    ).fetchall()[0]
    assert wrong == 0
    assert rows > 200_000


def test_the_front_is_the_data_predicted_whatever_is_written_after():
    """Rows deleted from the data after the prediction move no column handed
    back."""
    con = engine._connection()
    con.execute("CREATE TABLE t AS SELECT i AS a, 'v' || i AS y FROM range(5) r(i)")
    out = engine._predict(
        con.sql("SELECT *, row_number() OVER () AS row FROM t"),
        ["a"],
        "row",
        sq.Model(Answering(lambda x: x[:, 0])),
        front=["y"],
    )
    con.execute("DELETE FROM t WHERE a < 2")
    assert out.fetchall() == [(f"v{i}", float(i)) for i in range(5)]


@pytest.mark.parametrize("feed", ["pandas", *(["polars", "arrow"] if ARROW else [])])
def test_the_front_is_beside_its_row_in_every_form(feed):
    """A model given frames: the columns handed back are no part of what it is
    given, and are beside their rows in every batch, of no rows too."""
    seen = []

    def answer(x):
        seen.append(x.column_names if feed == "arrow" else list(x.columns))
        return np.asarray(x["a"]) * 2

    for count in (0, 7):
        out = predict(
            f"SELECT 9 - i AS row, i AS a, 'v' || i AS y FROM range({count}) r(i)",
            answer,
            feed=feed,
            rows=3,
            front=["y"],
        )
        assert out.columns == ["y", "prediction"]
        assert out.fetchall() == [(f"v{i}", 2 * i) for i in reversed(range(count))]
    assert set(map(tuple, seen)) == {("a",)}


@pytest.mark.parametrize(
    ("front", "method", "said"),
    [
        (["Prediction"], "predict", "column 'Prediction' cannot be handed back"),
        (["__SQLEARN_proba_1"], "predict_proba", "'__SQLEARN_proba_1' cannot be"),
        (["z"], "predict", "the column 'z' is not in the data"),
        (["B"], "predict", "the name 'B' fits more than one column"),
    ],
)
def test_a_front_that_cannot_be_handed_back_is_refused(front, method, said):
    """A name the predictions have, one the data lacks and one that fits two of
    its columns: refused before the model is asked."""
    model = Answering(lambda x: pytest.fail("asked"))
    relation = engine._connection().sql(
        "SELECT i AS row, i AS a, i AS Prediction, i AS __SQLEARN_proba_1, i AS b, "
        "i AS B FROM range(5) r(i)"
    )
    with pytest.raises(SqlearnError) as caught:
        engine._predict(relation, ["a"], "row", sq.Model(model), method, front=front)
    assert said in str(caught.value)
    assert not isinstance(caught.value, InternalError)
    assert tables() == []


@pytest.mark.parametrize(
    ("numbers", "said"),
    [
        ("nullif(i, 2)", "a row to predict has no number"),
        ("i % 4", r"share a number \(numbers shared: 1\)"),
        # The last row of the first batch and the first of the second.
        ("i - (i >= 65536)::BIGINT", r"share a number \(numbers shared: 1\)"),
        # Only a BIGINT tells every row from the next: 2^53 + 1 is no DOUBLE.
        ("i::DOUBLE", "BIGINT"),
        ("i::INTEGER", "BIGINT"),
    ],
)
def test_rows_not_numbered_apart_are_refused(numbers, said):
    """A row without a number, or two with one, in one batch or across two, are
    sqlearn's own bug: refused, never two answers that may change places."""
    rows = 5 if numbers == "i % 4" or "nullif" in numbers else BATCH + 6
    with pytest.raises(InternalError, match=said):
        predict(
            f"SELECT {numbers} AS row, i AS a FROM range({rows}) r(i)",
            lambda x: x[:, 0],
        )
    assert tables() == []


def test_names_of_the_users_meet_none_of_sqlearns():
    """Features and a row column named as sqlearn's own columns are read, and
    the predictions are right."""
    con = engine._connection()
    out = engine._predict(
        con.sql(
            "SELECT 3 - i AS prediction, i AS __sqlearn_row, 10 * i AS c0 "
            "FROM range(3) r(i)"
        ),
        ["__sqlearn_row", "c0"],
        "prediction",
        sq.Model(Answering(lambda x: x[:, 0] + x[:, 1])),
        front=["c0", "__sqlearn_row"],
    )
    assert out.columns == ["c0", "__sqlearn_row", "prediction"]
    assert out.fetchall() == [(20, 2, 22.0), (10, 1, 11.0), (0, 0, 0.0)]


def test_a_stream_model_is_given_numpy():
    """A model trained by the stream is given what it was trained on."""
    model = Answering(lambda x: x[:, 0])
    relation = engine._connection().sql(ROWS.format(3))
    out = engine._predict(relation, ["a"], "row", sq.Model(model, feed="stream"))
    assert answers(out) == [0.0, 1.0, 2.0]
    assert type(model.calls[0]) is np.ndarray


@pytest.mark.parametrize("feed", ["pandas", *(["polars", "arrow"] if ARROW else [])])
def test_a_model_is_given_its_form_with_the_columns_own_names(feed):
    """A frame's columns are the features', under their own names, a known
    category keeping its code."""
    model = Answering(lambda x: [1] * x.shape[0])
    engine._predict(
        engine._connection().sql("SELECT 1::BIGINT AS row, 2 AS \"A b\", 'z' AS c"),
        ["c", "A b"],
        "row",
        sq.Model(model, feed=feed),
        "predict",
        {"c": ["y", "z"]},
    )
    (x,) = model.calls
    names = x.column_names if feed == "arrow" else x.columns
    assert list(names) == ["c", "A b"]
    if feed == "pandas":
        assert x["c"].cat.categories.tolist() == ["y", "z"]
        assert x["c"].cat.codes.tolist() == [1]


def test_without_numpy_python_values_are_read():
    """With numpy blocked, a model given Polars frames answers with a list, a
    Series, a tuple of rows or an array of its own memory; a frame, which needs
    numpy, says so; the shapes are refused as with numpy."""
    if not ARROW:
        return
    child("""
    sys.modules["numpy"] = None
    try:
        import numpy
    except ImportError:
        pass
    else:
        raise AssertionError("numpy is not blocked")
    import array, datetime
    import polars as pl
    from sqlearn._native import WrongShapeError
    day = datetime.date(2026, 12, 21)
    def answered(returned, method="predict", rows=3):
        model = Answering(lambda x: returned)
        model.predict_proba = model.predict
        out = engine._predict(
            con.sql(f"SELECT i AS row, i AS a FROM range({rows}) r(i)"), ["a"], "row",
            sq.Model(model, feed="polars"), method)
        return out.fetchall()
    for returned, values in [
        ([1, 2, 3], [1, 2, 3]),
        ([0.5, float("nan"), None], [0.5, None, None]),
        ((True, False, True), [True, False, True]),
        (["b", None, "a"], ["b", None, "a"]),
        (pl.Series([1.5, None, 2.0]), [1.5, None, 2.0]),
        (pl.Series([day] * 3), [day] * 3),
        (array.array("d", [1.0, float("nan"), 3.0]), [1.0, None, 3.0]),
    ]:
        assert [v for (v,) in answered(returned)] == values, returned
    assert answered([], rows=0) == []
    lists = [[0.25, 0.75], (0.5, 0.5), [1.0, 0.0]]
    assert answered(lists, "predict_proba") == [(0.25, 0.75), (0.5, 0.5), (1.0, 0.0)]
    for returned, method, shape in [
        ([1, 2], "predict", "(2,)"),
        ([[1], [2], [3]], "predict", "(3, 1)"),
        ([1, 2, 3], "predict_proba", "(3,)"),
        ([[1, 2], [3, 4]], "predict_proba", "(2, 2)"),
    ]:
        try:
            answered(returned, method)
        except WrongShapeError as error:
            assert f"of shape {shape}, not one" in str(error), error
        else:
            raise AssertionError(returned)
    for returned in ([1, [2], 3], [[1, 2], [3], [4, 5]], [[1, [2]]] * 3):
        for method in ("predict", "predict_proba"):
            try:
                answered(returned, method)
            except WrongShapeError as error:
                assert "for each of the 3 rows" in str(error), error
            else:
                raise AssertionError(returned)
    try:
        answered(pl.DataFrame({"a": [1, 2, 3]}), "predict_proba")
    except sq.errors.SqlearnError as error:
        assert "read the DataFrame Answering.predict_proba returned" in str(error)
        assert "uv add numpy" in str(error)
    else:
        raise AssertionError("a DataFrame was read")
    assert tables() == 0
    assert sys.modules["numpy"] is None
    """)


def test_a_models_property_and_objects_are_its_own_code():
    """What the model runs outside its method, a property giving it, its
    answer's own conversion, is the model's code too: refused sqlearn, naming
    the method, and its own errors pass unchanged."""
    raised = ZeroDivisionError("mine")

    class Property(Answering):
        @property
        def predict(self):
            sq.get_config()
            if self.answer is None:
                raise raised
            sq.set_config(out="numpy")

    class Converted:
        def __init__(self, use):
            self.use = use

        def __array__(self, dtype=None, copy=None):
            self.use()
            return np.zeros(3)

    def fail():
        raise raised

    relation = engine._connection().sql(ROWS.format(3))
    model = object.__new__(sq.Model)
    vars(model).update(vars(sq.Model(Answering(None))))
    vars(model)["estimator"] = Property(1)
    with pytest.raises(SqlearnError, match=r"Property\.predict ran sqlearn"):
        engine._predict(relation, ["a"], "row", model)
    vars(model)["estimator"] = Property(None)
    with pytest.raises(ZeroDivisionError) as caught:
        engine._predict(relation, ["a"], "row", model)
    assert caught.value is raised
    with pytest.raises(SqlearnError, match=r"Answering\.predict ran sqlearn"):
        predict(ROWS.format(3), lambda x: Converted(lambda: sq.set_config(out="numpy")))
    with pytest.raises(ZeroDivisionError) as caught:
        predict(ROWS.format(3), lambda x: Converted(fail))
    assert caught.value is raised
    assert sq.get_config().out is None
    assert tables() == []


class Shown:
    """An answer of the model's own class, kept as its text."""

    def __init__(self, show):
        self.show = show

    def __str__(self):
        """Whatever the test's own function does."""
        return self.show()

    __repr__ = __str__


def test_an_answers_own_text_is_the_models_code():
    """Objects DuckDB has no type for are kept as their text: what giving it
    raises is the caller's, the very object, and sqlearn called from it is
    refused naming the method."""
    raised = ZeroDivisionError("mine")

    def fail():
        raise raised

    def objects(show):
        return lambda x: np.array(["a", Shown(show), None], object)

    out = predict(ROWS.format(3), objects(lambda: "shown"))
    assert answers(out) == ["a", "shown", None]
    del out
    with pytest.raises(ZeroDivisionError) as caught:
        predict(ROWS.format(3), objects(fail))
    assert caught.value is raised
    with pytest.raises(SqlearnError, match=r"Answering\.predict ran sqlearn"):
        predict(ROWS.format(3), objects(lambda: sq.set_config(out="numpy")))
    assert sq.get_config().out is None

    # Inside a list, at any depth, too.
    def nested(show):
        def answer(x):
            made = np.empty(3, object)
            made[:] = [[1, {"a": (Shown(show),)}]] * 3
            return made

        return answer

    out = predict(ROWS.format(3), nested(lambda: "shown"))
    assert answers(out) == ["[1, {'a': (shown,)}]"] * 3
    del out
    with pytest.raises(ZeroDivisionError) as caught:
        predict(ROWS.format(3), nested(fail))
    assert caught.value is raised
    with pytest.raises(SqlearnError, match=r"Answering\.predict ran sqlearn"):
        predict(ROWS.format(3), nested(lambda: sq.set_config(out="numpy")))
    assert sq.get_config().out is None
    assert tables() == []


def test_a_typed_answers_own_code_fails_in_words():
    """An object of a type DuckDB has whose own code raises when DuckDB reads
    it: the exception's own line is said, not a traceback's first; sqlearn
    called from it is refused naming the method."""

    def answer(use):
        class Odd(datetime.time):
            @property
            def tzinfo(self):
                return use()

        return lambda x: np.array([Odd(1)] * 3, object)

    def fail():
        raise ZeroDivisionError("mine")

    with pytest.raises(SqlearnError) as caught:
        predict(ROWS.format(3), answer(fail))
    message = str(caught.value)
    assert "Why: ZeroDivisionError: mine" in message
    assert "Traceback" not in message
    with pytest.raises(SqlearnError, match=r"Answering\.predict ran sqlearn"):
        predict(ROWS.format(3), answer(lambda: sq.set_config(out="numpy")))
    assert sq.get_config().out is None
    assert tables() == []


def test_two_predictions_at_once_do_not_meet():
    """While one model runs, another thread predicts on a connection of its own,
    both keeping their answers in the one private database: each table is its
    own, and every answer right. On the connection being read it is refused in
    true words."""
    con = engine._connection()
    con.execute(f"CREATE TABLE t AS {ROWS.format(3 * BATCH)}")
    others, refused = [], []

    def predict_too():
        relation = con.cursor().sql("FROM t")
        try:
            engine._predict(relation, ["a"], "row", sq.Model(Answering(lambda x: x)))
        except SqlearnError as error:
            refused.append(str(error))
        sq.set_config(connection=con.cursor())
        try:
            relation = engine._connection().sql("FROM t")
            model = sq.Model(Answering(lambda x: -x[:, 0]))
            others.append(engine._predict(relation, ["a"], "row", model))
        finally:
            sq.set_config(connection=con)

    def answer(x):
        thread = threading.Thread(target=predict_too)
        thread.start()
        thread.join(60)
        assert not thread.is_alive()
        return x[:, 0]

    sq.set_config(connection=con)
    out = engine._predict(con.sql("FROM t"), ["a"], "row", sq.Model(Answering(answer)))
    assert len(others) == 3
    assert len(refused) == 3
    assert all("connection is in use" in one for one in refused), refused
    expected = np.arange(3 * BATCH)
    assert (np.asarray(out.fetchnumpy()["prediction"]) == expected).all()
    for other in others:
        assert (np.asarray(other.fetchnumpy()["prediction"]) == -expected).all()


@pytest.mark.slow
def test_predicting_holds_no_more_than_batches(tmp_path):
    """Twenty million rows predicted under a budget of 256 MB: what the process
    holds at its most grows by less than the budget, where the features, the
    numbers and the answers are 480 MB; and every answer is its own row's, read
    back in order (the sort's memory is DuckDB's own, and not measured)."""
    out = child(f"TEMPORARY = {str(tmp_path)!r}\n" + LARGER_THAN_MEMORY, seconds=600)
    grown = out.split()[-2]
    assert int(grown) < 256, out


LARGER_THAN_MEMORY = """
import numpy as np

def peak():  # the most this process has held, in bytes
    if sys.platform != "win32":
        import resource
        most = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return most if sys.platform == "darwin" else most * 1024
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    *((name, ctypes.c_size_t) for name in (
                        "PeakWorkingSetSize", "WorkingSetSize", "a", "b", "c", "d",
                        "PagefileUsage", "PeakPagefileUsage"))]
    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.K32GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    assert kernel32.K32GetProcessMemoryInfo(
        kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
    return counters.PeakWorkingSetSize

ROWS = 20_000_000
sq.set_config(connection=None, memory="256MB")
con = engine._connection()
con.execute("SET temp_directory = '" + TEMPORARY.replace("'", "''") + "'")
most = [0]
def answer(x):
    most[0] = max(most[0], len(x))
    return x[:, 0] * 2 + 1
def predicted(rows):
    out = predict(f"SELECT i AS row, (i * 7 % 1000003)::DOUBLE AS a "
                  f"FROM range({rows}) r(i)", answer)
    held, ended = peak(), time.monotonic()
    con.execute(out.sql_query())
    read = 0
    while len(chunk := con.fetch_df_chunk(20)):
        i = np.arange(read, read + len(chunk))
        assert (chunk["prediction"].to_numpy() == i * 7 % 1000003 * 2 + 1).all()
        read += len(chunk)
    assert read == rows, read
    return held, ended
predicted(100_000)  # what every library takes at its first use
before, start = peak(), time.monotonic()
held, ended = predicted(ROWS)
assert most[0] == 65_536, most
print((held - before) // 1_000_000, round(ended - start, 1))
"""
