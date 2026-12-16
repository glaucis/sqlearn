"""The bridge between the engine's expression trees and DuckDB's Python ones."""

import datetime
import functools
import operator
import string
import sys
import time
import uuid
from decimal import Decimal

import _duckdb
import duckdb
import numpy
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

import sqlearn as sq
from sqlearn import _native
from sqlearn.errors import InternalError, SqlearnError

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


@pytest.mark.parametrize(
    "expression",
    [
        C("a").try_cast("DOUBLE"),
        F("ln", C("a").try_cast("DOUBLE")),
        C("a").isin(K(1), K(2)),
        C("a").isin(K(1)),
        F("typeof", C("a")).isin(K("DOUBLE"), K("FLOAT")),
        C("a").isnotin(K(1), K(2)),
        C("a").between(K(1), K(2)),
        ~C("a").between(K(1), C("b")),
        C("a").like(K("x%")),
        C("a").ilike(K("x%")),
        ~C("a").like(K("x%")),
        ~C("a").ilike(K("x%")),
        C("a").like(K("x!%"), escape="!"),
        C("a").ilike(K("x!%"), escape="!"),
        C("a") ** 2,
        C("a").concat(C("b")),
        C("a").concat(C("b"), K("c")),
        C("a").collate("nocase"),
        C("a").n_unique(),
        C("a").n_unique().where(C("b") > 1),
        F("sum", C("a")).where(C("b") > 1),
        F("first", C("a")).order_by(C("b")),
        F("first", C("a")).order_by(C("b").desc(), C("c").asc().nulls_last()),
        F("string_agg", C("a"), K(",")).order_by(C("b").nulls_first()).where(C("c")),
        C("a")["f"],
        C("a")[1],
        duckdb.fn("round", C("x"), precision=1),
        duckdb.fn(("main", "f"), C("x"), **{"a b": K(1)}),
        F("list_transform", C("a"), duckdb.LambdaExpression("x", C("x") + 1)),
        F("list_reduce", C("a"), duckdb.LambdaExpression(("x", "y"), C("x") * C("y"))),
    ],
    ids=str,
)
def test_every_node_python_can_build_keeps_its_text(expression):
    """TRY_CAST, IN, BETWEEN, LIKE and ILIKE (with ESCAPE, and negated),
    `**`, `||`, COLLATE, DISTINCT, FILTER, ORDER BY in a call, indexing and
    named arguments and lambdas cross by DuckDB's Python builders, their text
    unchanged."""
    assert str(engine._round_trip(expression)) == str(expression)


@pytest.mark.parametrize(
    ("sql", "text"),
    [
        ("a IS DISTINCT FROM b", "(a IS DISTINCT FROM b)"),
        ("a NOT LIKE 'x'", "(a !~~ 'x')"),
        ("a GLOB 'x'", "(a ~~~ 'x')"),
        ("a NOT ILIKE 'x'", "(a !~~* 'x')"),
        ("sum(a) OVER (PARTITION BY b)", "sum(a) OVER (PARTITION BY b)"),
        ("sum(DISTINCT a)", "sum(DISTINCT a)"),
    ],
)
def test_a_node_only_sql_can_express_crosses_as_its_sql(sql, text):
    """A node no Python builder makes crosses as `duckdb.SQLExpression` of
    DuckDB's own text for it, the same tree, as the old sq.fn passed a
    user's expression through untouched."""
    once = engine._round_trip(duckdb.SQLExpression(sql))
    assert str(once) == text
    assert str(engine._round_trip(once)) == text
    inside = engine._round_trip(F("coalesce_me", duckdb.SQLExpression(sql)))
    assert str(inside) == f"coalesce_me((\n{text}\n))"


def test_a_constant_python_cannot_hold_crosses_as_its_cast():
    """A constant whose value Python's conversion refuses (an interval past
    timedelta's range) crosses node by node, as the cast it is."""
    expression = duckdb.SQLExpression("'2000000000 days'::INTERVAL")
    assert str(engine._round_trip(expression)) == "CAST('2000000000 days' AS INTERVAL)"


@pytest.mark.parametrize("value", ["a", 1, None], ids=repr)
def test_what_is_no_expression_is_refused(value):
    """Text or a value is no expression: the bridge never reads it as SQL."""
    with pytest.raises(InternalError, match=r"not a duckdb\.Expression"):
        engine._round_trip(value)


def test_a_string_with_a_nul_keeps_its_text():
    """A NUL inside a string constant does not cut its text."""
    expression = K("a\x00b")
    assert str(engine._round_trip(expression)) == str(expression)


