"""Each check's record: the digest of its inputs when it passed, and its reruns."""

import ast
import dataclasses
import fnmatch
import json
import platform
import subprocess
import sys
from pathlib import Path

import pytest

from validation import _checks, _tools
from validation._checks import Step, Task, changed_files, digest, run

TOOL = """\
import json, pathlib, sys
here = pathlib.Path(__file__).parent
with open(here / "calls.log", "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1] == "edit":
    with open("src/a.py", "a") as source:
        source.write("# edited while the check ran\\n")
if (here / "fail").exists():
    sys.exit(1)
if (here / "code").exists():
    sys.exit(int((here / "code").read_text()))
"""

# A tool outside uv.lock (the locked clang-tidy): it prints the version the
# file beside it names.
VERSION = """\
import pathlib
print((pathlib.Path(__file__).parent / "version.txt").read_text(), end="")
"""


def _table(tool):
    """A stand-in table: one whole task and one per-file task of two steps."""
    command = (sys.executable, str(tool))
    return {
        "whole": Task(
            name="whole",
            inputs=("src", "validation"),
            config=("settings.toml",),
            steps=(Step((*command, "whole")),),
            per_file=False,
        ),
        "edit": Task(
            name="edit",
            inputs=("src",),
            config=("settings.toml",),
            steps=(Step((*command, "edit")),),
            per_file=False,
        ),
        "lint": Task(
            name="lint",
            inputs=("*.py", "*.md"),
            config=("settings.toml",),
            steps=(
                Step((*command, "py"), files=("*.py",)),
                Step((*command, "md"), files=("*.md",)),
            ),
            per_file=True,
            layout=("*.py",),
        ),
        "allowed": Task(
            name="allowed",
            inputs=("src",),
            config=("settings.toml",),
            steps=(Step((*command, "allowed"), ok=(0, 5)),),
            per_file=False,
        ),
        "selective": Task(
            name="selective",
            inputs=("src",),
            config=("settings.toml",),
            steps=(
                Step((*command, "selective"), everything=("--all",)),
                Step((*command, "rest")),
            ),
            per_file=False,
        ),
        "tooled": Task(
            name="tooled",
            inputs=("src",),
            config=("settings.toml",),
            steps=(Step((*command, "tooled")),),
            per_file=False,
            tools=((sys.executable, str(tool.parent / "version.py")),),
        ),
        "tooled-lint": Task(
            name="tooled-lint",
            inputs=("*.py",),
            config=("settings.toml",),
            steps=(Step((*command, "py")),),
            per_file=True,
            tools=((sys.executable, str(tool.parent / "version.py")),),
        ),
        "none": Task(
            name="none",
            inputs=("*.rst",),
            config=("settings.toml",),
            steps=(Step((*command, "rst")),),
            per_file=True,
        ),
    }


def _git(root, *args):
    """Run git in `root`."""
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """A scratch repository with two Python files, a note and a settings file."""
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("a = 1\n")
    (root / "src" / "b.py").write_text("b = 2\n")
    (root / "notes.md").write_text("# Notes\n")
    (root / "settings.toml").write_text("line-length = 88\n")
    (root / ".gitignore").write_text("build/\n")
    _git(root, "init", "--quiet")
    _git(root, "add", ".")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "start")
    tool = tmp_path / "tool.py"
    tool.write_text(TOOL)
    (tmp_path / "version.py").write_text(VERSION)
    (tmp_path / "version.txt").write_text("tool 1.0\n")
    monkeypatch.setattr(_checks, "TASKS", _table(tool))
    return root


def _calls(root):
    """Return and forget the tool's calls since the last look."""
    log = root.parent / "calls.log"
    if not log.exists():
        return []
    lines = log.read_text().splitlines()
    log.unlink()
    return [json.loads(line) for line in lines]


def test_a_whole_task_runs_once_then_is_skipped(scratch, capsys):
    """Nothing changed since it passed: the second run runs nothing."""
    assert run("whole", scratch) == 0
    assert _calls(scratch) == [["whole"]]
    assert run("whole", scratch) == 0
    assert _calls(scratch) == []
    assert "whole: unchanged since a passed run" in capsys.readouterr().out


def test_a_changed_input_reruns_a_whole_task(scratch):
    """One changed byte in an input runs the whole task again."""
    run("whole", scratch)
    _calls(scratch)
    (scratch / "src" / "a.py").write_text("a = 10\n")
    assert run("whole", scratch) == 0
    assert _calls(scratch) == [["whole"]]


def test_a_new_file_reruns_a_whole_task(scratch):
    """A file added under the inputs, not yet tracked, runs it again."""
    run("whole", scratch)
    _calls(scratch)
    (scratch / "src" / "c.py").write_text("c = 3\n")
    assert run("whole", scratch) == 0
    assert _calls(scratch) == [["whole"]]


