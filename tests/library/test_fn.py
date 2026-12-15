"""The column functions, `sq.fn`, through the engine's binding."""

import duckdb
import pytest

import sqlearn as sq

A = duckdb.ColumnExpression("a")


@pytest.mark.parametrize(
    ("build", "expected"),
    [
        (lambda: sq.fn.ln(A), 'ln("a")'),
        (lambda: sq.fn.log10(A), 'log10("a")'),
        (lambda: sq.fn.exp(A), 'exp("a")'),
        (lambda: sq.fn.sqrt(A), 'sqrt("a")'),
        (lambda: sq.fn.abs(A), 'abs("a")'),
        (lambda: sq.fn.least(A, 10), 'least("a", 10)'),
        (lambda: sq.fn.greatest(A, 0), 'greatest("a", 0)'),
        (lambda: sq.fn.lower(A), 'lower("a")'),
        (lambda: sq.fn.upper(A), 'upper("a")'),
        (lambda: sq.fn.coalesce(A, 0), 'COALESCE("a", 0)'),
    ],
)
def test_functions_build_the_expression(build, expected):
    """Each function builds its DuckDB call; plain values become constants."""
    assert str(build()) == expected


def test_a_plain_value_is_a_constant_never_a_column():
    """A str is a string constant, as the old `sq.fn` made it: not a column."""
    assert str(sq.fn.upper("a")) == "upper('a')"
    assert str(sq.fn.greatest("a", 0)) == "greatest('a', 0)"
    assert str(sq.fn.ln(2.5)) == "ln(2.5::DOUBLE)"
    assert str(sq.fn.coalesce(None, 1)) == "COALESCE(NULL, 1)"


def test_a_value_duckdb_has_no_constant_for_is_refused_as_before():
    """The user's mistake is DuckDB's own TypeError, as the old code raised."""
    with pytest.raises(TypeError, match="ConstantExpression takes a value"):
        sq.fn.ln(object())
    with pytest.raises(TypeError, match="ConstantExpression takes a value"):
        sq.fn.coalesce(A, object())


def test_coalesce_of_nothing_is_refused_as_before():
    """`coalesce()` gives DuckDB's own refusal, as the old operator did."""
    with pytest.raises(duckdb.InvalidInputException, match="at least one argument"):
        sq.fn.coalesce()


@pytest.mark.parametrize("name", ["least", "greatest"])
def test_the_variadic_functions_take_none_one_or_many(name):
    """`least()` and `greatest(x)` print as the old ones did."""
    f = getattr(sq.fn, name)
    assert str(f()) == f"{name}()"
    assert str(f(A)) == f'{name}("a")'
    many = f(*[duckdb.ColumnExpression(f"c{i}") for i in range(3)])
    assert str(many) == f'{name}("c0", "c1", "c2")'


def test_a_long_argument_list_is_one_call():
    """Many arguments are one call, not a nest: no depth limit is reached."""
    columns = [duckdb.ColumnExpression(f"c{i}") for i in range(3000)]
    for name in ("coalesce", "greatest", "least"):
        text = str(getattr(sq.fn, name)(*columns))
        assert text.count('"c2999"') == 1


def test_a_hostile_column_name_reaches_duckdb_exactly():
    """The name is quoted and kept, whatever its characters."""
    con = duckdb.connect()
    rel = con.sql("""SELECT 4.0 AS "a""b", 'x' AS "select" """)
    out = rel.select(
        sq.fn.sqrt(duckdb.ColumnExpression('a"b')),
        sq.fn.upper(duckdb.ColumnExpression("select")),
    ).fetchall()
    assert out == [(2.0, "X")]


def test_functions_compute():
    """The expressions give the values DuckDB computes."""
    con = duckdb.connect()
    rel = con.sql("SELECT * FROM (VALUES (4.0, 'Ab'), (NULL, 'cD')) t(a, s)")
    s = duckdb.ColumnExpression("s")
    out = rel.select(
        sq.fn.sqrt(A), sq.fn.least(A, 3), sq.fn.coalesce(A, 7), sq.fn.upper(s)
    ).fetchall()
    assert out == [(2.0, 3.0, 4.0, "AB"), (None, 3.0, 7.0, "CD")]


def test_const_and_is_missing_are_here():
    """`const` and `is_missing` live in the group."""
    assert str(sq.fn.const(3)) == "3"
    rel = duckdb.connect().sql("SELECT * FROM (VALUES (1.0), (NULL)) t(a)")
    assert rel.select(sq.fn.is_missing(A)).fetchall() == [(False,), (True,)]


def test_const_refuses_what_duckdb_has_no_constant_for():
    """`const` gives DuckDB's own TypeError, as the old one did."""
    with pytest.raises(TypeError, match="ConstantExpression takes a value"):
        sq.fn.const(object())


def test_is_missing_of_a_non_expression_is_refused_as_before():
    """The old code called `x.isnull()`: a str has none, an AttributeError."""
    with pytest.raises(AttributeError, match="isnull"):
        sq.fn.is_missing("a")  # ty: ignore[invalid-argument-type]


def test_a_lone_surrogate_in_a_value_is_a_user_error():
    """A str DuckDB's constant cannot hold is the user's mistake, not a crash."""
    with pytest.raises(sq.errors.SqlearnError, match="lone surrogate"):
        sq.fn.upper("\ud800")


def test_an_argument_alias_is_dropped_as_before():
    """DuckDB's own call drops an argument's alias, and so does the engine's."""
    assert str(sq.fn.ln(A.alias("x"))) == 'ln("a")'