@pytest.mark.parametrize(
    ("expression", "text"),
    [(-K(5), "-5"), (F("list_value", K(1)), "[1]")],
    ids=str,
)
def test_known_differences_print_the_same_tree_otherwise(expression, text):
    """Known differences: DuckDB parses these to the tree of a constant, so
    they come back as that constant's text, the same tree."""
    assert str(expression) != text
    assert str(engine._round_trip(expression)) == text


_PIECES = [
    "a", "B", "_", "1", " ", ".", '"', "'", "select", "SELECT", "Select",
    "from", "FROM", "ä", "Ä", "É", "ß", "日本", "\t", "\n",
]  # fmt: skip

_NAMES = st.one_of(
    st.lists(st.sampled_from(_PIECES), min_size=1, max_size=6).map("".join),
    st.lists(st.sampled_from([" ", "\t", "\n"]), min_size=1, max_size=4).map("".join),
)

_SWAP_ASCII = str.maketrans(
    string.ascii_lowercase + string.ascii_uppercase,
    string.ascii_uppercase + string.ascii_lowercase,
)


@settings(database=None)
@given(_NAMES, _NAMES)
@example("A", "a")
@example("select", "SELECT")
def test_hostile_names_keep_their_text(first, second):
    """Any column name, and two equal without case, cross with their text."""
    for expression in (
        C(first),
        F("ln", C(first)),
        C(first) + C(second),
        C(first) + C(first.translate(_SWAP_ASCII)),
    ):
        assert str(engine._round_trip(expression)) == str(expression)


def users_mistake(raised: pytest.ExceptionInfo[SqlearnError]) -> str:
    """Return a user's error's message, checked to be one, on one line, in
    the old form."""
    assert not isinstance(raised.value, InternalError)
    message = str(raised.value)
    assert "\n" not in message
    assert " Why: " in message
    assert " Fix: " in message
    assert message.endswith(".")
    return message


def test_an_expression_nested_past_duckdbs_limit_is_the_users_mistake():
    """A sum of 1001 columns nests past DuckDB's 1000 levels: the user's
    mistake, with DuckDB's reason and a fix, not an engine error."""
    deep = functools.reduce(operator.add, [C(f"c{i}") for i in range(1001)])
    limit = sys.getrecursionlimit()
    # DuckDB's Python prints an expression recursively: let it print this one.
    sys.setrecursionlimit(10_000)
    try:
        with pytest.raises(SqlearnError) as raised:
            engine._round_trip(deep)
    finally:
        sys.setrecursionlimit(limit)
    message = users_mistake(raised)
    assert message.startswith("The expression ((((")
    assert "does not parse in DuckDB. Why: " in message
    assert "nests deeper than max_expression_depth, 1000 levels" in message
    assert "SET" not in message
    assert "Fix: Write it flatter" in message


def test_the_bridge_follows_the_connections_expression_depth():
    """The bridge parses at the session connection's max_expression_depth.

    A sum of 900 columns (about two levels each) crosses once the user raised
    it to 2,000, and is the user's mistake, naming the setting and the limit in
    force, otherwise."""
    deep = functools.reduce(operator.add, [C(f"c{i}") for i in range(900)])
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(10_000)
    con = duckdb.connect()
    try:
        sq.set_config(connection=con)
        with pytest.raises(SqlearnError) as raised:
            engine._round_trip(deep)
        message = users_mistake(raised)
        assert "max_expression_depth" in message
        assert "1000 levels" in message
        con.execute("SET max_expression_depth = 2000")
        assert str(engine._round_trip(deep)) == str(deep)
        con.execute("SET max_expression_depth = 1200")
        with pytest.raises(SqlearnError) as raised:
            engine._round_trip(deep)
        assert "1200 levels" in users_mistake(raised)
    finally:
        engine._reset_session()
        sys.setrecursionlimit(limit)


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="DuckDB's Python prints an expression by recursion, past the 1 MB "
    "of Windows' main thread at this depth; the bridge's own walk is proven "
    "on macOS and Linux",
)
def test_a_chain_as_deep_as_a_raised_limit_crosses_back_without_a_crash():
    """With max_expression_depth raised, a sum 20,000 deep crosses to the
    engine and back on the main thread: the bridge walks the tree with a
    stack of its own, never by recursion (ADR 0098), so no depth the parser
    takes overflows the thread's stack."""
    deep = functools.reduce(operator.add, [C(f"c{i}") for i in range(20_000)])
    limit = sys.getrecursionlimit()
    # DuckDB's Python prints an expression recursively: let it print this one.
    sys.setrecursionlimit(200_000)
    con = duckdb.connect()
    try:
        con.execute("SET max_expression_depth = 80000")
        sq.set_config(connection=con)
        back = engine._round_trip(deep)
        assert str(back) == str(deep)
    finally:
        engine._reset_session()
        sys.setrecursionlimit(limit)
        con.close()


