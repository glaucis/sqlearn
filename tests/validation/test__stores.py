"""What ``just stores`` says: the Mac's stores, their sizes, ages and cleaners."""

import datetime
import hashlib
import os
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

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


def test_bazels_folders_are_stores(tmp_path: Path) -> None:
    """Bazel's four folders outside the checkout have their rows."""
    names = [s.name for s in _stores.stores(tmp_path, **_caches(tmp_path))]
    assert {
        "Bazel's output base",
        "Bazel's install base",
        "Bazel's disk cache",
        "Bazel's repository cache",
    } <= set(names)


def test_bazels_folders_are_those_bazelrc_names() -> None:
    """The rows measure the folders ``.bazelrc`` gives every command."""
    lines = (REPO / ".bazelrc").read_text().splitlines()
    assert f"startup --output_user_root={_stores.BAZEL_OUTPUT_ROOT}" in lines
    assert f"common --disk_cache={_stores.BAZEL_DISK_CACHE}" in lines
    assert f"common --repository_cache={_stores.BAZEL_REPOSITORY_CACHE}" in lines


def test_duckdbs_ccache_is_a_store(tmp_path: Path) -> None:
    """DuckDB's step keeps its own ccache: a row of the page, at the folder
    the step's repository rule gives ccache."""
    store = _store(tmp_path, "DuckDB's ccache")
    assert store.path == tmp_path / "duckdb-ccache"
    default = _stores.stores(tmp_path, **{**_caches(tmp_path), "duckdb_ccache": None})
    found = next(s for s in default if s.name == "DuckDB's ccache")
    assert found.path == Path(_stores.DUCKDB_CCACHE).expanduser()
    repos = (REPO / "engine/bazel/toolchain/repos.bzl").read_text()
    assert f'"{_stores.DUCKDB_CCACHE}"' in repos


def test_the_sanitized_duckdbs_ccache_is_a_store(tmp_path: Path) -> None:
    """The sanitized DuckDB's step keeps a ccache of its own, apart from the
    release's: a row of the page, at the folder the step's repository rule
    gives it."""
    store = _store(tmp_path, "the sanitized DuckDB's ccache")
    assert store.path == tmp_path / "duckdb-sanitize-ccache"
    default = _stores.stores(
        tmp_path, **{**_caches(tmp_path), "duckdb_sanitize_ccache": None}
    )
    found = next(s for s in default if s.name == "the sanitized DuckDB's ccache")
    assert found.path == Path(_stores.DUCKDB_SANITIZE_CCACHE).expanduser()
    repos = (REPO / "engine/bazel/toolchain/repos.bzl").read_text()
    assert f'"{_stores.DUCKDB_SANITIZE_CCACHE}"' in repos


def test_bazels_output_base_is_the_checkouts_folder_of_its_root(
    tmp_path: Path,
) -> None:
    """``<output root>/<MD5 of the checkout's real path>``, as ``bazel info
    output_base`` says."""
    digest = hashlib.md5(str(tmp_path.resolve()).encode()).hexdigest()
    root = tmp_path / "root"
    assert _stores._bazel_output_base(tmp_path, root) == root / digest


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