def test_a_deleted_file_reruns_a_whole_task(scratch):
    """A tracked file gone from the working tree runs it again, no crash."""
    run("whole", scratch)
    _calls(scratch)
    (scratch / "src" / "b.py").unlink()
    assert run("whole", scratch) == 0
    assert _calls(scratch) == [["whole"]]


def test_an_executable_bit_change_reruns_a_whole_task(scratch):
    """A file's mode is read by tests (the hooks): chmod alone reruns the task."""
    run("whole", scratch)
    _calls(scratch)
    (scratch / "src" / "a.py").chmod(0o755)
    assert run("whole", scratch) == 0
    assert _calls(scratch) == [["whole"]]


def test_an_executable_bit_change_checks_that_file_again(scratch):
    """A per-file task counts the mode in each file's own digest."""
    run("lint", scratch)
    _calls(scratch)
    (scratch / "src" / "a.py").chmod(0o755)
    assert run("lint", scratch) == 0
    assert _calls(scratch) == [["py", "src/a.py"]]


def test_a_new_module_checks_every_file_again(scratch):
    """Import sorting depends on which modules exist: a new one relints all."""
    run("lint", scratch)
    _calls(scratch)
    (scratch / "src" / "c.py").write_text("c = 3\n")
    assert run("lint", scratch) == 0
    assert _calls(scratch) == [
        ["py", "src/a.py", "src/b.py", "src/c.py"],
        ["md", "notes.md"],
    ]


def test_a_removed_module_checks_every_file_again(scratch):
    """A module gone changes what the imports of the others classify as."""
    run("lint", scratch)
    _calls(scratch)
    (scratch / "src" / "b.py").unlink()
    assert run("lint", scratch) == 0
    assert _calls(scratch) == [["py", "src/a.py"], ["md", "notes.md"]]


def test_an_ignored_file_changes_nothing(scratch):
    """A git-ignored file under the inputs is no input: nothing reruns."""
    run("whole", scratch)
    _calls(scratch)
    (scratch / "src" / "build").mkdir()
    (scratch / "src" / "build" / "out.py").write_text("x = 0\n")
    assert run("whole", scratch) == 0
    assert _calls(scratch) == []


def test_the_checks_outputs_change_nothing(scratch):
    """``tests.json`` and the results files are outputs, not inputs."""
    run("whole", scratch)
    _calls(scratch)
    (scratch / "validation" / "sqlearn").mkdir(parents=True)
    (scratch / "validation" / "tests.json").write_text("{}\n")
    (scratch / "validation" / "environment.json").write_text("{}\n")
    (scratch / "validation" / "sqlearn" / "x.results.json").write_text("{}\n")
    assert run("whole", scratch) == 0
    assert _calls(scratch) == []


def test_a_failed_run_records_nothing(scratch):
    """A run that fails leaves no record: the next run runs again."""
    (scratch.parent / "fail").touch()
    assert run("whole", scratch) == 1
    (scratch.parent / "fail").unlink()
    _calls(scratch)
    assert run("whole", scratch) == 0
    assert _calls(scratch) == [["whole"]]


def test_an_edit_during_the_run_is_not_recorded(scratch):
    """A file edited while the check ran is checked again on the next run."""
    run("edit", scratch)
    _calls(scratch)
    assert run("edit", scratch) == 0
    assert _calls(scratch) == [["edit"]]


def test_an_edit_undone_after_the_run_is_not_recorded(scratch):
    """The content before an edit during the run was not what passed: it reruns."""
    before = (scratch / "src" / "a.py").read_text()
    run("edit", scratch)
    _calls(scratch)
    (scratch / "src" / "a.py").write_text(before)
    assert run("edit", scratch) == 0
    assert _calls(scratch) == [["edit"]]


def test_a_per_file_task_checks_only_the_changed_files(scratch, capsys):
    """One changed Python file: only it is checked, by the Python step only."""
    assert run("lint", scratch) == 0
    assert _calls(scratch) == [["py", "src/a.py", "src/b.py"], ["md", "notes.md"]]
    (scratch / "src" / "a.py").write_text("a = 10\n")
    assert changed_files(_checks.TASKS["lint"], scratch) == [Path("src/a.py")]
    assert run("lint", scratch) == 0
    assert _calls(scratch) == [["py", "src/a.py"]]
    assert run("lint", scratch) == 0
    assert _calls(scratch) == []
    assert "lint: unchanged since a passed run" in capsys.readouterr().out


