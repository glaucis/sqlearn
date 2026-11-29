"""What ``just stores`` says: the Mac's stores, their sizes, ages and cleaners."""

import datetime
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from validation import _stores

REPO = Path(__file__).resolve().parents[2]


def _page_names() -> list[str]:
    """Return the first column of the page's Mac table, backticks removed."""
    lines = (REPO / "docs/architecture/stores.md").read_text().splitlines()
    start = lines.index("## The Mac")
    names: list[str] = []
    for line in lines[start:]:
        if not line.startswith("|"):
            if names:
                break
            continue
        cell = line.split("|")[1].strip().replace("`", "")
        if cell not in ("Store", "---"):
            names.append(cell)
    return names


def test_every_store_of_the_page_is_listed(tmp_path: Path) -> None:
    """The names ``stores`` lists are the page's Mac rows, in order."""
    names = [s.name for s in _stores.stores(tmp_path, **_caches(tmp_path))]
    assert names == _page_names()


def test_a_missing_store_has_size_zero(tmp_path: Path) -> None:
    """A store that is not there takes no bytes."""
    assert _stores.size(tmp_path / "absent") == 0


def test_a_size_does_not_follow_a_symlink_out_of_the_store(tmp_path: Path) -> None:
    """A link to a big folder outside counts as a link, not as the folder."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "big").write_bytes(b"x" * 100_000)
    store = tmp_path / "store"
    store.mkdir()
    (store / "small").write_bytes(b"y" * 10)
    os.symlink(outside, store / "link")
    assert _stores.size(store) < 50_000


def test_the_report_names_each_store_its_size_and_its_cleaner(
    tmp_path: Path,
) -> None:
    """Each line carries a name and a cleaner; a missing store reads absent."""
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "f").write_bytes(b"z" * 8192)
    today = datetime.date.fromtimestamp((tmp_path / "build").stat().st_mtime)
    report = _stores.report(tmp_path, today, **_caches(tmp_path))
    lines = report.splitlines()
    assert len(lines) == len(_stores.stores(tmp_path, **_caches(tmp_path)))
    build = next(line for line in lines if line.startswith("build/"))
    assert "0 days" in build
    assert "absent" in next(line for line in lines if line.startswith("engine/build/"))
    for store in _stores.stores(tmp_path, **_caches(tmp_path)):
        assert store.cleaned_by in report


def _store(tmp_path: Path, name: str, **kwargs: Path) -> _stores.Store:
    """Return the store called `name` of the checkout at `tmp_path`."""
    found = _stores.stores(tmp_path, **{**_caches(tmp_path), **kwargs})
    return next(s for s in found if s.name == name)


def test_the_records_row_ignores_the_rest_of_the_git_directory(
    tmp_path: Path,
) -> None:
    """Only ``sqlearn-checks``, ``sqlearn-passed`` and ``sqlearn-validation``."""
    git = tmp_path / ".git"
    git.mkdir()
    (git / "objects").mkdir()
    (git / "objects" / "pack").write_bytes(b"p" * 200_000)
    records = git / "sqlearn-checks"
    records.mkdir()
    (records / "a").write_bytes(b"a" * 8192)
    (git / "sqlearn-passed").write_bytes(b"b" * 8192)
    (git / "sqlearn-validation").write_bytes(b"c" * 8192)
    store = _store(tmp_path, "the checks' records")
    assert store.path == records
    expected = sum(_stores.size(p) for p in (records, *store.also))
    assert _stores.store_size(store) == expected
    assert _stores.store_size(store) < 100_000


def test_the_two_uv_rows_add_up_to_the_cache(tmp_path: Path) -> None:
    """The wheels are not counted again in the rest of the cache."""
    cache = tmp_path / "uv"
    wheels = cache / "sdists-v11" / "editable"
    wheels.mkdir(parents=True)
    (wheels / "w").write_bytes(b"w" * 40_960)
    (cache / "other").write_bytes(b"o" * 40_960)
    own = _store(tmp_path, "uv's sqlearn wheels", uv_cache=cache)
    rest = _store(tmp_path, "uv's cache, the rest", uv_cache=cache)
    assert _stores.store_size(own) + _stores.store_size(rest) == _stores.size(cache)
    assert _stores.store_size(rest) < _stores.size(cache)


TODAY = datetime.date(2026, 11, 29)
TAG = "cpython-312"


@pytest.fixture(autouse=True)
def _never_the_real_uv(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that would run the real ``uv`` (it cleans a shared cache)."""

    def refuse(args: Sequence[str]) -> int:
        raise AssertionError(f"the real uv would run: {list(args)}")

    monkeypatch.setattr(_stores, "_real_uv", refuse)


