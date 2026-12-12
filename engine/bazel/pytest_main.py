"""The main of every Python test target (engine/bazel/pytest.bzl).

Run as:

    pytest_main.py --root <copy | tree> --file <place> --marks <expression>
        --tools <a program of the tests' tools> --tools-bin <tools_bin>
        --gitconfig <file> [--slow-twin] [--writable] [--coverage]
        [--allowed-skip <id>] [--deselect <id>] [--slow-file <place>]
        [@<file of arguments>]

`--root` and `--file` may each be given more than once, for the Python
coverage gate (//tests:coverage_test, engine/bazel/pytest.bzl): the copies
are merged into one root and one pytest runs every file, with `--coverage`
under pytest-cov (its data in TEST_TMPDIR, its floor pyproject.toml's
`[tool.coverage.report]`); a run that measured no file fails. Each
`--slow-file` (a `--file` of a target with a slow twin) is run again, its
slow tests alone, into the same coverage data, the floor judged after it. `@<file>`
reads one argument a line, as each package's list of the gate's arguments.

It finds the root the test runs from: the copy's real path
(engine/bazel/tree.bzl), or with `--root tree` the checkout the test file's
real path lies in. A copy runs from a copy of itself (`run_root`), in
TEST_TMPDIR or, when a folder above that holds one of UPWARD, in a folder of
tempfile's: Bazel's copy lies under its execution root, whose links lead to
the checkout, so a tool searching upward from it (just, git, uv) would read
the checkout's files. The copy of the copy is read-only unless `--writable`,
for a test that writes under the root. It sets the tests'
environment (docs/plans/archived/2026-12-04-bazel-part-3-python-tests-and-wheel.md,
"Settled before this plan"): PATH the tests' tools (just and uv, then the
locked tools, then the environment's bin/), the programs of the packages
imported (a folder of links in TEST_TMPDIR, also PYTHONUSERBASE's, where
`python -m ruff` finds its binary), then the system's folders; HOME the
test's own TEST_TMPDIR (a run without it fails), and SQ_CACHE, the cache
root a `just` names, a folder in it; git's configuration
tests/bazel.gitconfig alone; PYTHONPATH the root, then the test's import
path, so a child started as sys.executable imports what the test does, and
no PYTHONSAFEPATH; VIRTUAL_ENV the test's Python's environment, as `uv run`
sets it; UV_PYTHON the test's version (`--uv-python`, which the macro
passes on every target, 3.12's too: in tree mode, and in a copy that holds
the checkout's, uv reads `.python-version`), and
UV_PYTHON_DOWNLOADS never; SQ_TOOLS
the locked tools; in a copy, GIT_CEILING_DIRECTORIES the
root's parent, so git never reads a repository above the root;
sys.executable a Python made in
TEST_TMPDIR that imports what the test does even in an environment of its
own. The test's Python must be in an environment of its own, in the test's
runfiles or Bazel's output base. Then it runs pytest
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
- a run that collected or ran no test (pytest's exit 5 is 1 here), unless
  it is a shard whose part of the file's tests is empty.

Under a target with `shard_count` (engine/bazel/pytest.bzl), Bazel runs it
once a shard with TEST_SHARD_INDEX and TEST_TOTAL_SHARDS set: the main
touches TEST_SHARD_STATUS_FILE, as Bazel requires of a test that shards, and
runs only the tests left after the marks and deselections whose place in that
order is TEST_SHARD_INDEX modulo TEST_TOTAL_SHARDS. Unset, it runs them all:
the Python coverage gate, a target of its own, runs each file whole.

An id is pytest's, under the root: `<file>::<test>`, with its parameters.
"""

import argparse
import atexit
import filecmp
import os
import shutil
import stat
import sys
import sysconfig
import tempfile
import venv
from pathlib import Path

import pytest

WINDOWS = os.name == "nt"
"""Whether the tests run on Windows (part 8 of docs/plans/2026-12-03-bazel.md):
a venv's programs are in `Scripts/`, its packages in `Lib/site-packages`,
and the system's folders are SystemRoot's."""

