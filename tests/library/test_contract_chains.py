"""The step contract's chains (#126, group E): empty, one step, one object
twice, one class twice, long chains of static and of dynamic steps, a
dynamic step over another's outputs, users' steps among built-ins, every
step undeclared, learning again, applying before learning, and one step
learned again alone. Each case ends in the step-by-step answer, a refusal
naming the step and its position, or the user's own interrupt (#126's rule).
"""

import subprocess

import pytest

import sqlearn as sq
from sqlearn.errors import SqlearnError
from tests.library._contract import (
    assert_refused,
    assert_same_rows,
    assert_step_by_step,
    engine,
    finishes_within,
    fresh_session,  # noqa: F401 - autouse fixture
    make,
    relation,
)


def numbers() -> str:
    """Write a table of two numbers and a city, and return its name."""
    return make(
        "d",
        "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE, 'oslo'), "
        "(3.0, 30.0, 'rome'), (5.0, 20.0, 'oslo')) v(a, b, city)",
    )


def others() -> str:
    """Write other data of the same columns, a new city among them, and
    return its name."""
    return make(
        "d2",
        "SELECT * FROM (VALUES (2.0::DOUBLE, 40.0::DOUBLE, 'oslo'), "
        "(4.0, 60.0, 'paris')) v(a, b, city)",
    )


class Top(sq.Step):
    """Learn each column's largest value and subtract it."""

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top."""
        return x - learned.top


class Mean(sq.Step):
    """Static: learn the mean and move it to 1, so every later one learns 1."""

    def to_learn(self, x):
        """The mean."""
        return {"m": sq.agg.mean(x)}

    def to_apply(self, x, learned):
        """The column less its mean, plus 1."""
        return x - learned.m + 1


class Plus(sq.Step):
    """Declared static, learning nothing: the column plus 1."""

    static = True

    def to_apply(self, x, learned):
        """The column plus 1."""
        return x + 1


class Dropped(sq.Step):
    """Declared dynamic: learn the largest value and move it to 1, as a
    Python number written into the SQL."""

    dynamic = True

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top, plus 1."""
        return x - sq.fn.const(float(learned.top)) + 1


class Flipped(sq.Step):
    """Undeclared, branching on a learned value in Python: dynamic."""

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column negated when its top is over 25."""
        return -x if learned.top > 25 else x


class Pairs(sq.Step):
    """Undeclared, two outputs a column: dynamic."""

    def to_learn(self, x):
        """The smallest value."""
        return {"low": sq.agg.min(x)}

    def to_apply(self, x, learned):
        """The column less its low, and the column itself."""
        return [("lo", x - learned.low), ("hi", x)]


def test_an_empty_chain_learns_nothing_and_applies_its_input_unchanged():
    """No step: learn reads no data (no learn statement in DuckDB's log, one
    planned run reported, no pass), apply hands the input back as it is.
    ASSUMPTION: an empty chain is no refusal, and counts one run, as a chain
    of steps learning nothing does. Break: refuse an empty chain."""
    source = numbers()
    con = engine._connection()
    con.execute("CALL truncate_duckdb_logs()")
    con.execute("CALL enable_logging('QueryLog')")
    try:
        assert engine.chain_learn([], source) == {"runs": 1, "passes": []}
        logged = [
            message
            for (message,) in con.sql(
                "SELECT message FROM duckdb_logs WHERE type = 'QueryLog'"
            ).fetchall()
        ]
    finally:
        con.execute("CALL disable_logging()")
    # A statement run as a tree logs no text: the learn statement is "".
    assert "" not in logged, logged
    out = relation(engine.chain_apply([], source))
    assert out.columns == ["a", "b", "city"]
    assert out.fetchall() == [
        (1.0, 10.0, "oslo"),
        (3.0, 30.0, "rome"),
        (5.0, 20.0, "oslo"),
    ]


def test_a_chain_of_one_step_is_the_step_alone():
    """A chain of one learns and applies as the step alone, the values
    pinned too, since the oracle shares the code. Break: the chain's one
    step applied without its learned values: `a` unchanged."""
    chain = assert_step_by_step(lambda: [Top(["a"])], numbers())
    assert chain[0].learned.top == {"a": 5.0}
    assert relation(engine.chain_apply(chain, "d")).fetchall() == [
        (-4.0, 10.0, "oslo"),
        (-2.0, 30.0, "rome"),
        (0.0, 20.0, "oslo"),
    ]


def test_one_step_object_twice_in_a_chain_is_refused_and_changes_no_step():
    """G1: `[s, scaler, s]` is refused before anything runs, naming both
    positions, and leaves every step unlearned. Break: no check: the second
    place's values overwrite the first's."""
    shared, scaler = Top(["a"]), sq.scale.standard()
    assert_refused(
        lambda: engine.chain_learn([shared, scaler, shared], numbers()),
        says="The same step object (step) is at positions 1 and 3",
    )
    for step in (shared, scaler):
        assert_refused(lambda step=step: step.apply("d"), says="has not learned yet")


def test_one_class_twice_with_other_settings_learns_step_by_step():
    """Two objects of one class, other columns and `keep`, are two steps.
    Break: share the first object's settings: `b` is never read."""
    chain = assert_step_by_step(lambda: [Top(["a"]), Top(["b"], keep=True)], numbers())
    assert [step.learned.top for step in chain] == [{"a": 5.0}, {"b": 30.0}]
    out = relation(engine.chain_apply(chain, "d"))
    assert out.columns == ["a", "b", "b_step", "city"]
    assert out.fetchall() == [
        (-4.0, 10.0, -20.0, "oslo"),
        (-2.0, 30.0, 0.0, "rome"),
        (0.0, 20.0, -10.0, "oslo"),
    ]


