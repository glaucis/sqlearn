"""The main of every Python test target (engine/bazel/pytest.bzl).

Run as:

    pytest_main.py --root <copy | tree> --file <place> --marks <expression>
        --tools <a program of the tests' tools> --tools-bin <tools_bin>
        --gitconfig <file> [--slow-twin] [--writable]
        [--allowed-skip <id>] [--deselect <id>]

It finds the root the test runs from: the copy's real path
(engine/bazel/tree.bzl), or with `--root tree` the checkout the test file's
real path lies in; with `--writable`, a copy of the copy made in
TEST_TMPDIR, for a test that writes under the root. It sets the tests'
environment (docs/plans/archived/2026-12-04-bazel-part-3-python-tests-and-wheel.md,
"Settled before this plan"): PATH the tests' tools (just and uv, then the
locked tools, then the environment's bin/), the programs of the packages
imported (a folder of links in TEST_TMPDIR, also PYTHONUSERBASE's, where
`python -m ruff` finds its binary), then the system's folders; HOME the
test's own TEST_TMPDIR (a run without it fails); git's configuration
tests/bazel.gitconfig alone; PYTHONPATH the root, then the test's import
path, so a child started as sys.executable imports what the test does, and
no PYTHONSAFEPATH; VIRTUAL_ENV the test's Python's environment, as `uv run`
sets it; UV_PYTHON the test's version (`--uv-python`, which the macro
passes on every target, 3.12's too: from a copy, uv's search for
`.python-version` climbs into Bazel's execution root), and
UV_PYTHON_DOWNLOADS never; SQ_TOOLS
the locked tools; in a copy, GIT_CEILING_DIRECTORIES the
root's parent, so git never reads the checkout through Bazel's execroot;
sys.executable a Python made in
TEST_TMPDIR that imports what the test does even in an environment of its
own. Then it runs pytest
on the one file from the root, with the root's pyproject.toml, its temporary
folders (`--basetemp`) in TEST_TMPDIR, and a child pytest's too (its
temporary root, PYTEST_DEBUG_TEMPROOT, TEST_TMPDIR), and a guard
that fails the run, each with a `Fix:` line, on:

- a skip not allowed (an xfail is not a skip);
- an allowed skip that ran and did not skip;
- a test deselected that the target does not list exactly, unless the marks
  deselected it (pytest's `--deselect` matches ids by their start);
- an `--allowed-skip` or `--deselect` id that names no collected test
  (pytest ignores an unknown deselection silently);
- a test the marks deselected, when the target has no slow twin to run it
  (under `slow` with no twin, a slow_only target: a test not marked slow);
- a run that collected or ran no test (pytest's exit 5 is 1 here).

An id is pytest's, under the root: `<file>::<test>`, with its parameters.
"""

import argparse
import os
import shutil
import stat
import sys
import venv
from pathlib import Path

import pytest

SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
"""The system's folders, after the tests' tools on PATH."""

TREE = "tree"
"""The `--root` of a test run from the checkout itself."""


MARKS = {
    "not slow": True,
    "slow": False,
}
"""The marks a target runs, each with whether a test it deselects carries
`slow`: the macro gives `not slow` to `<name>` and `slow` to `<name>_slow`."""