if WINDOWS:
    _ROOT = os.environ.get("SYSTEMROOT", r"C:\Windows")
    SYSTEM_PATH = (
        rf"{_ROOT}\System32",
        _ROOT,
        rf"{_ROOT}\System32\Wbem",
        rf"{_ROOT}\System32\WindowsPowerShell\v1.0",
    )
else:
    SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
"""The system's folders, after the tests' tools on PATH."""

PROGRAMS = "Scripts" if WINDOWS else "bin"
"""The folder of an environment's programs."""

MSVC = "SQ_MSVC_"
"""The prefix of MSVC's environment (@sq_msvc's MSVC_ENV), which the macro
gives a target that runs MSVC's tools, on Windows alone (engine/bazel/pytest.bzl,
`msvc`): its PATH goes first on the test's, its other variables are set."""

TREE = "tree"
"""The `--root` of a test run from the checkout itself."""

UPWARD = ("justfile", ".git", ".python-version", "pyproject.toml", "uv.lock")
"""The files a tool searches upward for: just, git, and uv's three. None may
lie in a folder above the root a copy runs from."""

WRITE = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
"""Every write bit of a file's mode."""


MARKS = {
    "not slow": True,
    "slow": False,
}
"""The marks a target runs, each with whether a test it deselects carries
`slow`: the macro gives `not slow` to `<name>` and `slow` to `<name>_slow`."""


class Shard:
    """The pytest plugin that keeps a shard's part of the tests (TEST_SHARD_*)."""

    def __init__(self, index: int, total: int) -> None:
        self.index = index
        self.total = total
        self.dropped: set[str] = set()
        self.offered = 0

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(
        self, config: pytest.Config, items: list[pytest.Item]
    ) -> None:
        """Keep every TEST_TOTAL_SHARDS-th test from TEST_SHARD_INDEX on.

        Last, after the marks and the target's deselections, so each shard
        gets an even part of the tests that run.
        """
        self.offered = len(items)
        kept = [t for n, t in enumerate(items) if n % self.total == self.index]
        dropped = [t for n, t in enumerate(items) if n % self.total != self.index]
        self.dropped.update(item.nodeid for item in dropped)
        items[:] = kept
        if dropped:
            config.hook.pytest_deselected(items=dropped)


def _shard() -> Shard | None:
    """Return this run's shard, or None when Bazel does not shard the target.

    Touches TEST_SHARD_STATUS_FILE: Bazel fails a sharded test that does not.
    """
    total = os.environ.get("TEST_TOTAL_SHARDS")
    if not total:
        return None
    index = os.environ.get("TEST_SHARD_INDEX", "")
    if not (total.isdigit() and index.isdigit() and int(index) < int(total)):
        sys.exit(
            f"TEST_SHARD_INDEX {index!r} of TEST_TOTAL_SHARDS {total!r} is not "
            "a shard.\n"
            "Fix: run the target through Bazel, which sets both "
            "(shard_count, engine/bazel/pytest.bzl)"
        )
    status = os.environ.get("TEST_SHARD_STATUS_FILE")
    if status:
        Path(status).touch()
    return Shard(int(index), int(total))


class Guard:
    """The pytest plugin that holds a run to what its target lists."""

    def __init__(
        self,
        allowed: list[str],
        deselected: list[str],
        marks: str,
        twin: bool,
        shard: Shard | None = None,
    ) -> None:
        self.shard = shard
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
            if self.shard is not None and item.nodeid in self.shard.dropped:
                # Another shard runs it.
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
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0], fromfile_prefix_chars="@"
    )
    parser.add_argument("--root", action="append", required=True)
    parser.add_argument("--file", action="append", required=True)
    parser.add_argument("--marks", required=True, choices=sorted(MARKS))
    parser.add_argument("--tools", required=True)
    parser.add_argument("--tools-bin", required=True)
    parser.add_argument("--gitconfig", required=True)
    parser.add_argument("--slow-twin", action="store_true")
    parser.add_argument("--writable", action="store_true")
    parser.add_argument("--coverage", action="store_true")
    parser.add_argument("--slow-file", action="append", default=[])
    parser.add_argument("--uv-python")
    parser.add_argument("--allowed-skip", action="append", default=[])
    parser.add_argument("--deselect", action="append", default=[])
    return parser.parse_args(argv)


