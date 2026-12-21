"""The step contract's `to_apply` under every input (#126, group C): what it
returns, its labels, Python logic on learned values for a static and a
dynamic step, the learned values a dynamic step receives by type, and
answers that differ from call to call. Each case ends in the step-by-step
answer, a refusal naming the step and its position, or the user's own
interrupt (#126's rule).
"""

import datetime
import decimal
import json
import math
import random
import subprocess
import uuid
from collections.abc import Callable
from typing import Any, ClassVar

import duckdb
import numpy as np
import pytest

import sqlearn as sq
from tests.library._contract import (
    assert_refused,
    assert_step_by_step,
    by_hand,
    engine,
    finishes_within,
    fresh_session,  # noqa: F401 - autouse fixture
    make,
    relation,
)

SQL = duckdb.SQLExpression


def numbers() -> str:
    """Write a table of two numeric columns and return its name."""
    return make(
        "d", "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE), (3.0, 30.0)) v(a, b)"
    )


class Seen(sq.Step):
    """Learns how many values each column holds and passes it through: a
    reader of any column of any type after the step under test."""

    def to_learn(self, x):
        """The count."""
        return {"n": sq.agg.count(x)}

    def to_apply(self, x, learned):
        """The column unchanged."""
        return x


def applying(
    to_apply: Callable[[Any, Any], object],
    attributes: dict[str, object] | None = None,
) -> type:
    """Return a step class learning each column's top (`max`), applying
    `to_apply(x, learned)`, with any declarations given."""
    return type(
        "Applying",
        (sq.Step,),
        {
            "to_learn": lambda self, x: {"top": sq.agg.max(x)},
            "to_apply": lambda self, x, learned: to_apply(x, learned),
            **(attributes or {}),
        },
    )


def learn_second(cls: type, source: str, **settings: object) -> Callable[[], object]:
    """Return the work of learning a chain whose second step is `cls()`."""
    return lambda: engine.chain_learn([sq.scale.standard(), cls(**settings)], source)


def learn_and_apply_last(
    cls: type, source: str, **settings: object
) -> Callable[[], object]:
    """Return the work of learning, then applying, a chain whose last step,
    the second, is `cls()`. ASSUMPTION: the last step's SQL is bound at
    `apply` (the freeze binds every stage but the last at `learn`, Task 5's
    ruling), so a refusal of it may come from either."""
    chain = [sq.scale.standard(), cls(**settings)]

    def work() -> object:
        engine.chain_learn(chain, source)
        return engine.chain_apply(chain, source)

    return work


@pytest.mark.parametrize(
    "returned",
    [lambda x: None, lambda x: 5, lambda x: "a", lambda x: object()],
    ids=["None", "int", "str", "object"],
)
def test_to_apply_returning_no_expression_is_refused(returned):
    """None, a number, text or any other object: refused, naming the step
    and its position. Break: read a str as SQL."""
    assert_refused(
        learn_second(applying(lambda x, learned: returned(x)), numbers()),
        step="step",
        position=2,
        says="not an expression",
    )


# Expressions DuckDB takes in a SELECT: each gives the step-by-step answer.
# ASSUMPTION for each, pinned: `*` expands in the column's place, a window
# function reads the rows in DuckDB's order (#116), and random() draws on
# each read of the lazy relation.
TAKEN = {
    "a star": (lambda x, learned: duckdb.StarExpression(), ["a"]),
    "a window function": (lambda x, learned: SQL(f"sum({x}) OVER ()"), ["a"]),
    "another input column": (
        lambda x, learned: x + duckdb.ColumnExpression("b"),
        ["a"],
    ),
}


@pytest.mark.parametrize("name", list(TAKEN))
def test_to_apply_returning_an_expression_duckdb_takes_learns_step_by_step(name):
    """A star, a window function, or an expression reading another input
    column: the step-by-step answer, a
    later step learning on what it gives. Break: apply each column's
    expression alone, with no other column in reach: `b` is not found."""
    source = numbers()
    to_apply, cols = TAKEN[name]
    cls = applying(to_apply)
    assert_step_by_step(lambda: [sq.scale.standard(), cls(cols=cols), Seen()], source)