@pytest.fixture(autouse=True)
def _never_the_real_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that would ask the real ``uv`` or ``ccache`` for its
    folder: sizing the machine's shared caches is slow and differs by
    machine."""

    def refuse(command: Sequence[str], fallback: Path) -> Path:
        raise AssertionError(f"the real tool would be asked: {list(command)}")

    monkeypatch.setattr(_stores, "_tool_path", refuse)


def _caches(tmp_path: Path) -> dict[str, Path]:
    """Return stand-in folders for uv's cache and ccache's, under `tmp_path`."""
    return {"uv_cache": tmp_path / "uv-cache", "ccache": tmp_path / "ccache"}


def _quiet_uv(args: Sequence[str]) -> int:
    """Stand in for uv: do nothing, succeed."""
    return 0


def _days_ago(days: int) -> float:
    """Return noon `days` days before TODAY, as a timestamp."""
    return datetime.datetime.combine(
        TODAY - datetime.timedelta(days=days), datetime.time(12)
    ).timestamp()


def _folder(tmp_path: Path, *parts: str, days: int | None = None) -> Path:
    """Make a folder under `tmp_path`, marked and written `days` days before
    TODAY."""
    folder = tmp_path.joinpath(*parts)
    folder.mkdir(parents=True)
    (folder / "file").write_bytes(b"f" * 4096)
    if days is not None:
        marker = folder / _stores.MARKER
        marker.write_text("")
        when = _days_ago(days)
        os.utime(marker, (when, when))
        os.utime(folder / "file", (when, when))
    return folder


def test_a_wheel_build_of_another_python_is_stale(tmp_path: Path) -> None:
    """Only ``cpython-*`` and ``coverage-cpython-*`` of another tag go."""
    other = _folder(tmp_path, "build", "cpython-313")
    other_coverage = _folder(tmp_path, "build", "coverage-cpython-313")
    _folder(tmp_path, "build", "cpython-312")
    _folder(tmp_path, "build", "coverage-cpython-312")
    _folder(tmp_path, "build", "audit")
    _folder(tmp_path, "build", "profiles")
    assert sorted(_stores.stale(tmp_path, TODAY, TAG)) == sorted(
        [other, other_coverage]
    )


def test_a_preset_folder_unused_for_fifteen_days_is_stale(tmp_path: Path) -> None:
    """An ``engine/build`` folder past the limit is listed."""
    old = _folder(tmp_path, "engine", "build", "llvm-dev", days=15)
    assert _stores.stale(tmp_path, TODAY, TAG) == [old]


def test_one_used_fourteen_days_ago_is_not(tmp_path: Path) -> None:
    """The limit is more than 14 days."""
    _folder(tmp_path, "engine", "build", "dev", days=14)
    assert _stores.stale(tmp_path, TODAY, TAG) == []


def test_a_folder_without_a_marker_is_aged_by_its_newest_child(
    tmp_path: Path,
) -> None:
    """No marker: the newest direct child says when it was last used."""
    folder = _folder(tmp_path, "engine", "build", "dev")
    old = datetime.datetime(2026, 11, 1).timestamp()
    new = datetime.datetime(2026, 11, 28).timestamp()
    (folder / "second").write_bytes(b"s")
    os.utime(folder / "file", (old, old))
    os.utime(folder / "second", (new, new))
    assert _stores.last_used(folder) == new
    assert _stores.stale(tmp_path, TODAY, TAG) == []
    os.utime(folder / "second", (old, old))
    assert _stores.stale(tmp_path, TODAY, TAG) == [folder]


def test_a_child_newer_than_the_marker_says_when_it_was_used(
    tmp_path: Path,
) -> None:
    """A folder used without its marker being touched is aged by its newest
    child: the later of the two counts."""
    folder = _folder(tmp_path, "engine", "build", "release", days=30)
    newer = _days_ago(2)
    os.utime(folder / "file", (newer, newer))
    assert _stores.last_used(folder) == newer
    assert _stores.stale(tmp_path, TODAY, TAG) == []


def test_a_fresh_marker_keeps_a_folder_of_old_children(tmp_path: Path) -> None:
    """A download unpacked with its old dates, then marked, is in use."""
    folder = _folder(tmp_path, "engine", "build", "mull", days=1)
    old = _days_ago(40)
    os.utime(folder / "file", (old, old))
    assert _stores.stale(tmp_path, TODAY, TAG) == []


def _recipe(name: str) -> str:
    """Return the recipe `name` as ``just`` prints it."""
    return subprocess.run(
        ["just", "--justfile", str(REPO / "justfile"), "--show", name],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


@pytest.mark.parametrize(
    ("recipe", "marker"),
    [
        ("build-engine", "engine/build/{{ preset }}/.sq-last-used"),
        ("fuzz", "build/fuzzing/.sq-last-used"),
        ("headers-alone", "engine/build/llvm-dev/.sq-last-used"),
        ("fetch-mull", "engine/build/mull/.sq-last-used"),
        ("test-python-versions", '"$UV_PROJECT_ENVIRONMENT/.sq-last-used"'),
        ("audit-groups", ".venvs/coverage/.sq-last-used"),
    ],
)
def test_each_recipe_marks_the_folder_it_uses(recipe: str, marker: str) -> None:
    """A recipe that builds or uses a folder of ``engine/build`` or
    ``.venvs`` touches its marker, so ``clean-stale`` leaves it."""
    assert f"touch {marker}" in _recipe(recipe)


def test_fetch_mull_marks_mulls_folder_when_it_is_there_already(
    tmp_path: Path,
) -> None:
    """The fetch is skipped when Mull is there, and the folder is marked."""
    version = subprocess.run(
        ["just", "--justfile", str(REPO / "justfile"), "--evaluate", "mull_version"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    dest = tmp_path / "engine" / "build" / "mull" / version
    (dest / "bin").mkdir(parents=True)
    (dest / "lib").mkdir()
    runner = dest / "bin" / "mull-runner"
    runner.write_text("#!/bin/sh\n")
    runner.chmod(0o755)
    (dest / "lib" / "mull-ir-frontend-23").write_text("")
    subprocess.run(
        [
            "just",
            "--justfile",
            str(REPO / "justfile"),
            "--working-directory",
            str(tmp_path),
            "fetch-mull",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert (tmp_path / "engine" / "build" / "mull" / _stores.MARKER).exists()


def test_an_environment_unused_for_fifteen_days_is_stale(tmp_path: Path) -> None:
    """``.venvs`` follow the same rule as the preset folders."""
    old = _folder(tmp_path, ".venvs", "py3.13", days=15)
    _folder(tmp_path, ".venvs", "py3.12", days=1)
    assert _stores.stale(tmp_path, TODAY, TAG) == [old]


def test_mark_used_creates_and_touches_the_marker(tmp_path: Path) -> None:
    """A marker appears, and an old one is refreshed; an absent folder is left."""
    folder = _folder(tmp_path, "engine", "build", "dev", days=30)
    _stores.mark_used(folder)
    assert time.time() - _stores.last_used(folder) < 60
    _stores.mark_used(tmp_path / "absent")
    assert not (tmp_path / "absent").exists()


def test_a_symlink_is_never_followed_or_removed(tmp_path: Path) -> None:
    """A link named like a stale folder is neither listed nor its target cut."""
    root = tmp_path / "root"
    (root / "build").mkdir(parents=True)
    outside = _folder(tmp_path, "outside")
    os.symlink(outside, root / "build" / "cpython-313")
    assert _stores.stale(root, TODAY, TAG) == []
    assert (
        _stores.clean_stale(root, TODAY, TAG, uv=_quiet_uv, uv_cache=tmp_path / "uvc")
        == []
    )
    assert (outside / "file").exists()
    assert (root / "build" / "cpython-313").is_symlink()


def test_clean_stale_removes_what_stale_lists_and_nothing_else(
    tmp_path: Path,
) -> None:
    """The stale folders go, the rest stays."""
    gone = _folder(tmp_path, "build", "cpython-313")
    old = _folder(tmp_path, "engine", "build", "dev", days=20)
    kept = _folder(tmp_path, "build", "cpython-312")
    fresh = _folder(tmp_path, ".venvs", "py3.12", days=1)
    audit = _folder(tmp_path, "build", "audit")
    listed = _stores.stale(tmp_path, TODAY, TAG)
    assert sorted(
        _stores.clean_stale(
            tmp_path, TODAY, TAG, uv=_quiet_uv, uv_cache=tmp_path / "uvc"
        )
    ) == sorted(listed)
    assert not gone.exists()
    assert not old.exists()
    assert kept.exists()
    assert fresh.exists()
    assert audit.exists()


def test_the_warning_names_each_stale_folder_and_its_fix(tmp_path: Path) -> None:
    """One line a folder, then the fix; None when nothing is stale."""
    assert _stores.warning(tmp_path, TODAY, TAG) is None
    _folder(tmp_path, "build", "cpython-313")
    _folder(tmp_path, ".venvs", "py3.13", days=15)
    text = _stores.warning(tmp_path, TODAY, TAG)
    assert text is not None
    assert "build/cpython-313" in text
    assert ".venvs/py3.13" in text
    assert text.endswith("Fix: just clean-stale")


def _uv_cache(tmp_path: Path) -> Path:
    """Make a uv cache holding two sqlearn wheels and one other file."""
    cache = tmp_path / "uvcache"
    wheels = cache / "sdists-v11" / "editable"
    wheels.mkdir(parents=True)
    (wheels / "sqlearn-1.whl").write_bytes(b"w" * 40_960)
    (wheels / "sqlearn-2.whl").write_bytes(b"w" * 40_960)
    (cache / "other").write_bytes(b"o" * 40_960)
    return cache


def test_clean_stale_asks_uv_to_drop_its_sqlearn_wheels(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """After the folders, ``uv cache clean sqlearn`` runs; its bytes are reported."""
    root = tmp_path / "root"
    root.mkdir()
    cache = _uv_cache(tmp_path)
    asked: list[Sequence[str]] = []

    def uv(args: Sequence[str]) -> int:
        asked.append(args)
        shutil.rmtree(cache / "sdists-v11" / "editable")
        return 0

    removed = _stores.clean_stale(root, TODAY, TAG, uv=uv, uv_cache=cache)
    assert removed == []
    assert asked == [["cache", "clean", "sqlearn"]]
    assert (cache / "other").exists()
    out = capsys.readouterr().out
    assert "uv's sqlearn wheels" in out
    assert "freed" in out


def test_a_failing_uv_is_reported_and_does_not_stop_the_folders(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A non-zero uv names ``uv cache prune`` and the folders still go."""
    root = tmp_path / "root"
    gone = _folder(root, "build", "cpython-313")
    cache = _uv_cache(tmp_path)
    removed = _stores.clean_stale(root, TODAY, TAG, uv=lambda args: 2, uv_cache=cache)
    assert removed == [gone]
    assert not gone.exists()
    out = capsys.readouterr().out
    assert "Fix:" in out
    assert "uv cache prune" in out