def test_fifty_static_steps_learning_in_a_row_learn_step_by_step():
    """50 static steps, each learning on the one before, in one run: the
    step-by-step answer, the first mean 3 and every later one 1. Sized for
    the slowest runner by change (#131: the time grows far faster than the
    chain). Break: each step learning on the input, not its predecessor's
    output: every mean 3."""
    chain = assert_step_by_step(lambda: [Mean(["a"]) for _ in range(50)], numbers())
    assert [step.learned.m for step in chain] == [{"a": 3.0}] + [{"a": 1.0}] * 49
    assert relation(engine.chain_apply(chain, "d")).fetchall() == [
        (-1.0, 10.0, "oslo"),
        (1.0, 30.0, "rome"),
        (3.0, 20.0, "oslo"),
    ]


def test_nine_hundred_static_steps_apply_their_sum():
    """900 static steps learning nothing apply as one: `a + 900`.
    Break: a stage dropped: `a + 899`."""
    chain = [Plus(["a"]) for _ in range(900)]
    assert engine.chain_learn(chain, numbers()) == {"runs": 1, "passes": []}
    assert relation(engine.chain_apply(chain, "d")).fetchall() == [
        (901.0, 10.0, "oslo"),
        (903.0, 30.0, "rome"),
        (905.0, 20.0, "oslo"),
    ]


def learns_and_applies_or_refuses_the_depth(chain: list[object], source: str) -> None:
    """Learn and apply `chain`: either its answer, `a + len(chain)`, or a
    refusal at learn whose Fix names DuckDB's `max_expression_depth`."""
    refused = None
    try:
        engine.chain_learn(chain, source)
    except SqlearnError as error:
        refused = str(error)
    if refused is not None:
        assert "Fix:" in refused, refused
        assert "max_expression_depth" in refused.split("Fix:", 1)[1], refused
        return
    out = relation(engine.chain_apply(chain, source))
    assert out.fetchall()[0] == (1.0 + len(chain), 10.0, "oslo")


@pytest.mark.xfail(
    strict=True,
    raises=SqlearnError,
    reason="#132: a chain of about 1,000 steps passes max_expression_depth",
)
def test_a_thousand_static_steps_learn_and_apply_or_are_refused_by_the_depth():
    """1,000 static steps: the step-by-step answer, or a refusal at learn
    naming `max_expression_depth` in its Fix. Today learn passes and apply
    is refused with a Fix naming no step (#132)."""
    learns_and_applies_or_refuses_the_depth(
        [Plus(["a"]) for _ in range(1000)], numbers()
    )


THOUSAND_LEARNING = """
con.execute("CREATE TABLE d AS SELECT * FROM (VALUES (1.0::DOUBLE), (3.0)) v(a)")


class Mean(sq.Step):
    def to_learn(self, x):
        return {"m": sq.agg.mean(x)}

    def to_apply(self, x, learned):
        return x - learned.m + 1


chain = [Mean(["a"]) for _ in range(1000)]
try:
    engine.chain_learn(chain, "d")
except sq.errors.SqlearnError as error:
    assert "max_expression_depth" in str(error).split("Fix:", 1)[1]
else:
    assert chain[-1].learned.m == {"a": 1.0}
"""


@pytest.mark.slow
@pytest.mark.xfail(
    strict=True,
    raises=subprocess.TimeoutExpired,
    reason="#131: learning dependent static steps is super-linear in DuckDB",
)
def test_a_thousand_static_steps_learning_in_a_row_learn_within_two_minutes():
    """1,000 static steps each learning on the one before learn within
    120 s in a child process, or are refused naming `max_expression_depth`
    (#132). Waits on #131 (250 steps take 35 s on the Mac today)."""
    finishes_within(THOUSAND_LEARNING, 120)


def test_fifty_dependent_dynamic_steps_learn_in_fifty_one_runs():
    """50 dynamic steps, each reading the one before: 51 runs (each step's
    learn, then the run its output is read in), the step-by-step answer,
    the first top 5 and every later one 1. Break: two dynamic steps learned
    in one run: the second learns on unapplied data, its top 5."""
    chain = [Dropped(["a"]) for _ in range(50)]
    report = engine.chain_learn(chain, numbers())
    assert report["runs"] == 51
    assert [step.learned.top for step in chain] == [{"a": 5.0}] + [{"a": 1.0}] * 49
    assert_step_by_step(lambda: [Dropped(["a"]) for _ in range(50)], "d")
    assert relation(engine.chain_apply(chain, "d")).fetchall() == [
        (-3.0, 10.0, "oslo"),
        (-1.0, 30.0, "rome"),
        (1.0, 20.0, "oslo"),
    ]


