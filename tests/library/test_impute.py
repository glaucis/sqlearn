"""The imputer, ``sq.impute`` and its shortcuts (spec §4.6 of
docs/specs/archived/native-engine-g3-steps.md): a built-in step, in C++, learned and
applied through the same `learn`, `apply` and `.learned` as a user's step;
with the indicator, a dynamic one.
"""

import collections
import datetime
import math

import _duckdb
import duckdb
import numpy as np
import pytest

import sqlearn as sq
from sqlearn import _native
from sqlearn._steps import Impute
from sqlearn.errors import SqlearnError, StepError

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


def people() -> duckdb.DuckDBPyRelation:
    """A DOUBLE column with a NULL and a NaN, an INTEGER and a text one."""
    return rows(
        "SELECT * FROM (VALUES (1.0::DOUBLE, 1, 'oslo'), (NULL, NULL, NULL), "
        "('nan'::DOUBLE, 3, 'rome'), (4.0, 3, 'oslo'), (10.0, 4, 'lima')) "
        "v(age, n, city)"
    )


def filled(step: Impute, data: object) -> list[tuple[object, ...]]:
    """Learn `step` from `data`, apply it, and fetch every row."""
    got: list[tuple[object, ...]] = relation(step.learn(data).apply(data)).fetchall()
    return got


def test_the_median_fills_the_numeric_columns():
    """The default fills each numeric column with its median, as DOUBLE; text
    is left. Break: the mean instead: age 5.0."""
    got = filled(sq.impute(), people())
    assert [r[0] for r in got] == [1.0, 4.0, 4.0, 4.0, 10.0]
    assert [r[1] for r in got] == [1.0, 3.0, 3.0, 3.0, 4.0]
    assert [r[2] for r in got] == ["oslo", None, "rome", "oslo", "lima"]


def test_the_mean_fills_with_the_mean():
    """`.mean` fills with the mean of the present values.
    Break: NaN counted: the mean is NaN."""
    got = filled(sq.impute.mean(), people())
    assert [r[0] for r in got] == [1.0, 5.0, 5.0, 4.0, 10.0]
    assert got[1][1] == 2.75


def test_the_mode_fills_text_too():
    """`.mode` fills every column with its most frequent value.
    Break: the mode left to text columns alone: n stays NULL."""
    got = filled(sq.impute.mode(), people())
    assert got[1] == (1.0, 3, "oslo")


def test_a_number_fills_the_numeric_columns():
    """A number fills the numeric columns, as DOUBLE, an int one too.
    Break: the text column chosen too: refused at learn."""
    data = people()
    step = sq.impute.constant(0)
    assert relation(step.apply(data)).fetchall()[1] == (0.0, 0.0, None)
    assert str(relation(step.apply(data)).types[1]) == "DOUBLE"
    assert sq.impute(value=-1).default_name() == "constant"


def test_a_text_fills_the_text_columns():
    """A text fills the text columns where they are NULL.
    Break: the numbers chosen too: refused at learn."""
    assert relation(sq.impute.constant("unknown").apply(people())).fetchall()[1] == (
        None,
        None,
        "unknown",
    )
    assert (
        relation(sq.impute(value="unknown").apply(people())).fetchall()[1][2]
        == "unknown"
    )


def test_sq_fn_const_is_a_constant_even_naming_an_aggregate():
    """``sq.fn.const("median")`` is the text, not the aggregate, as is
    ``.constant("median")``. Break: read as the aggregate: refused on text."""
    data = {"city": np.array(["oslo", None], dtype=object)}
    for step in (
        sq.impute("city", value=sq.fn.const("median")),
        sq.impute.constant("median", "city"),
    ):
        assert not isinstance(step.value, sq.agg.Aggregate)
        assert repr(step) == "sq.impute.constant(sq.fn.const('median'), cols='city')"
        assert relation(step.apply(data)).fetchall() == [("oslo",), ("median",)]
    assert sq.impute(value="median").value == sq.agg.median
    assert sq.impute(value="Median").value == "Median"


def test_a_dict_gives_each_column_its_value():
    """A dict fills each of its columns with its own value; others pass.
    Break: one value for every column: city filled with the median."""
    step = sq.impute({"n": "median", "city": "unknown"})
    assert step.cols == ["n", "city"]
    assert step.value == {"n": sq.agg.median, "city": "unknown"}
    assert repr(step) == "sq.impute({'n': sq.agg.median, 'city': 'unknown'})"
    assert step.default_name() == "impute"
    got = filled(step, people())
    assert got[1] == (None, 3.0, "unknown")


