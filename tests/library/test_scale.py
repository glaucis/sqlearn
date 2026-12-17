"""The standard scaler, ``sq.scale.standard`` (spec §4.6 of
docs/specs/native-engine-g3-steps.md): a built-in step, in C++, learned and
applied through the same `learn`, `apply` and `.learned` as a user's step.
"""

import math

import _duckdb
import duckdb
import numpy as np
import pytest

import sqlearn as sq
from sqlearn import _native
from sqlearn._steps import Scale
from sqlearn.errors import StepError

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


@pytest.fixture(autouse=True)
def _fresh_session():
    """Each test starts and leaves the session at its defaults."""
    engine._reset_session()
    yield
    engine._reset_session()


def rows(sql: str) -> duckdb.DuckDBPyRelation:
    """Return a relation of a query, on the session's connection."""
    con: duckdb.DuckDBPyConnection = engine._connection()
    relation = con.sql(sql)
    assert relation is not None
    return relation


def relation(result: object) -> duckdb.DuckDBPyRelation:
    """Return what `apply` handed back with no `out=`: the lazy relation."""
    assert isinstance(result, duckdb.DuckDBPyRelation)
    return result


def test_scaling_matches_the_learned_values():
    """Each numeric column becomes (x - center) / scale, center the mean and
    scale the population standard deviation; text passes through.
    Break: the scale learned as the sample standard deviation: 1.29..."""
    data = {"x": np.array([1.0, 2.0, 3.0, 4.0]), "city": np.array(["a", "b", "c", "d"])}
    scaler = sq.scale.standard().learn(data)
    assert scaler.learned.center == {"x": 2.5}
    assert scaler.learned.scale == {"x": math.sqrt(1.25)}
    out = relation(scaler.apply(data))
    assert out.columns == ["x", "city"]
    expected = [(v - 2.5) / math.sqrt(1.25) for v in (1.0, 2.0, 3.0, 4.0)]
    assert out.fetchall() == [(e, c) for e, c in zip(expected, "abcd", strict=True)]


def test_nan_and_null_are_left_out_and_null_stays_null():
    """NaN and NULL are left out of what is learned; NULL stays NULL and NaN
    NaN when applied; -0.0 is a value, 0.
    Break: NaN counted as a value: the mean is NaN."""
    data = rows(
        "SELECT * FROM (VALUES (1.0::DOUBLE), ('nan'::DOUBLE), (NULL), "
        "(-0.0::DOUBLE), (3.0::DOUBLE)) v(x)"
    )
    scaler = sq.scale.standard("x").learn(data)
    center = 4.0 / 3.0
    scale = math.sqrt(((1 - center) ** 2 + center**2 + (3 - center) ** 2) / 3)
    assert scaler.learned["x"].center == pytest.approx(center, rel=1e-15)
    assert scaler.learned["x"].scale == pytest.approx(scale, rel=1e-15)
    got = [v for (v,) in relation(scaler.apply(data)).fetchall()]
    assert got[0] == pytest.approx((1.0 - center) / scale, rel=1e-15)
    assert math.isnan(got[1])
    assert got[2] is None
    assert got[3] == pytest.approx(-center / scale, rel=1e-15)
    assert got[4] == pytest.approx((3.0 - center) / scale, rel=1e-15)


def test_an_all_missing_column_is_refused_at_learn():
    """A column with no value present is refused by learn, naming it.
    Break: no refusal: learn keeps NULLs, and apply gives NULL everywhere."""
    data = rows("SELECT * FROM (VALUES (NULL::DOUBLE, 1), ('nan'::DOUBLE, 2)) v(x, y)")
    with pytest.raises(StepError) as error:
        sq.scale.standard().learn(data)
    assert str(error.value) == (
        "cannot learn from column 'x': every value is missing. Why: there is "
        "nothing to learn from. Fix: drop the column, or exclude it with cols=."
    )
    assert (error.value.step, error.value.position) == ("standard", 1)


def test_infinity_is_refused_at_learn():
    """A column holding infinity is refused by learn, naming it (ADR 0030).
    Break: no refusal: the mean is infinity and apply gives NaN."""
    data = {"x": np.array([1.0, -math.inf])}
    with pytest.raises(StepError) as error:
        sq.scale.standard().learn(data)
    assert str(error.value) == (
        "cannot learn from column 'x': it contains infinity. Why: infinity makes "
        "what is learned meaningless. Fix: replace the infinite values with NULL "
        "before this step."
    )


def test_a_text_column_chosen_is_refused():
    """A text column chosen by name is refused, naming its type.
    Break: it is scaled: DuckDB refuses the cast instead."""
    data = rows("SELECT * FROM (VALUES ('oslo', 1), ('rome', 2)) v(city, n)")
    with pytest.raises(StepError) as error:
        sq.scale.standard("city").learn(data)
    assert str(error.value) == (
        "cannot scale column 'city', which is VARCHAR. Why: scaling subtracts and "
        "divides, which takes numbers. Fix: choose numeric columns with cols=, or "
        "encode the column as numbers before this step."
    )
    assert (error.value.step, error.value.position) == ("standard", 1)


