"""Tests of .githooks/pre-push: real pushes from scratch repositories."""

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HOOKS = REPO / ".githooks"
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

# Notes each run's arguments, and fails when FAKE_BAZEL_FAIL is set.
STAND_IN = """#!/usr/bin/env bash
echo "args=$*" >> "$FAKE_BAZEL_LOG"
if [ -n "${FAKE_BAZEL_FAIL-}" ]; then
  echo "pins_test failed: a submodule is off its pin" >&2
  exit 3
fi
exit 0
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


def make(tmp_path, with_bazel):
    """Return a working repository with the hook, a remote, and the stand-in log."""
    remote = tmp_path / "remote.git"
    remote.mkdir()
    repo = tmp_path / "repo"
    repo.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    log = tmp_path / "bazel.log"
    ambient = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("GIT_", "UV_", "FAKE_BAZEL_"))
    }
    env = {
        **ambient,
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "FAKE_BAZEL_LOG": str(log),
    }
    git(remote, "init", "--bare", "-b", "main", env=env)
    git(repo, "init", "-b", "main", env=env)
    git(repo, "config", "user.name", "Test", env=env)
    git(repo, "config", "user.email", "test@example.com", env=env)
    git(repo, "config", "commit.gpgsign", "false", env=env)
    git(repo, "config", "core.hooksPath", ".githooks", env=env)
    git(repo, "remote", "add", "origin", str(remote), env=env)
    (repo / ".githooks").mkdir()
    shutil.copy(HOOKS / "pre-push", repo / ".githooks" / "pre-push")
    (repo / ".githooks" / "pre-push").chmod(0o755)
    python = repo / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    (repo / "validation").mkdir()
    shutil.copy(PASSES, repo / "validation" / "_passes.py")
    (repo / ".gitignore").write_text(".venv/\n")
    if with_bazel:
        bazel = repo / "tools" / "bin" / "bazel"
        bazel.parent.mkdir(parents=True)
        bazel.write_text(STAND_IN)
        bazel.chmod(0o755)
    (repo / "a.txt").write_text("a\n")
    git(repo, "add", "-A", env=env)
    git(repo, "commit", "-m", "chore: start", env=env)
    return repo, env, log


@pytest.fixture
def scratch(tmp_path):
    """A repository with the hook and a stand-in Bazel."""
    return make(tmp_path, with_bazel=True)


def commit(repo, env, name, text):
    """Commit `text` into the file `name`; return the commit."""
    (repo / name).write_text(text)
    git(repo, "add", "-A", env=env)
    git(repo, "commit", "-m", f"chore: {name}", env=env)
    return head(repo, env)


def head(repo, env, name="HEAD"):
    """Return the commit `name` names."""
    return git(repo, "rev-parse", f"{name}^{{commit}}", env=env).stdout.strip()


def tree_of(repo, env, name="HEAD"):
    """Return the tree of the commit `name` names."""
    return git(repo, "rev-parse", f"{name}^{{tree}}", env=env).stdout.strip()


def pass_on(repo, env, name="HEAD", platforms=passes.PLATFORMS):
    """Record that the tree of `name` passed on each of `platforms`."""
    for platform in platforms:
        passes.record(repo, tree_of(repo, env, name), platform)


def push(repo, env, *args):
    """Push with the hook; return the completed process."""
    return git(repo, "push", "origin", *args, env=env, check=False)


def on_remote(repo, env):
    """Return the remote's refs (its HEAD left out), each to its object."""
    out = git(repo, "ls-remote", "--refs", "origin", env=env).stdout
    return {ref: sha for sha, ref in (line.split("\t") for line in out.splitlines())}


def test_a_tip_passed_on_all_three_pushes(scratch):
    """A tip whose tree passed on macOS, Linux arm64 and Windows arm64
    lands."""
    repo, env, _ = scratch
    pass_on(repo, env)
    done = push(repo, env, "main")
    assert done.returncode == 0, done.stderr
    assert on_remote(repo, env) == {"refs/heads/main": head(repo, env)}


def test_a_missing_platform_refuses_and_names_it(scratch):
    """A tip that passed on macOS and Linux alone is refused, the message
    naming the ref, the commit, its tree, the missing platform and the fix;
    pins_test does not run."""
    repo, env, log = scratch
    pass_on(repo, env, platforms=("macos", "linux-arm64"))
    done = push(repo, env, "main")
    assert done.returncode != 0
    assert "refs/heads/main" in done.stderr
    assert head(repo, env) in done.stderr
    assert tree_of(repo, env) in done.stderr
    assert "windows-arm64" in done.stderr
    assert "not passed on: windows-arm64\n" in done.stderr
    assert "Fix: just loop" in done.stderr
    assert "with a clean working tree (`git status` shows nothing)" in done.stderr
    assert "Traceback" not in done.stderr
    assert on_remote(repo, env) == {}
    assert not log.exists()


def test_an_unrecorded_tip_names_every_platform(scratch):
    """A tip with no record is refused, each of the three platforms named."""
    repo, env, _ = scratch
    done = push(repo, env, "main")
    assert done.returncode != 0
    for platform in passes.PLATFORMS:
        assert platform in done.stderr
    assert on_remote(repo, env) == {}


