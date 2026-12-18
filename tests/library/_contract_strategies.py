"""The grammar of users' steps for the step contract's generated tests
(#126): Hypothesis strategies drawing users' steps from #126's knobs
(declared, undeclared or lying; each `to_learn` and `to_apply` shape;
names and constants that depend on what is learned; raising on some
columns; not deterministic; changed after learn), mixed with sqlearn's own
steps in chains of 1 to 8, over data with group D's edge values; and the
judge holding every example to #126's rule.

A step is drawn as a `Spec`, plain data, so Hypothesis shrinks a failing
chain to its smallest and prints it; `build` makes the steps, each call
fresh objects.
"""

import faulthandler
import itertools
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from duckdb import sqltypes
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st

import sqlearn as sq
from sqlearn.errors import InternalError, SqlearnError, StepError
from tests.library import _contract as contract
from tests.library._contract import HANG_BOUND, assert_same_rows, engine, relation

# One example's bound: past it every thread's traceback goes to stderr and
# the process exits, so a hung example fails the target, named by its
# traceback. Re-armed at `HANG_BOUND` when the example ends.
EXAMPLE_BOUND = 60


def examples(count: int, *, derandomize: bool = False) -> settings:
    """Return the generated tests' settings: `count` examples, no deadline
    (each is bounded by `bounded`), the failing example's blob printed to
    replay it, and no example database (under Bazel's sandbox the checkout
    is read-only; a failure replays from its printed chain or blob)."""
    return settings(
        max_examples=count,
        derandomize=derandomize,
        database=None,
        deadline=None,
        print_blob=True,
        suppress_health_check=[HealthCheck.too_slow],
    )


# The calls of every ticking step, across the process: each call answers
# other than the last.
_TICKS = itertools.count()

# The tables written, numbered across the process.
_TABLES = itertools.count()

# The data's columns: two numbers and a category.
NUMBERS = ("a", "b")
CATEGORY = "c"

# Group D's edge values of a number: NULL, both zeros, NaN, both
# infinities, a huge value and ordinary ones.
EDGES: tuple[float | None, ...] = (
    None,
    0.0,
    -0.0,
    1.5,
    -2.0,
    3.0,
    1e300,
    math.nan,
    math.inf,
    -math.inf,
)
ORDINARY: tuple[float | None, ...] = (None, 0.0, -0.0, 1.5, -2.0, 3.0, 7.25)


# The user's steps' shapes.
LEARNS = ("max", "mean", "count", "two", "per column", "nothing")
# Shapes reading a learned value, and the two that need none.
APPLIES_READING = ("shift", "python", "branch", "named", "pair", "ticking")
APPLIES_PLAIN = ("identity", "doubled", "none", "number")
# How a step declares its kind: nothing, `static = True`, `dynamic = True`,
# or a dynamic step lying about the columns it makes.
DECLARED = ("none", "static", "dynamic", "creates lie", "keeps lie")
LIES = ("creates lie", "keeps lie")
# The shapes whose SQL depends on the values learned: a step of them is not
# static, whatever it declares.
VALUE_DEPENDENT = ("python", "branch", "named", "ticking")


@dataclass(frozen=True)
class Spec:
    """One step of a chain: a user's step's knobs, or a built-in step.

    `builtin` names a built-in step ("scale", "impute mean", "impute
    median", "indicator", "onehot"); empty for a user's step. `cols` is the
    one column a step reads, or None for every number reaching it.
    `declared` is one of `DECLARED`, `learns` of `LEARNS`, `applies` of
    `APPLIES_READING` or `APPLIES_PLAIN`.
    """

    builtin: str = ""
    cols: str | None = None
    declared: str = "none"
    learns: str = "max"
    applies: str = "shift"
    raise_on: str | None = None
    changes_after_learn: bool = False
    keep: bool = False

    @property
    def lies(self) -> bool:
        """Whether the step declares what its columns are not."""
        return self.declared in LIES

    @property
    def frozen_nondeterministic(self) -> bool:
        """Whether the step is not deterministic and nothing repeats a call
        to see it: a dynamic step ticking, declared so or found so. Learn
        keeps its first real answer (Task 5's ruling), so `apply` gives what
        learn froze, never the step-by-step oracle's own call.

        A step learning other names on other columns ("per column") raises
        on the inspection's stand-ins, whose column is named otherwise:
        two raises are one answer, so it is dynamic, never repeated (Task
        4's ruling), whatever it declares.
        """
        return self.applies == "ticking" and (
            self.declared in ("dynamic", *LIES) or self.learns == "per column"
        )


def _selector(cols: str | None) -> list[str] | sq.Selector:
    """Return what a step's `cols` is given: one name, or every number."""
    return [cols] if cols is not None else sq.cols.numeric()


