"""The standard scaler, ``sq.scale.standard`` (spec §4.6 of
docs/specs/archived/native-engine-g3-steps.md): a built-in step, in C++, learned and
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


def column_x(result: object) -> list[float]:
    """Return column x of what `apply` handed back with out="numpy"."""
    assert isinstance(result, dict)
    column = result["x"]
    assert isinstance(column, np.ndarray)
    return [float(v) for v in column]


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
        "column  center  scale\na       2.0     1.0\nb       5.0     1.0"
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
        "sq.scale.standard()\ncolumn  center  scale\na       2.0     1.0"
    )


def test_infinite_is_hidden_from_learned_and_infinity_still_refused():
    """The check for infinity is learned with the rest, refuses a column
    holding it, and is never shown: not in the table, not by name, not by
    column (Tomas's ruling, 2026-12-17).
    Break: infinite kept in what is learned: learned.infinite is {'x': 0.0}."""
    scaler = sq.scale.standard().learn({"x": np.array([1.0, 3.0])})
    assert not hasattr(scaler.learned, "infinite")
    assert not hasattr(scaler.learned["x"], "infinite")
    assert "infinite" not in repr(scaler)
    with pytest.raises(StepError, match="it contains infinity"):
        sq.scale.standard().learn({"x": np.array([1.0, math.inf])})


def test_center_median_and_spread_iqr():
    """center= and spread= take an aggregate or its name: the median and the
    interquartile range learned as numpy computes them, then applied.
    Break: the settings ignored: the centre is the mean, 5.1."""
    values = np.array([3.0, 1.0, 10.0, 4.0, 7.5])
    data = {"x": values}
    scaler = sq.scale.standard(center=sq.agg.median, spread="iqr").learn(data)
    median = float(np.median(values))
    iqr = float(np.quantile(values, 0.75) - np.quantile(values, 0.25))
    assert (median, iqr) == (4.0, 4.5)
    assert scaler.learned.center == {"x": median}
    assert scaler.learned.scale == {"x": iqr}
    got = sq.scale.standard(center="median", spread=sq.agg.iqr).learn(data)
    assert column_x(got.apply(data, out="numpy")) == ((values - 4.0) / 4.5).tolist()


def test_center_none_divides_only():
    """center=None subtracts nothing: the column is only divided, and no
    centre is learned.
    Break: None taken as the default: (x - 4) / 2 gives -1 and 1."""
    data = {"x": np.array([2.0, 6.0])}
    scaler = sq.scale.standard(center=None).learn(data)
    assert repr(scaler.learned) == "column  scale\nx       2.0"
    assert not hasattr(scaler.learned, "center")
    assert column_x(scaler.apply(data, out="numpy")) == [1.0, 3.0]
    centred = sq.scale.standard(spread=None).learn(data)
    assert column_x(centred.apply(data, out="numpy")) == [-2.0, 2.0]


def test_feature_range_stretches_onto_a_b():
    """feature_range=(a, b) stretches the scaled values: * (b - a) + a.
    Break: the range ignored: -1 and 1."""
    data = {"x": np.array([1.0, 3.0])}
    scaler = sq.scale.standard(feature_range=(2, 6)).learn(data)
    assert column_x(scaler.apply(data, out="numpy")) == [-2.0, 6.0]
    assert repr(sq.scale.standard(feature_range=[2, 6])) == (
        "sq.scale.standard(feature_range=(2, 6))"
    )


def test_a_value_equal_to_the_default_is_stored_as_default():
    """A centre, spread or range equal to the method's own is stored as
    "default", so the step prints and compares as the plain one; a name is
    stored as its aggregate.
    Break: kept as given: it prints center=sq.agg.mean."""
    plain = sq.scale.standard(center=sq.agg.mean, spread="std", feature_range=None)
    assert (plain.center, plain.spread, plain.feature_range) == ("default",) * 3
    assert repr(plain) == "sq.scale.standard()"
    named = sq.scale.standard(center="median", spread=None)
    assert named.center == sq.agg.median
    assert repr(named) == "sq.scale.standard(center=sq.agg.median, spread=None)"


def test_a_users_own_aggregate_is_a_centre():
    """An aggregate of the user's own is a centre too, built by its build.
    Break: refused as no centre."""
    double_mean = sq.agg.Aggregate(
        "double_mean", build=lambda x: 2 * duckdb.FunctionExpression("avg", x)
    )
    data = {"x": np.array([1.0, 3.0])}
    scaler = sq.scale.standard(center=double_mean, spread=None).learn(data)
    assert scaler.learned.center == {"x": 4.0}
    assert column_x(scaler.apply(data, out="numpy")) == [-3.0, -1.0]


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        (
            {"center": "middle"},
            "sq.scale got center='middle', which is not a center. Why: a center is "
            "an aggregate learned from the column (such as sq.agg.median), its "
            "name ('median'), or None. Fix: give one of those; sq.agg.distinct is "
            "a list, not a number.",
        ),
        (
            {"spread": sq.agg.distinct},
            "sq.scale got spread=sq.agg.distinct, which is not a spread. Why: a "
            "spread is an aggregate learned from the column (such as "
            "sq.agg.median), its name ('median'), or None. Fix: give one of "
            "those; sq.agg.distinct is a list, not a number.",
        ),
        (
            {"center": 0},
            "sq.scale got center=0, which is not a center. Why: a center is an "
            "aggregate learned from the column (such as sq.agg.median), its name "
            "('median'), or None. Fix: give one of those; sq.agg.distinct is a "
            "list, not a number.",
        ),
        (
            {"feature_range": (1, 0)},
            "sq.scale got feature_range=(1, 0), which is not a range. Why: the "
            "scaled values are stretched onto (a, b), and a must be below b. Fix: "
            "give two numbers, such as feature_range=(0, 1).",
        ),
        (
            {"feature_range": (0, math.inf)},
            "sq.scale got feature_range=(0, inf), which is not a range. Why: the "
            "scaled values are stretched onto (a, b), and a must be below b. Fix: "
            "give two numbers, such as feature_range=(0, 1).",
        ),
        (
            {"feature_range": (True, 2)},
            "sq.scale got feature_range=(True, 2), which is not a range. Why: the "
            "scaled values are stretched onto (a, b), and a must be below b. Fix: "
            "give two numbers, such as feature_range=(0, 1).",
        ),
    ],
)
def test_a_setting_that_is_no_aggregate_is_refused(settings, message):
    """A centre or spread that is no aggregate, its name or None, and a range
    that is no pair of finite numbers, low first, are refused when the step
    is made, with the old messages.
    Break: no check: the step is made, and learn fails later."""
    with pytest.raises(sq.errors.SqlearnError) as error:
        sq.scale.standard(**settings)
    assert str(error.value) == message


def test_a_setting_changed_to_one_refused_still_prints():
    """A centre changed after the step was made to one refused still prints,
    as the plain call with its settings. Break: repr builds the step and
    raises the refusal."""
    scaler = sq.scale.standard()
    scaler.center = object()
    assert repr(scaler).startswith("sq.scale.standard(center=<object object at ")


def test_a_setting_changed_to_one_refused_is_refused_at_learn():
    """A centre changed after the step was made is checked again by learn,
    with the message given when made. Break: not checked again: learn fails
    later, or learns."""
    scaler = sq.scale.standard()
    scaler.center = 0
    with pytest.raises(sq.errors.SqlearnError) as error:
        scaler.learn(rows("SELECT 1.0 AS x"))
    assert str(error.value) == (
        "sq.scale got center=0, which is not a center. Why: a center is an "
        "aggregate learned from the column (such as sq.agg.median), its name "
        "('median'), or None. Fix: give one of those; sq.agg.distinct is a "
        "list, not a number."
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
    with pytest.raises(StepError, match=r"standard \(step 1\) has not learned yet"):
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


def test_a_scaler_applied_to_text_it_cannot_convert_names_the_step() -> None:
    """A scaler learned on numbers, then applied to a text column of the same
    name holding no number, fails on the data's values: the user's data, a
    StepError naming the step, never sqlearn's InternalError."""
    step = sq.scale.standard().learn({"x": np.array([1.0, 2.0, 3.0])})
    with pytest.raises(StepError) as raised:
        step.apply({"x": np.array(["abc0", "abc1", "abc2"])}, out="numpy")
    assert str(raised.value).startswith(
        "standard (step 1) fails while running. Why: DuckDB says: Conversion Error: "
    )
    assert str(raised.value).endswith(
        "Fix: check that the data suits the step: give it columns whose values it can "
        "compute with, of the types it learned from when it applies."
    )
