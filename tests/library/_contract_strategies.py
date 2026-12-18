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
import os
import random
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from duckdb import sqltypes
from hypothesis import HealthCheck, seed, settings
from hypothesis import strategies as st

import sqlearn as sq
from sqlearn.errors import InternalError, SqlearnError, StepError
from tests.library import _contract as contract
from tests.library._contract import HANG_BOUND, engine, relation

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

# The data's columns: two numbers a step may be given, a third named as a
# step's output over `a` labelled `b` would be (`a_b`), and a category.
NUMBERS = ("a", "b")
CLASHING = "a_b"
CATEGORY = "c"
COLUMNS = (*NUMBERS, CLASHING, CATEGORY)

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
# What a `to_learn` returns that is no mapping of names to aggregates.
LEARNS_GARBAGE = ("None", "a list", "an expression", "an int")
# Shapes reading a learned value, and those that need none.
APPLIES_READING = ("shift", "python", "branch", "named", "pair", "ticking")
APPLIES_PLAIN = ("identity", "doubled", "clash", "same name")
# What a `to_apply` returns that is no output.
APPLIES_GARBAGE = ("None", "an int", "an object", "{}")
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

    def frozen_at(self, position: int) -> bool:
        """Whether the step at `position` (from 1) is not deterministic and
        nothing sees it, so learn keeps its first real answer (Task 5's
        freeze; KNOWN, #134): an undeclared or static step ticking that
        learns other names on other columns ("per column"), after the
        first place. There the inspection may ask a stand-in column named
        `x` (no column of a known type reaches it), on which `learned.top`
        raises twice: one answer, so dynamic, never repeated (Task 4's
        ruling). At the first place it sees the real column; a step
        declared dynamic is asked on the real columns at learn (#126).
        """
        return (
            self.applies == "ticking"
            and self.learns == "per column"
            and self.declared in ("none", "static")
            and position > 1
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
        if self.learns == "None":
            return None
        if self.learns == "a list":
            return [sq.agg.max(x)]
        if self.learns == "an expression":
            return sq.agg.max(x)
        if self.learns == "an int":
            return 5
        return {}

    def to_apply(self, x, learned):
        """The output the shape names."""
        shape = self.applies
        if shape == "identity":
            return x
        if shape == "doubled":
            return x * 2
        if shape == "clash":
            # Over `a`, the output `a_b`: a column of the data's own name.
            return {"b": x * 2}
        if shape == "same name":
            # An output named as the column itself, beside another.
            return {"": x, "lo": x * 3}
        if shape == "None":
            return None
        if shape == "an int":
            return 5
        if shape == "an object":
            return object()
        if shape == "{}":
            return {}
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
def user_specs(
    draw: st.DrawFn,
    *,
    lying: bool = True,
    clean: bool = False,
    shapes: dict[str, str] | None = None,
) -> Spec:
    """Draw a user's step from #126's knobs.

    With `lying` false every declaration is true; with `clean` it never
    raises on a column and returns no garbage; `shapes` maps a drawn
    `to_apply` shape to the one used, before the declaration is made true.
    """
    # What a step returns that is no output, once in eight draws each.
    learns = draw(st.sampled_from(LEARNS))
    if not clean and draw(st.integers(0, 7)) == 0:
        learns = draw(st.sampled_from(LEARNS_GARBAGE))
    plain = (
        APPLIES_GARBAGE if not clean and draw(st.integers(0, 7)) == 0 else APPLIES_PLAIN
    )
    reads = learns not in ("nothing", *LEARNS_GARBAGE) and plain is APPLIES_PLAIN
    applies = draw(st.sampled_from(APPLIES_READING + plain if reads else plain))
    applies = (shapes or {}).get(applies, applies)
    # The honest declarations three times as often as the lies.
    honest = DECLARED[:3] * 2
    declared = draw(st.sampled_from(honest + LIES if lying else honest))
    if not lying and declared == "static" and applies in VALUE_DEPENDENT:
        # Honest: such a step is not static.
        declared = "none"
    raise_on = None if clean else draw(st.sampled_from((None,) * 6 + NUMBERS))
    return Spec(
        cols=draw(st.sampled_from((None, *NUMBERS))),
        declared=declared,
        learns=learns,
        applies=applies,
        raise_on=raise_on,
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


class Chain(list[Spec]):
    """A drawn chain of `Spec`s and the mode it was drawn in: "clean" or
    "adversarial" ("example" for one written out)."""

    mode = "example"


def _chain(mode: str, specs: list[Spec]) -> Chain:
    """Return `specs` as a `Chain` of `mode`."""
    chain = Chain(specs)
    chain.mode = mode
    return chain


def valid_specs() -> st.SearchStrategy[Spec]:
    """A user's step of the clean mode: honest, deterministic, never raising
    and returning no garbage, every name it learns learned on every column
    (no "per column"), over every number reaching it."""
    honest = user_specs(lying=False, clean=True, shapes={"ticking": "shift"})
    return honest.map(
        lambda spec: replace(
            spec,
            cols=None,
            learns="max" if spec.learns == "per column" else spec.learns,
        )
    )


def chains(*, min_size: int = 1, max_size: int = 8) -> st.SearchStrategy[Chain]:
    """The adversarial mode: users' steps from every knob mixed with built-in
    ones, users' steps twice as often."""
    user = user_specs()
    one = st.one_of(user, user, builtin_specs())
    return st.lists(one, min_size=min_size, max_size=max_size).map(
        lambda specs: _chain("adversarial", specs)
    )


def clean_chains(*, min_size: int = 1, max_size: int = 8) -> st.SearchStrategy[Chain]:
    """The clean mode: valid users' steps (`valid_specs`) and built-in steps
    over every number, so most chains reach the step-by-step comparison of
    every value."""
    builtin = builtin_specs().map(
        lambda spec: spec if spec.builtin == "onehot" else replace(spec, cols=None)
    )
    one = st.one_of(valid_specs(), valid_specs(), builtin)
    return st.lists(one, min_size=min_size, max_size=max_size).map(
        lambda specs: _chain("clean", specs)
    )


Row = tuple[float | None, float | None, float | None, str | None]


def rows(
    values: Sequence[float | None] = EDGES, *, min_size: int = 0
) -> st.SearchStrategy[list[Row]]:
    """`min_size` to five rows of three numbers drawn from `values` and a
    category."""
    number = st.sampled_from(values)
    category = st.sampled_from(("x", "y", None))
    return st.lists(
        st.tuples(number, number, number, category), min_size=min_size, max_size=5
    )


def clean_data() -> st.SearchStrategy[list[Row]]:
    """The clean mode's data: two to five rows of finite numbers, never
    NULL (a column all NULL is refused by the built-in steps, and a Python
    `float` of a learned NULL raises)."""
    return rows(tuple(value for value in ORDINARY if value is not None), min_size=2)


def clean_cases() -> st.SearchStrategy[tuple[Chain, list[Row]]]:
    """The clean mode: a clean chain over clean data."""
    return st.tuples(clean_chains(), clean_data())


def adversarial_cases() -> st.SearchStrategy[tuple[Chain, list[Row]]]:
    """The adversarial mode: any chain over group D's data."""
    return st.tuples(chains(), data())


def cases() -> st.SearchStrategy[tuple[Chain, list[Row]]]:
    """Either mode, for a run counting both (each test runs one mode, so
    each is half its examples)."""
    return st.one_of(clean_cases(), adversarial_cases())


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


def write(data: Sequence[Row], names: Sequence[str] = COLUMNS) -> str:
    """Write `data` to a new table, columns `names` (three DOUBLE, one
    VARCHAR), and return the table's name."""
    table = f"g_{next(_TABLES)}"
    quoted = ['"' + name.replace('"', '""') + '"' for name in names]
    con = engine._connection()
    con.execute(
        f'CREATE TABLE "{table}" ({quoted[0]} DOUBLE, {quoted[1]} DOUBLE, '
        f"{quoted[2]} DOUBLE, {quoted[3]} VARCHAR)"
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
    # The output's types, as DuckDB names them.
    types: list[str] | None = None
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
        return Outcome(
            steps,
            columns=out.columns,
            rows=out.fetchall(),
            types=list(map(str, out.types)),
        )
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
    return Outcome(
        steps,
        columns=out.columns,
        rows=out.fetchall(),
        types=list(map(str, out.types)),
        reaching=reaching,
    )


def kind_of_refusal(error: BaseException | None) -> str:
    """Return what a refusal says before its Why, without the step, its
    position, quoted names or numbers: its kind, for the statistics."""
    what = str(error).split(" Why:")[0]
    what = re.sub(r"^\S+ \(step \d+\) ", "", what)
    what = re.sub(r"'[^']*'|\"[^\"]*\"|-?\d+(\.\d+)?", "_", what)
    return what[:70]


def said(error: BaseException | None) -> tuple[type, str]:
    """Return a refusal's type and its message with the position it names
    taken out (a step alone is step 1, the same step in a chain another)."""
    return type(error), re.sub(r" \(step \d+\)", "", str(error))


# The kinds (`kind_of_refusal`) of a refusal of the data reaching a step,
# built in or not: no rows, a column all missing or holding infinity. A
# column gone (`GONE`) is judged apart (`gone_by`).
DATA_KINDS = (
    "learned from no rows.",
    "cannot learn from column _: every value is missing.",
    "cannot learn from column _: it contains infinity.",
)
GONE = "reads the column _, which does not reach it."


def fault_kinds(spec: Spec) -> list[str]:
    """Return the kinds of refusal (regular expressions over
    `kind_of_refusal`, from its start) a user's step's own faults cause:

    - raising on a column: its `to_learn` failed with ValueError;
    - garbage from `to_learn` or `to_apply`: the method returned no mapping
      or expression;
    - ticking: two different answers;
    - declared static with SQL depending on its values: the static
      refusal (and the type error a Python conversion of an expression
      raises first);
    - a lie: what it declares;
    - "per column" read on every column: nothing named `top`;
    - `python` (`float(top)`), `branch` (`top > 0`), `named`
      (`round(top)`): a learned NULL is a TypeError; `named` also a
      ValueError for NaN and an OverflowError for an infinity.
    """
    if spec.builtin:
        return []
    kinds = []
    if spec.raise_on is not None:
        kinds.append(r"failed in its to_learn\(\) with ValueError")
    if spec.learns in LEARNS_GARBAGE:
        kinds.append(r"\w+\.to_learn returned")
    if spec.applies in APPLIES_GARBAGE:
        kinds.append(r"\w+\.to_apply returned")
    if spec.applies == "ticking":
        kinds.append(r"gave two different answers")
    if spec.declared == "static" and spec.applies in VALUE_DEPENDENT:
        kinds += [r"is declared static", r"failed in its to_apply\(\) with TypeError"]
    if spec.lies:
        kinds.append(r".*declares")
    if spec.learns == "per column" and spec.applies in APPLIES_READING:
        kinds.append(r"failed in its to_apply\(\) with AttributeError: nothing named _")
    if spec.applies in ("python", "branch"):
        kinds.append(r"failed in its to_apply\(\) with TypeError")
    if spec.applies == "named":
        kinds.append(
            r"failed in its to_apply\(\) with (TypeError|ValueError|OverflowError)"
        )
    return kinds


def drops(spec: Spec, column: str) -> bool:
    """Return whether a step may take `column` away: an output under other
    names (`named`, `pair`, `clash`, garbage `{}`, the encoder) over it,
    without `keep`."""
    over = spec.cols is None or spec.cols == column
    if spec.builtin:
        return spec.builtin == "onehot" and spec.cols == column
    renames = spec.applies in ("named", "pair", "clash", "{}")
    return over and renames and not spec.keep


def gone_by(
    specs: Sequence[Spec], hand: Outcome, at: int, error: BaseException
) -> bool:
    """Return whether the column a later step (at `at`, from 1) found gone
    is truly gone: absent from the oracle's last table already (the steps
    before the oracle's refusal took it away, as the oracle saw), or taken
    away by a step from the oracle's refused one to the later one."""
    found = re.search(
        r"reads the column '((?:[^']|'')*)', which does not reach it", str(error)
    )
    assert found is not None, error
    column = found.group(1)
    reaching = engine._connection().sql(f'SELECT * FROM "{hand.reaching[-1]}"').columns
    if column not in reaching:
        return True
    assert hand.position is not None
    return any(drops(spec, column) for spec in specs[hand.position - 1 : at - 1])


def faults(spec: Spec) -> int:
    """Return how many kinds of fault of its own a user's step may have
    (`fault_kinds`; the static one counts once)."""
    kinds = fault_kinds(spec)
    return len(kinds) - (r"is declared static" in kinds)


def assert_alike(
    one: BaseException | None, other: BaseException | None, spec: Spec | None = None
) -> None:
    """Assert two refusals the same: one type, one message but the
    position. A user's step with two faults or more of its own (`faults`)
    may be named for either, the same type (ASSUMPTION, for ADR 0103):
    which one a learn meets first follows the column its inspection asks
    (the real one, or a stand-in where no column of a known type reaches
    it) and how often it was called."""
    if said(one) == said(other):
        return
    assert spec is not None and faults(spec) >= 2, (one, other)
    assert type(one) is type(other), (one, other)


def refused_by_the_rule(
    specs: Sequence[Spec], source: str, chain: Outcome, hand: Outcome
) -> str:
    """Hold a chain's refusal to the oracle's and return how they agree.

    - The same position: refused alike, the same type and message.
    - Earlier than the oracle, or where it answered: only a lie the chain
      sees and a step learned alone does not (Task 2's ruling).
    - Later than the oracle (ASSUMPTION, for ADR 0103): a chain asks every
      step's methods before its first statement reads the data, and tells
      the steps what they learned last step first (Part 2's ruling), so it
      may name a later step's refusal first. It names that step by its own
      name; and the earlier step's fault is not lost: the chain cut short
      at it is held to the same rule. (The later refusal cannot be made
      again by the step alone: the oracle stopped before the columns that
      reach it.)
    """
    assert chain.position is not None, (chain.refusal, hand.refusal)
    later = specs[chain.position - 1]
    if hand.refusal is not None and hand.position == chain.position:
        assert_alike(chain.refusal, hand.refusal, later)
        return "refused alike"
    if hand.position is not None and chain.position > hand.position:
        assert isinstance(chain.refusal, StepError), chain.refusal
        assert chain.refusal.step == engine.step_name(make_step(later)), chain.refusal
        # The later step is at fault, by the refusal's kind: one of its own
        # faults; the data reaching it refused; or a column gone that is
        # truly gone (`gone_by`).
        kind = kind_of_refusal(chain.refusal)
        assert (
            any(re.match(pattern, kind) for pattern in fault_kinds(later))
            or kind in DATA_KINDS
            or (kind == GONE and gone_by(specs, hand, chain.position, chain.refusal))
        ), (chain.refusal, later)
        cut = specs[: hand.position]
        shorter = chained(cut, source)
        assert shorter.refusal is not None, f"{hand.refusal} not refused by the chain"
        refused_by_the_rule(cut, source, shorter, hand)
        return "a later step refused first"
    assert later.lies, (chain.refusal, hand.refusal)
    assert "declares" in str(chain.refusal), chain.refusal
    return "a lie refused"


def assert_same_values(
    got: list[tuple[object, ...]], expected: list[tuple[object, ...]]
) -> None:
    """Assert two lists of rows the same value for value: NaN equal to NaN,
    and a zero's sign kept."""
    assert len(got) == len(expected), (got, expected)
    for one, other in zip(got, expected, strict=True):
        assert len(one) == len(other), (one, other)
        for a, b in zip(one, other, strict=True):
            if isinstance(a, float) and isinstance(b, float):
                if math.isnan(a):
                    assert math.isnan(b), (got, expected)
                    continue
                assert math.copysign(1.0, a) == math.copysign(1.0, b), (got, expected)
            assert a == b, (got, expected)


def judge(specs: Sequence[Spec], source: str) -> str:
    """Hold the chain of `specs` over `source` to #126's rule: the
    step-by-step answer, or a refusal naming the step and its position.
    Return which, for Hypothesis's statistics.

    Where the chain and the oracle may part, by the rulings:
    - a lying step is refused only when a later step of its run reads its
      columns (Task 2), so the chain may refuse it where the oracle, which
      learns it alone, does not;
    - a step not deterministic that nothing sees (`Spec.frozen_at`) keeps
      its first real answer (Task 5; KNOWN, #134), so from it on the chain
      is held to its own learned values and to one output on every apply,
      not to the oracle's.
    """
    chain = chained(specs, source)
    hand = alone(specs, source)
    if chain.refusal is not None:
        outcome = refused_by_the_rule(specs, source, chain, hand)
        return f"{outcome}: {kind_of_refusal(chain.refusal)}"
    assert hand.refusal is None, (
        f"the chain answered where step by step refused: {hand.refusal}"
    )
    # A step not deterministic that a repeat asks twice is never applied:
    # it is refused (Task 4's repeat; #126 for a step declared dynamic).
    frozen = next((at for at, spec in enumerate(specs) if spec.frozen_at(at + 1)), None)
    assert not any(
        spec.applies == "ticking" and not spec.frozen_at(at + 1)
        for at, spec in enumerate(specs)
    ), "a step answering differently on each call was not refused"
    held = len(specs) if frozen is None else frozen + 1
    for mine, theirs in zip(chain.steps[:held], hand.steps[:held], strict=True):
        assert repr(mine.learned) == repr(theirs.learned)
    if frozen is not None:
        # The answer learn froze, the same on every apply.
        again = relation(engine.chain_apply(chain.steps, source))
        assert again.columns == chain.columns
        assert_same_values(again.fetchall(), chain.rows or [])
        return "frozen nondeterminism"
    assert chain.columns == hand.columns
    assert chain.types == hand.types
    assert_same_values(chain.rows or [], hand.rows or [])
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


def run_seed() -> int:
    """Return this run's seed, written to the real stderr first so a run
    the hang bound ends replays: `SQ_HYPOTHESIS_SEED` when set (the replay),
    else a new one."""
    given = os.environ.get("SQ_HYPOTHESIS_SEED")
    chosen = int(given) if given else random.SystemRandom().randrange(2**32)
    line = (
        f"the generated tests' seed: {chosen} (replay: SQ_HYPOTHESIS_SEED={chosen})\n"
    )
    stderr = contract.hang_stderr
    os.write(stderr if stderr is not None else sys.stderr.fileno(), line.encode())
    return chosen


def seeded(test: Callable[[], None]) -> None:
    """Run a Hypothesis test (its `@given` applied, no arguments left) from
    this run's seed (`run_seed`), so a run ended by the hang bound, which
    prints no failing example, replays as it ran: `SQ_HYPOTHESIS_SEED=<n>`,
    which reaches a Bazel test only through
    `--test_env=SQ_HYPOTHESIS_SEED=<n>`."""
    seed(run_seed())(test)()
