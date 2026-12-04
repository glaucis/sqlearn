"""The pytest main every Python test target runs (engine/bazel/pytest_main.py).

The main's test (//engine/bazel/tests/pytest:pytest_main_test): each case runs
the main as a child on one fixture file (fixtures/), placed in a scratch copy
with a pyproject.toml of one `[tool.pytest.ini_options]` line, and reads its
exit code, its output and its JUnit file. The guard fails a run on a skip not
allowed, an allowed skip that did not skip, a deselection or allowed skip of
no collected test, a test the marks deselected without a slow twin, and a run
that ran no test, each with a `Fix:` line; a test writing under a read-only
copy passes only with `--writable`; and the environment is the tests' own.

The paths come from the target's environment: SQ_MAIN, SQ_FIXTURE (one
fixture, beside the others), SQ_TOOLS_PROGRAM (a program of the tests' tools'
folder), SQ_TOOLS_BIN and SQ_GITCONFIG.
"""

import os
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path

import pytest

PLACE = "tests/test_case.py"
"""Where a fixture lies in its scratch copy."""


@dataclass(frozen=True)
class Run:
    """What one run of the main gave."""

    code: int
    output: str
    junit: Path

    def outcomes(self) -> dict[str, str]:
        """Return each test of the JUnit file and its outcome."""
        found = {}
        for case in ElementTree.parse(self.junit).getroot().iter("testcase"):
            kinds = [child.tag for child in case]
            outcome = next(
                (k for k in ("failure", "error", "skipped") if k in kinds), "passed"
            )
            found[case.get("name", "")] = outcome
        return found


def _given(name: str) -> Path:
    return Path(os.environ[name]).absolute()


def _tools() -> Path:
    """Return the tests' tools' folder, as the main makes it of its program."""
    return _given("SQ_TOOLS_PROGRAM").parent


