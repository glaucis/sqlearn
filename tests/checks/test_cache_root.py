"""The cache root (``tools/cache_root.sh``): one folder a machine, named once.

``SQ_CACHE`` names it; without it, it is ``sqlearn_cache`` beside the main
checkout, whichever worktree asks. Each test runs the script in a scratch git
repository, with a clean environment.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "tools" / "cache_root.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="Windows has no cache root script yet"
)


def git(cwd: Path, *args: str) -> None:
    """Run git in ``cwd`` with an author, failing the test on an error."""
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        },
    )


def run(cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """Run the script in ``cwd`` with PATH, a HOME and ``env`` alone."""
    clean = {"PATH": os.environ["PATH"], "HOME": str(cwd), **env}
    return subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=cwd,
        env=clean,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """A git repository with one commit, at ``<tmp>/work/sqlearn``."""
    root = tmp_path / "work" / "sqlearn"
    root.mkdir(parents=True)
    git(root, "init", "-q")
    git(root, "commit", "-q", "--allow-empty", "-m", "start")
    return root.resolve()


def test_sq_cache_names_the_root(checkout: Path, tmp_path: Path) -> None:
    """SQ_CACHE is the root, and the script creates it."""
    named = tmp_path / "elsewhere"
    result = run(checkout, SQ_CACHE=str(named))
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{named}\n"
    assert named.is_dir()


def test_the_default_is_beside_the_main_checkout(checkout: Path) -> None:
    """Without SQ_CACHE the root is ``sqlearn_cache`` beside the checkout."""
    result = run(checkout)
    assert result.returncode == 0, result.stderr
    expected = checkout.parent / "sqlearn_cache"
    assert result.stdout == f"{expected}\n"
    assert expected.is_dir()


def test_a_worktree_gets_the_main_checkouts_root(
    checkout: Path, tmp_path: Path
) -> None:
    """A worktree elsewhere gets the main checkout's root."""
    other = tmp_path / "other" / "wt"
    git(checkout, "worktree", "add", "-q", str(other))
    result = run(other.resolve())
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{checkout.parent / 'sqlearn_cache'}\n"


def test_a_nested_worktree_gets_the_main_checkouts_root(checkout: Path) -> None:
    """A worktree inside the checkout gets the main checkout's root."""
    nested = checkout / ".claude" / "worktrees" / "x"
    git(checkout, "worktree", "add", "-q", str(nested))
    result = run(nested)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{checkout.parent / 'sqlearn_cache'}\n"


def test_a_root_with_a_space_works(checkout: Path, tmp_path: Path) -> None:
    """A root whose path has a space is printed whole."""
    named = tmp_path / "a b" / "c"
    result = run(checkout, SQ_CACHE=str(named))
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{named}\n"
    assert named.is_dir()


def test_a_relative_root_is_refused(checkout: Path) -> None:
    """A relative SQ_CACHE is refused with a Fix: line, creating nothing."""
    result = run(checkout, SQ_CACHE="cache")
    assert result.returncode == 1
    assert "Fix:" in result.stderr
    assert result.stdout == ""
    assert not (checkout / "cache").exists()


@pytest.mark.parametrize("named", ["C:/Users/r/sqlearn_cache", "D:\\a\\cache"])
def test_a_drive_path_is_whole_in_gits_bash_on_windows(
    checkout: Path, tmp_path: Path, named: str
) -> None:
    """Under Git for Windows' bash (``uname -s`` says MINGW64_NT-...), a path
    from a drive is whole: the runners name the root in Windows' spelling,
    which Bazel, ccache and actions/cache all read."""
    fake = tmp_path / "bin"
    fake.mkdir()
    uname = fake / "uname"
    uname.write_text("#!/bin/sh\necho MINGW64_NT-10.0-26100\n")
    uname.chmod(0o755)
    result = run(
        checkout,
        SQ_CACHE=named,
        PATH=f"{fake}{os.pathsep}{os.environ['PATH']}",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{named}\n"


def test_a_drive_path_is_refused_outside_windows(checkout: Path) -> None:
    """On macOS and Linux ``C:/...`` is a relative path, refused."""
    result = run(checkout, SQ_CACHE="C:/Users/r/sqlearn_cache")
    assert result.returncode == 1
    assert "Fix:" in result.stderr
    assert not (checkout / "C:").exists()


def test_outside_git_is_refused(tmp_path: Path) -> None:
    """Outside a git checkout, with no SQ_CACHE, it is refused with a Fix: line."""
    bare = tmp_path / "nowhere"
    bare.mkdir()
    if shutil.which("git") is None:
        pytest.skip("git is needed")
    result = run(bare)
    assert result.returncode == 1
    assert "Fix:" in result.stderr
    assert result.stdout == ""
