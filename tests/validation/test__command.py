"""Tests of how a command's pieces are run (``validation._command``).

A scratch repository's justfile has the task ``test`` with stand-in types that
log their runs; nothing real is run.
"""

import json
import os
import re
import subprocess
import sys

import pytest

from validation import _command, _linux_vm, _remote, _windows_vm

JUSTFILE = """
set shell := ["bash", "-euo", "pipefail", "-c"]

export SQ_DRY := env("SQ_DRY", "no")
export SQ_FLAVOR := env("SQ_FLAVOR", "dev")
export SQ_SECONDS := env("SQ_SECONDS", "60")

# The Python tests
[private]
[metadata('memory', 'options=python')]
_test-python depth:
    @echo python {{ depth }} >> calls.log
    @if [ -e unchanged ]; then echo 'unchanged since a passed run' > "$SQ_REPORT"; fi

# The C++ tests
[private]
[metadata('memory', 'options=flavor')]
_test-engine depth:
    @echo engine {{ depth }} >> calls.log
    @if [ -e engine-fails ]; then exit $(cat engine-fails); fi

# Fuzz each target
[private]
[metadata('options=seconds')]
_test-fuzz depth:
    @echo fuzz {{ depth }} >> calls.log

# The leak check
[private]
[metadata('systems=windows')]
_test-leaks depth:
    @echo leaks {{ depth }} >> calls.log

# Another task's type
[private]
_build-engine depth:
    @echo build {{ depth }} >> calls.log

# Remove what is stale
[private]
_clean-stale depth:
    @echo clean {{ depth }} >> calls.log

# A benchmark
[private]
[metadata('memory')]
_bench-bench_x depth:
    @echo bench {{ depth }} >> calls.log
"""


def git(root, *args):
    """Run git in `root`, the environment's identity kept out."""
    who = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *who, *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A committed scratch repository, pushed to a bare one beside it."""
    for name in [n for n in os.environ if n.startswith(("GIT_", "SQ_"))]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("SQ_CACHE", str(tmp_path / "cache"))
    root = tmp_path / "repo"
    root.mkdir()
    (root / "justfile").write_text(JUSTFILE)
    (root / ".gitignore").write_text("calls.log\nengine-fails\nunchanged\n")
    git(root, "init", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "start")
    git(tmp_path, "init", "--bare", "-b", "main", "remote.git")
    git(root, "remote", "add", "origin", str(tmp_path / "remote.git"))
    git(root, "push", "-qu", "origin", "main")
    return root


@pytest.fixture(autouse=True)
def no_linux_clean(monkeypatch):
    """The machines' daily cleans stand in: a command's daily trim would
    otherwise run the real ones, the Linux machine's with ``container`` and
    the Windows machine's compaction with Parallels' tools."""
    monkeypatch.setattr(_linux_vm, "clean", lambda **_: [])
    monkeypatch.setattr(_windows_vm, "compact", lambda *_, **__: [])


def calls(repo):
    """Return the stand-ins that ran, in order, each with its depth."""
    log = repo / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


def row(text, name):
    """Return the closing table's row of the piece `name`."""
    found = [x for x in text.splitlines() if re.match(rf"\s*{name}\b", x)]
    assert found, text
    return found[-1]


def test_a_tasks_types_are_its_private_recipes_in_the_files_order(repo):
    """The help and the files cannot disagree: the recipes are the list."""
    found = _command.types(repo, "test")
    assert list(found) == ["python", "engine", "fuzz", "leaks"]
    assert found["engine"].doc == "The C++ tests"
    assert found["engine"].options == ("flavor",)
    assert found["engine"].memory
    assert not found["fuzz"].memory
    assert found["leaks"].systems == ("windows",)
    assert found["python"].systems == ("macos", "linux", "windows")


def test_each_piece_runs_with_the_depth(repo, capfd):
    """The pieces run in the task's order; the table names each as passed."""
    assert _command.run("test", ["local", "engine", "python", "deep"], repo) == 0
    assert calls(repo) == ["python deep", "engine deep"]
    out = capfd.readouterr().out
    assert "passed" in row(out, "python")
    assert "passed" in row(out, "engine")
    assert re.search(r"\d+\.\d s", row(out, "engine"))


def test_a_failing_piece_hides_no_other_and_gives_the_exit_code(repo, capfd):
    """Every piece runs, and the first failure's code is the command's."""
    (repo / "engine-fails").write_text("3")
    assert _command.run("test", ["local", "engine", "fuzz"], repo) == 3
    assert calls(repo) == ["engine fast", "fuzz fast"]
    out = capfd.readouterr().out
    assert "failed (exit 3)" in row(out, "engine")
    assert "passed" in row(out, "fuzz")


def test_a_piece_that_skipped_itself_says_why(repo, capfd):
    """Skipping is never invisible."""
    (repo / "unchanged").touch()
    assert _command.run("test", ["local", "python"], repo) == 0
    assert "skipped: unchanged since a passed run" in row(
        capfd.readouterr().out, "python"
    )


def test_a_piece_that_failed_is_never_called_skipped(repo, capfd, monkeypatch):
    """A report beside a failure is still a failure."""
    (repo / "unchanged").touch()
    text = (repo / "justfile").read_text()
    (repo / "justfile").write_text(
        text.replace('> "$SQ_REPORT"; fi', '> "$SQ_REPORT"; fi; exit 4')
    )
    assert _command.run("test", ["local", "python"], repo) == 4
    assert "failed (exit 4)" in row(capfd.readouterr().out, "python")


def test_a_dry_run_runs_nothing(repo, capfd, monkeypatch):
    """Each piece is named, and none is run."""
    monkeypatch.setenv("SQ_DRY", "yes")
    assert _command.run("test", ["local", "engine", "fuzz"], repo) == 0
    assert calls(repo) == []
    out = capfd.readouterr().out
    assert "would run" in row(out, "engine")
    assert "would run" in row(out, "fuzz")


def test_a_dry_run_takes_yes_or_no_alone(repo, capfd, monkeypatch):
    """dry=true, misread as no, would run what was only to be shown."""
    monkeypatch.setenv("SQ_DRY", "true")
    assert _command.run("test", ["local", "engine"], repo) == 2
    assert calls(repo) == []
    assert "dry=yes" in capfd.readouterr().err


@pytest.fixture
def on_linux(monkeypatch):
    """The machine is Linux, whatever runs the tests."""
    monkeypatch.setattr(_command, "system", lambda: "linux")


def test_a_type_not_on_this_system_is_named_and_left_out(repo, capfd, on_linux):
    """``all`` runs what exists here, and names what does not."""
    assert _command.run("test", ["local", "all"], repo) == 0
    assert calls(repo) == ["python fast", "engine fast", "fuzz fast"]
    assert "not on Linux" in row(capfd.readouterr().out, "leaks")