def _copy(
    tmp_path: Path,
    fixture: str,
    *,
    read_only: bool = False,
    files: dict[str, str] | None = None,
) -> Path:
    """Return a scratch copy holding pyproject.toml and the fixture at PLACE.

    `files` maps other paths of the copy to their text.
    """
    root = tmp_path / "copy"
    (root / "tests").mkdir(parents=True)
    (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\n")
    shutil.copyfile(_given("SQ_FIXTURE").parent / fixture, root / PLACE)
    for place, text in (files or {}).items():
        (root / place).parent.mkdir(parents=True, exist_ok=True)
        (root / place).write_text(text)
    if read_only:
        for path in [*root.rglob("*"), root]:
            mode = path.stat().st_mode
            path.chmod(mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    return root


def _run(
    tmp_path: Path,
    root: Path,
    *options: str,
    marks: str = "not slow",
    test_tmpdir: bool = True,
) -> Run:
    """Run the main on the copy's PLACE as a test target does.

    Without `test_tmpdir`, TEST_TMPDIR is not set, as outside Bazel.
    """
    junit = tmp_path / "junit.xml"
    scratch = tmp_path / "test_tmpdir"
    scratch.mkdir(exist_ok=True)
    environment = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(p for p in sys.path if p),
        "TEST_TMPDIR": str(scratch),
        "XML_OUTPUT_FILE": str(junit),
        "SQ_EXPECTED_TOOLS": str(_tools()),
    }
    if not test_tmpdir:
        del environment["TEST_TMPDIR"]
    done = subprocess.run(
        [
            sys.executable,
            str(_given("SQ_MAIN")),
            "--root",
            str(root),
            "--file",
            PLACE,
            "--marks",
            marks,
            "--tools",
            str(_given("SQ_TOOLS_PROGRAM")),
            "--tools-bin",
            str(_given("SQ_TOOLS_BIN")),
            "--gitconfig",
            str(_given("SQ_GITCONFIG")),
            *options,
        ],
        capture_output=True,
        text=True,
        env=environment,
        check=False,
    )
    return Run(done.returncode, done.stdout + done.stderr, junit)


def _writable_again(root: Path) -> None:
    for path in [root, *root.rglob("*")]:
        path.chmod(path.stat().st_mode | stat.S_IWUSR)


def test_two_passing_tests_pass(tmp_path: Path) -> None:
    """A file of two passing tests exits 0, and its JUnit file holds two passes."""
    run = _run(tmp_path, _copy(tmp_path, "test_two_pass.py"))
    assert run.code == 0, run.output
    assert run.outcomes() == {"test_one": "passed", "test_two": "passed"}


def test_a_skip_not_allowed_fails(tmp_path: Path) -> None:
    """A test that skips, unlisted, fails the run, naming it and its fix."""
    run = _run(tmp_path, _copy(tmp_path, "test_skips.py"))
    assert run.code == 1, run.output
    assert f"{PLACE}::test_skips" in run.output
    assert "Fix:" in run.output


def test_an_allowed_skip_passes(tmp_path: Path) -> None:
    """The same skip, listed, passes."""
    run = _run(
        tmp_path,
        _copy(tmp_path, "test_skips.py"),
        "--allowed-skip",
        f"{PLACE}::test_skips",
    )
    assert run.code == 0, run.output


def test_an_allowed_skip_that_runs_fails(tmp_path: Path) -> None:
    """A test listed as skipping that passes fails the run: it no longer skips."""
    run = _run(
        tmp_path,
        _copy(tmp_path, "test_two_pass.py"),
        "--allowed-skip",
        f"{PLACE}::test_one",
    )
    assert run.code == 1, run.output
    assert "no longer skips" in run.output
    assert "Fix:" in run.output


def test_a_file_with_no_test_fails(tmp_path: Path) -> None:
    """A run that collected no test fails, where pytest's own exit is 5."""
    run = _run(tmp_path, _copy(tmp_path, "test_empty.py"))
    assert run.code == 1, run.output
    assert "collected no test" in run.output


def test_a_deselected_test_does_not_run(tmp_path: Path) -> None:
    """A deselection of one of two tests leaves one pass."""
    run = _run(
        tmp_path,
        _copy(tmp_path, "test_two_pass.py"),
        "--deselect",
        f"{PLACE}::test_two",
    )
    assert run.code == 0, run.output
    assert run.outcomes() == {"test_one": "passed"}


def test_a_deselection_of_no_collected_test_fails(tmp_path: Path) -> None:
    """Pytest ignores a deselection of no test it collected; the main does not."""
    run = _run(
        tmp_path,
        _copy(tmp_path, "test_two_pass.py"),
        "--deselect",
        f"{PLACE}::test_three",
    )
    assert run.code == 1, run.output
    assert f"{PLACE}::test_three" in run.output
    assert "Fix:" in run.output


def test_a_slow_test_without_a_twin_fails(tmp_path: Path) -> None:
    """A test the marks `not slow` deselected fails a target with no slow twin."""
    run = _run(tmp_path, _copy(tmp_path, "test_slow.py"))
    assert run.code == 1, run.output
    assert f"{PLACE}::test_slow" in run.output
    assert "Fix:" in run.output


def test_a_slow_test_with_a_twin_passes(tmp_path: Path) -> None:
    """The same with a slow twin passes: the twin runs it."""
    run = _run(tmp_path, _copy(tmp_path, "test_slow.py"), "--slow-twin")
    assert run.code == 0, run.output
    assert run.outcomes() == {"test_fast": "passed"}


def test_a_slow_only_file_runs_in_its_slow_tier_alone(tmp_path: Path) -> None:
    """A file whose every test is slow passes its slow tier with no twin.

    As a slow_only target runs it.
    """
    run = _run(tmp_path, _copy(tmp_path, "test_slow_only.py"), marks="slow")
    assert run.code == 0, run.output
    assert run.outcomes() == {"test_slow_one": "passed", "test_slow_two": "passed"}


def test_a_test_not_slow_in_a_slow_only_target_fails(tmp_path: Path) -> None:
    """A slow_only target fails on a test not marked slow, naming the fix.

    The slow tier with no twin: no tier would run that test.
    """
    run = _run(tmp_path, _copy(tmp_path, "test_slow.py"), marks="slow")
    assert run.code == 1, run.output
    assert f"{PLACE}::test_fast is not marked slow" in run.output
    assert "use slow = True instead of slow_only, so <name> runs it" in run.output


def test_a_write_under_a_read_only_copy_fails(tmp_path: Path) -> None:
    """A test writing at the root of a read-only copy fails without --writable."""
    root = _copy(tmp_path, "test_writes_root.py", read_only=True)
    try:
        run = _run(tmp_path, root)
    finally:
        _writable_again(root)
    assert run.code == 1, run.output
    assert not (root / "written.txt").exists()


def test_a_writable_run_writes_into_a_copy_of_the_copy(tmp_path: Path) -> None:
    """With --writable the same test passes, and the copy given is untouched."""
    root = _copy(tmp_path, "test_writes_root.py", read_only=True)
    try:
        run = _run(tmp_path, root, "--writable")
    finally:
        _writable_again(root)
    assert run.code == 0, run.output
    assert not (root / "written.txt").exists()


def test_the_environment_is_the_tests_own(tmp_path: Path) -> None:
    """HOME, git's configuration, a child Python, PATH and uv's Python.

    The child Python imports the test's packages in the test's environment
    and in one of its own.
    """
    run = _run(tmp_path, _copy(tmp_path, "test_environment.py"))
    assert run.code == 0, run.output
    assert set(run.outcomes().values()) == {"passed"}, run.output
    assert len(run.outcomes()) == 7, run.output


def test_a_deselection_drops_no_test_it_does_not_name(tmp_path: Path) -> None:
    """A --deselect of test_a drops test_a_b too, in pytest: the main names it.

    A slow twin does not explain it: test_a_b is not marked slow.
    """
    run = _run(
        tmp_path,
        _copy(tmp_path, "test_prefix.py"),
        "--slow-twin",
        "--deselect",
        f"{PLACE}::test_a",
    )
    assert run.code == 1, run.output
    assert f"{PLACE}::test_a_b was deselected" in run.output
    assert "Fix:" in run.output


def test_an_allowed_skip_the_marks_deselect_passes(tmp_path: Path) -> None:
    """An allowed skip of a slow test passes in the target that does not run it."""
    run = _run(
        tmp_path,
        _copy(tmp_path, "test_slow_skip.py"),
        "--slow-twin",
        "--allowed-skip",
        f"{PLACE}::test_slow_skips",
    )
    assert run.code == 0, run.output
    assert run.outcomes() == {"test_fast": "passed"}


def test_a_run_without_test_tmpdir_fails(tmp_path: Path) -> None:
    """Outside Bazel, with no TEST_TMPDIR, the main refuses to run."""
    run = _run(tmp_path, _copy(tmp_path, "test_two_pass.py"), test_tmpdir=False)
    assert run.code == 1, run.output
    assert "TEST_TMPDIR" in run.output
    assert "Fix:" in run.output


def test_a_child_python_finds_a_package_of_the_root(tmp_path: Path) -> None:
    """The root is on a child's PYTHONPATH: `python -m <package of the root>`.

    A package of the child's own folder comes first, as today.
    """
    root = _copy(
        tmp_path,
        "test_child_finds_the_root.py",
        files={
            "stand_in/__init__.py": "",
            "stand_in/__main__.py": 'print("the root\'s stand_in")\n',
        },
    )
    run = _run(tmp_path, root)
    assert run.code == 0, run.output


def test_git_finds_no_repository_above_a_copy(tmp_path: Path) -> None:
    """A copy inside a repository: git from its root does not read it."""
    outer = tmp_path / "outer"
    outer.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=outer, check=True)
    root = _copy(outer, "test_no_repository_above.py")
    run = _run(tmp_path, root)
    assert run.code == 0, run.output
    assert set(run.outcomes().values()) == {"passed"}, run.output
    assert len(run.outcomes()) == 2, run.output


