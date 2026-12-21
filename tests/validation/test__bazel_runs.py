"""What a run of ``bazel.yml`` reads of itself: its tests and its cache."""

import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

from validation import _bazel_runs as br
from validation._bazel_runs import Outcome

CONFIGURATION = {
    "id": "92f43b9cf71b45997fd476b7cfe4e5a2386e0a3b5fd7ec9312a60c234181fd9e"
}


def _attempt(
    label: str,
    status: str = "PASSED",
    *,
    local: bool = False,
    remote: bool = False,
    attempt: int = 1,
) -> dict[str, object]:
    """Return one test attempt's event, as Bazel 9.3.3 writes it."""
    info: dict[str, object] = {
        "strategy": "disk cache hit" if remote else "darwin-sandbox"
    }
    if remote:
        info["cachedRemotely"] = True
    result: dict[str, object] = {
        "status": status,
        "testAttemptDurationMillis": "469",
        "executionInfo": info,
    }
    if local:
        result["cachedLocally"] = True
    key = {
        "label": label,
        "run": 1,
        "shard": 1,
        "attempt": attempt,
        "configuration": CONFIGURATION,
    }
    return {"id": {"testResult": key}, "testResult": result}


def _summary(label: str, status: str = "PASSED") -> dict[str, object]:
    """Return a test target's summary event."""
    key = {"label": label, "configuration": CONFIGURATION}
    return {
        "id": {"testSummary": key},
        "testSummary": {"overallStatus": status, "totalRunCount": 1},
    }


def _bep(tmp_path: Path, *events: dict[str, object]) -> Path:
    """Write a build-event file of `events`, with the events no test makes."""
    started = {"id": {"started": {}}, "started": {"uuid": "1", "command": "test"}}
    finished = {
        "id": {"buildFinished": {}},
        "lastMessage": True,
        "finished": {"exitCode": {"name": "SUCCESS"}},
    }
    path = tmp_path / "bep.json"
    lines = [json.dumps(e) for e in (started, *events, finished)]
    path.write_text("\n".join(lines) + "\n")
    return path


def test_a_test_from_the_disk_cache_is_cached(tmp_path: Path) -> None:
    """A disk-cache hit is reported as remote by Bazel: it ran nowhere."""
    label = "//engine/bazel/tests:cpptrace_test"
    bep = _bep(tmp_path, _attempt(label, remote=True), _summary(label))
    assert br.tested(bep) == [Outcome(label, "PASSED", cached=True)]
    assert br.ran(bep, []) == []


def test_a_test_from_the_output_bases_cache_is_cached(tmp_path: Path) -> None:
    """The same output base's own record of it."""
    label = "//tests:test_environment"
    bep = _bep(tmp_path, _attempt(label, local=True), _summary(label))
    assert br.tested(bep) == [Outcome(label, "PASSED", cached=True)]


def test_a_test_run_here_ran(tmp_path: Path) -> None:
    """No cache served it: it ran, and failed."""
    label = "//tests/validation:test__load"
    bep = _bep(tmp_path, _attempt(label, "FAILED"), _summary(label, "FAILED"))
    assert br.tested(bep) == [Outcome(label, "FAILED", cached=False)]
    assert br.ran(bep, []) == [label]


def test_a_flaky_retry_is_cached_only_when_every_attempt_was(tmp_path: Path) -> None:
    """One attempt run here is a test that ran."""
    label = "//tests/validation:test__load"
    bep = _bep(
        tmp_path,
        _attempt(label, "FAILED", remote=True),
        _attempt(label, attempt=2),
        _summary(label, "FLAKY"),
    )
    assert br.tested(bep) == [Outcome(label, "FLAKY", cached=False)]


def test_tested_prints_each_test_and_the_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One line a test, then passed, failed, cached and run."""
    a, b = "//tests:a", "//tests:b"
    bep = _bep(
        tmp_path,
        _attempt(a, remote=True),
        _summary(a),
        _attempt(b, "FAILED"),
        _summary(b, "FAILED"),
    )
    assert br.cli(["tested", str(bep)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "//tests:a PASSED (cached)",
        "//tests:b FAILED",
        "2 tests: 1 passed, 0 flaky, 1 failed, 1 cached, 1 run",
    ]


def test_a_flaky_test_is_counted_as_flaky(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """It passed on a retry: neither a pass nor a failure."""
    a, b = "//tests:a", "//tests:b"
    bep = _bep(
        tmp_path,
        _attempt(a, "FAILED"),
        _attempt(a, attempt=2),
        _summary(a, "FLAKY"),
        _attempt(b),
        _summary(b),
    )
    assert br.cli(["tested", str(bep)]) == 0
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == "2 tests: 1 passed, 1 flaky, 0 failed, 0 cached, 2 run"


def test_a_build_event_file_not_written_is_said_plainly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The step that writes it was skipped: no traceback, a Fix: line."""
    assert br.cli(["tested", str(tmp_path / "bep-wheel.json")]) == 1
    captured = capsys.readouterr()
    assert "was not written" in captured.err
    assert "Fix:" in captured.err
    assert "Traceback" not in captured.err


