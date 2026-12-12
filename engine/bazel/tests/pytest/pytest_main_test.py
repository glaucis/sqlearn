"""The pytest main every Python test target runs (engine/bazel/pytest_main.py).

The main's test (//engine/bazel/tests/pytest:pytest_main_test): each case runs
the main as a child on one fixture file (fixtures/), placed in a scratch copy
with a pyproject.toml of one `[tool.pytest.ini_options]` line, and reads its
exit code, its output and its JUnit file. The guard fails a run on a skip not
allowed, an allowed skip that did not skip, a deselection or allowed skip of
no collected test, a test the marks deselected without a slow twin, and a run
that ran no test, each with a `Fix:` line; a copy runs from a copy of itself
with no checkout's file above it, read-only unless `--writable`; a Python
outside Bazel's outputs is refused; and the environment is the tests' own.

The paths come from the target's environment: SQ_MAIN, SQ_FIXTURE (one
fixture, beside the others), SQ_TOOLS_PROGRAM (a program of the tests' tools'
folder), SQ_TOOLS_BIN and SQ_GITCONFIG.
"""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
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
    scratch: Path | None = None,
    prefix: Path | None = None,
    shard: tuple[int, int, Path] | None = None,
) -> Run:
    """Run the main on the copy's PLACE as a test target does.

    Without `test_tmpdir`, TEST_TMPDIR is not set, as outside Bazel;
    `scratch` is the TEST_TMPDIR given, `tmp_path / "test_tmpdir"` unless
    named. With `prefix`, the main runs with that folder as its sys.prefix.
    With `shard` (its index, the number of shards, the status file), it runs
    as one shard of a sharded target; without, as a target not sharded.
    """
    junit = tmp_path / "junit.xml"
    scratch = scratch or tmp_path / "test_tmpdir"
    scratch.mkdir(parents=True, exist_ok=True)
    environment = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(p for p in sys.path if p),
        "TEST_TMPDIR": str(scratch),
        "XML_OUTPUT_FILE": str(junit),
        "SQ_EXPECTED_TOOLS": str(_tools()),
    }
    for name in ("TEST_SHARD_INDEX", "TEST_TOTAL_SHARDS", "TEST_SHARD_STATUS_FILE"):
        environment.pop(name, None)
    if shard is not None:
        index, total, status = shard
        environment["TEST_SHARD_INDEX"] = str(index)
        environment["TEST_TOTAL_SHARDS"] = str(total)
        environment["TEST_SHARD_STATUS_FILE"] = str(status)
    if not test_tmpdir:
        del environment["TEST_TMPDIR"]
    main = str(_given("SQ_MAIN"))
    start = [sys.executable, main]
    if prefix is not None:
        start = [
            sys.executable,
            "-c",
            "import runpy, sys; "
            f"sys.prefix = {str(prefix)!r}; sys.argv[0] = {main!r}; "
            f"runpy.run_path({main!r}, run_name='__main__')",
        ]
    done = subprocess.run(
        [
            *start,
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


def test_a_shard_runs_its_part_of_the_cases(tmp_path: Path) -> None:
    """Three shards of seven cases run 3, 2 and 2, together all seven.

    Each touches Bazel's status file.
    """
    root = _copy(tmp_path, "test_seven.py")
    ran: list[set[str]] = []
    for index in range(3):
        status = tmp_path / f"status-{index}"
        run = _run(tmp_path / f"shard-{index}", root, shard=(index, 3, status))
        assert run.code == 0, run.output
        assert status.exists(), run.output
        outcomes = run.outcomes()
        assert set(outcomes.values()) == {"passed"}, run.output
        ran.append(set(outcomes))
    assert [len(cases) for cases in ran] == [3, 2, 2]
    assert ran[0] | ran[1] | ran[2] == {f"test_case[{n}]" for n in range(7)}


def test_a_shard_past_the_files_cases_passes(tmp_path: Path) -> None:
    """The eighth of eight shards of seven cases runs none, and passes."""
    status = tmp_path / "status"
    run = _run(tmp_path, _copy(tmp_path, "test_seven.py"), shard=(7, 8, status))
    assert run.code == 0, run.output
    assert status.exists(), run.output


def test_a_sharded_file_runs_whole_without_shards(tmp_path: Path) -> None:
    """The same file, run with no shard variables, runs all seven cases."""
    run = _run(tmp_path, _copy(tmp_path, "test_seven.py"))
    assert run.code == 0, run.output
    assert run.outcomes() == {f"test_case[{n}]": "passed" for n in range(7)}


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


# Windows keeps no folder read-only (a folder's read-only attribute refuses
# no new file in it): a copy's files stay read-only there, its folders do not,
# so a write of a new file at the root is not refused (part 8b's task 10).
# A loss on Windows: a test there may write a new file into its copy unseen.
# These two cases hold the read-only copy on macOS and Linux alone.
_READ_ONLY_FOLDERS = pytest.mark.skipif(
    sys.platform == "win32", reason="Windows keeps no folder read-only"
)


@_READ_ONLY_FOLDERS
def test_a_write_under_a_read_only_copy_fails(tmp_path: Path) -> None:
    """A test writing at the root of a read-only copy fails without --writable."""
    root = _copy(tmp_path, "test_writes_root.py", read_only=True)
    try:
        run = _run(tmp_path, root)
    finally:
        _writable_again(root)
    assert run.code == 1, run.output
    assert not (root / "written.txt").exists()


def _checkout(folder: Path) -> Path:
    """Return a folder holding each file a tool searches upward for.

    A justfile with a recipe, a repository, `.python-version`,
    `pyproject.toml` and `uv.lock`, as a checkout above Bazel's execution
    root offers them.
    """
    folder.mkdir(parents=True)
    (folder / "justfile").write_text("checkouts-recipe:\n    echo checkout\n")
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    (folder / ".python-version").write_text("3.12\n")
    (folder / "pyproject.toml").write_text("[project]\nname = 'checkout'\n")
    (folder / "uv.lock").write_text("version = 1\n")
    return folder


def test_no_checkout_file_lies_above_the_root(tmp_path: Path) -> None:
    """A copy given under a checkout runs where none of its files lie above.

    Inside the test, no ancestor of the root holds a justfile, `.git`,
    `.python-version`, `pyproject.toml` or `uv.lock`, and `just --summary`
    fails with "No justfile found", not the checkout's recipes.
    """
    root = _copy(_checkout(tmp_path / "checkout"), "test_no_checkout_above.py")
    run = _run(tmp_path, root)
    assert run.code == 0, run.output
    assert run.outcomes() == {
        "test_no_checkout_file_lies_above_the_root": "passed",
        "test_just_finds_no_justfile_from_the_root": "passed",
    }, run.output


def test_a_test_tmpdir_under_a_checkout_is_not_where_the_copy_runs(
    tmp_path: Path,
) -> None:
    """A TEST_TMPDIR with a checkout's files above it is passed over.

    As where the execution root holds the checkout's links above it: the
    copy of the copy goes into a folder of tempfile's instead.
    """
    checkout = _checkout(tmp_path / "checkout")
    root = _copy(checkout, "test_no_checkout_above.py")
    run = _run(tmp_path, root, scratch=checkout / "_tmp" / "test_tmpdir")
    assert run.code == 0, run.output
    assert run.outcomes() == {
        "test_no_checkout_file_lies_above_the_root": "passed",
        "test_just_finds_no_justfile_from_the_root": "passed",
    }, run.output


@_READ_ONLY_FOLDERS
def test_a_read_only_copy_stays_read_only(tmp_path: Path) -> None:
    """A write at the root fails without --writable, the copy given writable."""
    run = _run(tmp_path, _copy(tmp_path, "test_read_only_root.py"))
    assert run.code == 0, run.output
    assert run.outcomes() == {
        "test_a_new_file_at_the_root_is_refused": "passed",
        "test_a_file_of_the_root_is_refused": "passed",
    }, run.output


def test_a_python_outside_bazels_outputs_is_refused(tmp_path: Path) -> None:
    """A Python whose environment lies outside Bazel's outputs is refused.

    The stand-in environment has its own pyvenv.cfg, of a Python whose home
    is /usr, in a folder of tempfile's: neither in the test's runfiles nor
    in Bazel's output base.
    """
    outside = Path(tempfile.mkdtemp(prefix="sq-stand-in-"))
    try:
        (outside / "pyvenv.cfg").write_text("home = /usr/bin\n")
        run = _run(tmp_path, _copy(tmp_path, "test_two_pass.py"), prefix=outside)
    finally:
        shutil.rmtree(outside)
    assert run.code != 0, run.output
    assert f"The test's Python ({outside})" in run.output, run.output
    assert "Bazel's output base" in run.output, run.output
    assert "Fix:" in run.output, run.output
    assert not run.junit.exists(), run.output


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
    """HOME, the cache root, git, a child Python, PATH and uv's Python.

    The child Python imports the test's packages in the test's environment
    and in one of its own.
    """
    run = _run(tmp_path, _copy(tmp_path, "test_environment.py"))
    assert run.code == 0, run.output
    assert set(run.outcomes().values()) == {"passed"}, run.output
    assert len(run.outcomes()) == 8, run.output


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


def test_two_copies_run_as_one_root(tmp_path: Path) -> None:
    """Two copies, each with its own file, run as one root in one pytest.

    The Python coverage gate's form: its packages' copies merged.
    """
    first = _copy(tmp_path / "first", "test_two_pass.py")
    second = _copy(tmp_path / "second", "test_two_pass.py")
    other = "tests/other/test_other.py"
    (second / other).parent.mkdir(parents=True)
    (second / PLACE).rename(second / other)
    run = _run(tmp_path, first, "--root", str(second), "--file", other)
    assert run.code == 0, run.output
    assert "4 passed" in run.output, run.output


def test_a_copy_holding_none_of_the_files_is_refused(tmp_path: Path) -> None:
    """A root that holds no file given is named, with a Fix: line."""
    empty = tmp_path / "empty"
    empty.mkdir()
    run = _run(tmp_path, _copy(tmp_path, "test_two_pass.py"), "--root", str(empty))
    assert run.code != 0 and "Fix:" in run.output and str(empty) in run.output, (
        run.output
    )


def test_the_arguments_may_come_from_a_file(tmp_path: Path) -> None:
    """`@<file>` reads one argument a line, as the gate's per-package lists."""
    listed = tmp_path / "arguments"
    listed.write_text(f"--deselect\n{PLACE}::test_two\n")
    run = _run(tmp_path, _copy(tmp_path, "test_two_pass.py"), f"@{listed}")
    assert run.code == 0, run.output
    assert run.outcomes() == {"test_one": "passed"}


def _covered(
    tmp_path: Path,
    source: str,
    floor: int,
    fixture: str = "test_covers_half.py",
    *options: str,
) -> Run:
    """Run test_covers_half.py under --coverage, with the floor given.

    Its package `pkg` has two functions, one called; coverage's
    `source_pkgs` and `fail_under` are given.
    """
    root = _copy(
        tmp_path,
        fixture,
        read_only=True,
        files={
            "pyproject.toml": (
                "[tool.pytest.ini_options]\n"
                'pythonpath = ["."]\n'
                "[tool.coverage.run]\n"
                f'source_pkgs = ["{source}"]\n'
                "[tool.coverage.report]\n"
                f"fail_under = {floor}\n"
            ),
            "pkg/__init__.py": (
                "def used():\n    return 1\n\n\ndef unused():\n    return 2\n"
            ),
        },
    )
    return _run(tmp_path, root, "--coverage", *options)


def test_coverage_below_its_floor_fails(tmp_path: Path) -> None:
    """Half the package's lines run: a floor of 100 fails, one of 50 passes.

    The report names the package's file; the copy stays read-only (the
    data goes to TEST_TMPDIR).
    """
    high = _covered(tmp_path / "high", "pkg", 100)
    assert high.code != 0, high.output
    assert "Required test coverage of 100" in high.output, high.output
    low = _covered(tmp_path / "low", "pkg", 50)
    assert low.code == 0, low.output
    # coverage may write the file as Windows spells paths (arm64's run).
    assert "pkg/__init__.py" in low.output.replace("\\", "/"), low.output


def test_coverage_that_measured_no_file_fails(tmp_path: Path) -> None:
    """A package no test imports gives no data, and the run fails.

    It says it measured no file, rather than passing on nothing.
    """
    run = _covered(tmp_path, "nothing_imports_this", 0)
    assert run.code != 0, run.output
    assert "measured no file" in run.output and "Fix:" in run.output, run.output


def test_a_slow_file_adds_its_slow_tests_to_the_same_data(tmp_path: Path) -> None:
    """`--slow-file` runs the file's slow tests in a second pass.

    Only the slow test reaches one of the two functions: without the pass a
    floor of 100 fails, with it the two passes' data together reach it.
    """
    fast = _covered(tmp_path / "fast", "pkg", 100, "test_covers_slow.py", "--slow-twin")
    assert fast.code != 0, fast.output
    both = _covered(
        tmp_path / "both",
        "pkg",
        100,
        "test_covers_slow.py",
        "--slow-twin",
        "--slow-file",
        PLACE,
    )
    assert both.code == 0, both.output
    assert "Required test coverage of 100" in both.output, both.output


def test_a_slow_file_that_is_not_a_file_given_is_refused(tmp_path: Path) -> None:
    """`--slow-file` names one of the files run, under --coverage alone."""
    run = _covered(
        tmp_path, "pkg", 0, "test_covers_slow.py", "--slow-file", "tests/x.py"
    )
    assert run.code != 0 and "Fix:" in run.output and "tests/x.py" in run.output, (
        run.output
    )


def test_two_copies_with_different_files_at_one_place_are_refused(
    tmp_path: Path,
) -> None:
    """Two copies that disagree about a file are refused, never one kept."""
    first = _copy(tmp_path / "first", "test_two_pass.py")
    second = _copy(tmp_path / "second", "test_skips.py")
    run = _run(tmp_path, first, "--root", str(second))
    assert run.code != 0, run.output
    assert "different files" in run.output and "Fix:" in run.output, run.output


def test_this_tests_root_is_its_own_folder(request: pytest.FixtureRequest) -> None:
    """The pytest running these cases takes their folder for its root."""
    # Unsandboxed (Windows' actions), a root found above would be the
    # execroot's, linked to the checkout's pyproject.toml, and the collection
    # would list the execroot while Bazel's spawn files come and go.
    root = request.config.rootpath
    assert root == Path(__file__).absolute().parent, root


if __name__ == "__main__":
    # pytest's temporary folders in the test's own, as the main puts them:
    # the shared default root's clean-up races other runs.
    basetemp = Path(os.environ["TEST_TMPDIR"]) / "pytest"
    # A config and a root of its own, never one found above: unsandboxed, on
    # Windows, the first config above is the execroot's (run 48120156907).
    config = Path(os.environ["TEST_TMPDIR"]) / "pytest.ini"
    config.write_text("[pytest]\n")
    sys.exit(
        pytest.main(
            [
                __file__,
                "-c",
                str(config),
                "--rootdir",
                str(Path(__file__).absolute().parent),
                "-p",
                "no:cacheprovider",
                "-q",
                "--basetemp",
                str(basetemp),
            ]
        )
    )
