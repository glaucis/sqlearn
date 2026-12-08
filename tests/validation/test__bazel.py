"""One Bazel run a command (``validation._bazel``): the selections, the guards.

Most cases run a stand-in ``bazel`` (``SQ_BAZEL``), which records its
arguments, answers a query from a file and writes the build events it is
given. The cases marked ``real`` run this checkout's Bazel, on an output base
of their own in the test's folder: a Bazel test cannot ask the server that
runs it, which holds its lock until the test ends.
"""

import json
import os
import pwd
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from validation import _bazel, _bazel_runs, _command, _tools

HOME = Path(__file__).resolve().parents[2]

CONFIGURATION = {
    "id": "92f43b9cf71b45997fd476b7cfe4e5a2386e0a3b5fd7ec9312a60c234181fd9e"
}

STAND_IN = """#!{python}
import json, os, pathlib, sys
here = pathlib.Path(__file__).parent
args = sys.argv[1:]
with open(here / "calls.jsonl", "a") as log:
    seen = {{"argv": args, "DEVELOPER_DIR": os.environ.get("DEVELOPER_DIR")}}
    log.write(json.dumps(seen) + "\\n")
if args[0] == "query":
    # The answer: one target a line, its label, its tags and its kind.
    for line in (here / "answer").read_text().splitlines():
        label, tags, kind = (line.split(" ") + ["", ""])[:3]
        if "--output=streamed_jsonproto" in args:
            attribute = [{{"name": "tags", "stringListValue": tags.split(",")}}]
            kind = kind or "py_test"
            rule = {{"name": label, "ruleClass": kind, "attribute": attribute}}
            print(json.dumps({{"type": "RULE", "rule": rule}}))
        else:
            print(label)
    sys.exit(0)
# The analysis a dry run proves first (--nobuild) answers code-nobuild, 0
# when there is none, and writes no events.
if "--nobuild" in args:
    code = here / "code-nobuild"
    sys.exit(int(code.read_text()) if code.exists() else 0)
# A run afresh writes events-deep when there is one, else events.
given = here / "events"
if "--nocache_test_results" in args and (here / "events-deep").exists():
    given = here / "events-deep"
for arg in args:
    if arg.startswith("--build_event_json_file=") and given.exists():
        pathlib.Path(arg.split("=", 1)[1]).write_text(given.read_text())
    if arg.startswith("--target_pattern_file="):
        (here / "patterns").write_text(pathlib.Path(arg.split("=", 1)[1]).read_text())
code = here / "code"
sys.exit(int(code.read_text()) if code.exists() else 0)
"""


@pytest.fixture
def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in Bazel in its own folder, named by ``SQ_BAZEL``."""
    folder = tmp_path / "bazel"
    folder.mkdir()
    program = folder / "bazel"
    program.write_text(STAND_IN.format(python=sys.executable))
    program.chmod(0o755)
    (folder / "answer").write_text("//b:two check_lint\n//a:one check,check_format\n")
    monkeypatch.setenv("SQ_BAZEL", str(program))
    return folder


def calls(folder: Path) -> list[list[str]]:
    """Return each call the stand-in took, its arguments."""
    log = folder / "calls.jsonl"
    lines = log.read_text().splitlines() if log.exists() else []
    return [json.loads(line)["argv"] for line in lines]


def asked(folder: Path) -> list[list[str]]:
    """Return the stand-in's calls but the analyses a dry run proves first
    (``--nobuild``)."""
    return [run for run in calls(folder) if "--nobuild" not in run]


def result(
    label: str, status: str = "PASSED", *, cached: bool = False
) -> dict[str, Any]:
    """Return one test attempt's event and its summary, as Bazel 9.3.3 writes them."""
    attempt = {"label": label, "run": 1, "shard": 1, "attempt": 1}
    outcome: dict[str, object] = {"status": status, "executionInfo": {}}
    if cached:
        outcome["cachedLocally"] = True
    return {
        "id": {"testResult": attempt | {"configuration": CONFIGURATION}},
        "testResult": outcome,
    }


def summary(label: str, status: str) -> dict[str, Any]:
    """Return a test target's summary event."""
    return {
        "id": {"testSummary": {"label": label, "configuration": CONFIGURATION}},
        "testSummary": {"overallStatus": status, "totalRunCount": 1},
    }


def skipped(label: str) -> list[dict[str, Any]]:
    """Return the two events of a test skipped as incompatible."""
    key = {"label": label, "configuration": CONFIGURATION}
    return [
        {
            "id": {"targetConfigured": {"label": label}},
            "configured": {"targetKind": "py_test rule", "testSize": "MEDIUM"},
        },
        {"id": {"targetCompleted": key}, "aborted": {"reason": "SKIPPED"}},
    ]


def command_line(*options: str) -> dict[str, Any]:
    """Return the canonical command line's event, with `options` given."""
    given = [{"optionName": name, "optionValue": "1"} for name in options]
    return {
        "id": {"structuredCommandLine": {"commandLineLabel": "canonical"}},
        "structuredCommandLine": {
            "commandLineLabel": "canonical",
            "sections": [{"optionList": {"option": given}}],
        },
    }


def write(path: Path, events: list[dict[str, Any]]) -> Path:
    """Write `events` as a build-event file, one a line."""
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    return path


ONE = _bazel.Selection(tag="check_format")
TWO = _bazel.Selection(tag="check_lint")