@pytest.mark.parametrize(
    ("to_apply", "cols"),
    [
        (lambda x, learned: sq.agg.max(x), None),
        (lambda x, learned: sq.agg.max(x), ["a"]),
        (lambda x, learned: x - SQL(f"avg({x})"), None),
        (lambda x, learned: {"": x, "m": SQL(f"max({x})")}, None),
    ],
    ids=["on every column", "beside a plain column", "inside", "as one output"],
)
def test_to_apply_returning_an_aggregate_is_refused(to_apply, cols):
    """An aggregate in `to_apply`'s answer, on every column (it would
    collapse the rows to one), beside a plain column, inside an expression
    or as one of several outputs: a learn in disguise, refused naming the
    step, its position and the aggregate, whatever else the stage holds
    (controller's ruling). A window function stays allowed. Break: let it
    through: on every column the rows collapse to one, silently."""
    assert_refused(
        learn_and_apply_last(applying(to_apply), numbers(), cols=cols),
        step="step",
        position=2,
        says="returns an aggregate",
    )


def test_to_apply_returning_random_draws_on_each_read():
    """`random()` is applied as SQL: each read of the lazy relation draws
    again, as DuckDB's own `random()` does. ASSUMPTION: no value of it is
    kept. Break: keep the first draw."""
    source = numbers()
    step = applying(lambda x, learned: SQL("random()"))().learn(source)
    out = relation(step.apply(source))
    first, second = out.fetchall(), out.fetchall()
    assert first != second
    assert all(0 <= value < 1 for row in first + second for value in row)


def test_to_apply_returning_a_lambda_is_refused():
    """A bare SQL lambda is no column: DuckDB reads `z -> z` outside a call
    as the column `z`, which is not there, and sqlearn names the step and
    its position. Break: let DuckDB's binder
    error through unnamed."""
    assert_refused(
        learn_and_apply_last(applying(lambda x, learned: SQL("z -> z")), numbers()),
        step="step",
        position=2,
        says="column 'z'",
    )


def test_to_apply_returning_an_empty_dict_drops_the_column():
    """`{}` on `a` alone: the column is dropped, the others pass through,
    the step-by-step answer. ASSUMPTION: no output means the column goes.
    Break: keep `a` unchanged."""
    source = numbers()
    cls = applying(lambda x, learned: {})
    chain = assert_step_by_step(lambda: [cls(cols=["a"]), Seen()], source)
    assert relation(engine.chain_apply(chain, source)).columns == ["b"]


def test_to_apply_returning_an_empty_dict_on_every_column_is_refused():
    """`{}` on every column leaves no column: DuckDB refuses the empty
    SELECT, and sqlearn names the step and its position. Break: let
    DuckDB's binder error through."""
    assert_refused(
        learn_and_apply_last(applying(lambda x, learned: {}), numbers()),
        step="step",
        position=2,
        says="SELECT list is empty",
    )


@pytest.mark.parametrize(
    "returned",
    [
        lambda x: {1: x},
        lambda x: {None: x},
        lambda x: [("p", x, 1)],
        lambda x: [x],
        lambda x: [("p", 1)],
    ],
    ids=["int label", "None label", "a triple", "a bare expression", "no expression"],
)
def test_to_apply_returning_malformed_outputs_is_refused(returned):
    """A label that is no str, a pair that is no pair, an output that is no
    expression: refused, naming the step and its position. Break: take
    `str(label)`."""
    assert_refused(
        learn_second(applying(lambda x, learned: returned(x)), numbers()),
        step="step",
        position=2,
        says="not a str label and an expression",
    )


LABELS = {
    "empty, the column itself": lambda x, learned: {"": x - learned.top},
    "whitespace": lambda x, learned: {" ": x},
    "quotes": lambda x, learned: {'it\'s "q"': x},
    "an input column's name": lambda x, learned: {"b": x},
    "two outputs of one label": lambda x, learned: [("o", x), ("o", x - learned.top)],
    "two outputs equal but for case": lambda x, learned: [("o", x), ("O", x)],
    "pairs": lambda x, learned: [("p", x), ("q", x - learned.top)],
}


