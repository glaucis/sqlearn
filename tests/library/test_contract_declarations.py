"""The step contract's declarations under every input (#126, group A):
`static`, `dynamic`, `creates`, `keeps_inputs` and `copies_inputs` given as
any value, read through properties, mocks and inheritance, and changed
after `learn`. Each case ends in the step-by-step answer, a refusal naming
the step and its position, or the user's own interrupt (#126's rule).
"""

from collections.abc import Callable
from typing import ClassVar

import duckdb
import numpy as np
import pytest
from duckdb import sqltypes

import sqlearn as sq
from tests.library._contract import (
    assert_refused,
    assert_step_by_step,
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
    """Static: subtract each column's largest value. Its answer is the same
    whichever kind it is learned as, so only its kind tells a declaration."""

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top."""
        return x - learned.top


class Seen(sq.Step):
    """Learns how many values each column holds and passes it through: a
    reader of any type, after a step whose outputs are checked."""

    def to_learn(self, x):
        """The count."""
        return {"n": sq.agg.count(x)}

    def to_apply(self, x, learned):
        """The column unchanged."""
        return x


def declared(attribute: str, value: object, base: type = Top) -> type:
    """Return a subclass of `base` declaring `attribute = value`."""
    return type(f"{base.__name__}_{attribute}", (base,), {attribute: value})


def kind(step: sq.Step, source: str) -> str:
    """Return the kind the planner gives `step` over `source`."""
    found = engine._step_kind(step, source)
    assert isinstance(found, str)
    return found


# ASSUMPTION: a declaration is read by its truth, as Python's `if` reads it
# (the old `classify`): any truthy value is true, any falsy one but None
# false; None is no declaration. `static` false declares the step dynamic;
# `dynamic` false declares nothing, so the step is inspected (Top is static).
TRUTHS = [
    (True, True),
    (False, False),
    (None, None),
    (1, True),
    (0, False),
    ("yes", True),
    ("", False),
    (np.True_, True),
    (np.bool_(False), False),
]


@pytest.mark.parametrize(("value", "truth"), TRUTHS, ids=[repr(v) for v, _ in TRUTHS])
@pytest.mark.parametrize("attribute", ["static", "dynamic"])
def test_a_kind_declared_as_any_value_is_read_by_its_truth(attribute, value, truth):
    """`static` or `dynamic` as a bool, None, a number, text or numpy's bool:
    the kind follows its truth, and the chain gives the step-by-step answer.
    Break: read `static = 0` as no declaration: the step is inspected
    static."""
    source = numbers()
    cls = declared(attribute, value)
    if attribute == "static":
        expected = {True: "static", False: "dynamic", None: "static"}[truth]
    else:
        expected = {True: "dynamic", False: "static", None: "static"}[truth]
    assert kind(cls(), source) == expected
    assert_step_by_step(lambda: [sq.scale.standard(), cls()], source)


class Unanswerable:
    """A value whose truth raises, as a numpy array of two values does."""

    def __bool__(self):
        """Raise."""
        raise ValueError("the truth of this value is ambiguous")


@pytest.mark.parametrize(
    "attribute", ["static", "dynamic", "keeps_inputs", "copies_inputs"]
)
def test_a_declaration_whose_truth_raises_is_refused_naming_the_step(attribute):
    """A declaration whose `bool()` raises is the step's own mistake: a
    refusal naming the step and its place in the chain, never an internal
    error. Break: let the ValueError through unnamed."""
    source = numbers()
    cls = declared(attribute, Unanswerable())
    error = assert_refused(
        lambda: engine.chain_learn([sq.scale.standard(), cls()], source),
        step="step",
        position=2,
    )
    assert attribute in str(error)


class Flipping(sq.Step):
    """`static` read as false and true in turn, one read after another; its
    answer depends on its kind: a dynamic step gets the top as a float and
    adds 100, a static one gets an expression and adds nothing."""

    reads: ClassVar[int] = 0

    @property
    def static(self):
        """False on the first read, true on the next, and so on."""
        type(self).reads += 1
        return type(self).reads % 2 == 0

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top, plus 100 when the top is a float."""
        extra = 100.0 if isinstance(learned.top, float) else 0.0
        return x - learned.top + sq.fn.const(extra)


def test_a_declaration_changing_on_each_read_applies_the_kind_it_learned_as():
    """A property giving another kind each time it is read: the step learns
    as the kind its first read gives (`static = False`, dynamic: +100), and
    `apply`, though its declaration now reads otherwise, uses the kind it
    learned as (frozen at learn), every time. Break: read the kind again at
    apply and write the values in as the other kind: +0."""
    source = numbers()
    Flipping.reads = 0
    step = Flipping()
    engine.chain_learn([step], source)
    expected = [(98.0, 80.0), (100.0, 100.0)]
    assert relation(step.apply(source)).fetchall() == expected
    assert relation(step.apply(source)).fetchall() == expected


class Raising(Top):
    """A declaration that raises when read."""

    error: ClassVar[type[BaseException]] = ValueError

    @property
    def static(self):
        """Raise."""
        raise type(self).error("not today")


def test_a_declaration_raising_is_refused_naming_the_step():
    """A `static` property raising ValueError is the step's own mistake: a
    refusal naming the step and its position, the error its cause; never
    read silently as no declaration. Break: Python's getattr default taken
    for any error: the step is inspected and learns."""
    source = numbers()
    error = assert_refused(
        lambda: engine.chain_learn([sq.scale.standard(), Raising()], source),
        step="step",
        position=2,
        says="static",
    )
    assert isinstance(error.__cause__, ValueError)


@pytest.mark.parametrize("stop", [KeyboardInterrupt, SystemExit, MemoryError])
def test_a_declaration_raising_the_users_interrupt_raises_it(stop):
    """A declaration raising KeyboardInterrupt, SystemExit or MemoryError
    stops the learn with exactly that, as the user raised it. Break: read
    any error as no declaration: the interrupt is swallowed and the step
    learns."""
    source = numbers()
    cls = type("Stopping", (Raising,), {"error": stop})
    with pytest.raises(stop):
        engine.chain_learn([sq.scale.standard(), cls()], source)


class Mock(Top):
    """A mock: `__getattr__` answers every name it is asked."""

    answer: ClassVar[object] = 1

    def __getattr__(self, name):
        """Answer anything."""
        if name.startswith("__"):
            raise AttributeError(name)
        return type(self).answer


def test_a_mock_answering_every_name_is_refused_on_its_creates():
    """A mock answers `creates` with 1, no type: a refusal naming the step,
    its position and `creates`. Break: leave the refusal at position 0,
    as a declaration read while the step is wrapped was."""
    source = numbers()
    error = assert_refused(
        lambda: engine.chain_learn([sq.scale.standard(), Mock()], source),
        step="step",
        position=2,
        says="creates",
    )
    assert str(error).startswith("step (step 2): Mock.creates is an int"), error


def test_a_mock_answering_none_declares_nothing():
    """A mock answering None to every name declares nothing: it is
    inspected and gives the step-by-step answer. Break: read None as false:
    `static = None` declares the step dynamic."""
    source = numbers()
    cls = type("Mock", (Mock,), {"answer": None})
    assert kind(cls(), source) == "static"
    assert_step_by_step(lambda: [sq.scale.standard(), cls()], source)


class Named(sq.Step):
    """Names its output by the learned top: dynamic in truth."""

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """`<column>_t<top>`."""
        return {f"t{int(learned.top)}": x - learned.top}


def test_dynamic_false_alone_declares_nothing():
    """`dynamic = False` alone declares nothing: a step naming its output
    by a learned value is still found dynamic and learns right.
    ASSUMPTION: `dynamic = False` is not `static = True` (the old
    `classify`). Break: read it as static: the step is refused as a
    declared static step that needs its values."""
    source = numbers()
    cls = declared("dynamic", False, Named)
    assert kind(cls(), source) == "dynamic"
    assert_step_by_step(lambda: [cls(), Seen()], source)


def test_static_false_alone_declares_the_step_dynamic():
    """`static = False` alone declares the step dynamic, so its `to_apply`
    gets Python values: a static step written for them still gives the
    step-by-step answer. Break: read it as no declaration: Top is
    inspected static."""
    source = numbers()
    cls = declared("static", False)
    assert kind(cls(), source) == "dynamic"
    assert_step_by_step(lambda: [cls(), sq.scale.standard()], source)


@pytest.mark.parametrize(
    ("attribute", "value"),
    [("static", True), ("dynamic", True), ("static", False), ("dynamic", False)],
)
@pytest.mark.parametrize("base", [Top, Named])
def test_a_declaration_set_on_the_instance_after_learn_changes_no_apply(
    base, attribute, value
):
    """A declaration set on the instance after `learn` and before `apply`:
    `apply` uses the kind the step learned as and gives what it learned to
    give. Break: read the instance's declaration at apply and write the
    values in as its kind."""
    source = numbers()
    step = base().learn(source)
    before = relation(step.apply(source))
    expected = (before.columns, before.fetchall())
    setattr(step, attribute, value)
    after = relation(step.apply(source))
    assert (after.columns, after.fetchall()) == expected


class StaticParent(Top):
    """Declares static."""

    static = True


class DynamicParent(Top):
    """Declares dynamic."""

    dynamic = True


class NotStaticParent(Top):
    """Declares `static = False`: dynamic."""

    static = False


class Inherits(StaticParent):
    """Inherits `static = True`."""


class Overrides(StaticParent):
    """Overrides `static = True` with False."""

    static = False


class StaticFirst(StaticParent, NotStaticParent):
    """Two bases, `static` True first in the MRO."""


class NotStaticFirst(NotStaticParent, StaticParent):
    """Two bases, `static` False first in the MRO."""


@pytest.mark.parametrize(
    ("cls", "expected"),
    [
        (Inherits, "static"),
        (Overrides, "dynamic"),
        (StaticFirst, "static"),
        (NotStaticFirst, "dynamic"),
    ],
    ids=lambda v: getattr(v, "__name__", v),
)
def test_a_declaration_is_read_as_python_finds_it_through_the_classes(cls, expected):
    """Inherited, overridden by a subclass, or given by two bases: the
    declaration is the one Python's attribute lookup finds (the MRO's
    first). ASSUMPTION: no merging of two bases' declarations. Break:
    read the instance's own dict only: nothing is declared."""
    source = numbers()
    assert kind(cls(), source) == expected
    assert_step_by_step(lambda: [sq.scale.standard(), cls()], source)


class BothFromTwoBases(StaticParent, DynamicParent):
    """`static` from one base and `dynamic` from the other: both true."""


def test_both_kinds_from_two_bases_are_refused():
    """A class given `static` by one base and `dynamic` by another declares
    both: refused, naming the step and its position. Break: let `dynamic`
    win silently."""
    source = numbers()
    assert_refused(
        lambda: engine.chain_learn([sq.scale.standard(), BothFromTwoBases()], source),
        step="step",
        position=2,
        says="declares both static=True and dynamic=True",
    )


class Making(sq.Step):
    """Dynamic: one output named by the learned top, of the type `make`
    gives; `creates` set per class."""

    dynamic = True
    make: ClassVar[Callable[[duckdb.Expression], duckdb.Expression]]

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """`<column>_t<top>`, made by `make`."""
        return {f"t{int(learned.top)}": type(self).make(x)}


# Each type `creates` may name, as DuckDB writes it and as a user may, and
# the SQL turning a DOUBLE column into it.
TYPES = [
    ("INTEGER", "CAST({x} AS INTEGER)"),
    ("integer", "CAST({x} AS INTEGER)"),
    ("INT", "CAST({x} AS INTEGER)"),
    ("DECIMAL(38,10)", "CAST({x} AS DECIMAL(38,10))"),
    ("STRUCT(a INT)", "{{'a': CAST({x} AS INTEGER)}}"),
    ("INTEGER[]", "[CAST({x} AS INTEGER)]"),
    ("MAP(VARCHAR, INTEGER)", "MAP {{'k': CAST({x} AS INTEGER)}}"),
    (sqltypes.DOUBLE, "{x}"),
]


@pytest.mark.parametrize(("creates", "sql"), TYPES, ids=[str(t) for t, _ in TYPES])
def test_creates_naming_the_type_made_learns_step_by_step(creates, sql):
    """`creates` as a DuckDB type or any name DuckDB reads as it (case,
    aliases, DECIMAL's width, STRUCT, LIST, MAP), on a step making exactly
    that type, read by a later step: the step-by-step answer. Break: compare
    the names as text: "INT" is refused against INTEGER."""
    source = numbers()

    def make_it(x):
        return duckdb.SQLExpression(sql.format(x=str(x)))

    cls = type("Making", (Making,), {"creates": creates, "make": staticmethod(make_it)})
    assert_step_by_step(lambda: [cls(), Seen()], source)


def test_creates_naming_another_type_is_refused():
    """`creates = "VARCHAR"` on a step making INTEGER, read by a later
    step: refused, naming the step, its position and the column (G3).
    Break: trust `creates`."""
    source = numbers()
    cls = type(
        "Making",
        (Making,),
        {
            "creates": "VARCHAR",
            "make": staticmethod(lambda x: x.cast(sqltypes.INTEGER)),
        },
    )
    assert_refused(
        lambda: engine.chain_learn([sq.scale.standard(), cls(), Seen()], source),
        step="step",
        position=2,
        says=(
            "made the column 'a_t1' of type INTEGER, but declares that it creates "
            "VARCHAR"
        ),
    )


@pytest.mark.parametrize(
    "creates",
    ["nonsense", "", "INTEGER; DROP TABLE d", int, np.dtype("int32"), 5, b"INTEGER"],
    ids=["unknown name", "empty", "two statements", "int", "numpy dtype", "5", "bytes"],
)
@pytest.mark.parametrize("base", [Making, Top], ids=["dynamic", "static"])
def test_creates_naming_no_duckdb_type_is_refused(base, creates):
    """`creates` naming no type DuckDB has, or not a type at all (Python's
    `int`, a numpy dtype, a number, bytes), on a dynamic or a static step:
    refused, naming the step, its position and `creates`. ASSUMPTION: a
    static step's `creates` is checked as a type too, though the planner
    ignores it. Break: skip `creates` on a static step."""
    source = numbers()
    cls = type(base.__name__, (base,), {"creates": creates})
    assert_refused(
        lambda: engine.chain_learn([sq.scale.standard(), cls()], source),
        step="step",
        position=2,
        says="creates",
    )


def test_creates_on_a_static_step_is_ignored():
    """A valid `creates` on a step declared static says nothing the planner
    uses: the step-by-step answer. ASSUMPTION: ignored, not refused. Break:
    check a static step's outputs against it: Top makes DOUBLE, not
    VARCHAR."""
    source = numbers()
    cls = type("Top", (Top,), {"static": True, "creates": "VARCHAR"})
    assert_step_by_step(lambda: [cls(), Seen()], source)


class WritesBack(sq.Step):
    """Dynamic: writes each column back under its own name, shifted by its
    top, and adds a flag named by it; `keeps_inputs` set per class."""

    dynamic = True
    creates = "DOUBLE"

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column shifted, and `<column>_t<top>`."""
        return {"": x - learned.top, f"t{int(learned.top)}": x * 0.0}


@pytest.mark.parametrize(
    "value",
    [True, 1, "yes", np.True_, [1]],
    ids=["True", "1", "yes", "np.True_", "[1]"],
)
def test_keeps_inputs_given_any_true_value_is_read_as_true(value):
    """`keeps_inputs` as any truthy value on a step that writes its inputs
    back, read by a later step: the step-by-step answer. ASSUMPTION: read
    by its truth, as `static`. Break: require a bool: "yes" is refused."""
    source = numbers()
    cls = type("WritesBack", (WritesBack,), {"keeps_inputs": value})
    assert_step_by_step(lambda: [cls(), Seen()], source)


@pytest.mark.parametrize("value", [False, 0, ""], ids=["False", "0", "empty"])
def test_keeps_inputs_given_any_false_value_on_a_step_writing_back_is_refused(value):
    """`keeps_inputs` as any falsy value but None is a statement: a step
    writing its inputs back is refused, naming it and its position (G4).
    Break: read 0 as unset: the written-back column counts as created."""
    source = numbers()
    cls = type("WritesBack", (WritesBack,), {"keeps_inputs": value})
    assert_refused(
        lambda: engine.chain_learn([sq.scale.standard(), cls(), Seen()], source),
        step="step",
        position=2,
        says="writes the column 'a' back under its own name, but declares keeps_inputs",
    )


class Copies(sq.Step):
    """Dynamic: one flag named by the learned top; with `keep`, a copy of the
    column beside it."""

    dynamic = True
    creates = "DOUBLE"

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """`<column>_t<top>`."""
        return {f"t{int(learned.top)}": x * 0.0}


@pytest.mark.parametrize("value", [True, 1, "yes"], ids=["True", "1", "yes"])
def test_copies_inputs_without_keep_is_ignored(value):
    """`copies_inputs` true on a step without `keep`: the planner ignores
    it, and the chain gives the step-by-step answer (Task 2's ruling).
    Break: check it without `keep`: no copy is made, so it is refused."""
    source = numbers()
    cls = type("Copies", (Copies,), {"copies_inputs": value})
    assert_step_by_step(lambda: [cls(), Seen()], source)


@pytest.mark.parametrize(
    ("attribute", "value"),
    [("keeps_inputs", True), ("keeps_inputs", False), ("copies_inputs", True)],
)
def test_keeps_or_copies_inputs_on_a_static_step_is_ignored(attribute, value):
    """`keeps_inputs` or `copies_inputs` on a step planned static says
    nothing the planner uses: the step-by-step answer, `keep` or not.
    ASSUMPTION: ignored, not refused. Break: check a static step against
    them: Top writes its column back under `keeps_inputs = False`."""
    source = numbers()
    cls = type("Top", (Top,), {"static": True, attribute: value})
    assert_step_by_step(lambda: [cls(), Seen()], source)
    assert_step_by_step(lambda: [cls(keep=True), Seen()], source)


class Ticking(sq.Step):
    """Declared dynamic, the column less its top plus a constant that
    changes on every call: no deterministic code, its learned value read."""

    dynamic = True
    calls = 0

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """x - top + the calls so far, mod 2."""
        type(self).calls += 1
        return x - learned.top + sq.fn.const(float(type(self).calls % 2))


def test_a_step_declared_dynamic_answering_its_stand_ins_differently_is_refused():
    """A step declared dynamic is asked the inspection's references twice
    once per class and settings (#126, the controller's ruling of Task 9):
    two answers to one set are no deterministic code, refused naming the
    step and its position. Break: trust `dynamic = True` unasked: learn
    keeps the first real answer, silently."""
    assert_refused(
        lambda: engine.chain_learn([sq.scale.standard(), Ticking()], numbers()),
        step="step",
        position=2,
        says="gave two different answers from its to_apply() to the same learned",
    )


class Counted(sq.Step):
    """Declared dynamic and deterministic: the column less its top, its
    `to_apply` calls counted."""

    dynamic = True
    calls = 0

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """x - top."""
        type(self).calls += 1
        return x - learned.top


def test_a_step_declared_dynamic_is_asked_its_stand_ins_once_per_class_and_settings():
    """The repeat runs once per class and settings, remembered: the first
    learn asks the references twice and the real values once a column
    (2 + 2 calls over two columns), a second learn the real values alone
    (2). Break: ask on every learn: 4 calls the second time."""
    source = numbers()
    Counted.calls = 0
    engine.chain_learn([Counted()], source)
    assert Counted.calls == 4
    Counted.calls = 0
    engine.chain_learn([Counted()], source)
    assert Counted.calls == 2
    assert_step_by_step(lambda: [Counted()], source)


class RaisingOnStandIns(sq.Step):
    """Declared dynamic, needing a Python number: raises on every
    stand-in (an expression), answers on the real values."""

    dynamic = True

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """x - float(top)."""
        return x - sq.fn.const(float(learned.top))


def test_a_step_declared_dynamic_raising_on_every_stand_in_learns_step_by_step():
    """Two raises to one set are one answer (Task 4's ruling): a dynamic
    step needing Python values is not refused. Break: read a raise as
    nondeterminism: refused."""
    assert_step_by_step(lambda: [RaisingOnStandIns(), sq.scale.standard()], numbers())


class FailsTheRepeatOnce(sq.Step):
    """Declared dynamic and ticking; its `to_learn` raises on its second
    call alone, so the repeat checks nothing.

    Keyed on the call's order, not on the stand-ins: `to_learn` is given
    the column alone, the same for learning and for the repeat, so nothing
    tells them apart. The order holds: a step declared dynamic is not
    inspected, so learning's own call on its one column is the first, and
    the repeat, made just before its first `to_apply` with real values, the
    second; the test pins both counts."""

    dynamic = True
    learns = 0
    calls = 0

    def to_learn(self, x):
        """The largest value; a ValueError on the second call."""
        type(self).learns += 1
        if type(self).learns == 2:
            raise ValueError("once")
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """x - top + the calls so far, mod 2."""
        type(self).calls += 1
        return x - learned.top + sq.fn.const(float(type(self).calls % 2))


def test_a_repeat_that_checked_nothing_is_not_remembered():
    """A repeat whose `to_learn` failed checked nothing, so it is not
    remembered: the next learn of the same class and settings asks again,
    and the ticking is refused. Break: remember every repeat: the second
    learn is frozen at its first answer, silently."""
    source = numbers()
    FailsTheRepeatOnce.learns = FailsTheRepeatOnce.calls = 0
    engine.chain_learn([FailsTheRepeatOnce(["a"])], source)
    # Learning's call and the repeat's, which raised; then one real answer.
    assert (FailsTheRepeatOnce.learns, FailsTheRepeatOnce.calls) == (2, 1)
    assert_refused(
        lambda: engine.chain_learn([FailsTheRepeatOnce(["a"])], source),
        step="step",
        position=1,
        says="gave two different answers from its to_apply() to the same learned",
    )
