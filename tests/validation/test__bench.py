"""The benchmarks' due list and the one run, on Bazel's outputs.

Bazel is a stand-in (``tests/validation/_fake_bazel.py``, ``SQ_BAZEL``): its
manifest has groups ``a`` and ``b`` (``b`` on ``a``), each with an archive in
release. The stand-in benchmark writes ``ran.txt`` in the repository when it
runs, so what ran can be seen; it measures group ``a``. No real benchmark
runs (ADR 0072).
"""

from typing import Any

import pytest

from tests.validation import _fake_bazel
from validation import _bench, _load, _tools

STANDIN = '''"""A stand-in benchmark."""

import time
from pathlib import Path

PAGE = "docs/benchmarks/standin.md"
GROUPS = ("a",)

if __name__ == "__main__":
    Path("ran.txt").write_text("ran")
    end = time.perf_counter() + 0.2
    total = 0
    while time.perf_counter() < end:
        total += 1
    print("measured")
'''


@pytest.fixture(autouse=True)
def _idle_machine(monkeypatch):
    """Run every test on an idle machine, whatever the real load is."""
    monkeypatch.setattr(_load, "now", lambda: 0.0)


@pytest.fixture
def bazel(tmp_path, monkeypatch):
    """The scratch checkout with the stand-in script, and Bazel's stand-in."""
    fake = _fake_bazel.make(tmp_path, monkeypatch)
    folder = fake.root / "validation" / "benchmarks"
    folder.mkdir(parents=True)
    (fake.root / "validation" / "__init__.py").write_text("")
    (folder / "__init__.py").write_text("")
    (folder / "standin.py").write_text(STANDIN)
    return fake


def _records(fake, name: str, key: str = "bench") -> list[Any]:
    return _bench.load_record(_bench.records_dir(fake.root), f"{key}-{name}")


def _elsewhere(fake, group: str) -> None:
    """A second script, naming `group` alone."""
    folder = fake.root / "validation" / "benchmarks"
    (folder / "elsewhere.py").write_text(
        STANDIN.replace('GROUPS = ("a",)', f'GROUPS = ("{group}",)')
    )


def test_due_lists_a_benchmark_never_run(bazel):
    """With no record, a benchmark is due and has no last numbers."""
    [item] = _bench.due(bazel.root)
    assert item == _bench.Due("standin", "docs/benchmarks/standin.md", None, None, None)


def test_a_groups_identity_follows_its_archive_alone(bazel):
    """A script's identity moves with the bytes of its group's archive, and
    not with another group's."""
    before = _bench.identity(bazel.root, "standin")
    bazel.archive("b", b"b rebuilt")
    assert _bench.identity(bazel.root, "standin") == before
    bazel.archive("a", b"a rebuilt")
    assert _bench.identity(bazel.root, "standin") != before


def test_a_group_a_script_names_is_read_with_those_under_it(bazel):
    """A script of ``b`` measures ``a`` too, which ``b`` is built on."""
    _elsewhere(bazel, "b")
    before = _bench.identity(bazel.root, "elsewhere")
    bazel.archive("a", b"a rebuilt")
    assert _bench.identity(bazel.root, "elsewhere") != before


def test_the_module_is_part_of_a_scripts_identity(bazel):
    """The script times the module in build/module/: a new one makes it due."""
    _bench.run(bazel.root, "standin")
    assert _bench.due(bazel.root) == []
    (bazel.root / "build" / "module" / "_duckdb.abi3.so").write_bytes(b"rebuilt")
    assert [item.name for item in _bench.due(bazel.root)] == ["standin"]


def test_a_script_of_a_group_bazels_manifest_has_not_is_refused(bazel):
    """A typo in GROUPS: due and run refuse it, naming the manifest, with a
    Fix: line."""
    _elsewhere(bazel, "absnet")
    with pytest.raises(_bench.Unreadable, match="GROUPS names absnet") as due:
        _bench.due(bazel.root)
    assert "//engine:groups" in str(due.value)
    assert "Fix:" in str(due.value)
    with pytest.raises(_bench.Unreadable, match="Fix:"):
        _bench.run(bazel.root, "elsewhere")
    assert not (bazel.root / "ran.txt").exists()


