"""The step contract's `to_learn` under every input (#126, group B): what it
returns, its keys, its values, how it behaves and what it raises. Each case
ends in the step-by-step answer, a refusal naming the step and its position,
or the user's own interrupt (the rule at the top of #126).
"""

import _thread
import collections.abc
import sys
import time
from collections.abc import Callable, Iterator
from typing import Any, ClassVar

import duckdb
import numpy as np
import pytest

import sqlearn as sq
from sqlearn.errors import StepError
from tests.library._contract import (
    assert_refused,
    assert_step_by_step,
    by_hand,
    engine,
    fresh_session,  # noqa: F401 - autouse fixture
    make,
    relation,
)


def numbers() -> str:
    """Write a table of two numeric columns and return its name."""
    return make(
        "d", "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE), (3.0, 30.0)) v(a, b)"
    )


class Top(sq.Step):
    """Learn each column's largest value and subtract it."""

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top."""
        return x - learned.top


class Empty(sq.Step):
    """`to_learn` returns `{}` on every column: a step that learns nothing,
    though it has the method."""

    def to_learn(self, x):
        """Nothing."""
        return {}

    def to_apply(self, x, learned):
        """Add 1000."""
        return x + 1000


def test_to_learn_returning_an_empty_dict_applies_what_it_says():
    """A step whose `to_learn` returns `{}` learns nothing and applies its
    `to_apply` to every column it read, alone and before a step that learns
    on its output. Break: the columns it applies to taken from its values,
    which are none: every column passes through unchanged."""
    source = numbers()
    alone = Empty().learn(source)
    assert relation(alone.apply(source)).fetchall() == [
        (1001.0, 1010.0),
        (1003.0, 1030.0),
    ]
    chain = assert_step_by_step(lambda: [Empty(), Top()], source)
    assert relation(engine.chain_apply(chain, source)).fetchall() == [
        (-2.0, -20.0),
        (0.0, 0.0),
    ]


def learning(
    to_learn: Callable[[Any], object],
    to_apply: Callable[[Any, Any], object] = lambda x, learned: x,
) -> type:
    """Return a step class with these two methods (no `self`)."""
    return type(
        "Learning",
        (sq.Step,),
        {
            "to_learn": lambda self, x: to_learn(x),
            "to_apply": lambda self, x, learned: to_apply(x, learned),
        },
    )


def learn_second(cls: type, source: str) -> Callable[[], object]:
    """Learn a chain whose second step is `cls()`; return the call's work."""
    return lambda: engine.chain_learn([sq.scale.standard(), cls()], source)


class Items(collections.abc.Mapping[str, object]):
    """A Mapping that is no dict."""

    def __init__(self, held: dict[str, object]) -> None:
        self.held = held

    def __getitem__(self, key: str) -> object:
        """The value."""
        return self.held[key]

    def __iter__(self) -> Iterator[str]:
        """Its keys, adding one to itself as it goes."""
        return iter(self.held)

    def __len__(self) -> int:
        """How many."""
        return len(self.held)


class Changing(Items):
    """A Mapping whose iteration changes it: the dict it holds grows while
    it is walked."""

    def __iter__(self) -> Iterator[str]:
        """Its keys, adding one to itself after the first."""
        for key in self.held:
            yield key
            self.held[key + "_more"] = self.held[key]


def top(x):
    """The largest value."""
    return sq.agg.max(x)


@pytest.mark.parametrize(
    "returned",
    [
        lambda x: None,
        lambda x: [top(x)],
        lambda x: (("top", top(x)),),
        top,
        lambda x: 5,
        lambda x: "top",
        lambda x: (key for key in ["top"]),
    ],
    ids=["None", "list", "tuple of pairs", "one expression", "int", "str", "generator"],
)
def test_to_learn_returning_no_mapping_is_refused(returned):
    """`to_learn` returning anything but a mapping: refused, naming the step
    and its position. Break: read a tuple of pairs as a mapping."""
    assert_refused(
        learn_second(learning(returned), numbers()),
        step="step",
        position=2,
        says="not a mapping",
    )


