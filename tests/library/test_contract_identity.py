"""The step contract's identity and the memory of inspections (#126, group
F): classes of one name, settings that print alike, print nothing, print a
megabyte or hold NaN, settings changed in place or held under another name,
every shape of `__init__`, a session reset between learn and apply or from
another thread, and many classes. Each case ends in the step-by-step answer,
a refusal naming the step and its position, or the user's own interrupt
(#126's rule).
"""

import threading
import types
from typing import ClassVar

import pytest

import sqlearn as sq
from tests.library._contract import (
    assert_step_by_step,
    engine,
    fresh_session,  # noqa: F401 - autouse fixture
    make,
    relation,
)


def numbers() -> str:
    """Write a table of two numbers and return its name."""
    return make(
        "d", "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE), (3.0, 30.0)) v(a, b)"
    )


# A class as a notebook cell defines it, run twice: its kind is the mode's.
CELL = """
class Cell(sq.Step):
    calls = 0

    def to_learn(self, x):
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        type(self).calls += 1
        if MODE == "one":
            return x - learned.top
        return {"lo": x - learned.top, "hi": x}
"""


def cell(mode: str, module: str) -> type:
    """Run `CELL` in a namespace named `module`, its kind set by `mode`, and
    return its class."""
    namespace = {"__name__": module, "sq": sq, "MODE": mode}
    exec(CELL, namespace)
    made = namespace["Cell"]
    assert isinstance(made, type)
    return made


def test_a_class_defined_again_under_its_name_is_inspected_again():
    """A notebook cell run again makes a class of the same module and
    qualified name: each has its own kind, and each learns step by step.
    Break: key the memory by module and qualified name alone: the second
    recalls the first's static and its outputs are never planned."""
    first, second = cell("one", "notebook"), cell("two", "notebook")
    assert (first.__module__, first.__qualname__) == (
        second.__module__,
        second.__qualname__,
    )
    source = numbers()
    assert engine._step_kind(first(["a"]), source) == "static"
    assert engine._step_kind(second(["a"]), source) == "dynamic"
    chain = assert_step_by_step(lambda: [first(["a"]), second(["b"])], source)
    assert relation(engine.chain_apply(chain, source)).fetchall() == [
        (-2.0, -20.0, 10.0),
        (0.0, 0.0, 30.0),
    ]


def test_two_classes_of_one_qualified_name_in_two_modules_are_two_identities():
    """`one.Cell` and `two.Cell`, made in two modules: each its own kind.
    The module and the class's creation number each separate them; the
    number alone would. Break: key by the qualified name alone, without the
    module or the number: the second recalls the first."""
    one = types.ModuleType("one")
    two = types.ModuleType("two")
    first, second = cell("one", one.__name__), cell("two", two.__name__)
    assert first.__qualname__ == second.__qualname__
    source = numbers()
    assert engine._step_kind(first(["a"]), source) == "static"
    assert engine._step_kind(second(["a"]), source) == "dynamic"


class Same:
    """A setting whose `repr` is one constant, whatever it holds."""

    def __init__(self, mode: str) -> None:
        self.mode = mode

    def __repr__(self) -> str:
        """The same text for every mode."""
        return "Same()"


class Unprintable:
    """A setting whose `repr` raises."""

    def __repr__(self) -> str:
        """Refuse to print."""
        raise ValueError("no repr")


class Chosen(sq.Step):
    """A step whose kind its setting decides: `"one"` (or a setting holding
    it) applies one expression, anything else two outputs. It counts its
    `to_apply` calls."""

    calls: ClassVar[int] = 0

    def __init__(self, cols=None, *, mode=None):
        super().__init__(cols)
        self.mode = mode

    def chosen(self) -> object:
        """The mode, read through a setting that holds one."""
        return getattr(self.mode, "mode", self.mode)

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """One expression for "one", else two outputs."""
        type(self).calls += 1
        mode = self.chosen()
        if mode == "one" or (isinstance(mode, list) and mode[0] == "one"):
            return x - learned.top
        return {"lo": x - learned.top, "hi": x}