class Grammar(sq.Step):
    """A user's step whose `to_learn` and `to_apply` are drawn from the
    grammar; every setting stored under its own name (its identity)."""

    def __init__(
        self,
        cols=None,
        *,
        learns: str = "max",
        applies: str = "shift",
        raise_on: str | None = None,
        offset: float = 0.0,
        keep: bool = False,
    ):
        super().__init__(cols, keep=keep)
        self.learns = learns
        self.applies = applies
        self.raise_on = raise_on
        self.offset = offset

    def to_learn(self, x):
        """The learned values the shape names; raising on `raise_on`."""
        if self.raise_on is not None and str(x) == f'"{self.raise_on}"':
            raise ValueError(f"the grammar's step refuses {self.raise_on}")
        if self.learns == "max":
            return {"top": sq.agg.max(x)}
        if self.learns == "mean":
            return {"top": sq.agg.mean(x)}
        if self.learns == "count":
            return {"top": sq.agg.count(x)}
        if self.learns == "two":
            return {"top": sq.agg.max(x), "low": sq.agg.min(x)}
        if self.learns == "per column":
            # Other names on each column: `top` on the first number alone.
            return {"top" if str(x) == f'"{NUMBERS[0]}"' else "other": sq.agg.max(x)}
        return {}

    def to_apply(self, x, learned):
        """The output the shape names."""
        shape = self.applies
        if shape == "identity":
            return x
        if shape == "doubled":
            return x * 2
        if shape == "none":
            return None
        if shape == "number":
            return 5
        top = learned.top
        if shape == "shift":
            return x - top + sq.fn.const(self.offset)
        if shape == "python":
            return x + sq.fn.const(float(top))
        if shape == "branch":
            return x if top > 0 else -x
        if shape == "named":
            return {f"above_{round(top)}": (x > sq.fn.const(top)).cast(sqltypes.DOUBLE)}
        if shape == "pair":
            return {"lo": x - top, "hi": x + top}
        # ticking: another constant on every call, a learned value read.
        return x - top + sq.fn.const(float(next(_TICKS) % 2))


class StaticGrammar(Grammar):
    """Declared static."""

    static = True


class DynamicGrammar(Grammar):
    """Declared dynamic."""

    dynamic = True


class CreatesLie(Grammar):
    """Declared dynamic, creating VARCHAR columns it never makes text."""

    dynamic = True
    creates = "VARCHAR"


class KeepsLie(Grammar):
    """Declared dynamic, keeping no input under its own name, whatever it
    writes back."""

    dynamic = True
    keeps_inputs = False


_CLASSES: dict[str, type[Grammar]] = {
    "none": Grammar,
    "static": StaticGrammar,
    "dynamic": DynamicGrammar,
    "creates lie": CreatesLie,
    "keeps lie": KeepsLie,
}


def make_step(spec: Spec) -> object:
    """Return a fresh step of `spec`."""
    cols = _selector(spec.cols)
    if spec.builtin == "scale":
        return sq.scale.standard(cols=cols)
    if spec.builtin == "impute mean":
        return sq.impute.mean(cols=cols)
    if spec.builtin == "impute median":
        return sq.impute.median(cols=cols)
    if spec.builtin == "indicator":
        return sq.impute.indicator(cols=cols)
    if spec.builtin == "onehot":
        return sq.encode.onehot(cols=cols)
    return _CLASSES[spec.declared](
        cols,
        learns=spec.learns,
        applies=spec.applies,
        raise_on=spec.raise_on,
        keep=spec.keep,
    )


def build(specs: Sequence[Spec]) -> list[Any]:
    """Return a fresh chain of `specs`."""
    return [make_step(spec) for spec in specs]


# The strategies.

BUILTINS = ("scale", "impute mean", "impute median", "indicator", "onehot")


@st.composite
def user_specs(draw: st.DrawFn, *, lying: bool = True) -> Spec:
    """Draw a user's step from #126's knobs; with `lying` false, every
    declaration true."""
    learns = draw(st.sampled_from(LEARNS))
    # What a step returns that is no output, once in eight draws.
    garbage = draw(st.integers(0, 7)) == 0
    plain = APPLIES_PLAIN[2:] if garbage else APPLIES_PLAIN[:2]
    shapes = plain if learns == "nothing" or garbage else APPLIES_READING + plain
    applies = draw(st.sampled_from(shapes))
    # The honest declarations three times as often as the lies.
    honest = DECLARED[:3] * 2
    declared = draw(st.sampled_from(honest + LIES if lying else honest))
    if not lying and declared == "static" and applies in VALUE_DEPENDENT:
        # Honest: such a step is not static.
        declared = "none"
    return Spec(
        cols=draw(st.sampled_from((None, *NUMBERS))),
        declared=declared,
        learns=learns,
        applies=applies,
        raise_on=draw(st.sampled_from((None,) * 6 + NUMBERS)),
        changes_after_learn=draw(st.booleans()),
        keep=draw(st.sampled_from((False, False, True))),
    )