def test_a_command_of_types_not_on_this_system_fails(repo, capfd, on_linux):
    """Asked for that piece alone, running nothing is not a pass."""
    assert _command.run("test", ["local", "leaks"], repo) == 2
    assert (
        "test leaks does not run on Linux: it exists on Windows."
        in capfd.readouterr().err
    )


def test_an_option_no_named_type_reads_is_said(repo, capfd, monkeypatch):
    """A value that changes nothing is not passed over in silence."""
    monkeypatch.setenv("SQ_SECONDS", "120")
    assert _command.run("test", ["local", "engine"], repo) == 0
    assert "seconds=120 changes nothing here" in capfd.readouterr().out


def test_an_option_a_named_type_reads_is_not_said(repo, capfd, monkeypatch):
    """It is used, so there is nothing to say."""
    monkeypatch.setenv("SQ_SECONDS", "120")
    assert _command.run("test", ["local", "fuzz"], repo) == 0
    assert "changes nothing" not in capfd.readouterr().out


def test_no_type_prints_the_types_and_runs_nothing(repo, capfd):
    """Each type with the last line of its comment."""
    assert _command.run("test", ["local"], repo) == 2
    assert calls(repo) == []
    err = capfd.readouterr().err
    assert re.search(r"python +The Python tests", err)
    assert re.search(r"leaks +The leak check", err)


def test_a_slip_runs_nothing(repo, capfd):
    """The refusal is printed, and the exit is 2."""
    assert _command.run("test", ["local", "rust"], repo) == 2
    assert calls(repo) == []
    assert "rust is not a type of test" in capfd.readouterr().err


@pytest.mark.parametrize("code", ["130", "2"])
def test_control_c_in_a_piece_stops_the_rest(repo, capfd, code):
    """130 is a piece stopped by the user: nothing after it runs. Another
    code is an ordinary failure."""
    (repo / "engine-fails").write_text(code)
    assert _command.run("test", ["local", "engine", "fuzz"], repo) == int(code)
    ran = ["engine fast"] + (["fuzz fast"] if code == "2" else [])
    assert calls(repo) == ran


def test_the_closing_table_is_kept_in_a_log(repo, capfd):
    """A kept build does not hold the words of its failure, so the log does;
    the ten newest are kept."""
    for _ in range(12):
        _command.run("test", ["local", "fuzz"], repo)
    common = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    logs = sorted((repo / common / "sqlearn-checks" / "logs").glob("*.log"))
    assert len(logs) == 10
    text = logs[-1].read_text()
    assert "test local fuzz" in text
    assert "passed" in row(text, "fuzz")


def test_the_rows_are_written_where_a_run_asks_for_them(repo, monkeypatch, tmp_path):
    """A runner's table is read from them; a piece does not see the file, or a
    command inside a test would write its rows there."""
    rows = tmp_path / "rows.json"
    monkeypatch.setenv("SQ_ROWS", str(rows))
    (repo / "engine-fails").write_text("3")
    assert _command.run("test", ["local", "engine", "fuzz"], repo) == 3
    found = [(r["name"], r["said"], r["code"]) for r in json.loads(rows.read_text())]
    assert found == [("engine", "failed (exit 3)", 3), ("fuzz", "passed", 0)]


def test_a_piece_does_not_see_the_rows_file(repo, monkeypatch, tmp_path, capfd):
    """It belongs to the command a runner started."""
    monkeypatch.setenv("SQ_ROWS", str(tmp_path / "rows.json"))
    text = (repo / "justfile").read_text()
    (repo / "justfile").write_text(
        text.replace("@echo fuzz", "@echo rows=${SQ_ROWS:-none}; echo fuzz")
    )
    _command.run("test", ["local", "fuzz"], repo)
    assert "rows=none" in capfd.readouterr().out


@pytest.mark.parametrize("words", [["linux", "x64", "engine"], ["everywhere", "all"]])
@pytest.mark.parametrize("state", ["untracked", "unpushed", "no upstream"])
def test_a_runner_is_never_given_work_that_is_not_pushed(repo, capfd, words, state):
    """A runner runs what is pushed, so anything else is refused and said."""
    (repo / "a.txt").write_text("a\n")
    if state == "unpushed":
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "more")
    if state == "no upstream":
        (repo / "a.txt").unlink()
        git(repo, "checkout", "-qb", "other")
    assert _command.run("test", words, repo) == 2
    assert "not pushed" in capfd.readouterr().err
    assert calls(repo) == []


def test_another_place_is_started_on_github(repo, monkeypatch):
    """The words, the options given and the types go to what starts runs."""
    given = []
    monkeypatch.setenv("SQ_FLAVOR", "tsan")
    monkeypatch.setattr(
        _remote, "run", lambda *args, **more: given.append((args, more)) or 7
    )
    assert _command.run("test", ["linux", "x64", "engine"], repo) == 7
    ((task, words, options, kinds, root), more) = given[0]
    assert (task, words.places, words.types) == ("test", ("linux-x64",), ("engine",))
    assert options == ["flavor=tsan"]
    assert list(kinds) == ["python", "engine", "fuzz", "leaks"]
    assert (root, more) == (repo, {"dry": False})
    assert calls(repo) == []


def test_verify_elsewhere_has_no_types(repo, monkeypatch):
    """It means everything, in the places named."""
    given = []
    monkeypatch.setenv("SQ_DRY", "yes")
    monkeypatch.setattr(
        _remote, "run", lambda *args, **more: given.append((args, more)) or 0
    )
    assert _command.run("verify", ["everywhere", "deep"], repo) == 0
    ((task, words, _, kinds, _), more) = given[0]
    assert (task, words.depth, kinds, more) == ("verify", "deep", {}, {"dry": True})


def test_the_linux_machine_runs_the_command_inside(repo, monkeypatch):
    """``linux-vm`` hands the task, its types read, the depth and the options
    given to the machine, whose exit code is the command's; nothing runs on
    the Mac."""
    given = []
    monkeypatch.setenv("SQ_FLAVOR", "tsan")
    monkeypatch.setattr(
        _linux_vm, "run", lambda *args, **more: given.append((args, more)) or 5
    )
    assert _command.run("test", ["linux-vm", "engine", "python", "deep"], repo) == 5
    assert given == [
        (
            (repo, "test", ("python", "engine"), "deep"),
            {"options": ["flavor=tsan"], "dry": False},
        )
    ]
    assert calls(repo) == []


def test_a_dry_run_in_the_linux_machine_is_dry_there(repo, monkeypatch):
    """dry=yes reaches the machine's run as dry, never as an option of the
    machine's own command."""
    given = []
    monkeypatch.setenv("SQ_DRY", "yes")
    monkeypatch.setattr(
        _linux_vm, "run", lambda *args, **more: given.append((args, more)) or 0
    )
    assert _command.run("build", ["linux-vm", "engine"], repo) == 0
    assert given[0][1] == {"options": [], "dry": True}