class Guard:
    """The pytest plugin that holds a run to what its target lists."""

    def __init__(
        self, allowed: list[str], deselected: list[str], marks: str, twin: bool
    ) -> None:
        self.allowed = set(allowed)
        self.deselected = set(deselected)
        self.marks = marks
        self.twin = twin
        self.collected: set[str] = set()
        self.selected: set[str] = set()
        self.skipped: set[str] = set()
        self.by_marks: list[str] = []
        self.unlisted: list[str] = []
        self.ran = 0
        self.problems: list[str] = []

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self, items: list[pytest.Item]) -> None:
        """Note every test collected, before any deselection."""
        self.collected.update(item.nodeid for item in items)

    def pytest_deselected(self, items: list[pytest.Item]) -> None:
        """Sort each test deselected: listed, explained by the marks, or neither.

        pytest's `--deselect` drops every test whose id starts with the one
        given, so `f.py::test_a` drops `f.py::test_a_b` too: a test deselected
        that is not listed exactly is one the marks must explain.
        """
        for item in items:
            if item.nodeid in self.deselected:
                continue
            slow = item.get_closest_marker("slow") is not None
            if slow == MARKS[self.marks]:
                self.by_marks.append(item.nodeid)
            else:
                self.unlisted.append(item.nodeid)

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        """Note the tests that run, once the deselections are made."""
        self.selected.update(item.nodeid for item in session.items)

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        """Note a file or class skipped whole at its collection."""
        if report.skipped:
            self.skipped.add(report.nodeid)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Note each test that skipped, and each that ran."""
        if report.skipped and not hasattr(report, "wasxfail"):
            self.skipped.add(report.nodeid)
        elif report.when == "call":
            self.ran += 1

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        """Gather the problems of the run, once it is over."""
        del session
        for id in sorted(self.skipped - self.allowed):
            self.problems.append(
                f"{id} skipped, and its target does not allow it to.\n"
                "Fix: give the test what it lacks (a declared file, a tool through "
                "@sq_test_tools), or list it in the target's allowed_skips with "
                "its reason (engine/bazel/pytest.bzl)"
            )
        for kind, ids in (
            ("--allowed-skip", self.allowed),
            ("--deselect", self.deselected),
        ):
            for id in sorted(ids - self.collected):
                self.problems.append(
                    f"{kind} {id} names no test collected.\n"
                    "Fix: name a test of the file, <file>::<test> with its "
                    "parameters, or take it out of the target's list"
                )
        for id in sorted(self.unlisted):
            self.problems.append(
                f"{id} was deselected, though the target does not list it and "
                f"the marks {self.marks!r} do not explain it.\n"
                "Fix: list it exactly in the target's deselect (pytest's "
                "--deselect drops every test whose id starts with the one given)"
            )
        # A test the marks deselected runs in the twin, where its skip is checked.
        for id in sorted((self.allowed & self.selected) - self.skipped):
            self.problems.append(
                f"{id} no longer skips, though its target allows it to.\n"
                "Fix: take it out of the target's allowed_skips"
            )
        if not self.twin and self.marks == "slow":
            # The slow tier alone: a slow_only target, whose file no fast
            # tier runs.
            for id in sorted(self.by_marks):
                self.problems.append(
                    f"{id} is not marked slow, and its target runs the slow tier "
                    "alone (slow_only), so no tier runs it.\n"
                    "Fix: mark it slow, or use slow = True instead of slow_only, "
                    "so <name> runs it (engine/bazel/pytest.bzl)"
                )
        elif not self.twin:
            for id in sorted(self.by_marks):
                self.problems.append(
                    f"{id} was deselected by the marks, and its target has no "
                    "slow twin to run it.\n"
                    "Fix: slow = True on the target (engine/bazel/pytest.bzl), "
                    "which runs it in <name>_slow"
                )


def _arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", required=True)
    parser.add_argument("--file", required=True)
    parser.add_argument("--marks", required=True, choices=sorted(MARKS))
    parser.add_argument("--tools", required=True)
    parser.add_argument("--tools-bin", required=True)
    parser.add_argument("--gitconfig", required=True)
    parser.add_argument("--slow-twin", action="store_true")
    parser.add_argument("--writable", action="store_true")
    parser.add_argument("--uv-python")
    parser.add_argument("--allowed-skip", action="append", default=[])
    parser.add_argument("--deselect", action="append", default=[])
    return parser.parse_args(argv)


def _root(given: str, place: str, scratch: Path, writable: bool) -> Path:
    """Return the folder the test runs from: where its file really lies.

    In the runfiles the test file is a link: to the checkout's file in tree
    mode; to the copy's file, which Bazel made, in copy mode (the sandbox
    stages a folder Bazel made as a folder of links to its files). The root
    is the folder its real path lies in at its place, so the test's own
    `Path(__file__).resolve().parents[n]` finds the same folder.
    """
    if given == TREE and writable:
        sys.exit(
            "--root tree runs from the checkout, which a test may not write, "
            "and --writable copies a copy.\n"
            "Fix: drop one, as the macro asks (engine/bazel/pytest.bzl)"
        )
    real = (Path(place) if given == TREE else Path(given) / place).resolve()
    root = real.parents[len(Path(place).parts) - 1]
    if real != (root / place).resolve() or not real.is_file():
        sys.exit(
            f"{given} holds no {place} at that place (it is {real}).\n"
            "Fix: the copy holds the target's src at its place (engine/bazel/tree.bzl)"
        )
    if writable:
        copy = scratch / "root"
        # The copy of the copy is made writable: Bazel's outputs are read-only.
        shutil.copytree(root, copy, symlinks=False)
        for path in [copy, *copy.rglob("*")]:
            path.chmod(path.stat().st_mode | stat.S_IWUSR)
        root = copy
    return root


def _scripts(imports: list[str], base: Path) -> Path:
    """Return a folder of links to the programs of the packages imported.

    rules_python puts a wheel's programs (its `.data/scripts`, ruff's binary)
    in `bin/` beside the package's `site-packages/`, where no Python looks:
    `python -m ruff` looks in the user scheme's scripts folder among others,
    `<PYTHONUSERBASE>/bin`, which this folder is, as `.venv/bin` holds them.
    """
    scripts = base / "bin"
    scripts.mkdir(parents=True, exist_ok=True)
    for entry in imports:
        if Path(entry).name != "site-packages":
            continue
        programs = Path(entry).parent / "bin"
        for program in sorted(programs.iterdir()) if programs.is_dir() else []:
            link = scripts / program.name
            if not link.exists():
                link.symlink_to(program.absolute())
    return scripts


def _child_python(imports: list[str], base: Path) -> Path:
    """Return a Python that imports what the test does, whatever its environment.

    rules_python's environment finds the test's packages through the runfiles'
    variables (RUNFILES_DIR), which a child given an environment of its own
    has not. This environment, made in TEST_TMPDIR, names the same import
    path in a `.pth` file, as a `.venv` interpreter finds its packages: it is
    the tests' sys.executable.

    Two differences from a `.venv`: sys.executable no longer lies under
    VIRTUAL_ENV (rules_python's environment, which `uv run` takes); and the
    root is not in the `.pth`, so a child given an environment of its own
    imports `validation` or `tests` only through its working folder, as a
    `.venv` interpreter does.
    """
    folder = base / "child"
    venv.EnvBuilder(symlinks=True, with_pip=False).create(folder)
    packages = sorted((folder / "lib").glob("python3.*/site-packages"))
    if len(packages) != 1:
        sys.exit(
            f"{folder} holds no one site-packages folder: {packages}.\n"
            "Fix: the Python of the test is CPython 3, as rules_python's is"
        )
    (packages[0] / "sq_imports.pth").write_text("".join(f"{e}\n" for e in imports))
    return folder / "bin" / "python3"


def _environment(arguments: argparse.Namespace, scratch: Path, root: Path) -> None:
    """Set the tests' environment, before the run starts.

    The root is on PYTHONPATH, so a child imports `validation` from any
    folder. rules_python's PYTHONSAFEPATH=1 is taken away: a child started as
    `python -m <package>` then finds its current folder's package first, as a
    `.venv` interpreter does today, before the root's.

    VIRTUAL_ENV is the test's own environment (rules_python's venv, its
    `pyvenv.cfg`), and its `bin/` is on PATH after the tests' tools, as
    `uv run` sets them today: `uv run --no-project python` in a recipe then
    runs the test's Python, never one uv would download or find elsewhere.
    """
    tools = Path(arguments.tools).absolute().parent
    tools_bin = Path(arguments.tools_bin).resolve()
    here = Path(__file__).absolute().parent
    imports = [
        str(Path(entry).absolute())
        for entry in sys.path
        if entry and Path(entry).absolute() != here
    ]
    scripts = _scripts(imports, scratch / "python")
    child = _child_python(imports, scratch / "python")
    environment = Path(sys.prefix).absolute()
    if not (environment / "pyvenv.cfg").is_file():
        sys.exit(
            f"The test's Python ({sys.executable}) is not in an environment of "
            f"its own: {environment} holds no pyvenv.cfg.\n"
            "Fix: run it as a py_test of rules_python, which makes one "
            "(engine/bazel/pytest.bzl)"
        )
    os.environ.pop("PYTHONSAFEPATH", None)
    os.environ.update(
        {
            "PATH": os.pathsep.join(
                [
                    str(tools),
                    str(tools_bin),
                    str(environment / "bin"),
                    str(scripts),
                    *SYSTEM_PATH,
                ]
            ),
            "VIRTUAL_ENV": str(environment),
            "PYTHONUSERBASE": str(scripts.parent),
            "HOME": str(scratch),
            "GIT_CONFIG_GLOBAL": str(Path(arguments.gitconfig).absolute()),
            "GIT_CONFIG_NOSYSTEM": "1",
            "PYTHONPATH": os.pathsep.join([str(root), *imports]),
            "PYTHONDONTWRITEBYTECODE": "1",
            "SQ_TOOLS": str(tools_bin),
            # pytest's temporary root for a child pytest, which gets no
            # --basetemp: `pytest -n 2`'s controller makes its base folder
            # there, never in the shared pytest-of-<user>.
            "PYTEST_DEBUG_TEMPROOT": str(scratch),
        }
    )
    if arguments.uv_python:
        # `uv run` takes the test's own Python, never one it would fetch,
        # nor the version a `.python-version` above the root names: from a
        # copy, uv's upward search for one reaches Bazel's execution root.
        os.environ["UV_PYTHON"] = arguments.uv_python
    # Never a Python uv would download: one it cannot find fails at once.
    os.environ["UV_PYTHON_DOWNLOADS"] = "never"
    if arguments.root != TREE:
        # The copy lies under Bazel's execroot, whose links lead to the
        # checkout's .git: git's search for a repository stops at the root,
        # so a git read there fails, never reading the checkout. A repository
        # a test makes below the root is still found.
        os.environ["GIT_CEILING_DIRECTORIES"] = str(root.parent)
    sys.dont_write_bytecode = True
    sys.executable = str(child)


def main(argv: list[str]) -> int:
    """Run the one test file; return 0 when it and the guard pass."""
    arguments = _arguments(argv)
    if not os.environ.get("TEST_TMPDIR"):
        sys.exit(
            "TEST_TMPDIR is not set: the test has no folder of its own for HOME "
            "and its copies.\n"
            "Fix: run it through Bazel (tools/bin/bazel test <target>), which sets it"
        )
    scratch = Path(os.environ["TEST_TMPDIR"]).absolute()
    root = _root(arguments.root, arguments.file, scratch, arguments.writable)
    _environment(arguments, scratch, root)
    os.chdir(root)

    options = [
        str(root / arguments.file),
        "-c",
        str(root / "pyproject.toml"),
        "--rootdir",
        str(root),
        "-p",
        "no:cacheprovider",
        # pytest's temporary folders in the test's own: its default root,
        # pytest-of-<user> in the system's temporary folder, is shared by
        # every target running at once, and each run's clean-up there removes
        # the others' folders under them, failing a passed run at its end.
        "--basetemp",
        str(scratch / "pytest"),
        "-m",
        arguments.marks,
    ]
    if os.environ.get("XML_OUTPUT_FILE"):
        options += ["--junitxml", os.environ["XML_OUTPUT_FILE"]]
    for id in arguments.deselect:
        options += ["--deselect", id]

    guard = Guard(
        arguments.allowed_skip,
        arguments.deselect,
        arguments.marks,
        arguments.slow_twin,
    )
    code = int(pytest.main(options, plugins=[guard]))
    if code == pytest.ExitCode.NO_TESTS_COLLECTED or (code == 0 and not guard.ran):
        guard.problems.append(
            f"{arguments.file} collected no test, or ran none, under the marks "
            f"{arguments.marks!r}.\n"
            "Fix: a target runs at least one test: give the file one, or take its "
            "target away (not_ported, engine/bazel/pytest.bzl)"
        )
    for problem in guard.problems:
        print(f"\n{problem}", file=sys.stderr)  # noqa: T201
    if guard.problems and code in (0, pytest.ExitCode.NO_TESTS_COLLECTED):
        return 1
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
