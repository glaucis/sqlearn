"""A child Python finds a package of the root by name, from any folder.

As `python -m validation` does today from the repository.
"""

import subprocess
import sys
from pathlib import Path


def test_a_child_imports_a_package_of_the_root(tmp_path: Path) -> None:
    """`python -m stand_in` runs the root's stand_in/ from another folder."""
    done = subprocess.run(
        [sys.executable, "-m", "stand_in"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.stdout.strip() == "the root's stand_in", done.stderr


def test_a_package_of_the_current_folder_comes_before_the_roots(
    tmp_path: Path,
) -> None:
    """`python -m stand_in` in a folder holding its own runs that one first.

    As a child does today: Python puts its current folder first on the path
    for `-m`, before PYTHONPATH's root.
    """
    (tmp_path / "stand_in").mkdir()
    (tmp_path / "stand_in" / "__init__.py").write_text("")
    (tmp_path / "stand_in" / "__main__.py").write_text(
        'print("the folder\'s stand_in")\n'
    )
    done = subprocess.run(
        [sys.executable, "-m", "stand_in"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.stdout.strip() == "the folder's stand_in", done.stderr
