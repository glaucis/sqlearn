"""What a run of ``bazel.yml`` reads of itself: its tests and its cache."""

import json
import os
import stat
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


def _home(tmp_path: Path) -> dict[str, Path]:
    """Make the three stores of a runner's home under `tmp_path`, empty."""
    cache = tmp_path / "home" / ".cache" / "sqlearn"
    stores = {
        "disk": cache / "bazel-disk-cache",
        "repository": cache / "bazel-repository-cache" / "content_addressable",
        "ccache": cache / "duckdb-ccache",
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


def test_prune_keeps_what_the_run_touched(tmp_path: Path) -> None:
    """Bazel refreshes a disk-cache entry's time when it reads it, so what is
    older than the marker was neither read nor written by the run."""
    disk = _home(tmp_path)["disk"]
    since = time.time() - 100
    old = _file(disk / "cas" / "aa" / "old", 7, since - 50)
    old_ac = _file(disk / "ac" / "bb" / "old", 3, since - 1)
    read = _file(disk / "cas" / "cc" / "read", 5, since)
    new = _file(disk / "ac" / "bb" / "new", 11)
    assert br.prune(disk, since) == (2, 10)
    assert not old.exists()
    assert not old_ac.exists()
    assert read.exists()
    assert new.exists()
    assert not (disk / "cas" / "aa").exists()
    assert (disk / "ac" / "bb").is_dir()


def test_prune_leaves_bazels_own_files(tmp_path: Path) -> None:
    """Its clean-up's lock and its temporary folder are not entries."""
    disk = _home(tmp_path)["disk"]
    since = time.time()
    lock = _file(disk / "gc" / "lock", 0, since - 1000)
    temporary = _file(disk / "tmp" / "partial", 4, since - 1000)
    assert br.prune(disk, since) == (0, 0)
    assert lock.exists()
    assert temporary.exists()


def test_prune_never_touches_the_other_stores(tmp_path: Path) -> None:
    """The downloads and DuckDB's ccache are kept whatever their time: only
    Bazel's disk cache refreshes what it reads."""
    stores = _home(tmp_path)
    marker = tmp_path / "listing.json"
    assert br.cli(["list", str(marker)], home=tmp_path / "home") == 0
    when = marker.stat().st_mtime - 1000
    kept = [
        _file(stores["repository"] / "sha256" / "ab" / "file", 9, when),
        _file(stores["ccache"] / "0" / "1" / "object", 9, when),
    ]
    gone = _file(stores["disk"] / "cas" / "ab" / "entry", 9, when)
    assert br.cli(["prune", str(marker)], home=tmp_path / "home") == 0
    assert all(path.exists() for path in kept)
    assert not gone.exists()


def test_a_listing_is_each_files_path_and_size(tmp_path: Path) -> None:
    """Paths from the store; a store not there is empty."""
    store = _home(tmp_path)["disk"]
    _file(store / "cas" / "aa" / "one", 3)
    _file(store / "ac" / "bb" / "two", 0)
    assert br.listing(store) == {"cas/aa/one": 3, "ac/bb/two": 0}
    assert br.listing(tmp_path / "missing") == {}


def _changed(tmp_path: Path, capsys: pytest.CaptureFixture[str], marker: Path) -> str:
    """Return what `changed` prints for the stores of `tmp_path`'s home."""
    capsys.readouterr()
    assert br.cli(["changed", str(marker)], home=tmp_path / "home") == 0
    return capsys.readouterr().out


def test_a_store_with_a_new_file_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """In any of the three stores, so the save holds it."""
    stores = _home(tmp_path)
    marker = tmp_path / "listing.json"
    for name, store in stores.items():
        _file(store / "kept", 1)
        assert br.cli(["list", str(marker)], home=tmp_path / "home") == 0
        assert _changed(tmp_path, capsys, marker) == "changed=false\n"
        _file(store / "sub" / "new", 1)
        assert _changed(tmp_path, capsys, marker) == "changed=true\n", name
        (store / "sub" / "new").unlink()


def test_a_store_that_only_lost_files_did_not(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A pruned store saves nothing new: the entry restored still holds it."""
    stores = _home(tmp_path)
    _file(stores["disk"] / "cas" / "aa" / "old", 4)
    _file(stores["ccache"] / "object", 4)
    marker = tmp_path / "listing.json"
    assert br.cli(["list", str(marker)], home=tmp_path / "home") == 0
    (stores["disk"] / "cas" / "aa" / "old").unlink()
    assert _changed(tmp_path, capsys, marker) == "changed=false\n"


def test_a_file_that_grew_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ccache rewrites its statistics and manifests in place."""
    stores = _home(tmp_path)
    _file(stores["ccache"] / "stats", 4)
    marker = tmp_path / "listing.json"
    assert br.cli(["list", str(marker)], home=tmp_path / "home") == 0
    _file(stores["ccache"] / "stats", 5)
    assert _changed(tmp_path, capsys, marker) == "changed=true\n"


def test_ported_files_from_labels(tmp_path: Path) -> None:
    """Each target's file, the tiers' and versions' twins one file."""
    bazel = tmp_path / "tools" / "bin" / "bazel"
    bazel.parent.mkdir(parents=True)
    bazel.write_text(
        "#!/bin/sh\n"
        '[ "$1 $2" = "query kind(py_test, //tests/...)" ] || exit 3\n'
        "echo //tests/validation:test__load\n"
        "echo //tests/engine:test_steady_memory_slow\n"
        "echo //tests:test_environment_py313\n"
        "echo //tests/validation:test__load_py314\n"
    )
    bazel.chmod(bazel.stat().st_mode | stat.S_IXUSR)
    assert br.ported(tmp_path) == [
        "tests/engine/test_steady_memory.py",
        "tests/test_environment.py",
        "tests/validation/test__load.py",
    ]


def test_ported_fails_when_bazel_does(tmp_path: Path) -> None:
    """No list is no test run, never an empty green one."""
    bazel = tmp_path / "tools" / "bin" / "bazel"
    bazel.parent.mkdir(parents=True)
    bazel.write_text("#!/bin/sh\necho //tests:test_a\nexit 7\n")
    bazel.chmod(bazel.stat().st_mode | stat.S_IXUSR)
    with pytest.raises(RuntimeError, match="Fix:"):
        br.ported(tmp_path)


def test_an_unknown_command_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    """With the usage, as an argument error."""
    assert br.cli(["build"]) == 2
    assert "usage" in capsys.readouterr().err
