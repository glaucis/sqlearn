"""The step contract's interrupts, threads and resources (#126, group G):
the user's interrupt at each point of a learn and an apply, DuckDB's own
interrupt while it runs, MemoryError in a step, DuckDB out of memory, two
threads sharing a step, a session reset while a step's method waits, and a
step's method running sqlearn (G6). Each case ends in the step-by-step
answer, a refusal naming the step and its position, or the user's own
interrupt (#126's rule).
"""

import re
import threading
from pathlib import Path
from typing import ClassVar

import duckdb
import pytest

import sqlearn as sq
from sqlearn.errors import SqlearnError
from tests.library._contract import (
    assert_refused,
    assert_step_by_step,
    engine,
    finishes_within,
    fresh_session,  # noqa: F401 - autouse fixture
    make,
    relation,
)


def numbers() -> str:
    """Write a table of two numbers and return its name."""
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


class Dropped(sq.Step):
    """Declared dynamic: the column less its top, the top a Python number.
    It counts its `to_apply` calls, which come only once its run has run."""

    dynamic = True
    applied: ClassVar[int] = 0

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top."""
        type(self).applied += 1
        return x - sq.fn.const(float(learned.top))


class Stopping(sq.Step):
    """Raises `error` from the method `where` names, on that method's first
    call, keeping the column it was given; otherwise as `Top`."""

    def __init__(self, cols, *, where: str, error: BaseException):
        super().__init__(cols)
        self.where = where
        self.error = error
        self.given: list[str] = []

    def stop(self, method: str, x: object = None) -> None:
        """Raise the error in `method` when it is the one named."""
        if method == self.where:
            self.given.append(str(x))
            raise self.error

    def to_learn(self, x):
        """The largest value, unless this is where it stops."""
        self.stop("to_learn", x)
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top, unless this is where it stops."""
        self.stop("to_apply", x)
        return x - learned.top

    def after_learn(self, learned):
        """Accept, unless this is where it stops."""
        self.stop("after_learn")


class DynamicStopping(Stopping):
    """Stopping declared dynamic: never inspected, so its first `to_learn`
    is in its run and its first `to_apply` the call with the real values."""

    dynamic = True

    def to_apply(self, x, learned):
        """The column less its top, a Python number, unless it stops here."""
        self.stop("to_apply", x)
        return x - sq.fn.const(float(learned.top))


# Each point of a learn: the chain, the step that stops, and the column it
# was given when it stopped ('"x"' is the inspection's stand-in).
POINTS = {
    "the planner's inspection, to_learn": (
        lambda error: [Dropped(["a"]), Stopping(["a"], where="to_learn", error=error)],
        '"x"',
    ),
    "the planner's inspection, to_apply": (
        lambda error: [Dropped(["a"]), Stopping(["a"], where="to_apply", error=error)],
        '"x"',
    ),
    "the first run": (
        lambda error: [DynamicStopping(["a"], where="to_learn", error=error)],
        '"a"',
    ),
    "between runs, the real values": (
        lambda error: [
            DynamicStopping(["a"], where="to_apply", error=error),
            sq.scale.standard(["a"]),
        ],
        '"a"',
    ),
    "the second run": (
        lambda error: [
            Dropped(["a"]),
            DynamicStopping(["a"], where="to_learn", error=error),
        ],
        '"a"',
    ),
    "after_learn": (
        lambda error: [Top(["a"]), Stopping(["a"], where="after_learn", error=error)],
        "None",
    ),
}


@pytest.mark.parametrize(
    "error", [KeyboardInterrupt, MemoryError], ids=["Ctrl-C", "MemoryError"]
)
@pytest.mark.parametrize("point", list(POINTS))
def test_an_interrupt_at_each_point_of_a_learn_is_raised_as_raised(point, error):
    """The user's interrupt (or a MemoryError) raised by a step's method at
    each point of a learn reaches the caller as the very object raised,
    leaves every step unlearned, and the session learns after. The second
    run's point is past the first run (Dropped applied with its real
    values). Break: read it as the step's failure: a StepError, or the
    learn going on as if the step were dynamic."""
    Dropped.applied = 0
    raised = error("stop")
    make_chain, given = POINTS[point]
    chain = make_chain(raised)
    source = numbers()
    with pytest.raises(error) as caught:
        engine.chain_learn(chain, source)
    assert caught.value is raised
    stopping = chain[-1] if isinstance(chain[-1], Stopping) else chain[0]
    assert isinstance(stopping, Stopping)
    assert stopping.given == [given]
    if point == "the second run":
        assert Dropped.applied > 0
    for step in chain:
        assert_refused(lambda step=step: step.apply(source), says="has not learned yet")
    assert_step_by_step(lambda: [Dropped(["a"]), Top(["a"])], source)


