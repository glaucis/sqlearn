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

from validation import _bazel, _checks, _command, _remote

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


def test_a_dry_run_runs_nothing(repo, capfd, monkeypatch, memory):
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
    logs = sorted((_checks.record_dir(repo) / "logs").glob("*.log"))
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


@pytest.fixture
def memory(monkeypatch):
    """What each type answers, by its name; None (no memory) by default."""
    known = {}
    monkeypatch.setattr(
        _command._memory, "due", lambda task, name, root: known.get(name)
    )
    return known


def test_a_dry_run_says_what_would_be_skipped_and_why_the_rest_runs(
    repo, capfd, monkeypatch, memory
):
    """Each piece by its memory, unit by unit."""
    monkeypatch.setenv("SQ_DRY", "yes")
    memory.update(python={"library": []}, engine={"core": [], "raw": ["raw.hpp: new"]})
    assert _command.run("test", ["local", "python", "engine"], repo) == 0
    out = capfd.readouterr().out
    assert "would be skipped: unchanged since a passed run" in row(out, "python")
    assert "would run: raw" in row(out, "engine")
    assert "raw.hpp: new" in out
    assert calls(repo) == []


def test_a_dry_deep_run_would_run_everything(repo, capfd, monkeypatch, memory):
    """deep asks no memory."""
    monkeypatch.setenv("SQ_DRY", "yes")
    memory.update(python={"library": []})
    _command.run("test", ["local", "python", "deep"], repo)
    assert "would run" in row(capfd.readouterr().out, "python")


def test_a_sweep_fails_on_a_failure_fast_would_have_skipped(repo, capfd, memory):
    """The failure is a hole in the skipping, named with its fix."""
    memory.update(engine={"engine": []})
    (repo / "engine-fails").write_text("3")
    assert _command.run("test", ["local", "engine", "fuzz", "sweep"], repo) == 1
    assert calls(repo) == ["engine sweep", "fuzz sweep"]
    out = capfd.readouterr().out
    assert "engine: a missed rerun" in out
    assert "Fix:" in out


def test_a_sweep_passes_on_a_failures_code_fast_would_have_run(repo, capfd, memory):
    """An ordinary failure is no hole."""
    memory.update(engine={"engine": ["changed"]})
    (repo / "engine-fails").write_text("3")
    assert _command.run("test", ["local", "engine", "sweep"], repo) == 3
    assert "missed rerun" not in capfd.readouterr().out


SANITIZE = """
# The C++ tests under each sanitizer
[private]
[metadata('rows')]
_test-sanitize depth:
    @echo sanitize {{ depth }} >> calls.log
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


def test_a_dry_run_of_rows_names_them_and_asks_no_memory(
    rows, capfd, monkeypatch, memory
):
    """full.sh's rows would run: no memory of its own is asked."""
    monkeypatch.setenv("SQ_DRY", "yes")
    memory.update(sanitize={"tsan": []})
    assert _command.run("test", ["local", "sanitize"], rows) == 0
    assert calls(rows) == []
    said = row(capfd.readouterr().out, "sanitize")
    wanted = _bazel.ROWS["sanitize", _command.system()]
    assert f"would run: full.sh's rows {' '.join(wanted)}" in said


def test_a_sweep_of_rows_asks_no_memory(rows, capfd, memory):
    """A failing row is its own failure, never a hole in a memory it has
    not."""
    memory.update(sanitize={"tsan": []})
    (rows / "sanitize-fails").write_text("3")
    assert _command.run("test", ["local", "sanitize", "sweep"], rows) == 3
    assert "missed rerun" not in capfd.readouterr().out


def test_an_old_sweep_is_said_under_the_table(repo, capfd):
    """A warning only: the code is the command's."""
    assert _command.run("test", ["local", "fuzz"], repo) == 0
    out = capfd.readouterr().out
    assert out.index("No sweep has passed here") > out.index("fuzz  passed")


WHOLE = (
    JUSTFILE
    + """
# The formatting
[private]
[metadata('memory')]
_check-format depth:
    @echo format {{ depth }} >> calls.log

# The site's copy
[private]
[metadata('by-hand')]
_build-site depth:
    @echo site {{ depth }} >> calls.log

# The claims
[private]
_audit-groups:
    @echo audit >> calls.log

_lockfile:
    @echo lockfile >> calls.log
    @if [ -e lock-fails ]; then exit 5; fi
"""
)
PIECES = ["format", "python", "engine", "fuzz", "build"]