def test_to_learn_returning_a_mapping_that_is_no_dict_learns_step_by_step():
    """A `collections.abc.Mapping` that is no dict is read as a dict.
    Break: require a dict."""
    source = numbers()
    cls = learning(lambda x: Items({"top": top(x)}), lambda x, learned: x - learned.top)
    assert_step_by_step(lambda: [sq.scale.standard(), cls()], source)


def test_to_learn_returning_a_mapping_its_reading_changes_is_refused():
    """A mapping whose iteration changes what it holds: Python's own
    RuntimeError while sqlearn reads it is the step's, a refusal naming it
    and its position, the error its cause. Break: let the RuntimeError
    through unnamed."""
    error = assert_refused(
        learn_second(learning(lambda x: Changing({"top": top(x)})), numbers()),
        step="step",
        position=2,
    )
    assert isinstance(error.__cause__, RuntimeError)


@pytest.mark.parametrize(
    "key", [1, None, ("a",), b"a"], ids=["int", "None", "tuple", "bytes"]
)
def test_a_learned_name_that_is_no_str_is_refused(key):
    """A learned name of any type but str: refused, naming the step and its
    position. Break: take `str(key)`."""
    assert_refused(
        learn_second(learning(lambda x: {key: top(x)}), numbers()),
        step="step",
        position=2,
        says="not a str",
    )


ODD_NAMES = [
    "",
    " ",
    "it's",
    'say "x"',
    "a.b",
    "é",
    "\U0001f600",
    "a\x00b",
    "k" * 10_000,
    "select",
    "names",
]


@pytest.mark.parametrize(
    "name",
    ODD_NAMES,
    ids=[
        "empty",
        "space",
        "quote",
        "double quote",
        "dot",
        "accent",
        "emoji",
        "NUL",
        "10,000 characters",
        "reserved word",
        "a method of Learned's",
    ],
)
def test_a_learned_name_of_any_text_is_learned_and_read_back(name):
    """A learned name of any text UTF-8 holds (empty, blank, quotes, dots,
    unicode, NUL, 10,000 characters, a reserved word, a name Learned has a
    method of) is learned under it and read back by `getattr`, with the
    step-by-step answer. Break: quote names into SQL text: a quote breaks
    the learn statement."""
    source = numbers()
    cls = learning(
        lambda x: {name: top(x)}, lambda x, learned: x - getattr(learned, name)
    )
    chain = assert_step_by_step(lambda: [sq.scale.standard(), cls()], source)
    assert relation(engine.chain_apply(chain, source)).fetchall() == [
        (-2.0, -2.0),
        (0.0, 0.0),
    ]


@pytest.mark.parametrize("name", ["__class__", "__dir__", "__getattr__"])
def test_a_learned_name_of_a_python_attribute_reads_the_attribute(name):
    """A learned name that is one of Learned's own Python attributes: it is
    learned, but `learned.<name>` reads Python's attribute, not the value,
    so a `to_apply` building SQL from it is refused, naming the step.
    ASSUMPTION: Python's attributes come first; the name is not refused at
    `to_learn`. Break: refuse such a name in `to_learn`."""
    cls = learning(
        lambda x: {name: top(x)}, lambda x, learned: x - getattr(learned, name)
    )
    assert_refused(
        learn_second(cls, numbers()),
        step="step",
        position=2,
        says="to_apply",
    )


def test_a_learned_name_with_a_lone_surrogate_is_refused_naming_the_step():
    """A learned name UTF-8 cannot hold: refused, naming the step and its
    position. Break: the text check's own SqlearnError, which names no
    step."""
    assert_refused(
        learn_second(learning(lambda x: {"a\ud800": top(x)}), numbers()),
        step="step",
        position=2,
        says="surrogate",
    )


