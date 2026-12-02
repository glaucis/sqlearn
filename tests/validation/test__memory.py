"""Tests of what a type remembers (``validation._memory``)."""

import pytest

from tests import _justfile
from validation import (
    _bench,
    _checks,
    _ctest,
    _groups,
    _memory,
    _pytest_sets,
    _stores,
)


@pytest.fixture
def answers(monkeypatch):
    """Stand-ins for what each record answers, and who was asked."""
    asked = []

    def label(preset, root):
        asked.append(preset)
        return {"core": [], "raw": ["changed"]}

    monkeypatch.setattr(_ctest, "due", label)
    monkeypatch.setattr(_pytest_sets, "due", lambda root: {"library": []})
    monkeypatch.setattr(_checks, "why", lambda task, root: [f"{task.name} changed"])
    return asked


def built(root, *presets):
    """Make each preset's build folder look configured."""
    for preset in presets:
        folder = root / "engine" / "build" / preset
        folder.mkdir(parents=True)
        (folder / "CMakeCache.txt").touch()


def test_the_cxx_tests_answer_by_label_of_the_preset_chosen(
    tmp_path, answers, monkeypatch
):
    """preset= names the build the labels are of."""
    built(tmp_path, "dev", "tsan")
    assert _memory.due("test", "engine", tmp_path) == {
        "dev core": [],
        "dev raw": ["changed"],
    }
    monkeypatch.setenv("SQ_PRESET", "tsan")
    assert "tsan core" in (_memory.due("test", "engine", tmp_path) or {})


def test_a_preset_never_built_is_not_built_for_the_answer(tmp_path, answers):
    """A dry run that compiled for minutes would be no dry run."""
    assert _memory.due("test", "engine", tmp_path) == {"dev": [_memory.NOT_BUILT]}
    assert answers == []


def test_the_sanitizers_answer_for_each_of_theirs(tmp_path, answers):
    """Built or not, each preset is named."""
    built(tmp_path, "dev")
    found = _memory.due("test", "sanitize", tmp_path) or {}
    assert found["dev core"] == []
    assert found["tsan"] == [_memory.NOT_BUILT]


def test_the_python_tests_answer_by_set_on_the_floor_alone(
    tmp_path, answers, monkeypatch
):
    """The other versions keep no record, so they always run."""
    assert _memory.due("test", "python", tmp_path) == {"library": []}
    later = [_memory.NOT_KEPT]
    for value, units in (
        ("3.13", {"python 3.13": later}),
        ("3.12,3.13", {"library": [], "python 3.13": later}),
        ("all", {"library": [], "python 3.13": later, "python 3.14": later}),
    ):
        monkeypatch.setenv("SQ_PYTHON", value)
        assert _memory.due("test", "python", tmp_path) == units


def test_the_versions_known_here_are_the_matrix(monkeypatch):
    """The recipe's list and this one are the same."""
    found = _justfile.dump()["assignments"]["matrix"]["value"]
    assert tuple(found.split()) == _memory.PYTHONS


def test_an_unreadable_benchmark_is_a_reason_not_a_traceback(tmp_path, monkeypatch):
    """A module that was never built has no manifest to read."""

    def broken(root):
        raise _groups.Unreadable("no manifest")

    monkeypatch.setattr(_bench, "due", broken)
    assert _memory.due("bench", "bench_x", tmp_path) == {"bench_x": ["no manifest"]}


def test_a_dry_clean_names_the_folders_and_uvs_old_copies(tmp_path, monkeypatch):
    """Everything the command would remove."""
    monkeypatch.setattr(_stores, "stale", lambda *args: [tmp_path / "build" / "x"])
    monkeypatch.setattr(_stores, "oldest", lambda keep: [tmp_path / "copy"])
    units = _memory.due("clean", "stale", tmp_path) or {}
    assert list(units) == ["build/x", str(tmp_path / "copy")]


@pytest.mark.parametrize(
    ("task", "name"), [("check", "lint"), ("test", "sql"), ("build", "docs")]
)
def test_a_task_of_the_selection_answers_for_itself(tmp_path, answers, task, name):
    """One unit, the type."""
    assert _memory.due(task, name, tmp_path) == {name: [f"{name} changed"]}


@pytest.mark.parametrize(
    ("task", "name"), [("check", "secrets"), ("build", "engine"), ("fmt", "python")]
)
def test_a_type_with_no_memory_has_no_answer(tmp_path, answers, task, name):
    """It runs every time."""
    assert _memory.due(task, name, tmp_path) is None


@pytest.mark.parametrize(
    ("before", "after", "found"),
    [
        ({"lint": []}, {"lint": []}, ["lint"]),
        ({"lint": ["changed"]}, {"lint": ["changed"]}, []),
        ({"core": [], "raw": []}, {"core": ["x"], "raw": []}, ["core"]),
        ({"core": [], "raw": ["y"]}, {"core": ["x"], "raw": []}, ["core"]),
        ({"core": [], "raw": ["y"]}, {"core": [], "raw": ["y"]}, []),
        ({"core": [], "raw": []}, {"core": [], "raw": []}, ["test"]),
        ({}, {}, []),
    ],
)
def test_a_missed_rerun_is_a_failure_fast_would_have_skipped(before, after, found):
    """By unit when one is named, by type when every unit was unchanged."""
    name = next(iter(before), "test") if len(before) == 1 else "test"
    assert _memory.missed(before, after, name) == found


def test_every_task_of_the_selection_is_a_type():
    """A task no type runs would never be run, nor answered for."""
    assert set(_checks.TASKS) == {
        *("format", "lint", "spelling", "links", "docstrings", "typing"),
        "libraries",
        *("analysis", "includes", "headers", "sql", "docs"),
        *("leaks", "fuzz", "mutate", "coverage", "package"),
    }
