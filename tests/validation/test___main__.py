"""The validation's entry point: the runners into the tree, or a folder, and
the gate."""

import json
import os
import subprocess
import sys
import types
from datetime import datetime
from pathlib import Path

import pytest

from validation import __main__ as entry

REPO = Path(__file__).resolve().parents[2]

GOOD = "validate_standin_good"
BAD = "validate_standin_bad"
ODD = "validate_standin_odd"


def _source(result: str) -> str:
    """A runner whose one case has the given result."""
    return (
        "def cases():\n"
        f'    return [{{"step": "x", "reference": "sqlearn", "result": "{result}"}}]\n'
    )


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A scratch repository with three stand-in runners, importable and its
    working folder; its ``validation/``."""
    tmp_path = tmp_path / "repo"
    tmp_path.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    # As the real repository does: a run that imports the stand-ins writes
    # bytecode beside them unless PYTHONDONTWRITEBYTECODE is set.
    (tmp_path / ".gitignore").write_text("__pycache__/\n")
    standins = tmp_path / "standins"
    standins.mkdir()
    (standins / f"{GOOD}.py").write_text(_source("pass"))
    (standins / f"{BAD}.py").write_text(_source("fail"))
    (standins / f"{ODD}.py").write_text(_source("anomaly"))
    monkeypatch.syspath_prepend(str(standins))
    monkeypatch.chdir(tmp_path)
    # The scratch repository's validation/, where --write puts the environment.
    monkeypatch.setattr(entry, "ROOT", tmp_path / "validation")
    # No reference file is rewritten (its writer's own test is below).
    monkeypatch.setattr(entry, "WRITERS", ())
    for name in (GOOD, BAD, ODD):
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield tmp_path / "validation"
    for name in (GOOD, BAD, ODD):
        sys.modules.pop(name, None)


def _results(root: Path, name: str) -> Path:
    """Where the stand-in `name` writes its results."""
    return root.parent / "standins" / (name.removeprefix("validate_") + ".results.json")


def test_write_puts_the_results_and_the_environment_in_the_tree_and_no_record(
    root, monkeypatch, capsys
):
    """``--write <runner>`` (``just build local results``) writes the runner's
    results beside it and ``validation/environment.json``, and keeps no record:
    Bazel's runner test is the gate, this the writer of what is committed."""
    monkeypatch.setattr(entry, "RUNNERS", (GOOD, ODD))
    assert entry._cli(["--write", GOOD]) == 0
    written = json.loads(_results(root, GOOD).read_text())
    assert written["cases"] == [{"step": "x", "reference": "sqlearn", "result": "pass"}]
    environment = json.loads((root / "environment.json").read_text())
    assert "groups" not in environment
    assert not _results(root, ODD).exists()
    assert f"{GOOD}: {{'pass': 1}}" in capsys.readouterr().out


def test_write_puts_the_environment_in_the_repository_not_the_working_folder(
    root, monkeypatch, tmp_path
):
    """``validation/environment.json`` is the repository's, beside the results,
    wherever the command runs from."""
    monkeypatch.setattr(entry, "RUNNERS", (GOOD,))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert entry._cli(["--write", GOOD]) == 0
    assert (root / "environment.json").is_file()
    assert not (elsewhere / "validation" / "environment.json").exists()


def test_write_exits_1_on_a_failed_case_and_still_writes(root, monkeypatch, capsys):
    """A sqlearn case outside its bound fails the run (ADR 0016), as the
    runners' gate does; its results are written all the same."""
    monkeypatch.setattr(entry, "RUNNERS", (GOOD, BAD))
    assert entry._cli(["--write"]) == 1
    assert _results(root, GOOD).is_file()
    assert _results(root, BAD).is_file()
    assert "FAIL: " in capsys.readouterr().err


def test_an_anomaly_exits_zero_and_is_written(root, monkeypatch):
    """An anomaly in a reference is reported, never a failure."""
    monkeypatch.setattr(entry, "RUNNERS", (ODD,))
    assert entry._cli(["--write", ODD]) == 0
    assert '"result": "anomaly"' in _results(root, ODD).read_text()