def test_a_dict_and_a_value_together_are_refused():
    """A dict gives each column its value: `value=` beside it is refused.
    Break: the value ignored: no error."""
    with pytest.raises(SqlearnError) as error:
        sq.impute({"a": "median"}, value="mean")
    assert str(error.value) == (
        "sq.impute got the dict {'a': 'median'} and value='mean'. Why: the dict "
        "gives each column its value. Fix: leave value= out, or put the value in "
        "the dict."
    )


def test_the_median_is_exact_unless_approx():
    """The median of an even count is the two middle values' average, by
    sorting; ``approx=True`` is DuckDB's approximate one, printed as set.
    Break: the approximate median by default: 2.0 or 3.0, not 2.5."""
    data = {"x": np.array([1.0, 2.0, 3.0, 100.0, np.nan])}
    assert sq.impute.median().learn(data).learned.value == {"x": 2.5}
    approx = sq.impute.median(approx=True)
    assert repr(approx) == "sq.impute.median(approx=True)"
    assert approx.default_name() == "median"
    got = approx.learn(data).learned["x"].value
    assert got in (2.0, 2.5, 3.0)


def test_nan_is_missing_only_in_floating_columns():
    """NaN is missing in a FLOAT or DOUBLE column; the text 'nan' is a value.
    Break: NaN tested in every column: the text 'nan' replaced by the mode."""
    data = rows(
        "SELECT * FROM (VALUES ('nan', 'nan'::FLOAT), ('nan', 1.0), (NULL, NULL), "
        "('a', 2.0)) v(s, f)"
    )
    got = filled(sq.impute.mode(), data)
    assert [r[0] for r in got] == ["nan", "nan", "nan", "a"]
    assert [r[1] for r in got] == [1.0, 1.0, 1.0, 2.0]
    assert str(relation(sq.impute.mode().learn(data).apply(data)).types[1]) == "FLOAT"


def test_a_text_column_given_a_number_is_refused():
    """A number chosen for a text column is refused with the old message.
    Break: no check: DuckDB refuses the CASE instead."""
    with pytest.raises(StepError) as error:
        sq.impute.constant(0, "city").learn(people())
    assert str(error.value) == (
        "cannot fill column 'city', which is VARCHAR, with the numeric 0. Why: a "
        "column holds one type, and a numeric is not VARCHAR. Fix: give a constant "
        "of the column's type, or choose numeric columns with cols=."
    )
    assert (error.value.step, error.value.position) == ("constant", 1)


def test_an_aggregate_of_numbers_on_a_text_column_is_refused():
    """The median chosen for a text column is refused, naming the fix.
    Break: no check: DuckDB refuses the cast to DOUBLE instead."""
    with pytest.raises(StepError) as error:
        sq.impute.median("city").learn(people())
    assert str(error.value) == (
        "cannot impute column 'city', which is VARCHAR (text or another "
        "non-numeric type), with sq.agg.median, which takes numbers. Why: an "
        "aggregate of numbers learns from numbers alone. Fix: choose numeric "
        "columns with cols=, fill it with sq.impute.mode or a constant, or drop "
        "it before this step."
    )


def test_an_enum_column_given_a_text_not_among_its_values_is_refused():
    """A text that is no declared value of the ENUM is refused.
    Break: no check: DuckDB's cast to the ENUM fails instead."""
    data = rows("SELECT e::ENUM('a', 'b') AS e FROM (VALUES ('a'), (NULL)) v(e)")
    with pytest.raises(StepError) as error:
        sq.impute.constant("z").learn(data)
    assert str(error.value) == (
        "cannot fill column 'e', which is ENUM('a', 'b'), with 'z'. Why: an ENUM "
        "holds only its declared values, and 'z' is not one of them. Fix: pass one "
        "of the declared values, or cast the column to VARCHAR before this step."
    )