def _above(folder: Path) -> list[Path]:
    """Return each file of UPWARD in the folder or a folder above it."""
    return [
        ancestor / name
        for ancestor in [folder, *folder.parents]
        for name in UPWARD
        if os.path.lexists(ancestor / name)
    ]


def _removed(folder: Path) -> None:
    """Remove a folder of tempfile's at the run's end, read-only files too."""
    for path in [folder, *folder.rglob("*")]:
        if not path.is_symlink():
            path.chmod(path.stat().st_mode | stat.S_IWUSR)
    shutil.rmtree(folder, ignore_errors=True)


def _once(source: str, place: str) -> str:
    """Copy a file to its place unless an earlier copy put it there.

    Two copies hold the same file of the checkout at one place; Bazel's
    copies are read-only, so the first copy's file is kept. Two different
    files at one place are refused: the run would read one of them at
    random.
    """
    if os.path.lexists(place):
        if not filecmp.cmp(source, place, shallow=False):
            sys.exit(
                f"Two copies hold different files at {place} ({source} differs).\n"
                "Fix: each copy holds the checkout's file at its place; give one "
                "of them a place of its own (placed, engine/bazel/tree.bzl)"
            )
        return place
    return shutil.copy2(source, place)


def run_root(copies: list[Path], scratch: Path, writable: bool) -> Path:
    """Return the root the copies run from: one copy of them, no UPWARD above.

    Each copy is copied into the one root in turn; a file two of them hold
    is the same file at the same place (each is a copy of the checkout's).

    The copy of the copy goes into `scratch` (TEST_TMPDIR) when neither it
    nor a folder above it holds a file of UPWARD; otherwise, as where
    TEST_TMPDIR lies under Bazel's execution root, into a folder of
    tempfile's, removed at the run's end. It is read-only unless `writable`:
    Bazel's copy is, and a test may write under the root only when its
    target says so.
    """
    base = scratch
    if _above(base):
        base = Path(tempfile.mkdtemp(prefix="sq-root-"))
        atexit.register(_removed, base)
        if found := _above(base):
            sys.exit(
                f"Every folder for the copy has a checkout's file above it: "
                f"{scratch} and {base} ({', '.join(map(str, found))}).\n"
                "Fix: give the tests a temporary folder outside any checkout "
                "(TMPDIR)"
            )
    root = base / "root"
    for copy in copies:
        shutil.copytree(
            copy, root, symlinks=False, dirs_exist_ok=True, copy_function=_once
        )
        # The folders take the copy's read-only modes: the next copy writes
        # into them.
        for path in [root, *root.rglob("*")]:
            if path.is_dir():
                path.chmod(path.stat().st_mode | stat.S_IWUSR)
    # Bazel's outputs are read-only: a writable copy is made so; a read-only
    # one is made so whatever the copy given was.
    for path in [*root.rglob("*"), root]:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IWUSR if writable else mode & ~WRITE)
    return root


def _real_root(given: str, place: str) -> Path:
    """Return the folder where the file at `place` of `given` really lies.

    In the runfiles the test file is a link: to the checkout's file in tree
    mode; to the copy's file, which Bazel made, in copy mode (the sandbox
    stages a folder Bazel made as a folder of links to its files). The root
    is the folder its real path lies in at its place, so the test's own
    `Path(__file__).resolve().parents[n]` finds the same folder.
    """
    real = (Path(place) if given == TREE else Path(given) / place).resolve()
    root = real.parents[len(Path(place).parts) - 1]
    if real != (root / place).resolve() or not real.is_file():
        sys.exit(
            f"{given} holds no {place} at that place (it is {real}).\n"
            "Fix: the copy holds the target's src at its place (engine/bazel/tree.bzl)"
        )
    return root