def test_write_refuses_a_runner_with_no_case(root, monkeypatch, capsys):
    """A runner whose cases() is empty checks nothing: it fails, and writes
    no results."""
    empty = "validate_standin_empty"
    (root.parent / "standins" / f"{empty}.py").write_text(
        "def cases():\n    return []\n"
    )
    monkeypatch.setattr(entry, "RUNNERS", (empty,))
    monkeypatch.delitem(sys.modules, empty, raising=False)
    try:
        assert entry._cli(["--write", empty]) == 1
    finally:
        sys.modules.pop(empty, None)
    assert f"{empty}: no case." in capsys.readouterr().err
    assert not _results(root, empty).exists()


def test_results_path_mirrors_the_runner():
    """validate_scale.py writes scale.results.json beside it."""
    module = types.ModuleType("x")
    module.__file__ = "/a/b/validate_scale.py"
    assert str(entry.results_path(module)) == "/a/b/scale.results.json"


def test_each_runner_is_named_by_a_last_part_no_other_has():
    """A group claims a runner by the last part of its module name
    (``validate_pca``): two runners sharing one would share its claims."""
    last = [name.rsplit(".", 1)[-1] for name in entry.RUNNERS]
    assert len(set(last)) == len(last)


def test_write_runs_each_writer_before_the_runners_and_out_never(
    root, monkeypatch, tmp_path
):
    """``--write`` (``just build local results``) has each of WRITERS
    write its reference file before any runner runs; ``--out`` (the Bazel
    test, which writes nothing into the tree) never calls one."""
    order = []
    writer = types.SimpleNamespace(write=lambda: order.append("writer") or 0)
    monkeypatch.setitem(sys.modules, "standin_writer", writer)
    monkeypatch.setattr(entry, "WRITERS", ("standin_writer",))
    monkeypatch.setattr(entry, "RUNNERS", (GOOD,))
    real = entry._run
    monkeypatch.setattr(entry, "_run", lambda *a: order.append("runners") or real(*a))
    assert entry._cli(["--write", GOOD]) == 0
    assert order == ["writer", "runners"]
    order.clear()
    assert entry._cli(["--out", str(tmp_path / "out"), GOOD]) == 0
    assert order == ["runners"]


def test_the_runners_named_are_the_ones_run(monkeypatch):
    """``python -m validation --write <module>`` runs that runner alone; with
    none named, every one; ``--out`` alike."""
    ran = []
    monkeypatch.setattr(entry, "RUNNERS", ("a.validate_one", "b.validate_two"))
    monkeypatch.setattr(
        entry, "write", lambda runners, repo: ran.append(("write", runners)) or 0
    )
    monkeypatch.setattr(
        entry, "run_out", lambda runners, out: ran.append(("out", runners)) or 0
    )
    assert entry._cli(["--write", "b.validate_two"]) == 0
    assert entry._cli(["--write"]) == 0
    assert entry._cli(["--out", "x", "a.validate_one"]) == 0
    assert ran == [
        ("write", ("b.validate_two",)),
        ("write", ("a.validate_one", "b.validate_two")),
        ("out", ("a.validate_one",)),
    ]


@pytest.mark.parametrize("argv", [[], ["a.validate_one"], ["--all"], ["--one", "x"]])
def test_neither_write_nor_out_is_refused(monkeypatch, capsys, argv):
    """No record is kept any more: a run must say where its results go, and
    the old ways (``--all``, ``--one``) are gone."""
    monkeypatch.setattr(entry, "RUNNERS", ("a.validate_one",))
    with pytest.raises(SystemExit) as refused:
        entry._cli(argv)
    assert refused.value.code == 2
    assert capsys.readouterr().err


def test_a_runner_not_in_runners_is_refused(monkeypatch, capsys):
    """A name no runner has is a typing error, never a run of nothing."""
    monkeypatch.setattr(entry, "RUNNERS", ("a.validate_one",))
    with pytest.raises(SystemExit) as exit_:
        entry._cli(["--write", "a.validate_none"])
    assert exit_.value.code == 2
    assert "no runner a.validate_none" in capsys.readouterr().err


def test_every_runner_is_a_type_of_validate():
    """Each runner's area is a type of ``just validate local <area>``, the
    recipe ``_validate-<area>``."""
    from tests import _justfile
    from validation import _command

    types = _command.types(_justfile.REPO, "validate")
    assert sorted(types) == sorted(entry.area(r) for r in entry.RUNNERS)