def test_a_run_that_names_no_test_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A pattern that matched nothing is no green run."""
    bep = _bep(tmp_path)
    assert br.tested(bep) == []
    assert br.cli(["tested", str(bep)]) == 1
    assert "Fix:" in capsys.readouterr().err


def test_ran_names_a_test_outside_the_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The `external` tests may run; any other that ran is named."""
    allowed, other, cached = "//tests:allowed", "//tests:other", "//tests:cached"
    bep = _bep(
        tmp_path,
        _attempt(allowed),
        _attempt(other),
        _attempt(cached, remote=True),
    )
    assert br.ran(bep, [allowed]) == [other]
    assert br.cli(["ran", str(bep), "--only", allowed]) == 1
    assert other in capsys.readouterr().err
    assert br.cli(["ran", str(bep), "--only", allowed, other]) == 0


def _root(tmp_path: Path) -> dict[str, Path]:
    """Make the two stores of a runner's cache root under `tmp_path`, empty."""
    cache = tmp_path / "root"
    stores = {
        "disk": cache / "bazel-disk",
        "repository": cache / "bazel-repo" / "content_addressable",
    }
    for store in stores.values():
        store.mkdir(parents=True)
    return stores


def _file(path: Path, size: int, when: float | None = None) -> Path:
    """Write `size` bytes at `path`, its time `when` when given."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if when is not None:
        os.utime(path, (when, when))
    return path


def test_the_trim_keeps_the_newest_read_under_the_bound(tmp_path: Path) -> None:
    """Bazel refreshes a disk-cache entry's time when it reads it: the least
    recently used go first, in either entries' folder, until the rest fit."""
    disk = _root(tmp_path)["disk"]
    now = time.time()
    oldest = _file(disk / "cas" / "aa" / "oldest", 7, now - 30)
    older = _file(disk / "ac" / "bb" / "older", 5, now - 20)
    newer = _file(disk / "cas" / "cc" / "newer", 3, now - 10)
    newest = _file(disk / "ac" / "bb" / "newest", 4, now)
    assert br.trim(disk, 10) == (2, 12)
    assert not oldest.exists()
    assert not older.exists()
    assert newer.exists()
    assert newest.exists()


def test_a_file_gone_before_its_turn_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bazel's own collection (.bazelrc) may delete a file while the trim
    runs: one gone before its ``lstat`` is not counted, one gone between its
    ``lstat`` and its ``unlink`` frees its bytes without being counted as
    the trim's, and the trim goes on to the next."""
    disk = _root(tmp_path)["disk"]
    now = time.time()
    raced = _file(disk / "cas" / "aa" / "raced", 7, now - 30)
    older = _file(disk / "ac" / "bb" / "older", 5, now - 28)
    stolen = _file(disk / "cas" / "cc" / "stolen", 6, now - 25)
    newer = _file(disk / "cas" / "dd" / "newer", 3, now - 10)
    newest = _file(disk / "ac" / "bb" / "newest", 4, now)
    real = Path.lstat

    def lstat(self: Path) -> os.stat_result:
        if self == stolen:
            self.unlink()
        info = real(self)
        if self == raced:
            self.unlink()
        return info

    monkeypatch.setattr(Path, "lstat", lstat)
    assert br.trim(disk, 10) == (1, 5)
    assert not older.exists()
    assert newer.exists()
    assert newest.exists()


def test_a_store_under_its_bound_is_left_whole(tmp_path: Path) -> None:
    """A store that fits, to the byte, loses nothing, however old."""
    disk = _root(tmp_path)["disk"]
    files = [
        _file(disk / "cas" / "aa" / "one", 6, 1000.0),
        _file(disk / "ac" / "bb" / "two", 4, 2000.0),
    ]
    assert br.trim(disk, 10) == (0, 0)
    assert all(path.exists() for path in files)


def test_a_by_change_run_keeps_the_full_tiers_files(tmp_path: Path) -> None:
    """Files the last run did not read stay while the store is under
    DISK_BOUND_GB: the full rows' files outlive a by-change run."""
    disk = _root(tmp_path)["disk"]
    full = _file(disk / "cas" / "aa" / "full_row", 9, time.time() - 86400)
    read = _file(disk / "cas" / "bb" / "by_change", 9)
    assert br.DISK_BOUND_GB == 12
    assert br.cli(["trim"], root=tmp_path / "root") == 0
    assert full.exists()
    assert read.exists()


def test_the_trim_leaves_the_entries_folders(tmp_path: Path) -> None:
    """The folders it empties go, never ``ac/`` and ``cas/`` themselves, and
    never Bazel's own clean-up lock and temporary folder."""
    disk = _root(tmp_path)["disk"]
    _file(disk / "cas" / "aa" / "one", 3, 1000.0)
    _file(disk / "ac" / "bb" / "two", 3, 1000.0)
    lock = _file(disk / "gc" / "lock", 0, 1.0)
    temporary = _file(disk / "tmp" / "partial", 4, 1.0)
    assert br.trim(disk, 0) == (2, 6)
    assert (disk / "cas").is_dir()
    assert (disk / "ac").is_dir()
    assert not (disk / "cas" / "aa").exists()
    assert not (disk / "ac" / "bb").exists()
    assert lock.exists()
    assert temporary.exists()