@st.composite
def builtin_specs(draw: st.DrawFn) -> Spec:
    """Draw a built-in step over one number or every number; the encoder
    over the category."""
    builtin = draw(st.sampled_from(BUILTINS))
    if builtin == "onehot":
        return Spec(builtin=builtin, cols=CATEGORY)
    return Spec(builtin=builtin, cols=draw(st.sampled_from((None, *NUMBERS))))


def chains(*, min_size: int = 1, max_size: int = 8) -> st.SearchStrategy[list[Spec]]:
    """Users' steps mixed with built-in ones, users' steps twice as often."""
    one = st.one_of(user_specs(), user_specs(), builtin_specs())
    return st.lists(one, min_size=min_size, max_size=max_size)


Row = tuple[float | None, float | None, str | None]


def rows(
    values: Sequence[float | None] = EDGES, *, min_size: int = 0
) -> st.SearchStrategy[list[Row]]:
    """`min_size` to five rows of two numbers drawn from `values` and a
    category."""
    number = st.sampled_from(values)
    category = st.sampled_from(("x", "y", None))
    return st.lists(st.tuples(number, number, category), min_size=min_size, max_size=5)


def data() -> st.SearchStrategy[list[Row]]:
    """Group D's data: two to five ordinary rows as often as rows of edge
    values, zero rows, one row, all NULL, NaN and the infinities among
    them; ordinary data lets a chain go past its first refusal."""
    return st.one_of(rows(ORDINARY, min_size=2), rows(EDGES))


def _literal(value: object) -> str:
    """Return a value's SQL literal, typed as its column."""
    if value is None:
        return "NULL"
    if isinstance(value, float):
        return f"'{value!r}'::DOUBLE"
    return f"'{value}'"


def write(data: Sequence[Row], names: Sequence[str] = (*NUMBERS, CATEGORY)) -> str:
    """Write `data` to a new table, columns `names` (DOUBLE, DOUBLE,
    VARCHAR), and return the table's name."""
    table = f"g_{next(_TABLES)}"
    quoted = ['"' + name.replace('"', '""') + '"' for name in names]
    con = engine._connection()
    con.execute(
        f'CREATE TABLE "{table}" '
        f"({quoted[0]} DOUBLE, {quoted[1]} DOUBLE, {quoted[2]} VARCHAR)"
    )
    for row in data:
        con.execute(f'INSERT INTO "{table}" VALUES ({", ".join(map(_literal, row))})')
    return table


# The judge.


@dataclass
class Outcome:
    """How a chain ended: its steps, and either its output's columns and
    rows or the refusal and the position it named (None when it named
    none)."""

    steps: list[Any]
    columns: list[str] | None = None
    rows: list[tuple[object, ...]] | None = None
    refusal: SqlearnError | None = None
    position: int | None = None
    # The oracle's tables reaching each step it learned.
    reaching: list[str] = field(default_factory=list)


def check_refusal(error: BaseException, size: int) -> int | None:
    """Assert `error` is a refusal by #126's rule: a `SqlearnError` in the
    what/Why/Fix form, never an internal error; a `StepError` naming a step
    of the chain. Return the position it names."""
    message = str(error)
    assert isinstance(error, SqlearnError), repr(error)
    assert not isinstance(error, InternalError), message
    assert "Why:" in message, message
    assert "Fix:" in message, message
    if isinstance(error, StepError):
        # The step and position are the error's own; a built-in step's data
        # refusals keep the old Python's text, which names the column.
        assert error.step, message
        assert 1 <= error.position <= size, (error.position, message)
        return error.position
    return None


def change_after_learn(specs: Sequence[Spec], steps: Sequence[Any]) -> None:
    """Change the settings `to_apply` reads of each step drawn to change
    after learn."""
    for spec, step in zip(specs, steps, strict=True):
        if spec.changes_after_learn and not spec.builtin:
            step.offset = 1000.0
            step.applies = "doubled" if step.applies != "doubled" else "identity"


def chained(specs: Sequence[Spec], source: str) -> Outcome:
    """Learn and apply the chain of `specs` on `source`, changing the steps
    drawn to change between the two."""
    steps = build(specs)
    try:
        engine.chain_learn(steps, source)
        change_after_learn(specs, steps)
        out = relation(engine.chain_apply(steps, source))
        return Outcome(steps, columns=out.columns, rows=out.fetchall())
    except SqlearnError as error:
        return Outcome(steps, refusal=error, position=check_refusal(error, len(steps)))


