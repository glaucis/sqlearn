"""Tests of .githooks/pre-commit: real commits in scratch repositories."""

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HOOKS = REPO / ".githooks"
HOOK = HOOKS / "pre-commit"
PASSES = REPO / "validation" / "_passes.py"
"""The record of passes' module, which the hook runs with ``.venv``'s
Python and the tests use to record a pass."""


def _load_passes():
    """Import ``validation/_passes.py`` by its path."""
    spec = importlib.util.spec_from_file_location("_passes_under_test", PASSES)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


passes = _load_passes()


def give_environment(repo: Path) -> None:
    """Give `repo` a ``.venv`` whose Python is this test's interpreter."""
    python = repo / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)


STAND_IN = """#!/usr/bin/env bash
{
  echo "pwd=$PWD"
  echo "args=$*"
  echo "uv_env=${UV_PROJECT_ENVIRONMENT-}"
  echo "uv_no_sync=${UV_NO_SYNC-}"
} >> "$FAKE_JUST_LOG"
if [ -n "${FAKE_JUST_NOISE-}" ]; then
  echo "noise on stdout"
  echo "noise on stderr" >&2
fi
if [ -n "${FAKE_JUST_ASSERT-}" ]; then
  eval "$FAKE_JUST_ASSERT" >> "$FAKE_JUST_LOG" 2>&1
fi
exit "${FAKE_JUST_EXIT:-0}"
"""


def git(cwd, *args, env, check=True):
    """Run git in cwd and return the completed process."""
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        check=check,
        capture_output=True,
        text=True,
    )


def make_repo(base: Path, tmp_path: Path):
    """Build a scratch repository with the hook, a stand-in just and one commit."""
    repo = base / "repo"
    repo.mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    just = bin_dir / "just"
    just.write_text(STAND_IN)
    just.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    log = tmp_path / "just.log"
    ambient = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("GIT_", "UV_", "FAKE_JUST_"))
    }
    env = {
        **ambient,
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_JUST_LOG": str(log),
    }
    git(repo, "init", "-b", "main", env=env)
    git(repo, "config", "user.name", "Test", env=env)
    git(repo, "config", "user.email", "test@example.com", env=env)
    git(repo, "config", "commit.gpgsign", "false", env=env)
    git(repo, "config", "core.hooksPath", ".githooks", env=env)
    (repo / ".githooks").mkdir()
    shutil.copy(HOOK, repo / ".githooks" / "pre-commit")
    (repo / ".githooks" / "pre-commit").chmod(0o755)
    shutil.copy(HOOKS / "pre-merge-commit", repo / ".githooks" / "pre-merge-commit")
    (repo / ".githooks" / "pre-merge-commit").chmod(0o755)
    give_environment(repo)
    (repo / "validation").mkdir()
    shutil.copy(PASSES, repo / "validation" / "_passes.py")
    (repo / ".gitignore").write_text(".venv/\n")
    (repo / "a.txt").write_text("a-head\n")
    (repo / "b.txt").write_text("b-head\n")
    git(repo, "add", "-A", env=env)
    git(repo, "commit", "-m", "chore: start", env=env)
    log.unlink(missing_ok=True)
    return repo, env, log


@pytest.fixture
def scratch(tmp_path):
    """A scratch repository: (path, env, log)."""
    return make_repo(tmp_path, tmp_path)


def head(repo, env):
    """Return the commit HEAD names."""
    return git(repo, "rev-parse", "HEAD", env=env).stdout.strip()


def test_a_passing_recipe_lets_the_commit_land(scratch):
    """A passing recipe lets the commit through, and the hook ran pre-commit."""
    repo, env, log = scratch
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    done = git(repo, "commit", "-m", "chore: edit", env=env, check=False)
    assert done.returncode == 0, done.stderr
    assert "args=pre-commit" in log.read_text()


NO_PASS = "pre-commit: no pass of `just loop` is recorded for the staged content"
"""The one line a commit without a recorded pass prints before it lands."""