@pytest.fixture
def whole(repo, on_linux, memory):
    """The scratch repository with every task ``verify`` runs."""
    (repo / "justfile").write_text(WHOLE)
    (repo / ".gitignore").write_text("calls.log\nengine-fails\nunchanged\nlock-fails\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "whole")
    return repo


def ran(repo):
    """Return the pieces that ran, the lockfile's check left out."""
    return [x for x in calls(repo) if x != "lockfile"]


def test_verify_runs_every_piece_of_every_task(whole, capfd):
    """check, test, validate, build, in this order; a piece made by hand out."""
    assert _command.run("verify", ["local"], whole) == 0
    assert ran(whole) == [f"{p} fast" for p in PIECES]
    out = capfd.readouterr().out
    assert "passed" in row(out, "check format")
    assert "not on Linux" in row(out, "test leaks")
    assert "build site" not in out


def test_verify_checks_the_lockfile_first_and_stops_there(whole):
    """A stale lock would fail inside uv, with uv's error."""
    assert _command.run("verify", ["local"], whole) == 0
    assert calls(whole)[0] == "lockfile"
    (whole / "calls.log").unlink()
    (whole / "lock-fails").touch()
    assert _command.run("verify", ["local", "deep"], whole) == 5
    assert calls(whole) == ["lockfile"]


def test_a_verified_tree_runs_nothing_again(whole, capfd):
    """The second run says so, and the pass is the tree's."""
    _command.run("verify", ["local"], whole)
    (whole / "calls.log").unlink()
    assert _command.run("verify", ["local"], whole) == 0
    assert ran(whole) == []
    assert "already passed" in capfd.readouterr().out


@pytest.mark.parametrize("depth", ["deep", "sweep"])
def test_a_verified_tree_is_run_again_when_asked(whole, depth):
    """deep and sweep run whatever happened before."""
    _command.run("verify", ["local"], whole)
    (whole / "calls.log").unlink()
    assert _command.run("verify", ["local", depth], whole) == 0
    assert ran(whole)[: len(PIECES)] == [f"{p} {depth}" for p in PIECES]


def test_a_failed_verify_remembers_nothing(whole):
    """Every piece ran, and the next run runs again."""
    (whole / "engine-fails").write_text("3")
    assert _command.run("verify", ["local"], whole) == 3
    assert ran(whole) == [f"{p} fast" for p in PIECES]
    (whole / "engine-fails").unlink()
    (whole / "calls.log").unlink()
    _command.run("verify", ["local"], whole)
    assert ran(whole) != []


def test_verify_deep_tests_every_python(whole, monkeypatch):
    """Unless a version is named."""
    seen = whole.parent / "seen"
    text = (whole / "justfile").read_text()
    (whole / "justfile").write_text(
        text.replace(
            "@echo python {{ depth }}", f'@echo "$SQ_PYTHON" > "{seen}"; echo python'
        ).replace(
            "export SQ_DRY",
            'export SQ_PYTHON := env("SQ_PYTHON", "3.12")\nexport SQ_DRY',
        )
    )
    _command.run("verify", ["local"], whole)
    assert seen.read_text() == "3.12\n"
    _command.run("verify", ["local", "deep"], whole)
    assert seen.read_text() == "all\n"
    monkeypatch.setenv("SQ_PYTHON", "3.13")
    _command.run("verify", ["local", "deep"], whole)
    assert seen.read_text() == "3.13\n"


def test_a_dry_verify_runs_nothing_and_remembers_nothing(whole, monkeypatch):
    """Neither the pieces nor the lockfile, and the tree did not pass."""
    monkeypatch.setenv("SQ_DRY", "yes")
    assert _command.run("verify", ["local"], whole) == 0
    assert calls(whole) == []
    assert not _command._tree.passed(_command._tree.checkable(whole), whole)


def saved(repo):
    """Return whether a passed sweep is remembered."""
    return (_checks.record_dir(repo) / _command._sweep.SWEEP).exists()


def test_a_whole_sweep_audits_the_claims_and_is_remembered(whole):
    """The skipping relies on the claims, and the date starts the cadence."""
    assert _command.run("verify", ["local", "sweep"], whole) == 0
    assert calls(whole)[-1] == "audit"
    assert saved(whole)


@pytest.mark.parametrize(
    "words", [["local", "all", "sweep"], ["local", "python", "sweep"]]
)
def test_a_narrower_sweep_is_not_remembered_as_the_whole(whole, words):
    """A part proves nothing of the rest."""
    assert _command.run("test", words, whole) == 0
    assert "audit" in calls(whole)
    assert not saved(whole)


def test_a_failed_sweep_is_not_remembered(whole):
    """A hole or a failure, the cadence still runs."""
    (whole / "engine-fails").write_text("3")
    assert _command.run("verify", ["local", "sweep"], whole) == 3
    assert not saved(whole)


def test_a_task_with_no_type_runs_nothing_and_says_so(repo, capfd):
    """``validate`` has no runner until the rewrite's first group."""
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


def test_verify_warns_of_stale_folders_under_its_table(whole, capfd, monkeypatch):
    """A warning only: the code and what ran are the same."""
    monkeypatch.setattr(_command._stores, "warning", lambda *args: "Stale: build/x")
    assert _command.run("verify", ["local"], whole) == 0
    out = capfd.readouterr().out
    assert out.index("Stale: build/x") > out.index("check format")
    assert ran(whole) == [f"{p} fast" for p in PIECES]


def test_a_piece_is_not_stopped_by_another_platforms_signal_number(repo, capfd):
    """just gives 130 for Control-C, and a piece may too: both end the command."""
    (repo / "engine-fails").write_text("130")
    assert _command.run("test", ["local", "engine", "fuzz"], repo) == 130
    assert "stopped" in row(capfd.readouterr().out, "engine")


NARROWED = [("PYTHON", "3.13"), ("PYTHON", ""), ("FLAVOR", "release"), ("SECONDS", "1")]


@pytest.mark.parametrize(("name", "value"), NARROWED)
@pytest.mark.parametrize("depth", ["fast", "deep", "sweep"])
def test_a_verify_with_an_option_is_no_pass_of_the_tree(
    whole, monkeypatch, name, value, depth
):
    """It tested something else, or less: neither the tree nor the sweep is
    remembered, and it is never skipped for a tree that passed."""
    monkeypatch.setenv(f"SQ_{name}", value)
    assert _command.run("verify", ["local", depth], whole) == 0
    assert not _command._tree.passed(_command._tree.checkable(whole), whole)
    assert not saved(whole)
    monkeypatch.delenv(f"SQ_{name}")
    _command.run("verify", ["local"], whole)
    (whole / "calls.log").unlink()
    monkeypatch.setenv(f"SQ_{name}", value)
    _command.run("verify", ["local"], whole)
    assert ran(whole) != []


def test_verify_says_an_option_it_does_not_read(whole, capfd, monkeypatch):
    """As every command does."""
    monkeypatch.setenv("SQ_OUT", "elsewhere")
    _command.run("verify", ["local"], whole)
    assert "out=elsewhere changes nothing here" in capfd.readouterr().out


def test_a_tree_that_failed_deep_is_passed_no_more(whole):
    """The failure just seen is not skipped by the next fast run."""
    _command.run("verify", ["local"], whole)
    (whole / "engine-fails").write_text("3")
    assert _command.run("verify", ["local", "deep"], whole) == 3
    (whole / "calls.log").unlink()
    assert _command.run("verify", ["local"], whole) == 3
    assert ran(whole) != []


def test_a_sweep_asks_every_memory_before_anything_runs(repo, monkeypatch):
    """What one piece records is never taken for what another remembered."""
    seen = []

    def due(task, name, root):
        seen.append((name, calls(repo)))
        return {name: []}

    monkeypatch.setattr(_command._memory, "due", due)
    _command.run("test", ["local", "engine", "fuzz", "sweep"], repo)
    assert seen == [("engine", []), ("fuzz", [])]


def test_a_verified_tree_still_hears_the_warnings(whole, capfd, monkeypatch):
    """They are about the machine, whatever is skipped."""
    _command.run("verify", ["local"], whole)
    capfd.readouterr()
    monkeypatch.setattr(_command._stores, "warning", lambda *args: "Stale: build/x")
    _command.run("verify", ["local"], whole)
    out = capfd.readouterr().out
    assert "already passed" in out
    assert "Stale: build/x" in out
    assert "No sweep has passed here" in out


def test_a_dry_verify_of_a_passed_tree_says_so(whole, capfd, monkeypatch):
    """It is what the command would do."""
    _command.run("verify", ["local"], whole)
    monkeypatch.setenv("SQ_DRY", "yes")
    capfd.readouterr()
    _command.run("verify", ["local"], whole)
    assert "already passed" in capfd.readouterr().out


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


def test_a_passed_tree_merged_or_fast_forwarded_to_runs_nothing(whole, capfd):
    """The tree is what passed, whatever commit holds it."""
    git(whole, "checkout", "-qb", "side")
    (whole / "b.txt").write_text("b\n")
    git(whole, "add", "-A")
    git(whole, "commit", "-qm", "more")
    _command.run("verify", ["local"], whole)
    git(whole, "checkout", "-q", "main")
    git(whole, "merge", "-q", "--no-ff", "--no-edit", "side")
    (whole / "calls.log").unlink()
    _command.run("verify", ["local"], whole)
    assert ran(whole) == []


def test_an_output_rewritten_by_a_piece_leaves_the_tree_remembered(whole):
    """The checks' own outputs are never inputs."""
    (whole / "validation").mkdir()
    (whole / "validation" / "tests.json").write_text("{}\n")
    text = (whole / "justfile").read_text()
    (whole / "justfile").write_text(
        text.replace(
            "@echo format {{ depth }} >> calls.log",
            "@echo format {{ depth }} >> calls.log; date > validation/tests.json",
        )
    )
    git(whole, "add", "-A")
    git(whole, "commit", "-qm", "outputs")
    _command.run("verify", ["local"], whole)
    assert _command._tree.passed(_command._tree.checkable(whole), whole)


def test_a_sweep_of_an_uncommitted_tree_says_so(whole, capfd):
    """It is remembered as HEAD's."""
    (whole / "new.txt").write_text("new\n")
    _command.run("verify", ["local", "sweep"], whole)
    assert "uncommitted: the sweep is remembered as HEAD's" in capfd.readouterr().out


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


def test_the_flavour_reaches_bazel_when_a_type_reads_it(bazel_repo, monkeypatch):
    """``just flavor=tsan ...``: a type that reads no flavour runs in dev."""
    monkeypatch.setenv("SQ_FLAVOR", "tsan")
    _command.run("check", ["local", "format"], bazel_repo)
    (test,) = [c for c in bazel_calls(bazel_repo) if c[0] == "test"]
    assert "--config=dev" in test