def test_mode_keeps_the_column_type():
    """The mode keeps an INTEGER INTEGER and an ENUM its ENUM; the median
    makes an INTEGER DOUBLE. Break: the mode cast to DOUBLE."""
    data = rows(
        "SELECT i, e::ENUM('a', 'b', 'c') AS e FROM (VALUES (1, 'a'), (1, 'a'), "
        "(NULL, NULL), (2, 'b')) v(i, e)"
    )
    out = relation(sq.impute.mode().learn(data).apply(data))
    assert [str(t) for t in out.types] == ["INTEGER", "ENUM('a', 'b', 'c')"]
    assert out.fetchall()[2] == (1, "a")
    out = relation(sq.impute.constant("c", "e").apply(data))
    assert str(out.types[1]) == "ENUM('a', 'b', 'c')"
    assert out.fetchall()[2] == (None, "c")
    out = relation(sq.impute.median("i").learn(data).apply(data))
    assert str(out.types[0]) == "DOUBLE"


def test_a_column_with_nothing_missing_is_unchanged():
    """A column with no missing value comes back as it was, in value.
    Break: filled everywhere: every value 2.0."""
    data = {"x": np.array([1.0, 2.0, 3.0])}
    assert filled(sq.impute.median(), data) == [(1.0,), (2.0,), (3.0,)]


def test_an_all_missing_column_is_refused_at_learn():
    """A column with no value present is refused by learn, naming it; a
    constant learns nothing and fills it. Break: no refusal: NULL stays."""
    data = rows("SELECT * FROM (VALUES (NULL::DOUBLE, 1), ('nan'::DOUBLE, 2)) v(x, y)")
    with pytest.raises(StepError) as error:
        sq.impute.median().learn(data)
    assert str(error.value) == (
        "cannot learn from column 'x': every value is missing. Why: there is "
        "nothing to learn from. Fix: drop the column, or exclude it with cols=."
    )
    assert (error.value.step, error.value.position) == ("median", 1)
    assert relation(sq.impute.constant(-1, "x").apply(data)).fetchall()[0] == (-1.0, 1)


def test_infinity_is_refused_at_learn():
    """A column holding infinity is refused by learn (ADR 0030), and the check
    is never shown in what is learned. Break: no refusal: the median is
    learned past it."""
    data = {"x": np.array([1.0, math.inf, np.nan])}
    with pytest.raises(StepError) as error:
        sq.impute.median().learn(data)
    assert str(error.value) == (
        "cannot learn from column 'x': it contains infinity. Why: infinity makes "
        "what is learned meaningless. Fix: replace the infinite values with NULL "
        "before this step."
    )


def test_learned_value_by_column():
    """`.learned` holds `value` alone, by name and by column; infinite is
    hidden. Break: infinite kept: a second column in the table."""
    learned = sq.impute.mode().learn(people()).learned
    assert learned.value == {"age": 1.0, "n": 3, "city": "oslo"}
    assert learned["city"].value == "oslo"
    assert dir(learned) == ["value"]
    numbers = sq.impute.median().learn(people())
    assert repr(numbers) == (
        "sq.impute.median()\ncolumn  value\nage     4.0\nn       3.0"
    )
    with pytest.raises(AttributeError, match="nothing named 'infinite'"):
        _ = numbers.learned.infinite


def test_imputing_then_scaling_by_hand_is_one_query():
    """Scaling what the imputer applies learns in one query, and the same
    centre as scaling the imputed rows written to a table.
    Break: the imputed rows copied first: two queries are logged."""
    con = engine._connection()
    con.execute(
        "CREATE TABLE t AS SELECT * FROM (VALUES (1.0::DOUBLE), (NULL), (2.0), "
        "(7.0), ('nan'::DOUBLE)) v(x)"
    )
    imputer = sq.impute.median().learn("t")
    imputed = imputer.apply("t")
    con.execute("CALL enable_logging('QueryLog')")
    try:
        scaler = sq.scale.standard().learn(imputed)
        logged = [
            message
            for (message,) in con.sql(
                "SELECT message FROM duckdb_logs WHERE type = 'QueryLog'"
            ).fetchall()
        ]
    finally:
        con.execute("CALL disable_logging()")
    # The learn query runs as a tree, which has no text; besides it only the
    # busy check and the input's bind ran: no copy, no second read.
    assert logged.count("") == 1, logged
    others = [m for m in logged if m and m != "SELECT 1"]
    assert all(m.startswith('SELECT * FROM "__duckdb_source_') for m in others), logged
    assert len(others) <= 1, logged
    relation(imputed).create("written")
    by_table = sq.scale.standard().learn("written")
    assert scaler.learned.center == by_table.learned.center == {"x": 2.8}


