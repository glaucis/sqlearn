"""The one-hot encoder, ``sq.encode.onehot`` (spec §4.6 of
docs/specs/archived/native-engine-g3-steps.md): a built-in dynamic step, in C++,
learned and applied through the same `learn`, `apply` and `.learned` as a
user's step.
"""

import _duckdb
import duckdb
import pytest

import sqlearn as sq
from sqlearn import _native
from sqlearn._steps import OneHot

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


def applied(
    step: OneHot, learn: duckdb.DuckDBPyRelation, apply: duckdb.DuckDBPyRelation
) -> duckdb.DuckDBPyRelation:
    """Learn `step` from `learn` and apply it to `apply`: the lazy relation."""
    result = step.learn(learn).apply(apply)
    assert isinstance(result, duckdb.DuckDBPyRelation)
    return result


def cities() -> duckdb.DuckDBPyRelation:
    """A text column, unsorted, with a NULL, beside a number column."""
    return rows(
        "SELECT * FROM (VALUES ('rome', 1), ('oslo', 2), (NULL, 3), ('rome', 4), "
        "('lima', 5)) v(city, n)"
    )


def test_onehot_makes_one_column_per_category():
    """Each category becomes a 0/1 INTEGER column, in sorted order, NULL's
    last; the column is replaced, the others pass through.
    Break: no outputs: `city` stays."""
    data = cities()
    out = applied(sq.encode.onehot(), data, data)
    assert out.columns == ["city_lima", "city_oslo", "city_rome", "city_NULL", "n"]
    assert [str(t) for t in out.types[:4]] == ["INTEGER"] * 4
    assert out.fetchall() == [
        (0, 0, 1, 0, 1),
        (0, 1, 0, 0, 2),
        (0, 0, 0, 1, 3),
        (0, 0, 1, 0, 4),
        (1, 0, 0, 0, 5),
    ]


def test_unseen_values_give_zeros():
    """A value never seen at learn is 0 in every column, as scikit-learn's
    ``handle_unknown="ignore"``. Break: an `ELSE` of 1: paris all ones."""
    learn = rows("SELECT * FROM (VALUES ('oslo'), ('rome')) v(city)")
    data = rows("SELECT * FROM (VALUES ('paris'), ('rome')) v(city)")
    out = applied(sq.encode.onehot("city"), learn, data)
    assert out.columns == ["city_oslo", "city_rome"]
    assert out.fetchall() == [(0, 0), (0, 1)]


def test_null_gets_its_own_column_only_when_seen_at_learn():
    """NULL seen at learn has `<column>_NULL`; NULL first met at apply is
    zeros, and no NULL column is made. Break: `has_null` ignored: a NULL
    column always, or never."""
    seen = rows("SELECT * FROM (VALUES ('a'), (NULL)) v(c)")
    unseen = rows("SELECT * FROM (VALUES ('a'), ('b')) v(c)")
    data = rows("SELECT * FROM (VALUES (NULL), ('a')) v(c)")
    with_null = applied(sq.encode.onehot(), seen, data)
    assert with_null.columns == ["c_a", "c_NULL"]
    assert with_null.fetchall() == [(0, 1), (1, 0)]
    without = applied(sq.encode.onehot(), unseen, data)
    assert without.columns == ["c_a", "c_b"]
    assert without.fetchall() == [(0, 0), (1, 0)]


def test_names_that_clash_are_numbered():
    """Names equal but for case, and the text 'NULL' beside a real NULL, are
    numbered in sorted label order, never refused; a column the data holds
    keeps its name. Break: no numbering: DuckDB refuses the duplicate."""
    case = rows("SELECT * FROM (VALUES ('oslo'), ('Oslo')) v(city)")
    out = applied(sq.encode.onehot(), case, case)
    assert out.columns == ["city_Oslo", "city_oslo_2"]
    assert out.fetchall() == [(0, 1), (1, 0)]
    null = rows("SELECT * FROM (VALUES ('NULL'), (NULL)) v(city)")
    out = applied(sq.encode.onehot(), null, null)
    assert out.columns == ["city_NULL", "city_NULL_2"]
    assert out.fetchall() == [(1, 0), (0, 1)]
    held = rows("SELECT * FROM (VALUES ('oslo', 7)) v(city, city_oslo)")
    out = applied(sq.encode.onehot("city"), held, held)
    assert out.columns == ["city_oslo_2", "city_oslo"]
    assert out.fetchall() == [(1, 7)]