def test_two_learned_names_equal_but_for_case_are_two_values():
    """`Top` and `top`: two values, each read back as itself. Break: fold
    the names' case: one overwrites the other."""
    source = numbers()
    cls = learning(
        lambda x: {"Top": sq.agg.max(x), "top": sq.agg.min(x)},
        lambda x, learned: x - learned.Top + 10 * learned.top,
    )
    chain = assert_step_by_step(lambda: [cls()], source)
    assert chain[0].learned.Top == {"a": 3.0, "b": 30.0}
    assert chain[0].learned.top == {"a": 1.0, "b": 10.0}


@pytest.mark.parametrize(
    "value",
    [5, 1.5, "a", None, np.float64(1.0), [1, 2]],
    ids=["int", "float", "str", "None", "numpy scalar", "list"],
)
def test_a_learned_value_that_is_no_expression_is_refused(value):
    """A Python value, not an expression: refused, naming the step and its
    position. ASSUMPTION: not taken as a constant. Break: wrap it in
    `sq.fn.const`."""
    assert_refused(
        learn_second(learning(lambda x: {"v": value}), numbers()),
        step="step",
        position=2,
        says="not an expression",
    )


SQL = duckdb.SQLExpression

# Learned values DuckDB takes, each over the column `x`: the chain gives the
# step-by-step answer.
TAKEN = {
    "a constant with no aggregate": lambda x: duckdb.ConstantExpression(5),
    "an aggregate of another column": lambda x: sq.agg.max(
        duckdb.ColumnExpression("b")
    ),
    "a scalar subquery": lambda x: SQL("(SELECT 42)"),
    "first, order-dependent": lambda x: duckdb.FunctionExpression("first", x),
    "list, order-dependent": lambda x: duckdb.FunctionExpression("list", x),
    "DISTINCT inside": lambda x: SQL(f"count(DISTINCT {x})"),
    "FILTER inside": lambda x: SQL(f"count(*) FILTER (WHERE {x} > 0)"),
    "ORDER BY inside": lambda x: SQL(f"list({x} ORDER BY {x} DESC)"),
    "an aggregate of an aggregate": lambda x: sq.agg.max(sq.agg.max(x)),
}


@pytest.mark.parametrize("name", list(TAKEN))
def test_a_learned_value_duckdb_takes_learns_step_by_step(name):
    """A constant, another column's aggregate, a subquery, order-dependent
    aggregates (pinned as order-dependent, #116: the same rows in the same
    order give the same answer), DISTINCT, FILTER and ORDER BY inside, an
    aggregate of an aggregate: the step-by-step answer. Break: bind each
    learned value alone, with no FROM: the other column is not found."""
    source = numbers()
    cls = learning(lambda x: {"v": TAKEN[name](x)})
    assert_step_by_step(lambda: [sq.scale.standard(), cls()], source)


REFUSED = {
    "an aggregate of a column that does not exist": (
        lambda x: sq.agg.max(duckdb.ColumnExpression("zzz")),
        "zzz",
    ),
    "a window function": (lambda x: SQL(f"sum({x}) OVER ()"), "DuckDB"),
    "a bare column": (lambda x: x, "DuckDB"),
}


@pytest.mark.parametrize("name", list(REFUSED))
def test_a_learned_value_duckdb_refuses_is_refused_naming_the_step(name):
    """An aggregate of a column not there, a window function, a column with
    no aggregate: refused, naming the step and its position, DuckDB's
    reason given. Break: run the learn statement unchecked: DuckDB's own
    BinderException, naming no step."""
    value, says = REFUSED[name]
    assert_refused(
        learn_second(learning(lambda x: {"v": value(x)}), numbers()),
        step="step",
        position=2,
        says=says,
    )


