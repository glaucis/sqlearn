"""No file of a checkout lies above a copy's root (engine/bazel/pytest_main.py).

A copy Bazel makes lies under its execution root, whose links lead to the
checkout: a tool that searches upward from the copy for its project's file
(`just` for a justfile, git for `.git`, uv for `.python-version`,
`pyproject.toml` or `uv.lock`) would read the checkout's. The main runs the
test from a copy of the copy in a folder with none of them above it; the test
that starts the main puts the copy it gives under a folder holding each.
"""

import os
import subprocess
from pathlib import Path

UPWARD = ("justfile", ".git", ".python-version", "pyproject.toml", "uv.lock")
"""The files a tool searches upward for, as the main's own list."""

ROOT = Path(__file__).resolve().parents[1]
"""The root the test runs from: this file lies at tests/test_case.py."""


def test_no_checkout_file_lies_above_the_root() -> None:
    """Every ancestor of the root holds none of UPWARD."""
    found = [
        str(ancestor / name)
        for ancestor in ROOT.parents
        for name in UPWARD
        if os.path.lexists(ancestor / name)
    ]
    assert found == []


def test_just_finds_no_justfile_from_the_root() -> None:
    """`just --summary` from the root fails: no justfile, not the checkout's."""
    done = subprocess.run(
        ["just", "--summary"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0, done.stdout
    # just's own words, "error: no justfile found", by version in either case.
    assert "no justfile found" in done.stderr.lower(), done.stderr