@pytest.mark.parametrize(
    ("platform", "env", "expected"),
    [
        ("darwin", {}, "Library/Caches/rattler/cache"),
        ("linux", {}, ".cache/rattler/cache"),
        ("linux", {"XDG_CACHE_HOME": "/x"}, "/x/rattler/cache"),
        ("darwin", {"RATTLER_CACHE_DIR": "/r"}, "/r"),
        ("darwin", {"RATTLER_CACHE_DIR": "/r", "PIXI_CACHE_DIR": "/p"}, "/p"),
    ],
)
def test_pixis_cache_is_where_pixi_keeps_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    platform: str,
    env: dict[str, str],
    expected: str,
) -> None:
    """Its variables first, pixi's own before the other, then the system's
    folder for caches."""
    for name in ("PIXI_CACHE_DIR", "RATTLER_CACHE_DIR", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(_stores.sys, "platform", platform)
    assert _stores._pixi_cache() == tmp_path / expected


def test_the_links_count_with_the_tools(tmp_path: Path) -> None:
    """``tools/bin`` is the fetch's, so its size is the environment's row's."""
    (tmp_path / "tools" / ".pixi").mkdir(parents=True)
    (tmp_path / "tools" / "bin").mkdir()
    (tmp_path / "tools" / "bin" / "tool").write_bytes(b"t" * 40_960)
    assert _stores.store_size(_store(tmp_path, "tools/.pixi/")) >= 40_960


TODAY = datetime.date(2026, 11, 29)
TAG = "cpython-312"


@pytest.fixture(autouse=True)
def _never_the_real_uv(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that would run the real ``uv`` (it works on a shared
    cache); every other program runs as it would."""
    real: Any = subprocess.run

    def refuse(args: Sequence[str], *rest: Any, **kwargs: Any) -> Any:
        if list(args)[:1] == ["uv"]:
            raise AssertionError(f"the real uv would run: {list(args)}")
        return real(args, *rest, **kwargs)

    monkeypatch.setattr(_stores.subprocess, "run", refuse)


@pytest.fixture(autouse=True)
def _never_the_real_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that would ask the real ``uv`` or ``ccache`` for its
    folder: sizing the machine's shared caches is slow and differs by
    machine."""

    def refuse(command: Sequence[str], fallback: Path) -> Path:
        raise AssertionError(f"the real tool would be asked: {list(command)}")

    monkeypatch.setattr(_stores, "_tool_path", refuse)


@pytest.fixture(autouse=True)
def _never_the_real_temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The system's temporary folder is every program's: a test lists and
    removes the checks' copies of a stand-in, ``<tmp_path>/temp``."""
    temp = tmp_path / "temp"
    temp.mkdir(exist_ok=True)
    monkeypatch.setattr(_stores, "_temp", lambda: temp)


def _caches(tmp_path: Path) -> dict[str, Path]:
    """Return stand-in folders for the shared caches, under `tmp_path`."""
    return {
        "uv_cache": tmp_path / "uv-cache",
        "ccache": tmp_path / "ccache",
        "pixi_cache": tmp_path / "pixi-cache",
        "bazel_output_base": tmp_path / "bazel-output-base",
        "bazel_disk_cache": tmp_path / "bazel-disk-cache",
        "bazel_repository_cache": tmp_path / "bazel-repository-cache",
        "duckdb_ccache": tmp_path / "duckdb-ccache",
        "duckdb_sanitize_ccache": tmp_path / "duckdb-sanitize-ccache",
        "temp": tmp_path / "temp",
    }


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
        ("_engine-build", '"build/$preset/.sq-last-used"'),
        ("_fuzz-run", "build/fuzzing/.sq-last-used"),
        ("_headers-alone", "engine/build/llvm-dev/.sq-last-used"),
        ("_fetch-mull", "engine/build/mull/.sq-last-used"),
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
    (dest / "llvm-root").write_text("/the/llvm\n")
    # Never the network: a curl that is asked fails the test.
    curl = tmp_path / "path" / "curl"
    curl.parent.mkdir()
    curl.write_text(f"#!/bin/sh\ntouch {tmp_path}/asked\nexit 22\n")
    curl.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{curl.parent}{os.pathsep}{os.environ['PATH']}",
        "SQ_LLVM_ROOT": "/the/llvm",
    }
    subprocess.run(
        [
            "just",
            "--justfile",
            str(REPO / "justfile"),
            "--working-directory",
            str(tmp_path),
            "_fetch-mull",
        ],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    assert (tmp_path / "engine" / "build" / "mull" / _stores.MARKER).exists()
    assert not (tmp_path / "asked").exists()
    # Led to another LLVM, it is fetched again.
    (dest / "llvm-root").write_text("/another\n")
    done = subprocess.run(
        [
            "just",
            "--justfile",
            str(REPO / "justfile"),
            "--working-directory",
            str(tmp_path),
            "_fetch-mull",
        ],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert done.returncode != 0
    # Elsewhere than on macOS there is nothing to fetch: it is refused unasked.
    assert (tmp_path / "asked").exists() == (sys.platform == "darwin")
    assert ("fetch mull takes" in done.stderr) == (sys.platform != "darwin")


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
    assert _stores.clean_stale(root, TODAY, TAG, uv_cache=tmp_path / "uvc") == []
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
        _stores.clean_stale(tmp_path, TODAY, TAG, uv_cache=tmp_path / "uvc")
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
    assert text.endswith("Fix: just clean local stale")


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


def _cached_builds(tmp_path: Path) -> Path:
    """Make a uv cache holding three sqlearn wheels under ``sdists-v11/editable``,
    two project folders deep, and one other file."""
    cache = tmp_path / "uvc"
    editable = cache / "sdists-v11" / "editable"
    for project, key in (("a", "k1"), ("a", "k2"), ("b", "k1")):
        folder = editable / project / key
        folder.mkdir(parents=True)
        (folder / f"sqlearn-{project}{key}.whl").write_bytes(b"w" * 40_960)
    (cache / "other").write_bytes(b"o" * 40_960)
    return cache


def test_clean_stale_runs_no_uv_and_names_uvs_cached_builds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A ``uv cache`` command cannot run under the ``uv run`` that starts the
    recipe, and ``uv cache clean sqlearn`` does not reach these builds: the
    recipe starts no uv, and names the builds' folder, their count and #93."""
    root = tmp_path / "root"
    gone = _folder(root, "build", "cpython-313")
    cache = _cached_builds(tmp_path)
    monkeypatch.setattr(sys.implementation, "cache_tag", TAG)
    monkeypatch.setattr(_stores, "_uv_cache", lambda: cache)
    assert _stores.cli(["--clean-stale"], root) == 0
    assert not gone.exists()
    out = capsys.readouterr().out
    assert str(cache / "sdists-v11" / "editable") in out
    assert "wheels left" in out
    assert "Fix:" not in out


@pytest.mark.parametrize(
    ("wheels", "said"), [(1, "1 wheel left"), (0, "0 wheels left")]
)
def test_the_cached_builds_line_counts_one_wheel_and_none(
    wheels: int,
    said: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One wheel is "1 wheel"; a machine with no such folder prints 0 and the
    recipe still exits 0."""
    root = tmp_path / "root"
    root.mkdir()
    cache = tmp_path / "uvc"
    if wheels:
        folder = cache / "sdists-v11" / "editable" / "a" / "k"
        folder.mkdir(parents=True)
        (folder / "sqlearn-1.whl").write_bytes(b"w" * 4096)
    monkeypatch.setattr(sys.implementation, "cache_tag", TAG)
    monkeypatch.setattr(_stores, "_uv_cache", lambda: cache)
    assert _stores.cli(["--clean-stale"], root) == 0
    assert said in capsys.readouterr().out


def _copies(cache: Path, count: int, name: str = "sqlearn", project: str = "p") -> Path:
    """Lay out `count` of uv's built copies, the last the newest."""
    folder = cache / "sdists-v11" / "editable" / project
    for number in range(count):
        copy = folder / f"copy{number:02}"
        copy.mkdir(parents=True)
        (copy / f"{name}-0.1.dev{number}-cp312-abi3-any.whl").write_text("wheel")
        when = time.time() - 60 * (count - number)
        os.utime(copy, (when, when))
    return folder


def _left(folder: Path) -> list[str]:
    """Return the copies left, by name."""
    return sorted(p.name for p in folder.iterdir() if p.is_dir())


@pytest.mark.parametrize(("keep", "left"), [(1, 1), (10, 10), (20, 12)])
def test_the_newest_copies_of_sqlearn_are_kept(tmp_path, keep, left):
    """uv keeps one built copy for every commit built; the oldest go first."""
    folder = _copies(tmp_path, 12)
    removed = _stores.trim(keep, tmp_path)
    assert _left(folder) == [f"copy{n:02}" for n in range(12 - left, 12)]
    assert len(removed) == 12 - left


def test_the_copy_uv_points_at_is_never_removed(tmp_path):
    """uv's own record names it, whatever its age."""
    folder = _copies(tmp_path, 4)
    (folder / "revision.rev").write_bytes(b"\x93\xa4copy01\x00")
    _stores.trim(1, tmp_path)
    assert _left(folder) == ["copy01", "copy03"]


def test_another_packages_copies_are_never_touched(tmp_path):
    """uv's cache is every project's."""
    other = _copies(tmp_path, 4, name="other", project="q")
    mixed = _copies(tmp_path, 3, name="sqlearn_more", project="r")
    _stores.trim(1, tmp_path)
    assert len(_left(other)) == 4
    assert len(_left(mixed)) == 3


def test_a_link_among_the_copies_is_never_followed(tmp_path):
    """Neither the link nor what it names goes."""
    folder = _copies(tmp_path, 2)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "sqlearn-0.1-cp312-abi3-any.whl").write_text("wheel")
    os.symlink(outside, folder / "a-link")
    _stores.trim(1, tmp_path)
    assert (outside / "sqlearn-0.1-cp312-abi3-any.whl").exists()
    assert (folder / "a-link").is_symlink()


def test_no_cache_is_nothing_to_trim(tmp_path):
    """A machine uv never built on."""
    assert _stores.trim(1, tmp_path) == []


def test_a_copy_that_cannot_be_removed_stops_nothing(tmp_path, monkeypatch):
    """The others go, and it is tried again next time."""
    folder = _copies(tmp_path, 3)
    real = _stores.shutil.rmtree

    def some(path):
        if path.name == "copy00":
            raise PermissionError
        real(path)

    monkeypatch.setattr(_stores.shutil, "rmtree", some)
    removed = _stores.trim(1, tmp_path)
    assert [p.name for p in removed] == ["copy01"]
    assert _left(folder) == ["copy00", "copy02"]


def _copy(temp: Path, name: str, hours: float) -> Path:
    """Make a check's copy in `temp`, read-only as ``check_main.copy_root``
    leaves it, written `hours` hours ago."""
    folder = temp / name
    (folder / "root" / "sub").mkdir(parents=True)
    (folder / "root" / "sub" / "file").write_bytes(b"c" * 4096)
    when = time.time() - hours * 3600
    for path in (folder / "root" / "sub" / "file", folder / "root" / "sub"):
        path.chmod(0o444 if path.is_file() else 0o555)
    for path in (folder / "root" / "sub" / "file", folder / "root" / "sub"):
        os.utime(path, (when, when))
    (folder / "root").chmod(0o555)
    os.utime(folder / "root", (when, when))
    os.utime(folder, (when, when))
    return folder


def test_a_checks_copy_of_yesterday_is_stale_and_one_of_this_hour_is_not(
    tmp_path: Path,
) -> None:
    """``check_main.copy_root``'s ``sq-check-*`` folders in the system's
    temporary folder go after a day; another program's folder never."""
    temp = tmp_path / "temp"
    old = _copy(temp, "sq-check-old", hours=25)
    _copy(temp, "sq-check-new", hours=0.5)
    _copy(temp, "another-old", hours=48)
    assert _stores.stale(tmp_path, TODAY, TAG) == [old]


def test_clean_stale_removes_a_read_only_copy(tmp_path: Path) -> None:
    """The copy is read-only; it goes all the same, and is printed whole."""
    temp = tmp_path / "temp"
    old = _copy(temp, "sq-check-old", hours=25)
    new = _copy(temp, "sq-check-new", hours=0.5)
    assert _stores.clean_stale(tmp_path, TODAY, TAG, uv_cache=tmp_path / "uvc") == [old]
    assert not old.exists()
    assert new.exists()


def test_a_link_named_like_a_copy_is_never_followed(tmp_path: Path) -> None:
    """Neither listed nor its target cut."""
    temp = tmp_path / "temp"
    outside = _copy(tmp_path, "outside", hours=48)
    os.symlink(outside, temp / "sq-check-link")
    assert _stores.stale(tmp_path, TODAY, TAG) == []
    assert _stores.clean_stale(tmp_path, TODAY, TAG, uv_cache=tmp_path / "uvc") == []
    assert (outside / "root" / "sub" / "file").exists()


def test_the_warning_names_a_stale_copy_by_its_whole_path(tmp_path: Path) -> None:
    """It lies outside the checkout."""
    old = _copy(tmp_path / "temp", "sq-check-old", hours=25)
    root = tmp_path / "root"
    root.mkdir()
    text = _stores.warning(root, TODAY, TAG)
    assert text is not None
    assert f"Stale on this Mac: {old} (" in text


def test_the_copies_row_counts_the_copies_alone(tmp_path: Path) -> None:
    """The checks' copies are a store; the rest of the temporary folder is
    not theirs."""
    temp = tmp_path / "temp"
    copy = _copy(temp, "sq-check-a", hours=1)
    (temp / "other").write_bytes(b"o" * 200_000)
    store = _store(tmp_path, "sq-check-*")
    assert _stores.store_size(store) == _stores.size(copy)
    assert store.path == temp


def test_a_copy_made_this_hour_of_old_files_is_not_stale(tmp_path: Path) -> None:
    """``copytree`` gives ``root`` its source's old time: the copy is judged
    by its own folder's, set when it was made, so a running check's copy is
    neither listed nor removed."""
    copy = _copy(tmp_path / "temp", "sq-check-running", hours=72)
    now = time.time()
    os.utime(copy, (now, now))
    assert _stores.stale(tmp_path, TODAY, TAG) == []
    assert _stores.clean_stale(tmp_path, TODAY, TAG, uv_cache=tmp_path / "uvc") == []
    assert (copy / "root" / "sub" / "file").exists()


def test_a_copy_that_cannot_be_removed_stops_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another user's copy on a shared temporary folder: it is left for the
    next time, and the rest still go."""
    temp = tmp_path / "temp"
    theirs = _copy(temp, "sq-check-a", hours=25)
    ours = _copy(temp, "sq-check-b", hours=25)
    real = _stores.shutil.rmtree

    def some(path: Path) -> None:
        if Path(path).name == theirs.name:
            raise PermissionError
        real(path)

    monkeypatch.setattr(_stores.shutil, "rmtree", some)
    removed = _stores.clean_stale(tmp_path, TODAY, TAG, uv_cache=tmp_path / "uvc")
    assert removed == [ours]
    assert theirs.exists()
    assert not ours.exists()