def test_a_script_of_a_group_not_built_here_is_left_out(bazel, capsys):
    """In the manifest, not built on this place: not due, and its run says
    so, naming the group, with a Fix: line."""
    bazel.groups(a=(), b=("a",), absent=())
    bazel.not_built("release", "//engine/src/absent:absent_module")
    _elsewhere(bazel, "absent")
    assert [item.name for item in _bench.due(bazel.root)] == ["standin"]
    assert _bench.run(bazel.root, "elsewhere") == 1
    out = capsys.readouterr().out
    assert "elsewhere: not built on this platform: its group absent" in out
    assert "Fix:" in out
    assert not (bazel.root / "ran.txt").exists()


def test_a_record_is_read_back_from_the_checks_directory(bazel):
    """save_record writes into sqlearn-checks/ of git's common directory, and
    load_record reads it back, oldest first."""
    directory = _bench.records_dir(bazel.root)
    assert directory == (bazel.root / ".git" / "sqlearn-checks").resolve()
    first = {"digest": "d1", "config": "x", "files": {}, "seconds": 1.0}
    second = {"digest": "d2", "config": "x", "files": {}, "seconds": 2.0}
    _bench.save_record(directory, "bench-x", first)
    _bench.save_record(directory, "bench-x", second)
    assert _bench.load_record(directory, "bench-x") == [first, second]
    assert (directory / "bench-x.json").is_file()
    assert _bench.load_record(directory, "bench-none") == []


def test_an_unreadable_record_file_reads_as_none(bazel):
    """A broken file costs a rerun, never a crash."""
    directory = _bench.records_dir(bazel.root)
    directory.mkdir(parents=True)
    (directory / "bench-x.json").write_text("{not json")
    assert _bench.load_record(directory, "bench-x") == []
    (directory / "bench-x.json").write_text('[{"no": "digest"}]')
    assert _bench.load_record(directory, "bench-x") == []


def test_due_runs_nothing(bazel):
    """Listing what is due starts no benchmark, and builds only the manifest."""
    bazel.program("release", "bench_thing")
    _bench.due(bazel.root)
    assert not (bazel.root / "ran.txt").exists()
    calls = bazel.calls()
    assert {call[0] for call in calls} <= {"info", "build", "cquery"}
    built = [
        call
        for call in calls
        if call[0] == "build" and "--check_up_to_date" not in call
    ]
    assert built == [["build", "--config=release", "//engine:groups"]]


def test_a_failed_query_is_unreadable_with_a_fix(bazel):
    """Bazel's analysis failing is said, not taken for nothing built."""
    bazel.broken = True
    bazel.save()
    with pytest.raises(_bench.Unreadable, match="Fix:"):
        _bench.due(bazel.root)


def test_run_records_time_cores_memory_and_load(bazel):
    """A run keeps its wall time, cores, peak memory and the load around it."""
    assert _bench.run(bazel.root, "standin") == 0
    assert (bazel.root / "ran.txt").exists()
    [record] = _records(bazel, "standin")
    assert record["seconds"] >= 0.2
    assert record["cores"] > 0
    assert record["peak_mb"] > 0
    assert record["uptime_before"] and record["uptime_after"]
    assert _bench.due(bazel.root) == []


def test_a_recorded_benchmark_is_not_due_until_its_group_changes(bazel):
    """Only a change to a group it measures, or one under it, makes it due."""
    _bench.run(bazel.root, "standin")
    assert _bench.due(bazel.root) == []
    bazel.archive("b", b"b rebuilt")
    assert _bench.due(bazel.root) == []
    bazel.archive("a", b"a rebuilt")
    [item] = _bench.due(bazel.root)
    assert item.name == "standin"
    assert item.last_seconds is not None and item.last_seconds >= 0.2
    assert item.last_cores is not None
    assert item.last_peak_mb is not None


