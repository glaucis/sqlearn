"""Tests of .githooks/pre-push: real pushes from scratch repositories."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HOOKS = REPO / ".githooks"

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


def test_pre_push_runs_pins_test(scratch):
    """A push runs pins_test through the checkout's Bazel, and lands."""
    repo, env, log = scratch
    done = git(repo, "push", "origin", "main", env=env, check=False)
    assert done.returncode == 0, done.stderr
    assert "args=test //engine/bazel/tests:pins_test" in log.read_text()


def test_a_failing_pins_test_refuses_the_push(scratch):
    """A failing pins_test shows Bazel's output and nothing is pushed."""
    repo, env, *_ = scratch
    done = git(
        repo,
        "push",
        "origin",
        "main",
        env={**env, "FAKE_BAZEL_FAIL": "1"},
        check=False,
    )
    assert done.returncode != 0
    assert "a submodule is off its pin" in done.stderr
    assert "Fix:" in done.stderr
    remote = git(repo, "ls-remote", "origin", env=env).stdout
    assert remote.strip() == ""


def test_pre_push_without_bazel_refuses(tmp_path):
    """With no tools/bin/bazel the hook refuses and names the fix."""
    repo, env, log = make(tmp_path, with_bazel=False)
    done = git(repo, "push", "origin", "main", env=env, check=False)
    assert done.returncode != 0
    assert "Fix: just setup" in done.stderr
    assert not log.exists()