def _root(given: list[str], places: list[str], scratch: Path, writable: bool) -> Path:
    """Return the folder the tests run from.

    `--root tree` runs from the checkout the file really lies in, alone. A
    copy runs from a copy of itself (run_root), as do several copies merged,
    each found by a file of `places` it holds; every file of `places` must
    then lie in the merged root.
    """
    if TREE in given and writable:
        sys.exit(
            "--root tree runs from the checkout, which a test may not write, "
            "and --writable copies a copy.\n"
            "Fix: drop one, as the macro asks (engine/bazel/pytest.bzl)"
        )
    if TREE in given:
        if len(given) != 1 or len(places) != 1:
            sys.exit(
                "--root tree runs one file from the checkout, alone.\n"
                "Fix: give one --root tree and one --file, or copies alone"
            )
        return _real_root(TREE, places[0])
    copies = []
    for copy in given:
        held = next((p for p in places if (Path(copy) / p).is_file()), None)
        if held is None:
            sys.exit(
                f"{copy} holds none of the files given ({', '.join(places)}).\n"
                "Fix: give each --root a copy holding a --file "
                "(engine/bazel/tree.bzl)"
            )
        copies.append(_real_root(copy, held))
    root = run_root(copies, scratch, writable)
    missing = [p for p in places if not (root / p).is_file()]
    if missing:
        sys.exit(
            f"No copy holds {', '.join(missing)}.\n"
            "Fix: the copy holds the target's src at its place (engine/bazel/tree.bzl)"
        )
    return root


def _scripts(imports: list[str], base: Path) -> Path:
    """Return a folder of links to the programs of the packages imported.

    rules_python puts a wheel's programs (its `.data/scripts`, ruff's binary)
    in `bin/` beside the package's `site-packages/`, where no Python looks:
    `python -m ruff` looks in the user scheme's scripts folder among others,
    `<PYTHONUSERBASE>/bin`, which this folder is, as `.venv/bin` holds them.
    """
    # The user scheme's scripts folder under `base`: `<base>/bin`, as
    # PYTHONUSERBASE gives it on macOS and Linux; on Windows
    # `<base>/Python3XY/Scripts`.
    scheme = sysconfig.get_preferred_scheme("user")
    scripts = Path(sysconfig.get_path("scripts", scheme, vars={"userbase": str(base)}))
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
    # On Windows a venv's python.exe is a launcher that reads pyvenv.cfg, not
    # a link.
    venv.EnvBuilder(symlinks=not WINDOWS, with_pip=False).create(folder)
    if WINDOWS:
        packages = sorted(folder.glob("Lib/site-packages"))
    else:
        packages = sorted((folder / "lib").glob("python3.*/site-packages"))
    if len(packages) != 1:
        sys.exit(
            f"{folder} holds no one site-packages folder: {packages}.\n"
            "Fix: the Python of the test is CPython 3, as rules_python's is"
        )
    (packages[0] / "sq_imports.pth").write_text("".join(f"{e}\n" for e in imports))
    return folder / PROGRAMS / ("python.exe" if WINDOWS else "python3")


def _output_base(runfiles: Path) -> Path | None:
    """Return Bazel's output base, read from a path under its execution root.

    `<output base>/execroot/...`, or a sandbox's
    `<output base>/sandbox/<strategy>/<n>/execroot/...`; None for a path not
    under an execution root.
    """
    parts = runfiles.parts
    if "execroot" not in parts:
        return None
    base = Path(*parts[: parts.index("execroot")])
    if base.parent.parent.name == "sandbox":
        base = base.parent.parent.parent
    return base


def _home(environment: Path) -> Path | None:
    """Return the `home` its pyvenv.cfg names, the Python it was made from.

    main refuses an environment with no pyvenv.cfg before it asks; the
    refusal is here too, so no caller meets a traceback instead.
    """
    config = environment / "pyvenv.cfg"
    if not config.is_file():
        sys.exit(
            f"{environment} holds no pyvenv.cfg: no Python it was made from.\n"
            "Fix: run the test as a py_test of rules_python, which makes "
            "an environment of its own (engine/bazel/pytest.bzl)"
        )
    for line in config.read_text().splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "home":
            return Path(value.strip())
    return None