def test_without_a_tag_this_pythons_own_build_is_not_stale(tmp_path: Path) -> None:
    """An empty tag lists nothing under ``build/``; the other rules still hold."""
    _folder(tmp_path, "build", "cpython-312")
    _folder(tmp_path, "build", "coverage-cpython-312")
    old = _folder(tmp_path, "engine", "build", "dev", days=20)
    assert _stores.stale(tmp_path, TODAY, "") == [old]


@pytest.mark.parametrize(("flag", "code"), [("--stale", 0), ("--clean-stale", 1)])
def test_the_command_line_refuses_without_a_cache_tag(
    flag: str,
    code: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No cache tag: a ``Fix:`` message, nothing removed; exit 0 for the warning."""
    own = _folder(tmp_path, "build", "cpython-312")
    monkeypatch.setattr(sys.implementation, "cache_tag", None)
    assert _stores.cli([flag], tmp_path) == code
    out = capsys.readouterr()
    assert "cache tag" in out.out + out.err
    assert "Fix:" in out.out + out.err
    assert own.exists()


@pytest.mark.parametrize(("uv_code", "code"), [(0, 0), (2, 1)])
def test_clean_stale_fails_when_uv_does(
    uv_code: int,
    code: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The recipe's exit says whether uv cleaned: non-zero when it failed,
    after the folders are removed and the ``Fix:`` line is printed."""
    gone = _folder(tmp_path, "build", "cpython-313")
    monkeypatch.setattr(sys.implementation, "cache_tag", TAG)
    monkeypatch.setattr(_stores, "_real_uv", lambda args: uv_code)
    monkeypatch.setattr(_stores, "_uv_cache", lambda: tmp_path / "uvc")
    assert _stores.cli(["--clean-stale"], tmp_path) == code
    assert not gone.exists()
    assert ("Fix:" in capsys.readouterr().out) == (uv_code != 0)