def test_an_encoder_over_an_encoders_columns_learns_step_by_step():
    """A one-hot encoder over another's 0/1 column: its categories are 0
    and 1. Break: the second encoder learns before the first applies: no
    `city_oslo` to read."""
    chain = assert_step_by_step(
        lambda: [sq.encode.onehot(["city"]), sq.encode.onehot(["city_oslo"])],
        numbers(),
    )
    out = relation(engine.chain_apply(chain, "d"))
    assert out.columns == ["a", "b", "city_oslo_0", "city_oslo_1", "city_rome"]
    assert out.fetchall() == [
        (1.0, 10.0, 0, 1, 0),
        (3.0, 30.0, 1, 0, 1),
        (5.0, 20.0, 0, 1, 0),
    ]


def test_a_users_dynamic_step_between_built_ins_learns_step_by_step():
    """Imputer, a user's dynamic step, scaler: the scaler learns on the
    user's output, mean -1. Break: the scaler learns on the imputer's
    output: mean 3."""
    chain = assert_step_by_step(
        lambda: [
            sq.impute.mean(["a"]),
            Dropped(["a"]),
            sq.scale.standard(["a"]),
        ],
        numbers(),
    )
    assert chain[2].learned.center == {"a": -1.0}
    third = 1.5**0.5
    assert_same_rows(
        [row[:1] for row in relation(engine.chain_apply(chain, "d")).fetchall()],
        [(pytest.approx(-third),), (0.0,), (pytest.approx(third),)],
    )


def test_a_chain_of_undeclared_steps_learns_step_by_step():
    """Every step undeclared, two found dynamic by their inspection (a
    branch on a learned value, two outputs a column). Break: an undeclared
    step trusted static: the branch raises on an expression's truth."""
    chain = assert_step_by_step(
        lambda: [Top(["a"]), Flipped(["b"]), Pairs(["a"])], numbers()
    )
    out = relation(engine.chain_apply(chain, "d"))
    assert out.columns == ["a_lo", "a_hi", "b", "city"]
    assert out.fetchall() == [
        (0.0, -4.0, -10.0, "oslo"),
        (2.0, -2.0, -30.0, "rome"),
        (4.0, 0.0, -20.0, "oslo"),
    ]


def test_a_chain_learned_again_on_other_data_is_the_chain_learned_on_it():
    """Learned on one data, then on other data with a new city and one
    gone: what it learned and applies is what a fresh chain learns there.
    Break: the encoder keeps the first data's categories: `city_rome`."""
    chain = [sq.encode.onehot(["city"]), sq.scale.standard()]
    engine.chain_learn(chain, numbers())
    engine.chain_learn(chain, others())
    fresh = assert_step_by_step(
        lambda: [sq.encode.onehot(["city"]), sq.scale.standard()], "d2"
    )
    for mine, theirs in zip(chain, fresh, strict=True):
        assert repr(mine.learned) == repr(theirs.learned)
    out = relation(engine.chain_apply(chain, "d2"))
    assert out.columns == ["a", "b", "city_oslo", "city_paris"]
    assert out.fetchall() == [(-1.0, -1.0, 1.0, -1.0), (1.0, 1.0, -1.0, 1.0)]


@pytest.mark.parametrize(
    ("learned", "position"), [(0, 1), (1, 2)], ids=["none learned", "first learned"]
)
def test_applying_a_chain_before_its_step_learned_is_refused_naming_it(
    learned, position
):
    """Apply with a step not yet learned: refused, naming that step and its
    position. Break: apply the unlearned step with no values."""
    chain = [Top(["a"]), Mean(["a"])]
    source = numbers()
    if learned:
        chain[0].learn(source)
    assert_refused(
        lambda: engine.chain_apply(chain, source),
        step="step",
        position=position,
        says="has not learned yet",
    )


def test_one_step_learned_again_alone_is_applied_with_its_new_values():
    """A learned chain whose second step is then learned alone on other
    data applies each step as it holds it now: the first's values, then the
    second's new mean, 3. ASSUMPTION: learning one step alone does not learn
    again the steps after it (a chain is no object that could). Break: the
    chain keeps the values it learned together: mean -2."""
    first, second = Top(["a"]), Mean(["a"])
    engine.chain_learn([first, second], numbers())
    assert second.learned.m == {"a": -2.0}
    second.learn(others())
    assert second.learned.m == {"a": 3.0}
    relation(first.apply("d")).create("topped")
    by_hand = relation(second.apply("topped")).fetchall()
    out = relation(engine.chain_apply([first, second], "d")).fetchall()
    assert (
        out
        == by_hand
        == [
            (-6.0, 10.0, "oslo"),
            (-4.0, 30.0, "rome"),
            (-2.0, 20.0, "oslo"),
        ]
    )