def test_every_bazel_recipe_has_a_selection_and_every_selection_its_recipe():
    """A type runs by Bazel when its recipe says so, and only then."""
    marked = set()
    for recipe in _command.dump(HOME)["recipes"].values():
        found = re.fullmatch(r"_([a-z]+)-([\w-]+)", recipe["name"])
        facts = [
            fact
            for attribute in recipe["attributes"]
            if isinstance(attribute, dict)
            for fact in attribute.get("metadata", ())
        ]
        if found and "bazel" in facts:
            marked.add((found[1], found[2]))
    assert marked == set(_bazel.SELECTIONS)


def test_the_engines_patterns_are_the_full_tiers():
    """``test engine`` builds what full.sh's flavour rows build, no more."""
    done = subprocess.run(
        ["bash", str(HOME / "engine/bazel/full.sh"), "--patterns", "cxx"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert " ".join(_bazel.CXX) == done.stdout.strip()


def test_one_query_names_the_labels_of_every_selection(stand_in):
    """The chosen expressions joined by ``+``, asked once, the labels sorted."""
    assert _bazel.labels(HOME, [ONE, TWO]) == ["//a:one", "//b:two"]
    (call,) = calls(stand_in)
    assert call[0] == "query"
    assert "--output=label" in call
    assert call[-1] == f"({ONE.query}) + ({TWO.query})"


def test_one_query_sorts_every_types_tests(stand_in):
    """A command asks Bazel once, and sorts each label into its types by the
    selections' own test of it."""
    found = _bazel.found(HOME, {"format": [ONE], "lint": [TWO]})
    assert found == {"format": ["//a:one"], "lint": ["//b:two"]}
    (call,) = calls(stand_in)
    assert call[0] == "query"
    assert "--output=streamed_jsonproto" in call
    assert call[-1] == f"({ONE.query}) + ({TWO.query})"


def test_a_type_of_no_test_is_found_empty(stand_in):
    """Its caller fails it with no_tests' Fix: line; the others are kept."""
    (stand_in / "answer").write_text("//b:two check_lint\n")
    found = _bazel.found(HOME, {"format": [ONE], "lint": [TWO]})
    assert found == {"format": [], "lint": ["//b:two"]}
    said = str(_bazel.no_tests("check format"))
    assert "check format" in said
    assert "Fix:" in said


@pytest.mark.parametrize(
    ("selection", "label", "tags", "holds"),
    [
        (
            _bazel.Selection(tag="check_format"),
            "//a:b",
            ["check", "check_format"],
            True,
        ),
        (_bazel.Selection(tag="check_format"), "//a:b", ["check_formats"], False),
        (
            _bazel.Selection(tag="check_links"),
            "//a:b_py313",
            ["check_links", "full"],
            False,
        ),
        (_bazel.SELECTIONS["test", "engine"], "//engine/src/core:core_test", [], True),
        (
            _bazel.SELECTIONS["test", "engine"],
            "//engine/src/core:format",
            ["check"],
            False,
        ),
        (_bazel.SELECTIONS["test", "engine"], "//engine/extension:x", [], False),
        (_bazel.SELECTIONS["test", "engine"], "//engines:x", [], False),
        (_bazel.SELECTIONS["test", "python"], "//tests:t", [], True),
        (_bazel.SELECTIONS["test", "python"], "//tests/docs:t_py313", ["full"], False),
        (_bazel.python("3.13")[0], "//tests/docs:t_py313", ["full"], True),
        (_bazel.python("3.13")[0], "//tests/docs:t_slow_py313", ["full"], False),
        (_bazel.Selection(patterns=("//...",)), "//a/b:c", [], True),
        (_bazel.Selection(patterns=("//...", "-//a/...")), "//a/b:c", [], False),
        (_bazel.SELECTIONS["build", "engine"], "//engine/src/core:core_test", [], True),
        (_bazel.SELECTIONS["build", "docs"], "//:docs_test", ["check_docs"], True),
        (
            _bazel.SELECTIONS["validate", "gram"],
            "//validation:validate_gram_test",
            ["check", "check_validate"],
            True,
        ),
        (
            _bazel.SELECTIONS["validate", "gram"],
            "//validation:validate_linalg_test",
            ["check", "check_validate"],
            False,
        ),
    ],
)
def test_a_selection_holds_what_its_query_names(selection, label, tags, holds):
    """By tag, by package (``-p`` leaving ``p`` out), by name for the twins."""
    assert selection.holds(label, tags) == holds


def test_a_selection_of_no_test_fails_naming_its_type(stand_in):
    """A type whose query finds nothing is no pass (Bazel's exit 4 is none)."""
    (stand_in / "answer").write_text("")
    with pytest.raises(_bazel.NoTests) as refused:
        _bazel.labels(HOME, [_bazel.SELECTIONS["check", "format"]])
    said = str(refused.value)
    assert "check format" in said
    assert "Fix:" in said


@pytest.mark.parametrize(
    ("depth", "dry", "nocache", "up_to_date"),
    [
        ("fast", False, False, False),
        ("deep", False, True, False),
        ("fast", True, False, True),
    ],
)
def test_the_run_has_its_options(stand_in, tmp_path, depth, dry, nocache, up_to_date):
    """One ``bazel test`` over the labels found, asking no query again, in the
    flavour, going on past a failure."""
    events = tmp_path / "events.json"
    _bazel.test(
        HOME,
        ["//a:one", "//b:two"],
        build_only=False,
        flavor="tsan",
        depth=depth,
        dry=dry,
        events=events,
    )
    *analysed, run = calls(stand_in)
    assert run[0] == "test"
    if dry:
        # Proved first: the same labels, in the flavour, analysed alone.
        (first,) = analysed
        assert first[:2] == ["build", "--config=tsan"]
        assert "--nobuild" in first
        assert "--keep_going" in first
        assert any(a.startswith("--target_pattern_file=") for a in first)
    else:
        assert analysed == []
    assert "--config=tsan" in run
    assert "--keep_going" in run
    assert "--skip_incompatible_explicit_targets" in run
    assert "--test_output=errors" in run
    assert f"--build_event_json_file={events}" in run
    assert any(a.startswith("--target_pattern_file=") for a in run)
    assert (stand_in / "patterns").read_text().split() == ["//a:one", "//b:two"]
    assert ("--nocache_test_results" in run) == nocache
    assert ("--check_tests_up_to_date" in run) == up_to_date


@pytest.mark.parametrize("python", ["", ",", " ", "3.11", "3.12,3.11", "x; touch y"])
def test_no_python_or_an_unknown_one_is_refused(stand_in, python, monkeypatch):
    """A run of no test is not a pass, and nothing runs before the refusal."""
    monkeypatch.setenv("SQ_PYTHON", python)
    with pytest.raises(ValueError, match=r"Fix: just python=3\.13"):
        _bazel.selections("test", "python", os.environ)
    monkeypatch.chdir(HOME)
    assert _bazel.cli(["test", "python", "deep"]) == 2
    assert calls(stand_in) == []


def test_another_python_runs_its_twins(stand_in, monkeypatch):
    """python=3.12,3.14: 3.12's targets and 3.14's twins, the slow tier out."""
    monkeypatch.setenv("SQ_PYTHON", "3.12,3.14")
    found = _bazel.selections("test", "python", os.environ)
    assert found[0] == _bazel.SELECTIONS["test", "python"]
    assert found[1].name == "(?<!_slow)_py314$"
    assert len(found) == 2


def test_a_flavour_of_the_locked_llvm_alone_names_llvm_first_on_macos():
    """As full.sh's rows do (flags.bzl's SQ_NEEDS_LLVM)."""
    assert _bazel.configs(HOME, "lsan", "macos") == ["--config=llvm", "--config=lsan"]
    assert _bazel.configs(HOME, "lsan", "linux") == ["--config=lsan"]
    assert _bazel.configs(HOME, "tsan", "macos") == ["--config=tsan"]


@pytest.mark.parametrize(
    ("depth", "dry", "up_to_date"),
    [("fast", False, False), ("deep", False, False), ("fast", True, True)],
)
def test_a_build_type_builds_and_runs_nothing(
    stand_in, tmp_path, depth, dry, up_to_date
):
    """``build engine``: one ``bazel build`` of its labels in the flavour; deep
    reruns no test, since none runs; a dry run asks what is out of date."""
    _bazel.test(
        HOME,
        ["//a:one"],
        build_only=True,
        flavor="dev",
        depth=depth,
        dry=dry,
        events=tmp_path / "events.json",
    )
    (run,) = asked(stand_in)
    assert run[0] == "build"
    assert "--config=dev" in run
    assert "--nocache_test_results" not in run
    assert ("--check_up_to_date" in run) == up_to_date
    assert "--check_tests_up_to_date" not in run


def completed(label: str, *, success: bool) -> dict[str, Any]:
    """Return a target's completion event, as Bazel 9.3.3 writes it."""
    key = {"label": label, "configuration": CONFIGURATION}
    done = {"success": True, "outputGroup": []} if success else {"outputGroup": []}
    return {"id": {"targetCompleted": key}, "completed": done}


def test_the_rows_of_a_build_count_what_was_built(tmp_path):
    """Built, not built (a failed build), or skipped as incompatible."""
    events = write(
        tmp_path / "events.json",
        [
            command_line("keep_going"),
            completed("//a:built", success=True),
            completed("//a:broken", success=False),
            *skipped("//a:incompatible"),
        ],
    )
    kinds = {"engine": ["//a:built", "//a:broken", "//a:unbuilt", "//a:incompatible"]}
    (row,) = _bazel.rows(events, kinds, built=True)
    assert row == _bazel.Row(
        "engine", passed=1, failed=2, cached=0, skipped=1, would_run=0, built=True
    )
    assert row.code == 1
    assert row.said == "failed: 2 of 4 targets, 1 skipped (incompatible)"
    (good,) = _bazel.rows(events, {"engine": ["//a:built"]}, built=True)
    assert good.said == "passed: 1 built"
    assert good.code == 0


def test_a_dry_build_counts_what_would_be_built(tmp_path):
    """``--check_up_to_date``: a target up to date completes; one out of date
    does not, which is its answer, not a failure."""
    events = write(
        tmp_path / "events.json",
        [
            command_line("check_up_to_date"),
            completed("//a:fresh", success=True),
            completed("//a:stale", success=False),
        ],
    )
    (row,) = _bazel.rows(events, {"engine": ["//a:fresh", "//a:stale"]}, built=True)
    assert row == _bazel.Row(
        "engine",
        passed=0,
        failed=0,
        cached=1,
        skipped=0,
        would_run=1,
        built=True,
        dry=True,
    )
    assert row.code == 0
    assert row.said == "would run: 1 of 2 targets"
    (fresh,) = _bazel.rows(events, {"engine": ["//a:fresh"]}, built=True)
    assert fresh.said == "would be skipped: 1 up to date"


@pytest.mark.parametrize("flavor", ["x; touch y", "a b", "../x", "nothing"])
def test_a_flavor_that_is_none_of_bazelrcs_is_refused(stand_in, monkeypatch, flavor):
    """It reaches Bazel's ``--config=``: a type run alone refuses it before
    Bazel starts, as the command does."""
    monkeypatch.setenv("SQ_FLAVOR", flavor)
    monkeypatch.chdir(HOME)
    assert _bazel.cli(["build", "engine", "fast"]) == 2
    assert calls(stand_in) == []
    said = _bazel.unknown_flavor(HOME, flavor)
    assert said is not None
    assert "Fix: just flavor=dev" in said
    assert _bazel.unknown_flavor(HOME, "tsan") is None


def test_an_empty_flavor_is_refused_where_a_type_reads_it(stand_in, monkeypatch):
    """``just flavor= build local engine``: refused, as the command refuses
    it, never taken for ``dev``."""
    monkeypatch.setenv("SQ_FLAVOR", "")
    monkeypatch.chdir(HOME)
    assert _bazel.cli(["build", "engine", "fast"]) == 2
    assert calls(stand_in) == []


@pytest.mark.parametrize("flavor", ["", "tsan"])
def test_a_type_that_reads_no_flavor_runs_in_dev(stand_in, monkeypatch, flavor):
    """``validate`` and ``build docs`` read no ``flavor=``: run alone, they
    take ``dev`` whatever it says, as the command does."""
    monkeypatch.setenv("SQ_FLAVOR", flavor)
    monkeypatch.chdir(HOME)
    (stand_in / "answer").write_text("//validation:validate_gram_test check\n")
    _bazel.cli(["validate", "gram", "fast"])
    (run,) = [c for c in calls(stand_in) if c[0] == "test"]
    assert "--config=dev" in run
    assert not any(a.startswith("--config=") and a != "--config=dev" for a in run)


@pytest.mark.parametrize(("code", "back"), [(0, 0), (3, 3), (1, 1), (4, 1)])
def test_no_test_target_is_a_failure(stand_in, tmp_path, code, back):
    """Bazel's exit 4, "no test targets", comes back 1; the others as they are."""
    (stand_in / "code").write_text(str(code))
    events = tmp_path / "events.json"
    found = _bazel.test(
        HOME,
        ["//a:one"],
        build_only=False,
        flavor="dev",
        depth="fast",
        dry=False,
        events=events,
    )
    assert found == back


def test_a_run_of_no_label_fails():
    """Nothing to run is no pass, and Bazel is not started."""
    with pytest.raises(_bazel.NoTests):
        _bazel.test(
            HOME,
            [],
            build_only=False,
            flavor="dev",
            depth="fast",
            dry=False,
            events=HOME / "unused.json",
        )


def test_a_dry_run_runs_nothing_and_counts_what_would_run(stand_in, tmp_path):
    """``--check_tests_up_to_date`` answers 1 when a test is out of date (Bazel
    9.3.3's BUILD_FAILURE): its answer, not a failure, once the analysis
    passed."""
    (stand_in / "code").write_text("1")
    write(
        stand_in / "events",
        [
            command_line("check_tests_up_to_date"),
            result("//a:one", cached=True),
            summary("//a:one", "PASSED"),
            {"id": {"testResult": {"label": "//b:two"}}, "testResult": {}},
        ],
    )
    events = tmp_path / "events.json"
    found = _bazel.test(
        HOME,
        ["//a:one", "//b:two"],
        build_only=False,
        flavor="dev",
        depth="fast",
        dry=True,
        events=events,
    )
    assert found == 0
    (row,) = _bazel.rows(events, {"format": ["//a:one", "//b:two", "//c:three"]})
    assert row == _bazel.Row(
        "format", passed=0, failed=0, cached=1, skipped=0, would_run=2, dry=True
    )
    assert row.code == 0


def test_the_rows_count_each_types_tests(tmp_path):
    """Passed afresh, from the cache, failed, not run, or skipped as incompatible."""
    events = write(
        tmp_path / "events.json",
        [
            command_line("keep_going"),
            result("//a:ran"),
            summary("//a:ran", "PASSED"),
            result("//a:cached", cached=True),
            summary("//a:cached", "PASSED"),
            result("//b:failed", "FAILED"),
            summary("//b:failed", "FAILED"),
            *skipped("//b:incompatible"),
        ],
    )
    kinds = {
        "format": ["//a:ran", "//a:cached"],
        "lint": ["//b:failed", "//b:unbuilt", "//b:incompatible"],
    }
    assert _bazel.rows(events, kinds) == [
        _bazel.Row("format", passed=1, failed=0, cached=1, skipped=0, would_run=0),
        _bazel.Row("lint", passed=0, failed=2, cached=0, skipped=1, would_run=0),
    ]


def test_a_type_whose_every_test_was_skipped_ran_none():
    """No test ran here: that is no pass."""
    row = _bazel.Row("includes", passed=0, failed=0, cached=0, skipped=3, would_run=0)
    assert row.code != 0
    assert "skipped" in row.said


def test_bazel_is_handed_the_proved_xcode():
    """A bare xcode-select to another Xcode changes nothing ``just`` builds."""
    if sys.platform != "darwin":
        assert _tools.developer_dir() is None
        return
    found = _tools.developer_dir()
    assert found
    assert _bazel.environment()["DEVELOPER_DIR"] == found


def test_the_stand_in_is_handed_the_proved_xcode(stand_in, tmp_path):
    """The environment above is the one each Bazel command runs in."""
    events = tmp_path / "events.json"
    _bazel.found(HOME, {"format": [ONE]})
    _bazel.test(
        HOME,
        ["//a:one"],
        build_only=False,
        flavor="dev",
        depth="fast",
        dry=False,
        events=events,
    )
    for line in (stand_in / "calls.jsonl").read_text().splitlines():
        assert json.loads(line)["DEVELOPER_DIR"] == _tools.developer_dir() or (
            sys.platform != "darwin"
        )


def full_rows(place: str) -> list[str]:
    """Return ``full.sh --rows --place <place>``."""
    script = HOME / "engine" / "bazel" / "full.sh"
    done = subprocess.run(
        ["bash", str(script), "--rows", "--place", place],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.split()


def test_the_full_tiers_types_are_rows_full_sh_runs():
    """Each type of the full tier is rows of full.sh's place, none other
    (ruling 7 of part 7a)."""
    assert {place for _, place in _bazel.ROWS} == {"macos", "linux"}
    for (kind, place), rows in _bazel.ROWS.items():
        assert rows, f"{kind} on {place}"
        assert set(rows) <= set(full_rows(place)), f"{kind} on {place}"


def test_the_full_tiers_types_have_their_rows():
    """As ruling 7 names them; Linux sanitizes by tsan and lsan alone."""
    assert _bazel.ROWS == {
        ("sanitize", "macos"): ("llvm-dev", "tsan", "lsan", "tysan", "sanitized-sql"),
        ("sanitize", "linux"): ("tsan", "lsan"),
        ("leaks", "macos"): ("release",),
        ("fuzz", "macos"): ("fuzzing",),
        ("mutate", "macos"): ("mutate",),
        ("coverage", "macos"): ("coverage", "python-coverage"),
    }


@pytest.mark.parametrize(("depth", "fresh"), [("fast", False), ("deep", True)])
def test_a_type_of_rows_runs_full_sh_on_them(stand_in, tmp_path, depth, fresh):
    """``test sanitize`` on Linux: full.sh's tsan and lsan rows, one Bazel
    run each; fast takes Bazel's cached results (``--cached``), deep reruns
    every test; each row's events into the folder."""
    code = _bazel.rows_test(
        HOME, ("tsan", "lsan"), place="linux", depth=depth, events=tmp_path
    )
    assert code == 0
    ran = [c for c in calls(stand_in) if c[0] == "test"]
    assert [c[1] for c in ran] == ["--config=tsan", "--config=lsan"]
    for run, row in zip(ran, ("tsan", "lsan"), strict=True):
        assert ("--nocache_test_results" in run) == fresh
        assert f"--build_event_json_file={tmp_path}/{row}.json" in run
    assert [c for c in calls(stand_in) if c[0] != "test"] == []


def test_leaks_runs_the_leaks_tests_alone_in_the_release_rows_flavour(stand_in):
    """``test leaks``: the ``leaks_*`` tests a query finds, of the release
    row, in its flavour, afresh at deep; nothing else of the row. The
    stand-in writes no events: no test is seen to pass, so it fails."""
    (stand_in / "answer").write_text(
        "//engine/src/core:leaks_core full\n"
        "//engine/src/raw:leaks_raw full\n"
        "//engine/bazel/tests:crash_out_of_leaks_test\n"
    )
    assert _bazel.full_type(HOME, "leaks", place="macos", depth="deep") == 1
    query, run = calls(stand_in)
    assert query[0] == "query"
    assert run[0] == "test"
    assert _bazel.configs(HOME, "release", "macos") == ["--config=release"]
    assert "--config=release" in run
    assert "--nocache_test_results" in run
    assert (stand_in / "patterns").read_text().split() == [
        "//engine/src/core:leaks_core",
        "//engine/src/raw:leaks_raw",
    ]


def test_another_seconds_runs_each_merge_of_the_corpus(stand_in):
    """``just seconds=30 test local fuzz``: ``bazel run`` of each merge the
    query finds, for 30 seconds, writing the corpus; the program a merge
    runs (``merge_linalg_program``) is no merge."""
    (stand_in / "answer").write_text(
        "//engine/fuzz:merge_linalg manual sh_binary\n"
        "//engine/fuzz:merge_linalg_program manual _in_fuzzing\n"
        "//engine/fuzz:merge_moments manual sh_binary\n"
    )
    found = _bazel.full_type(HOME, "fuzz", place="macos", depth="fast", seconds="30")
    assert found == 0
    query, *runs = calls(stand_in)
    assert query[0] == "query"
    assert runs == [
        ["run", "//engine/fuzz:merge_linalg", "--", "30"],
        ["run", "//engine/fuzz:merge_moments", "--", "30"],
    ]


def test_sixty_seconds_is_the_fuzzing_row(stand_in):
    """The default: the full tier's fuzzing row, cached at fast. The stand-in
    writes no events: no test is seen to pass, so it fails."""
    assert _bazel.full_type(HOME, "fuzz", place="macos", depth="fast") == 1
    (run,) = calls(stand_in)
    assert run[:3] == ["test", "--config=llvm", "--config=fuzzing"]
    assert "--nocache_test_results" not in run


def configured(label: str, *tags: str) -> dict[str, Any]:
    """Return the event of a test target configured, with its tags."""
    return {
        "id": {"targetConfigured": {"label": label}},
        "configured": {"targetKind": "py_test rule", "testSize": "SMALL", "tag": tags},
    }


def filters(value: str) -> dict[str, Any]:
    """Return the canonical command line's event with ``--test_tag_filters``."""
    line = command_line()
    option = {"optionName": "test_tag_filters", "optionValue": value}
    line["structuredCommandLine"]["sections"][0]["optionList"]["option"] = [option]
    return line


def test_a_runs_tests_are_read_from_its_events_whatever_ran(tmp_path):
    """Each test configured that the tag filters let through, an
    incompatible one among them: a dry run's out-of-date tests have no
    result of their own."""
    events = write(
        tmp_path / "events.json",
        [
            filters("-full"),
            configured("//a:one"),
            configured("//a:twin", "full"),
            *skipped("//a:other"),
            {"id": {"targetConfigured": {"label": "//a:lib"}}, "configured": {}},
        ],
    )
    assert _bazel_runs.selected(events) == ["//a:one", "//a:other"]


def test_a_dry_run_counts_a_test_of_no_cache_as_one_that_would_run(tmp_path):
    """Bazel's ``--check_tests_up_to_date`` calls an ``external`` test up to
    date, but it takes no cached result: it runs each time, so it is said to."""
    events = write(
        tmp_path / "events.json",
        [
            command_line("check_tests_up_to_date"),
            configured("//a:outside", "external"),
            configured("//a:kept"),
            result("//a:outside", cached=True),
            result("//a:kept", cached=True),
        ],
    )
    assert _bazel.would_run(events) == ["//a:outside"]
    (outside, kept) = _bazel.rows(events, {"o": ["//a:outside"], "k": ["//a:kept"]})
    assert outside.said == "would run: 1 of 1 tests"
    assert kept.said == "would be skipped: 1 up to date"


def test_a_missed_rerun_is_a_test_cached_fast_and_failing_afresh(tmp_path):
    """Read from the two runs' events: ``cachedLocally`` in the first, a
    failure in the second; a failure seen by both, or a test fresh in the
    first, is none."""
    fast = write(
        tmp_path / "fast.json",
        [
            result("//a:hole", cached=True),
            result("//a:both", "FAILED"),
            result("//a:fresh"),
            result("//a:kept", cached=True),
        ],
    )
    deep = write(
        tmp_path / "deep.json",
        [
            filters(""),
            configured("//a:built"),
            result("//a:hole", "FAILED"),
            result("//a:both", "FAILED"),
            result("//a:fresh", "FAILED"),
            result("//a:kept"),
        ],
    )
    assert _bazel.missed(fast, deep) == ["//a:hole"]
    built = write(tmp_path / "built.json", [result("//a:built", cached=True)])
    assert _bazel.missed(built, deep) == ["//a:built"]


def test_the_by_change_tier_is_every_test_less_the_full_tiers(stand_in, tmp_path):
    """``verify``'s one run: ``//...`` with ``--test_tag_filters=-full``, in
    dev, cached at fast, afresh at deep."""
    for depth in ("fast", "deep"):
        _bazel.tier(HOME, depth=depth, dry=False, events=tmp_path / "e.json")
    fast, deep = calls(stand_in)
    for run in (fast, deep):
        assert run[:2] == ["test", "--config=dev"]
        assert "--test_tag_filters=-full" in run
    assert "--nocache_test_results" not in fast
    assert "--nocache_test_results" in deep
    assert (stand_in / "patterns").read_text().split() == ["//..."]


def test_a_dry_row_asks_bazel_and_builds_nothing(stand_in, tmp_path):
    """``full.sh --check``: each row's tests asked, cached, none run."""
    write(
        stand_in / "events",
        [command_line("check_tests_up_to_date"), filters(""), configured("//a:one")],
    )
    code = _bazel.rows_test(
        HOME, ("tsan",), place="linux", depth="fast", dry=True, events=tmp_path
    )
    assert code == 0
    (run,) = asked(stand_in)
    assert "--check_tests_up_to_date" in run
    assert "--nocache_test_results" not in run


def test_a_dry_type_of_rows_says_what_would_run(stand_in, capsys):
    """At fast, Bazel is asked (``--check``); the row counts what would run."""
    write(
        stand_in / "events",
        [
            command_line("check_tests_up_to_date"),
            filters("-check"),
            configured("//a:one"),
        ],
    )
    code = _bazel.full_type(HOME, "sanitize", place="linux", depth="fast", dry=True)
    assert code == 0
    assert all("--check_tests_up_to_date" in run for run in asked(stand_in))
    assert "would run: 1 of 1 tests" in capsys.readouterr().out


@pytest.mark.parametrize("depth", ["deep", "sweep"])
def test_a_dry_deep_type_of_rows_asks_nothing(stand_in, capsys, depth):
    """deep reruns every test: nothing to ask."""
    code = _bazel.full_type(HOME, "sanitize", place="linux", depth=depth, dry=True)
    assert code == 0
    assert calls(stand_in) == []
    out = capsys.readouterr().out
    assert "tsan" in out
    assert "would run" in out


def test_a_sweep_of_rows_names_a_missed_rerun(stand_in, capsys):
    """fast (``--cached``), then deep; a test cached in the first that fails
    in the second is named, and the sweep fails."""
    write(stand_in / "events", [result("//a:one", cached=True)])
    write(stand_in / "events-deep", [result("//a:one", "FAILED")])
    (stand_in / "code").write_text("0")
    code = _bazel.full_type(HOME, "sanitize", place="linux", depth="sweep")
    assert code == 1
    runs = calls(stand_in)
    assert ["--nocache_test_results" in r for r in runs] == [False] * 2 + [True] * 2
    out = capsys.readouterr()
    assert "//a:one: a missed rerun" in out.out + out.err
    assert "Fix:" in out.out + out.err


def test_a_sweep_of_a_selection_runs_fast_then_deep(stand_in, monkeypatch, capsys):
    """``just test local engine sweep``: two Bazel runs over the same tests;
    a test cached in the first and failing in the second is named."""
    (stand_in / "answer").write_text("//engine/src/core:core_test\n")
    write(stand_in / "events", [result("//engine/src/core:core_test", cached=True)])
    write(stand_in / "events-deep", [result("//engine/src/core:core_test", "FAILED")])
    monkeypatch.chdir(HOME)
    assert _bazel.cli(["test", "engine", "sweep"]) == 1
    query, fast, deep = calls(stand_in)
    assert query[0] == "query"
    assert "--nocache_test_results" not in fast
    assert "--nocache_test_results" in deep
    out = capsys.readouterr()
    assert "core_test: a missed rerun" in out.out + out.err


@pytest.mark.parametrize("depth", ["deep", "sweep"])
def test_a_dry_deep_selection_asks_bazel_nothing(stand_in, monkeypatch, capsys, depth):
    """``just dry=yes test local engine deep``: afresh every test would run,
    so Bazel is asked nothing."""
    monkeypatch.setenv("SQ_DRY", "yes")
    monkeypatch.chdir(HOME)
    assert _bazel.cli(["test", "engine", depth]) == 0
    assert calls(stand_in) == []
    assert "test engine: would run: every test of it, afresh" in capsys.readouterr().out


def test_a_type_with_no_row_here_is_refused(stand_in, capsys):
    """``test leaks`` on Linux: no row runs it there."""
    assert _bazel.full_type(HOME, "leaks", place="linux", depth="fast") == 2
    assert calls(stand_in) == []
    assert "Fix:" in capsys.readouterr().err


def test_all_pythons_run_by_change_with_the_dev_rows_twins(stand_in, monkeypatch):
    """``python=all``: 3.12's targets by change and the two twins' query, of
    the dev row, in one Bazel run in its flavour; the slow tier out."""
    (stand_in / "answer").write_text(
        "//tests/a:test_x\n"
        "//tests/a:test_x_py313 full\n"
        "//tests/a:test_x_py314 full\n"
        "//tests/a:test_x_slow full\n"
    )
    monkeypatch.setenv("SQ_PYTHON", "all")
    monkeypatch.delenv("SQ_FLAVOR", raising=False)
    monkeypatch.chdir(HOME)
    assert _bazel.TWINS_ROW == "dev"
    assert "dev" in full_rows("macos")
    assert "dev" in full_rows("linux")
    _bazel.cli(["test", "python", "fast"])
    query, run = calls(stand_in)
    assert "_py313$" in query[-1]
    assert "_py314$" in query[-1]
    assert "--config=dev" in run
    assert "--nocache_test_results" not in run
    assert (stand_in / "patterns").read_text().split() == [
        "//tests/a:test_x",
        "//tests/a:test_x_py313",
        "//tests/a:test_x_py314",
    ]


@pytest.fixture(scope="module")
def real(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """This checkout's Bazel on an output base of the test's own.

    Its install base is the test's too: the sandbox lets a test write its own
    folder alone, and Bazel locks the install base it reads. The checkout's
    repository cache serves the rule sets, so the first query fetches
    nothing; the home folder is the user's, where ``.bazelrc`` names it (a
    test's HOME is its own folder). The server is shut down after.
    """
    folder = tmp_path_factory.mktemp("real")
    base = folder / "output-base"
    install = folder / "install"
    home = pwd.getpwuid(os.getuid()).pw_dir
    program = folder / "bazel"
    program.write_text(
        "#!/usr/bin/env bash\n"
        f"HOME='{home}' exec '{HOME}/tools/bin/bazel' --output_base='{base}' "
        f"--install_base='{install}' --max_idle_secs=60 \"$@\"\n"
    )
    program.chmod(0o755)
    saved = os.environ.get("SQ_BAZEL")
    os.environ["SQ_BAZEL"] = str(program)
    yield program
    subprocess.run([str(program), "shutdown"], check=False, capture_output=True)
    if saved is None:
        del os.environ["SQ_BAZEL"]
    else:
        os.environ["SQ_BAZEL"] = saved


def query(expression: str) -> set[str]:
    """Return the labels the real Bazel's query finds."""
    return set(_bazel.query(HOME, expression))


@pytest.mark.parametrize("key", sorted(_bazel.SELECTIONS))
def test_every_selection_names_a_test(real, key):
    """No type is a tag misspelt, or a query that selects nothing here."""
    assert _bazel.labels(HOME, [_bazel.SELECTIONS[key]])


TWIN_SELECTIONS = [_bazel.python(v)[0] for v in _bazel.PYTHONS[1:]]


@pytest.fixture(scope="module")
def every_test(real) -> dict[str, list[str]]:
    """Every test of the checkout, with its tags, by one real query."""
    return _bazel.tagged(HOME, "tests(//...)")


@pytest.mark.parametrize(
    "selection",
    [*(_bazel.SELECTIONS[k] for k in sorted(_bazel.SELECTIONS)), *TWIN_SELECTIONS],
)
def test_each_selections_sorting_is_its_query(every_test, selection):
    """The Python test of a label (``holds``), on every test of the checkout,
    names exactly what the selection's own query names: the one query a
    command asks cannot drift from SELECTIONS."""
    held = {label for label, tags in every_test.items() if selection.holds(label, tags)}
    assert sorted(held ^ query(selection.query)) == []


def test_every_check_is_in_a_type(real):
    """A new kind of check cannot be left out of the command that runs it:
    ``just check local all``, or ``build docs`` and ``validate <area>``,
    whose tests are checks too."""
    checks = query('attr(tags, "\\bcheck\\b", tests(//...))')
    chosen = [s.query for s in _bazel.SELECTIONS.values() if not s.build_only]
    covered = query(" + ".join(f"({q})" for q in chosen))
    assert sorted(checks - covered) == []


def test_the_python_tests_are_every_test_of_tests_but_those_named(real):
    """``test python`` and the full tier's twins are ``tests(//tests/...)``,
    less the exclusions, each with its reason."""
    python = query(_bazel.SELECTIONS["test", "python"].query)
    twins = query(_bazel.TWINS)
    every = query("tests(//tests/...)")
    excluded = set(_bazel.PYTHON_EXCLUDED)
    assert all(_bazel.PYTHON_EXCLUDED.values())
    assert sorted(excluded - every) == [], "an exclusion that is no test"
    assert sorted(excluded & python) == [], "an exclusion that test python runs"
    assert sorted((python | twins) ^ (every - excluded)) == []


def _dry_test(tmp_path: Path) -> int:
    """Run one dry ``test`` of two labels, its events in `tmp_path`."""
    return _bazel.test(
        HOME,
        ["//a:one", "//b:two"],
        build_only=False,
        flavor="dev",
        depth="fast",
        dry=True,
        events=tmp_path / "events.json",
    )


@pytest.mark.parametrize(("nobuild", "code"), [("1", "1"), ("0", "2"), ("0", "37")])
def test_a_dry_run_bazel_could_not_answer_fails(stand_in, tmp_path, nobuild, code):
    """A package that fails to load or analyse (the analysis, proved first,
    answers 1), a refused option (2) or Bazel's own crash is no answer: the
    dry run fails, where an out-of-date test's 1 passes."""
    (stand_in / "code-nobuild").write_text(nobuild)
    (stand_in / "code").write_text(code)
    write(stand_in / "events", [command_line("check_tests_up_to_date")])
    assert _dry_test(tmp_path) != 0


def test_a_dry_run_that_writes_no_events_fails(stand_in, tmp_path):
    """Bazel stopped before it said anything: no row can be read."""
    assert not (stand_in / "events").exists()
    assert _dry_test(tmp_path) != 0


@pytest.mark.parametrize(("nobuild", "code"), [("1", "1"), ("0", "2")])
def test_a_dry_row_bazel_could_not_answer_fails(stand_in, tmp_path, nobuild, code):
    """``full.sh --check``: a row whose analysis fails, or whose ``bazel test``
    is refused, fails; its type says so."""
    (stand_in / "code-nobuild").write_text(nobuild)
    (stand_in / "code").write_text(code)
    write(
        stand_in / "events",
        [command_line("check_tests_up_to_date"), filters(""), configured("//a:one")],
    )
    code_of = _bazel.rows_test(
        HOME, ("tsan",), place="linux", depth="fast", dry=True, events=tmp_path
    )
    assert code_of == 1
    assert _bazel.full_type(HOME, "sanitize", place="linux", depth="fast", dry=True)


def test_a_dry_row_that_writes_no_events_fails(stand_in, tmp_path):
    """Its out-of-date answer (1) with no events is no answer."""
    (stand_in / "code").write_text("1")
    code = _bazel.rows_test(
        HOME, ("tsan",), place="linux", depth="fast", dry=True, events=tmp_path
    )
    assert code == 1


def test_a_dry_row_out_of_date_is_its_answer(stand_in, tmp_path):
    """Analysis passed, Bazel answers 1 with its events: no failure."""
    (stand_in / "code").write_text("1")
    write(
        stand_in / "events",
        [command_line("check_tests_up_to_date"), filters(""), configured("//a:one")],
    )
    code = _bazel.rows_test(
        HOME, ("tsan",), place="linux", depth="fast", dry=True, events=tmp_path
    )
    assert code == 0
    analysed, asked = calls(stand_in)
    assert analysed[0] == "build"
    assert "--nobuild" in analysed
    assert "--check_tests_up_to_date" in asked