@pytest.mark.parametrize("task", ["verify", "fmt"])
def test_the_linux_machine_takes_check_test_validate_and_build_alone(
    repo, monkeypatch, capfd, task
):
    """Another task in the machine is refused with a Fix: line, and nothing
    starts."""
    monkeypatch.setattr(_linux_vm, "run", lambda *args, **more: pytest.fail("ran"))
    words = ["linux-vm"] if task == "verify" else ["linux-vm", "stale"]
    assert _command.run(task, words, repo) == 2
    assert "Fix:" in capfd.readouterr().err


def test_the_windows_machine_runs_the_command_inside(repo, monkeypatch):
    """``windows-vm`` hands the task, its types read, the depth, the options
    given and dry to the Windows machine, whose exit code is the command's;
    nothing runs on the Mac, nor in the Linux machine."""
    given = []
    monkeypatch.setenv("SQ_FLAVOR", "tsan")
    monkeypatch.setattr(_linux_vm, "run", lambda *args, **more: pytest.fail("ran"))
    monkeypatch.setattr(
        _windows_vm, "run", lambda *args, **more: given.append((args, more)) or 5
    )
    assert _command.run("test", ["windows-vm", "engine", "python", "deep"], repo) == 5
    assert given == [
        (
            (repo, "test", ("python", "engine"), "deep"),
            {"options": ["flavor=tsan"], "dry": False},
        )
    ]
    assert calls(repo) == []
    monkeypatch.setenv("SQ_DRY", "yes")
    monkeypatch.delenv("SQ_FLAVOR")
    assert _command.run("build", ["windows-vm", "engine"], repo) == 5
    assert given[-1][1] == {"options": [], "dry": True}


@pytest.mark.parametrize("task", ["verify", "fmt"])
def test_the_windows_machine_takes_check_test_validate_and_build_alone(
    repo, monkeypatch, capfd, task
):
    """Another task in the Windows machine is refused with a Fix: line
    naming it, and nothing starts."""
    monkeypatch.setattr(_windows_vm, "run", lambda *args, **more: pytest.fail("ran"))
    words = ["windows-vm"] if task == "verify" else ["windows-vm", "stale"]
    assert _command.run(task, words, repo) == 2
    err = capfd.readouterr().err
    assert "the Windows machine" in err
    assert "Fix:" in err


BUILDS = "".join(
    f"""
# Build {name}
[private]
_build-{name} depth:
    @echo build {name} {{{{ depth }}}} >> calls.log
"""
    for name in (
        "module",
        "package",
        "docs",
        "site",
        "stubs",
        "api",
        "results",
        "database",
    )
)


@pytest.mark.parametrize("name", ["engine", "module", "docs"])
def test_the_linux_machine_builds_what_stays_on_its_own_disks(repo, monkeypatch, name):
    """engine and docs build into Bazel's output, module into ``build/``,
    the machine's own volumes: each runs there."""
    with (repo / "justfile").open("a") as justfile:
        justfile.write(BUILDS)
    given = []
    monkeypatch.setattr(_linux_vm, "run", lambda *args, **more: given.append(args) or 0)
    assert _command.run("build", ["linux-vm", name], repo) == 0
    assert given == [(repo, "build", (name,), "fast")]


@pytest.mark.parametrize(
    "name", ["package", "site", "stubs", "api", "results", "database"]
)
def test_the_linux_machine_builds_nothing_into_the_macs_checkout(
    repo, monkeypatch, capfd, name
):
    """A build type that writes into the shared checkout (dist/, the site,
    the stubs, the API's list, the results, the compile database) would put
    Linux files into the Mac's: refused with a Fix: line, nothing started."""
    with (repo / "justfile").open("a") as justfile:
        justfile.write(BUILDS)
    monkeypatch.setattr(_linux_vm, "run", lambda *args, **more: pytest.fail("ran"))
    assert _command.run("build", ["linux-vm", "engine", name], repo) == 2
    err = capfd.readouterr().err
    assert f"Fix: just build local {name}" in err
    assert calls(repo) == []