def test_a_per_file_task_checks_a_new_file(scratch):
    """A file added under the inputs but not the layout is checked, alone."""
    run("lint", scratch)
    _calls(scratch)
    (scratch / "more.md").write_text("# More\n")
    assert run("lint", scratch) == 0
    assert _calls(scratch) == [["md", "more.md"]]


def test_a_per_file_task_checks_a_file_restored_to_an_earlier_pass(scratch):
    """A file back to content that passed is still unchanged, by any kept record."""
    run("lint", scratch)
    (scratch / "src" / "a.py").write_text("a = 10\n")
    run("lint", scratch)
    (scratch / "src" / "a.py").write_text("a = 1\n")
    _calls(scratch)
    assert run("lint", scratch) == 0
    assert _calls(scratch) == []


def test_a_config_change_checks_every_file(scratch):
    """A changed settings file checks every input file again."""
    run("lint", scratch)
    _calls(scratch)
    (scratch / "settings.toml").write_text("line-length = 79\n")
    assert run("lint", scratch) == 0
    assert _calls(scratch) == [["py", "src/a.py", "src/b.py"], ["md", "notes.md"]]


def test_a_config_change_reruns_a_whole_task(scratch):
    """A changed settings file runs a whole task again."""
    run("whole", scratch)
    _calls(scratch)
    (scratch / "settings.toml").write_text("line-length = 79\n")
    assert run("whole", scratch) == 0
    assert _calls(scratch) == [["whole"]]


def test_everything_runs_the_whole_task_and_records(scratch):
    """``--all`` runs despite a passed record, and its pass is recorded."""
    run("whole", scratch)
    run("lint", scratch)
    _calls(scratch)
    assert run("whole", scratch, everything=True) == 0
    assert run("lint", scratch, everything=True) == 0
    assert _calls(scratch) == [
        ["whole"],
        ["py", "src/a.py", "src/b.py"],
        ["md", "notes.md"],
    ]
    (scratch / "src" / "c.py").write_text("c = 3\n")
    assert run("whole", scratch, everything=True) == 0
    _calls(scratch)
    assert run("whole", scratch) == 0
    assert _calls(scratch) == []


def test_records_are_kept_twenty_and_replaced_atomically(scratch, monkeypatch):
    """25 passes keep the 20 newest, each written whole then moved into place."""
    moves = []
    replace = _checks.os.replace

    def spy(source, target):
        moves.append((source, target))
        replace(source, target)

    monkeypatch.setattr(_checks.os, "replace", spy)
    for i in range(25):
        (scratch / "src" / "a.py").write_text(f"a = {i}\n")
        assert run("whole", scratch) == 0
    directory = _checks.record_dir(scratch)
    records = json.loads((directory / "whole.json").read_text())
    assert len(records) == 20
    assert records[-1]["digest"] == digest(_checks.TASKS["whole"], scratch)
    assert len(moves) == 25
    assert all(
        Path(s).parent == directory and t == directory / "whole.json" for s, t in moves
    )
    assert sorted(p.name for p in directory.iterdir()) == ["whole.json"]
    assert directory.parent == (scratch / ".git").resolve()


def test_the_command_line_runs_a_task(scratch, monkeypatch, capsys):
    """``python -m validation._checks <task> [--all]`` runs it from the repository."""
    monkeypatch.chdir(scratch / "src")
    assert _checks.cli(["whole"]) == 0
    assert _checks.cli(["whole"]) == 0
    assert _checks.cli(["whole", "deep"]) == 0
    assert _calls(scratch) == [["whole"], ["whole"]]
    assert "whole: unchanged since a passed run" in capsys.readouterr().out


def test_everything_hands_a_step_its_own_all_arguments(scratch):
    """A step that selects within itself (the C++ groups) is told to run all."""
    assert run("selective", scratch) == 0
    assert run("selective", scratch, everything=True) == 0
    assert _calls(scratch) == [
        ["selective"],
        ["rest"],
        ["selective", "--all"],
        ["rest"],
    ]


def test_a_failing_step_does_not_hide_the_others(scratch):
    """Every step runs, and the task returns the first failure's exit code."""
    (scratch.parent / "fail").touch()
    assert run("lint", scratch) == 1
    assert _calls(scratch) == [["py", "src/a.py", "src/b.py"], ["md", "notes.md"]]


def test_an_exit_code_a_step_allows_is_a_pass(scratch):
    """A step's allowed exit (pytest's 5, no test collected) passes and records."""
    (scratch.parent / "code").write_text("5")
    assert run("allowed", scratch) == 0
    assert _calls(scratch) == [["allowed"]]
    assert run("allowed", scratch) == 0
    assert _calls(scratch) == []
    (scratch.parent / "code").write_text("3")
    (scratch / "src" / "a.py").write_text("a = 10\n")
    assert run("allowed", scratch) == 3


