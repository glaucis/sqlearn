"""The step contract's chains (#126, group E): empty, one step, one object
twice, one class twice, long chains of static and of dynamic steps, a
dynamic step over another's outputs, users' steps among built-ins, every
step undeclared, learning again, applying before learning, and one step
learned again alone. Each case ends in the step-by-step answer, a refusal
naming the step and its position, or the user's own interrupt (#126's rule).
"""

import subprocess
import sys
import threading
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

import sqlearn as sq
from sqlearn.errors import SqlearnWarning, StepError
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


LARGE_STACK = 16 << 20
"""A thread's stack large enough for every chain here to bind, whatever
the place's main thread has (1 MiB on Windows)."""


def on_a_stack[T](size: int, work: Callable[[], T]) -> T:
    """Run `work` on a thread of a stack of `size` bytes, joined with a
    bound, and return what it returned, or raise what it raised."""
    done: list[T] = []
    failed: list[BaseException] = []

    def run() -> None:
        try:
            done.append(work())
        except BaseException as error:  # noqa: BLE001 - raised after the join
            failed.append(error)

    before = threading.stack_size(size)
    try:
        thread = threading.Thread(target=run)
        thread.start()
    finally:
        threading.stack_size(before)
    thread.join(timeout=200)
    assert not thread.is_alive(), "the work hangs"
    if failed:
        raise failed[0]
    return done[0]


def on_a_large_stack[T](work: Callable[[], T]) -> T:
    """Run `work` on a thread of a `LARGE_STACK` stack (`on_a_stack`)."""
    return on_a_stack(LARGE_STACK, work)


def test_nine_hundred_static_steps_apply_their_sum():
    """900 static steps learning nothing apply as one: `a + 900`, on a
    thread of a 16 MiB stack, the relation warned as too deep for a 1 MiB
    one. Break: a stage dropped: `a + 899`."""
    chain = [Plus(["a"]) for _ in range(900)]
    source = numbers()

    def work() -> list[tuple[object, ...]]:
        engine.chain_learn(chain, source)
        with pytest.warns(SqlearnWarning, match="1 MiB stack"):
            out = relation(engine.chain_apply(chain, source))
        return cast("list[tuple[object, ...]]", out.fetchall())

    assert on_a_large_stack(work) == [
        (901.0, 10.0, "oslo"),
        (903.0, 30.0, "rome"),
        (905.0, 20.0, "oslo"),
    ]


def test_a_thousand_static_steps_are_refused_at_learn_naming_the_step():
    """#132: 1,000 static steps pass DuckDB's max_expression_depth of 1000
    at step 997, on a thread of a 16 MiB stack: refused at learn, naming
    that step, the setting and the fixes. ASSUMPTION (for ADR 0103): the
    floor, not the answer, which #132 keeps open. Break: no check at learn:
    learn succeeds and apply is refused naming no step."""
    source = numbers()
    with pytest.raises(StepError) as raised:
        on_a_large_stack(
            lambda: engine.chain_learn([Plus(["a"]) for _ in range(1000)], source)
        )
    assert (raised.value.step, raised.value.position) == ("step", 997)
    assert str(raised.value).startswith(
        "step (step 997) takes the chain past DuckDB's max_expression_depth, 1000 "
        "levels."
    )
    assert "SET max_expression_depth = 2000" in str(raised.value)


def test_a_thousand_static_steps_learning_in_a_row_are_refused_at_learn():
    """1,000 static steps each learning on the one before, on a thread of a
    16 MiB stack: their learn statement takes three levels a step, so it
    passes max_expression_depth at step 333, refused at learn, naming it,
    before any data is read. Break: no check while the learn statement is
    built: DuckDB refuses it naming no step."""
    source = numbers()
    with pytest.raises(StepError) as raised:
        on_a_large_stack(
            lambda: engine.chain_learn([Mean(["a"]) for _ in range(1000)], source)
        )
    assert raised.value.position == 333
    assert "max_expression_depth, 1000 levels" in str(raised.value)


SMALL_STACK = 1 << 20
"""A thread's stack as a program's main thread has on Windows."""


def on_a_small_stack[T](work: Callable[[], T]) -> T:
    """Run `work` on a thread of a `SMALL_STACK` stack (`on_a_stack`)."""
    return on_a_stack(SMALL_STACK, work)


def deep_relation(steps: int, source: str) -> tuple[list[Plus], list[str]]:
    """Learn and apply `steps` static steps on this thread; return the chain
    and the warnings the apply gave."""
    chain = [Plus(["a"]) for _ in range(steps)]
    engine.chain_learn(chain, source)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        relation(engine.chain_apply(chain, source))
    return chain, [str(one.message) for one in caught]