@pytest.mark.parametrize("function", ["random", "now"])
def test_a_learned_value_from_random_or_now_is_learned_once(function):
    """`max(random())` or `max(now())`: learned once, by the learn's one
    statement, and kept: applying twice gives one answer, the value
    learned. ASSUMPTION: no oracle can match it (a second learn draws
    another value), so the rule here is that what was learned is what
    applies. Break: write the expression itself into apply: each read
    draws again."""
    source = numbers()
    cls = learning(
        lambda x: {"v": SQL(f"max({function}())")},
        lambda x, learned: learned.v,
    )
    step = cls()
    engine.chain_learn([step], source)
    learned = step.learned.v["a"]
    first = relation(step.apply(source)).fetchall()
    second = relation(step.apply(source)).fetchall()
    assert first == second == [(learned, learned), (learned, learned)]


def nested(x, depth: int):
    """`max(x)` plus 1, `depth` times, nested one in another."""
    out = sq.agg.max(x)
    for _ in range(depth):
        out = out + 1
    return out


def test_a_learned_value_nested_past_duckdbs_depth_is_refused_naming_the_step():
    """A learned value nested past DuckDB's `max_expression_depth`, Python
    allowed to print it: refused, naming the step, its position and the
    setting (ADR 0098). Break: let the bridge's own SqlearnError through,
    naming no step."""
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(20_000)
    try:
        assert_refused(
            learn_second(learning(lambda x: {"v": nested(x, 1500)}), numbers()),
            step="step",
            position=2,
            says="max_expression_depth",
        )
    finally:
        sys.setrecursionlimit(limit)


def test_a_learned_value_too_deep_for_python_to_print_is_refused_naming_the_step():
    """A learned value nested as deep as Python's recursion limit: DuckDB's
    Python cannot write it out; refused, naming the step and its position.
    Break: let Python's RecursionError through, naming no step."""
    depth = sys.getrecursionlimit()
    assert_refused(
        learn_second(learning(lambda x: {"v": nested(x, depth)}), numbers()),
        step="step",
        position=2,
        says="recursion",
    )


def test_a_learned_value_over_10000_columns_is_learned():
    """One learned value reading 10,000 columns, as one list, not a chain of
    +: learned on each column it is asked for, the sum of all 10,000 (about
    2 s here). Break: nest the columns one in another: past DuckDB's
    depth."""
    columns = [f"c{i}" for i in range(10_000)]
    source = make(
        "wide", "SELECT " + ", ".join(f"{i}.0 AS c{i}" for i in range(10_000))
    )

    def to_learn(x):
        every = ", ".join(f'"{c}"' for c in columns)
        return {"total": SQL(f"max(list_sum([{every}]))")}

    cls = learning(to_learn, lambda x, learned: x - learned.total)
    step = cls(cols=["c0", "c1"])
    engine.chain_learn([step], source)
    assert step.learned.total == {"c0": sum(range(10_000)), "c1": sum(range(10_000))}


