"""Tests of the checks of the commits and the files (``validation._hygiene``)."""

import os
import shutil
import subprocess

import pytest

from validation import _hygiene

TAG = "[DEBUG" + "-a1b2]"
OURS = "<" * 7 + " HEAD"


def git(root, *args):
    """Run git in `root`."""
    who = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *who, *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repository whose ``origin/main`` is its first commit."""
    monkeypatch.delenv("SQ_BASE", raising=False)
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_text("a = 1\n")
    shutil.copy(_hygiene.RULES, root / "commitlint.config.mjs")
    git(root, "init", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "chore: start")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    return root


def commit(root, message):
    """Commit an empty change with `message`."""
    git(root, "commit", "-q", "--allow-empty", "-m", message)


needs_commitlint = pytest.mark.skipif(
    shutil.which("commitlint") is None,
    reason="commitlint is not here: bash tools/fetch.sh",
)
COMMITS = pytest.param("commits", marks=needs_commitlint)


@pytest.mark.parametrize(
    "check", [COMMITS, *(c for c in _hygiene.CHECKS if c != "commits")]
)
def test_a_clean_tree_passes(repo, check, capsys):
    """Nothing to find is a pass."""
    commit(repo, "feat: add a thing")
    assert _hygiene.CHECKS[check](repo) == 0, capsys.readouterr().out


@pytest.mark.parametrize("check", [COMMITS, "attribution"])
def test_the_commits_before_origins_main_are_not_read(repo, check):
    """What is on main was accepted when it was written."""
    commit(repo, "Bad\n\nCo-authored-by: x <x@x>")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert _hygiene.CHECKS[check](repo) == 0


@pytest.mark.parametrize("check", ["commits", "attribution"])
def test_without_origins_main_the_commits_cannot_be_read(repo, check, capsys):
    """Not knowing which commits are new is a failure, never a pass."""
    git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    assert _hygiene.CHECKS[check](repo) == 1
    assert "Fix: git fetch origin main" in capsys.readouterr().out


@needs_commitlint
def test_a_commit_message_out_of_form_fails(repo, capsys):
    """The commit is named, with what commitlint says of it."""
    commit(repo, "no type here")
    commit(repo, "feat: add a thing")
    assert _hygiene.commits(repo) == 1
    out = capsys.readouterr().out
    assert "no type here" in out
    assert "type-empty" in out
    assert "add a thing" not in out


@needs_commitlint
def test_a_commitlint_warning_is_a_pass(repo):
    """A capital after the type is a warning, as in the hook."""
    commit(repo, "docs: Xcode and the rest")
    assert _hygiene.commits(repo) == 0


@needs_commitlint
def test_a_merge_commit_is_not_read(repo):
    """Git wrote its message, and the hook lets it through too."""
    git(repo, "checkout", "-qb", "side")
    commit(repo, "feat: add a thing")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "--no-edit", "side")
    assert _hygiene.commits(repo) == 0


SHA = "a" * 40


def revert(inner, body=f"This reverts commit {SHA}."):
    """The message git writes for a revert of a commit whose subject is `inner`."""
    return f'Revert "{inner}"\n\n{body}'


@needs_commitlint
def test_gits_own_revert_of_a_good_subject_passes(repo, capsys):
    """The hook lets git's revert subject through; the check must too."""
    (repo / "b.py").write_text("b = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "feat: add b")
    git(repo, "revert", "--no-edit", "HEAD")
    assert _hygiene.commits(repo) == 0, capsys.readouterr().out


@needs_commitlint
def test_a_revert_of_a_bad_subject_is_refused(repo, capsys):
    """What is reverted is read as a subject: a bad one still fails."""
    commit(repo, revert("no type here"))
    assert _hygiene.commits(repo) == 1
    assert "type-empty" in capsys.readouterr().out


@needs_commitlint
def test_a_revert_without_gits_body_line_is_refused(repo, capsys):
    """A subject that only looks like a revert is not git's."""
    commit(repo, revert("feat: add a thing", body="Because."))
    assert _hygiene.commits(repo) == 1
    assert "type-empty" in capsys.readouterr().out


@needs_commitlint
def test_a_revert_of_a_revert_passes(repo, capsys):
    """Git reverts a revert with a subject that nests the first."""
    commit(repo, revert(revert("feat: add a thing").split("\n")[0]))
    assert _hygiene.commits(repo) == 0, capsys.readouterr().out


def test_commits_lints_in_parallel_and_reports_in_order(repo, monkeypatch, capsys):
    """The messages are linted at once, and the refused are named in commit order.

    Each stand-in call marks itself live, waits (up to 10 s) for another live
    call, and leaves a mark when it saw one: at least two marks prove two
    calls ran at the same time, whatever the machine's load, with no clock
    read. The CPU count is pinned, so a machine of one CPU tests it too.
    """
    seen = repo.parent / "seen"
    seen.mkdir()
    stand_in = repo.parent / "commitlint"
    stand_in.write_text(
        f'#!/bin/sh\nd="{seen}"\ntouch "$d/live.$$"\ni=0\n'
        'while [ "$i" -lt 200 ]; do\n'
        '  set -- "$d"/live.*\n'
        '  if [ "$#" -ge 2 ]; then touch "$d/overlap.$$"; break; fi\n'
        "  sleep 0.05; i=$((i + 1))\n"
        "done\n"
        'msg=$(cat)\nrm -f "$d/live.$$"\n'
        'case "$msg" in *REFUSE*) echo "refused: $msg"; exit 1;; esac\n'
    )
    stand_in.chmod(0o755)
    monkeypatch.setattr(shutil, "which", lambda name: str(stand_in))
    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    for subject in (
        "feat: one REFUSE",
        "feat: two",
        "feat: three REFUSE",
        "feat: four",
    ):
        commit(repo, subject)
    assert _hygiene.commits(repo) == 1
    out = capsys.readouterr().out
    assert out.index("three REFUSE") < out.index("one REFUSE")  # git log order
    assert "feat: two" not in out
    assert "feat: four" not in out
    overlaps = list(seen.glob("overlap.*"))
    assert len(overlaps) >= 2, "no two commitlint calls ran at once: not in parallel"


def test_no_commitlint_is_a_failure(repo, monkeypatch, capsys):
    """A check that could not look has not passed."""
    commit(repo, "feat: add a thing")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert _hygiene.commits(repo) == 1
    assert "Fix: bash tools/fetch.sh" in capsys.readouterr().out


@pytest.mark.parametrize(
    "line",
    [
        "Co-Authored-By: Someone <a@b>",
        "co-authored-by: someone <a@b>",
        "Generated with a tool",
        "🤖 Generated with [a tool](https://example.org)",
        "Claude-Session: https://example.org",
    ],
)
def test_an_attribution_line_fails(repo, line, capsys):
    """The commit and the line are named."""
    commit(repo, f"feat: add a thing\n\n{line}")
    assert _hygiene.attribution(repo) == 1
    assert "feat: add a thing" in capsys.readouterr().out


def test_prose_about_the_rule_is_no_attribution(repo):
    """A message may speak of the trailer it does not carry."""
    commit(repo, "feat: refuse a Co-Authored-By line\n\nIt says what is refused.")
    assert _hygiene.attribution(repo) == 0


@pytest.mark.parametrize("staged", [True, False])
def test_a_debug_line_left_in_fails(repo, staged, capsys):
    """The file and the line are named, tracked or not yet."""
    (repo / "b.py").write_text(f"b = 1\nprint('{TAG} b')\n")
    if staged:
        git(repo, "add", "-A")
    assert _hygiene.leftovers(repo) == 1
    assert "b.py:2" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["notes.md", "b.bin"])
