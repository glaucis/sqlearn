"""The helpers of the step contract's tests (#126): the session reset, the
step-by-step oracle, and a bound on a call that might hang.

Every case of #126's catalogue ends in exactly one of: the step-by-step
answer (`assert_step_by_step`), a refusal naming the step and its position
(`assert_refused`), or the user's own interrupt.
"""

import itertools
import subprocess
import sys
import threading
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


@pytest.fixture(autouse=True)
def fresh_session():
    """Each test starts and leaves the session at its defaults."""
    engine._reset_session()
    yield
    engine._reset_session()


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
        bounded(work)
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


def bounded(work: Callable[[], object], seconds: float = 60) -> object:
    """Run `work` in another thread, bounded at `seconds`: a hang is a
    failure here, never a stuck test. Return what it returned, or raise what
    it raised."""
    done: list[object] = []
    errors: list[BaseException] = []

    def run() -> None:
        try:
            done.append(work())
        except BaseException as error:  # noqa: BLE001 - raised in the test
            errors.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout=seconds)
    assert not thread.is_alive(), "the call hangs"
    if errors:
        raise errors[0]
    return done[0] if done else None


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


def finishes_within(code: str, seconds: float) -> None:
    """Run `code` in a child Python (the engine loaded as `engine`, its
    connection as `con`), bounded at `seconds`: a case too slow to finish
    raises `subprocess.TimeoutExpired`, the child killed, never a thread
    left running in the test's own process."""
    subprocess.run(
        [sys.executable, "-c", _CHILD_PREAMBLE + code],
        check=True,
        timeout=seconds,
        capture_output=True,
    )