def test_a_new_branch_is_checked(scratch):
    """A branch the remote does not have is checked by its tip."""
    repo, env, _ = scratch
    pass_on(repo, env)
    assert push(repo, env, "main").returncode == 0
    git(repo, "switch", "-c", "topic", env=env)
    tip = commit(repo, env, "b.txt", "b\n")
    done = push(repo, env, "topic")
    assert done.returncode != 0
    assert tip in done.stderr
    assert "refs/heads/topic" in done.stderr
    pass_on(repo, env)
    done = push(repo, env, "topic")
    assert done.returncode == 0, done.stderr
    assert on_remote(repo, env)["refs/heads/topic"] == tip


def test_a_deleted_ref_needs_nothing(scratch):
    """Deleting a remote branch needs no record."""
    repo, env, _ = scratch
    pass_on(repo, env)
    assert push(repo, env, "main", "main:refs/heads/gone").returncode == 0
    commit(repo, env, "b.txt", "b\n")
    done = push(repo, env, ":refs/heads/gone")
    assert done.returncode == 0, done.stderr
    assert "refs/heads/gone" not in on_remote(repo, env)


def test_a_merge_tip_is_checked(scratch):
    """A merge commit at the tip is checked by its own tree, whatever its
    parents passed."""
    repo, env, _ = scratch
    git(repo, "switch", "-c", "topic", env=env)
    commit(repo, env, "b.txt", "b\n")
    pass_on(repo, env)
    git(repo, "switch", "main", env=env)
    commit(repo, env, "c.txt", "c\n")
    pass_on(repo, env)
    git(repo, "merge", "--no-edit", "-m", "chore: merge", "topic", env=env)
    merge = head(repo, env)
    done = push(repo, env, "main")
    assert done.returncode != 0
    assert merge in done.stderr
    pass_on(repo, env)
    done = push(repo, env, "main")
    assert done.returncode == 0, done.stderr
    assert on_remote(repo, env)["refs/heads/main"] == merge


def test_a_force_push_is_checked(scratch):
    """A force push that rewrites the remote's branch is checked by its new
    tip."""
    repo, env, _ = scratch
    commit(repo, env, "b.txt", "b\n")
    pass_on(repo, env)
    assert push(repo, env, "main").returncode == 0
    git(repo, "reset", "--hard", "HEAD~1", env=env)
    rewritten = commit(repo, env, "c.txt", "c\n")
    done = push(repo, env, "--force", "main")
    assert done.returncode != 0
    assert rewritten in done.stderr
    pass_on(repo, env)
    done = push(repo, env, "--force", "main")
    assert done.returncode == 0, done.stderr
    assert on_remote(repo, env)["refs/heads/main"] == rewritten


def test_an_annotated_tag_is_checked_through_its_commit(scratch):
    """An annotated tag is checked by the commit it points at."""
    repo, env, _ = scratch
    git(repo, "tag", "-a", "-m", "v", "v0", env=env)
    done = push(repo, env, "v0")
    assert done.returncode != 0
    assert head(repo, env) in done.stderr
    pass_on(repo, env)
    done = push(repo, env, "v0")
    assert done.returncode == 0, done.stderr
    assert "refs/tags/v0" in on_remote(repo, env)


def test_earlier_commits_need_no_record(scratch):
    """Only the pushed tip needs a record: the commits under it need none."""
    repo, env, _ = scratch
    commit(repo, env, "b.txt", "b\n")
    commit(repo, env, "c.txt", "c\n")
    pass_on(repo, env)
    done = push(repo, env, "main")
    assert done.returncode == 0, done.stderr


def test_pins_test_still_runs(scratch):
    """A passed tip runs pins_test through the checkout's Bazel, and lands."""
    repo, env, log = scratch
    pass_on(repo, env)
    done = push(repo, env, "main")
    assert done.returncode == 0, done.stderr
    assert "args=test //engine/bazel/tests:pins_test" in log.read_text()


def test_a_failing_pins_test_refuses_the_push(scratch):
    """A failing pins_test shows Bazel's output and nothing is pushed."""
    repo, env, *_ = scratch
    pass_on(repo, env)
    done = push(repo, {**env, "FAKE_BAZEL_FAIL": "1"}, "main")
    assert done.returncode != 0
    assert "a submodule is off its pin" in done.stderr
    assert "Fix:" in done.stderr
    assert on_remote(repo, env) == {}


def test_pre_push_without_bazel_refuses(tmp_path):
    """With no tools/bin/bazel the hook refuses and names the fix."""
    repo, env, log = make(tmp_path, with_bazel=False)
    pass_on(repo, env)
    done = push(repo, env, "main")
    assert done.returncode != 0
    assert "Fix: just setup" in done.stderr
    assert not log.exists()


def test_a_missing_venv_refuses_with_a_fix_line(scratch):
    """With no .venv the hook refuses before pins_test, naming the fix."""
    repo, env, log = scratch
    pass_on(repo, env)
    shutil.rmtree(repo / ".venv")
    done = push(repo, env, "main")
    assert done.returncode != 0
    assert "Fix: just setup" in done.stderr
    assert on_remote(repo, env) == {}
    assert not log.exists()


def test_an_unreadable_record_refuses_with_its_fix(scratch):
    """When the record cannot be asked, the push is refused with a Fix:
    line, never a traceback, and pins_test does not run."""
    repo, env, log = scratch
    pass_on(repo, env)
    # Under Bazel the copy is read-only, as its runfile is: replace it.
    (repo / "validation" / "_passes.py").unlink()
    (repo / "validation" / "_passes.py").write_text("raise SystemExit(2)\n")
    done = push(repo, env, "main")
    assert done.returncode != 0
    assert "Fix:" in done.stderr
    assert "Traceback" not in done.stderr
    assert on_remote(repo, env) == {}
    assert not log.exists()