def test_everything_on_a_task_with_no_files_says_so(scratch, capsys):
    """``--all`` with no input file runs nothing and claims no passed run."""
    assert run("none", scratch, everything=True) == 0
    assert _calls(scratch) == []
    out = capsys.readouterr().out
    assert "none: no files to check" in out
    assert "unchanged" not in out


@pytest.mark.parametrize("content", ["{not json", "{}", "[1]", '[{"digest": 1}]'])
def test_a_malformed_record_file_counts_as_absent(scratch, content):
    """A record file that does not parse as records reruns the task, no crash."""
    directory = _checks.record_dir(scratch)
    directory.mkdir()
    (directory / "whole.json").write_text(content)
    assert run("whole", scratch) == 0
    assert _calls(scratch) == [["whole"]]
    assert run("whole", scratch) == 0
    assert _calls(scratch) == []


def test_an_unreadable_record_file_counts_as_absent(scratch):
    """A record file that cannot be read reruns the task, no crash."""
    directory = _checks.record_dir(scratch)
    directory.mkdir()
    path = directory / "whole.json"
    path.write_text("[]")
    path.chmod(0)
    try:
        assert _checks.load(directory, "whole") == []
        assert run("whole", scratch) == 0
    finally:
        path.chmod(0o644)
    assert _calls(scratch) == [["whole"]]


def test_a_failed_save_leaves_no_temporary_file(scratch, monkeypatch):
    """A write that fails leaves the records' directory as it was."""

    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(_checks.json, "dump", broken)
    with pytest.raises(OSError, match="disk full"):
        run("whole", scratch)
    directory = _checks.record_dir(scratch)
    assert list(directory.iterdir()) == []


@pytest.mark.parametrize(
    ("owner", "name", "value"),
    [
        (sys, "version", "3.99.0 (another build)"),
        (platform, "platform", lambda: "another-os-1.0"),
        (platform, "machine", lambda: "another-cpu"),
    ],
)
def test_a_new_place_to_run_reruns_every_task(scratch, monkeypatch, owner, name, value):
    """Another Python, platform or machine reruns a whole task and every file."""
    run("whole", scratch)
    run("lint", scratch)
    _calls(scratch)
    monkeypatch.setattr(owner, name, value)
    assert run("whole", scratch) == 0
    assert run("lint", scratch) == 0
    assert _calls(scratch) == [
        ["whole"],
        ["py", "src/a.py", "src/b.py"],
        ["md", "notes.md"],
    ]


def test_a_new_tool_reruns_what_it_serves(scratch, monkeypatch):
    """Any locked tool that moves, every task: which serves which is not guessed."""
    run("whole", scratch)
    run("lint", scratch)
    _calls(scratch)
    before = _checks.place()
    monkeypatch.setattr(_tools, "in_use", lambda: "moved")
    assert _checks.place() != before
    assert run("whole", scratch) == 0
    assert run("lint", scratch) == 0
    assert len(_calls(scratch)) == 3


def test_the_machine_is_without_its_tools(monkeypatch):
    """What a benchmark is measured in: a linter that moves makes none due."""
    here, place = _checks.machine(), _checks.place()
    monkeypatch.setattr(_tools, "in_use", lambda: "moved")
    assert _checks.machine() == here
    assert _checks.place() != place
    monkeypatch.setattr(platform, "machine", lambda: "another-cpu")
    assert _checks.machine() != here


SETTINGS = {
    "pyproject.toml",
    "uv.lock",
    ".python-version",
    "justfile",
    ":(glob)just/*.just",
}


def test_the_task_table_names_every_check():
    """The table holds each check the helper records; validate keeps its own."""
    assert set(_checks.TASKS) == {
        *("format", "lint", "spelling", "links", "docstrings", "typing"),
        "libraries",
        *("analysis", "includes", "headers", "sql", "docs"),
        *("leaks", "fuzz", "mutate", "coverage", "package"),
    }
    assert all(name == task.name for name, task in _checks.TASKS.items())


def test_every_task_declares_the_settings_files():
    """A change to the settings every tool reads reruns each task in full."""
    for task in _checks.TASKS.values():
        assert set(task.config) >= SETTINGS, task.name


def test_the_libraries_task_declares_every_place_it_reads():
    """A pinned program or rule set moved reruns the libraries' check."""
    inputs = set(_checks.TASKS["libraries"].inputs)
    assert {"tools/checksums.txt", "MODULE.bazel", ".gitmodules"} <= inputs


def test_the_lint_task_keys_its_config_to_the_python_layout():
    """Ruff's import sorting depends on which modules exist."""
    assert "*.py" in _checks.TASKS["lint"].layout


