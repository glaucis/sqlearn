"""The helpers of the step contract's tests (#126): the session reset, every
test bounded against a hang, the step-by-step oracle, and a slow case run
in a bounded child process.

Every case of #126's catalogue ends in exactly one of: the step-by-step
answer (`assert_step_by_step`), a refusal naming the step and its position
(`assert_refused`), or the user's own interrupt.
"""

import faulthandler
import itertools
import subprocess
import sys
from collections.abc import Callable
from typing import Any

import _duckdb
import duckdb
import numpy as np
import pytest

from sqlearn import _native
from sqlearn.errors import InternalError, SqlearnError, StepError

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)

Row = tuple[object, ...]

# The tables the oracle writes, numbered across a test.
_tables = itertools.count()


# Every contract test's bound: past it the process dumps every thread's
# traceback and exits, so a hang fails the test target, never stalls it,
# and no run left holding sqlearn's run lock can stall the next test or the
# fixture's reset (the process is gone). Above the 120 s a slow case gives
# its child process (`finishes_within`).
HANG_BOUND = 240

# Where a hang's dump goes, set by `fresh_session` for a bound re-armed
# inside a test (the generated tests' bound an example).
hang_stderr: int | None = None


def _real_stderr(config: pytest.Config) -> int | None:
    """Return a file descriptor of the real stderr, past pytest's capture:
    the copy pytest's faulthandler plugin takes when pytest starts (its
    stash). Under fd capture, fd 2 is a file pytest reads only when the test
    ends, which a hang's exit never reaches. None when the plugin is off
    (`-p no:faulthandler`): the dump then goes to sys.stderr, and under
    capture it is lost, though the bound still ends the hang."""
    try:
        from _pytest import faulthandler as plugin

        return config.stash[plugin.fault_handler_stderr_fd_key]
    except (ImportError, AttributeError, KeyError):
        return None


@pytest.fixture(autouse=True)
def fresh_session(request: pytest.FixtureRequest):
    """Each test starts and leaves the session at its defaults, its whole
    run, the reset after it included, bounded at `HANG_BOUND` seconds: past
    it every thread's traceback, the test's own frame among them, goes to
    the real stderr and the process exits."""
    global hang_stderr
    stderr = hang_stderr = _real_stderr(request.config)
    if stderr is None:
        faulthandler.dump_traceback_later(HANG_BOUND, exit=True)
    else:
        faulthandler.dump_traceback_later(HANG_BOUND, exit=True, file=stderr)
    try:
        engine._reset_session()
        yield
        engine._reset_session()
    finally:
        faulthandler.cancel_dump_traceback_later()


def relation(result: object) -> duckdb.DuckDBPyRelation:
    """Return what `apply` handed back with no `out=`: DuckDB's lazy
    relation, as the session's default is."""
    assert isinstance(result, duckdb.DuckDBPyRelation)
    return result


def make(name: str, sql: str) -> str:
    """Write a table from `sql` (a SELECT) and return its name."""
    engine._connection().execute(f'CREATE TABLE "{name}" AS {sql}')
    return name


def by_hand(steps: list[Any], source: str) -> tuple[list[Any], duckdb.DuckDBPyRelation]:
    """Learn each step alone on the previous one's output written to a
    table; return the steps learned and the last output (Part 3's
    differential oracle)."""
    learned, current = [], source
    for step in steps:
        learned.append(step.learn(current))
        name = f"hand_{next(_tables)}"
        relation(step.apply(current)).create(name)
        current = name
    return learned, engine._connection().sql(f'SELECT * FROM "{current}"')


def assert_same_rows(got: list[Row], expected: list[Row]) -> None:
    """Assert two lists of rows equal, NaN equal to NaN."""
    assert len(got) == len(expected), (got, expected)
    for one, other in zip(got, expected, strict=True):
        assert len(one) == len(other), (one, other)
        for a, b in zip(one, other, strict=True):
            if isinstance(a, float) and isinstance(b, float) and np.isnan(a):
                assert np.isnan(b), (got, expected)
            else:
                assert a == b, (got, expected)


def assert_step_by_step(fresh: Callable[[], list[Any]], source: str) -> list[Any]:
    """Learn and apply a chain of `fresh()` steps, then the same steps one by
    one on tables: the chain's learned values and output must be the
    step-by-step answer. Return the chain's steps."""
    chain = fresh()
    engine.chain_learn(chain, source)
    alone, expected = by_hand(fresh(), source)
    for mine, theirs in zip(chain, alone, strict=True):
        assert repr(mine.learned) == repr(theirs.learned)
    out = relation(engine.chain_apply(chain, source))
    assert out.columns == expected.columns
    assert_same_rows(out.fetchall(), expected.fetchall())
    return chain


def assert_refused(
    work: Callable[[], object],
    *,
    step: str | None = None,
    position: int | None = None,
    kind: type[BaseException] = SqlearnError,
    says: str | None = None,
) -> BaseException:
    """Run `work` and assert it refuses: a `SqlearnError` (a `StepError` when
    `step` is given, naming it and its position) in the what/Why/Fix form,
    never an internal error. Return the error."""
    with pytest.raises(kind) as caught:
        work()
    error = caught.value
    message = str(error)
    assert "Why:" in message, message
    assert "Fix:" in message, message
    assert not isinstance(error, InternalError), message
    if step is not None:
        assert isinstance(error, StepError), message
        assert error.step == step, (error.step, message)
    if position is not None:
        assert isinstance(error, StepError), message
        assert error.position == position, (error.position, message)
    if says is not None:
        assert says in message, message
    return error


# Run in a child Python by `finishes_within`: the engine, as the tests load
# it, before the case's own code.
_CHILD_PREAMBLE = """
import _duckdb
import duckdb
import sqlearn as sq
from sqlearn import _native
engine = _native.load(_duckdb.__file__)
con = engine._connection()
"""


def finishes_within(code: str, seconds: float, before: str = "") -> None:
    """Run `code` in a child Python (the engine loaded as `engine`, its
    connection as `con`; `before` run first, ahead of sqlearn's import),
    bounded at `seconds`: a case too slow to finish raises
    `subprocess.TimeoutExpired`, the child killed, never a thread left
    running in the test's own process; a child that fails is an
    AssertionError showing its stderr."""
    done = subprocess.run(
        [sys.executable, "-c", before + _CHILD_PREAMBLE + code],
        check=False,
        timeout=seconds,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, f"the child exited {done.returncode}:\n{done.stderr}"
