"""Tests of what a runner runs (``validation._runner``): on a scratch justfile
whose types are stand-ins that log their runs."""

import json
import os
import subprocess

import pytest

from validation import _places, _runner

JUSTFILE = """
set shell := ["bash", "-euo", "pipefail", "-c"]

preset := env("SQ_PRESET", "dev")
export SQ_PRESET := preset
python := env("SQ_PYTHON", "3.12")
export SQ_PYTHON := python

[positional-arguments]
test *words:
    @uv run --no-project python -m validation._command test "$@"

[positional-arguments]
build *words:
    @uv run --no-project python -m validation._command build "$@"

# The Python tests
[private]
[metadata('options=python')]
_test-python depth:
    @echo python {{{{ depth }}}} $SQ_PYTHON >> calls.log

# The C++ tests
[private]
[metadata('options=preset')]
_test-engine depth:
    @echo engine {{{{ depth }}}} $SQ_PRESET >> calls.log
    @echo rows=${{SQ_ROWS:-}} place=${{SQ_PLACE:-}} >> seen.log
    @if [ -e engine-fails ]; then exit 7; fi

# The module
[private]
_build-module depth:
    @echo module {{{{ depth }}}} >> calls.log
    @if [ -e module-fails ]; then exit 9; fi

# The site
[private]
_build-docs depth:
    @echo docs {{{{ depth }}}} >> calls.log
"""

HOME = _runner.HOME
STAGES = (
    (_places.Stage(("build", "module"), depth="fast"),),
    (
        _places.Stage(("test", "engine"), ("preset=release",)),
        _places.Stage(("test", "python")),
    ),
    (_places.Stage(("build", "docs")),),
)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A scratch repository, and a place ``macos-arm64`` of three stages."""
    for name in [n for n in os.environ if n.startswith(("GIT_", "SQ_"))]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("PYTHONPATH", str(HOME))
    (tmp_path / "justfile").write_text(JUSTFILE.format())
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    made = _places.Place(
        "macos-arm64", "xcode-27", (_places.Machine("proof", STAGES),), {"CC": "cl"}
    )
    monkeypatch.setitem(_places.PLACES, "macos-arm64", made)
    return tmp_path


def given(**words):
    """The environment a workflow gives a run."""
    known = {
        "place": "macos-arm64",
        "task": "test",
        "types": "engine",
        "depth": "fast",
        "options": "",
    }
    return {f"SQ_{k.upper()}": v for k, v in {**known, **words}.items()}


def run(repo, **words):
    """Run what `words` say, and return the code and the rows written."""
    out = repo / "out"
    code = _runner.run({**os.environ, **given(**words)}, repo, out)
    (rows,) = out.glob("*.json")
    return code, json.loads(rows.read_text())


def calls(repo):
    """Return the stand-ins that ran, in order."""
    log = repo / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


def test_a_piece_runs_by_its_words(repo):
    """Place, task, type and depth, with a row named as the job is."""
    code, rows = run(repo, types="engine python", depth="deep", options="preset=tsan")
    assert code == 0
    assert calls(repo) == ["python deep all", "engine deep tsan"]
    assert [(r["name"], r["said"], r["code"]) for r in rows] == [
        ("macos-arm64_test_python preset=tsan", "passed", 0),
        ("macos-arm64_test_engine preset=tsan", "passed", 0),
    ]
    assert all(r["seconds"] > 0 for r in rows)


def test_a_machine_runs_its_stages_in_order(repo):
    """Its module first, then the stage's commands, each with its options."""
    code, rows = run(repo, task="verify", types="proof", depth="deep")
    assert code == 0
    assert calls(repo) == [
        "module fast",
        "engine deep release",
        "python deep all",
        "docs deep",
    ]
    assert [r["name"] for r in rows] == [
        "macos-arm64_build_module",
        "macos-arm64_test_engine preset=release",
        "macos-arm64_test_python",
        "macos-arm64_build_docs",
    ]


def test_a_failed_piece_does_not_stop_its_stage_and_stops_the_next(repo):
    """One run names everything broken (§3.5)."""
    (repo / "engine-fails").touch()
    code, rows = run(repo, task="verify", types="proof")
    assert code == 7
    assert calls(repo) == ["module fast", "engine fast release", "python fast 3.12"]
    said = {r["name"]: (r["said"], r["code"]) for r in rows}
    assert said["macos-arm64_test_engine preset=release"] == ("failed (exit 7)", 7)
    assert said["macos-arm64_test_python"] == ("passed", 0)
    assert said["macos-arm64_build_docs"] == (
        "not run: test engine preset=release failed",
        0,
    )


def test_a_failed_build_stops_at_once(repo):
    """Nothing can be tested without it (§3.5)."""
    (repo / "module-fails").touch()
    code, rows = run(repo, task="verify", types="proof")
    assert code == 9
    assert calls(repo) == ["module fast"]
    assert [r["said"] for r in rows[1:]] == ["not run: build module failed"] * 3


@pytest.mark.parametrize(
    "words",
    [
        {"types": "python; echo x"},
        {"types": "$(touch x)"},
        {"task": "fmt"},
        {"task": "rm"},
        {"depth": "--help"},
        {"options": "justfile=x"},
        {"options": "--justfile x"},
        {"place": "mars-x64", "task": "verify", "types": "proof"},
        {"task": "verify", "types": "slow"},
        {"types": ""},
    ],
)
def test_words_that_are_no_command_run_nothing(repo, words):
    """An input is data: it is read as words, never as a shell's text."""
    code, rows = run(repo, **words)
    assert code == 2
    assert calls(repo) == []
    assert not (repo / "x").exists()
    assert [r["code"] for r in rows] == [2]