def _bazels(environment: Path) -> bool:
    """Whether the environment lies in the test's runfiles or the output base.

    Each path is taken as given and as resolved, since a sandbox stages its
    inputs as links. Only sys.prefix is read: an environment under the
    output base whose `home` is another Python's passes. On Windows
    rules_python makes the environment in the system's temporary folder
    (`bazel.<name>.venv.*`, run 47683465198's module_imports_test), so there
    the Python it was made from, its pyvenv.cfg's `home`, must lie in them.
    """
    given = os.environ.get("RUNFILES_DIR") or os.environ.get("TEST_SRCDIR")
    if not given:
        return False
    places = []
    for runfiles in (Path(given).absolute(), Path(given).resolve()):
        places.append(runfiles)
        if (base := _output_base(runfiles)) is not None:
            places.append(base)
    paths = [environment, environment.resolve()]
    if WINDOWS and (home := _home(environment)) is not None:
        paths = [home, home.resolve()]
    return any(path.is_relative_to(place) for path in paths for place in places)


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
    tools = [Path(arguments.tools).absolute().parent]
    if WINDOWS:
        # A Windows program run through a link looks for its DLLs beside the
        # link: Git's git.exe failed so (0xC0000135, run 47688926407). Each
        # program's own folder goes on PATH in its link's place.
        tools = sorted({link.resolve().parent for link in tools[0].iterdir()})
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
    if not _bazels(environment):
        sys.exit(
            f"The test's Python ({environment}) lies neither in the test's "
            "runfiles nor in Bazel's output base: the tests would run on a "
            "Python Bazel did not give them.\n"
            "Fix: run it as a py_test of rules_python, through Bazel "
            "(tools/bin/bazel test <target>), on rules_python's own interpreter "
            "(engine/bazel/pytest.bzl)"
        )
    cache = scratch / "cache_root"
    cache.mkdir(exist_ok=True)
    os.environ.pop("PYTHONSAFEPATH", None)
    os.environ.update(
        {
            "PATH": os.pathsep.join(
                [
                    *map(str, tools),
                    str(tools_bin),
                    str(environment / PROGRAMS),
                    str(scripts),
                    *SYSTEM_PATH,
                ]
            ),
            "VIRTUAL_ENV": str(environment),
            "PYTHONUSERBASE": str(scratch / "python"),
            "HOME": str(scratch),
            "GIT_CONFIG_GLOBAL": str(Path(arguments.gitconfig).absolute()),
            "GIT_CONFIG_NOSYSTEM": "1",
            "PYTHONPATH": os.pathsep.join([str(root), *imports]),
            "PYTHONDONTWRITEBYTECODE": "1",
            "SQ_TOOLS": str(tools_bin),
            # The cache root a `just` the test runs names, creates and fills
            # (tools/cache_root.sh): the test's own, as HOME is. Bazel's test
            # environment drops the caller's SQ_CACHE, and without it the root
            # is sqlearn_cache beside the checkout, which the sandbox makes
            # read-only and a fresh machine lacks (push.yml's run 48954670247).
            "SQ_CACHE": str(cache),
            # pytest's temporary root for a child pytest, which gets no
            # --basetemp: `pytest -n 2`'s controller makes its base folder
            # there, never in the shared pytest-of-<user>.
            "PYTEST_DEBUG_TEMPROOT": str(scratch),
        }
    )
    if WINDOWS:
        # Windows' programs read the user's home from USERPROFILE, which
        # Bazel's test environment does not pass: DuckDB's INSTALL found an
        # empty home there (run 47687054870). It is the test's own, as HOME.
        os.environ["USERPROFILE"] = str(scratch)
    msvc = {k[len(MSVC) :]: v for k, v in os.environ.items() if k.startswith(MSVC)}
    if msvc:
        # MSVC's tools, as vcvarsall.bat gives them to the build's actions
        # (@sq_msvc): first on PATH, never the runner's own.
        os.environ["PATH"] = os.pathsep.join([msvc.pop("PATH"), os.environ["PATH"]])
        os.environ.update(msvc)
    if arguments.uv_python:
        # `uv run` takes the test's own Python, never one it would fetch,
        # nor the version a `.python-version` names: the checkout's in tree
        # mode, or one a copy holds.
        os.environ["UV_PYTHON"] = arguments.uv_python
    # Never a Python uv would download: one it cannot find fails at once.
    os.environ["UV_PYTHON_DOWNLOADS"] = "never"
    if TREE not in arguments.root:
        # No .git lies above the copy's root (run_root); git's search for a
        # repository stops at the root all the same, cheap, so a git read
        # there fails, never reading a repository above. A repository a test
        # makes below the root is still found.
        os.environ["GIT_CEILING_DIRECTORIES"] = str(root.parent)
    sys.dont_write_bytecode = True
    sys.executable = str(child)


