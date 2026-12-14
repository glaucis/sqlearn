"""The expression helpers and the markers, through the engine's private hooks."""

import _duckdb
import duckdb
import pytest

from sqlearn import _native

C = duckdb.ColumnExpression

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


def test_is_missing_prints_the_old_text():
    """`is_missing` of a column is NULL or NaN of it as DOUBLE, as the old text."""
    assert (
        str(engine._is_missing(C("a")))
        == '(("a" IS NULL) OR isnan(CAST("a" AS DOUBLE)))'
    )


def test_is_missing_catches_null_and_nan():
    """`is_missing` is true for NULL and for NaN, false otherwise."""
    con = duckdb.connect()
    rel = con.sql("SELECT * FROM (VALUES (1.0), (NULL), ('NaN'::DOUBLE)) t(a)")
    out = rel.select(engine._is_missing(C("a"))).fetchall()
    assert out == [(False,), (True,), (True,)]


def test_target_stats_prints_the_old_text():
    """The grouped marker prints its three arguments, quoted."""
    x, y, f = (C(c) for c in "xyf")
    assert str(engine._target_stats(x, y, f)) == '__sqlearn_target_stats("x", "y", "f")'


def test_marker_names_are_the_old_ones():
    """The markers' names are the compositor's, unchanged."""
    assert engine._QUANTILE == "__sqlearn_quantile"
    assert engine._MODE == "__sqlearn_mode"
    assert engine._STD == "__sqlearn_std"
    assert engine._VAR == "__sqlearn_var"
    assert engine._TARGET_STATS == "__sqlearn_target_stats"


def test_quote_doubles_inner_quotes():
    """`quote` makes any name a safe identifier."""
    assert engine._quote('a"b') == '"a""b"'
    assert engine._quote("a") == '"a"'
    assert engine._quote("order") == '"order"'
    assert engine._quote("é x.y") == '"é x.y"'


def test_constant_keeps_the_text_of_its_constructor():
    """A plain Python value becomes the constant `duckdb.ConstantExpression` makes."""
    assert str(engine._constant(3)) == "3"
    assert str(engine._constant(float("nan"))) == "'NaN'::DOUBLE"
    assert str(engine._constant("it's")) == "'it''s'"
    assert str(engine._constant(None)) == "NULL"


def test_helpers_refuse_what_is_not_an_expression():
    """A string is not an expression: the engine refuses it, never reads it as SQL."""
    with pytest.raises(Exception, match=r"not a duckdb\.Expression"):
        engine._is_missing("a")