def test_the_command_imports_and_runs_without_the_machines_modules():
    """On Windows, which has no fcntl and no SIGHUP, ``_command`` imports,
    and its daily clean leaves the Linux machine out: the machine's module
    is never imported there."""
    script = (
        "import signal, sys\n"
        "sys.modules['fcntl'] = None\n"
        "del signal.SIGHUP\n"
        "from validation import _command\n"
        "sys.platform = 'win32'\n"
        "_command._clean_linux_machine()\n"
        "_command._compact_windows_machine(_command.HOME, 0.0)\n"
        "assert 'validation._linux_vm' not in sys.modules, 'imported'\n"
        "assert 'validation._windows_vm' not in sys.modules, 'imported'\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script],
        cwd=_command.HOME,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == ""


SANITIZE = """
# The C++ tests under each sanitizer
[private]
[metadata('rows')]
_test-sanitize depth:
    @echo sanitize {{ depth }} dry=$SQ_DRY >> calls.log
    @if [ -e sanitize-fails ]; then exit $(cat sanitize-fails); fi
"""


@pytest.fixture
def rows(repo):
    """The scratch repository with a type of the full tier's rows."""
    (repo / "justfile").write_text(JUSTFILE + SANITIZE)
    return repo


def test_a_type_of_the_full_tiers_rows_remembers_nothing(rows):
    """Its rows are Bazel's, which remember their passes."""
    found = _command.types(rows, "test")["sanitize"]
    assert found.rows
    assert not found.memory


@pytest.mark.parametrize("depth", ["fast", "deep", "sweep"])
def test_a_dry_run_of_rows_hands_its_rows_the_question(rows, monkeypatch, depth):
    """Its recipe asks Bazel which of its rows' tests are out of date
    (``validation._bazel.full_type``), at the depth typed; nothing else runs."""
    monkeypatch.setenv("SQ_DRY", "yes")
    assert _command.run("test", ["local", "sanitize", depth], rows) == 0
    assert calls(rows) == [f"sanitize {depth} dry=yes"]


def test_a_sweep_of_rows_is_its_recipes(rows):
    """The recipe compares fast and deep itself (``_bazel.full_type``); its
    code is the command's, and no memory is asked."""
    (rows / "sanitize-fails").write_text("3")
    assert _command.run("test", ["local", "sanitize", "sweep"], rows) == 3
    assert calls(rows) == ["sanitize sweep dry=no"]


def test_a_task_with_no_type_runs_nothing_and_says_so(repo, capfd):
    """A task whose file holds no type yet."""
    assert _command.run("validate", ["local", "all"], repo) == 0
    assert "validate has no type yet: nothing to run" in capfd.readouterr().out


def test_the_command_needs_python_alone():
    """Imported without site-packages: a runner that has built nothing, and a
    command that builds nothing, must not need the module."""
    done = subprocess.run(
        [sys.executable, "-S", "-c", "import validation._command, validation._hygiene"],
        cwd=_command.HOME,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def test_no_task_builds_the_module_to_read_its_words():
    """The recipe's own Python is the bare one."""
    text = (_command.HOME / "justfile").read_text(encoding="utf-8")
    assert 'command := "uv run --no-project python -m validation._command"' in text


def test_a_reader_that_goes_away_is_no_traceback(repo):
    """``just ... | head`` ends quietly."""
    done = subprocess.run(
        [
            "bash",
            "-c",
            f"'{sys.executable}' -m validation._command test local fuzz | true",
        ],
        cwd=repo,
        env={**os.environ, "PYTHONPATH": str(_command.HOME)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert "Traceback" not in done.stderr
    assert "BrokenPipe" not in done.stderr


def test_a_piece_is_not_stopped_by_another_platforms_signal_number(repo, capfd):
    """just gives 130 for Control-C, and a piece may too: both end the command."""
    (repo / "engine-fails").write_text("130")
    assert _command.run("test", ["local", "engine", "fuzz"], repo) == 130
    assert "stopped" in row(capfd.readouterr().out, "engine")


VERIFY = """
set shell := ["bash", "-euo", "pipefail", "-c"]

export SQ_DRY := env("SQ_DRY", "no")

# Check the formatting
[private]
[metadata('bazel')]
_check-format depth:
    @echo format-recipe {{ depth }} >> calls.log

# Check for conflict markers
[private]
_check-files depth:
    @echo files {{ depth }} >> calls.log
    @if [ -e files-fails ]; then exit 5; fi

# Refuse a secret
[private]
_check-secrets depth:
    @echo secrets {{ depth }} >> calls.log

# Check the lockfile
[private]
_check-lockfile depth:
    @echo check-lockfile {{ depth }} >> calls.log

# The Python tests
[private]
[metadata('bazel', 'options=python')]
_test-python depth:
    @echo python-recipe {{ depth }} >> calls.log

# The C++ tests
[private]
[metadata('bazel', 'options=flavor')]
_test-engine depth:
    @echo engine-recipe {{ depth }} >> calls.log

# The C++ tests under each sanitizer
[private]
[metadata('rows')]
_test-sanitize depth:
    @echo sanitize {{ depth }} >> calls.log

# The leak check
[private]
[metadata('rows', 'systems=macos')]
_test-leaks depth:
    @echo leaks {{ depth }} >> calls.log

# Build the C++
[private]
[metadata('bazel', 'options=flavor')]
_build-engine depth:
    @echo build-engine-recipe {{ depth }} >> calls.log

# Put the module into .venv
[private]
_build-module depth:
    @echo module {{ depth }} >> calls.log

# Build the wheel
[private]
[metadata('full')]
_build-package depth:
    @echo package {{ depth }} >> calls.log

# Lay the site out
[private]
[metadata('by-hand')]
_build-site depth:
    @echo site {{ depth }} >> calls.log

# A benchmark
[private]
[metadata('memory')]
_bench-x depth:
    @echo bench {{ depth }} >> calls.log

_lockfile:
    @echo lockfile >> calls.log
    @if [ -e lock-fails ]; then exit 5; fi
"""

TESTS = {
    "//a:format": ["check", "check_format"],
    "//tests/a:test_a": [],
    "//tests/a:test_a_py313": ["full"],
    "//engine/src/core:core_test": [],
    "//engine/module:module_test": [],
}
"""The stand-in's tests and their tags: one a type, a twin of the full tier,
and one of no type (``//engine/module``)."""

VERIFY_BAZEL = """#!{python}
import json, pathlib, sys, time
here = pathlib.Path(__file__).parent
args = sys.argv[1:]
with open(here / "bazel.log", "a") as log:
    log.write(json.dumps(args) + "\\n")
TESTS = {tests}
def lines(name):
    path = here / name
    return path.read_text().split() if path.exists() else []
if args[0] == "query":
    for label, tags in TESTS.items():
        attribute = [{{"name": "tags", "stringListValue": tags}}]
        rule = {{"name": label, "ruleClass": "py_test", "attribute": attribute}}
        print(json.dumps({{"type": "RULE", "rule": rule}}))
    sys.exit(0)
if args[0] != "test":
    sys.exit(0)
patterns = args[args.index("--") + 1:] if "--" in args else []
for arg in args:
    if arg.startswith("--target_pattern_file="):
        patterns = pathlib.Path(arg.split("=", 1)[1]).read_text().split()
def named(label):
    for pattern in patterns:
        if pattern == "//..." or pattern == label:
            return True
        if pattern.endswith("/...") and label.startswith(pattern[:-4]):
            return True
    return False
def given(name, default=None):
    found = [a.split("=", 1)[1] for a in args if a.startswith(f"--{{name}}=")]
    return found[-1] if found else default
filters = given("test_tag_filters", "")
out = {{f[1:] for f in filters.split(",") if f.startswith("-")}}
dry = "--check_tests_up_to_date" in args
fresh = "--nocache_test_results" in args
events = given("build_event_json_file")
options = [{{"optionName": "test_tag_filters", "optionValue": filters}}]
if dry:
    options.append({{"optionName": "check_tests_up_to_date", "optionValue": "1"}})
sections = [{{"optionList": {{"option": options}}}}]
line = {{"commandLineLabel": "canonical", "sections": sections}}
found = [{{"id": {{"structuredCommandLine": {{}}}}, "structuredCommandLine": line}}]
failed = False
for label, tags in TESTS.items():
    if not named(label):
        continue
    found.append({{
        "id": {{"targetConfigured": {{"label": label}}}},
        "configured": {{"targetKind": "py_test", "testSize": "SMALL", "tag": tags}},
    }})
    if out & set(tags):
        continue
    done = {{"targetCompleted": {{"label": label}}}}
    found.append({{"id": done, "completed": {{"success": True}}}})
    cached = not fresh and label in lines("cached")
    key = {{"testResult": {{"label": label}}}}
    if dry and not cached:
        found.append({{"id": key, "aborted": {{}}}})
        failed = True
        continue
    status = "FAILED" if label in lines("fails") and not cached else "PASSED"
    failed = failed or status == "FAILED"
    outcome = {{"status": status, "cachedLocally": cached}}
    found.append({{"id": key, "testResult": outcome}})
pathlib.Path(events).write_text("".join(json.dumps(e) + "\\n" for e in found))
wanted = lines("wait-for")
for _ in range(200):
    log = pathlib.Path("calls.log")
    seen = log.read_text() if log.exists() else ""
    if all(f"{{w}} " in seen for w in wanted):
        break
    time.sleep(0.05)
with open("calls.log", "a") as log:
    log.write("bazel end\\n")
# Bazel 9.3.3 answers 1 for a test out of date, 3 for one that failed.
sys.exit((1 if dry else 3) if failed else 0)
"""

PLAIN = ["files", "secrets", "module"]
"""The pieces Bazel does not run that ``verify`` runs at fast: the plain
checks and ``build module``."""


@pytest.fixture
def whole(repo, on_linux, tmp_path, monkeypatch):
    """The scratch repository with every task ``verify`` runs, a stand-in
    Bazel (``SQ_BAZEL``) and the real ``engine/bazel/full.sh``."""
    (repo / "justfile").write_text(VERIFY)
    (repo / ".gitignore").write_text("calls.log\nfiles-fails\nlock-fails\n")
    script = repo / "engine" / "bazel" / "full.sh"
    script.parent.mkdir(parents=True)
    script.write_text((_command.HOME / "engine" / "bazel" / "full.sh").read_text())
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "whole")
    folder = tmp_path / "stand-in"
    folder.mkdir()
    program = folder / "bazel"
    program.write_text(
        VERIFY_BAZEL.format(python=sys.executable, tests=json.dumps(TESTS))
    )
    program.chmod(0o755)
    monkeypatch.setenv("SQ_BAZEL", str(program))
    return repo


def stand_in(repo, name, *lines):
    """Write the stand-in Bazel's file `name`: one label (or piece) a line."""
    (repo.parent / "stand-in" / name).write_text("".join(f"{x}\n" for x in lines))


def bazel_tests(repo):
    """Return the stand-in Bazel's ``test`` calls, each its arguments."""
    return [c for c in bazel_calls(repo) if c[0] == "test"]


def ran(repo):
    """Return the pieces that ran, the lockfile's gate and Bazel's end out."""
    return [x for x in calls(repo) if x not in ("lockfile", "bazel end")]


def test_verify_is_one_by_change_bazel_run_with_the_plain_pieces_beside_it(
    whole, capfd
):
    """``tests(//...)`` less ``full`` and ``push``, in one ``bazel test`` in dev, every
    Bazel type's row read from its events; the plain checks and ``build
    module`` each started before Bazel ends; the full tier's types left to
    ``deep``; no recipe of a Bazel type run, no full.sh."""
    stand_in(whole, "wait-for", *PLAIN)
    assert _command.run("verify", ["local"], whole) == 0
    (test,) = bazel_tests(whole)
    assert "--test_tag_filters=-full,-push" in test
    assert "--config=dev" in test
    assert "--nocache_test_results" not in test
    assert len([c for c in bazel_calls(whole) if c[0] == "query"]) == 1
    assert sorted(ran(whole)) == sorted(f"{p} fast" for p in PLAIN)
    done = calls(whole)
    for piece in PLAIN:
        assert done.index(f"{piece} fast") < done.index("bazel end"), done
    out = capfd.readouterr().out
    assert "passed: 1 ran" in row(out, "check format")
    assert "passed: 1 ran" in row(out, "test python")
    assert "passed: 1 ran" in row(out, "test engine")
    assert "passed: 1 built" in row(out, "build engine")
    assert "passed" in row(out, "check files")
    assert "passed" in row(out, "build module")
    assert "full tier" in row(out, "test sanitize")
    assert "full tier" in row(out, "build package")
    assert "not on Linux" in row(out, "test leaks")
    assert "build site" not in out


def test_verify_runs_the_tests_of_no_type_too(whole, capfd):
    """``//engine/module``'s test belongs to no ``just test`` type, but the
    by-change tier is every test, so it runs, in a row of its own."""
    assert _command.run("verify", ["local"], whole) == 0
    said = row(capfd.readouterr().out, "by change, of no type")
    assert "passed: 1 ran" in said


def test_verify_fast_takes_bazels_cached_results(whole, capfd):
    """A test that passed on the same inputs is answered from the cache, as
    the events' ``cachedLocally`` says; fast never asks it afresh."""
    stand_in(whole, "cached", "//engine/src/core:core_test", "//a:format")
    assert _command.run("verify", ["local"], whole) == 0
    out = capfd.readouterr().out
    assert "passed: 0 ran, 1 cached" in row(out, "test engine")
    assert "passed: 0 ran, 1 cached" in row(out, "check format")
    assert "passed: 1 ran, 0 cached" in row(out, "test python")


def test_a_failing_plain_check_and_a_failing_bazel_test_are_both_shown(whole, capfd):
    """Every piece runs, each failure in its row, and the first failure's
    code, in the table's order, is the command's."""
    (whole / "files-fails").touch()
    stand_in(whole, "fails", "//engine/src/core:core_test")
    assert _command.run("verify", ["local"], whole) == 5
    out = capfd.readouterr().out
    assert "failed (exit 5)" in row(out, "check files")
    assert "failed: 1 of 1 tests" in row(out, "test engine")
    assert "passed" in row(out, "test python")
    assert "passed" in row(out, "check secrets")


def test_verify_checks_the_lockfile_first_and_stops_there(whole):
    """A stale lock would fail inside uv, with uv's error."""
    assert _command.run("verify", ["local"], whole) == 0
    assert calls(whole)[0] == "lockfile"
    (whole / "calls.log").unlink()
    (whole / "lock-fails").touch()
    before = len(bazel_calls(whole))
    assert _command.run("verify", ["local", "deep"], whole) == 5
    assert calls(whole) == ["lockfile"]
    assert len(bazel_calls(whole)) == before


@pytest.mark.parametrize("depth", ["fast", "deep"])
def test_verify_checks_the_lockfile_once(whole, capfd, depth):
    """The gate is the lockfile's check: ``check lockfile`` is not run again
    among the plain pieces, and its row says the gate passed."""
    assert _command.run("verify", ["local", depth], whole) == 0
    assert calls(whole).count("lockfile") == 1
    assert not [x for x in calls(whole) if x.startswith("check-lockfile")]
    assert "passed" in row(capfd.readouterr().out, "check lockfile")


def full_runs(repo):
    """Return the stand-in Bazel's ``test`` calls that full.sh made."""
    return [c for c in bazel_tests(repo) if "--" in c]


def test_verify_deep_runs_every_row_of_the_place_afresh(whole, capfd):
    """``full.sh --place linux``: each of its rows one Bazel run, every test
    afresh (no ``cachedLocally`` in their events, though the cache holds
    them); the plain pieces and the wheel beside them; nothing by change."""
    stand_in(whole, "cached", "//engine/src/core:core_test", "//a:format")
    stand_in(whole, "wait-for", *PLAIN, "package")
    assert _command.run("verify", ["local", "deep"], whole) == 0
    runs = full_runs(whole)
    assert len(runs) == len(bazel_tests(whole)) == 4
    assert all("--nocache_test_results" in r for r in runs)
    assert sorted(ran(whole)) == sorted(f"{p} deep" for p in [*PLAIN, "package"])
    out = capfd.readouterr().out
    for name in ("dev", "release", "tsan", "lsan"):
        assert re.search(r"passed: \d+ ran, 0 cached", row(out, f"row {name}")), out
    assert "passed" in row(out, "build package")


def test_a_sweep_fails_naming_a_test_cached_fast_and_failing_afresh(whole, capfd):
    """fast, then deep: a test that passed from the cache and fails afresh is
    a missed rerun, an input it reads and does not declare."""
    stand_in(whole, "cached", "//engine/src/core:core_test")
    stand_in(whole, "fails", "//engine/src/core:core_test")
    assert _command.run("verify", ["local", "sweep"], whole) == 1
    fast, *rows_run = bazel_tests(whole)
    assert "--test_tag_filters=-full,-push" in fast
    assert "--nocache_test_results" not in fast
    assert rows_run == full_runs(whole)
    assert len(rows_run) == 4
    said = capfd.readouterr()
    assert "//engine/src/core:core_test: a missed rerun" in said.err
    assert "Fix: declare what it reads" in said.err
    assert "1 missed rerun" in row(said.out, "sweep")


def test_a_sweep_calls_no_failure_seen_by_both_a_hole(whole, capfd):
    """A test that fails fast too is an ordinary failure: its code stands."""
    stand_in(whole, "fails", "//engine/src/core:core_test")
    assert _command.run("verify", ["local", "sweep"], whole) == 1
    said = capfd.readouterr()
    assert "missed rerun" not in said.out + said.err


def test_a_dry_verify_asks_bazel_and_lists_what_would_run(whole, capfd, monkeypatch):
    """``--check_tests_up_to_date`` over the same tests: Bazel's non-zero
    exit is its answer; the tests out of date are listed, the cached one is
    not; no plain check runs, and nothing is remembered."""
    monkeypatch.setenv("SQ_DRY", "yes")
    stand_in(whole, "cached", "//engine/src/core:core_test")
    assert _command.run("verify", ["local"], whole) == 0
    (test,) = bazel_tests(whole)
    assert "--check_tests_up_to_date" in test
    assert "--test_tag_filters=-full,-push" in test
    assert calls(whole) == ["bazel end"]
    out = capfd.readouterr().out
    assert "would run: 1 of 1 tests" in row(out, "test python")
    assert "would be skipped: 1 up to date" in row(out, "test engine")
    assert "would run" in row(out, "check files")
    listed = out[out.index("Would run:") :]
    assert "//tests/a:test_a" in listed
    assert "//engine/module:module_test" in listed
    assert "core_test" not in listed


@pytest.mark.parametrize("depth", ["deep", "sweep"])
def test_a_dry_deep_verify_names_every_row_and_runs_nothing(
    whole, capfd, monkeypatch, depth
):
    """deep reruns every test, so there is nothing to ask Bazel."""
    monkeypatch.setenv("SQ_DRY", "yes")
    assert _command.run("verify", ["local", depth], whole) == 0
    assert calls(whole) == []
    assert bazel_tests(whole) == []
    out = capfd.readouterr().out
    assert "would run" in row(out, "row dev")
    assert "would run" in row(out, "build package")


@pytest.mark.parametrize("depth", ["fast", "deep", "sweep"])
def test_verify_never_runs_a_benchmark(whole, depth):
    """No check runs a benchmark (ADR 0072, the inventory's §5)."""
    _command.run("verify", ["local", depth], whole)
    assert not [x for x in calls(whole) if x.startswith("bench")]


def test_verify_says_each_option_changes_nothing(whole, capfd, monkeypatch):
    """It runs the whole tier, in its own flavours: an option given is said,
    and never narrows it."""
    monkeypatch.setenv("SQ_FLAVOR", "tsan")
    monkeypatch.setenv("SQ_PYTHON", "3.13")
    assert _command.run("verify", ["local"], whole) == 0
    out = capfd.readouterr().out
    assert "flavor=tsan changes nothing here" in out
    assert "python=3.13 changes nothing here" in out
    (test,) = bazel_tests(whole)
    assert "--config=dev" in test
    assert "passed: 1 ran" in row(out, "test python")


def test_verify_warns_of_stale_folders_under_its_table(whole, capfd, monkeypatch):
    """A warning only: the code and what ran are the same."""
    monkeypatch.setattr(_command._stores, "warning", lambda *args: "Stale: build/x")
    assert _command.run("verify", ["local"], whole) == 0
    out = capfd.readouterr().out
    assert out.index("Stale: build/x") > out.index("check format")


@pytest.mark.parametrize("what", ["trim", "warning"])
def test_housekeeping_that_fails_changes_no_result(whole, capfd, monkeypatch, what):
    """The pieces passed: a cache that cannot be read is not their failure."""

    def broken(*args):
        raise PermissionError

    monkeypatch.setattr(_command, "HOME", whole.resolve())
    monkeypatch.setattr(_command._stores, "trim", lambda *args: [])
    monkeypatch.setattr(_command._stores, what, broken)
    assert _command.run("verify", ["local"], whole) == 0
    assert "check format" in capfd.readouterr().out


BAZEL_TYPES = """
# Check that every file is formatted
[private]
[metadata('bazel')]
_check-format depth:
    @echo format-recipe >> calls.log

# Lint the Python and the Markdown
[private]
[metadata('bazel')]
_check-lint depth:
    @echo lint-recipe >> calls.log

# Check for conflict markers
[private]
_check-files depth:
    @echo files {{ depth }} >> calls.log
"""

BAZEL = """#!{python}
import json, pathlib, sys
here = pathlib.Path(__file__).parent
args = sys.argv[1:]
with open(here / "bazel.log", "a") as log:
    log.write(json.dumps(args) + "\\n")
labels = {{"check_format": "//a:format", "check_lint": "//a:lint"}}
if args[0] == "query":
    for tag, label in labels.items():
        if tag in args[-1]:
            attribute = [{{"name": "tags", "stringListValue": ["check", tag]}}]
            rule = {{"name": label, "attribute": attribute}}
            print(json.dumps({{"type": "RULE", "rule": rule}}))
    sys.exit(0)
if "--nobuild" in args:
    sys.exit(0)
dry = "--check_tests_up_to_date" in args
fails = (here / "format-fails").exists()
pattern = next(a for a in args if a.startswith("--target_pattern_file="))
events = next(a for a in args if a.startswith("--build_event_json_file="))
ran = pathlib.Path(pattern.split("=", 1)[1]).read_text().split()
option = {{"optionName": "check_tests_up_to_date" if dry else "keep_going"}}
given = {{"optionList": {{"option": [option]}}}}
line = {{"commandLineLabel": "canonical", "sections": [given]}}
lines = [{{"id": {{"structuredCommandLine": {{}}}}, "structuredCommandLine": line}}]
for label in [] if dry else ran:
    status = "FAILED" if fails and label == "//a:format" else "PASSED"
    key = {{"testResult": {{"label": label}}}}
    lines.append({{"id": key, "testResult": {{"status": status}}}})
text = "".join(json.dumps(e) + "\\n" for e in lines)
pathlib.Path(events.split("=", 1)[1]).write_text(text)
sys.exit(3 if fails else 0)
"""


@pytest.fixture
def bazel_repo(repo, tmp_path, monkeypatch):
    """The scratch repository with two Bazel types of check and a plain one,
    and a stand-in Bazel (``SQ_BAZEL``) whose query names one test a type."""
    (repo / "justfile").write_text(JUSTFILE + BAZEL_TYPES)
    folder = tmp_path / "stand-in"
    folder.mkdir()
    program = folder / "bazel"
    program.write_text(BAZEL.format(python=sys.executable))
    program.chmod(0o755)
    monkeypatch.setenv("SQ_BAZEL", str(program))
    return repo


def bazel_calls(repo):
    """Return the stand-in Bazel's calls, each its arguments."""
    log = repo.parent / "stand-in" / "bazel.log"
    return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []


def test_the_bazel_types_run_in_one_bazel_test_and_the_others_as_before(
    bazel_repo, capfd
):
    """Every Bazel type of a command in one run; their recipes are not run."""
    assert _command.run("check", ["local", "format", "lint", "files"], bazel_repo) == 0
    assert calls(bazel_repo) == ["files fast"]
    tests = [c for c in bazel_calls(bazel_repo) if c[0] == "test"]
    assert len(tests) == 1
    queries = [c for c in bazel_calls(bazel_repo) if c[0] == "query"]
    assert len(queries) == 1
    out = capfd.readouterr().out
    assert "passed" in row(out, "format")
    assert "passed" in row(out, "lint")
    assert "passed" in row(out, "files")


def test_a_failing_bazel_type_hides_no_other(bazel_repo, capfd):
    """Its row fails, the other type of the same run passes, the plain one runs."""
    (bazel_repo.parent / "stand-in" / "format-fails").touch()
    assert _command.run("check", ["local", "format", "lint", "files"], bazel_repo) != 0
    out = capfd.readouterr().out
    assert "failed" in row(out, "format")
    assert "passed" in row(out, "lint")
    assert "passed" in row(out, "files")


def test_a_dry_run_of_bazel_types_says_what_would_run(bazel_repo, capfd, monkeypatch):
    """Bazel is asked which tests are out of date; nothing runs."""
    monkeypatch.setenv("SQ_DRY", "yes")
    assert _command.run("check", ["local", "format", "lint"], bazel_repo) == 0
    (test,) = [c for c in bazel_calls(bazel_repo) if c[0] == "test"]
    assert "--check_tests_up_to_date" in test
    out = capfd.readouterr().out
    assert "would run" in row(out, "format")
    assert "would run" in row(out, "lint")


@pytest.mark.parametrize("depth", ["deep", "sweep"])
def test_a_dry_deep_run_of_bazel_types_asks_bazel_nothing(
    bazel_repo, capfd, monkeypatch, depth
):
    """Afresh every test would run, so Bazel is not asked which are out of
    date, nor queried."""
    monkeypatch.setenv("SQ_DRY", "yes")
    assert _command.run("check", ["local", "format", "lint", depth], bazel_repo) == 0
    assert bazel_calls(bazel_repo) == []
    out = capfd.readouterr().out
    assert "would run: every test of it, afresh" in row(out, "format")
    assert "would run: every test of it, afresh" in row(out, "lint")


def test_the_flavour_reaches_bazel_when_a_type_reads_it(bazel_repo, monkeypatch):
    """``just flavor=tsan ...``: a type that reads no flavour runs in dev."""
    monkeypatch.setenv("SQ_FLAVOR", "tsan")
    _command.run("check", ["local", "format"], bazel_repo)
    (test,) = [c for c in bazel_calls(bazel_repo) if c[0] == "test"]
    assert "--config=dev" in test


def test_a_dry_clean_names_the_folders_and_uvs_old_copies(repo, capfd, monkeypatch):
    """``just dry=yes clean local stale`` names everything it would remove:
    the stale folders and uv's oldest copy; with none, it would be skipped.
    Nothing runs."""
    from validation import _stores

    monkeypatch.setenv("SQ_DRY", "yes")
    monkeypatch.setattr(_stores, "stale", lambda *args: [repo / "build" / "x"])
    monkeypatch.setattr(_stores, "oldest", lambda keep: [repo / "copy"])
    assert _command.run("clean", ["local", "stale"], repo) == 0
    assert f"would run: build/x, {repo / 'copy'}" in row(
        capfd.readouterr().out, "stale"
    )
    monkeypatch.setattr(_stores, "stale", lambda *args: [])
    monkeypatch.setattr(_stores, "oldest", lambda keep: [])
    assert _command.run("clean", ["local", "stale"], repo) == 0
    assert "would be skipped: nothing is stale" in row(capfd.readouterr().out, "stale")
    assert calls(repo) == []


def test_an_unreadable_benchmark_is_a_reason_not_a_traceback(repo, capfd, monkeypatch):
    """A dry run of a benchmark the queue cannot read (no build to ask
    Bazel about) says why it would run, and raises nothing."""
    from validation import _bench

    def broken(root):
        raise _bench.Unreadable("no manifest")

    monkeypatch.setenv("SQ_DRY", "yes")
    monkeypatch.setattr(_bench, "due", broken)
    assert _command.run("bench", ["local", "bench_x"], repo) == 0
    assert "would run: no manifest" in row(capfd.readouterr().out, "bench_x")
    assert calls(repo) == []


def test_a_command_trims_when_due(repo, monkeypatch):
    """The cleaner runs once at the end of a command, and not again that day."""
    seen = []

    def fake(root, now, **_):
        """Stand in for the cleaner: record the call, write the stamp."""
        seen.append(root)
        root.mkdir(parents=True, exist_ok=True)
        (root / ".trimmed").touch()
        return []

    monkeypatch.setattr(_command._stores, "trim_root", fake)
    assert _command.run("test", ["local", "python"], repo) == 0
    assert _command.run("test", ["local", "python"], repo) == 0
    assert seen == [repo.parent / "cache"]


def test_a_command_trims_the_passes_when_due(repo, monkeypatch):
    """The daily clean also trims the record of passes of the checkout, once
    a day."""
    seen = []

    def stamps(root, now, **_):
        root.mkdir(parents=True, exist_ok=True)
        (root / ".trimmed").touch()
        return []

    monkeypatch.setattr(_command._stores, "trim_root", stamps)
    monkeypatch.setattr(_linux_vm, "clean", lambda **k: [])
    monkeypatch.setattr(_windows_vm, "compact", lambda root, now, **k: [])
    monkeypatch.setattr(
        _command._stores, "trim_passes", lambda root: seen.append(root) or []
    )
    assert _command.run("test", ["local", "python"], repo) == 0
    assert _command.run("test", ["local", "python"], repo) == 0
    assert seen == [repo]


def test_a_command_cleans_the_linux_machine_when_due(repo, monkeypatch):
    """The daily clean also removes the Linux machine's leftovers (volumes of
    checkouts that are gone, old images), once a day."""
    seen = []
    monkeypatch.setattr(_command._stores, "trim_root", lambda *a, **k: [])
    monkeypatch.setattr(_linux_vm, "clean", lambda **k: seen.append(1) or [])
    assert _command.run("test", ["local", "python"], repo) == 0
    assert seen == [1]


def test_a_command_compacts_the_windows_machine_when_due(repo, monkeypatch):
    """The daily clean also hands the Windows machine's compaction the cache
    root and the time, once a day; the compaction judges its own week."""
    seen = []

    def stamps(root, now, **_):
        """Stand in for the cleaner: write the stamp, remove nothing."""
        root.mkdir(parents=True, exist_ok=True)
        (root / ".trimmed").touch()
        return []

    monkeypatch.setattr(_command._stores, "trim_root", stamps)
    monkeypatch.setattr(_linux_vm, "clean", lambda **k: [])
    monkeypatch.setattr(
        _windows_vm, "compact", lambda root, now, **k: seen.append(root) or []
    )
    assert _command.run("test", ["local", "python"], repo) == 0
    assert _command.run("test", ["local", "python"], repo) == 0
    assert seen == [repo.parent / "cache"]


def test_a_control_c_in_the_daily_compaction_gives_130(repo, monkeypatch, capfd):
    """A Ctrl-C during the Windows machine's compaction, at the end of a
    command that passed, ends it with 130, the shell's code, never a
    traceback, and not with the command's own 0."""

    def stamps(root, now, **_):
        root.mkdir(parents=True, exist_ok=True)
        (root / ".trimmed").touch()
        return []

    def interrupted(root, now, **_):
        raise KeyboardInterrupt

    monkeypatch.setattr(_command._stores, "trim_root", stamps)
    monkeypatch.setattr(_windows_vm, "compact", interrupted)
    monkeypatch.chdir(repo)
    try:
        code = _command.cli(["test", "local", "python"])
    except KeyboardInterrupt:
        pytest.fail("the Ctrl-C left the command as a traceback")
    assert code == 130
    assert "Traceback" not in capfd.readouterr().err


def test_the_daily_clean_judges_the_output_root_the_machine_names(
    repo, monkeypatch, tmp_path
):
    """In the Windows machine, whose Bazel output root is outside the cache
    root, the daily clean judges the one ``SQ_BAZEL_OUTPUT_ROOT`` names."""
    given = []
    monkeypatch.setenv("SQ_BAZEL_OUTPUT_ROOT", str(tmp_path / "sqb"))
    monkeypatch.setattr(
        _command._stores, "trim_root", lambda *a, **k: given.append(k) or []
    )
    assert _command.run("test", ["local", "python"], repo) == 0
    assert given[0]["output_root"] == tmp_path / "sqb"


def test_clean_in_the_linux_machine_runs_its_clean_now(repo, monkeypatch, capfd):
    """``just clean linux-vm`` removes the Linux machine's leftovers now, as
    the daily clean does, and says when there were none."""
    seen = []
    monkeypatch.setattr(_linux_vm, "run", lambda *a, **k: pytest.fail("ran"))
    monkeypatch.setattr(_linux_vm, "clean", lambda **k: seen.append(k) or [])
    assert _command.run("clean", ["linux-vm"], repo) == 0
    assert len(seen) == 1
    assert "nothing" in capfd.readouterr().err
    assert calls(repo) == []


def test_a_dry_clean_in_the_linux_machine_removes_nothing(repo, monkeypatch, capfd):
    """dry=yes says what the clean would remove, and removes nothing."""
    monkeypatch.setenv("SQ_DRY", "yes")
    monkeypatch.setattr(_linux_vm, "clean", lambda **k: pytest.fail("cleaned"))
    assert _command.run("clean", ["linux-vm"], repo) == 0
    assert "would remove" in capfd.readouterr().out


def test_clean_in_the_windows_machine_runs_its_clean(repo, monkeypatch):
    """``just clean windows-vm`` hands the checkout and dry to the Windows
    machine's clean, whose code is the command's."""
    given = []
    monkeypatch.setattr(_windows_vm, "clean", lambda *a, **k: given.append((a, k)) or 4)
    assert _command.run("clean", ["windows-vm"], repo) == 4
    monkeypatch.setenv("SQ_DRY", "yes")
    assert _command.run("clean", ["windows-vm"], repo) == 4
    assert given == [((repo,), {"dry": False}), ((repo,), {"dry": True})]
    assert calls(repo) == []


@pytest.mark.parametrize("machine", ["linux-vm", "windows-vm"])
def test_clean_in_a_machine_takes_no_type(repo, monkeypatch, capfd, machine):
    """A machine's clean is the whole of it: a type is refused with a Fix:
    line, and nothing is cleaned."""
    monkeypatch.setattr(_linux_vm, "clean", lambda **k: pytest.fail("cleaned"))
    monkeypatch.setattr(_windows_vm, "clean", lambda *a, **k: pytest.fail("cleaned"))
    assert _command.run("clean", [machine, "stale"], repo) == 2
    assert f"Fix: just clean {machine}" in capfd.readouterr().err


def test_a_failing_linux_clean_has_its_own_line(repo, capfd, monkeypatch):
    """The Linux machine's clean failing is no fault of the cache root: its
    own warning and ``Fix:``, the command's result unchanged."""

    def broken(**_):
        """Fail as a future ``container`` might."""
        raise AttributeError("labels")

    monkeypatch.setattr(_command._stores, "trim_root", lambda *a, **k: [])
    monkeypatch.setattr(_linux_vm, "clean", broken)
    assert _command.run("test", ["local", "python"], repo) == 0
    out = capfd.readouterr().out
    assert "The Linux machine was not cleaned" in out
    assert "Fix: container system status" in out
    assert "cache root was not trimmed" not in out


def test_a_trim_that_fails_changes_no_result(repo, capfd, monkeypatch):
    """The pieces passed: a cache that cannot be trimmed is a warning line."""

    def broken(*args, **kwargs):
        """Fail as an unreadable cache does."""
        raise PermissionError("no")

    monkeypatch.setattr(_command._stores, "trim_root", broken)
    assert _command.run("test", ["local", "python"], repo) == 0
    out = capfd.readouterr().out
    assert "not trimmed" in out
    assert "Fix: just clean local stale" not in out
    assert "Fix:" in out


def test_the_cleaners_warning_is_the_commands_own_output(repo, capfd, monkeypatch):
    """What the cleaner says goes through the command's output, not stderr."""

    def warns(root, now, *, say, **_):
        """Stand in for a cleaner past its total."""
        say("past the total\nFix: remove a worktree")
        return []

    monkeypatch.setattr(_command._stores, "trim_root", warns)
    assert _command.run("test", ["local", "python"], repo) == 0
    out, err = capfd.readouterr()
    assert "past the total\nFix: remove a worktree" in out
    assert "past the total" not in err