def test_uv_runs_the_tests_python_whatever_python_version_names(
    tmp_path: Path,
) -> None:
    """A test meets a .python-version naming a version it does not run on.

    `--uv-python` is the target's version, which the macro passes on every
    target (uv_python_test holds 3.12's): `uv run` takes the test's own
    Python, never one it would download. Without it, uv looks for the version
    the file names, here one no test runs on.
    """
    root = _copy(tmp_path, "test_environment.py", files={".python-version": "3.11\n"})
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    run = _run(tmp_path, root, "--uv-python", version)
    assert run.code == 0, run.output
    assert set(run.outcomes().values()) == {"passed"}, run.output

    (tmp_path / "without").mkdir()
    without = _run(tmp_path / "without", root)
    assert without.code != 0, without.output
    assert without.outcomes()["test_uv_runs_the_tests_python"] == "failure"


def test_a_child_pytest_keeps_its_folders_in_the_tests_own(tmp_path: Path) -> None:
    """A child `pytest -n 2` makes no folder in the shared temporary root."""
    run = _run(tmp_path, _copy(tmp_path, "test_child_pytest.py"))
    assert run.code == 0, run.output
    assert set(run.outcomes().values()) == {"passed"}, run.output


def test_a_tree_root_that_is_writable_is_refused(tmp_path: Path) -> None:
    """The main refuses `--root tree` with `--writable`, as the macro does."""
    run = _run(
        tmp_path, _copy(tmp_path, "test_two_pass.py"), "--root", "tree", "--writable"
    )
    assert run.code != 0 and "Fix:" in run.output and "--writable" in run.output, (
        run.output
    )


if __name__ == "__main__":
    # pytest's temporary folders in the test's own, as the main puts them:
    # the shared default root's clean-up races other runs.
    basetemp = Path(os.environ["TEST_TMPDIR"]) / "pytest"
    sys.exit(
        pytest.main(
            [__file__, "-p", "no:cacheprovider", "-q", "--basetemp", str(basetemp)]
        )
    )