def test_a_changed_script_is_due_again(bazel):
    """Editing the benchmark's own script makes it due."""
    _bench.run(bazel.root, "standin")
    path = bazel.root / "validation" / "benchmarks" / "standin.py"
    path.write_text(STANDIN + "\n# edited\n")
    assert [item.name for item in _bench.due(bazel.root)] == ["standin"]


def test_a_library_edit_makes_a_recorded_script_due(bazel):
    """Editing a module under src/ makes the script that times it due."""
    module = bazel.root / "src" / "sqlearn" / "mod.py"
    module.parent.mkdir(parents=True)
    module.write_text("X = 1\n")
    _bench.run(bazel.root, "standin")
    assert _bench.due(bazel.root) == []
    module.write_text("X = 2\n")
    assert [item.name for item in _bench.due(bazel.root)] == ["standin"]


def test_a_helper_edit_makes_a_recorded_script_due(bazel):
    """Editing a helper under validation/ makes the script that imports it due."""
    helper = bazel.root / "validation" / "helper.py"
    helper.write_text("X = 1\n")
    _bench.run(bazel.root, "standin")
    assert _bench.due(bazel.root) == []
    helper.write_text("X = 2\n")
    assert [item.name for item in _bench.due(bazel.root)] == ["standin"]


def test_a_program_bazel_builds_is_listed(bazel):
    """A C++ program of engine/bench Bazel builds here is ``bench_<name>``."""
    bazel.program("release", "bench_thing")
    names = [i.name for i in _bench.due(bazel.root) if i.kind == "bench"]
    assert names == ["standin", "bench_thing"]
    assert _bench.programs(bazel.root) == ["bench_thing"]


def test_a_program_bazel_leaves_out_here_is_not_listed(bazel):
    """Incompatible here (bench_hardening on Linux): no benchmark, no profile."""
    bazel.program("release", "bench_thing")
    bazel.not_built("release", "//engine/bench:bench_thing")
    assert [i.name for i in _bench.due(bazel.root)] == ["standin"]
    assert _bench.programs(bazel.root) == []


def test_a_program_is_due_again_when_its_binary_changes(bazel):
    """A record of a C++ program holds its binary: a rebuilt one is due."""
    bazel.program("release", "bench_thing")
    assert _bench.run(bazel.root, "bench_thing") == 0
    benches = [i.name for i in _bench.due(bazel.root) if i.kind == "bench"]
    assert "bench_thing" not in benches
    bazel.program("release", "bench_thing", "#!/bin/sh\nexit 0\n# rebuilt\n")
    benches = [i.name for i in _bench.due(bazel.root) if i.kind == "bench"]
    assert "bench_thing" in benches


def test_an_edit_not_yet_built_makes_a_recorded_program_due(bazel):
    """Its bytes on disk are a record's, but Bazel would rebuild it: due, in
    the benchmark and in the profile, each by its own flavour."""
    bazel.program("release", "bench_thing")
    bazel.program("profile", "bench_thing")
    assert _bench.run(bazel.root, "standin") == 0
    assert _bench.run(bazel.root, "bench_thing") == 0
    _save_profile(bazel)
    assert _bench.due(bazel.root) == []
    bazel.stale = ["//engine/bench:bench_thing_in_release"]
    bazel.save()
    assert [(i.name, i.kind) for i in _bench.due(bazel.root)] == [
        ("bench_thing", "bench")
    ]
    bazel.stale = ["//engine/bench:bench_thing_in_profile"]
    bazel.save()
    [profile] = _bench.due(bazel.root)
    assert (profile.name, profile.kind, profile.last_seconds) == (
        "bench_thing",
        "profile",
        1.2,
    )


def test_an_edit_not_yet_built_makes_a_recorded_script_due(bazel):
    """A group's archive Bazel would rebuild in release: the script of that
    group is due, with its last numbers, and one of another group is not."""
    _elsewhere(bazel, "b")
    _bench.run(bazel.root, "standin")
    _bench.run(bazel.root, "elsewhere")
    assert _bench.due(bazel.root) == []
    bazel.stale = ["//engine/src/b:b_module"]
    bazel.save()
    [item] = _bench.due(bazel.root)
    assert item.name == "elsewhere"
    assert item.last_seconds is not None