def test_the_columns_the_value_suits_by_default():
    """Numbers for an aggregate of numbers or a number, text for text, a date
    for dates, every column for the mode. Break: every column for a number:
    the text refused."""
    data = rows(
        "SELECT * FROM (VALUES (NULL::DOUBLE, NULL::VARCHAR, NULL::DATE), "
        "(1.0, 'a', DATE '2021-01-01')) v(n, s, d)"
    )
    day = datetime.date(2020, 1, 1)
    assert relation(sq.impute.constant(day).apply(data)).fetchall()[0] == (
        None,
        None,
        day,
    )
    assert relation(sq.impute.constant(0).apply(data)).fetchall()[0] == (
        0.0,
        None,
        None,
    )
    assert filled(sq.impute.mode(), data)[0] == (1.0, "a", datetime.date(2021, 1, 1))


def test_default_names_follow_the_shortcut():
    """A step is named after the shortcut its settings match, else impute.
    Break: every imputer named impute: keep's column age_impute."""
    assert sq.impute().default_name() == "median"
    assert sq.impute(value="mean").default_name() == "mean"
    assert sq.impute.mode().default_name() == "mode"
    assert sq.impute(value=0).default_name() == "constant"
    assert sq.impute(value=sq.agg.quantile(q=0.9)).default_name() == "impute"
    assert sq.impute(value=None).default_name() == "impute"


def test_the_imputer_prints_as_the_shortest_call():
    """The repr names the shortcut and only the settings that differ.
    Break: printed by keyword alone: sq.impute(value=sq.agg.mean)."""
    cases = {
        "sq.impute.median()": sq.impute(),
        "sq.impute.mean(cols=['a', 'b'])": sq.impute("a", "b", value="mean"),
        "sq.impute.constant(0, cols='s', keep=True)": sq.impute.constant(
            0, "s", keep=True
        ),
        "sq.impute(value=sq.agg.quantile(q=0.9))": sq.impute(
            value=sq.agg.quantile(q=0.9)
        ),
        "sq.impute(value=None)": sq.impute(value=None),
    }
    for text, step in cases.items():
        assert repr(step) == text
    assert repr(sq.impute) == "sq.impute"
    assert {"constant", "mean", "median", "mode"} <= set(dir(sq.impute))


def test_a_value_changed_to_one_refused_still_prints():
    """A value changed after the step was made to one refused still prints,
    as the plain call with its settings. Break: repr builds the step and
    raises the refusal."""
    imputer = sq.impute()
    imputer.value = [1]
    assert repr(imputer) == "sq.impute(value=[1])"


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (
            lambda: sq.impute(value=duckdb.ColumnExpression("a")),
            'sq.impute got value="a", an expression that is not a constant. Why: a '
            "fill value is an aggregate, its name, a constant or None. Fix: give a "
            "constant, such as sq.fn.const('unknown'), or an aggregate, such as "
            "sq.agg.median.",
        ),
        (
            lambda: sq.impute(value=[1]),
            "sq.impute got value=[1], which is not a fill value. Why: a fill value "
            "is an aggregate (sq.agg.median), its name ('median'), a constant (0, "
            "'unknown') or None. Fix: give one of those; for a value per column, "
            "give a dict as the first argument.",
        ),
        (
            lambda: sq.impute.constant(sq.agg.median),
            "sq.impute.constant got sq.agg.median, an aggregate. Why: a constant is "
            "a value given, not learned. Fix: give the aggregate as value=, such as "
            "sq.impute(value=sq.agg.median).",
        ),
        (
            lambda: Impute(cols="a", value={"a": 0, "b": 1}),
            "sq.impute got the dict {'a': 0, 'b': 1} and cols='a'. Why: a dict "
            "names the columns itself, by its keys. Fix: leave cols= out.",
        ),
    ],
)
def test_a_value_that_is_no_fill_value_is_refused(make, message):
    """What is not a fill value is refused when the step is made, with the
    old message. Break: accepted: refused at learn, or never."""
    with pytest.raises(SqlearnError) as error:
        make()
    assert str(error.value) == message


def test_a_dict_takes_cols_of_any_sequence_equal_to_its_keys():
    """`cols=` beside a dict is read as names from any sequence, as
    `column_names` reads it: equal to the keys, it is accepted.
    Break: only a list or tuple read as names: a UserList refused."""
    step = Impute(cols=collections.UserList(["a", "b"]), value={"a": 0, "b": 1})
    assert step.cols == ["a", "b"]
    with pytest.raises(SqlearnError, match=r"and cols=\['a'\]\. Why: a dict names"):
        Impute(cols=collections.UserList(["a"]), value={"a": 0, "b": 1})