def calls_of(step: Chosen, source: str) -> tuple[str, int]:
    """Return a step's kind and how many `to_apply` calls finding it took."""
    before = Chosen.calls
    kind = str(engine._step_kind(step, source))
    return kind, Chosen.calls - before


def test_settings_printing_alike_give_each_step_its_own_kind():
    """G2: two settings printing one text are no shared identity: each step
    is inspected and gets its own kind, every time. Break: key by `repr`:
    the second recalls the first's static."""
    source = numbers()
    for _ in range(2):
        assert engine._step_kind(Chosen(["a"], mode=Same("one")), source) == "static"
        assert engine._step_kind(Chosen(["a"], mode=Same("two")), source) == "dynamic"
    assert_step_by_step(lambda: [Chosen(["a"], mode=Same("two"))], source)


def test_a_setting_whose_repr_raises_is_inspected_each_time_and_learns():
    """A setting whose `repr` raises has no identity: no error from the
    identity, an inspection each time, and the step-by-step answer.
    ASSUMPTION: `repr(step)` raises the setting's own error, as Python's
    `repr` of anything holding it does. Break: read the identity by `repr`:
    the ValueError reaches the user from `learn`."""
    source = numbers()
    first = calls_of(Chosen(["a"], mode=Unprintable()), source)
    second = calls_of(Chosen(["a"], mode=Unprintable()), source)
    assert first[0] == second[0] == "dynamic"
    assert first[1] > 0
    assert second[1] == first[1]
    assert_step_by_step(lambda: [Chosen(["a"], mode=Unprintable())], source)
    with pytest.raises(ValueError, match="no repr"):
        repr(Chosen(["a"], mode=Unprintable()))


@pytest.mark.parametrize(
    "setting",
    [
        pytest.param("x" * 1_000_000, id="1 MB of text"),
        pytest.param(float("nan"), id="NaN"),
    ],
)
def test_a_plain_setting_of_any_size_or_nan_is_remembered(setting):
    """A plain setting a megabyte long, or NaN, is an identity: the second
    step of equal settings is answered from memory, with no call, and the
    step learns step by step. ASSUMPTION: every NaN setting is one
    identity (Task 1's ruling). Break: no identity for NaN (`nan != nan`)
    or a long text: the second is inspected again."""
    source = numbers()
    first = calls_of(Chosen(["a"], mode=setting), source)
    second = calls_of(Chosen(["a"], mode=setting), source)
    assert first == ("dynamic", first[1])
    assert first[1] > 0
    assert second == ("dynamic", 0)
    assert_step_by_step(lambda: [Chosen(["a"], mode=setting)], source)


def test_a_list_setting_changed_in_place_between_learns_is_inspected_again():
    """A list setting changed in place after a learn is a new identity: the
    next learn inspects it again and learns as the list now says, two
    outputs. Break: keep the identity read at the first learn: the second
    learn recalls static and applies one expression."""
    source = numbers()
    modes = ["one"]
    step = Chosen(["a"], mode=modes)
    step.learn(source)
    assert relation(step.apply(source)).columns == ["a", "b"]
    modes[0] = "two"
    assert engine._step_kind(step, source) == "dynamic"
    step.learn(source)
    out = relation(step.apply(source))
    assert out.columns == ["a_lo", "a_hi", "b"]
    assert out.fetchall() == [(-2.0, 1.0, 10.0), (0.0, 3.0, 30.0)]


def test_cols_changed_in_place_between_learns_learns_the_new_columns():
    """`cols` changed in place after a learn: the next learn reads the
    columns it now names. Break: keep the columns read at the first learn:
    `b` passes unchanged."""
    source = numbers()
    cols = ["a"]
    step = Chosen(cols, mode="one")
    step.learn(source)
    cols.append("b")
    step.learn(source)
    assert relation(step.apply(source)).fetchall() == [(-2.0, -20.0), (0.0, 0.0)]