class Counting(sq.Step):
    """Gives other names on each call, and counts its calls."""

    calls: ClassVar[list[str]] = []

    def to_learn(self, x):
        """`k<n>`, n the call's number."""
        type(self).calls.append(str(x))
        return {f"k{len(type(self).calls)}": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column unchanged."""
        return x


def test_to_learn_giving_other_names_on_each_call_applies_the_learned_names():
    """`to_learn` named by a counter: the names learned are those of the
    learn's own call, one a column, and the output is the step-by-step
    answer (it reads no learned value). ASSUMPTION: names may differ
    between calls; only the learn's own call counts. Break: learn under
    the inspection's names: `k1` on every column."""
    source = numbers()
    Counting.calls = []
    step = Counting()
    engine.chain_learn([step], source)
    assert step.learned.k4 == {"a": 3.0}
    assert step.learned.k5 == {"b": 30.0}
    _, expected = by_hand([Counting()], source)
    out = relation(engine.chain_apply([step], source))
    assert (out.columns, out.fetchall()) == (expected.columns, expected.fetchall())


def test_to_learn_is_called_once_to_inspect_then_twice_a_column():
    """The calls of `to_learn`, pinned: on a first learn in a session, one
    on the first column for the inspection, then one a column binding the
    learned types for the inspection's typed constants, then one a column
    for the run that learns; learned again, the inspection remembered, the
    last two alone. Break: call it once a column only: the count is 2."""
    source = numbers()
    Counting.calls = []
    engine.chain_learn([Counting()], source)
    assert Counting.calls == ['"a"', '"a"', '"b"', '"a"', '"b"']
    Counting.calls = []
    engine.chain_learn([Counting()], source)
    assert Counting.calls == ['"a"', '"b"', '"a"', '"b"']


def test_to_learn_giving_other_names_per_column_learns_step_by_step():
    """Each column its own learned name: read back by column. Break: take
    the first column's names for every column."""
    source = numbers()
    cls = learning(
        lambda x: {f"top_{str(x).strip(chr(34))}": top(x)},
        lambda x, learned: x,
    )
    chain = assert_step_by_step(lambda: [cls()], source)
    assert chain[0].learned.top_a == {"a": 3.0}
    assert chain[0].learned.top_b == {"b": 30.0}


def test_to_learn_raising_on_some_columns_only_is_refused_naming_the_step():
    """Raising on `b` alone: refused, naming the step, its position and the
    method, the error its cause. Break: skip the column that raised."""

    def some(x):
        if str(x) == '"b"':
            raise ValueError("not b")
        return {"v": top(x)}

    error = assert_refused(
        learn_second(learning(some), numbers()), step="step", position=2
    )
    assert isinstance(error.__cause__, ValueError)


class Interrupted(sq.Step):
    """Slow enough for the user's interrupt to arrive while it runs."""

    def to_learn(self, x):
        """Ask for an interrupt, then wait for it."""
        _thread.interrupt_main()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            time.sleep(0.01)
        raise AssertionError("no interrupt arrived")

    def to_apply(self, x, learned):
        """The column unchanged."""
        return x


def test_an_interrupt_arriving_during_to_learn_stops_the_learn():
    """The user's interrupt arriving while `to_learn` runs: the learn stops
    with KeyboardInterrupt, and the session learns again after. Break: read
    it as the step's failure: a StepError."""
    source = numbers()
    with pytest.raises(KeyboardInterrupt):
        engine.chain_learn([sq.scale.standard(), Interrupted()], source)
    assert_step_by_step(lambda: [sq.scale.standard(), Top()], source)


class Changes(sq.Step):
    """Changes its own `cols` while it learns: its identity changes."""

    def to_learn(self, x):
        """The largest value, after narrowing `cols` to `a`."""
        self.cols = ["a"]
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top."""
        return x - learned.top


def test_to_learn_changing_the_steps_own_settings_learns_on_the_settings_read():
    """A step setting its own `cols` while it learns: the learn uses the
    settings read when the step was wrapped, both columns, as the step
    learned alone does; the change counts from the next learn.
    ASSUMPTION: settings are read once a learn. Break: read `cols` again
    after the inspection: `b` passes unchanged."""
    source = numbers()
    chain = assert_step_by_step(lambda: [Changes()], source)
    assert chain[0].learned.top == {"a": 3.0, "b": 30.0}


class BadStrError(Exception):
    """An exception whose `str` raises."""

    def __str__(self):
        """Raise."""
        raise RuntimeError("no text")


RAISED = {
    "ValueError": ValueError("bad"),
    "an exception whose str raises": BadStrError(),
    "a 1 MB message": ValueError("m" * 1_000_000),
    "a message with a lone surrogate": ValueError("a\ud800b"),
    "RecursionError": RecursionError("deep"),
}


@pytest.mark.parametrize("name", list(RAISED))
def test_to_learn_raising_is_refused_naming_the_step(name):
    """An ordinary exception from `to_learn`, whatever its message (one
    whose `str` raises, 1 MB, a lone surrogate): refused, naming the step,
    its position and the method, the exception its cause, never a crash.
    ASSUMPTION: the message's first line is kept whole, 1 MB of it too.
    Break: let the exception through unnamed."""
    raised = RAISED[name]

    def raising(x):
        raise raised

    error = assert_refused(
        learn_second(learning(raising), numbers()),
        step="step",
        position=2,
        says="to_learn()",
    )
    assert error.__cause__ is raised
    if name == "a 1 MB message":
        assert "m" * 1_000_000 in str(error)


class CustomStop(BaseException):
    """The user's own BaseException, no Exception."""


@pytest.mark.parametrize(
    "raised",
    [
        KeyboardInterrupt(),
        SystemExit(3),
        MemoryError(),
        GeneratorExit(),
        CustomStop("c"),
    ],
    ids=["KeyboardInterrupt", "SystemExit", "MemoryError", "GeneratorExit", "custom"],
)
def test_to_learn_raising_what_stops_raises_it_as_raised(raised):
    """KeyboardInterrupt, SystemExit, MemoryError, GeneratorExit or the
    user's own BaseException: raised as the user raised it, the same
    object. ASSUMPTION: every BaseException that is no Exception (and
    MemoryError) stops, as Python's `except Exception` lets it through.
    Break: read it as the step's failure."""

    def raising(x):
        raise raised

    with pytest.raises(type(raised)) as caught:
        engine.chain_learn([sq.scale.standard(), learning(raising)()], numbers())
    assert caught.value is raised
    assert not isinstance(caught.value, StepError)


def method_property(name: str, raised: BaseException) -> type:
    """Return a step class whose `name` (`to_learn` or `to_apply`) is a
    property raising `raised` when read."""

    def read(self):
        raise raised

    return type(
        "Reading",
        (Top,),
        {name: property(read)},
    )


@pytest.mark.parametrize("name", ["to_learn", "to_apply"])
def test_a_method_read_through_a_property_that_raises_is_refused(name):
    """`to_learn` or `to_apply` a property raising ValueError: the step's
    own error, naming it, its position and the method, the error its cause;
    never read as a step that learns nothing. Break: nanobind's getattr
    default: the step learns nothing and applies unchanged."""
    raised = ValueError("no method today")
    error = assert_refused(
        learn_second(method_property(name, raised), numbers()),
        step="step",
        position=2,
        says=name,
    )
    assert error.__cause__ is raised


@pytest.mark.parametrize("name", ["to_learn", "to_apply"])
def test_a_method_read_through_a_property_raising_the_interrupt_raises_it(name):
    """`to_learn` or `to_apply` a property raising KeyboardInterrupt: the
    interrupt, as raised. Break: the getattr default swallows it."""
    raised = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt) as caught:
        learn_second(method_property(name, raised), numbers())()
    assert caught.value is raised