@pytest.mark.parametrize(
    ("steps", "warned"), [(296, False), (297, True)], ids=["299 levels", "300 levels"]
)
def test_a_relation_deeper_than_a_small_stack_reads_is_warned_past_it_only(
    steps, warned
):
    """A lazy relation 300 levels deep or more (the input, a stage a step,
    DuckDB's two levels beyond) warns once that a thread of a 1 MiB stack
    reading it may end the process, with a Fix; 299 levels give none.
    Break: warn at every depth, or never."""
    _, said = on_a_large_stack(lambda: deep_relation(steps, numbers()))
    deep = [one for one in said if "1 MiB stack" in one]
    assert len(deep) == (1 if warned else 0), said
    if warned:
        assert deep[0].startswith("the relation apply hands back is 300 levels deep")
        assert "Fix: read it on the thread that made it, or pass out= a file" in deep[0]


def test_a_chain_under_the_warning_reads_on_a_small_stack():
    """A chain of 250 static steps (253 levels) applied on a large stack
    gives no warning, and its relation reads on a thread of a 1 MiB stack.
    Break: a threshold above what a 1 MiB thread binds: the read crashes."""
    chain, said = on_a_large_stack(lambda: deep_relation(250, numbers()))
    assert not [one for one in said if "1 MiB stack" in one], said
    out = on_a_large_stack(lambda: engine.chain_apply(chain, "d"))
    assert on_a_small_stack(lambda: relation(out).fetchall())[0] == (
        251.0,
        10.0,
        "oslo",
    )


@pytest.mark.parametrize("out", ["numpy", "file"])
def test_a_deep_chain_handed_over_on_a_small_stack_is_its_answer_or_refused(
    out, tmp_path: Path
):
    """The deep chain the warning names (310 steps), applied with `out=` a
    frame or a file on a thread of a 1 MiB stack: sqlearn runs it itself and
    checks the stack, so it ends in its answer or the stack's refusal
    naming the step, never a crash. ASSUMPTION (for ADR 0103): with the
    bound of 6 KiB a level, a 1 MiB thread refuses past about 129 levels,
    below the warning's 300 measured: the answer needs a larger stack.
    Break: no stack check at apply: the process ends."""
    source = numbers()
    chain = [Plus(["a"]) for _ in range(310)]
    on_a_large_stack(lambda: engine.chain_learn(chain, source))
    path = tmp_path / "deep.parquet"
    target = "numpy" if out == "numpy" else sq.out.parquet(path)
    refused: StepError | None = None
    try:
        on_a_small_stack(lambda: engine.chain_apply(chain, source, out=target))
    except StepError as error:
        refused = error
    assert refused is not None
    assert "deeper than this thread's stack can bind" in str(refused)
    assert 1 < refused.position < 310
    handed = on_a_large_stack(lambda: engine.chain_apply(chain, source, out=target))
    if out == "numpy":
        assert list(handed["a"]) == [311.0, 313.0, 315.0]
    else:
        assert path.exists()


def test_the_stack_a_level_costs_is_printed(capsys: pytest.CaptureFixture[str]):
    """Prints the facts the stack bounds rest on, for the place it runs on:
    the main thread's stack left, and, where the place says what a thread
    has committed (Windows), the stack a level of a lazy relation's read
    costs, measured on threads of a 16 MiB stack at 100 and 250 static
    steps (under the warning). Asserts only what holds anywhere: the stack
    left is known and a level costs something."""
    left = engine._stack_left()
    assert left is not None
    assert left > 0
    source = numbers()

    def used(steps: int) -> int | None:
        chain = [Plus(["a"]) for _ in range(steps)]
        engine.chain_learn(chain, source)
        relation(engine.chain_apply(chain, source)).fetchall()
        return cast("int | None", engine._stack_used())

    low, high = on_a_large_stack(lambda: used(100)), on_a_large_stack(lambda: used(250))
    with capsys.disabled():
        sys.stdout.write(
            f"\n[stack] main thread: {left} bytes left ({left >> 10} KiB)\n"
        )
        if low is None or high is None:
            sys.stdout.write("[stack] a level's cost: this place does not say\n")
        else:
            sys.stdout.write(
                f"[stack] read path: {low} bytes at 100 steps, {high} at 250: "
                f"{(high - low) / 150:.0f} bytes a level\n"
            )
    if low is not None and high is not None:
        assert high > low


THREE_HUNDRED_LEARNING = """
con.execute("CREATE TABLE d AS SELECT * FROM (VALUES (1.0::DOUBLE), (3.0)) v(a)")


class Mean(sq.Step):
    def to_learn(self, x):
        return {"m": sq.agg.mean(x)}

    def to_apply(self, x, learned):
        return x - learned.m + 1


chain = [Mean(["a"]) for _ in range(300)]
engine.chain_learn(chain, "d")
assert chain[-1].learned.m == {"a": 1.0}
"""


@pytest.mark.slow
@pytest.mark.xfail(
    strict=True,
    raises=subprocess.TimeoutExpired,
    reason="#131: learning dependent static steps is super-linear in DuckDB",
)
def test_three_hundred_static_steps_learning_in_a_row_learn_within_thirty_seconds():
    """300 static steps each learning on the one before, under
    max_expression_depth's 1000 levels, learn within 30 s in a child
    process. Waits on #131 (250 steps take 35 s on the Mac today)."""
    finishes_within(THREE_HUNDRED_LEARNING, 30)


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