class Hidden(sq.Step):
    """A step keeping its setting under another name than its parameter's,
    whose kind the setting decides."""

    def __init__(self, cols=None, *, mode="one"):
        super().__init__(cols)
        self._mode = mode

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """One expression for "one", else two outputs."""
        if self._mode == "one":
            return x - learned.top
        return {"lo": x - learned.top, "hi": x}


def test_a_setting_held_under_another_name_gives_each_step_its_own_kind():
    """A setting not held under its parameter's name cannot key the answer:
    each step gets its own kind, and learns step by step (pinned in Part
    3). Break: key by the parameter's default: "two" recalls "one"."""
    source = numbers()
    assert engine._step_kind(Hidden(["a"]), source) == "static"
    assert engine._step_kind(Hidden(["a"], mode="two"), source) == "dynamic"
    assert_step_by_step(lambda: [Hidden(["a"]), Hidden(["b"], mode="two")], source)


class Positional(sq.Step):
    """`__init__` with a positional-only setting; every class of the shapes
    below counts its `to_apply` calls here."""

    calls: ClassVar[int] = 0

    def __init__(self, mode, /, cols=None):
        super().__init__(cols)
        self.mode = mode

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """One expression for "one", else two outputs."""
        Positional.calls += 1
        if self.mode == "one":
            return x - learned.top
        return {"lo": x - learned.top, "hi": x}


class Keyword(Positional):
    """`__init__` with a keyword-only setting."""

    def __init__(self, cols=None, *, mode):
        super().__init__(mode, cols)


class Starred(Positional):
    """`__init__` taking its setting through `*args`."""

    def __init__(self, *args):
        super().__init__(args[0], ["a"])


class Gathered(Positional):
    """`__init__` taking its setting through `**kwargs`."""

    def __init__(self, cols=None, **kwargs):
        super().__init__(kwargs["mode"], cols)


SHAPES = {
    "positional-only": (lambda mode: Positional(mode, ["a"]), True),
    "keyword-only": (lambda mode: Keyword(["a"], mode=mode), True),
    "*args": (lambda mode: Starred(mode), False),
    "**kwargs": (lambda mode: Gathered(["a"], mode=mode), False),
}


@pytest.mark.parametrize("shape", list(SHAPES))
def test_every_shape_of_init_gives_each_setting_its_own_kind(shape):
    """Positional-only and keyword-only settings key the memory (the second
    step of a setting answered with no call); a setting through `*args` or
    `**kwargs` has no identity (inspected each time). Either way each step
    gets its own kind and learns step by step. Break: skip the starred
    parameters and key by the rest: "two" recalls "one"'s static."""
    made, remembered = SHAPES[shape]
    source = numbers()
    assert engine._step_kind(made("one"), source) == "static"
    assert engine._step_kind(made("two"), source) == "dynamic"
    assert engine._step_kind(made("one"), source) == "static"
    before = Positional.calls
    assert engine._step_kind(made("two"), source) == "dynamic"
    assert (Positional.calls == before) is remembered
    assert_step_by_step(lambda: [made("two")], source)