@pytest.mark.parametrize(
    "raised",
    [ValueError("no name"), KeyboardInterrupt()],
    ids=["ValueError", "interrupt"],
)
def test_default_name_read_through_a_property_that_raises_passes_it_through(raised):
    """`default_name` a property that raises: what it raised reaches the
    caller unchanged, as a `default_name()` that raises does (the step has
    no name to give). Break: the getattr default names the step "step"."""
    cls = method_property("default_name", raised)
    with pytest.raises(type(raised)) as caught:
        learn_second(cls, numbers())()
    assert caught.value is raised


def test_learned_values_read_through_an_attribute_hook_that_raises_is_refused():
    """A step whose `__getattribute__` raises ValueError when sqlearn reads
    what it learned: the step's own error, naming it, the error its cause;
    never "has not learned yet". Break: the getattr default: "not
    learned"."""

    class Hooked(Top):
        armed = False

        def __getattribute__(self, attribute):
            if attribute == "_sqlearn_learned" and object.__getattribute__(
                self, "armed"
            ):
                raise ValueError("hooked")
            return object.__getattribute__(self, attribute)

    source = numbers()
    step = Hooked()
    step.learn(source)
    step.armed = True
    error = assert_refused(lambda: step.apply(source), step="step", position=1)
    assert isinstance(error.__cause__, ValueError)