class Unlearned(sq.Step):
    """Learns nothing, so `apply` calls its `to_apply`: raises `error` there."""

    def __init__(self, cols, *, error: BaseException):
        super().__init__(cols)
        self.error = error

    def to_apply(self, x, learned):
        """Raise."""
        raise self.error


@pytest.mark.parametrize("out", ["relation", "numpy", "file"])
@pytest.mark.parametrize(
    "error", [KeyboardInterrupt, MemoryError], ids=["Ctrl-C", "MemoryError"]
)
def test_an_interrupt_during_an_apply_is_raised_as_raised(out, error, tmp_path: Path):
    """A step that learns nothing calls `to_apply` at `apply`: the user's
    interrupt (or a MemoryError) there reaches the caller as raised, for a
    relation, an array handed over and a file written; no file is left.
    ASSUMPTION: the file is not begun, since the steps are built before
    DuckDB writes. Break: read it as the step's failure: a StepError."""
    raised = error("stop")
    path = tmp_path / "out.parquet"
    outs = {"relation": None, "numpy": "numpy", "file": sq.out.parquet(path)}
    with pytest.raises(error) as caught:
        Unlearned(["a"], error=raised).apply(numbers(), out=outs[out])
    assert caught.value is raised
    assert not path.exists()


def gate(con: duckdb.DuckDBPyConnection) -> tuple[threading.Event, threading.Thread]:
    """Register `gate(x)` on `con`: its first call signals and waits; a
    thread then interrupts `con` and lets the call go. Return the signal
    and the thread, started."""
    started, released = threading.Event(), threading.Event()

    def call(value: float) -> float:
        if not started.is_set():
            started.set()
            released.wait(timeout=30)
        return value

    con.create_function("gate", call, ["DOUBLE"], "DOUBLE")

    def interrupt() -> None:
        try:
            if started.wait(timeout=30):
                con.interrupt()
        finally:
            released.set()

    thread = threading.Thread(target=interrupt)
    thread.start()
    return started, thread


class Gated(sq.Step):
    """Learns the top of `gate(x)` and applies `gate(x)` less it: DuckDB runs
    the user's function in the learn statement and in the apply."""

    def to_learn(self, x):
        """The largest gated value."""
        return {"top": sq.agg.max(duckdb.FunctionExpression("gate", x))}

    def to_apply(self, x, learned):
        """The gated column less its top."""
        return duckdb.FunctionExpression("gate", x) - learned.top


@pytest.mark.parametrize("out", ["learn", "numpy", "file"])
def test_duckdbs_own_interrupt_while_it_runs_is_raised_as_duckdbs(out, tmp_path: Path):
    """`con.interrupt()` from another thread while DuckDB runs the learn
    statement, an apply handed over or a file written: DuckDB's own
    InterruptException, never a refusal naming a step; the session learns
    after. Break: read DuckDB's interrupt as the step failing while
    running: a StepError."""
    source = numbers()
    con = engine._connection()
    step = Gated(["a"])
    if out != "learn":
        con.create_function("gate", lambda value: value, ["DOUBLE"], "DOUBLE")
        step.learn(source)
        con.remove_function("gate")
    work = {
        "learn": lambda: step.learn(source),
        "numpy": lambda: step.apply(source, out="numpy"),
        "file": lambda: step.apply(
            source, out=sq.out.parquet(tmp_path / "out.parquet")
        ),
    }[out]
    started, thread = gate(con)
    try:
        with pytest.raises(duckdb.InterruptException):
            work()
    finally:
        thread.join(timeout=60)
    assert started.is_set()
    assert not thread.is_alive()
    assert_step_by_step(lambda: [Top(["a"])], source)


class Calling(Top):
    """Learns the top of `stop(x)`, a Python function DuckDB runs in the
    learn statement."""

    def to_learn(self, x):
        """The largest value through the user's function."""
        return {"top": sq.agg.max(duckdb.FunctionExpression("stop", x))}


def test_an_interrupt_raised_by_hand_inside_a_python_function_is_duckdbs_error():
    """A KeyboardInterrupt raised by hand (no signal) inside a Python
    function DuckDB runs in a learn statement: duckdb-python itself turns it
    into DuckDB's InvalidInput error, its type only in the text, and the
    learn is refused naming the step running. KNOWN (#133, an upstream
    change to duckdb-python): #126's rule 3 does not hold here. A real
    SIGINT there is the user's interrupt (sqlearn's watcher, pinned in
    `test_step.py`). Break: the refusal names no step."""

    def stop(value: float) -> float:
        raise KeyboardInterrupt

    engine._connection().create_function("stop", stop, ["DOUBLE"], "DOUBLE")
    assert_refused(
        lambda: engine.chain_learn([sq.scale.standard(), Calling(["a"])], numbers()),
        step="step",
        position=2,
        says="step (step 2) fails while running. Why: DuckDB says: Invalid Input "
        "Error: Python exception occurred while executing the UDF: KeyboardInterrupt",
    )