class NoSuper(sq.Step):
    """`__init__` that never calls `sq.Step.__init__`: no `cols`, `keep` or
    `suffix` on the instance."""

    def __init__(self, shift):
        self.shift = shift

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top, plus the shift."""
        return x - learned.top + self.shift


def test_a_step_never_calling_steps_init_reads_every_column():
    """A step whose `__init__` never calls `sq.Step`'s reads as one with
    no `cols`, no `keep` and no `suffix`: every column, step by step.
    ASSUMPTION: the settings `sq.Step.__init__` would set read as their
    defaults. Break: refuse a step with no `cols`."""
    source = numbers()
    chain = assert_step_by_step(lambda: [NoSuper(1)], source)
    assert relation(engine.chain_apply(chain, source)).fetchall() == [
        (-1.0, -19.0),
        (1.0, 1.0),
    ]


def test_a_learned_step_applies_after_the_session_is_reset():
    """A session reset between learn and apply: the learned step applies
    what it learned on the new session's data. ASSUMPTION: what a step
    learned lives on the step, not the session. Break: keep the learned
    trees in the session: "has not learned yet" after the reset."""
    source = numbers()
    step = Chosen(["a"], mode="one").learn(source)
    engine._reset_session()
    numbers()
    assert relation(step.apply("d")).fetchall() == [(-2.0, 10.0), (0.0, 30.0)]


class Resetting(sq.Step):
    """Declared dynamic: its first `to_learn` call signals it is running,
    then waits (the GIL released) for another thread's session reset to
    finish."""

    dynamic = True

    def __init__(self, cols, *, inside: threading.Event, reset: threading.Event):
        super().__init__(cols)
        self.inside = inside
        self.reset = reset

    def to_learn(self, x):
        """Signal, wait for the reset, then learn the largest value."""
        if not self.inside.is_set():
            self.inside.set()
            self.reset.wait(timeout=30)
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top."""
        return x - sq.fn.const(learned.top)


def test_a_session_reset_from_another_thread_during_a_learn_leaves_it_right():
    """Another thread resets the session while a step's `to_learn` runs: the
    learn ends on the connection it began on, with the step-by-step values,
    and the reset ends too. ASSUMPTION: a reset does not wait for a run in
    another thread; the run keeps its own connection. Break: the reset
    closes the run's connection under it: the learn fails or crashes."""
    source = numbers()
    inside, reset = threading.Event(), threading.Event()
    step = Resetting(["a"], inside=inside, reset=reset)
    outcome: dict[str, object] = {}

    def learner() -> None:
        try:
            step.learn(source)
            outcome["learn"] = step.learned.top
        except BaseException as error:  # noqa: BLE001 - shown after the join
            outcome["learn"] = error

    def resetter() -> None:
        try:
            inside.wait(timeout=30)
            engine._reset_session()
            outcome["reset"] = "done"
        except BaseException as error:  # noqa: BLE001 - shown after the join
            outcome["reset"] = error
        finally:
            reset.set()

    threads = [threading.Thread(target=learner), threading.Thread(target=resetter)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads), "a thread hangs"
    assert outcome == {"learn": {"a": 3.0}, "reset": "done"}
    data = engine._connection().sql("SELECT 5.0::DOUBLE AS a")
    assert relation(step.apply(data)).fetchall() == [(2.0,)]


def many_classes(count: int) -> None:
    """Inspect `count` distinct classes, then the first again: answered from
    memory, no call. ASSUMPTION (for ADR 0103): the memory of inspections is
    unbounded, nothing dropped."""
    source = engine._connection().sql("SELECT 1.0::DOUBLE AS a")
    calls = [0]

    def to_apply(self, x, learned):
        calls[0] += 1
        return x + 1

    made = [
        type(f"Many{at}", (sq.Step,), {"to_apply": to_apply}) for at in range(count)
    ]
    for cls in made:
        assert engine._step_kind(cls(), source) == "static"
    first = made[0]
    before = calls[0]
    assert engine._step_kind(first(), source) == "static"
    assert calls[0] == before


def test_two_thousand_classes_are_all_remembered():
    """2,000 distinct classes (by change): the first still remembered.
    Break: a memory bounded below 2,000 entries: the first asked again."""
    many_classes(2_000)


@pytest.mark.slow
def test_a_hundred_thousand_classes_are_all_remembered():
    """100,000 distinct classes (the full tier; about 30 s on the Mac): the
    first still remembered. Break: a memory bounded below 100,000 entries."""
    many_classes(100_000)
