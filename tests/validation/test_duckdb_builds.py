"""The DuckDB builds benchmark: what it compares, without the network.

The tests run the queries on this interpreter's own DuckDB over a thousand
rows. They never start the official build's environment (a download), nor the
benchmark.
"""

import math
import sys

import pytest

from validation.benchmarks import duckdb_builds

HERE = [sys.executable, "-I"]


def _apart(value: float, ulps: int) -> float:
    for _ in range(ulps):
        value = math.nextafter(value, math.inf)
    return value


def test_the_script_names_its_page_and_every_group():
    """The queue reads the page and the groups (None: every group) from the script."""
    assert duckdb_builds.PAGE == "docs/benchmarks/duckdb-builds.md"
    assert duckdb_builds.GROUPS is None


def test_every_query_gives_rows_on_the_same_interpreter_twice():
    """One interpreter answers every query, the same rows each time."""
    first = duckdb_builds.answers(HERE, rows=1_000)
    second = duckdb_builds.answers(HERE, rows=1_000)
    assert list(first) == list(duckdb_builds.QUERIES)
    assert all(rows for rows in first.values())
    assert duckdb_builds.differences(first, second) == []


def test_answers_four_ulps_apart_are_the_same():
    """Floats up to 4 ULPs apart count as the same answer."""
    a = {"q": [("a", 1.0, [2.0, 3])]}
    b = {"q": [("a", _apart(1.0, 4), [2.0, 3])]}
    assert duckdb_builds.differences(a, b) == []


def test_answers_five_ulps_apart_differ_and_name_the_query():
    """Floats 5 ULPs apart differ, and the query is named."""
    a = {"q": [("a", 1.0)], "r": [(1,)]}
    b = {"q": [("a", _apart(1.0, 5))], "r": [(1,)]}
    assert duckdb_builds.differences(a, b) == ["q"]


def test_other_rows_or_other_text_differ():
    """A different row count or a different text is a difference."""
    assert duckdb_builds.differences({"q": [(1,)]}, {"q": [(1,), (2,)]}) == ["q"]
    assert duckdb_builds.differences({"q": [("a",)]}, {"q": [("b",)]}) == ["q"]


def test_another_duckdb_version_is_refused(monkeypatch, capsys):
    """The official build at another release stops the run, with a Fix: line."""

    def version(python):
        return "2.0.0" if python == duckdb_builds.OFFICIAL else "2.0.1"

    monkeypatch.setattr(duckdb_builds, "_version", version)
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