def test_the_place_is_one_word_that_names_python(monkeypatch):
    """One hash, another for another Python."""
    here = _checks.place()
    assert len(here) == 64
    assert int(here, 16) >= 0
    monkeypatch.setattr(sys, "version", "3.99.0 (another build)")
    assert _checks.place() != here


@pytest.mark.parametrize(
    ("piece", "said"),
    [("check-whole", True), ("check-other", False), (None, False)],
)
def test_a_skip_is_reported_by_the_piece_it_is(scratch, monkeypatch, piece, said):
    """A part of another piece, or a run by hand, reports nothing."""
    report = scratch.parent / "report"
    monkeypatch.setenv("SQ_REPORT", str(report))
    if piece:
        monkeypatch.setenv("SQ_PIECE", piece)
    run("whole", scratch)
    assert not report.exists(), "it ran"
    run("whole", scratch)
    assert report.exists() == said


@pytest.mark.parametrize(
    "config", ["ruff.toml", ".ruff.toml", "src/ruff.toml", "_typos.toml", "ty.toml"]
)
def test_a_new_tool_config_file_reruns_lint_on_every_file(scratch, config):
    """A tool's own configuration file, added at the root or deeper, governs
    every file it reaches: the real lint task checks every file again."""
    lint = _checks._table()["lint"]
    files = _checks._hashes(_checks._listed(lint.inputs, scratch), scratch)
    _checks.save(
        _checks.record_dir(scratch),
        "lint",
        _checks.Record(digest="", config=_checks._config(lint, scratch), files=files),
    )
    assert changed_files(lint, scratch) == []
    (scratch / config).write_text("line-length = 79\n")
    assert set(changed_files(lint, scratch)) >= {Path(n) for n in files}


