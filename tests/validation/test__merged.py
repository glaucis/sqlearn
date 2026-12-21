"""The clean after a merge into ``main``: ``just clean merged``."""

import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from validation import _linux_vm, _merged, _passes, _stores, _windows_vm

EVERY = ("macos", "linux-arm64", "windows-arm64")

REAL_MEASURE = _merged.measure
"""The real sizes, before a fixture fakes them."""


@pytest.fixture
def gitenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """git reads a configuration of the test's alone, never the user's."""
    config = tmp_path / "gitconfig"
    config.write_text(
        "[user]\n\tname = t\n\temail = t@t\n"
        "[init]\n\tdefaultBranch = main\n"
        "[commit]\n\tgpgsign = false\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "0")
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)


def git(cwd: Path, *args: str) -> str:
    """Run git in `cwd` and return its output, failing the test on an error."""
    done = subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def checkout(tmp_path: Path, passed: tuple[str, ...] = EVERY) -> Path:
    """A checkout on ``main`` with one commit, its tree passed on
    `passed`."""
    root = tmp_path / "root"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.txt").write_text("one\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "start")
    tree = _passes.working_tree(root)
    for platform in passed:
        _passes.record(root, tree, platform)
    return root


class Parts(NamedTuple):
    """What the faked parts ran, in order, and the code each machine gives."""

    order: list[str]
    codes: dict[str, int]


@pytest.fixture
def parts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Parts:
    """Each part of the clean faked, writing its name in order; the sizes
    fixed, the Mac's cache root under `tmp_path`."""
    order: list[str] = []
    codes = {"linux": 0, "windows": 0}

    def mac(root: Path, checkout: Path, **_: object) -> list[Path]:
        order.append("mac")
        return [root / "bazel-disk"]

    def linux(root: Path, *, dry: bool = False) -> int:
        if not dry:
            order.append("linux")
        return codes["linux"]

    def windows(root: Path, *, dry: bool = False) -> int:
        if not dry:
            order.append("windows")
        return codes["windows"]

    sizes = iter(
        [
            {"The Mac's cache root": 35 * 10**9, "The Linux cache volume": 39 * 10**9},
            {"The Mac's cache root": 22 * 10**9, "The Linux cache volume": 18 * 10**9},
        ]
    )
    monkeypatch.setattr(_stores, "cache_root_of", lambda _: tmp_path / "cache")
    monkeypatch.setattr(_stores, "empty_disk_cache", mac)
    monkeypatch.setattr(_linux_vm, "empty_inside", linux)
    monkeypatch.setattr(_windows_vm, "empty_and_compact", windows)
    monkeypatch.setattr(_merged, "measure", lambda _: next(sizes))
    return Parts(order, codes)


def test_clean_merged_runs_mac_then_linux_then_windows(
    tmp_path: Path, gitenv: None, parts: Parts, capsys: pytest.CaptureFixture[str]
) -> None:
    """On ``main``, its tree passed on the three machines: the Mac's disk
    cache emptied, then the Linux machine's, then Windows', and a table of
    each store's size before, after and freed."""
    root = checkout(tmp_path)
    assert _merged.clean_merged(root) == 0
    assert parts.order == ["mac", "linux", "windows"]
    out = capsys.readouterr().out
    assert "The Mac's cache root" in out
    line = next(x for x in out.splitlines() if x.startswith("The Mac's cache root"))
    assert line.split()[-3:] == ["35.0", "22.0", "13.0"]
    assert out.splitlines()[-1].split()[-1] == "34.0"


def test_clean_merged_refuses_off_main(
    tmp_path: Path, gitenv: None, parts: Parts, capsys: pytest.CaptureFixture[str]
) -> None:
    """On another branch: refused, ``Fix: git switch main``, nothing run."""
    root = checkout(tmp_path)
    git(root, "switch", "-q", "-c", "work")
    assert _merged.clean_merged(root) == _merged.REFUSED
    assert parts.order == []
    assert "Fix: git switch main" in capsys.readouterr().err


def test_clean_merged_refuses_a_detached_head(
    tmp_path: Path, gitenv: None, parts: Parts, capsys: pytest.CaptureFixture[str]
) -> None:
    """A detached HEAD is on no branch: refused as off ``main``."""
    root = checkout(tmp_path)
    git(root, "switch", "-q", "--detach")
    assert _merged.clean_merged(root) == _merged.REFUSED
    assert parts.order == []


