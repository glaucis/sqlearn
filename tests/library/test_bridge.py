"""The bridge between the engine's expression trees and DuckDB's Python ones."""

import datetime
import uuid
from decimal import Decimal

import _duckdb
import duckdb
import numpy
import pytest

from sqlearn import _native
from sqlearn.errors import InternalError

C = duckdb.ColumnExpression
F = duckdb.FunctionExpression
K = duckdb.ConstantExpression

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


def test_round_trip_keeps_the_old_text():
    """A call of a column crosses to C++ and back with its text unchanged."""
    assert str(engine._round_trip(F("ln", C("a")))) == 'ln("a")'


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        2**70,
        0.9,
        float("nan"),
        float("inf"),
        "it's",
        b"\x00",
        Decimal("1.50"),
        datetime.date(2026, 12, 14),
        numpy.float32(0.5),
        [],
        [[1, 2], [3]],
    ],
    ids=repr,
)
def test_constants_keep_their_text(value):
    """A constant of each Python type crosses to C++ and back with its text."""
    expression = K(value)
    assert str(engine._round_trip(expression)) == str(expression)


@pytest.mark.parametrize(
    "value",
    [
        -0.5,
        -0.0,
        float("-inf"),
        numpy.float32(-0.5),
        -(2**70),
        Decimal("-1.5"),
        "",
        "a\nb",
        bytearray(b"\x01"),
        datetime.datetime(2026, 12, 14, 1, 2, 3),
        datetime.time(1, 2, 3),
        datetime.timedelta(days=1, seconds=2),
        uuid.UUID(int=1),
        numpy.int64(-3),
        {"a": 1, "b c": [1.5]},
        [None, 1],
    ],
    ids=repr,
)
def test_more_constants_keep_their_text(value):
    """Negative numbers, structs and the other Python types keep their text too."""
    expression = K(value)
    assert str(engine._round_trip(expression)) == str(expression)


@pytest.mark.parametrize(
    "name",
    ['my "col"', "a b", "select", "x.y", "ä", "A", "a", "日本"],
)
def test_a_column_keeps_its_exact_name(name):
    """A column's name, however hostile, crosses with its exact text."""
    assert str(engine._round_trip(C(name))) == str(C(name))


@pytest.mark.parametrize(
    "expression",
    [
        C("a").cast("DOUBLE"),
        K(1).cast("DOUBLE"),
        duckdb.CaseExpression(C("a") > 1, K(1)).otherwise(K(2)),
        duckdb.CaseExpression(C("a") > 1, K(1)).when(C("a") < 0, K(3)),
        ((C("a") + 1) * 2 - C("b") / 3) == 3,
        (C("a") // 2) % 3,
        -C("a"),
        (C("a") != 1) & (C("b") <= 2) | (C("c") >= 3),
        ~(C("a") < 1),
        duckdb.CoalesceOperator(C("a"), K(0)),
        F("__sqlearn_quantile", C("a"), K(0.5), K("linear")),
        F("least", C("a"), C("b"), K(1)),
    ],
    ids=str,
)
def test_each_node_kind_keeps_its_text(expression):
    """Casts, CASE, the operators and calls cross with their text unchanged."""
    assert str(engine._round_trip(expression)) == str(expression)


def test_a_node_kind_the_bridge_does_not_carry_is_refused():
    """A kind of node with no Python constructor here is an engine error."""
    with pytest.raises(InternalError, match="does not carry"):
        engine._round_trip(duckdb.SQLExpression("a BETWEEN 1 AND 2"))