def _measured(data: Path) -> bool:
    """Return whether coverage's data file names a measured file."""
    if not data.is_file():
        return False
    # pytest-cov's coverage, in the gate's packages alone: imported here.
    import coverage

    found = coverage.CoverageData(basename=str(data))
    found.read()
    return bool(found.measured_files())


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

    unknown = [f for f in arguments.slow_file if f not in arguments.file]
    if unknown or (arguments.slow_file and not arguments.coverage):
        sys.exit(
            f"--slow-file names {', '.join(unknown or arguments.slow_file)}, "
            "which is not a --file of a --coverage run.\n"
            "Fix: give --slow-file only with --coverage, for a file also given "
            "as --file (engine/bazel/pytest.bzl)"
        )
    if arguments.coverage:
        # pytest-cov, with the root's pyproject.toml ([tool.coverage.*]),
        # its data in the test's own folder: the copy is read-only.
        os.environ["COVERAGE_FILE"] = str(scratch / ".coverage")
    passes = [(arguments.file, arguments.marks, arguments.slow_twin)]
    if arguments.slow_file:
        # The slow tests of the files that have them, into the same data, as
        # the old gate's slow pass: the floor is judged after it alone.
        passes.append((arguments.slow_file, "slow", True))
    codes = []
    problems = []
    for number, (files, marks, twin) in enumerate(passes):
        flags = []
        if arguments.coverage:
            flags = ["--cov", "--cov-report=term-missing"]
            if number:
                flags.append("--cov-append")
            if number < len(passes) - 1:
                flags.append("--cov-fail-under=0")
        code, found = _pass(arguments, root, scratch, files, marks, twin, flags, number)
        codes.append(code)
        problems += found
    if arguments.coverage and not _measured(Path(os.environ["COVERAGE_FILE"])):
        problems.append(
            "The run measured no file: coverage collected no data of the "
            "packages its source_pkgs names.\n"
            "Fix: name the package the tests import in pyproject.toml's "
            "[tool.coverage.run] source_pkgs, and give the gate the tests that "
            "import it (engine/bazel/pytest.bzl)"
        )
    for problem in problems:
        print(f"\n{problem}", file=sys.stderr)  # noqa: T201
    failing = next(
        (c for c in codes if c not in (0, pytest.ExitCode.NO_TESTS_COLLECTED)), 0
    )
    if problems and failing == 0:
        return 1
    return failing


def _pass(
    arguments: argparse.Namespace,
    root: Path,
    scratch: Path,
    files: list[str],
    marks: str,
    twin: bool,
    flags: list[str],
    number: int,
) -> tuple[int, list[str]]:
    """Run one pytest on `files` under `marks`; return its code and problems.

    The allowed skips and deselections given are those of `files` alone.
    The first pass writes Bazel's JUnit file; a later one writes its own in
    TEST_TMPDIR.
    """
    mine = tuple(f"{place}::" for place in files)
    allowed = [i for i in arguments.allowed_skip if i.startswith(mine)]
    deselected = [i for i in arguments.deselect if i.startswith(mine)]
    options = [
        *(str(root / place) for place in files),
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
        marks,
    ]
    junit = os.environ.get("XML_OUTPUT_FILE")
    if number:
        junit = str(scratch / f"pass-{number}.xml")
    if junit:
        options += ["--junitxml", junit]
    for id in deselected:
        options += ["--deselect", id]
    shard = _shard()
    guard = Guard(allowed, deselected, marks, twin, shard)
    plugins: list[object] = [guard] if shard is None else [guard, shard]
    code = int(pytest.main(options + flags, plugins=plugins))
    if shard is not None and shard.offered and len(shard.dropped) == shard.offered:
        # A shard past the file's tests: the other shards run them.
        return code, guard.problems
    if code == pytest.ExitCode.NO_TESTS_COLLECTED or (code == 0 and not guard.ran):
        named = ", ".join(files)
        guard.problems.append(
            f"{named} collected no test, or ran none, under the marks "
            f"{marks!r}.\n"
            "Fix: a target runs at least one test: give the file one, or take its "
            "target away (not_ported, engine/bazel/pytest.bzl)"
        )
    return code, guard.problems


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