def test_the_trim_never_touches_the_other_stores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The downloads are kept whatever their time: only Bazel's disk cache
    refreshes what it reads."""
    stores = _root(tmp_path)
    monkeypatch.setattr(br, "DISK_BOUND_GB", 0)
    kept = _file(stores["repository"] / "sha256" / "ab" / "file", 9, 1000.0)
    gone = _file(stores["disk"] / "cas" / "ab" / "entry", 9, 1000.0)
    assert br.cli(["trim"], root=tmp_path / "root") == 0
    assert kept.exists()
    assert not gone.exists()


def test_a_listing_is_each_files_path_and_size(tmp_path: Path) -> None:
    """Paths from the store; a store not there is empty."""
    store = _root(tmp_path)["disk"]
    _file(store / "cas" / "aa" / "one", 3)
    _file(store / "ac" / "bb" / "two", 0)
    assert br.listing(store) == {"cas/aa/one": 3, "ac/bb/two": 0}
    assert br.listing(tmp_path / "missing") == {}


def _changed(tmp_path: Path, capsys: pytest.CaptureFixture[str], marker: Path) -> str:
    """Return the answer `changed` prints last for the stores of `tmp_path`'s
    cache root."""
    capsys.readouterr()
    assert br.cli(["changed", str(marker)], root=tmp_path / "root") == 0
    return capsys.readouterr().out.splitlines()[-1]


def test_a_store_with_a_new_file_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """In either store, so the save holds it."""
    stores = _root(tmp_path)
    marker = tmp_path / "listing.json"
    for name, store in stores.items():
        _file(store / "kept", 1)
        assert br.cli(["list", str(marker)], root=tmp_path / "root") == 0
        assert _changed(tmp_path, capsys, marker) == "changed=false"
        _file(store / "sub" / "new", 1)
        assert _changed(tmp_path, capsys, marker) == "changed=true", name
        (store / "sub" / "new").unlink()


def test_a_store_that_only_lost_files_did_not(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A trimmed store saves nothing new: the entry restored still holds it."""
    stores = _root(tmp_path)
    _file(stores["disk"] / "cas" / "aa" / "old", 4)
    _file(stores["repository"] / "object", 4)
    marker = tmp_path / "listing.json"
    assert br.cli(["list", str(marker)], root=tmp_path / "root") == 0
    (stores["disk"] / "cas" / "aa" / "old").unlink()
    assert _changed(tmp_path, capsys, marker) == "changed=false"


def test_a_file_that_grew_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file rewritten in place, its size moved, is a change."""
    stores = _root(tmp_path)
    _file(stores["repository"] / "file", 4)
    marker = tmp_path / "listing.json"
    assert br.cli(["list", str(marker)], root=tmp_path / "root") == 0
    _file(stores["repository"] / "file", 5)
    assert _changed(tmp_path, capsys, marker) == "changed=true"


def test_the_stores_are_in_the_cache_root_sq_cache_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no root given, ``SQ_CACHE`` names it, as ``just`` exports it."""
    stores = _root(tmp_path)
    _file(stores["repository"] / "object", 4)
    monkeypatch.setenv("SQ_CACHE", str(tmp_path / "root"))
    marker = tmp_path / "listing.json"
    assert br.cli(["list", str(marker)]) == 0
    assert json.loads(marker.read_text())["repository"] == {"object": 4}


def test_no_cache_root_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without ``SQ_CACHE`` the stores are nowhere known: refused with a
    Fix: line, never read from the old folder under the home."""
    monkeypatch.delenv("SQ_CACHE", raising=False)
    assert br.cli(["list", str(tmp_path / "listing.json")]) == 1
    err = capsys.readouterr().err
    assert "SQ_CACHE" in err
    assert "Fix:" in err
    assert not (tmp_path / "listing.json").exists()


def test_an_unknown_command_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    """With the usage, as an argument error."""
    assert br.cli(["build"]) == 2
    assert "usage" in capsys.readouterr().err


def test_changed_names_the_files_it_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Before its answer, so a `true` says why: each store's path, and how."""
    stores = _root(tmp_path)
    _file(stores["repository"] / "file", 4)
    marker = tmp_path / "listing.json"
    assert br.cli(["list", str(marker)], root=tmp_path / "root") == 0
    _file(stores["disk"] / "ac" / "bb" / "new", 11)
    _file(stores["repository"] / "file", 5)
    capsys.readouterr()
    assert br.cli(["changed", str(marker)], root=tmp_path / "root") == 0
    assert capsys.readouterr().out.splitlines() == [
        "disk: 1 files added or resized:",
        "  disk/ac/bb/new: added, 11 bytes",
        "repository: 1 files added or resized:",
        "  repository/file: 4 bytes, now 5",
        "changed=true",
    ]