def test_a_count_fills_no_column_and_is_refused():
    """``count`` gives no value of the column: refused, by default too.
    Break: count fills the column with a count."""
    with pytest.raises(
        StepError, match=r"^cannot impute column 'age', which is DOUBLE, "
    ):
        sq.impute(value="count").learn(people())


def test_keep_adds_the_filled_column_beside_the_column():
    """With `keep`, the column stays and the filled one follows, labelled by
    the shortcut. Break: the column replaced: one column."""
    data = {"a": np.array([1.0, np.nan, 3.0])}
    out = relation(sq.impute.median(keep=True).learn(data).apply(data))
    assert out.columns == ["a", "a_median"]
    assert out.fetchall()[1][1] == 2.0
    out = relation(sq.impute.mean(keep=True, suffix="f").learn(data).apply(data))
    assert out.columns == ["a", "a_f"]


def test_the_imputer_is_a_step():
    """An imputer is a step, whose Python methods are refused: it applies in
    the engine. Break: to_apply returns the column, as sq.Step's does."""
    imputer = sq.impute()
    assert isinstance(imputer, sq.Step)
    method, args = "to_apply", (duckdb.ColumnExpression("a"), None)
    with pytest.raises(StepError, match=r"^median\.to_apply cannot be called"):
        getattr(imputer, method)(*args)


def test_indicator_adds_a_missing_column_where_values_were_missing():
    """With the indicator, each filled column is followed by
    `<column>_missing`, an INTEGER 1 where the value was missing (NaN too,
    in a DOUBLE column), learned as `missing`.
    Break: the flag tests NULL alone: age_missing 0 at the NaN."""
    step = sq.impute(indicator=True).learn(people())
    assert step.learned.missing == {"age": True, "n": True}
    out = relation(step.apply(people()))
    assert out.columns == ["age", "age_missing", "n", "n_missing", "city"]
    assert str(out.types[1]) == "INTEGER"
    got = out.fetchall()
    assert [r[0] for r in got] == [1.0, 4.0, 4.0, 4.0, 10.0]
    assert [r[1] for r in got] == [0, 1, 1, 0, 0]
    assert [r[3] for r in got] == [0, 1, 0, 0, 0]


def test_no_missing_column_for_a_column_complete_at_learn():
    """A column with no missing value when learned gets no `missing` column,
    even applied to data where one is missing, as scikit-learn's.
    Break: a flag for every column: n_missing created."""
    learn = rows("SELECT * FROM (VALUES (1.0::DOUBLE, 1), (NULL, 2)) v(age, n)")
    step = sq.impute(indicator=True).learn(learn)
    assert step.learned.missing == {"age": True, "n": False}
    out = relation(step.apply(people().select("age", "n")))
    assert out.columns == ["age", "age_missing", "n"]
    assert [r[2] for r in out.fetchall()] == [1.0, 1.5, 3.0, 3.0, 4.0]


def test_indicator_alone_keeps_the_column():
    """`sq.impute.indicator` flags without filling: every column stays as
    it was, text too, beside its flag. Break: filled with the median."""
    out = relation(sq.impute.indicator().learn(people()).apply(people()))
    assert out.columns == [
        "age",
        "age_missing",
        "n",
        "n_missing",
        "city",
        "city_missing",
    ]
    got = out.fetchall()
    assert got[1] == (None, 1, None, 1, None, 1)
    assert math.isnan(got[2][0])
    assert got[2][1] == 1


def test_indicator_with_keep_copies_the_input():
    """With `keep` and a value, the column stays, its filled copy follows,
    then its flag; with `keep` alone, the column and its flag.
    Break: keep ignored: age replaced by its filled values."""
    data = people().select("age")
    out = relation(sq.impute.median(indicator=True, keep=True).learn(data).apply(data))
    assert out.columns == ["age", "age_median", "age_missing"]
    assert out.fetchall()[1] == (None, 4.0, 1)
    out = relation(sq.impute.indicator(keep=True).learn(data).apply(data))
    assert out.columns == ["age", "age_missing"]


