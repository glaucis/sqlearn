"""uv runs the test's own Python on every version, 3.12's target among them.

The copy holds no `.python-version`, and uv searches upward from it, through
Bazel's execution root, to the checkout's: UV_PYTHON, which the main sets
from `--uv-python` on every target, is what uv takes instead.
"""

import os
import subprocess
import sys
from pathlib import Path


def test_uv_runs_the_tests_python() -> None:
    """UV_PYTHON is the test's version, and `uv run` runs the test's Python."""
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    assert os.environ.get("UV_PYTHON") == version
    done = subprocess.run(
        ["uv", "run", "--no-project", "python", "-c", "import sys; print(sys.prefix)"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert Path(done.stdout.strip()).resolve() == Path(sys.prefix).resolve()