def test_a_passing_commit_prints_only_the_no_pass_line(scratch):
    """A passing commit shows nothing of the recipe, whatever it prints: the
    hook's one line saying no pass is recorded alone."""
    repo, env, _ = scratch
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    done = git(
        repo,
        "commit",
        "-q",
        "-m",
        "chore: edit",
        env={**env, "FAKE_JUST_NOISE": "1"},
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == ""
    assert done.stderr.splitlines() == [f"{NO_PASS}: its checks ran and passed."]


def record_macos(repo, env, tree=None):
    """Record that macOS passed `tree`, the index's tree when None; return it."""
    if tree is None:
        tree = git(repo, "write-tree", env=env).stdout.strip()
    tree = tree.strip()
    passes.record(repo, tree, "macos")
    return tree


def just_args(log):
    """Return the recipes the stand-in `just` was asked for, in order."""
    if not log.exists():
        return []
    return [
        line.removeprefix("args=")
        for line in log.read_text().splitlines()
        if line.startswith("args=")
    ]


def test_a_recorded_tree_commits_with_the_secrets_scan_alone(scratch):
    """Staged content macOS passed in `just loop` commits with `just
    _secrets` alone, run on the export of the index, the hook saying so with
    the tree."""
    repo, env, log = scratch
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    tree = record_macos(repo, env)
    check = 'grep -qx a-new a.txt && [ ! -e .git ] && echo "assert=ok"'
    done = git(
        repo,
        "commit",
        "-m",
        "chore: edit",
        env={**env, "FAKE_JUST_ASSERT": check},
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert just_args(log) == ["_secrets"]
    assert "assert=ok" in log.read_text()
    assert git(repo, "rev-parse", "HEAD^{tree}", env=env).stdout.strip() == tree
    assert done.stderr.splitlines() == [
        f"pre-commit: the staged content (tree {tree}) passed `just loop` on "
        "macOS; only its secrets scan ran, and passed."
    ]


def test_a_recorded_tree_whose_secrets_scan_fails_is_refused(scratch):
    """A recorded tree whose `just _secrets` fails is refused with the
    recipe's output and today's cure text."""
    repo, env, log = scratch
    before = head(repo, env)
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    record_macos(repo, env)
    done = git(
        repo,
        "commit",
        "-m",
        "chore: edit",
        env={**env, "FAKE_JUST_EXIT": "1", "FAKE_JUST_NOISE": "1"},
        check=False,
    )
    assert done.returncode != 0
    assert head(repo, env) == before
    assert just_args(log) == ["_secrets"]
    assert "noise on stderr" in done.stderr
    assert "the commit is refused" in done.stderr
    assert "stage your fix before committing again" in done.stderr


def test_a_tree_passed_on_another_platform_alone_runs_todays_checks(scratch):
    """A record naming Linux arm64 but not macOS is no pass for the hook."""
    repo, env, log = scratch
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    passes.record(repo, git(repo, "write-tree", env=env).stdout.strip(), "linux-arm64")
    done = git(repo, "commit", "-m", "chore: edit", env=env, check=False)
    assert done.returncode == 0, done.stderr
    assert "args=pre-commit" in log.read_text()


def test_an_unrecorded_tree_runs_todays_checks_and_says_so(scratch):
    """Staged content with no pass recorded runs `just pre-commit` over the
    export, then lands with one line saying no pass is recorded; a failing
    recipe still refuses it."""
    repo, env, log = scratch
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    record_macos(repo, env, git(repo, "rev-parse", "HEAD^{tree}", env=env).stdout)
    done = git(repo, "commit", "-m", "chore: edit", env=env, check=False)
    assert done.returncode == 0, done.stderr
    assert "args=pre-commit" in log.read_text()
    assert NO_PASS in done.stderr

    (repo / "a.txt").write_text("a-newer\n")
    git(repo, "add", "a.txt", env=env)
    before = head(repo, env)
    done = git(
        repo,
        "commit",
        "-m",
        "chore: edit",
        env={**env, "FAKE_JUST_EXIT": "1"},
        check=False,
    )
    assert done.returncode != 0
    assert head(repo, env) == before
    assert "the commit is refused" in done.stderr


def test_a_partial_commit_takes_todays_path(scratch):
    """A partial commit holds its own tree, not the index's: the index's
    recorded pass does not cover it, and today's checks run."""
    repo, env, log = scratch
    (repo / "a.txt").write_text("a-new\n")
    (repo / "b.txt").write_text("b-new\n")
    git(repo, "add", "a.txt", "b.txt", env=env)
    record_macos(repo, env)
    done = git(
        repo, "commit", "-m", "chore: edit a", "--", "a.txt", env=env, check=False
    )
    assert done.returncode == 0, done.stderr
    assert "args=pre-commit" in log.read_text()
    assert NO_PASS in done.stderr


def test_a_merge_through_pre_merge_commit_trusts_the_record(scratch):
    """A merge without conflicts, whose result macOS passed, lands through
    pre-merge-commit with the secrets scan alone."""
    repo, env, log = scratch
    git(repo, "switch", "-c", "side", env=env)
    (repo / "b.txt").write_text("b-side\n")
    git(repo, "commit", "-am", "chore: side", env=env)
    git(repo, "switch", "main", env=env)
    (repo / "a.txt").write_text("a-main\n")
    git(repo, "commit", "-am", "chore: main", env=env)
    log.unlink(missing_ok=True)
    tree = git(repo, "merge-tree", "--write-tree", "main", "side", env=env)
    record_macos(repo, env, tree.stdout.strip())
    done = git(
        repo,
        "merge",
        "--no-edit",
        "side",
        env=env,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert just_args(log) == ["_secrets"]
    assert "passed `just loop` on macOS" in done.stderr
    assert git(repo, "rev-parse", "HEAD^2", env=env).returncode == 0


def test_an_unreadable_record_runs_todays_checks(scratch):
    """When the record cannot be read (here, the module is missing), the
    hook says so and runs today's checks: the record never blocks a commit."""
    repo, env, log = scratch
    (repo / "validation" / "_passes.py").unlink()
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    done = git(repo, "commit", "-m", "chore: edit", env=env, check=False)
    assert done.returncode == 0, done.stderr
    assert "args=pre-commit" in log.read_text()
    assert "the record of passes could not be read" in done.stderr


def test_a_record_that_fails_names_its_fix_and_runs_todays_checks(scratch):
    """When asking the record fails, the hook's one line carries the
    module's ``Fix:`` line, and today's checks run."""
    repo, env, log = scratch
    python = repo / ".venv" / "bin" / "python"
    python.write_text('#!/bin/sh\necho "Fix: mend the record" >&2\nexit 2\n')
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    done = git(repo, "commit", "-m", "chore: edit", env=env, check=False)
    assert done.returncode == 0, done.stderr
    assert "args=pre-commit" in log.read_text()
    assert (
        "the record of passes could not be read (Fix: mend the record)" in done.stderr
    )


def test_a_failing_recipe_refuses_the_commit(scratch):
    """A failing recipe refuses the commit and the hook names the cure."""
    repo, env, _ = scratch
    before = head(repo, env)
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    done = git(
        repo,
        "commit",
        "-m",
        "chore: edit",
        env={**env, "FAKE_JUST_EXIT": "1", "FAKE_JUST_NOISE": "1"},
        check=False,
    )
    assert done.returncode != 0
    assert head(repo, env) == before
    assert "just fmt" in done.stderr
    assert "noise on stderr" in done.stderr


def test_the_checks_read_the_index_not_the_working_tree(scratch):
    """The export holds the staged content, not the working tree's, outside the repo."""
    repo, env, log = scratch
    (repo / "a.txt").write_text("staged\n")
    git(repo, "add", "a.txt", env=env)
    (repo / "a.txt").write_text("unstaged\n")
    check = 'grep -qx staged a.txt && ! grep -q unstaged a.txt && echo "assert=ok"'
    done = git(
        repo,
        "commit",
        "-m",
        "chore: edit",
        env={**env, "FAKE_JUST_ASSERT": check, "FAKE_JUST_EXIT": "0"},
        check=False,
    )
    assert done.returncode == 0, done.stderr
    text = log.read_text()
    assert "assert=ok" in text
    pwd = next(
        line.removeprefix("pwd=")
        for line in text.splitlines()
        if line.startswith("pwd=")
    )
    assert Path(pwd).resolve() != repo.resolve()
    assert not Path(pwd).resolve().is_relative_to(repo.resolve())


def test_a_partial_commit_checks_only_the_named_paths(scratch):
    """With a partial commit the export holds the named path's new content only."""
    repo, env, log = scratch
    (repo / "a.txt").write_text("a-new\n")
    (repo / "b.txt").write_text("b-new\n")
    git(repo, "add", "a.txt", "b.txt", env=env)
    check = 'grep -qx a-new a.txt && grep -qx b-head b.txt && echo "assert=ok"'
    done = git(
        repo,
        "commit",
        "-m",
        "chore: edit a",
        "--",
        "a.txt",
        env={**env, "FAKE_JUST_ASSERT": check},
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "assert=ok" in log.read_text()


def test_a_commit_that_deletes_a_file_passes(scratch):
    """A commit that deletes a file passes, and the file is absent from the export."""
    repo, env, log = scratch
    git(repo, "rm", "b.txt", env=env)
    check = '[ ! -e b.txt ] && [ -e a.txt ] && echo "assert=ok"'
    done = git(
        repo,
        "commit",
        "-m",
        "chore: drop b",
        env={**env, "FAKE_JUST_ASSERT": check},
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "assert=ok" in log.read_text()


def test_the_hook_runs_under_a_path_with_spaces(tmp_path):
    """The hook copes with spaces and non-ASCII characters in the repository path."""
    repo, env, log = make_repo(tmp_path / "with space \u2019\u00e9", tmp_path)
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    done = git(repo, "commit", "-m", "chore: edit", env=env, check=False)
    assert done.returncode == 0, done.stderr
    text = log.read_text()
    assert "args=pre-commit" in text
    uv_env = next(line for line in text.splitlines() if line.startswith("uv_env="))
    assert Path(uv_env.removeprefix("uv_env=")).resolve() == repo.resolve() / ".venv"


def test_the_hook_runs_in_a_linked_worktree(scratch, tmp_path):
    """In a linked worktree the environment is the worktree's own .venv."""
    repo, env, log = scratch
    linked = tmp_path / "linked"
    git(repo, "worktree", "add", "-b", "side", str(linked), env=env)
    log.unlink(missing_ok=True)
    give_environment(linked)
    (linked / "a.txt").write_text("a-side\n")
    git(linked, "add", "a.txt", env=env)
    done = git(linked, "commit", "-m", "chore: edit", env=env, check=False)
    assert done.returncode == 0, done.stderr
    lines = log.read_text().splitlines()
    uv_env = next(line for line in lines if line.startswith("uv_env="))
    assert Path(uv_env.removeprefix("uv_env=")).resolve() == (
        linked.resolve() / ".venv"
    )


def test_the_environment_is_not_synced_from_the_copy(scratch):
    """The hook sets UV_NO_SYNC so nothing is installed from the exported copy."""
    repo, env, log = scratch
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    git(repo, "commit", "-m", "chore: edit", env=env)
    assert "uv_no_sync=1" in log.read_text()


def test_no_just_refuses_with_the_cure(scratch, tmp_path):
    """Without just on PATH the commit is refused and the cure is printed."""
    repo, env, _ = scratch
    bare = tmp_path / "bare"
    bare.mkdir()
    for tool in ("git", "bash", "env", "mktemp", "rm", "cat", "dirname", "sh"):
        found = shutil.which(tool)
        assert found is not None, tool
        (bare / tool).symlink_to(found)
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    done = git(
        repo,
        "commit",
        "-m",
        "chore: edit",
        env={**env, "PATH": str(bare)},
        check=False,
    )
    assert done.returncode != 0
    assert "brew install just uv" in done.stderr


def test_a_missing_venv_refuses_with_a_fix_line(scratch):
    """With no .venv the commit is refused, its last line a `Fix:` naming
    `just setup`, and just is not run, whatever the record holds."""
    repo, env, log = scratch
    shutil.rmtree(repo / ".venv")
    before = head(repo, env)
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    record_macos(repo, env)
    done = git(repo, "commit", "-m", "chore: edit", env=env, check=False)
    assert done.returncode != 0
    assert head(repo, env) == before
    assert "just setup" in done.stderr
    assert done.stderr.strip().splitlines()[-1] == "Fix: just setup, then commit again"
    assert not log.exists()


MISFORMATTED = 'filegroup(name="a",srcs=["a.txt"])\n'
"""A Bazel file buildifier would change: its arguments on one line, unspaced."""

FORMATTED = 'filegroup(\n    name = "a",\n    srcs = ["a.txt"],\n)\n'
"""The same file as buildifier writes it."""

FORMAT_STAND_IN = """#!/usr/bin/env bash
[ "$1" = pre-commit ] || exit 1
exec "$REAL_JUST" --justfile "$REAL_JUSTFILE" --working-directory "$PWD" _bazel-format
"""
"""A ``just`` that runs, for the hook's ``pre-commit``, the repository's own
``_bazel-format`` recipe with the real ``just``."""


@pytest.mark.skipif(
    shutil.which("just") is None or not (REPO / "tools/bin/buildifier").exists(),
    reason="just and the locked buildifier (brew install just; bash tools/fetch.sh)",
)
@pytest.mark.parametrize(
    ("text", "refused"), [(MISFORMATTED, True), (FORMATTED, False)]
)
def test_a_bazel_file_buildifier_would_change_refuses_the_commit(
    scratch, text, refused
):
    """The hook meets ``_bazel-format`` (buildifier's formatting, its lint
    off) on the export: a ``BUILD.bazel`` it would change is refused, naming
    ``just fmt local bazel``; one as it writes it lands."""
    repo, env, _ = scratch
    (repo.parent / "bin" / "just").write_text(FORMAT_STAND_IN)
    before = head(repo, env)
    (repo / "pkg").mkdir()
    (repo / "pkg" / "BUILD.bazel").write_text(text)
    git(repo, "add", "pkg/BUILD.bazel", env=env)
    done = git(
        repo,
        "commit",
        "-m",
        "build: a package",
        env={
            **env,
            "REAL_JUST": str(shutil.which("just")),
            "REAL_JUSTFILE": str(REPO / "justfile"),
            "SQ_TOOLS": str(REPO / "tools" / "bin"),
        },
        check=False,
    )
    assert (done.returncode != 0) == refused, done.stderr
    assert (head(repo, env) == before) == refused
    if refused:
        assert "pkg/BUILD.bazel" in done.stderr
        assert "Fix: just fmt local bazel" in done.stderr


def test_the_hooks_cures_name_the_module_and_buildifier(scratch):
    """A step that needs the built module is cured by ``just build local
    module``, buildifier's formatting by ``just fmt local bazel``."""
    repo, env, _ = scratch
    (repo / "a.txt").write_text("a-new\n")
    git(repo, "add", "a.txt", env=env)
    done = git(
        repo,
        "commit",
        "-m",
        "chore: edit",
        env={**env, "FAKE_JUST_EXIT": "1"},
        check=False,
    )
    assert done.returncode != 0
    assert "just build local module" in done.stderr
    assert "just fmt local bazel" in done.stderr