def test_prose_and_binaries_hold_no_leftovers(repo, name):
    """The rule is written in Markdown, and a binary has no lines."""
    data = TAG.encode() + (b"\0" if name.endswith("bin") else b"")
    (repo / name).write_bytes(data)
    assert _hygiene.leftovers(repo) == 0


def test_an_ignored_file_is_not_read(repo):
    """What git ignores is not in a commit."""
    (repo / ".gitignore").write_text("b.py\n")
    (repo / "b.py").write_text(f"{TAG}\n")
    assert _hygiene.leftovers(repo) == 0


@pytest.mark.parametrize(
    ("name", "data", "said"),
    [
        ("b.py", f"b = 1\n{OURS}\n".encode(), "b.py:2: a merge-conflict marker"),
        ("b.py", b"b = 1\nc = 2  \n", "b.py:2: whitespace at the end"),
        ("b.bin", b"\0" * (2**20 + 1), "b.bin: 1.0 MB"),
        ("sub/.DS_Store", b"x", "sub/.DS_Store"),
    ],
)
def test_a_file_that_should_not_be_there_fails(repo, name, data, said, capsys):
    """Each mistake is named with its file."""
    (repo / name).parent.mkdir(exist_ok=True)
    (repo / name).write_bytes(data)
    assert _hygiene.files(repo) == 1
    assert said in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("b.bin", b"\0" * 2**20),
        ("notes.md", b"a line  \nbroken in two\n"),
        ("b.patch", b" context \n"),
        ("fuzz/corpus/x", b"input \n"),
        ("title.txt", b"Title\n=======\n"),
    ],
)
def test_what_only_looks_like_a_mistake_passes(repo, name, data):
    """The limit itself, a Markdown break, a patch, a fuzz input, a heading."""
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_bytes(data)
    assert _hygiene.files(repo) == 0


def test_a_large_file_main_already_has_passes(repo):
    """It was accepted; what is refused is a new one."""
    (repo / "big.bin").write_bytes(b"\0" * (2**20 + 1))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "chore: add it")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert _hygiene.files(repo) == 0


def test_a_deleted_file_is_not_read(repo):
    """Git lists it until the deletion is staged."""
    (repo / "a.py").unlink()
    assert _hygiene.files(repo) == 0
    assert _hygiene.leftovers(repo) == 0