def test_changed_names_twenty_at_most(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The count is every file's; the names, the first 20 in order."""
    stores = _root(tmp_path)
    marker = tmp_path / "listing.json"
    assert br.cli(["list", str(marker)], root=tmp_path / "root") == 0
    for n in range(25):
        _file(stores["disk"] / "cas" / f"{n:02d}", 1)
    capsys.readouterr()
    assert br.cli(["changed", str(marker)], root=tmp_path / "root") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "disk: 25 files added or resized, the first 20:"
    assert out[1:21] == [f"  disk/cas/{n:02d}: added, 1 bytes" for n in range(20)]
    assert out[21:] == ["changed=true"]


def test_changed_names_twenty_a_store(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The disk cache's many files never hide the downloads' few: each store
    has its count and its own first 20."""
    stores = _root(tmp_path)
    marker = tmp_path / "listing.json"
    assert br.cli(["list", str(marker)], root=tmp_path / "root") == 0
    for n in range(30):
        _file(stores["disk"] / "cas" / f"{n:02d}", 1)
    _file(stores["repository"] / "sha256" / "ab", 3)
    capsys.readouterr()
    assert br.cli(["changed", str(marker)], root=tmp_path / "root") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "disk: 30 files added or resized, the first 20:"
    assert len([line for line in out if line.startswith("  disk/")]) == 20
    assert out[21:] == [
        "repository: 1 files added or resized:",
        "  repository/sha256/ab: added, 3 bytes",
        "changed=true",
    ]


def test_changed_with_nothing_new_says_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A count of none, then the answer."""
    stores = _root(tmp_path)
    _file(stores["disk"] / "cas" / "aa" / "kept", 3)
    marker = tmp_path / "listing.json"
    assert br.cli(["list", str(marker)], root=tmp_path / "root") == 0
    capsys.readouterr()
    assert br.cli(["changed", str(marker)], root=tmp_path / "root") == 0
    assert capsys.readouterr().out == "0 files added or resized\nchanged=false\n"


def _command_line(filters: str | None) -> dict[str, object]:
    """The canonical command line's event, with `filters` as
    ``--test_tag_filters`` when given (a .bazelrc's option is there too)."""
    options: list[dict[str, object]] = [
        {
            "combinedForm": "--sandbox_default_allow_network=false",
            "optionName": "sandbox_default_allow_network",
            "optionValue": "false",
            "source": ".bazelrc",
        }
    ]
    if filters is not None:
        options.append(
            {
                "combinedForm": f"--test_tag_filters={filters}",
                "optionName": "test_tag_filters",
                "optionValue": filters,
                "source": "command line options",
            }
        )
    key = {"structuredCommandLine": {"commandLineLabel": "canonical"}}
    return {
        "id": key,
        "structuredCommandLine": {
            "commandLineLabel": "canonical",
            "sections": [
                {"sectionLabel": "command", "chunkList": {"chunk": ["test"]}},
                {"sectionLabel": "command options", "optionList": {"option": options}},
            ],
        },
    }


def _configured(
    label: str, *, test: bool = True, tags: tuple[str, ...] = ()
) -> dict[str, object]:
    """A target's configured event, as Bazel 9.3.3 writes it."""
    configured: dict[str, object] = {
        "targetKind": "sh_test rule" if test else "cc_binary rule"
    }
    if test:
        configured["testSize"] = "SMALL"
    if tags:
        configured["tag"] = list(tags)
    return {"id": {"targetConfigured": {"label": label}}, "configured": configured}


def _skipped(label: str) -> dict[str, object]:
    """An incompatible target's completion, as Bazel 9.3.3 writes it."""
    key = {"label": label, "configuration": CONFIGURATION}
    return {
        "id": {"targetCompleted": key},
        "aborted": {
            "reason": "SKIPPED",
            "description": f"Target {label} build was skipped.",
        },
    }


SKIP_LIST = """\
# The tests a Linux run skips as incompatible, a section a row.
[change]
//engine/module:module_shape_test  the Mach-O bundle's shape
//engine/src/raw:test_raw_flags_dev_test  libc++'s hardening mode

[release]
//engine/other:x_test  another row's
"""


def _expected(tmp_path: Path, text: str = SKIP_LIST) -> Path:
    """Write a list of the expected skips."""
    path = tmp_path / "skipped_on_linux.txt"
    path.write_text(text)
    return path


SHAPE = "//engine/module:module_shape_test"
RAW = "//engine/src/raw:test_raw_flags_dev_test"


def _skip_check(tmp_path: Path, *events: dict[str, object]) -> list[str]:
    """Run ``skipped`` on `events` with the row `change`; return its argv."""
    bep = _bep(tmp_path, _command_line("-full"), *events)
    return [
        "skipped",
        str(bep),
        "--expected",
        str(_expected(tmp_path)),
        "--row",
        "change",
    ]


def test_skipped_reads_the_incompatible_tests(tmp_path: Path) -> None:
    """A test skipped as incompatible; not one the tag filter left out,
    not a target that is no test."""
    bep = _bep(
        tmp_path,
        _command_line("-full"),
        _configured(SHAPE),
        _configured("//engine/x:full_test", tags=("full",)),
        _configured("//engine/bench:bench_buffer", test=False),
        _configured("//tests:ran_test"),
        _skipped(SHAPE),
        _skipped("//engine/x:full_test"),
        _skipped("//engine/bench:bench_buffer"),
        _attempt("//tests:ran_test"),
        _summary("//tests:ran_test"),
    )
    assert br.skipped(bep) == [SHAPE]


def test_skipped_follows_bazels_tag_filters(tmp_path: Path) -> None:
    """A filter's excluded tag leaves a test out; a wanted tag keeps only its
    tests; no filter keeps every test."""
    events = (
        _configured("//a:plain_test"),
        _configured("//a:ext_test", tags=("external",)),
        _skipped("//a:plain_test"),
        _skipped("//a:ext_test"),
    )
    none = tmp_path / "none"
    none.mkdir()
    assert br.skipped(_bep(none, _command_line(None), *events)) == [
        "//a:plain_test",
        "//a:ext_test",
    ]
    wanted = tmp_path / "wanted"
    wanted.mkdir()
    assert br.skipped(_bep(wanted, _command_line("external"), *events)) == [
        "//a:ext_test"
    ]
    out = tmp_path / "out"
    out.mkdir()
    assert br.skipped(_bep(out, _command_line("-full,-external"), *events)) == [
        "//a:plain_test"
    ]


def test_the_expected_skips_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every listed test skipped, and none other."""
    argv = _skip_check(
        tmp_path,
        _configured(SHAPE),
        _configured(RAW),
        _skipped(SHAPE),
        _skipped(RAW),
    )
    assert br.cli(argv) == 0
    assert "2 tests skipped, as the row change lists" in capsys.readouterr().out


def test_an_unexpected_skip_fails_naming_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A test skipped as incompatible that the row does not list: a check
    lost on Linux."""
    other = "//engine/new:lost_test"
    argv = _skip_check(
        tmp_path,
        _configured(SHAPE),
        _configured(RAW),
        _configured(other),
        _skipped(SHAPE),
        _skipped(RAW),
        _skipped(other),
    )
    assert br.cli(argv) == 1
    err = capsys.readouterr().err
    assert f"skipped, not listed: {other}" in err
    assert "Fix:" in err


def test_a_listed_test_that_ran_fails_naming_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The list says more than the run: its line is out of date."""
    argv = _skip_check(
        tmp_path,
        _configured(SHAPE),
        _configured(RAW),
        _skipped(SHAPE),
        _attempt(RAW),
        _summary(RAW),
    )
    assert br.cli(argv) == 1
    err = capsys.readouterr().err
    assert f"listed, not skipped: {RAW} (it was tested)" in err
    assert "Fix:" in err


def test_a_listed_test_the_run_never_named_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A target renamed or gone leaves its line behind."""
    argv = _skip_check(tmp_path, _configured(SHAPE), _skipped(SHAPE))
    assert br.cli(argv) == 1
    assert f"listed, not skipped: {RAW} (not in the run)" in capsys.readouterr().err


def test_the_expected_skips_are_one_row(tmp_path: Path) -> None:
    """Each section a row; the lines of other rows are not this one's."""
    path = _expected(tmp_path)
    assert br.expected(path, "change") == {
        SHAPE: "the Mach-O bundle's shape",
        RAW: "libc++'s hardening mode",
    }
    assert br.expected(path, "release") == {"//engine/other:x_test": "another row's"}


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("[change]\n//a:b_test\n", "no reason"),
        ("[change]\n//a:b_test  one\n//a:b_test  two\n", "twice"),
        ("//a:b_test  before any row\n", "before any [row]"),
        ("[change]\na:b_test  not a label\n", "not a label"),
        ("[release]\n//a:b_test  r\n", "no [change]"),
        ("[change]\n//a:b_test  r\n[change]\n//a:c_test  s\n", "[change] twice"),
    ],
)
def test_a_skip_list_written_wrong_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str, said: str
) -> None:
    """With the line, and a Fix:, never a check of a list read wrong."""
    path = _expected(tmp_path, text)
    with pytest.raises(ValueError, match=re.escape(said)):
        br.expected(path, "change")
    bep = _bep(tmp_path, _command_line("-full"))
    argv = ["skipped", str(bep), "--expected", str(path), "--row", "change"]
    assert br.cli(argv) == 1
    err = capsys.readouterr().err
    assert said in err
    assert "Fix:" in err


