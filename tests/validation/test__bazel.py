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

from validation import _bazel, _command, _tools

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
    sys.stdout.write((here / "answer").read_text())
    sys.exit(0)
for arg in args:
    if arg.startswith("--build_event_json_file=") and (here / "events").exists():
        pathlib.Path(arg.split("=", 1)[1]).write_text((here / "events").read_text())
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
    (folder / "answer").write_text("//b:two\n//a:one\n")
    monkeypatch.setenv("SQ_BAZEL", str(program))
    return folder


def calls(folder: Path) -> list[list[str]]:
    """Return each call the stand-in took, its arguments."""
    log = folder / "calls.jsonl"
    lines = log.read_text().splitlines() if log.exists() else []
    return [json.loads(line)["argv"] for line in lines]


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


ONE = _bazel.Selection('attr(tags, "\\bcheck_format\\b", tests(//...))')
TWO = _bazel.Selection('attr(tags, "\\bcheck_lint\\b", tests(//...))')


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
    """One ``bazel test`` over the labels, in the flavour, going on past a failure."""
    events = tmp_path / "events.json"
    _bazel.test(HOME, [ONE, TWO], flavor="tsan", depth=depth, dry=dry, events=events)
    query, run = calls(stand_in)
    assert query[0] == "query"
    assert run[0] == "test"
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
        _bazel.selection("test", "python", os.environ)
    monkeypatch.chdir(HOME)
    assert _bazel.cli(["test", "python", "deep"]) == 2
    assert calls(stand_in) == []


def test_another_python_runs_its_twins(stand_in, monkeypatch):
    """python=3.12,3.14: 3.12's targets and 3.14's twins, the slow tier out."""
    monkeypatch.setenv("SQ_PYTHON", "3.12,3.14")
    found = _bazel.selection("test", "python", os.environ).query
    assert _bazel.SELECTIONS["test", "python"].query in found
    assert 'filter("_py314$"' in found
    assert "_py313" not in found


def test_a_flavour_of_the_locked_llvm_alone_names_llvm_first_on_macos():
    """As full.sh's rows do (flags.bzl's SQ_NEEDS_LLVM)."""
    assert _bazel.configs(HOME, "lsan", "macos") == ["--config=llvm", "--config=lsan"]
    assert _bazel.configs(HOME, "lsan", "linux") == ["--config=lsan"]
    assert _bazel.configs(HOME, "tsan", "macos") == ["--config=tsan"]


@pytest.mark.parametrize(("code", "back"), [(0, 0), (3, 3), (1, 1), (4, 1)])
def test_no_test_target_is_a_failure(stand_in, tmp_path, code, back):
    """Bazel's exit 4, "no test targets", comes back 1; the others as they are."""
    (stand_in / "code").write_text(str(code))
    events = tmp_path / "events.json"
    found = _bazel.test(
        HOME, [ONE], flavor="dev", depth="fast", dry=False, events=events
    )
    assert found == back


def test_a_dry_run_runs_nothing_and_counts_what_would_run(stand_in, tmp_path):
    """``--check_tests_up_to_date`` answers non-zero when a test is out of date:
    its answer, not a failure."""
    (stand_in / "code").write_text("3")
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
        HOME, [ONE, TWO], flavor="dev", depth="fast", dry=True, events=events
    )
    assert found == 0
    (row,) = _bazel.rows(events, {"format": ["//a:one", "//b:two", "//c:three"]})
    assert row == _bazel.Row(
        "format", passed=0, failed=0, cached=1, skipped=0, would_run=2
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
    _bazel.test(HOME, [ONE], flavor="dev", depth="fast", dry=False, events=events)
    for line in (stand_in / "calls.jsonl").read_text().splitlines():
        assert json.loads(line)["DEVELOPER_DIR"] == _tools.developer_dir() or (
            sys.platform != "darwin"
        )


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


ELSEWHERE = {
    "check_docs": "build docs, not yet a Bazel type (task 4 of part 7)",
    "check_validate": "validate gram and linalg, not Bazel types yet (part 7's task 4)",
}
"""The checks run by another task's type, by their kind's tag."""


def test_every_check_is_in_a_check_type(real):
    """A new kind of check cannot be left out of ``just check local all``."""
    checks = query('attr(tags, "\\bcheck\\b", tests(//...))')
    chosen = [s.query for k, s in _bazel.SELECTIONS.items() if k[0] == "check"]
    chosen += [f'attr(tags, "\\b{tag}\\b", tests(//...))' for tag in ELSEWHERE]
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