@pytest.mark.parametrize("name", list(LABELS))
def test_to_apply_labels_of_any_text_learn_step_by_step(name):
    """Labels empty, blank, quoted, named as an input column, repeated, or
    equal but for case, as a dict or as pairs: each output named by the
    naming rule (numbered on a clash), the step-by-step answer. Break:
    name outputs `<column>_<label>` without numbering: two columns of one
    name are refused."""
    source = numbers()
    cls = applying(LABELS[name])
    assert_step_by_step(lambda: [cls(), Seen()], source)


class Named(sq.Step):
    """Dynamic: an output named by the learned top, `<column>_t<top>`."""

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """`<column>_t<top>`."""
        return {f"t{int(learned.top)}": x - learned.top}


def test_an_output_named_as_an_input_column_or_but_for_case_is_numbered():
    """Data holding `a_c` and `A_D`; a step on `a` labelling its outputs `c`
    and `d`: each final name, `a_c` and `a_d`, is taken by an input column
    (the second but for case), so both are numbered `a_c_2` and `a_d_2`,
    the input columns keep theirs, the step-by-step answer. Break: compare
    names exactly: `a_d` is kept beside `A_D`, which DuckDB refuses as one
    name twice."""
    source = make(
        "clash", 'SELECT 1.0::DOUBLE AS a, 7.0::DOUBLE AS a_c, 8.0::DOUBLE AS "A_D"'
    )
    cls = applying(lambda x, learned: {"c": x + 1.0, "d": x + 2.0})
    chain = assert_step_by_step(lambda: [cls(cols=["a"]), Seen()], source)
    out = relation(engine.chain_apply(chain, source))
    assert out.columns == ["a_c_2", "a_d_2", "a_c", "A_D"]
    assert out.fetchall() == [(2.0, 3.0, 7.0, 8.0)]


def test_an_output_named_as_an_earlier_steps_output_is_numbered():
    """A step on `a` labelling its output `c`, after a step that made
    `a_c` beside `a`: the later output is numbered, the step-by-step
    answer. Break: overwrite the earlier step's column."""
    source = numbers()
    first = applying(lambda x, learned: {"": x, "c": x + 1.0})
    cls = applying(lambda x, learned: {"": x, "c": x * 2.0})
    chain = assert_step_by_step(
        lambda: [first(cols=["a"]), cls(cols=["a"]), Seen()], source
    )
    columns = relation(engine.chain_apply(chain, source)).columns
    assert len(set(columns)) == len(columns), columns


def test_outputs_reading_columns_an_earlier_dynamic_step_made_learn_step_by_step():
    """A step on `b` whose output reads `a_t3`, made by an earlier dynamic
    step: it waits for that step's run, the step-by-step answer. Break:
    learn it in the earlier run: `a_t3` is not found."""
    source = numbers()
    cls = applying(lambda x, learned: x + duckdb.ColumnExpression("a_t3"))
    assert_step_by_step(lambda: [Named(cols=["a"]), cls(cols=["b"]), Seen()], source)


def test_500_outputs_learn_step_by_step():
    """One column made into 500 outputs, read by a later step: the
    step-by-step answer (about 2 s here; 10,000 waits on #127, below).
    Break: give each output its own stage: past DuckDB's depth."""
    source = numbers()
    cls = applying(lambda x, learned: {f"o{i}": x + i for i in range(500)})
    chain = assert_step_by_step(lambda: [cls(cols=["a"]), Seen()], source)
    assert len(relation(engine.chain_apply(chain, source)).columns) == 501


@pytest.mark.slow
@pytest.mark.xfail(
    strict=True,
    raises=subprocess.TimeoutExpired,
    reason="#127: learning over many columns is quadratic in DuckDB's binder",
)
def test_ten_thousand_outputs_learn_within_two_minutes():
    """One column made into 10,000 outputs, read by a later step, learns
    and applies within 120 s, in a child process. Waits on #127 (about 4
    minutes on the Mac today). Break: none needed: it fails today."""
    finishes_within(
        """
con.execute("CREATE TABLE d AS SELECT 1.0::DOUBLE AS a")
class Wide(sq.Step):
    def to_learn(self, x):
        return {"top": sq.agg.max(x)}
    def to_apply(self, x, learned):
        return {f"o{i}": x + i for i in range(10_000)}
class Seen(sq.Step):
    def to_learn(self, x):
        return {"n": sq.agg.count(x)}
    def to_apply(self, x, learned):
        return x
chain = [Wide(), Seen()]
engine.chain_learn(chain, "d")
assert len(engine.chain_apply(chain, "d").columns) == 10_000
""",
        120,
    )