def test_impute_suffix_with_no_value_names_its_step():
    """With `keep`, the indicator and no value, the column stays unfilled
    under its own name beside its flag: no output takes the suffix, so it is
    refused, not ignored, as a step's refusal is, naming the step and its
    position. Break: drop the refusal: `age`, `age_missing` and no `age_f`;
    or raise it as a user's mistake with no step: no `.position`."""
    data = people().select("age")
    with pytest.raises(StepError) as raised:
        sq.impute(value=None, indicator=True, keep=True, suffix="f").learn(data)
    assert str(raised.value) == (
        "impute has suffix='f' with keep=True, indicator=True and no value. Why: "
        "with no value the imputer keeps the column and adds only its missing "
        "column, so the suffix names nothing. Fix: drop suffix, or give a value "
        "to fill with."
    )
    assert raised.value.position == 1
    assert raised.value.step == "indicator"


def test_the_indicator_shortcut_prints_as_its_call():
    """`sq.impute.indicator` prints as itself, named `indicator`; a fill
    with the indicator prints `indicator=True`. Break: printed as the
    general form: sq.impute(value=None, indicator=True)."""
    cases = {
        "sq.impute.indicator(cols='age')": sq.impute.indicator("age"),
        "sq.impute.indicator()": sq.impute(value=None, indicator=True),
        "sq.impute.indicator(keep=True)": sq.impute.indicator(keep=True),
        "sq.impute.median(indicator=True)": sq.impute(indicator=True),
        "sq.impute.constant(0, indicator=True)": sq.impute.constant(0, indicator=True),
    }
    for text, step in cases.items():
        assert repr(step) == text
    assert sq.impute.indicator().default_name() == "indicator"
    assert sq.impute.indicator().value is None
    assert sq.impute.indicator().indicator is True


def test_a_dict_with_the_indicator_is_refused():
    """A dict step is one static step: the indicator beside it is refused
    when the step is made, with the old message. Break: accepted."""
    with pytest.raises(SqlearnError) as error:
        sq.impute({"a": "median"}, indicator=True)
    assert str(error.value) == (
        "sq.impute got the dict {'a': 'median'} and indicator=True. Why: a dict "
        "step is one static step, choosing a value per column, and the indicator "
        "would make it dynamic. Fix: leave indicator out of the dict step and add "
        "sq.impute.indicator(...) as its own step before it."
    )


@pytest.mark.parametrize(
    ("indicator", "shown"), [("no", "'no'"), (None, "None"), (1, "1")]
)
def test_an_indicator_that_is_not_a_bool_is_refused(indicator, shown):
    """`indicator` is True or False: any other value, even a truthy one, is
    refused naming it, for a dict too. Break: read it by its truth: 'no'
    and 1 add the indicator, None leaves it out."""
    expected = (
        f"sq.impute got indicator={shown}, which is not True or False. Why: "
        "indicator says whether to add a column marking where values were "
        "missing. Fix: give indicator=True or indicator=False."
    )
    for make in (
        lambda: sq.impute(indicator=indicator),
        lambda: sq.impute.mean("a", indicator=indicator),
        lambda: sq.impute({"a": "median"}, indicator=indicator),
    ):
        with pytest.raises(SqlearnError) as error:
            make()
        assert str(error.value) == expected


def test_an_indicator_changed_to_no_bool_is_refused_at_learn():
    """An indicator changed after the step was made is checked again by
    learn. Break: read the attribute by its truth at learn."""
    imputer = sq.impute.median("age")
    imputer.indicator = "yes"  # ty: ignore[invalid-assignment]
    with pytest.raises(SqlearnError) as error:
        imputer.learn(people())
    assert str(error.value).startswith(
        "sq.impute got indicator='yes', which is not True or False."
    )


def test_a_scaler_after_the_indicator_waits_one_run():
    """The imputer with the indicator is dynamic and writes each column it
    reads back, so a scaler after it learns in the next run, from the filled
    column. Break: the column passed on unfilled: the scaler learns from the
    raw one, NULL and NaN left out, its centre 5.0."""
    data = people().select("age")
    imputer, scaler = sq.impute(indicator=True), sq.scale.standard()
    report = engine.chain_learn([imputer, scaler], data)
    assert report["runs"] == 2
    assert imputer.learned.value == {"age": 4.0}
    # The filled age: 1, 4, 4, 4, 10; its flag 0, 1, 1, 0, 0, scaled too.
    assert scaler.learned.center == {"age": 4.6, "age_missing": 0.4}