def test_a_submodule_bump_reruns_a_whole_task(scratch, tmp_path):
    """A gitlink is a directory, not a file: its pinned commit still counts."""
    sub = tmp_path / "sub"
    sub.mkdir()
    _git(sub, "init", "--quiet")
    commit = ("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q")
    _git(sub, *commit, "--allow-empty", "-m", "one")
    _git(sub, *commit, "--allow-empty", "-m", "two")

    def rev(name):
        return subprocess.run(
            ["git", "rev-parse", name],
            cwd=sub,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    first, second = rev("HEAD~1"), rev("HEAD")
    _git(
        scratch,
        "-c",
        "protocol.file.allow=always",
        "submodule",
        "add",
        "-q",
        str(sub),
        "src/sub",
    )
    _git(scratch / "src" / "sub", "checkout", "-q", first)
    _git(scratch, "add", "src/sub")
    before = digest(_checks.TASKS["whole"], scratch)
    run("whole", scratch)
    _calls(scratch)
    _git(scratch / "src" / "sub", "checkout", "-q", second)
    _git(scratch, "add", "src/sub")
    assert digest(_checks.TASKS["whole"], scratch) != before
    assert run("whole", scratch) == 0
    assert _calls(scratch) == [["whole"]]


def test_a_tool_upgrade_reruns_a_whole_task(scratch):
    """A tool outside uv.lock is part of the configuration: a new version of it,
    with no input changed, runs the task again."""
    run("tooled", scratch)
    _calls(scratch)
    assert run("tooled", scratch) == 0
    assert _calls(scratch) == []
    (scratch.parent / "version.txt").write_text("tool 2.0\n")
    assert run("tooled", scratch) == 0
    assert _calls(scratch) == [["tooled"]]


def test_a_tool_upgrade_checks_every_file_again(scratch):
    """A per-file task checks every file again under a new version of its tool."""
    run("tooled-lint", scratch)
    _calls(scratch)
    (scratch.parent / "version.txt").write_text("tool 2.0\n")
    assert run("tooled-lint", scratch) == 0
    assert _calls(scratch) == [["py", "src/a.py", "src/b.py"]]


def test_a_missing_tool_is_part_of_the_configuration(scratch):
    """A tool that is not installed hashes as absent, never a crash: its
    task's own step then fails and names it."""
    task = _checks.TASKS["tooled"]
    before = _checks._config(task, scratch)
    missing = dataclasses.replace(task, tools=(("no-such-tool-here", "--version"),))
    assert _checks._config(missing, scratch) != before


@pytest.mark.parametrize(
    ("task", "tool"),
    [
        ("format", "clang-format"),
        ("analysis", "clang-tidy"),
        ("includes", "include-what-you-use"),
        ("headers", "clang"),
    ],
)
def test_the_cxx_checks_name_their_locked_tools(task, tool):
    """They come from the tools' lock, not uv.lock: a version reruns what uses
    it."""
    named = {t[0].rsplit("/", 1)[-1] for t in _checks.TASKS[task].tools}
    assert tool in named


@pytest.mark.parametrize("task", ["analysis", "includes", "headers"])
def test_the_cxx_checks_read_our_cxx_and_not_the_submodules(task):
    """Our sources, the checks' settings and the submodules' commits."""
    found = _checks.TASKS[task]
    assert not found.per_file
    for path in (
        "engine/src",
        "engine/tests",
        "engine/bench",
        "engine/extension",
        "engine/cmake",
        "engine/.clang-tidy",
        "engine/src/raw/.clang-tidy",
        "engine/iwyu.imp",
        # What it checks and how: the sources, their builds, IWYU's flags.
        "validation/_tidy.py",
        "validation/_layering.py",
        "validation/_groups.py",
    ):
        assert path in found.inputs, path


def test_the_analysis_checks_the_layering_on_the_build_it_configures():
    """The layering check reads the llvm-dev manifest, so it follows clang-tidy."""
    commands = [step.command[-2:] for step in _checks.TASKS["analysis"].steps]
    assert commands == [("validation._tidy", "tidy"), ("-m", "validation._layering")]


@pytest.mark.parametrize(
    "config",
    ["engine/.clang-format", "engine/src/.clang-format", "engine/cmake/x.cmake"],
)
def test_a_formatter_setting_rechecks_every_file(scratch, config):
    """clang-format reads the nearest .clang-format at any depth, and gersemi
    lays out calls by the signatures in engine/cmake: a new one of either
    checks every file of the real format task again."""
    fmt = _checks._table()["format"]
    files = _checks._hashes(_checks._listed(fmt.inputs, scratch), scratch)
    _checks.save(
        _checks.record_dir(scratch),
        "format",
        _checks.Record(digest="", config=_checks._config(fmt, scratch), files=files),
    )
    assert changed_files(fmt, scratch) == []
    (scratch / config).parent.mkdir(parents=True, exist_ok=True)
    (scratch / config).write_text("# changed\n")
    assert set(changed_files(fmt, scratch)) >= {Path(n) for n in files}


@pytest.mark.parametrize(
    "added",
    [
        "engine/extension/test/sql/data/rows.csv",
        "engine/extension/test/sql/x.test_slow",
        "engine/extension/test/sql/x.test_coverage",
    ],
)
def test_a_new_sql_test_file_reruns_the_sql_task(scratch, added):
    """DuckDB's runner reads every file under the extension's tests: the slow
    and coverage tiers (``.test_slow``, ``.test_coverage``) and the data
    files the tests load, not the ``.test`` files alone."""
    sql = _checks._table()["sql"]
    before = digest(sql, scratch, "module")
    (scratch / added).parent.mkdir(parents=True, exist_ok=True)
    (scratch / added).write_text("1,2\n")
    assert digest(sql, scratch, "module") != before


REPO = Path(__file__).resolve().parents[2]

READ_AS_OUTPUT = {
    # The wheel's build: its manifest, compile database and link commands,
    # which the tests read after a build, never as a checked-in input.
    "build",
    # The environment the validation's records look into.
    ".venv",
    # Stores ``validation._stores`` only measures: the matrix environments
    # and the checks' records in ``.git``.
    ".venvs",
    ".git",
    # clangd's database, which ``bazel run //engine/bazel:compile_commands``
    # writes at the root, and clangd's index beside it: git-ignored outputs
    # ``validation._stores`` lists and measures, never read as inputs.
    "compile_commands.json",
    ".cache",
    # ``validation.__main__`` writes it at ``root``, which is validation/.
    "environment.json",
}
"""Paths the scan finds that are outputs, not files the tooling tests read."""


def _joined(node):
    """Return the base and string parts of ``base / "a" / "b"``, or None."""
    parts = []
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        if not (
            isinstance(node.right, ast.Constant) and isinstance(node.right.value, str)
        ):
            return None
        parts.insert(0, node.right.value)
        node = node.left
    return (node, parts) if parts else None


def _this_file_parent(node, source):
    """Return the directory ``Path(__file__).resolve().parents[n]`` names, or None."""
    bases = {"Path(__file__).resolve().parents", "Path(__file__).parents"}
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.slice, ast.Constant)
        and ast.unparse(node.value) in bases
    ):
        return source.resolve().parents[node.slice.value]
    return None