def alone(specs: Sequence[Spec], source: str) -> Outcome:
    """Learn each step of `specs` alone on the previous one's output written
    to a table (Part 3's differential oracle); a refusal is placed at the
    step that refused."""
    steps = build(specs)
    current = source
    reaching: list[str] = []
    for at, step in enumerate(steps, start=1):
        reaching.append(current)
        try:
            step.learn(current)
            table = f"hand_{next(_TABLES)}"
            relation(step.apply(current)).create(table)
        except SqlearnError as error:
            check_refusal(error, 1)
            return Outcome(steps, refusal=error, position=at, reaching=reaching)
        current = table
    out = engine._connection().sql(f'SELECT * FROM "{current}"')
    return Outcome(steps, columns=out.columns, rows=out.fetchall(), reaching=reaching)


def refused_by_the_rule(
    specs: Sequence[Spec], source: str, chain: Outcome, hand: Outcome
) -> str:
    """Hold a chain's refusal to the oracle's and return how they agree.

    - The same position: refused alike.
    - Earlier than the oracle, or where it answered: only a lie the chain
      sees and a step learned alone does not (Task 2's ruling).
    - Later than the oracle (ASSUMPTION, for ADR 0103): a chain asks every
      step's methods before its first statement reads the data, and tells
      the steps what they learned last step first (Part 2's ruling), so it
      may name a later step's refusal first. The earlier step's fault is
      not lost: the chain cut short at it is held to the same rule.
    """
    if hand.refusal is not None and hand.position == chain.position:
        return "refused alike"
    assert chain.position is not None, (chain.refusal, hand.refusal)
    if hand.position is not None and chain.position > hand.position:
        cut = specs[: hand.position]
        shorter = chained(cut, source)
        assert shorter.refusal is not None, f"{hand.refusal} not refused by the chain"
        refused_by_the_rule(cut, source, shorter, hand)
        return "a later step refused first"
    assert specs[chain.position - 1].lies, (chain.refusal, hand.refusal)
    assert "declares" in str(chain.refusal), chain.refusal
    return "a lie refused"


def judge(specs: Sequence[Spec], source: str) -> str:
    """Hold the chain of `specs` over `source` to #126's rule: the
    step-by-step answer, or a refusal naming the step and its position.
    Return which, for Hypothesis's statistics.

    Where the chain and the oracle may part, by the rulings:
    - a lying step is refused only when a later step of its run reads its
      columns (Task 2), so the chain may refuse it where the oracle, which
      learns it alone, does not;
    - a dynamic step that is not deterministic keeps its first real answer
      (Task 5), so from it on the chain is held to its own learned values
      and to giving one output on every apply, not to the oracle's.
    """
    chain = chained(specs, source)
    hand = alone(specs, source)
    if chain.refusal is not None:
        return refused_by_the_rule(specs, source, chain, hand)
    assert hand.refusal is None, (
        f"the chain answered where step by step refused: {hand.refusal}"
    )
    # A step not deterministic that the inspection asks twice is never
    # applied: it is refused (Task 4's repeat).
    assert not any(
        spec.applies == "ticking" and not spec.frozen_nondeterministic for spec in specs
    ), "a step answering differently on each call was not refused"
    frozen = next(
        (at for at, spec in enumerate(specs) if spec.frozen_nondeterministic), None
    )
    held = len(specs) if frozen is None else frozen + 1
    for mine, theirs in zip(chain.steps[:held], hand.steps[:held], strict=True):
        assert repr(mine.learned) == repr(theirs.learned)
    if frozen is not None:
        # The answer learn froze, the same on every apply.
        again = relation(engine.chain_apply(chain.steps, source))
        assert again.columns == chain.columns
        assert_same_rows(again.fetchall(), chain.rows or [])
        return "frozen nondeterminism"
    assert chain.columns == hand.columns
    assert_same_rows(chain.rows or [], hand.rows or [])
    return "step by step"


def bounded(work: Callable[[], str]) -> str:
    """Run one example bounded at `EXAMPLE_BOUND` seconds, the session reset
    first; re-arm the test's own bound after."""
    arm(EXAMPLE_BOUND)
    try:
        engine._reset_session()
        return work()
    finally:
        arm(HANG_BOUND)


def arm(seconds: int) -> None:
    """Bound what follows at `seconds`, the dump going where the test's own
    bound sends it."""
    stderr = contract.hang_stderr
    if stderr is None:
        faulthandler.dump_traceback_later(seconds, exit=True)
    else:
        faulthandler.dump_traceback_later(seconds, exit=True, file=stderr)