# A learn and a file written over 100,000,000,000 rows on one thread, each
# reading the data once and spilling nothing: far past the bound on any
# machine, so only a stopped statement ends in time. The Ctrl-C is a real
# SIGINT, sent a second in from another thread.
CTRL_C = """
import os
import signal
import threading

con.execute("SET threads = 1")
con.execute("SET temp_directory = ''")
con.execute("CREATE VIEW big AS SELECT i::DOUBLE AS a FROM range(100000000000) r(i)")
con.execute("CREATE TABLE small AS SELECT 1.0::DOUBLE AS a")
imputer = sq.impute.mean(["a"])
before = None
if WRITE:
    imputer.learn("small")
    if EXISTING:
        imputer.apply("small", out=sq.out.parquet(PATH))
        with open(PATH, "rb") as file:
            before = file.read()
work = (
    (lambda: imputer.apply("big", out=sq.out.parquet(PATH)))
    if WRITE
    else (lambda: imputer.learn("big"))
)
threading.Timer(1.0, signal.raise_signal, args=(signal.SIGINT,)).start()
try:
    work()
except KeyboardInterrupt:
    pass
else:
    raise AssertionError("not interrupted")
if WRITE:
    if before is None:
        assert not os.path.exists(PATH), "a partial file was left"
    else:
        with open(PATH, "rb") as file:
            assert file.read() == before, "the file there before was changed"
    imputer.apply("small", out=sq.out.parquet(PATH))
    assert os.path.exists(PATH)
"""


@pytest.mark.slow
@pytest.mark.parametrize(
    ("write", "existing"),
    [(False, False), (True, False), (True, True)],
    ids=["learn", "file written", "file written over one"],
)
def test_a_ctrl_c_during_a_learn_stops_it_within_seconds(
    write, existing, tmp_path: Path
):
    """A Ctrl-C (a real SIGINT) one second into a learn or a file written
    whose statement would run for minutes raises KeyboardInterrupt within
    10 s, in a child process; an interrupted write leaves no file, and one
    over a file already there leaves that file byte for byte (DuckDB writes
    beside it and renames at the end); the session writes the file after.
    Break: no SIGINT watcher (#130): the statement runs to its end."""
    path = tmp_path / "big.parquet"
    finishes_within(
        f"WRITE = {write}\nEXISTING = {existing}\nPATH = {str(path)!r}\n" + CTRL_C, 10
    )


# What `test_memory_steps.py` sets: sqlearn's own connection at a 64 MB
# memory_limit on one thread, no spilling, every value distinct.
ROWS = 3_000_000


class Mode(sq.Step):
    """A user's step learning each column's most common value."""

    def default_name(self):
        """Name it "mymode"."""
        return "mymode"

    def to_learn(self, x):
        """The mode."""
        return {"m": sq.agg.mode(x)}

    def to_apply(self, x, learned):
        """The column less its mode."""
        return x - learned.m


def test_duckdb_out_of_memory_in_a_users_step_names_the_steps_learning():
    """DuckDB out of memory while a user's step learns beside a built-in
    one: refused naming both steps learning in the run, why and the fix,
    DuckDB's own first line kept. Break: DuckDB's OutOfMemoryException
    passed through unnamed."""
    sq.set_config(memory="128MB")
    con = engine._connection()
    con.execute("SET threads = 1")
    con.execute("SET temp_directory = ''")
    con.execute(
        "CREATE VIEW big AS SELECT i::DOUBLE AS x, i::DOUBLE AS y "
        f"FROM range({ROWS}) r(i)"
    )
    with pytest.raises(SqlearnError) as caught:
        engine.chain_learn([sq.scale.standard(["y"]), Mode(["x"])], "big")
    assert type(caught.value) is SqlearnError
    assert re.fullmatch(
        re.escape(
            "DuckDB ran out of memory while learning one of the steps 'standard' "
            "(step 1), 'mymode' (step 2). Why: DuckDB's memory_limit is too small "
            "for what the steps learn. Fix: give DuckDB more memory with "
            "sq.set_config(memory=...), whose half is the memory_limit of "
            "sqlearn's own connection."
        )
        + r" DuckDB says: Out of Memory Error: [^\n]*",
        str(caught.value),
    )