def test_reading_a_name_not_learned_is_refused():
    """`learned.nothere`: refused, naming the step, its position and the
    names learned. Break: give None for a name not learned."""
    error = assert_refused(
        learn_second(applying(lambda x, learned: x - learned.nothere), numbers()),
        step="step",
        position=2,
        says="nothere",
    )
    assert "top" in str(error)


def test_reading_a_learned_name_with_an_underscore_reads_it():
    """A Python step has no hidden values: `_h`, learned, is read back as
    any name, the step-by-step answer. ASSUMPTION: a leading underscore
    hides nothing (only a built-in step hides a value). Break: treat `_h`
    as private: an AttributeError."""
    source = numbers()
    cls = type(
        "Underscore",
        (sq.Step,),
        {
            "to_learn": lambda self, x: {"_h": sq.agg.max(x)},
            "to_apply": lambda self, x, learned: x - learned._h,
        },
    )
    assert_step_by_step(lambda: [cls(), Seen()], source)


# Python logic on a learned value: each turns `learned.top` (1.0 on both
# columns, the scaled data's top) into a float added to the column.
LOGIC: dict[str, Callable[[Any], float]] = {
    "truth": lambda v: 1.0 if v else 0.0,
    "==": lambda v: 1.0 if v == 1.0 else 0.0,
    "<": lambda v: 1.0 if v < 2.0 else 0.0,
    "float()": float,
    "int()": lambda v: float(int(v)),
    "round()": lambda v: float(round(v)),
    "math.isnan()": lambda v: 1.0 if math.isnan(v) else 0.0,
    "len()": lambda v: float(len(v)),
    "iteration": lambda v: float(next(iter(v))),
    "indexing": lambda v: float(v[0]),
    "an f-string": lambda v: float(len(f"{v}")),
    "str()": lambda v: float(len(str(v))),
    "repr()": lambda v: float(len(repr(v))),
    "hash()": lambda v: float(hash(v)),
    "a dict key": lambda v: {v: 1.0}[v],
    "is None": lambda v: 1.0 if v is None else 0.0,
    "isinstance": lambda v: 1.0 if isinstance(v, float) else 0.0,
    "np.asarray": lambda v: float(np.asarray(v)),
    "json.dumps": lambda v: float(len(json.dumps(v))),
}

# What each kind ends in: the number added to each column (the real value
# 1.0 seen, or an expression seen by a static step), or "refused".
# A static step gets expressions (spec §4.2): logic needing the value is
# refused as a declared-static step needing it (G5). KNOWN (ADR 0103, #129):
# `is None`, `isinstance` and a dict key see the expression, not 1.0, and
# Python's `is` and `isinstance` cannot be intercepted, so a static or an
# undeclared step answers for the expression, silently. A dynamic step
# gets Python values: a float has no len, iteration or index (the step's
# own TypeError, refused). An undeclared step is inspected: where the
# answer depends on the value it is dynamic, else static.
EXPECTED: dict[str, dict[str, float | str]] = {
    "static": {
        "truth": "refused",
        "==": "refused",
        "<": "refused",
        "float()": "refused",
        "int()": "refused",
        "round()": "refused",
        "math.isnan()": "refused",
        "len()": "refused",
        "iteration": "refused",
        "indexing": "refused",
        "an f-string": "refused",
        "str()": "refused",
        "repr()": "refused",
        "hash()": "refused",
        "a dict key": 1.0,
        "is None": 0.0,
        "isinstance": 0.0,
        "np.asarray": "refused",
        "json.dumps": "refused",
    },
    "dynamic": {
        "truth": 1.0,
        "==": 1.0,
        "<": 1.0,
        "float()": 1.0,
        "int()": 1.0,
        "round()": 1.0,
        "math.isnan()": 0.0,
        "len()": "refused",
        "iteration": "refused",
        "indexing": "refused",
        "an f-string": 3.0,
        "str()": 3.0,
        "repr()": 3.0,
        "hash()": float(hash(1.0)),
        "a dict key": 1.0,
        "is None": 0.0,
        "isinstance": 1.0,
        "np.asarray": 1.0,
        "json.dumps": 3.0,
    },
}
EXPECTED["undeclared"] = {
    name: EXPECTED["static"][name]
    if name in ("a dict key", "is None", "isinstance")
    else EXPECTED["dynamic"][name]
    for name in LOGIC
}
# `hash()` of an expression is Python's identity hash: an undeclared step
# hashing `learned.top` gives two answers to the inspection's two calls, and
# is refused as nondeterministic.
EXPECTED["undeclared"]["hash()"] = "refused"


