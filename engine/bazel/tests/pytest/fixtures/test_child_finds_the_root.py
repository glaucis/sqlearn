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