def test_two_threads_learning_chains_sharing_a_step_learn_one_after_the_other():
    """Two threads each learn a chain holding one shared step object, five
    times, ten rounds: every round ends as if the learns ran one after the
    other, each chain's later step learned on the shared step's output of
    its own learn, the shared step holding one of the two answers. Break:
    two learns interleaved: a later step learned on the other data's
    output."""
    first = make("d1", "SELECT * FROM (VALUES (1.0::DOUBLE), (3.0)) v(a)")
    second = make("d2", "SELECT * FROM (VALUES (10.0::DOUBLE), (30.0), (50.0)) v(a)")
    for _ in range(10):
        shared = Top(["a"])
        scaled = [shared, sq.scale.standard(["a"])]
        imputed = [shared, sq.impute.mean(["a"])]
        errors: list[BaseException] = []
        barrier = threading.Barrier(2, timeout=30)

        def learn(chain: list[object], source: str, errors=errors, barrier=barrier):
            try:
                barrier.wait()
                for _ in range(5):
                    engine.chain_learn(chain, source)
            except BaseException as error:  # noqa: BLE001 - shown after the join
                errors.append(error)

        threads = [
            threading.Thread(target=learn, args=(scaled, first)),
            threading.Thread(target=learn, args=(imputed, second)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert not any(thread.is_alive() for thread in threads), "a thread hangs"
        assert not errors, errors
        assert shared.learned.top in ({"a": 3.0}, {"a": 50.0})
        # d1 less its top: [-2, 0]; d2 less its top: [-40, -20, 0].
        assert scaled[1].learned.center == {"a": -1.0}
        assert scaled[1].learned.scale == {"a": 1.0}
        assert imputed[1].learned.value == {"a": -20.0}


class Waiting(Top):
    """A Top whose `after_learn` signals, then waits (the GIL released) for
    another thread's session reset."""

    def __init__(self, cols, *, inside: threading.Event, reset: threading.Event):
        super().__init__(cols)
        self.inside = inside
        self.reset = reset

    def after_learn(self, learned):
        """Signal and wait for the reset."""
        self.inside.set()
        self.reset.wait(timeout=30)


def test_a_session_reset_while_a_steps_method_waits_leaves_the_learn_right():
    """A step's `after_learn` waits, releasing the GIL, while another
    thread resets the session: the learn keeps its values and the reset
    ends. ASSUMPTION: a reset does not wait for a run in another thread.
    Break: the reset drops what the run holds: the values lost or a
    crash."""
    source = numbers()
    inside, reset = threading.Event(), threading.Event()
    step = Waiting(["a"], inside=inside, reset=reset)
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


class Nesting(Top):
    """A Top whose `to_learn` learns another step: sqlearn run from inside
    sqlearn (G6)."""

    def to_learn(self, x):
        """Learn another step first."""
        Top(["a"]).learn(engine._connection().sql("SELECT 1.0::DOUBLE AS a"))
        return super().to_learn(x)


def test_a_steps_method_running_sqlearn_is_refused_naming_it():
    """G6: a `to_learn` that learns another step while sqlearn runs it is
    refused, naming the step, its position and the method, never a hang
    (each way and method in `test_step.py`). Break: let the run lock pass
    its own thread again: the nested learn meets the connection mid-run."""
    assert_refused(
        lambda: engine.chain_learn([sq.scale.standard(), Nesting(["a"])], numbers()),
        step="step",
        position=2,
        says="step (step 2) ran sqlearn from its to_learn(): a step's method may "
        "not run sqlearn",
    )
    assert relation(Top(["a"]).learn("d").apply("d")).fetchall() == [
        (-2.0, 10.0),
        (0.0, 30.0),
    ]


@pytest.mark.parametrize("wrapped", [False, True], ids=["bare", "wrapped"])
def test_a_steps_error_of_its_own_database_is_the_steps_failure(wrapped):
    """A step that meets DuckDB's refusal on a database of its own did not run
    sqlearn: what it raises, that refusal or its own exception from it, is its
    failure, named with what it raised as the cause."""
    own = duckdb.connect()
    raised: list[Exception] = []

    class Owning(Top):
        """Leaves an `execute()` unfinished on a database of its own."""

        def to_learn(self, x):
            """Meet DuckDB's refusal there."""
            own.execute("FROM range(10000000)").fetchone()
            try:
                own.sql("SELECT 1").fetchall()
            except duckdb.ResourceInUseException as refusal:
                if not wrapped:
                    raised.append(refusal)
                    raise
                raised.append(ValueError("mine"))
                raise raised[-1] from refusal
            return super().to_learn(x)

    error = assert_refused(
        lambda: Owning(["a"]).learn(numbers()), step="step", position=1
    )
    assert "ran sqlearn" not in str(error), error
    assert error.__cause__ is raised[-1]