@pytest.mark.parametrize(
    ("place", "depth", "options", "python"),
    [
        ("macos-arm64", "deep", "", "all"),
        ("macos-arm64", "sweep", "", "all"),
        ("macos-arm64", "fast", "", "3.12"),
        ("macos-arm64", "deep", "python=3.14", "3.14"),
        ("linux-x64", "deep", "", "3.12"),
    ],
)
def test_every_python_is_tested_on_macos_alone(repo, place, depth, options, python):
    """At deep and sweep, unless a version was asked for."""
    run(repo, place=place, types="python", depth=depth, options=options)
    assert calls(repo)[0] == f"python {depth} {python}"


@pytest.mark.parametrize(
    ("place", "ran"), [("linux-x64", "deep"), ("macos-arm64", "sweep")]
)
def test_the_sweep_is_macos_alone(repo, place, ran):
    """It ends with the audit, up to an hour on every core, which has run on no
    other system; elsewhere a sweep is deep, as the Linux job was."""
    run(repo, place=place, types="engine", depth="sweep")
    assert calls(repo) == [f"engine {ran} dev"]


@pytest.mark.parametrize(
    ("words", "name"),
    [
        ({"types": "engine python"}, "macos-arm64-test-engine+python"),
        ({"task": "verify", "types": "proof"}, "macos-arm64-verify-proof"),
    ],
)
def test_a_table_is_named_by_its_words(repo, words, name):
    """So that the Mac knows which one is missing."""
    run(repo, **words)
    assert [p.stem for p in (repo / "out").iterdir()] == [name]


def test_the_rows_so_far_are_kept_when_a_run_is_cut_short(repo, monkeypatch):
    """A timeout or a cancellation ends the process where it is."""
    real = _runner._run

    def cut(one, *args):
        if one.words == ("build", "docs"):
            raise KeyboardInterrupt
        return real(one, *args)

    monkeypatch.setattr(_runner, "_run", cut)
    with pytest.raises(KeyboardInterrupt):
        run(repo, task="verify", types="proof")
    (rows,) = (repo / "out").glob("*.json")
    assert [r["name"] for r in json.loads(rows.read_text())] == [
        "macos-arm64_build_module",
        "macos-arm64_test_engine preset=release",
        "macos-arm64_test_python",
    ]


def test_a_piece_does_not_see_what_the_run_was_given(repo):
    """A test that runs commands of its own must not write this run's rows."""
    run(repo, types="engine")
    assert (repo / "seen.log").read_text() == "rows= place=\n"


def test_a_places_environment_is_written_for_the_steps_after(repo):
    """The names its builds need, once for each place (§3.6)."""
    out = repo / "github.env"
    out.write_text("before=1\n")
    assert _runner.cli(["env", "macos-arm64"], {"GITHUB_ENV": str(out)}) == 0
    assert out.read_text() == "before=1\nCC=cl\n"


def test_a_place_that_is_not_there_has_no_environment(repo):
    """Refused, and nothing written."""
    out = repo / "github.env"
    assert _runner.cli(["env", "mars-x64"], {"GITHUB_ENV": str(out)}) == 2
    assert not out.exists()


@pytest.mark.parametrize(
    ("status", "said", "code"),
    [("success", "passed", 0), ("failure", "failed", 1), ("cancelled", "failed", 1)],
)
def test_a_job_that_is_no_command_has_a_row_too(tmp_path, status, said, code):
    """The wheels' job runs the package by itself, and the Mac reads its table."""
    table = tmp_path / "table"
    rows = table / "linux-x64-build-package.json"
    given = {"SQ_PLACE": "linux-x64", "SQ_STATUS": status}
    assert _runner.cli(["row", str(table)], given) == 0
    assert json.loads(rows.read_text()) == [
        {
            "name": "linux-x64_build_package",
            "said": said,
            "code": code,
            "seconds": None,
        }
    ]


@pytest.mark.parametrize(
    ("places", "machines", "wheels"),
    [
        (
            "everywhere",
            [
                *("macos-arm64 proof", "macos-arm64 slow"),
                *("linux-x64 proof", "linux-arm64 proof"),
            ],
            ["macos-arm64", "linux-x64", "linux-arm64"],
        ),
        ("windows-x64", ["windows-x64 proof"], ["windows-x64"]),
        (
            "linux-x64 windows-arm64",
            ["linux-x64 proof", "windows-arm64 proof"],
            ["linux-x64", "windows-arm64"],
        ),
    ],
)
def test_the_machines_of_the_places_named(tmp_path, places, machines, wheels):
    """What an assembly's matrix is made of: GitHub reads no Python. A place
    named is run, staged or not; everywhere leaves the staged out."""
    out = tmp_path / "out"
    assert _runner.cli(["matrix", places], {"GITHUB_OUTPUT": str(out)}) == 0
    said = dict(line.split("=", 1) for line in out.read_text().splitlines())
    found = [f"{m['place']} {m['machine']}" for m in json.loads(said["machines"])]
    assert found == machines
    assert json.loads(said["wheels"]) == wheels


@pytest.mark.parametrize("places", ["", "mars-x64", "linux-x64 mars-x64", "linux"])
def test_a_matrix_of_no_place_is_refused(tmp_path, places):
    """An assembly of nothing would pass."""
    out = tmp_path / "out"
    assert _runner.cli(["matrix", places], {"GITHUB_OUTPUT": str(out)}) == 2
    assert not out.exists()