@pytest.mark.parametrize("name", list(LOGIC))
@pytest.mark.parametrize("kind", ["static", "dynamic", "undeclared"])
def test_python_logic_on_a_learned_value_ends_in_its_kinds_answer(kind, name):
    """Truth, comparisons, conversions, `len`, iteration, indexing, text,
    `hash`, a dict key, `is None`, `isinstance`, numpy and json on
    `learned.top`, for a step declared static, declared dynamic, or
    undeclared: each ends in its kind's answer, the step-by-step one, or a
    refusal naming the step; never a value silently other than its kind
    gives. Break: hand a static step Python values: `float()` works and is
    not refused."""
    source = numbers()
    attributes: dict[str, object] = {} if kind == "undeclared" else {kind: True}
    logic = LOGIC[name]
    cls = applying(lambda x, learned: x + sq.fn.const(logic(learned.top)), attributes)
    expected = EXPECTED[kind][name]
    if expected == "refused":
        nondeterministic = (kind, name) == ("undeclared", "hash()")
        assert_refused(
            learn_second(cls, source),
            step="step",
            position=2,
            says="two different answers" if nondeterministic else None,
        )
        return
    chain = assert_step_by_step(lambda: [sq.scale.standard(), cls(), Seen()], source)
    assert isinstance(expected, float)
    out = relation(engine.chain_apply(chain, source)).fetchall()
    assert out == [(-1.0 + expected, -1.0 + expected), (1.0 + expected, 1.0 + expected)]


# Each learned type, the SQL of a one-row column of it, and the Python type
# a dynamic step's `to_apply` receives it as.
TYPED = {
    "NULL": ("NULL::DOUBLE", type(None)),
    "NaN": ("'nan'::DOUBLE", float),
    "inf": ("'inf'::DOUBLE", float),
    "-inf": ("'-inf'::DOUBLE", float),
    "-0.0": ("'-0.0'::DOUBLE", float),
    "DECIMAL(38,10)": ("1.5::DECIMAL(38,10)", decimal.Decimal),
    "HUGEINT": ("170141183460469231731687303715884105727::HUGEINT", int),
    "UHUGEINT": ("340282366920938463463374607431768211455::UHUGEINT", int),
    "DATE": ("DATE '2020-01-02'", datetime.date),
    "TIME": ("TIME '12:34:56'", datetime.time),
    "TIMESTAMP": ("TIMESTAMP '2020-01-02 03:04:05'", datetime.datetime),
    "TIMESTAMPTZ": ("TIMESTAMPTZ '2020-01-02 03:04:05+00'", datetime.datetime),
    "INTERVAL": ("INTERVAL 3 DAY", datetime.timedelta),
    "BLOB": ("'\\x00\\xff'::BLOB", bytes),
    "UUID": ("'12345678-1234-5678-1234-567812345678'::UUID", uuid.UUID),
    "ENUM": ("'b'::ENUM('a', 'b')", str),
    "LIST": ("[1, 2]", list),
    "nested LIST": ("[[1], [2, 3]]", list),
    "STRUCT": ("{'a': 1, 'b': 'x'}", dict),
    "MAP": ("MAP {'k': 1}", dict),
    "UNION": ("union_value(n := 1)::UNION(n INTEGER, s VARCHAR)", int),
}


class Typed(sq.Step):
    """Dynamic: learns the column's first value and writes it back beside
    the column as a constant, keeping the Python type it was given."""

    dynamic = True
    given: ClassVar[list[object]] = []

    def to_learn(self, x):
        """The first value."""
        return {"v": duckdb.FunctionExpression("first", x)}

    def to_apply(self, x, learned):
        """The column, and `<column>_t`, the value as a constant."""
        type(self).given.append(learned.v)
        return {"": x, "t": sq.fn.const(learned.v)}