def test_out_writes_the_results_and_the_environment_there_and_no_record(
    root, tmp_path, monkeypatch
):
    """``--out <folder>`` (a runner's Bazel test) writes the runner's results
    and the environment into the folder, nothing beside the runner, and keeps
    no record."""
    monkeypatch.setattr(entry, "RUNNERS", (GOOD,))
    monkeypatch.syspath_prepend(str(root.parent / "standins"))
    monkeypatch.delitem(sys.modules, GOOD, raising=False)
    monkeypatch.chdir(root.parent)
    out = tmp_path / "out"
    try:
        assert entry._cli(["--out", str(out), GOOD]) == 0
    finally:
        sys.modules.pop(GOOD, None)
    assert sorted(p.name for p in out.iterdir()) == [
        "environment.json",
        "standin_good.results.json",
    ]
    written = json.loads((out / "standin_good.results.json").read_text())
    assert written["cases"] == [{"step": "x", "reference": "sqlearn", "result": "pass"}]
    assert "groups" not in json.loads((out / "environment.json").read_text())
    assert not _results(root, GOOD).exists()
    assert not (root / "environment.json").exists()


def test_out_exits_1_on_a_failed_case_and_still_writes(root, tmp_path, monkeypatch):
    """A sqlearn case outside its bound fails the run (ADR 0016); its results
    are written all the same, for the failed test's outputs."""
    monkeypatch.setattr(entry, "RUNNERS", (BAD,))
    monkeypatch.syspath_prepend(str(root.parent / "standins"))
    monkeypatch.delitem(sys.modules, BAD, raising=False)
    out = tmp_path / "out"
    try:
        assert entry._cli(["--out", str(out), BAD]) == 1
    finally:
        sys.modules.pop(BAD, None)
    assert (out / "standin_bad.results.json").is_file()


def test_out_refuses_a_runner_with_no_case(root, tmp_path, monkeypatch, capsys):
    """A runner whose cases() is empty checks nothing: ``--out`` fails it,
    saying why and how to fix it, and writes it no results."""
    empty = "validate_standin_empty"
    (root.parent / "standins" / f"{empty}.py").write_text(
        "def cases():\n    return []\n"
    )
    monkeypatch.setattr(entry, "RUNNERS", (empty,))
    monkeypatch.syspath_prepend(str(root.parent / "standins"))
    monkeypatch.delitem(sys.modules, empty, raising=False)
    out = tmp_path / "out"
    try:
        assert entry._cli(["--out", str(out), empty]) == 1
    finally:
        sys.modules.pop(empty, None)
    err = capsys.readouterr().err
    assert f"{empty}: no case." in err
    assert "\nWhy: " in err and "\nFix: " in err
    assert not (out / "standin_empty.results.json").exists()


def test_out_and_write_together_are_refused(tmp_path, capsys):
    """The results go to a folder or into the tree, never both: the two
    together are a usage error, never one of them silently dropped."""
    with pytest.raises(SystemExit) as refused:
        entry._cli(["--write", "--out", str(tmp_path / "out")])
    assert refused.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_every_runner_has_its_bazel_target():
    """Each runner of RUNNERS is the runner of one target of
    validation/BUILD.bazel, named ``validate_<area>_test``, and each target's
    runner is of RUNNERS: a runner added with no target fails here."""
    import re

    build = (REPO / "validation" / "BUILD.bazel").read_text()
    calls = re.findall(r"sq_validate_test\((.*?)\n\)", build, re.DOTALL)
    targets = {}
    for call in calls:
        name = re.search(r'name = "(\w+)"', call)
        runner = re.search(r'runner = "([\w.]+)"', call)
        assert name and runner, call
        targets[name[1]] = runner[1]
    assert sorted(targets.values()) == sorted(entry.RUNNERS)
    assert sorted(targets) == sorted(
        f"validate_{entry.area(r)}_test" for r in entry.RUNNERS
    )


def test_a_runners_results_place_is_beside_its_source():
    """The place `results` copies to is the one the old command writes."""
    from validation.sqlearn.gram import validate_gram

    assert entry.results_place(validate_gram.__name__, REPO) == entry.results_path(
        validate_gram
    )


STANDIN = "validation.sqlearn.standin.validate_standin"

