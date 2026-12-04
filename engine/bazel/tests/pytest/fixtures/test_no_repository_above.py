"""Git finds no repository above a copy's root (engine/bazel/pytest_main.py).

The copy lies under Bazel's execroot, whose links lead to the checkout's
`.git`: the main stops git's search at the copy's root, so a git read there
fails rather than reading the checkout. The test that starts the main puts
the copy in a repository of its own, which git must not find.
"""

import subprocess
from pathlib import Path


def test_git_reads_no_repository_from_the_root() -> None:
    """`git rev-parse` from the root finds no repository."""
    done = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=Path.cwd(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0, done.stdout
    assert "not a git repository" in done.stderr


def test_a_scratch_repository_below_works(tmp_path: Path) -> None:
    """A repository a test makes in its own folder is found."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "sub").mkdir()
    done = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=tmp_path / "sub",
        capture_output=True,
        text=True,
        check=True,
    )
    assert Path(done.stdout.strip()).resolve() == tmp_path.resolve()
