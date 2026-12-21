"""The errors and warnings of sqlearn.errors, and the engine's user errors."""

import platform
import subprocess
import sys
import textwrap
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


# A program for a child process: sqlearn's warning, then a line that proves the
# call went on. The warning is made by the engine's own private hook.
_WARNING_PROGRAM = textwrap.dedent(
    """\
    import _duckdb
    from sqlearn import _native
    engine = _native.load(_duckdb.__file__)
    engine._warn_for_test("a default was used")
    print("after")
    """
)


def _child(
    args: list[str], stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a child Python with ``args`` and ``stdin``, its output captured."""
    return subprocess.run(
        [sys.executable, *args],
        input=stdin,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _assert_warned_and_went_on(done: subprocess.CompletedProcess[str]) -> None:
    assert done.returncode == 0, done.stderr
    assert "DefaultsUsedWarning: a default was used" in done.stderr
    assert "ImportError" not in done.stderr
    assert done.stdout == "after\n"


def test_a_warning_reaches_a_program_given_with_dash_c():
    """With no file for the caller, the warning is printed and the call goes
    on. Break: ``module_globals`` passed to ``warn_explicit``: ImportError
    ``'__main__' is not a built-in module``."""
    _assert_warned_and_went_on(_child(["-c", _WARNING_PROGRAM]))


def test_a_warning_reaches_a_program_read_from_stdin():
    """The same for a program on standard input (and the interactive prompt)."""
    _assert_warned_and_went_on(_child(["-"], stdin=_WARNING_PROGRAM))


def test_a_warning_reaches_a_cell_run_with_ipythons_globals():
    """A notebook's cell runs by ``exec`` in globals whose ``__spec__`` is
    None and whose ``__loader__`` has no ``get_source``. Break:
    ``module_globals`` passed: ValueError ``Module globals is missing a
    __spec__.loader`` (Python 3.12 only warns of it, as a DeprecationWarning,
    so the child makes that an error, as 3.14 does)."""
    driver = textwrap.dedent(
        f"""\
        class Loader:
            pass

        cell = {_WARNING_PROGRAM!r}
        namespace = {{"__name__": "__main__", "__spec__": None, "__loader__": Loader()}}
        exec(compile(cell, "<ipython-input-1-abc>", "exec"), namespace)
        """
    )
    _assert_warned_and_went_on(
        _child(["-W", "error::DeprecationWarning", "-c", driver])
    )


def test_a_warning_from_a_script_shows_its_file_line_and_source(tmp_path):
    """From a file the warning keeps the file, the line and the line's text."""
    script = tmp_path / "user_script.py"
    script.write_text(_WARNING_PROGRAM)
    done = _child([str(script)])
    _assert_warned_and_went_on(done)
    assert f"{script}:4: DefaultsUsedWarning: a default was used" in done.stderr
    assert '  engine._warn_for_test("a default was used")' in done.stderr


def test_a_warning_is_raised_as_its_class_under_w_error():
    """With ``-W error`` the call fails with the warning's own class."""
    done = _child(["-W", "error", "-c", _WARNING_PROGRAM])
    assert done.returncode == 1
    assert "sqlearn.errors.DefaultsUsedWarning: a default was used" in done.stderr