@pytest.mark.parametrize("name", list(TYPED))
def test_a_dynamic_step_receives_each_learned_type_as_its_python_value(name):
    """NULL, NaN, the infinities, -0.0, DECIMAL, HUGEINT, UHUGEINT, dates,
    times, timestamps (with a time zone, under a non-UTC TimeZone),
    INTERVAL, BLOB, UUID, ENUM, lists, STRUCT, MAP and UNION: a dynamic
    step's `to_apply` gets each as duckdb-python's Python value, and the
    chain gives the step-by-step answer. Break: hand it the value's text:
    every type is a str."""
    sql, python = TYPED[name]
    engine._connection().execute("SET TimeZone = 'Asia/Kathmandu'")
    source = make("t", f"SELECT {sql} AS v")
    Typed.given = []
    assert_step_by_step(lambda: [Typed(), Seen()], source)
    # The first two calls are the repeat's, on stand-ins, once per class
    # and settings: Python values too, never expressions (a dynamic step
    # takes values, spec 4.2), None for a type with no stand-in; every
    # later one has the real value.
    assert len(Typed.given) >= 3, Typed.given
    assert not any(isinstance(value, duckdb.Expression) for value in Typed.given[:2])
    real = Typed.given[2:]
    assert real
    assert all(isinstance(value, python) for value in real), Typed.given
    if name == "-0.0":
        assert all(isinstance(v, float) and math.copysign(1.0, v) == -1.0 for v in real)
    if name == "TIMESTAMPTZ":
        instant = datetime.datetime(2020, 1, 2, 3, 4, 5, tzinfo=datetime.UTC)
        assert all(value == instant for value in real)


class Categories(sq.Step):
    """Dynamic: learns the list of the column's distinct values and adds
    their count beside it."""

    dynamic = True

    def to_learn(self, x):
        """The distinct values, in order (DISTINCT alone gives them in no
        set order, #116)."""
        return {"cats": SQL(f"list(DISTINCT {x} ORDER BY {x})")}

    def to_apply(self, x, learned):
        """The column, and `<column>_n`, the count."""
        return {"": x, "n": sq.fn.const(len(learned.cats))}


def test_a_dynamic_step_receives_a_list_of_100000_categories():
    """A learned list of 100,000 categories reaches a dynamic step's
    `to_apply` whole, the step-by-step answer. Break: cut a long list."""
    source = make("big", "SELECT 'c' || i::VARCHAR AS v FROM range(100000) t(i)")
    chain = assert_step_by_step(lambda: [Categories(), Seen()], source)
    out = relation(engine.chain_apply(chain, source))
    assert out.columns == ["v", "v_n"]
    assert out.limit(1).fetchall() == [("c0", 100_000)]


class RandomNames(sq.Step):
    """Names its output at random on each call."""

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """`<column>_r<random>`."""
        return {f"r{random.random()}": x - learned.top}


def test_random_output_names_are_refused_as_two_answers():
    """Output names drawn at random on each call: two calls give two
    answers to the same learned values, so the step is refused naming it
    and its position, never applied with names other than those learned.
    Break: skip the inspection's repeat: the names learned and applied
    differ from those the later step learned on."""
    assert_refused(
        lambda: engine.chain_learn([RandomNames(), Seen()], numbers()),
        step="step",
        position=1,
        says="two different answers",
    )


class Global(sq.Step):
    """Adds a module global read at each call."""

    shift: ClassVar[float] = 1.0

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top, plus the global."""
        return x - learned.top + type(self).shift


def test_a_global_changed_between_learn_and_apply_changes_nothing_applied():
    """A global `to_apply` reads, changed between `learn` and `apply`: the
    step applies what it learned (frozen at learn, Task 5's ruling), the
    step-by-step answer of the global as it was. Break: call `to_apply` at
    apply: the new global shows."""
    source = numbers()
    Global.shift = 1.0
    step = Global()
    engine.chain_learn([step], source)
    _, expected = by_hand([Global()], source)
    wanted = expected.fetchall()
    Global.shift = 500.0
    try:
        assert relation(engine.chain_apply([step], source)).fetchall() == wanted
    finally:
        Global.shift = 1.0
