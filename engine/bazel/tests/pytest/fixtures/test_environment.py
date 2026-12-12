"""The environment the main gives a test (engine/bazel/pytest_main.py).

The tools' folder the main was given is in `SQ_EXPECTED_TOOLS`, which the
test that starts the main sets.
"""

import os
import subprocess
import sys
from pathlib import Path


def test_home_is_the_tests_own() -> None:
    """HOME is under Bazel's TEST_TMPDIR, never the user's."""
    home = Path(os.environ["HOME"]).resolve()
    assert home.is_relative_to(Path(os.environ["TEST_TMPDIR"]).resolve())


def test_the_cache_root_is_the_tests_own() -> None:
    """SQ_CACHE, the root a `just` names and creates, is under TEST_TMPDIR.

    Never the machine's, beside the checkout, which the sandbox makes
    read-only and a fresh machine does not have.
    """
    root = Path(os.environ.get("SQ_CACHE", "/")).resolve()
    assert root.is_relative_to(Path(os.environ["TEST_TMPDIR"]).resolve())
    assert root.is_dir()


def test_git_reads_the_tests_configuration() -> None:
    """Git's global configuration is tests/bazel.gitconfig, not the user's."""
    email = subprocess.run(
        ["git", "config", "user.email"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert email == "t@t"


def test_a_child_python_imports_what_the_test_does() -> None:
    """A child started as sys.executable imports pytest, as the test does."""
    subprocess.run([sys.executable, "-c", "import pytest"], check=True)


def test_a_child_python_with_an_environment_of_its_own_imports_it_too() -> None:
    """A child given an environment of its own still imports pytest.

    As a `.venv` interpreter does: tests/checks/test_tools_by_path.py starts
    one with PATH and SQ_TOOLS alone.
    """
    subprocess.run(
        [sys.executable, "-c", "import pytest"],
        env={"PATH": "/usr/bin:/bin"},
        check=True,
    )


def test_the_tools_come_first_on_the_path() -> None:
    """PATH starts with the tools' folder.

    On Windows it starts with the folders the tools' links lead to: a
    program run through a link looks for its DLLs beside the link.
    """
    tools = Path(os.environ["SQ_EXPECTED_TOOLS"])
    wanted = [tools.resolve()]
    if sys.platform == "win32":
        wanted = sorted({link.resolve().parent for link in tools.iterdir()})
    found = [Path(p).resolve() for p in os.environ["PATH"].split(os.pathsep)]
    assert found[: len(wanted)] == wanted


def test_uv_runs_the_tests_python() -> None:
    """`uv run --no-project python` is the test's own Python.

    As in `uv run`'s environment today: never one uv would download or find
    elsewhere.
    """
    done = subprocess.run(
        ["uv", "run", "--no-project", "python", "-c", "import sys; print(sys.prefix)"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert Path(done.stdout.strip()).resolve() == Path(sys.prefix).resolve()


def test_pytests_temporary_folders_are_the_tests_own(tmp_path: Path) -> None:
    """tmp_path lies under TEST_TMPDIR, never in a folder other runs share.

    pytest's default root, pytest-of-<user> in the system's temporary folder,
    is shared by every target running at once, and each run's clean-up of it
    removes the others' old folders under them.
    """
    scratch = Path(os.environ["TEST_TMPDIR"]).resolve()
    assert tmp_path.resolve().is_relative_to(scratch)
