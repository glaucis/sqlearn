"""A test that writes a file at the root of the repository it lies in."""

from pathlib import Path


def test_writes_a_file_at_the_root() -> None:
    """Writes the root's `written.txt`, two folders above this file."""
    (Path(__file__).resolve().parents[1] / "written.txt").write_text("written\n")