def _paths_read(source, names):
    """Return the repository paths `source` joins as literals.

    To a module constant built from ``Path(__file__)`` (``REPO``), and to a
    variable of `names` (a function's ``repo`` or ``root``), which a tooling
    test hands the repository itself.
    """
    tree = ast.parse(source.read_text(encoding="utf-8"))
    known = {}
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            found = _joined(statement.value)
            base, parts = found or (statement.value, [])
            directory = _this_file_parent(base, source)
            if isinstance(target, ast.Name) and directory is not None:
                known[target.id] = directory.joinpath(*parts)
    paths = {p for p in known.values() if p != REPO}
    inner = {
        id(n.left)
        for n in ast.walk(tree)
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)
    }
    for node in ast.walk(tree):
        found = _joined(node) if id(node) not in inner else None
        if found is None or not isinstance(found[0], ast.Name):
            continue
        base, parts = found
        if base.id in known:
            paths.add(known[base.id].joinpath(*parts))
        elif base.id in names:
            paths.add(REPO.joinpath(*parts))
    return {p.relative_to(REPO).as_posix() for p in paths if p.is_relative_to(REPO)}


def _covered(path, pathspecs):
    """Return whether `path` lies under one of `pathspecs` (plain or glob)."""
    for spec in pathspecs:
        if spec.startswith(":(glob)"):
            pattern = spec.removeprefix(":(glob)")
            if fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(path, pattern[3:]):
                return True
        elif not spec.startswith(":") and (
            spec == "." or path == spec or path.startswith(f"{spec}/")
        ):
            return True
    return False


def test_every_file_the_tooling_tests_read_is_a_tooling_input():
    """The tooling set's identity is ``TOOLING_INPUTS``, kept by hand: each
    repository path a tooling test joins to the repository, or a validation
    module joins to the ``repo`` or ``root`` a test hands it, lies under it
    or the settings, so no file they read can change while the set is
    skipped."""
    from validation import _pytest_sets

    tests = [
        REPO / n
        for n in _checks._listed(_pytest_sets.TOOLING, REPO)
        if n.endswith(".py")
    ]
    read = set().union(*(_paths_read(t, ()) for t in tests))
    for module in sorted((REPO / "validation").glob("*.py")):
        read |= _paths_read(module, {"repo", "root"})
    missing = sorted(
        p
        for p in read
        if p.split("/", 1)[0] not in READ_AS_OUTPUT
        and not _covered(p, (*_checks.TOOLING_INPUTS, *_checks.SETTINGS))
    )
    assert missing == []


def test_a_task_run_while_the_groups_are_unreadable_records_no_pass(
    scratch, monkeypatch, capsys
):
    """No build to read the C++ groups from: the task runs, says why, and
    saves no record, which would stand for no build; it is never taken for
    an input that changed while it ran."""
    tasks = dict(_checks.TASKS)
    tasks["grouped"] = dataclasses.replace(tasks["whole"], name="grouped", module=None)
    monkeypatch.setattr(_checks, "TASKS", tasks)
    assert run("grouped", scratch) == 0
    out = capsys.readouterr().out
    assert "the C++ groups are unreadable" in out
    assert "grouped: not recorded, the C++ groups are unreadable" in out
    assert "changed while it ran" not in out
    assert _checks.load(_checks.record_dir(scratch), "grouped") == []


def test_passed_and_reasons_read_records_from_checks(tmp_path):
    """The record helpers live beside the records they read."""
    record = _checks.Record(digest="d", config="c", files={"core": "1" * 64})
    _checks.save(tmp_path, "k", record)
    assert _checks.passed(tmp_path, "k") == {("core", "1" * 64)}
    now = {"core": "1" * 64, "raw": "2" * 64}
    assert _checks.reasons(now, tmp_path, "k", "changed") == {
        "core": [],
        "raw": ["never passed here"],
    }
    assert _checks.reasons({"core": "3" * 64}, tmp_path, "k", "changed") == {
        "core": ["changed"]
    }


def test_a_missing_program_is_a_failed_step_with_a_fix(scratch, capsys, monkeypatch):
    """A step whose program is not installed fails with the program named and a
    Fix line, never a traceback; the steps after it still run."""
    tool = scratch.parent / "tool.py"
    task = Task(
        name="gone",
        inputs=("src",),
        config=("settings.toml",),
        steps=(
            Step(("no-such-program-here", "go")),
            Step((sys.executable, str(tool), "after")),
        ),
        per_file=False,
    )
    monkeypatch.setitem(_checks.TASKS, "gone", task)
    assert run("gone", scratch) == 127
    assert _calls(scratch) == [["after"]]
    out = capsys.readouterr().out
    assert "no-such-program-here" in out
    assert "Fix: just doctor" in out


