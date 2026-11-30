"""Tests of how the justfile is laid out: the root and the files it imports."""

import os
import re
import subprocess

import pytest

from tests import _justfile
from validation import _command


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


TYPES = {
    "fmt": ["python", "markdown", "engine"],
    "fetch": ["mathjax", "inventories", "mull"],
}
"""Each task's types, in the order the spec gives them."""


@pytest.mark.parametrize("task", TYPES)
def test_a_task_has_the_types_the_spec_gives_it(task):
    """One private recipe a type, and the task's own recipe beside them."""
    assert list(_command.types(_justfile.REPO, task)) == TYPES[task]
    assert not _justfile.dump()["recipes"][task]["private"]


def test_no_recipe_of_the_old_names_is_left():
    """A deleted name is kept as no alias."""
    found = _justfile.dump()
    assert found["aliases"] == {}
    assert OLD & set(found["recipes"]) == set()


OLD = {
    *("fmt-python", "fmt-markdown", "fmt-engine"),
    *("fetch-mathjax", "fetch-inventories", "fetch-mull"),
}
"""Names the grammar replaced."""


def test_each_option_is_a_variable_exported_with_its_default():
    """An option holds when a recipe starts another, and an unknown one stops
    the command before anything runs (just's own rule for a variable)."""
    found = _justfile.dump()["assignments"]
    for name, default in _command.OPTIONS.items():
        variable = f"SQ_{name.upper()}"
        assert found[name]["value"] == ["call", "env", variable, default]
        assert found[variable]["export"]
        assert found[variable]["value"] == ["variable", name]


FETCHED = {
    "mathjax": ["docs/_static/mathjax/tex-chtml.js"],
    "inventories": ["docs/_inventories/python.inv", "docs/_inventories/duckdb.inv"],
}

CURL = """#!/bin/sh
echo curl >> "$CALLS"
exit 7
"""


@pytest.mark.parametrize("name", FETCHED)
@pytest.mark.parametrize("depth", ["fast", "deep"])
def test_fast_skips_a_download_that_is_there_and_deep_takes_it_again(
    tmp_path, name, depth
):
    """The stand-in curl logs that it was asked, and fails."""
    _justfile.copy(tmp_path)
    for path in FETCHED[name]:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("there\n")
    pins = [
        _justfile.dump()["assignments"][v]["value"]
        for v in ("mathjax_version", "mathjax_integrity", "font_integrity")
    ]
    if name == "mathjax":
        (tmp_path / "docs/_static/mathjax/.pinned").write_text("\n".join(pins) + "\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "curl").write_text(CURL)
    (tools / "curl").chmod(0o755)
    report = tmp_path / "report"
    env = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "CALLS": str(tmp_path / "calls.log"),
        "SQ_REPORT": str(report),
        "SQ_PIECE": f"fetch-{name}",
    }
    done = subprocess.run(
        ["just", f"_fetch-{name}", depth],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    asked = (tmp_path / "calls.log").exists()
    assert asked == (depth == "deep"), done.stdout + done.stderr
    assert (done.returncode == 0) == (depth == "fast")
    assert report.exists() == (depth == "fast")