WORKFLOW = """name: x
on: push
permissions: {}
jobs:
  a:
    runs-on: ubuntu-24.04
    steps:
      - run: echo hi
"""


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (("ubuntu-24.04", "ubuntu-99"), "ubuntu-99"),
        (("- run: echo hi", "- uses: actions/checkout@v4"), "unpinned"),
    ],
)
def test_a_workflow_mistake_or_weakness_fails(repo, change, said):
    """actionlint finds the first, zizmor the second."""
    if not (shutil.which("actionlint") and shutil.which("zizmor")):
        pytest.skip("actionlint and zizmor are needed: just doctor")
    folder = repo / ".github" / "workflows"
    folder.mkdir(parents=True)
    (folder / "x.yml").write_text(WORKFLOW)
    assert _hygiene.workflows(repo) == 0
    (folder / "x.yml").write_text(WORKFLOW.replace(*change))
    assert _hygiene.workflows(repo) == 1


def test_the_fix_is_one_that_works_on_windows(monkeypatch, capsys):
    """No tools are locked for it, so there is nothing to fetch."""
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(_hygiene.sys, "platform", "win32")
    assert _hygiene._tool("zizmor") is None
    said = capsys.readouterr().out
    assert "fetch.sh" not in said
    assert "Fix: install zizmor" in said


def test_no_zizmor_is_a_failure(repo, monkeypatch, capsys):
    """A check that could not look has not passed."""
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "x.yml").write_text(WORKFLOW)
    real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda n: None if n == "zizmor" else real(n))
    assert _hygiene.workflows(repo) == 1
    assert "Fix: bash tools/fetch.sh" in capsys.readouterr().out


def test_a_merge_commits_message_is_read_for_attribution(repo):
    """No commit carries such a line, whoever wrote its message."""
    git(repo, "checkout", "-qb", "side")
    commit(repo, "feat: add a thing")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "merge\n\nCo-Authored-By: x", "side")
    assert _hygiene.attribution(repo) == 1


def test_a_subject_is_read_for_attribution(repo):
    """The first line too."""
    commit(repo, "Generated with a tool")
    assert _hygiene.attribution(repo) == 1


@pytest.mark.parametrize("name", ["environment.json", "a.results.json"])
def test_the_checks_outputs_are_files_of_a_commit_too(repo, name):
    """They are no input of a check, and a conflict in one is committed all
    the same."""
    (repo / "validation").mkdir()
    (repo / "validation" / name).write_text(f"{OURS}\n{TAG}\n")
    assert _hygiene.files(repo) == 1
    assert _hygiene.leftovers(repo) == 1


def head(root):
    """The commit checked out."""
    done = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True
    )
    return done.stdout.decode().strip()


@pytest.fixture
def pushed(repo, monkeypatch):
    """A push of one bad commit to main: ``origin/main`` is HEAD already."""
    before = head(repo)
    commit(repo, "Bad\n\nCo-authored-by: x <x@x>")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    monkeypatch.setenv("SQ_BASE", before)
    return repo


@pytest.mark.parametrize("check", [COMMITS, "attribution"])
def test_a_push_to_main_is_read_from_the_commit_before_it(pushed, check):
    """On main, origin/main is the push itself: without the commit before it,
    nothing would be looked at."""
    assert _hygiene.CHECKS[check](pushed) == 1


def test_a_large_file_of_a_push_to_main_is_found(repo, monkeypatch, capsys):
    """Its size is new since the commit before the push."""
    monkeypatch.setenv("SQ_BASE", head(repo))
    (repo / "big.bin").write_bytes(b"\0" * (_hygiene.LARGE + 1))
    git(repo, "add", "-A")
    commit(repo, "feat: big")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert _hygiene.CHECKS["files"](repo) == 1
    assert "big.bin" in capsys.readouterr().out


@pytest.mark.parametrize("base", ["0" * 40, "1" * 40, "", "--all", "aside"])
def test_a_commit_that_is_not_before_this_one_is_no_base(
    repo, monkeypatch, capsys, base
):
    """A new branch has none, a rewritten one has one that is gone or beside
    it: origin/main is the base then, and the bad commit is found."""
    commit(repo, "feat: good\n\nCo-authored-by: x <x@x>")
    if base == "aside":
        git(repo, "checkout", "-qb", "aside")
        commit(repo, "chore: aside")
        base = head(repo)
        git(repo, "checkout", "-q", "main")
        commit(repo, "chore: after")
    monkeypatch.setenv("SQ_BASE", base)
    assert _hygiene.CHECKS["attribution"](repo) == 1
    assert "Co-authored-by: x" in capsys.readouterr().out


def test_this_very_commit_is_no_base(repo, monkeypatch):
    """Nothing is between a commit and itself."""
    commit(repo, "feat: good\n\nCo-authored-by: x <x@x>")
    monkeypatch.setenv("SQ_BASE", head(repo))
    assert _hygiene.CHECKS["attribution"](repo) == 1
