"""The errors and warnings of sqlearn.errors, and the engine's user errors."""

import platform
import sys
import warnings
from typing import Any

import _duckdb
import duckdb
import pytest

import sqlearn as sq
from sqlearn import _native
from sqlearn.errors import (
    PACKAGE_FILES,
    DefaultsUsedWarning,
    InternalError,
    SqlearnError,
    SqlearnWarning,
    StepError,
    UndefinedMetricWarning,
)


def test_step_error_carries_its_step():
    """A StepError keeps its message, its step and its position."""
    err = StepError("m", step="scale", position=3)
    assert (err.step, err.position) == ("scale", 3)
    assert str(err) == "m"
    assert isinstance(err, SqlearnError)


def test_the_warnings_derive_from_user_warning():
    """Each warning is a SqlearnWarning, which is a UserWarning."""
    for warning in (DefaultsUsedWarning, UndefinedMetricWarning):
        assert issubclass(warning, SqlearnWarning)
        assert issubclass(warning, UserWarning)


def test_an_internal_error_is_a_sqlearn_error():
    """InternalError, a bug of sqlearn's, is a SqlearnError."""
    assert issubclass(InternalError, SqlearnError)


def test_a_user_error_from_the_engine_is_a_sqlearn_error():
    """The engine's UserError arrives as a SqlearnError of one line, no more."""
    # load binds no private name into sqlearn._native: ask the module.
    engine = _native.load(_duckdb.__file__)
    with pytest.raises(SqlearnError) as info:
        engine._raise_user_error_for_test(
            "q is 2.", "q is a share.", "Give q in 0 to 1."
        )
    assert type(info.value) is SqlearnError
    assert str(info.value) == "q is 2. Why: q is a share. Fix: Give q in 0 to 1."


def test_a_step_error_from_the_engine_names_its_step():
    """The engine's StepError arrives as a StepError with its step and position."""
    engine = _native.load(_duckdb.__file__)
    with pytest.raises(StepError) as info:
        engine._raise_step_error_for_test(
            "It failed.", "A reason.", "A fix.", "scale", 3
        )
    assert (info.value.step, info.value.position) == ("scale", 3)
    assert str(info.value) == "It failed. Why: A reason. Fix: A fix."


def _line() -> int:
    """Return the line of the call to this function."""
    return int(sys._getframe(1).f_lineno)


def _caught(call):
    """Run `call` with every warning recorded, and return what it issued."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        call()
    return caught


def test_a_warning_from_a_function_of_sqlearn_is_placed_at_its_caller():
    """A warning the engine raises under a sqlearn function lands on the user's call.

    The helper is compiled under a file name inside the package, so it stands
    for a Python function of sqlearn: the warning skips it, and the test fails
    if the skip is dropped.
    """
    engine = _native.load(_duckdb.__file__)
    namespace: dict[str, Any] = {}
    source = "def f(engine):\n    engine._warn_for_test('a default was used')\n"
    probe = PACKAGE_FILES[0] + "/_probe.py"
    exec(compile(source, probe, "exec"), namespace)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        line = _line() + 1
        namespace["f"](engine)
    assert len(caught) == 1
    assert caught[0].category is DefaultsUsedWarning
    assert str(caught[0].message) == "a default was used"
    assert caught[0].filename == __file__
    assert caught[0].lineno == line


def test_a_warning_the_engine_raises_directly_is_placed_at_the_users_line():
    """With no function of sqlearn between, the warning is on the line that called."""
    engine = _native.load(_duckdb.__file__)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        line = _line() + 1
        engine._warn_for_test("a default was used")
    assert len(caught) == 1
    assert caught[0].category is DefaultsUsedWarning
    assert caught[0].filename == __file__
    assert caught[0].lineno == line


def test_a_warning_from_the_engine_follows_the_default_filter_once_a_place():
    """The registry of the user's module makes ``default`` show a place once."""
    engine = _native.load(_duckdb.__file__)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("default")
        for _ in range(3):
            engine._warn_for_test("a default was used")
    assert len(caught) == 1


def test_a_report_of_sqlearns_bug_names_the_running_versions() -> None:
    """The versions a report of sqlearn's own bug names are sqlearn's
    ``__version__``, the DuckDB it runs and the Python running it."""
    versions = _native.report_versions()
    assert versions["sqlearn"] == sq.__version__
    assert versions["python"] == platform.python_version()
    assert versions["duckdb"].lstrip("v") == duckdb.__version__
