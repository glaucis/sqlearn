"""Tests of how a command's pieces are run (``validation._command``).

A scratch repository's justfile has the task ``test`` with stand-in types that
log their runs; nothing real is run.
"""

import os
import re
import subprocess

import pytest

from validation import _checks, _command

JUSTFILE = """
set shell := ["bash", "-euo", "pipefail", "-c"]

export SQ_DRY := env("SQ_DRY", "no")
export SQ_PRESET := env("SQ_PRESET", "dev")
export SQ_SECONDS := env("SQ_SECONDS", "60")

# The Python tests
[private]
[metadata('memory')]
_test-python depth:
    @echo python {{ depth }} >> calls.log
    @if [ -e unchanged ]; then echo 'unchanged since a passed run' > "$SQ_REPORT"; fi

# The C++ tests
[private]
[metadata('memory', 'options=preset')]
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
    assert found["engine"].options == ("preset",)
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
    logs = sorted((_checks.record_dir(repo) / "logs").glob("*.log"))
    assert len(logs) == 10
    text = logs[-1].read_text()
    assert "test local fuzz" in text
    assert "passed" in row(text, "fuzz")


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


def test_another_place_is_not_there_yet(repo, capfd):
    """The places on GitHub come with the actions' redesign."""
    assert _command.run("test", ["linux", "engine"], repo) == 2
    assert calls(repo) == []
    assert "docs/specs/github-actions.md" in capfd.readouterr().err
