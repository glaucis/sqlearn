"""The step contract's lying declarations (#126, group H): a step declared
static whose names or constants depend on what it learns, one declared
dynamic that is static, and a dynamic step whose `creates`, `keeps_inputs`
or `copies_inputs` misdescribe the columns it makes. Each case ends in the
step-by-step answer, a refusal naming the step and its position, or the
user's own interrupt (#126's rule).
"""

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


def places() -> str:
    """Write a table of a number and a city, and return its name."""
    return make(
        "d",
        "SELECT * FROM (VALUES (1.0::DOUBLE, 'oslo'), (2.0, 'rome'), "
        "(2.0, 'oslo')) v(n, city)",
    )


DECLARED_STATIC = (
    "is declared static, but its to_apply() uses learned.top, which is only "
    "known after learning. Why: a step that needs learned values to write its "
    "SQL is dynamic. Fix: remove static=True (sqlearn will then detect it), or "
    "set dynamic=True."
)


class NamedByTop(sq.Step):
    """Declared static, naming its output by the learned most common value:
    its names depend on what it learns."""

    static = True

    def to_learn(self, x):
        """The most common value."""
        return {"top": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """One output named by the value."""
        return {f"is_{learned.top}": x}


class ComparedToTop(sq.Step):
    """Declared static, comparing to the text of the learned most common
    value: a constant depending on what it learns (G5)."""

    static = True

    def to_learn(self, x):
        """The most common value."""
        return {"top": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """1 where the row holds the value's text."""
        return (x == sq.fn.const(str(learned.top))).cast(sqltypes.INTEGER)


@pytest.mark.parametrize(
    "lying", [NamedByTop, ComparedToTop], ids=["names", "a constant"]
)
def test_a_step_declared_static_whose_sql_depends_on_its_values_is_refused(lying):
    """A user's `static = True` is checked: a step whose output names, or a
    constant, come from what it learns is refused at its position, naming
    the value. Break: trust the declaration: the names or the comparison
    built from the reference's text, silently."""
    assert_refused(
        lambda: engine.chain_learn([sq.scale.standard(), lying(["city"])], places()),
        step="step",
        position=2,
        says="step (step 2) " + DECLARED_STATIC,
    )


class Top(sq.Step):
    """Static in truth: the column less its largest value."""

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top."""
        return x - learned.top


class DeclaredDynamicTop(Top):
    """Top declared dynamic, which it need not be."""

    dynamic = True


def test_a_step_declared_dynamic_that_is_static_costs_one_run_and_answers_alike():
    """`dynamic = True` on a static step is allowed: one more run than the
    same step undeclared, the same values and output, step by step.
    Break: a dynamic step's output read in its own run: one run, as the
    static one."""
    source = places()
    declared = [DeclaredDynamicTop(["n"]), sq.scale.standard(["n"])]
    plain = [Top(["n"]), sq.scale.standard(["n"])]
    assert engine.chain_learn(declared, source)["runs"] == 2
    assert engine.chain_learn(plain, source)["runs"] == 1
    for mine, theirs in zip(declared, plain, strict=True):
        assert repr(mine.learned) == repr(theirs.learned)
    assert_step_by_step(
        lambda: [DeclaredDynamicTop(["n"]), sq.scale.standard(["n"])], source
    )
    out = relation(engine.chain_apply(declared, source)).fetchall()
    assert out == relation(engine.chain_apply(plain, source)).fetchall()
    # n less its top: [-1, 0, 0], mean -1/3, population std sqrt(2)/3.
    assert [row[0] for row in out] == [
        pytest.approx(-(2**0.5)),
        pytest.approx(2**-0.5),
        pytest.approx(2**-0.5),
    ]


class Flagged(sq.Step):
    """Declared dynamic: a 0/1 flag of the rows holding the most common
    value, as INTEGER, or its text when `text`; what it declares set per
    test."""

    dynamic = True

    def __init__(self, cols=None, *, text=False, keep=False):
        super().__init__(cols, keep=keep)
        self.text = text

    def to_learn(self, x):
        """The most common value."""
        return {"top": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """The flag, or the column's text."""
        if self.text:
            return {"flag": x.cast(sqltypes.VARCHAR)}
        return {"flag": (x == sq.fn.const(learned.top)).cast(sqltypes.INTEGER)}


class WrittenBack(sq.Step):
    """Declared dynamic: the column doubled under its own name, or a new
    column beside it when `beside`."""

    dynamic = True

    def __init__(self, cols=None, *, beside=False):
        super().__init__(cols)
        self.beside = beside

    def to_learn(self, x):
        """The most common value."""
        return {"top": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """The column doubled, back under its own name or beside it."""
        return {"twice" if self.beside else "": x * 2}


def lie(step: sq.Step, **declared: object) -> sq.Step:
    """Return `step` with `declared` set on the instance."""
    for name, value in declared.items():
        setattr(step, name, value)
    return step


LIES = {
    "creates INTEGER, makes VARCHAR": (
        lambda: lie(Flagged(["n"], text=True), creates="INTEGER"),
        "step (step 1) made the column 'n_flag' of type VARCHAR, but declares that "
        "it creates INTEGER.",
    ),
    "keeps_inputs False, writes back": (
        lambda: lie(WrittenBack(["n"]), keeps_inputs=False),
        "step (step 1) writes the column 'n' back under its own name, but declares "
        "keeps_inputs = False.",
    ),
    "keeps_inputs True, writes none back": (
        lambda: lie(WrittenBack(["n"], beside=True), keeps_inputs=True),
        "step (step 1) declares keeps_inputs = True, but did not write the column "
        "'n' back.",
    ),
    "copies_inputs True, no copy": (
        lambda: lie(Flagged(["n"], text=True, keep=True), copies_inputs=True),
        "step (step 1) declares copies_inputs = True, but made no copy of the "
        "column 'n', of type DOUBLE.",
    ),
}


@pytest.mark.parametrize("name", list(LIES))
def test_a_dynamic_step_misdescribing_its_columns_is_refused(name):
    """G3, G4: a dynamic step whose `creates`, `keeps_inputs` or
    `copies_inputs` misdescribe the columns it makes is refused once they
    are known and a later step reads them, naming the step, its position
    and the column. Break: no check: the later step learns on what the
    planner guessed, then learns again."""
    made, says = LIES[name]
    assert_refused(
        lambda: engine.chain_learn([made(), sq.scale.standard()], places()),
        step="step",
        position=1,
        says=says,
    )


def test_a_lying_dynamic_step_no_later_step_reads_learns_step_by_step():
    """The same `creates` lie with no later step reading its columns is not
    checked, and learns step by step. ASSUMPTION (Task 2's ruling): a
    dynamic step's declarations are checked only when a later step reads
    its columns; nothing learns on them otherwise. Break: check every
    dynamic step's outputs: refused."""
    source = places()
    chain = assert_step_by_step(
        lambda: [lie(Flagged(["n"], text=True), creates="INTEGER")], source
    )
    assert relation(engine.chain_apply(chain, source)).fetchall() == [
        ("1.0", "oslo"),
        ("2.0", "rome"),
        ("2.0", "oslo"),
    ]
