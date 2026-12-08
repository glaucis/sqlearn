"""The suite's setup: the locked tools on ``PATH``, the proof's token, and
the fixtures every test runs under. Which test files run on Windows is
Bazel's to say (``SQ_WINDOWS_SKIPPED`` in engine/bazel/pytest.bzl).
"""

import os
import sys
from pathlib import Path

import pytest

from validation import _tools

REPO = Path(__file__).resolve().parents[1]

# The tools under test are this checkout's, when they are fetched, and a test that
# fakes one on the PATH is not overruled: they come after whatever it puts first,
# so SQ_TOOLS, which recipes and modules put before everything, names no folder.
# What a command proved, or a test of the proof, is the test's own affair.
_TOOLS = Path(os.environ.get("SQ_TOOLS") or REPO / "tools" / "bin")
if sys.platform != "win32" and _TOOLS.is_dir():
    os.environ["PATH"] = os.pathsep.join([str(_TOOLS), os.environ["PATH"]])
    os.environ.setdefault(
        "SQ_LLVM_ROOT", str(_TOOLS.parent / ".pixi" / "envs" / "default")
    )
os.environ["SQ_TOOLS"] = str(REPO / "tests" / "no-tools")
os.environ["SQ_PROVED"] = _tools.token()


@pytest.fixture(autouse=True)
def _tools_a_test_takes_for_granted(request, monkeypatch):
    """The tools are not what a test is of, and it may fake one: their word is one,
    and what passes is recorded, but for the tests of the proof itself. A test that
    starts the checks as a process puts tests/assumed on its PYTHONPATH."""
    if request.path.name != "test__tools.py":
        monkeypatch.setattr(_tools, "in_use", lambda: "the tests' tools")
        monkeypatch.setattr(_tools, "trusted", lambda: True)


@pytest.fixture(autouse=True)
def _no_command_around_the_test(monkeypatch):
    """Keep the running command's words from the recipes a test starts.

    ``just test local python`` exports its options and the file a piece
    reports to; a recipe or a check under test would read them as its own.
    """
    for name in ("DRY", "PRESET", "PYTHON", "SECONDS", "PROFILE", "OUT"):
        monkeypatch.delenv(f"SQ_{name}", raising=False)
    for name in ("SQ_REPORT", "SQ_PIECE", "SQ_SWEEP"):
        monkeypatch.delenv(name, raising=False)