def test_a_number_column_is_named_by_its_text():
    """A number column chosen is named by each value's text, sorted by value
    (`n_2` before `n_10`); NaN is a category. Break: labels sorted as text:
    `n_10` before `n_2`."""
    ints = rows("SELECT * FROM (VALUES (10), (1), (2)) v(n)")
    assert applied(sq.encode.onehot("n"), ints, ints).columns == ["n_1", "n_2", "n_10"]
    doubles = rows("SELECT * FROM (VALUES (2.5::DOUBLE), ('nan'), (1.0)) v(x)")
    out = applied(sq.encode.onehot("x"), doubles, doubles)
    assert out.columns == ["x_1.0", "x_2.5", "x_nan"]
    assert out.fetchall() == [(0, 1, 0), (0, 0, 1), (1, 0, 0)]


def test_an_empty_category_is_named_column_underscore():
    """The text '' is a category named `<column>_`, never the column itself,
    with `keep` too, as scikit-learn names it. Break: '' read as the column
    itself: `c` and `c_onehot`."""
    data = rows("SELECT * FROM (VALUES (''), ('a')) v(c)")
    assert applied(sq.encode.onehot(), data, data).columns == ["c_", "c_a"]
    kept = applied(sq.encode.onehot(keep=True), data, data)
    assert kept.columns == ["c", "c_", "c_a"]
    assert kept.fetchall() == [("", 1, 0), ("a", 0, 1)]


def test_a_bool_column_is_named_true_and_false():
    """A bool's categories are named as Python's str() and scikit-learn
    name them. Break: DuckDB's text: `b_false`, `b_true`."""
    data = rows("SELECT * FROM (VALUES (true), (false)) v(b)")
    assert applied(sq.encode.onehot("b"), data, data).columns == ["b_False", "b_True"]


def test_text_columns_by_default():
    """With no columns given, the text ones (VARCHAR, ENUM) are encoded.
    Break: every column: `n` encoded too."""
    data = rows("SELECT * FROM (VALUES ('a', 1, 'x'::ENUM('x', 'y'))) v(city, n, e)")
    out = applied(sq.encode.onehot(), data, data)
    assert out.columns == ["city_a", "n", "e_x"]


def test_keep_keeps_the_column():
    """`keep=True` keeps the column under its own name, the 0/1 columns
    beside it. Break: keep ignored: `city` gone."""
    data = rows("SELECT * FROM (VALUES ('a'), ('b')) v(city)")
    out = applied(sq.encode.onehot(keep=True), data, data)
    assert out.columns == ["city", "city_a", "city_b"]
    assert out.fetchall() == [("a", 1, 0), ("b", 0, 1)]


def test_suffix_is_refused():
    """An encoder takes no `suffix` (ADR 0035, rule 4): not a parameter, and
    one set on the step is refused. Break: a suffix taken: no error."""
    with pytest.raises(TypeError):
        sq.encode.onehot(suffix="z")  # ty: ignore[unknown-argument]
    step = sq.encode.onehot(keep=True)
    step.suffix = "z"
    with pytest.raises(sq.errors.SqlearnError, match="suffix='z'"):
        step.learn(cities())


def test_onehot_prints_as_its_call():
    """A step prints as the shortest call that rebuilds it.
    Break: the defaults shown: `cols=None, keep=False`."""
    assert repr(sq.encode.onehot()) == "sq.encode.onehot()"
    assert repr(sq.encode.onehot("city")) == "sq.encode.onehot(cols='city')"
    assert repr(sq.encode.onehot(keep=True)) == "sq.encode.onehot(keep=True)"
    assert repr(sq.encode) == "sq.encode"
    assert sq.encode.onehot().default_name() == "onehot"


def test_learned_categories_by_column():
    """`.learned.categories` is each column's sorted list, NULL apart;
    `has_null` says whether NULL was seen. Break: the list unsorted."""
    hot = sq.encode.onehot().learn(cities())
    categories = hot.learned.categories
    assert isinstance(categories, dict)
    assert categories["city"] == ["lima", "oslo", "rome"]
    assert hot.learned["city"].has_null is True
    assert hot.learned.has_null == {"city": True}
