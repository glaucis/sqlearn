"""The DuckDB builds benchmark: what it compares, without the network.

The tests run the queries on this interpreter's own DuckDB over a thousand
rows. They never start the official build's environment (a download), nor the
benchmark.
"""

import math
import sys
from pathlib import Path

import pytest

from validation.benchmarks import duckdb_builds

HERE = [sys.executable, "-I"]


def test_the_script_names_its_page_and_every_group():
    """The queue reads the page and the groups (None: every group) from the script."""
    assert duckdb_builds.PAGE == "docs/benchmarks/duckdb-builds.md"
    assert duckdb_builds.GROUPS is None


def test_every_query_gives_rows_on_the_same_interpreter_twice(tmp_path):
    """One interpreter answers every query, the same rows each time."""
    first = duckdb_builds.answers(HERE, rows=1_000, folder=tmp_path)
    second = duckdb_builds.answers(HERE, rows=1_000, folder=tmp_path)
    assert list(first) == list(duckdb_builds.QUERIES)
    assert all(rows for rows in first.values())
    assert duckdb_builds.differences(first, second) == []


def test_the_parquet_file_is_left_in_the_folder_given_and_nowhere_else(tmp_path):
    """No folder of its own is left behind by a run."""
    duckdb_builds.answers(HERE, rows=1_000, folder=tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["applied.parquet"]


def test_floats_just_inside_the_bound_are_the_same():
    """A float 0.9e-9 of its size away is the same answer; near zero 1e-13."""
    a = {"q": [("a", 1.0, [2.0, 3], 0.0)]}
    b = {"q": [("a", 1.0 + 0.9e-9, [2.0, 3], 1e-13)]}
    assert duckdb_builds.differences(a, b) == []


def test_floats_just_outside_the_bound_differ_and_name_the_query():
    """A float 1.1e-9 of its size away differs, and so does 1e-11 near zero."""
    a = {"q": [("a", 1.0)], "r": [(1,)], "s": [(0.0,)]}
    b = {"q": [("a", 1.0 + 1.1e-9)], "r": [(1,)], "s": [(1e-11,)]}
    assert duckdb_builds.differences(a, b) == ["q", "s"]


def test_integers_and_strings_stay_exact():
    """One apart, or one letter, is a difference; so is another row count."""
    assert duckdb_builds.differences({"q": [(10**9,)]}, {"q": [(10**9 + 1,)]}) == ["q"]
    assert duckdb_builds.differences({"q": [("a",)]}, {"q": [("b",)]}) == ["q"]
    assert duckdb_builds.differences({"q": [(1,)]}, {"q": [(1,), (2,)]}) == ["q"]


def test_the_widest_distance_is_given_in_ulps():
    """Three floats apart is 3 ULPs."""
    three = 1.0
    for _ in range(3):
        three = math.nextafter(three, math.inf)
    assert duckdb_builds.widest({"q": [(1.0, 5)]}, {"q": [(three, 5)]}) == 3.0


def test_another_duckdb_version_is_refused(monkeypatch, capsys):
    """The official build at another release stops the run, with a Fix: line."""

    def version(python):
        return "2.0.0" if python == duckdb_builds.OFFICIAL else "2.0.1"

    def never(*args, **kwargs):
        raise AssertionError("the comparison must not start after a refusal")

    monkeypatch.setattr(duckdb_builds, "_version", version)
    monkeypatch.setattr(duckdb_builds, "_compare", never)
    monkeypatch.setattr(duckdb_builds, "answers", never)
    monkeypatch.setattr(duckdb_builds, "_Child", never)
    assert duckdb_builds.main() == 1
    said = capsys.readouterr().out
    assert "2.0.1" in said and "2.0.0" in said and "Fix:" in said


@pytest.mark.parametrize("name", ["sqlearn", "official"])
def test_each_build_is_started_through_uv_without_sqlearn_on_the_path(name):
    """Both start through uv; the official in an environment of its own."""
    command = {"sqlearn": duckdb_builds.SQLEARN, "official": duckdb_builds.OFFICIAL}[
        name
    ]
    assert command[:2] == ["uv", "run"] and command[-2:] == ["python", "-I"]
    assert ("--isolated" in command) == (name == "official")
    if name == "official":
        assert "--no-project" in command and "duckdb==2.0.1" in command
        here = f"{sys.version_info.major}.{sys.version_info.minor}"
        assert command[command.index("--python") + 1] == here
    else:
        assert "--locked" in command


def test_an_interpreter_that_does_not_start_is_told_with_a_fix(monkeypatch, capsys):
    """Its stderr is printed, with a Fix: line, and the run returns 1."""
    monkeypatch.setattr(duckdb_builds, "SQLEARN", [sys.executable, "-I", "-S"])
    assert duckdb_builds.main() == 1
    said = capsys.readouterr().out
    assert "did not start" in said and "No module named" in said and "Fix:" in said


def test_a_child_that_dies_is_reported_with_the_stage_and_a_fix(monkeypatch, capsys):
    """A build that stops mid-run gives its stage and a Fix: line, and returns 1."""

    def dies(folder):
        raise duckdb_builds.ChildDiedError("learn a scaler (timing, sqlearn's build)")

    monkeypatch.setattr(duckdb_builds, "_version", lambda python: "2.0.1")
    monkeypatch.setattr(duckdb_builds, "_compare", dies)
    assert duckdb_builds.main() == 1
    said = capsys.readouterr().out
    assert "learn a scaler" in said and "Fix:" in said


def test_an_interpreter_that_stops_before_answering_names_its_query():
    """The error `_Child.ask` raises carries the query it was asked."""
    child = duckdb_builds._Child(
        [sys.executable, "-I", "-c", "import sys; sys.exit(0)", "--"], 1, 1, Path("x")
    )
    try:
        with pytest.raises(duckdb_builds.ChildDiedError, match="SELECT 1"):
            child.ask("SELECT 1")
    finally:
        child.close()