def test_the_skip_check_on_a_build_event_file_not_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Said plainly, as `tested` says it."""
    argv = [
        "skipped",
        str(tmp_path / "bep.json"),
        "--expected",
        str(_expected(tmp_path)),
        "--row",
        "change",
    ]
    assert br.cli(argv) == 1
    assert "was not written" in capsys.readouterr().err


REPO = Path(__file__).resolve().parents[2]


def test_linuxs_skip_list_names_each_by_change_skip_with_its_reason() -> None:
    """The file bazel.yml checks: part 4's six less the debug map's test,
    which is `full` (part 5, task 1), 89 of part 5's task 4: the flags
    tests of the three flavours built on macOS alone (tysan, fuzzing,
    coverage: 28 each, 29 with its refusal) and the five flavours'
    refusals under Xcode's clang, and 8 of task 5: the canaries of tsan
    (full.sh's row) and tysan, TypeSanitizer's hook and its three tests,
    and the canaries and groups read in the two macOS flavours, and 3 of
    task 6: bench_hardening's flags tests (libc++'s) and the groups read
    for macOS's leaks; the leaks tests themselves are `full`, so the
    by-change run's tag filter leaves them out; and 28 of task 9: the
    flags tests of mutate, Mull's flavour, macOS's alone (29 with its
    refusal); Mull's own tests are `full`, and its pins test runs
    everywhere; and 5 of part 6's task 4: clang-tidy on the units of
    libc++'s hardening modes (their library, their benchmark and raw's
    test of them), macOS's alone; and 51 of part 6's task 5:
    include-what-you-use on each unit with a clang-tidy test, macOS's
    alone, as today's `systems=macos`; and part 8's Windows probe (its
    shell, its program's machine type, its relink, MSVC's
    environment) and part 8a's task 4 (MSVC's flags a flavour, its
    refusals, the leak check's canary), Windows' alone; and 2 of part 7's
    task 14: expect_gap.sh's own cases, macOS's, where the gap check runs;
    and 1 of part 5 of the build loop: the SQL runner's paths test,
    macOS's alone (Apple clang); and 2 of G2's task 2: include-what-you-use
    on the session library's two units, macOS's alone, and 13 of G2's later
    tasks, the memory group's, the rest of the session library's and the
    bindings' inputs and session units, the same; and 2 of #115's part 4:
    include-what-you-use on a file's facts' library and test, the same;
    3 of G3's task 2: include-what-you-use on the step contract's two
    units and its test, the same; 3 of G3's task 3: on the compositor's
    two units and its test, the same; 4 of G3's task 4: on the
    compositor's apply and passes units and their tests, the same; and 1 of
    G3's task 5: on the bindings' steps unit, the same; and 2 of G3's task 7:
    on the built-in steps' scale unit and its test, the same; and 2 of G3
    Part 2's task 3: on the compositor's levels unit and its test, the
    same; and 2 of G3 Part 3: on the bindings' settings unit and the
    compositor's runs test, the same; and 2 of G3 Part 4: on the compositor's
    diagnosis unit and its test, the same; and 2 of #126: on the bindings'
    interrupt unit and the memory group's stack unit, the same; and 2 of G4:
    on the hand-overs' matrix unit and its test, the same, and 1 of the
    query library, the same, and 1 of the bindings' hand-over unit, the
    same, and 3 of a model's settings: on their unit, its test and the
    bindings' models unit, the same, and 2 of the hand-overs' reader unit
    and its test, the same, and 1 of the bindings' frames unit, the same,
    and 3 of the predictions: on their unit, the feed tables' unit and
    their test, the same, and 4 of predicting in batches: on the bindings'
    answers and predict units, the rows' numbers' unit and its test, the
    same; DuckDB's flags tests run on Linux since its task 6."""
    found = br.expected(REPO / "engine" / "bazel" / "skipped_on_linux.txt", "change")
    before = [
        "//engine/bench:hardening_modes_flags_dev_test",
        "//engine/bench:hardening_modes_flags_release_test",
        "//engine/module:module_shape_test",
        "//engine/src/raw:test_raw_flags_dev_test",
        "//engine/src/raw:test_raw_flags_release_test",
    ]
    sanitizers = [
        "//engine/bazel/tests:canaries_test_fuzzing",
        "//engine/bazel/tests:canaries_test_tysan",
        "//engine/bazel/tests:crash_out_of_tysan_test",
        "//engine/bazel/tests:hook_loaded_test",
        "//engine/tests/canary:tsan",
        "//engine/tests/canary:tysan",
        "//engine/tests/tysan:tysan_hook_exceptions",
        "//engine/tests/tysan:tysan_hook_needed",
        "//engine/tests/tysan:expect_gap_closed_test",
        "//engine/tests/tysan:expect_gap_without_report_test",
    ]
    leaks_and_benchmarks = [
        "//engine/bazel/tests:crash_out_of_leaks_test",
        "//engine/bench:bench_hardening_built_profile_test",
        "//engine/bench:bench_hardening_built_release_test",
        "//engine/bench:bench_hardening_flags_profile_test",
        "//engine/bench:bench_hardening_flags_release_test",
    ]
    assert set(before) <= set(found)
    assert set(sanitizers) <= set(found)
    assert set(leaks_and_benchmarks) <= set(found)
    windows = [
        "//engine/bazel/toolchain/probe:msvc_env_test",
        "//engine/bazel/toolchain/probe/windows:machine_test",
        "//engine/bazel/toolchain/probe/windows:relink_test",
        "//engine/bazel/toolchain/probe/windows:shell_test",
        "//engine/bazel/tests:lsan_needs_clang_test",
        "//engine/bazel/tests:tsan_needs_clang_test",
        "//engine/bazel/tests:pdb_of_core_test",
        "//engine/bazel/tests:pdb_of_crash_test",
        "//engine/tests/canary:msvc_leak",
    ] + [
        f"//engine/bazel/tests:msvc_{flavour}_{kind}"
        for flavour in ("dev", "debug", "release", "profile")
        for kind in (
            "ours",
            "ours_program",
            "ours_raw",
            "catch2",
            "cpptrace",
            "rapidcheck",
            "lines",
        )
    ]
    assert set(windows) <= set(found)
    tidy = [
        "//engine/bench:bench_hardening_tidy_bench_hardening",
        "//engine/bench:hardening_modes_tidy_hardening_extensive",
        "//engine/bench:hardening_modes_tidy_hardening_fast",
        "//engine/bench:hardening_modes_tidy_hardening_none",
        "//engine/src/raw:test_raw_tidy_test_hardening_modes",
    ]
    assert sorted(label for label in found if "_tidy_" in label) == tidy
    includes = [label for label in found if "_includes_" in label]
    assert len(includes) == 180
    assert {label.replace("_includes_", "_tidy_") for label in includes} >= set(tidy)
    assert all("include-what-you-use" in found[label] for label in includes)
    assert not [label for label in found if ":leaks_" in label]
    # Dev's leak check runs on Linux: its canary is never a skip there.
    assert "//engine/tests/canary:lsan" not in found
    duckdb = [
        label for label in found if label.startswith("//engine/bazel/duckdb/tests:")
    ]
    assert duckdb == ["//engine/bazel/duckdb/tests:runner_paths_test"]
    flavours = sorted(
        set(found)
        - set(duckdb)
        - set(before)
        - set(sanitizers)
        - set(leaks_and_benchmarks)
        - set(windows)
        - set(tidy)
        - set(includes)
    )
    assert len(flavours) == 117
    for flavour in ("tysan", "fuzzing", "coverage", "mutate"):
        named = [
            label
            for label in flavours
            if f":{flavour}_" in label or f"_{flavour}" in label
        ]
        assert len(named) == 29, (flavour, named)
    refusals = [label for label in flavours if label.endswith("_needs_llvm_test")]
    assert sorted(refusals) == [
        f"//engine/bazel/tests:{flavour}_needs_llvm_test"
        for flavour in ("coverage", "fuzzing", "lsan", "mutate", "tysan")
    ]
    assert all(label.startswith("//engine/bazel/tests:") for label in flavours)
    assert all(found.values())