def test_clean_merged_refuses_uncommitted_work(
    tmp_path: Path, gitenv: None, parts: Parts, capsys: pytest.CaptureFixture[str]
) -> None:
    """Working files that differ from ``main``'s commit are not ``main``'s
    build, even when they passed: refused, nothing run."""
    root = checkout(tmp_path)
    (root / "a.txt").write_text("two\n")
    _passes.record(root, _passes.working_tree(root), "macos")
    for platform in EVERY[1:]:
        _passes.record(root, _passes.working_tree(root), platform)
    assert _merged.clean_merged(root) == _merged.REFUSED
    assert parts.order == []
    assert "Fix: " in capsys.readouterr().err


def test_clean_merged_refuses_a_tree_not_passed_everywhere(
    tmp_path: Path, gitenv: None, parts: Parts, capsys: pytest.CaptureFixture[str]
) -> None:
    """Passed on macOS and Linux alone: refused, ``Fix: just loop``, and
    the platform missing named."""
    root = checkout(tmp_path, passed=EVERY[:2])
    assert _merged.clean_merged(root) == _merged.REFUSED
    assert parts.order == []
    err = capsys.readouterr().err
    assert "Fix: just loop" in err
    assert "windows-arm64" in err


def test_clean_merged_goes_on_when_a_machine_is_down(
    tmp_path: Path,
    gitenv: None,
    parts: Parts,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The Linux machine down: Windows still runs, the summary names Linux
    as not cleaned, and the exit is 1."""
    root = checkout(tmp_path)
    parts.codes["linux"] = _linux_vm.MACHINE_DOWN
    assert _merged.clean_merged(root) == 1
    assert parts.order == ["mac", "linux", "windows"]
    assert "not cleaned: the Linux machine" in capsys.readouterr().err


def test_clean_merged_stops_when_the_macs_cache_is_refused(
    tmp_path: Path,
    gitenv: None,
    parts: Parts,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Another checkout's server on the Mac refuses the Mac's part: its
    message, exit ``REFUSED``, no machine started."""

    def refuse(*_: object, **__: object) -> list[Path]:
        raise ValueError("busy.\nFix: wait")

    monkeypatch.setattr(_stores, "empty_disk_cache", refuse)
    root = checkout(tmp_path)
    assert _merged.clean_merged(root) == _merged.REFUSED
    assert parts.order == []
    assert "Fix: wait" in capsys.readouterr().err


def test_clean_merged_dry_runs_nothing(
    tmp_path: Path, gitenv: None, parts: Parts, capsys: pytest.CaptureFixture[str]
) -> None:
    """dry=yes names the three parts and runs none of them."""
    root = checkout(tmp_path)
    assert _merged.clean_merged(root, dry=True) == 0
    assert parts.order == []
    out = capsys.readouterr().out
    assert "would empty" in out


def test_the_command_routes_clean_merged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``just clean merged`` reaches the clean, ``dry=yes`` passed on; a
    word after it is refused."""
    from validation import _command

    seen: list[tuple[Path, bool]] = []
    monkeypatch.setattr(
        _merged, "clean_merged", lambda root, *, dry: seen.append((root, dry)) or 0
    )
    monkeypatch.setenv("SQ_DRY", "yes")
    assert _command.run("clean", ["merged"], tmp_path) == 0
    assert seen == [(tmp_path, True)]
    assert _command.run("clean", ["merged", "deep"], tmp_path) == _merged.REFUSED


@pytest.mark.parametrize("code", [130, 143])
def test_clean_merged_stops_at_a_signal_in_a_machine(
    tmp_path: Path, gitenv: None, parts: Parts, code: int
) -> None:
    """Ctrl-C (or SIGTERM) in the Linux machine's part ends the clean with
    that code: Windows is never woken."""
    root = checkout(tmp_path)
    parts.codes["linux"] = code
    assert _merged.clean_merged(root) == code
    assert parts.order == ["mac", "linux"]


def test_clean_merged_refuses_a_cache_root_not_found(
    tmp_path: Path,
    gitenv: None,
    parts: Parts,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A cache root ``tools/cache_root.sh`` refuses is its message and
    ``REFUSED``, never a traceback; nothing runs."""

    def refuse(_: Path) -> Path:
        raise ValueError("no cache root.\nFix: set SQ_CACHE")

    monkeypatch.setattr(_stores, "cache_root_of", refuse)
    monkeypatch.setattr(_merged, "measure", REAL_MEASURE)
    root = checkout(tmp_path)
    assert _merged.clean_merged(root) == _merged.REFUSED
    assert parts.order == []
    assert "Fix: set SQ_CACHE" in capsys.readouterr().err