def test_a_deep_constant_or_sql_chain_crosses_without_converting_every_subtree():
    """A node that crosses whole (a constant, or a node crossing as its SQL)
    has no child converted, so the deepest trees DuckDB's default parser
    takes cross in a moment: a list nested 999 deep, and 500 IS DISTINCT
    FROM, which no Python builder writes, nested 999 levels deep. A guard
    against converting every subtree again at each level, not a benchmark:
    each took seconds to minutes so."""
    limit = sys.getrecursionlimit()
    # DuckDB's Python prints an expression recursively: let it print these.
    sys.setrecursionlimit(100_000)
    try:
        nested = duckdb.SQLExpression("[" * 999 + "1" + "]" * 999)
        start = time.perf_counter()
        back = engine._round_trip(nested)
        assert time.perf_counter() - start < 5
        # Where duckdb-python's printer cannot write so deep a constant (its
        # recursion, on Windows), the list crosses node by node, its text
        # then list_value's.
        assert isinstance(back, duckdb.Expression)
        text = "c0"
        for i in range(1, 500):
            text = f"({text} IS DISTINCT FROM c{i})"
        chain = duckdb.SQLExpression(text)
        start = time.perf_counter()
        back = engine._round_trip(chain)
        assert time.perf_counter() - start < 0.5
        assert str(back) == str(chain)
    finally:
        sys.setrecursionlimit(limit)


def test_the_deepest_expression_the_bridge_takes_goes_through_an_aggregate():
    """999 nested calls is the deepest a user's expression parses (DuckDB's
    default limit of 1000 levels; 1000 is refused). It crosses to the engine,
    sq.agg.iqr wraps it (its quantiles and the missing-value test hold it
    twice each, a few levels deeper), and the whole tree goes back to Python:
    each walk is run on every place, Windows' 1 MB stack included."""

    def nested(depth: int) -> duckdb.Expression:
        return functools.reduce(lambda x, _: F("abs", x), range(depth), C("a"))

    limit = sys.getrecursionlimit()
    # DuckDB's Python prints an expression recursively: let it print this one.
    sys.setrecursionlimit(10_000)
    try:
        spread = sq.agg.iqr(nested(999))
        text = str(spread)
        with pytest.raises(SqlearnError):
            sq.agg.iqr(nested(1000))
    finally:
        sys.setrecursionlimit(limit)
    assert text.startswith("(__sqlearn_quantile(")
    assert text.count("abs(") == 999 * text.count('"a"')
    assert text.count('"a"') >= 2


def test_a_printer_text_duckdb_refuses_is_a_bug_not_the_users_mistake():
    """Text DuckDB's own printer wrote that its parser refuses, for another
    reason than depth, is sqlearn's or DuckDB's bug: an InternalError."""

    class Garbled(duckdb.Expression):
        """An expression whose printer writes SQL that is no expression."""

        def __str__(self) -> str:
            return "((1 +"

    with pytest.raises(InternalError):
        engine._round_trip(Garbled(K(1)))


def test_a_lone_surrogate_in_a_name_is_the_users_mistake():
    """A column name Python holds but UTF-8 cannot is the user's mistake."""
    with pytest.raises(SqlearnError) as raised:
        engine._round_trip(F("ln", C("a\ud800")))
    assert users_mistake(raised).startswith("The expression's text ")
    with pytest.raises(SqlearnError) as raised:
        engine._quote("\ud800")
    assert users_mistake(raised).startswith("The name '\\ud800' is not valid text.")


def test_an_arrow_lambda_crosses_as_python_writes_lambdas():
    """`x -> x + 1` and `lambda x: x + 1` are one tree to DuckDB: the
    arrow comes back as Python's LambdaExpression writes it."""
    arrow = duckdb.SQLExpression("list_transform(a, x -> x + 1)")
    assert (
        str(engine._round_trip(arrow)) == 'list_transform("a", lambda "x": ("x" + 1))'
    )


def test_a_column_made_from_a_negated_constant_is_named_minus_5_today():
    """Pinned for Task 13: `-K(5)` comes back as the constant -5, so a column
    made from it without an alias is named `-5`, where the old text, and
    the old name, was `(- 5)`."""
    expression = -K(5)
    assert expression.get_name() == "(- 5)"
    crossed = engine._round_trip(expression)
    assert crossed.get_name() == "-5"
    rel = duckdb.sql("SELECT 1 AS a")
    assert rel is not None
    assert rel.select(crossed).columns == ["-5"]