def test_a_programs_identity_is_not_its_groups(bazel):
    """A program's own bytes are what is measured: a group's archive alone
    moving leaves it as it was."""
    bazel.program("release", "bench_thing")
    before = _bench.identity(bazel.root, "bench_thing")
    bazel.archive("a", b"a rebuilt")
    assert _bench.identity(bazel.root, "bench_thing") == before


def test_a_stale_bench_program_is_refused_with_a_fix(bazel, capsys):
    """A program Bazel would rebuild is not run, nor rebuilt here."""
    bazel.program("release", "bench_thing")
    bazel.stale = ["//engine/bench:bench_thing_in_release"]
    bazel.save()
    assert _bench.run(bazel.root, "bench_thing") != 0
    out = capsys.readouterr().out
    assert "out of date" in out
    assert "Fix: just bench local bench_thing" in out
    assert _records(bazel, "bench_thing") == []
    bazel.stale = []
    bazel.save()
    assert _bench.run(bazel.root, "bench_thing") == 0


def test_a_program_never_built_is_refused_with_the_same_fix(bazel, capsys):
    """Its file is not in Bazel's output folder: refused, not run."""
    bazel.program("release", "bench_thing").unlink()
    assert _bench.run(bazel.root, "bench_thing") != 0
    assert "Fix: just bench local bench_thing" in capsys.readouterr().out


def test_the_labels_a_run_builds_are_its_own(bazel):
    """A script's: the manifest and its groups' archives; a program's: itself,
    in each flavour that builds it."""
    bazel.program("release", "bench_thing")
    bazel.program("profile", "bench_thing")
    assert _bench.labels(bazel.root, "release", "standin") == [
        "//engine/src/a:a_module",
        "//engine:groups",
    ]
    assert _bench.labels(bazel.root, "release", "bench_thing") == [
        "//engine/bench:bench_thing"
    ]
    assert _bench.labels(bazel.root, "profile", "bench_thing") == [
        "//engine/bench:bench_thing"
    ]
    assert _bench.labels(bazel.root, "profile", "standin") == []


def test_a_run_under_load_is_recorded_as_loaded(bazel, monkeypatch):
    """A run that ends on a busy machine keeps ``loaded`` true in its record."""
    monkeypatch.setattr(_load, "now", lambda: 99.0)
    assert _bench.run(bazel.root, "standin") == 0
    [record] = _records(bazel, "standin")
    assert record["loaded"] is True
    assert not _bench.clean(record)


def test_a_run_that_started_on_a_busy_machine_is_loaded(bazel, monkeypatch):
    """Not idle before the start marks the run loaded, whatever it ends on."""
    loads = iter([99.0, 0.0])
    monkeypatch.setattr(_load, "now", lambda: next(loads, 0.0))
    assert _bench.run(bazel.root, "standin") == 0
    [record] = _records(bazel, "standin")
    assert record["loaded"] is True


def test_a_loaded_record_leaves_the_benchmark_due(bazel, monkeypatch):
    """Only a clean record clears ``due``, and a loaded one gives no last numbers."""
    monkeypatch.setattr(_load, "now", lambda: 99.0)
    _bench.run(bazel.root, "standin")
    [item] = _bench.due(bazel.root)
    assert item == _bench.Due("standin", "docs/benchmarks/standin.md", None, None, None)


def test_a_loaded_record_newer_than_a_clean_one_gives_the_clean_numbers(
    bazel, monkeypatch
):
    """Last numbers come from the newest clean record, not a newer loaded one."""
    _bench.run(bazel.root, "standin")
    [clean_record] = _records(bazel, "standin")
    bazel.archive("a", b"a rebuilt")
    monkeypatch.setattr(_load, "now", lambda: 99.0)
    _bench.run(bazel.root, "standin")
    [item] = _bench.due(bazel.root)
    assert item.last_seconds == clean_record["seconds"]
    assert item.last_cores == clean_record["cores"]