def test_learned_is_a_table_of_center_and_scale():
    """`.learned` prints a table, one row a column; a constant column's scale
    is 1, as scikit-learn's.
    Break: the constant column divided by its spread, 0: the scale is 0.0."""
    data = {"a": np.array([1, 3]), "b": np.array([5.0, 5.0])}
    scaler = sq.scale.standard().learn(data)
    assert repr(scaler.learned) == (
        "column  center  scale  infinite\n"
        "a       2.0     1.0    0.0\n"
        "b       5.0     1.0    0.0"
    )
    assert scaler.learned["b"].scale == 1.0
    assert relation(scaler.apply(data)).fetchall() == [(-1.0, 0.0), (1.0, 0.0)]


def test_the_scaler_prints_as_the_call_that_builds_it():
    """A scaler prints as its shortest call, and its table once learned.
    Break: it prints as the class, Scale(cols='age')."""
    assert repr(sq.scale.standard()) == "sq.scale.standard()"
    assert repr(sq.scale.standard("age")) == "sq.scale.standard(cols='age')"
    assert repr(sq.scale.standard("a", "b", keep=True, suffix="z")) == (
        "sq.scale.standard(cols=['a', 'b'], keep=True, suffix='z')"
    )
    assert repr(sq.scale) == "sq.scale"
    assert sq.scale.standard().default_name() == "standard"
    learned = sq.scale.standard().learn({"a": np.array([1.0, 3.0])})
    assert repr(learned) == (
        "sq.scale.standard()\n"
        "column  center  scale  infinite\n"
        "a       2.0     1.0    0.0"
    )


def test_keep_adds_the_scaled_column_beside_the_column():
    """keep keeps each column and adds the scaled one, labelled by the step's
    name or the suffix.
    Break: keep ignored: the column is replaced."""
    data = {"a": np.array([1.0, 3.0])}
    kept = relation(sq.scale.standard(keep=True).learn(data).apply(data))
    assert kept.columns == ["a", "a_standard"]
    assert kept.fetchall() == [(1.0, -1.0), (3.0, 1.0)]
    suffixed = relation(
        sq.scale.standard(keep=True, suffix="z").learn(data).apply(data)
    )
    assert suffixed.columns == ["a", "a_z"]


def test_an_empty_suffix_is_refused():
    """An empty suffix names nothing: refused with a message about suffix.
    Break: "" read as no suffix's label: "gives the column twice"."""
    data = {"a": np.array([1.0, 3.0])}
    with pytest.raises(StepError) as raised:
        sq.scale.standard(keep=True, suffix="").learn(data)
    assert str(raised.value).startswith("standard has suffix='', an empty name.")


def test_names_and_cols_together_are_refused():
    """Columns given both by name and by cols= are refused, as every group's.
    Break: cols= silently wins."""
    with pytest.raises(sq.errors.SqlearnError, match="cols="):
        sq.scale.standard("a", cols=["b"])


def test_apply_before_learn_is_refused():
    """The scaler learns, so apply before learn is refused.
    Break: apply runs with nothing written in."""
    with pytest.raises(StepError, match=r"standard has not learned yet"):
        sq.scale.standard().apply({"a": np.array([1.0])})


def test_the_scaler_is_a_step():
    """A built-in step is an `sq.Step`, with the same learn, apply and learned.
    Break: a class of its own: isinstance fails."""
    assert isinstance(sq.scale.standard(), sq.Step)


def test_a_subclass_of_a_built_in_step_is_refused_when_made():
    """A class extending sqlearn's own step is refused when it is made: its
    methods would never run, the engine's step running instead (ADR 0046).
    Break: no refusal: MyScale's to_apply is silently ignored."""
    assert type(sq.scale.standard()) is Scale
    with pytest.raises(StepError) as error:

        class MyScale(Scale):
            def to_apply(self, x, learned):
                return x

    assert str(error.value) == (
        "MyScale subclasses Scale, a step of sqlearn's own. Why: a step of "
        "sqlearn's own learns and applies in sqlearn's engine, so no method a "
        "subclass defines would be called. Fix: subclass sq.Step, with to_learn "
        "and to_apply of your own."
    )
    assert (error.value.step, error.value.position) == ("MyScale", 0)


@pytest.mark.parametrize("method", ["to_apply", "after_learn"])
def test_a_built_in_step_refuses_its_python_methods(method):
    """to_apply and after_learn of sqlearn's own step are refused: the step
    applies and checks in the engine, so a Python answer would be wrong.
    Break: to_apply returns the column unchanged, as sq.Step's does."""
    scaler = sq.scale.standard()
    args = (duckdb.ColumnExpression("x"), None) if method == "to_apply" else (None,)
    with pytest.raises(StepError) as error:
        getattr(scaler, method)(*args)
    assert str(error.value) == (
        f"standard.{method} cannot be called: standard is a step of sqlearn's "
        "own. Why: a step of sqlearn's own learns and applies in sqlearn's "
        "engine, not through Python methods. Fix: use learn(data), apply(data) "
        "and .learned; for a step of your own, subclass sq.Step."
    )
    assert (error.value.step, error.value.position) == ("standard", 0)