@pytest.mark.parametrize(
    ("system", "usual"),
    [("darwin", "c++"), ("linux", f"{_checks.LLVM}/clang++"), ("win32", "c++")],
)
def test_the_sql_task_reads_the_compiler_cxx_names(monkeypatch, system, usual):
    """The compiler whose version reruns the sql task is CXX's, else the one that
    compiles there, as the justfile's compiler-stamp reads it."""
    monkeypatch.setattr(_checks.sys, "platform", system)
    monkeypatch.setenv("CXX", "my-clang++")
    assert ("my-clang++", "--version") in _checks._table()["sql"].tools
    monkeypatch.delenv("CXX")
    assert (usual, "--version") in _checks._table()["sql"].tools
    monkeypatch.setenv("CXX", "")
    assert (usual, "--version") in _checks._table()["sql"].tools


@pytest.mark.parametrize("task", ["whole", "allowed", "lint"])
def test_a_failed_run_of_everything_drops_the_pass_it_contradicts(scratch, task):
    """The next fast run never skips a failure just seen."""
    assert run(task, scratch) == 0
    (scratch.parent / "code").write_text("3")
    (scratch.parent / "fail").touch()
    assert run(task, scratch, everything=True) != 0
    (scratch.parent / "code").unlink()
    (scratch.parent / "fail").unlink()
    _calls(scratch)
    run(task, scratch)
    assert _calls(scratch) != []


def test_a_failure_drops_no_other_inputs_pass(scratch):
    """An earlier content that passed is still passed."""
    run("whole", scratch)
    (scratch / "src" / "a.py").write_text("a = 10\n")
    (scratch.parent / "fail").touch()
    run("whole", scratch)
    (scratch.parent / "fail").unlink()
    (scratch / "src" / "a.py").write_text("a = 1\n")
    _calls(scratch)
    run("whole", scratch)
    assert _calls(scratch) == []


def test_an_unrecorded_run_is_no_pass_and_still_drops_one(scratch):
    """A fuzz for a second is no minute's pass; its crash is a failure."""
    run("whole", scratch, everything=True, record=False)
    _calls(scratch)
    run("whole", scratch)
    assert _calls(scratch) == [["whole"]]
    (scratch.parent / "fail").touch()
    run("whole", scratch, everything=True, record=False)
    (scratch.parent / "fail").unlink()
    _calls(scratch)
    run("whole", scratch)
    assert _calls(scratch) == [["whole"]]


def test_why_names_what_would_run_a_task_and_runs_nothing(scratch):
    """Never passed, unchanged, changed, added, removed, the settings; no step
    runs and no record is written for the answer."""
    task = _checks.TASKS["whole"]
    why = _checks.why
    assert why(task, scratch) == [_checks.NEVER_PASSED]
    run("whole", scratch)
    _calls(scratch)
    path = _checks.record_dir(scratch) / "whole.json"
    before = path.read_bytes()
    assert why(task, scratch) == []
    (scratch / "src" / "a.py").write_text("a = 10\n")
    (scratch / "src" / "c.py").write_text("c = 3\n")
    (scratch / "src" / "b.py").unlink()
    assert why(task, scratch) == [
        "src/a.py: changed",
        "src/b.py: removed",
        "src/c.py: added",
    ]
    (scratch / "settings.toml").write_text("line-length = 79\n")
    assert why(task, scratch) == [_checks.SETTINGS_CHANGED]
    assert _calls(scratch) == []
    assert path.read_bytes() == before


def test_why_names_the_files_a_per_file_task_would_check(scratch):
    """The changed and the new one, never the rest."""
    run("lint", scratch)
    (scratch / "src" / "a.py").write_text("a = 10\n")
    (scratch / "more.md").write_text("# More\n")
    assert _checks.why(_checks.TASKS["lint"], scratch) == [
        "more.md: added",
        "src/a.py: changed",
    ]


def test_why_of_a_record_without_files_says_the_inputs_changed(scratch):
    """A record that names no file cannot say which."""
    task = _checks.TASKS["whole"]
    config = _checks._config(task, scratch)
    record = _checks.Record(digest="another", config=config, files={})
    _checks.save(_checks.record_dir(scratch), "whole", record)
    assert _checks.why(task, scratch) == [_checks.INPUTS_CHANGED]


def test_the_validation_runners_are_the_types_of_validate():
    """A runner no recipe runs would never be run, and nothing would say so."""
    from tests import _justfile
    from validation import __main__ as main
    from validation import _command

    assert len(_command.types(_justfile.REPO, "validate")) == len(main.RUNNERS)


def test_a_pass_with_other_tools_is_not_recorded(scratch, monkeypatch, capsys):
    """It ran, and nothing later may be skipped by it."""
    monkeypatch.setattr(_tools, "trusted", lambda: False)
    assert run("whole", scratch) == 0
    assert "not recorded" in capsys.readouterr().out
    monkeypatch.setattr(_tools, "trusted", lambda: True)
    _calls(scratch)
    assert run("whole", scratch) == 0
    assert _calls(scratch) == [["whole"]]