QUERY_STAND_IN = """#!{python}
import json, pathlib, sys
here = pathlib.Path(__file__).parent
with open(here / "calls.jsonl", "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
for line in (here / "answer").read_text().splitlines():
    label, tags = (line.split(" ") + [""])[:2]
    attribute = [{{"name": "tags", "stringListValue": tags.split(",")}}]
    rule = {{"name": label, "ruleClass": "py_test", "attribute": attribute}}
    print(json.dumps({{"type": "RULE", "rule": rule}}))
"""


@pytest.fixture
def query(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in Bazel answering every query with its file ``answer``: one
    target a line, its label and its tags."""
    folder = tmp_path / "bazel"
    folder.mkdir()
    program = folder / "bazel"
    program.write_text(QUERY_STAND_IN.format(python=sys.executable))
    program.chmod(0o755)
    (folder / "answer").write_text(
        "//tests:a_test\n//tests:format check,check_format\n"
        "//engine/src/raw:raw_test\n//tests:a_test_py313 full\n"
    )
    monkeypatch.setenv("SQ_BAZEL", str(program))
    return folder


def test_select_writes_the_labels_of_the_types_named(
    tmp_path: Path, query: Path
) -> None:
    """The runner's own query, once, of the named types' union: one label a
    line for --target_pattern_file, and each type's labels beside it."""
    out = tmp_path / "targets.txt"
    assert br.cli(["select", str(out), "test:python", "check:format"]) == 0
    assert out.read_text() == "//tests:a_test\n//tests:format\n"
    assert json.loads(out.with_suffix(".json").read_text()) == {
        "test:python": ["//tests:a_test"],
        "check:format": ["//tests:format"],
    }
    assert len((query / "calls.jsonl").read_text().splitlines()) == 1


@pytest.mark.parametrize("named", ["test:nothing", "python", "test:sanitize"])
def test_select_refuses_a_type_it_does_not_know(
    tmp_path: Path, query: Path, capsys: pytest.CaptureFixture[str], named: str
) -> None:
    """Not a task:type of _bazel.SELECTIONS: refused before any query, with
    its Fix, and no file written."""
    out = tmp_path / "targets.txt"
    assert br.cli(["select", str(out), "test:python", named]) == 2
    assert f"{named} is not a Bazel type" in capsys.readouterr().err
    assert not out.exists()
    assert not (query / "calls.jsonl").exists()


def test_select_fails_on_a_type_that_names_no_test(
    tmp_path: Path, query: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A run would be green for doing nothing: it fails, with its Fix."""
    (query / "answer").write_text("//tests:a_test\n")
    out = tmp_path / "targets.txt"
    assert br.cli(["select", str(out), "test:python", "check:format"]) == 1
    err = capsys.readouterr().err
    assert "check:format: Bazel's query names no test" in err
    assert "Fix:" in err
    assert not out.exists()


def _table(tmp_path: Path, *args: str) -> list[dict[str, object]]:
    """Run ``table`` and return the rows it wrote."""
    out = tmp_path / "tested" / "bazel-linux-x64-tested.json"
    assert br.cli(["table", str(out), "--place", "linux-x64", *args]) == 0
    rows: list[dict[str, object]] = json.loads(out.read_text())
    return rows


def test_the_table_has_a_row_a_type_selected(tmp_path: Path) -> None:
    """Each type's labels, read back from the run's events."""
    one, two = "//tests:a_test", "//engine/src/raw:raw_test"
    bep = _bep(
        tmp_path,
        _attempt(one),
        _summary(one),
        _attempt(two, "FAILED"),
        _summary(two, "FAILED"),
    )
    selected = tmp_path / "targets.json"
    selected.write_text(json.dumps({"test:python": [one], "test:engine": [two]}))
    rows = _table(tmp_path, "--events", str(bep), "--selected", str(selected))
    assert rows == [
        {
            "name": "linux-x64 test python",
            "said": "passed: 1 ran, 0 cached",
            "code": 0,
            "seconds": None,
        },
        {
            "name": "linux-x64 test engine",
            "said": "failed: 1 of 1 tests",
            "code": 1,
            "seconds": None,
        },
    ]


def test_the_table_of_every_test_is_one_row(tmp_path: Path) -> None:
    """//...: no selection, one row of every test the events name, the wheel's
    beside it when its events are given."""
    one, two = "//tests:a_test", "//engine/wheel:wheel_test"
    bep = _bep(tmp_path, _attempt(one, local=True), _summary(one))
    wheel = tmp_path / "wheel"
    wheel.mkdir()
    bep_wheel = _bep(wheel, _attempt(two), _summary(two))
    rows = _table(tmp_path, "--events", str(bep), "--wheel", str(bep_wheel))
    assert [(r["name"], r["said"], r["code"]) for r in rows] == [
        ("linux-x64 by change", "passed: 0 ran, 1 cached", 0),
        ("linux-x64 wheel", "passed: 1 ran, 0 cached", 0),
    ]


def test_the_table_of_events_never_written_fails(tmp_path: Path) -> None:
    """Bazel stopped before testing: no row passes."""
    selected = tmp_path / "targets.json"
    selected.write_text(json.dumps({"test:python": ["//tests:a_test"]}))
    rows = _table(
        tmp_path,
        "--events",
        str(tmp_path / "bep.json"),
        "--selected",
        str(selected),
        "--wheel",
        str(tmp_path / "bep-wheel.json"),
    )
    assert [(r["name"], r["code"]) for r in rows] == [
        ("linux-x64 test python", 1),
        ("linux-x64 wheel", 1),
    ]


def test_the_table_of_the_full_tier_is_a_row_a_row(tmp_path: Path) -> None:
    """Each row of full.sh by its events, a row never written failed."""
    full = tmp_path / "full"
    full.mkdir()
    label = "//tests:a_test"
    (full / "dev.json").write_text(
        _bep(tmp_path, _attempt(label), _summary(label)).read_text()
    )
    rows = _table(tmp_path, "--full", str(full), "dev", "tsan")
    assert [(r["name"], r["said"], r["code"]) for r in rows] == [
        ("linux-x64 row dev", "passed: 1 ran, 0 cached", 0),
        ("linux-x64 row tsan", "failed: no test ran here, 0 skipped (incompatible)", 1),
    ]


@pytest.mark.parametrize(
    ("place", "system"),
    [
        ("macos-arm64", "macos"),
        ("linux-x64", "linux"),
        ("linux-arm64", "linux"),
        ("windows-x64", "windows"),
        ("windows-arm64", "windows"),
    ],
)
def test_each_place_reads_the_skip_list_of_its_system(place: str, system: str) -> None:
    """One list a system, named by the place's first word: macOS's own
    since part 7b's task 11, beside Linux's and Windows'."""
    assert br.skip_list(place) == REPO / "engine" / "bazel" / f"skipped_on_{system}.txt"


@pytest.mark.parametrize("place", ["solaris-x64", "macos", "linux-x86", ""])
def test_a_place_of_no_known_system_has_no_skip_list(place: str) -> None:
    """Never a guess at a list: the place is named, with its Fix."""
    with pytest.raises(ValueError, match="no skip list"):
        br.skip_list(place)


def test_the_skip_check_reads_the_list_of_the_place(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`--place` reads the list of the place's system under the checkout:
    on macOS, skipped_on_macos.txt."""
    lists = tmp_path / "checkout" / "engine" / "bazel"
    lists.mkdir(parents=True)
    (lists / "skipped_on_macos.txt").write_text(f"[change]\n{SHAPE}  macOS's list\n")
    (lists / "skipped_on_linux.txt").write_text(SKIP_LIST)
    monkeypatch.setattr(br, "ROOT", tmp_path / "checkout")
    bep = _bep(tmp_path, _command_line("-full"), _configured(SHAPE), _skipped(SHAPE))
    argv = ["skipped", str(bep), "--place", "macos-arm64", "--row", "change"]
    assert br.cli(argv) == 0
    assert f"{SHAPE} skipped: macOS's list" in capsys.readouterr().out
    argv[3] = "linux-x64"
    assert br.cli(argv) == 1
    assert f"listed, not skipped: {RAW}" in capsys.readouterr().err


@pytest.mark.parametrize(
    "given",
    [
        [],
        ["--place", "macos-arm64", "--expected", "x.txt"],
    ],
)
def test_the_skip_check_takes_a_place_or_a_list(
    tmp_path: Path, given: list[str]
) -> None:
    """One of them: never two lists, never none."""
    bep = _bep(tmp_path, _command_line("-full"))
    assert br.cli(["skipped", str(bep), *given, "--row", "change"]) == 2


def test_the_skip_check_of_an_unknown_place_fails_with_a_fix(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A place no list is for is said, not read as Linux's."""
    bep = _bep(tmp_path, _command_line("-full"))
    argv = ["skipped", str(bep), "--place", "solaris-x64", "--row", "change"]
    assert br.cli(argv) == 1
    err = capsys.readouterr().err
    assert "no skip list" in err
    assert "Fix:" in err


def test_macoss_skip_list_has_a_section_a_row_and_skips_no_macos_test() -> None:
    """The file a macOS run checks (part 7b's task 11): [change] and one
    section a row of full.sh's macOS rows; every row skips the tests of
    Linux and Windows alone (MSVC's flags and lines rows, its probes,
    OpenBLAS's records, the ELF module, Linux's sandbox), and none of
    macOS's own: the Mach-O module's shape, include-what-you-use, libc++'s
    hardening modes."""
    path = REPO / "engine" / "bazel" / "skipped_on_macos.txt"
    rows = [
        "dev",
        "release",
        "llvm-dev",
        "tsan",
        "lsan",
        "tysan",
        "sanitized-sql",
        "fuzzing",
        "mutate",
        "coverage",
        "python-coverage",
    ]
    sections = [
        line[1:-1] for line in path.read_text().splitlines() if line.startswith("[")
    ]
    assert sections == ["change", *rows]
    change = br.expected(path, "change")
    elsewhere = [
        "//engine/bazel/blas:openblas_records_test",
        "//engine/bazel/tests:sandbox_test",
        "//engine/bazel/toolchain/probe/windows:shell_test",
        "//engine/bazel/toolchain/probe:conda_config_test",
        "//engine/bazel/toolchain/probe:msvc_env_test",
        "//engine/module:module_linux_test",
    ] + [
        f"//engine/bazel/tests:msvc_{flavour}_{kind}"
        for flavour in ("dev", "debug", "release", "profile")
        for kind in ("ours", "ours_program", "ours_raw", "lines")
    ]
    assert set(elsewhere) <= set(change)
    for row in ("dev", "release", "tsan", "lsan", "tysan", "mutate"):
        assert "//engine/bazel/tests:msvc_dev_ours" in br.expected(path, row), row
    for row in rows:
        found = br.expected(path, row) if row != "change" else change
        assert not [
            label
            for label in found
            if "_includes_" in label
            or "hardening" in label
            or label == "//engine/module:module_shape_test"
        ], row
        assert all(found.values()), row
