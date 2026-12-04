"""A copy run without `--writable` is read-only (engine/bazel/pytest_main.py).

The test that starts the main gives it a copy it can write: the main's own
copy of it, the one the test runs from, is read-only all the same.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
"""The root the test runs from: this file lies at tests/test_case.py."""


def test_a_new_file_at_the_root_is_refused() -> None:
    """A file cannot be made at the root."""
    with pytest.raises(PermissionError):
        (ROOT / "written.txt").write_text("written\n")


def test_a_file_of_the_root_is_refused() -> None:
    """A file the copy holds cannot be written."""
    with pytest.raises(PermissionError):
        (ROOT / "pyproject.toml").write_text("written\n")