def _save_profile(fake, loaded=False):
    record = {
        "digest": _bench.identity(fake.root, "bench_thing", profile=True),
        "config": "bench_thing",
        "files": {},
        "seconds": 1.2,
        "loaded": loaded,
    }
    _bench.save_record(_bench.records_dir(fake.root), "profile-bench_thing", record)


def _profiles(fake):
    return [i for i in _bench.due(fake.root) if i.kind == "profile"]


def test_a_program_never_profiled_has_its_profile_due(bazel):
    """A program with no profile record is listed after the benchmarks."""
    bazel.program("release", "bench_thing")
    listed = _bench.due(bazel.root)
    assert [(i.name, i.kind) for i in listed] == [
        ("standin", "bench"),
        ("bench_thing", "bench"),
        ("bench_thing", "profile"),
    ]
    [profile] = _profiles(bazel)
    assert profile.last_seconds is None
    assert _bench._line(profile) == "profile bench_thing  never run"


def test_a_profile_is_due_while_its_benchmark_is_not(bazel):
    """A clean benchmark record does not clear the profile."""
    bazel.program("release", "bench_thing")
    _bench.run(bazel.root, "bench_thing")
    listed = [(i.name, i.kind) for i in _bench.due(bazel.root)]
    assert ("bench_thing", "bench") not in listed
    assert ("bench_thing", "profile") in listed


def test_a_clean_profile_record_clears_the_profile(bazel):
    """A clean record with the current identity leaves nothing due for it."""
    bazel.program("release", "bench_thing")
    bazel.program("profile", "bench_thing")
    _save_profile(bazel)
    assert _profiles(bazel) == []


def test_a_loaded_profile_record_leaves_the_profile_due(bazel):
    """A loaded record clears nothing and gives no last numbers."""
    bazel.program("release", "bench_thing")
    bazel.program("profile", "bench_thing")
    _save_profile(bazel, loaded=True)
    [profile] = _profiles(bazel)
    assert profile.last_seconds is None


def test_a_profile_is_due_again_when_its_binary_changes(bazel):
    """The record holds the profile's program: a rebuilt one is due, with its time."""
    bazel.program("release", "bench_thing")
    bazel.program("profile", "bench_thing")
    _save_profile(bazel)
    assert _profiles(bazel) == []
    bazel.program("profile", "bench_thing", "#!/bin/sh\nexit 0\n# rebuilt\n")
    [profile] = _profiles(bazel)
    assert profile.last_seconds == 1.2
    assert _bench._line(profile) == "profile bench_thing  last 1.2 s"


def test_a_release_rebuild_leaves_the_profile_as_it_was(bazel):
    """A profile's identity is its own flavour's program."""
    bazel.program("release", "bench_thing")
    bazel.program("profile", "bench_thing")
    _save_profile(bazel)
    bazel.program("release", "bench_thing", "#!/bin/sh\nexit 0\n# rebuilt\n")
    assert _profiles(bazel) == []


def test_a_script_has_no_profile_due(bazel):
    """The stand-in script lists only its benchmark."""
    assert [(i.name, i.kind) for i in _bench.due(bazel.root)] == [("standin", "bench")]


def test_a_moved_tool_makes_no_benchmark_due(bazel, monkeypatch):
    """Its program's bytes are what is measured, and say so when they change."""
    bazel.program("release", "bench_thing")
    assert _bench.run(bazel.root, "bench_thing") == 0
    before = [i.name for i in _bench.due(bazel.root)]
    monkeypatch.setattr(_tools, "in_use", lambda: "moved")
    assert [i.name for i in _bench.due(bazel.root)] == before


def test_a_measurement_is_kept_whatever_the_tools(bazel, monkeypatch):
    """It is a number, which takes long to get again, and skips no check."""
    bazel.program("release", "bench_thing")
    monkeypatch.setattr(_tools, "trusted", lambda: False)
    assert _bench.run(bazel.root, "bench_thing") == 0
    assert len(_records(bazel, "bench_thing")) == 1
