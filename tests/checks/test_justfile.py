"""Tests of how the justfile is laid out: the root and the files it imports."""

import re

from tests import _justfile


def test_every_file_under_just_is_imported():
    """The root imports each file under ``just/``, and no other."""
    root = (_justfile.REPO / "justfile").read_text(encoding="utf-8")
    imported = re.findall(r"^import '(just/[a-z-]+\.just)'$", root, re.MULTILINE)
    present = [f"just/{path.name}" for path in _justfile.files()[1:]]
    assert present
    assert sorted(imported) == present


def test_no_file_of_recipes_passes_four_hundred_lines():
    """A file that grows past reading is cut by subject."""
    for path in _justfile.files():
        lines = len(path.read_text(encoding="utf-8").splitlines())
        assert lines <= 400, f"{path.name} has {lines} lines"