PASSED_XML = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites>
<testsuite name="validation/validate_standin_test" tests="1" failures="0" errors="0">
<testcase name="validation/validate_standin_test" status="run" duration="1"></testcase>
</testsuite>
</testsuites>
"""

FAILED_XML = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites>
<testsuite name="validation/validate_standin_test" tests="1" failures="0" errors="1">
<testcase name="validation/validate_standin_test" status="run" duration="1">\
<error message="exited with error code 1"></error></testcase>
</testsuite>
</testsuites>
"""


def _testlogs(tmp_path: Path, xml: str | None, outputs: dict[str, str] | None):
    """A fixture of bazel-testlogs: the stand-in's test with `xml` and a zip
    of `outputs`, either left out when None."""
    import zipfile

    testlogs = tmp_path / "bazel-testlogs"
    test = testlogs / "validation" / "validate_standin_test"
    test.mkdir(parents=True)
    if xml is not None:
        (test / "test.xml").write_text(xml)
    if outputs is not None:
        (test / "test.outputs").mkdir()
        with zipfile.ZipFile(test / "test.outputs" / "outputs.zip", "w") as made:
            for name, text in outputs.items():
                made.writestr(name, text)
    return testlogs


def test_results_copies_a_passed_runs_files_into_the_tree(
    tmp_path, monkeypatch, capsys
):
    """The last passed run's results and environment go where the old command
    writes them."""
    monkeypatch.setattr(entry, "RUNNERS", (STANDIN,))
    testlogs = _testlogs(
        tmp_path,
        PASSED_XML,
        {"standin.results.json": "results\n", "environment.json": "environment\n"},
    )
    verdict = testlogs / "validation" / "validate_standin_test" / "test.xml"
    os.utime(verdict, (1_800_000_000, 1_800_000_000))
    repo = tmp_path / "repo"
    assert entry.copy_results(["standin"], testlogs, repo) == 0
    place = repo / "validation" / "sqlearn" / "standin" / "standin.results.json"
    assert place.read_text() == "results\n"
    assert (repo / "validation" / "environment.json").read_text() == "environment\n"
    # The run copied is named by its time, so one older than an edit shows.
    ran = datetime.fromtimestamp(1_800_000_000).strftime("%Y-%m-%d %H:%M:%S")
    assert (
        f"standin: validation/sqlearn/standin/standin.results.json, the run of {ran}"
        in (capsys.readouterr().out)
    )


def test_results_refuses_a_failed_run(tmp_path, monkeypatch, capsys):
    """A run whose test failed is never copied, and the tree is left alone."""
    monkeypatch.setattr(entry, "RUNNERS", (STANDIN,))
    testlogs = _testlogs(
        tmp_path,
        FAILED_XML,
        {"standin.results.json": "results\n", "environment.json": "environment\n"},
    )
    repo = tmp_path / "repo"
    assert entry.copy_results(["standin"], testlogs, repo) == 1
    assert not (repo / "validation").exists()
    err = capsys.readouterr().err
    assert "failed" in err
    assert "Fix: tools/bin/bazel test //validation:validate_standin_test" in err


@pytest.mark.parametrize(
    ("xml", "outputs"),
    [(None, None), (PASSED_XML, None), (None, {"environment.json": "e\n"})],
    ids=["no-run", "no-outputs", "no-xml"],
)
def test_results_refuses_a_run_that_is_missing(
    tmp_path, monkeypatch, capsys, xml, outputs
):
    """No run, or one without its outputs or its verdict: nothing is copied."""
    monkeypatch.setattr(entry, "RUNNERS", (STANDIN,))
    testlogs = tmp_path / "bazel-testlogs"
    if xml is not None or outputs is not None:
        testlogs = _testlogs(tmp_path, xml, outputs)
    repo = tmp_path / "repo"
    assert entry.copy_results(["standin"], testlogs, repo) == 1
    assert not (repo / "validation").exists()
    assert (
        "Fix: tools/bin/bazel test //validation:validate_standin_test"
        in capsys.readouterr().err
    )


def test_results_refuses_an_area_no_runner_has(tmp_path, monkeypatch, capsys):
    """An area of no runner is a typing error, never a copy of nothing."""
    monkeypatch.setattr(entry, "RUNNERS", (STANDIN,))
    assert entry.copy_results(["nothing"], tmp_path / "bazel-testlogs", tmp_path) == 1
    assert "no runner of the area nothing" in capsys.readouterr().err
