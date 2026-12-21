"""What ``just stores`` says: the Mac's stores, their sizes, ages and cleaners."""

import datetime
import os
import subprocess
import sys
import time
import types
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


def test_the_cache_roots_folders_are_stores(tmp_path: Path) -> None:
    """The cache root, its stamp, Bazel's three folders in it and the file
    that names them have their rows."""
    names = [s.name for s in _stores.stores(tmp_path, **_caches(tmp_path))]
    assert {
        "The cache root",
        ".trimmed",
        "bazel/",
        "bazel-disk/",
        "bazel-repo/",
        ".bazelrc.cache",
    } <= set(names)


def test_the_cache_root_row_is_the_whole_root(tmp_path: Path) -> None:
    """The cache root's row measures every folder of it, as ``TOTAL`` does;
    its stamp and the checkout's rc file are rows of their own."""
    found = {s.name: s.path for s in _stores.stores(tmp_path, **_caches(tmp_path))}
    assert found["The cache root"] == tmp_path / "cache-root"
    assert found[".trimmed"] == tmp_path / "cache-root" / ".trimmed"
    assert found[".bazelrc.cache"] == tmp_path / ".bazelrc.cache"


def test_the_rows_name_the_bounds_and_cleaners_built(tmp_path: Path) -> None:
    """No row names a bound or a cleaner of before the daily clean."""
    found = {s.name: s for s in _stores.stores(tmp_path, **_caches(tmp_path))}
    assert "GiB" in found["bazel-disk/"].bound
    assert "the daily clean" in found["bazel-disk/"].cleaned_by
    assert "the daily clean" in found["uv's cache, the rest"].cleaned_by
    assert "the daily clean" in found["pixi's cache"].cleaned_by
    assert "the daily clean" in found["bazel/"].cleaned_by
    assert "7 days" in found["bazel-disk/"].bound
    for store in found.values():
        assert "Tomas" not in store.cleaned_by


def test_the_disk_caches_bound_is_bazels() -> None:
    """Each platform's disk cache bound is what ``.bazelrc``'s
    ``common:<os>`` line gives Bazel there, whose ``G`` is 2**30 bytes (its
    ``ByteSizeConverter``)."""
    rc = (REPO / ".bazelrc").read_text().splitlines()
    for platform, gib in (("macos", 12), ("linux", 10), ("windows", 10)):
        line = f"common:{platform} --experimental_disk_cache_gc_max_size={gib}G"
        assert line in rc, platform
        bounds = _stores.BOUNDS_BY_PLATFORM[platform]
        assert bounds[_stores.BAZEL_DISK_CACHE] == gib * 2**30, platform
    assert not [
        line for line in rc if line.startswith("common --exp") and "gc_max_size" in line
    ]


def test_each_machine_has_its_own_bounds_and_total() -> None:
    """One bound a machine (Tomas, 2026-12-15, "make it 30+25+25"): the Mac's
    cache root holds 30 GB, the Linux machine's and the Windows VM's 25."""
    mac = _stores.BOUNDS_BY_PLATFORM["macos"]
    other = {
        _stores.BAZEL_DISK_CACHE: 10 * 2**30,
        _stores.BAZEL_REPOSITORY_CACHE: 4 * 10**9,
        "uv": 2 * 10**9,
        "pixi": 2 * 10**9,
    }
    assert mac == {
        _stores.BAZEL_DISK_CACHE: 12 * 2**30,
        _stores.BAZEL_REPOSITORY_CACHE: 4 * 10**9,
        "uv": 3 * 10**9,
        "pixi": 2_500_000_000,
    }
    assert _stores.BOUNDS_BY_PLATFORM["linux"] == other
    assert _stores.BOUNDS_BY_PLATFORM["windows"] == other
    assert _stores.TOTAL_BY_PLATFORM == {
        "macos": 30 * 10**9,
        "linux": 25 * 10**9,
        "windows": 25 * 10**9,
    }


def test_the_bounds_and_an_output_base_fit_each_total() -> None:
    """Each machine's bounds plus an output base fit its total: 7 GB on the
    Mac; 6 GB on Linux and Windows, where 7 GB would pass it by 0.7 GB."""
    for platform, base in (("macos", 7), ("linux", 6), ("windows", 6)):
        held = sum(_stores.BOUNDS_BY_PLATFORM[platform].values()) + base * 10**9
        assert held <= _stores.TOTAL_BY_PLATFORM[platform], platform


@pytest.mark.parametrize(
    ("system", "name"),
    [("darwin", "macos"), ("linux", "linux"), ("win32", "windows")],
)
def test_the_platform_names_the_machine(system: str, name: str) -> None:
    """``sys.platform`` picks the machine's row of bounds and total."""
    assert _stores.machine(system) == name


def test_this_machines_bounds_are_its_platforms() -> None:
    """``BOUNDS`` and ``TOTAL`` are the running system's."""
    name = _stores.machine(sys.platform)
    assert name in _stores.BOUNDS_BY_PLATFORM
    assert _stores.BOUNDS_BY_PLATFORM[name] == _stores.BOUNDS
    assert _stores.TOTAL_BY_PLATFORM[name] == _stores.TOTAL


def test_bazels_folders_are_those_the_cache_rc_names() -> None:
    """``.bazelrc`` imports the file the wrapper writes, which names Bazel's
    three folders in the cache root (``tools/bazel_cache_rc.sh``): the
    folders the rows measure."""
    rc = (REPO / ".bazelrc").read_text().splitlines()
    assert "try-import %workspace%/.bazelrc.cache" in rc
    script = (REPO / "tools" / "bazel_cache_rc.sh").read_text()
    for folder in (
        _stores.BAZEL_OUTPUT_ROOT,
        _stores.BAZEL_DISK_CACHE,
        _stores.BAZEL_REPOSITORY_CACHE,
    ):
        assert f'"$root/{folder}"' in script


def test_the_stores_of_the_cache_root_are_under_sq_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no folder given, Bazel's stores are in the cache
    root ``SQ_CACHE`` names, as ``just`` exports it: the output base is the
    output root ``bazel/``, the disk and repository caches beside it."""
    root = tmp_path / "cache root"
    monkeypatch.setenv("SQ_CACHE", str(root))
    caches = {
        **_caches(tmp_path),
        "bazel_output_root": None,
        "bazel_disk_cache": None,
        "bazel_repository_cache": None,
        "cache_root": None,
    }
    found = {s.name: s.path for s in _stores.stores(tmp_path, **caches)}
    assert found["The cache root"] == root
    assert found["bazel/"] == root / "bazel"
    assert found["bazel-disk/"] == root / "bazel-disk"
    assert found["bazel-repo/"] == root / "bazel-repo"


def test_without_sq_cache_the_root_is_the_scripts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without ``SQ_CACHE``, the root is what ``tools/cache_root.sh`` says for
    the checkout: ``sqlearn_cache`` beside the main checkout."""
    checkout = tmp_path / "work" / "sqlearn"
    checkout.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    monkeypatch.delenv("SQ_CACHE", raising=False)
    assert _stores.cache_root_of(checkout) == (tmp_path / "work").resolve() / (
        "sqlearn_cache"
    )


def test_no_cache_root_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Outside a checkout and without ``SQ_CACHE``, no root is guessed: the
    refusal carries the script's Fix: line."""
    monkeypatch.delenv("SQ_CACHE", raising=False)
    with pytest.raises(ValueError, match="Fix:"):
        _stores.cache_root_of(tmp_path)


def test_a_missing_store_has_size_zero(tmp_path: Path) -> None:
    """A store that is not there takes no bytes."""
    assert _stores.size(tmp_path / "absent") == 0


def test_a_size_without_blocks_counts_the_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows' stat gives no ``st_blocks``: a file there counts its bytes,
    and the clean that ends a just command in the Windows machine does not
    crash on it (seen 2026-12-11)."""
    store = tmp_path / "store"
    store.write_bytes(b"x" * 3000)
    real = Path.lstat

    def windows_lstat(path: Path) -> object:
        info = real(path)
        return types.SimpleNamespace(st_mode=info.st_mode, st_size=info.st_size)

    monkeypatch.setattr(Path, "lstat", windows_lstat)
    assert _stores.size(store) == 3000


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


def test_a_size_does_not_follow_a_junction_out_of_the_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Windows junction, which ``is_symlink`` does not see, counts as
    itself, not as the big folder it leads to."""
    store = tmp_path / "store"
    store.mkdir()
    (store / "small").write_bytes(b"y" * 10)
    junction = store / "junction"
    junction.mkdir()
    (junction / "big").write_bytes(b"x" * 100_000)
    real = Path.is_junction
    monkeypatch.setattr(
        Path, "is_junction", lambda path: path == junction or real(path)
    )
    assert _stores.size(store) < 50_000


def test_the_report_names_each_store_its_size_and_its_cleaner(
    tmp_path: Path,
) -> None:
    """Each line carries a name and a cleaner; a missing store reads absent."""
    (tmp_path / "build" / "module").mkdir(parents=True)
    (tmp_path / "build" / "module" / "f").write_bytes(b"z" * 8192)
    module = tmp_path / "build" / "module"
    today = datetime.date.fromtimestamp(module.stat().st_mtime)
    report = _stores.report(tmp_path, today, **_caches(tmp_path))
    lines = report.splitlines()
    assert len(lines) == len(_stores.stores(tmp_path, **_caches(tmp_path)))
    build = next(line for line in lines if line.startswith("build/module/"))
    assert "0 days" in build
    assert "absent" in next(
        line for line in lines if line.startswith("build/profiles/")
    )
    for store in _stores.stores(tmp_path, **_caches(tmp_path)):
        assert store.cleaned_by in report


def _store(tmp_path: Path, name: str, **kwargs: Path) -> _stores.Store:
    """Return the store called `name` of the checkout at `tmp_path`."""
    found = _stores.stores(tmp_path, **{**_caches(tmp_path), **kwargs})
    return next(s for s in found if s.name == name)


def test_the_records_row_ignores_the_rest_of_the_git_directory(
    tmp_path: Path,
) -> None:
    """Only ``sqlearn-checks``: the benchmarks' records and the logs."""
    root = tmp_path / "root"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    git = root / ".git"
    (git / "objects" / "pack" / "big").write_bytes(b"p" * 200_000)
    records = git / "sqlearn-checks"
    (records / "logs").mkdir(parents=True)
    (records / "bench-gram.json").write_bytes(b"a" * 8192)
    (records / "logs" / "a.log").write_bytes(b"l" * 8192)
    store = _store(root, "the benchmarks' records and the logs")
    assert store.path == records
    assert store.also == ()
    assert _stores.store_size(store) == _stores.size(records)
    assert _stores.store_size(store) < 100_000


def test_the_linters_caches_count_coverages_parallel_files(tmp_path: Path) -> None:
    """``clean local builds`` removes ``.coverage.*`` with the rest, so the
    row counts them too."""
    root = tmp_path / "root"
    root.mkdir()
    (root / ".coverage").write_bytes(b"c" * 8192)
    (root / ".coverage.host.1.x").write_bytes(b"p" * 40_000)
    store = _store(root, "the linters' caches")
    assert _stores.store_size(store) >= 48_192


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
    for name in ("PIXI_CACHE_DIR", "RATTLER_CACHE_DIR", "XDG_CACHE_HOME", "SQ_CACHE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(_stores.sys, "platform", platform)
    assert _stores._pixi_cache() == tmp_path / expected


def test_stores_finds_uv_and_pixi_in_the_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With ``SQ_CACHE`` set, uv's and pixi's caches are its ``uv`` and ``pixi``."""
    for name in ("PIXI_CACHE_DIR", "RATTLER_CACHE_DIR", "UV_CACHE_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SQ_CACHE", str(tmp_path / "root"))
    assert _stores._uv_cache() == tmp_path / "root" / "uv"
    assert _stores._pixi_cache() == tmp_path / "root" / "pixi"


def test_no_root_leaves_uv_and_pixi_their_own_places(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty ``SQ_CACHE`` names no root, so pixi's default holds."""
    for name in ("PIXI_CACHE_DIR", "RATTLER_CACHE_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SQ_CACHE", "")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(_stores.sys, "platform", "darwin")
    assert _stores._pixi_cache() == tmp_path / "Library/Caches/rattler/cache"


def test_the_links_count_with_the_tools(tmp_path: Path) -> None:
    """``tools/bin`` is the fetch's, so its size is the environment's row's."""
    (tmp_path / "tools" / ".pixi").mkdir(parents=True)
    (tmp_path / "tools" / "bin").mkdir()
    (tmp_path / "tools" / "bin" / "tool").write_bytes(b"t" * 40_960)
    assert _stores.store_size(_store(tmp_path, "tools/.pixi/")) >= 40_960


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
    """Fail any test that would ask the real ``uv`` or ``pixi`` for its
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
        "pixi_cache": tmp_path / "pixi-cache",
        "bazel_output_root": tmp_path / "bazel-output-root",
        "bazel_disk_cache": tmp_path / "bazel-disk-cache",
        "bazel_repository_cache": tmp_path / "bazel-repository-cache",
        "temp": tmp_path / "temp",
        "cache_root": tmp_path / "cache-root",
    }


def _folder(tmp_path: Path, *parts: str) -> Path:
    """Make a folder under `tmp_path`, with a file in it."""
    folder = tmp_path.joinpath(*parts)
    folder.mkdir(parents=True)
    (folder / "file").write_bytes(b"f" * 4096)
    return folder


def test_a_symlink_is_never_followed_or_removed(tmp_path: Path) -> None:
    """A link named like a retired folder or record, or a link to a folder
    that holds one, is neither listed nor its target cut."""
    root = tmp_path / "root"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "build").mkdir()
    outside = _folder(tmp_path, "outside")
    _folder(outside, "cpython-312")
    _folder(outside, "_static", "mathjax")
    links = (
        root / "build" / "cpython-313",
        root / ".venvs",
        root / "engine",
        root / ".git" / "sqlearn-validation",
        root / ".git" / "sqlearn-checks",
    )
    for link in links:
        os.symlink(outside, link)
    os.symlink(outside, root / "docs")
    assert _stores.stale(root) == []
    assert _stores.clean_stale(root, uv_cache=tmp_path / "uvc") == []
    assert (outside / "file").exists()
    assert (outside / "cpython-312" / "file").exists()
    assert (outside / "_static" / "mathjax" / "file").exists()
    assert all(link.is_symlink() for link in links)


def test_the_warning_names_each_stale_folder_and_its_fix(tmp_path: Path) -> None:
    """One line a folder, then the fix; None when nothing is stale."""
    root = tmp_path / "root"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    assert _stores.warning(root) is None
    _folder(root, "build", "cpython-313")
    _folder(root, ".venvs", "py3.13")
    text = _stores.warning(root)
    assert text is not None
    assert "build/cpython-313" in text
    assert "Stale on this Mac: .venvs (" in text
    assert text.endswith("Fix: just clean local stale")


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
    assert _stores.stale(tmp_path) == [old]


def test_clean_stale_removes_a_read_only_copy(tmp_path: Path) -> None:
    """The copy is read-only; it goes all the same, and is printed whole."""
    temp = tmp_path / "temp"
    old = _copy(temp, "sq-check-old", hours=25)
    new = _copy(temp, "sq-check-new", hours=0.5)
    assert _stores.clean_stale(tmp_path, uv_cache=tmp_path / "uvc") == [old]
    assert not old.exists()
    assert new.exists()


def test_a_link_named_like_a_copy_is_never_followed(tmp_path: Path) -> None:
    """Neither listed nor its target cut."""
    temp = tmp_path / "temp"
    outside = _copy(tmp_path, "outside", hours=48)
    os.symlink(outside, temp / "sq-check-link")
    assert _stores.stale(tmp_path) == []
    assert _stores.clean_stale(tmp_path, uv_cache=tmp_path / "uvc") == []
    assert (outside / "root" / "sub" / "file").exists()


def test_the_warning_names_a_stale_copy_by_its_whole_path(tmp_path: Path) -> None:
    """It lies outside the checkout."""
    old = _copy(tmp_path / "temp", "sq-check-old", hours=25)
    root = tmp_path / "root"
    root.mkdir()
    text = _stores.warning(root)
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
    assert _stores.stale(tmp_path) == []
    assert _stores.clean_stale(tmp_path, uv_cache=tmp_path / "uvc") == []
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
    removed = _stores.clean_stale(tmp_path, uv_cache=tmp_path / "uvc")
    assert removed == [ours]
    assert theirs.exists()
    assert not ours.exists()


def _retired_checkout(tmp_path: Path) -> tuple[Path, Path]:
    """Make a checkout, a git repository, holding what CMake's build and the
    old selection left beside what is still made; return it and git's
    directory."""
    root = tmp_path / "root"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    git = root / ".git"
    for parts in (
        ("build", "cpython-312"),
        ("build", "coverage-cpython-313"),
        ("build", "audit-self"),
        ("build", "module"),
        ("build", "profiles", "bench_x"),
        ("engine", "build", "dev"),
        (".venvs", "py313"),
        ("docs", "_build", "html"),
        ("docs", "_static", "mathjax"),
        ("docs", "_static", ".mathjax.abc123"),
        (".git", "sqlearn-validation"),
        (".git", "sqlearn-checks", "logs"),
    ):
        _folder(root, *parts)
    checks = git / "sqlearn-checks"
    for name in ("bench-gram.json", "profile-gram.json", "docs.json", "ctest-dev.json"):
        (checks / name).write_text("[]")
    (git / "sqlearn-passed").write_text("{}")
    (root / "engine" / ".compiler-stamp").write_text("clang")
    return root, git


def test_stale_lists_what_cmake_and_the_selection_left_and_nothing_made_now(
    tmp_path: Path,
) -> None:
    """Nothing makes CMake's folders, the old Pythons' environments, the
    selection's records or MathJax's old fetch any more: each is stale,
    whatever its age; Bazel's module, the profiles, the benchmarks' records
    and the commands' logs stay."""
    root, git = _retired_checkout(tmp_path)
    found = _stores.stale(root)
    assert sorted(found) == sorted(
        [
            root / "build" / "cpython-312",
            root / "build" / "coverage-cpython-313",
            root / "build" / "audit-self",
            root / "engine" / "build",
            root / "engine" / ".compiler-stamp",
            root / ".venvs",
            root / "docs" / "_build",
            root / "docs" / "_static" / "mathjax",
            root / "docs" / "_static" / ".mathjax.abc123",
            git / "sqlearn-passed",
            git / "sqlearn-validation",
            git / "sqlearn-checks" / "docs.json",
            git / "sqlearn-checks" / "ctest-dev.json",
        ]
    )


def test_clean_stale_removes_the_retired_and_keeps_what_is_made_now(
    tmp_path: Path,
) -> None:
    """The retired folders and records go once; build/module/, the profiles,
    the benchmarks' and profiles' records, the logs and git's own stay."""
    root, git = _retired_checkout(tmp_path)
    listed = _stores.stale(root)
    removed = _stores.clean_stale(root, uv_cache=tmp_path / "uvc")
    assert sorted(removed) == sorted(listed)
    assert not any(p.exists() for p in listed)
    for kept in (
        root / "build" / "module",
        root / "build" / "profiles" / "bench_x",
        git / "sqlearn-checks" / "bench-gram.json",
        git / "sqlearn-checks" / "profile-gram.json",
        git / "sqlearn-checks" / "logs",
        git / "HEAD",
    ):
        assert kept.exists(), kept
    assert _stores.stale(root) == []


def test_the_cleaner_keeps_the_passes(tmp_path: Path) -> None:
    """The record of passes (``validation/_passes.py``) is made still:
    ``stale`` never lists it, and ``clean local stale`` keeps its records,
    trimming only those past its bound (90 days)."""
    root = tmp_path / "root"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    passes = root / ".git" / "sqlearn-checks" / "passes"
    passes.mkdir(parents=True)
    fresh = passes / f"{1:040x}.json"
    fresh.write_text('{"platforms": ["macos"]}')
    old = passes / f"{2:040x}.json"
    old.write_text('{"platforms": ["macos"]}')
    long_ago = time.time() - 91 * 24 * 3600
    os.utime(old, (long_ago, long_ago))
    assert _stores.stale(root) == []
    assert _stores.clean_stale(root, uv_cache=tmp_path / "uvc") == []
    assert fresh.exists()
    assert not old.exists()


def test_the_passes_have_a_row_of_their_own(tmp_path: Path) -> None:
    """The record of passes is its own row, and the benchmarks' row does not
    count it again."""
    root = tmp_path / "root"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    passes = root / ".git" / "sqlearn-checks" / "passes"
    passes.mkdir(parents=True)
    (passes / f"{1:040x}.json").write_bytes(b"p" * 8192)
    store = _store(root, "the record of passes")
    assert store.path == passes
    assert "500" in store.bound
    assert "90 days" in store.bound
    records = _store(root, "the benchmarks' records and the logs")
    assert _stores.store_size(records) == _stores.size(records.path) - _stores.size(
        passes
    )


def test_a_record_being_written_is_never_stale(tmp_path: Path) -> None:
    """``_bench.save_record`` writes a ``tmp*.tmp`` into the records' folder
    before it replaces the record: a clean from another worktree meanwhile
    must leave it."""
    root = tmp_path / "root"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    records = root / ".git" / "sqlearn-checks"
    records.mkdir()
    writing = records / "tmpab12cd.tmp"
    writing.write_text("[")
    assert _stores.stale(root) == []
    assert _stores.clean_stale(root, uv_cache=tmp_path / "uvc") == []
    assert writing.exists()


NOW = 1_800_000_000.0
HOUR = 3600
DAY = 24 * HOUR


def _file(path: Path, nbytes: int, age: float) -> Path:
    """Make a file of `nbytes` whose access and modification are `age` old."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * nbytes)
    os.utime(path, (NOW - age, NOW - age))
    return path


def _unit(path: Path) -> int:
    """Return `path`'s size as ``trim_root`` measures it."""
    return _stores.size(path)


def test_trim_removes_the_oldest_past_a_bound(tmp_path: Path) -> None:
    """Only the oldest file goes, enough to come under the bound."""
    old = _file(tmp_path / "bazel-disk" / "cas" / "a", 100, 3 * DAY)
    mid = _file(tmp_path / "bazel-disk" / "cas" / "b", 100, 2 * DAY)
    new = _file(tmp_path / "bazel-disk" / "ac" / "c", 100, DAY)
    bound = _unit(mid) + _unit(new)
    removed = _stores.trim_root(tmp_path, NOW, {"bazel-disk": bound})
    assert removed == [old]
    assert not old.exists()
    assert mid.exists() and new.exists()


def test_trim_leaves_bazels_own_folders_of_the_disk_cache(tmp_path: Path) -> None:
    """``gc/`` and ``tmp/`` are Bazel's, old as they are."""
    gc = _file(tmp_path / "bazel-disk" / "gc" / "a", 100, 9 * DAY)
    tmp = _file(tmp_path / "bazel-disk" / "tmp" / "b", 100, 9 * DAY)
    _file(tmp_path / "bazel-disk" / "cas" / "c", 100, 9 * DAY)
    _stores.trim_root(tmp_path, NOW, {"bazel-disk": 0})
    assert gc.exists() and tmp.exists()


def test_trim_removes_a_uv_entry_whole_or_not_at_all(tmp_path: Path) -> None:
    """An unpacked wheel is judged by its newest file and goes with all of it."""
    mixed = tmp_path / "uv" / "archive-v0" / "x"
    _file(mixed / "a", 100, 5 * DAY)
    _file(mixed / "b", 100, 60)
    old = tmp_path / "uv" / "archive-v0" / "y"
    _file(old / "a", 100, 5 * DAY)
    _file(old / "b", 100, 4 * DAY)
    tag = _file(tmp_path / "uv" / "CACHEDIR.TAG", 10, 9 * DAY)
    removed = _stores.trim_root(tmp_path, NOW, {"uv": 0})
    assert removed == [old]
    assert not old.exists()
    assert (mixed / "a").exists() and (mixed / "b").exists()
    assert tag.exists()


def test_trim_removes_a_pixi_package_with_its_lock(tmp_path: Path) -> None:
    """A package and its ``.lock`` go together; a used one keeps its lock."""
    gone = tmp_path / "pixi" / "pkgs" / "old-1-0"
    _file(gone / "f", 100, 5 * DAY)
    _file(gone.with_name("old-1-0.lock"), 1, 5 * DAY)
    kept = tmp_path / "pixi" / "pkgs" / "new-1-0"
    _file(kept / "f", 100, 60)
    _file(kept.with_name("new-1-0.lock"), 1, 5 * DAY)
    repodata = _file(tmp_path / "pixi" / "repodata" / "r", 100, 9 * DAY)
    _stores.trim_root(tmp_path, NOW, {"pixi": 0})
    assert not gone.exists() and not gone.with_name("old-1-0.lock").exists()
    assert kept.exists() and kept.with_name("new-1-0.lock").exists()
    assert repodata.exists()


def test_trim_takes_the_repository_caches_content_alone(tmp_path: Path) -> None:
    """Bazel's own ``contents/`` is never trimmed."""
    mine = _file(tmp_path / "bazel-repo" / "content_addressable" / "a", 100, DAY)
    theirs = _file(tmp_path / "bazel-repo" / "contents" / "b", 100, 5 * DAY)
    _stores.trim_root(tmp_path, NOW, {"bazel-repo": 0})
    assert not mine.exists()
    assert theirs.exists()


def test_trim_keeps_what_was_read_within_an_hour(tmp_path: Path) -> None:
    """A file used in the last hour stays past any bound."""
    fresh = _file(tmp_path / "bazel-disk" / "cas" / "a", 100, 60)
    read = _file(tmp_path / "bazel-disk" / "cas" / "b", 100, 2 * DAY)
    os.utime(read, (NOW - 60, NOW - 2 * DAY))
    assert _stores.trim_root(tmp_path, NOW, {"bazel-disk": 0}) == []
    assert fresh.exists() and read.exists()


def test_trim_leaves_a_folder_it_has_no_bound_for(tmp_path: Path) -> None:
    """A folder not in the bounds is not touched."""
    kept = _file(tmp_path / "another" / "a", 100, 9 * DAY)
    _file(tmp_path / "uv" / "archive-v0" / "x" / "a", 100, 9 * DAY)
    _stores.trim_root(tmp_path, NOW, {"pixi": 0})
    assert kept.exists()
    assert (tmp_path / "uv" / "archive-v0" / "x" / "a").exists()


def _output_base(root: Path, name: str, workspace: Path, age: float) -> Path:
    """Make an output base of `root` recording `workspace`."""
    base = root / "bazel" / name
    _file(base / "DO_NOT_BUILD_HERE", 1, age).write_text(str(workspace))
    os.utime(base / "DO_NOT_BUILD_HERE", (NOW - age, NOW - age))
    return base


def test_trim_removes_an_orphaned_output_base(tmp_path: Path) -> None:
    """An output base whose checkout is gone goes; a live or recent one stays."""
    here = tmp_path / "checkout"
    here.mkdir()
    gone = _output_base(tmp_path, "aaa", tmp_path / "deleted", 2 * DAY)
    live = _output_base(tmp_path, "bbb", here, 2 * DAY)
    recent = _output_base(tmp_path, "ccc", tmp_path / "deleted", 60)
    _stores.trim_root(tmp_path, NOW, {})
    assert not gone.exists()
    assert live.exists()
    assert recent.exists()


def _install_base(root: Path, name: str, label: str) -> Path:
    """Make an install base of `root` for Bazel `label`, read just now and
    modified, as Bazel dates its files, ten years ahead of now."""
    base = root / "bazel" / "install" / name
    now = time.time()
    ahead = now + 10 * 365 * DAY
    base.mkdir(parents=True)
    (base / "build-label.txt").write_text(label)
    (base / "A-server.jar").write_bytes(b"x")
    for path in (base / "build-label.txt", base / "A-server.jar", base):
        os.utime(path, (now, ahead))
    return base


def _server(root: Path, name: str, install: Path, pid: int) -> Path:
    """Make an output base of `root` whose ``install`` link names `install`
    and whose server records `pid`, its checkout still there."""
    base = root / "bazel" / name
    (base / "server").mkdir(parents=True)
    (base / "DO_NOT_BUILD_HERE").write_text(str(root))
    (base / "install").symlink_to(install)
    (base / "server" / "server.pid.txt").write_text(f"{pid}\n")
    return base


def _dead_pid() -> int:
    """Return the pid of a process that has ended."""
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def _pin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin Bazel 9.3.3 for ``trim_root``."""
    (tmp_path / "pin").write_text("9.3.3\n")
    monkeypatch.setattr(_stores, "PINNED_BAZEL", tmp_path / "pin")


def _long_ago(_path: Path) -> float:
    """Say a folder was created a day before now."""
    return time.time() - DAY


def test_trim_removes_another_versions_install_base_no_live_server_uses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another version's install base that no live server uses goes, though
    it was read just now and Bazel dates its files ten years ahead; the pinned
    version's stays, with no server either."""
    _pin(tmp_path, monkeypatch)
    other = _install_base(tmp_path, "other", "9.0.0")
    pinned = _install_base(tmp_path, "pinned", "9.3.3")
    removed = _stores.trim_root(tmp_path, time.time(), {}, created=_long_ago)
    assert removed == [other]
    assert not other.exists()
    assert pinned.exists()


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="no symbolic link without privileges, and a server is never "
    "judged ended on Windows",
)
def test_trim_keeps_an_install_base_a_live_server_uses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another version's install base stays while an output base whose
    server is running links to it."""
    _pin(tmp_path, monkeypatch)
    used = _install_base(tmp_path, "used", "9.0.0")
    _server(tmp_path, "aaa", used, os.getpid())
    assert _stores.trim_root(tmp_path, time.time(), {}, created=_long_ago) == []
    assert used.exists()


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="no symbolic link without privileges, and a server is never "
    "judged ended on Windows",
)
def test_trim_keeps_an_install_base_a_dead_server_used_only_in_its_first_hour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A server that has ended keeps no install base: one created a day ago
    goes, one created within the hour (a client that has just unpacked it)
    stays."""
    _pin(tmp_path, monkeypatch)
    dead = _dead_pid()
    old = _install_base(tmp_path, "old", "9.0.0")
    new = _install_base(tmp_path, "new", "9.1.0")
    _server(tmp_path, "aaa", old, dead)
    _server(tmp_path, "bbb", new, dead)

    def created(path: Path) -> float:
        return _long_ago(path) if path == old else time.time()

    assert _stores.trim_root(tmp_path, time.time(), {}, created=created) == [old]
    assert new.exists()


def test_trim_keeps_a_just_unpacked_install_base_by_its_real_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no `created` given, an install base made just now is within its
    first hour by the folder's own creation time, so it stays."""
    _pin(tmp_path, monkeypatch)
    fresh = _install_base(tmp_path, "fresh", "9.0.0")
    assert _stores.trim_root(tmp_path, time.time(), {}) == []
    assert fresh.exists()


def test_trim_warns_past_the_total(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past the total, measured over the whole root, unbounded folders
    included, it says a warning whose Fix names what a person can do, removes
    nothing more, and still stamps the root."""
    kept = _file(tmp_path / "bazel-disk" / "cas" / "a", 100, 5 * DAY)
    base = _file(tmp_path / "bazel" / "abc" / "big", 100_000, 5 * DAY)
    monkeypatch.setattr(_stores, "TOTAL", _stores.size(tmp_path / "bazel"))
    said: list[str] = []
    assert (
        _stores.trim_root(tmp_path, NOW, {"bazel-disk": 10**9}, say=said.append) == []
    )
    assert len(said) == 1
    assert "Fix:" in said[0]
    assert "worktree" in said[0]
    assert "BOUNDS" in said[0]
    assert "in a day" in said[0]
    assert kept.exists() and base.exists()
    assert (tmp_path / ".trimmed").stat().st_mtime == NOW


def test_trim_within_the_total_says_nothing(tmp_path: Path) -> None:
    """Under the total there is no warning."""
    _file(tmp_path / "bazel-disk" / "cas" / "a", 100, 5 * DAY)
    said: list[str] = []
    _stores.trim_root(tmp_path, NOW, {"bazel-disk": 10**9}, say=said.append)
    assert said == []


def test_trim_stamps_the_root(tmp_path: Path) -> None:
    """The stamp's time is the time of the trim."""
    _stores.trim_root(tmp_path, NOW, {})
    assert (tmp_path / ".trimmed").stat().st_mtime == NOW


def test_no_ccache_store_is_left(tmp_path: Path) -> None:
    """Bazel builds DuckDB (part 5 of the build loop), so no ccache is a
    store: the page names no ccache row, and the daily clean removes the two
    ccaches DuckDB's CMake step kept from a cache root that still has them,
    used this hour or not, once, and nothing else of the root."""
    assert [name for name in _page_names() if "ccache" in name] == []
    _file(tmp_path / "duckdb-ccache" / "0" / "1" / "object", 100, 9 * DAY)
    _file(tmp_path / "duckdb-sanitize-ccache" / "stats", 100, 0)
    kept = _file(tmp_path / "bazel-disk" / "cas" / "a", 100, 0)
    removed = _stores.trim_root(tmp_path, NOW, {})
    assert sorted(removed) == [
        tmp_path / "duckdb-ccache",
        tmp_path / "duckdb-sanitize-ccache",
    ]
    assert not (tmp_path / "duckdb-ccache").exists()
    assert not (tmp_path / "duckdb-sanitize-ccache").exists()
    assert kept.exists()
    assert _stores.trim_root(tmp_path, NOW + DAY, {}) == []


def test_a_linked_ccache_store_is_left_alone(tmp_path: Path) -> None:
    """A duckdb-ccache that is a symbolic link is not the step's folder: the
    daily clean leaves the link, and the folder it leads to, untouched."""
    root = tmp_path / "root"
    root.mkdir()
    target = _file(tmp_path / "elsewhere" / "object", 100, 9 * DAY)
    (root / "duckdb-ccache").symlink_to(target.parent)
    assert _stores.trim_root(root, NOW, {}) == []
    assert (root / "duckdb-ccache").is_symlink()
    assert target.exists()


def test_due_once_a_day(tmp_path: Path) -> None:
    """Due with no stamp, not an hour after, due a day after."""
    assert _stores.due(tmp_path, NOW)
    _stores.trim_root(tmp_path, NOW, {})
    assert not _stores.due(tmp_path, NOW + HOUR)
    assert _stores.due(tmp_path, NOW + DAY)


def _junction(link: Path, target: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `link` lead to `target` as a Windows junction does: followed by
    ``resolve``, no symbolic link to ``is_symlink``, a junction to
    ``is_junction``. On Windows a real one; elsewhere, which has none, a
    symbolic link that the two questions see as Windows sees a junction."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))  # type: ignore[attr-defined]
        return
    link.symlink_to(target)
    is_symlink, is_junction = Path.is_symlink, Path.is_junction
    monkeypatch.setattr(
        Path, "is_symlink", lambda p: p != link and is_symlink(p), raising=True
    )
    monkeypatch.setattr(
        Path, "is_junction", lambda p: p == link or is_junction(p), raising=True
    )


def test_an_install_base_behind_a_junction_is_served(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows an output base's ``install`` is a junction, not a symbolic
    link: another version's install base it leads to stays while that output
    base's server runs."""
    _pin(tmp_path, monkeypatch)
    used = _install_base(tmp_path, "used", "9.0.0")
    base = tmp_path / "bazel" / "aaa"
    (base / "server").mkdir(parents=True)
    (base / "DO_NOT_BUILD_HERE").write_text(str(tmp_path))
    (base / "server" / "server.pid.txt").write_text(f"{os.getpid()}\n")
    _junction(base / "install", used, monkeypatch)
    assert _stores.trim_root(tmp_path, time.time(), {}, created=_long_ago) == []
    assert used.exists()


def test_the_trim_judges_bazels_output_root_where_it_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bazel's output root outside the cache root (the Windows machine's
    ``D:/sqb``) is judged there: an orphaned output base in it goes, and
    the cache root's own ``bazel/`` is not looked at."""
    root = tmp_path / "cache"
    outside = tmp_path / "sqb"
    gone = _output_base(outside, "aaa", tmp_path / "deleted", 2 * DAY)
    kept = _output_base(root, "bbb", tmp_path / "deleted", 2 * DAY)
    removed = _stores.trim_root(root, NOW, {}, output_root=outside / "bazel")
    assert removed == [gone]
    assert not gone.exists()
    assert kept.exists()


def test_trim_root_on_demand_trims_now_where_the_variables_say(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--trim-root`` trims the cache root ``SQ_CACHE`` names, though it was
    trimmed an hour ago, judging Bazel's output bases in
    ``SQ_BAZEL_OUTPUT_ROOT``; it names what it removed."""
    root = tmp_path / "cache"
    outside = tmp_path / "sqb"
    gone = _output_base(outside, "aaa", tmp_path / "deleted", 2 * DAY)
    root.mkdir()
    stamp = root / ".trimmed"
    stamp.touch()
    os.utime(stamp, (NOW - HOUR, NOW - HOUR))
    monkeypatch.setattr(_stores.time, "time", lambda: NOW)
    monkeypatch.setenv("SQ_CACHE", str(root))
    monkeypatch.setenv("SQ_BAZEL_OUTPUT_ROOT", str(outside / "bazel"))
    assert _stores.cli(["--trim-root"], tmp_path) == 0
    assert not gone.exists()
    assert stamp.stat().st_mtime == NOW
    assert f"removed {gone}" in capsys.readouterr().out


def _base_of(output_root: Path, name: str, checkout: Path, pid: int | None) -> Path:
    """Make an output base of `checkout` in `output_root`, its server
    recording `pid` when one is given."""
    base = output_root / name
    (base / "server").mkdir(parents=True)
    (base / "DO_NOT_BUILD_HERE").write_text(str(checkout))
    (base / "build.o").write_bytes(b"main's build")
    if pid is not None:
        (base / "server" / "server.pid.txt").write_text(f"{pid}\n")
    return base


def _filled_disk_cache(root: Path) -> Path:
    """Make a disk cache in `root` with an old and a just-used entry."""
    cache = root / "bazel-disk"
    _file(cache / "ac" / "00" / "old", 10, 30 * DAY)
    _file(cache / "cas" / "ff" / "new", 10, 0)
    return cache


def test_empty_disk_cache_removes_every_entry(tmp_path: Path) -> None:
    """Every entry goes, the one used a moment ago too, and the folder is
    named as removed."""
    cache = _filled_disk_cache(tmp_path)
    removed = _stores.empty_disk_cache(tmp_path, tmp_path / "checkout", shutdown=_never)
    assert removed == [cache]
    assert not cache.exists()


def test_empty_disk_cache_with_no_disk_cache_removes_nothing(tmp_path: Path) -> None:
    """A machine that never built has no disk cache: nothing to remove."""
    assert (
        _stores.empty_disk_cache(tmp_path, tmp_path / "checkout", shutdown=_never) == []
    )


def test_empty_disk_cache_keeps_the_output_base_and_downloads(tmp_path: Path) -> None:
    """``main``'s build (the output base) and Bazel's downloads stay, byte
    for byte."""
    _filled_disk_cache(tmp_path)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    base = _base_of(tmp_path / "bazel", "aaa", checkout, None)
    download = _file(tmp_path / "bazel-repo" / "content_addressable" / "x", 10, DAY)
    _stores.empty_disk_cache(tmp_path, checkout, shutdown=_never)
    assert (base / "build.o").read_bytes() == b"main's build"
    assert download.read_bytes() == b"x" * 10


def test_empty_disk_cache_shuts_this_checkouts_server_down(tmp_path: Path) -> None:
    """This checkout's running server is stopped, once, before the cache
    goes; a server that has ended is not asked."""
    _filled_disk_cache(tmp_path)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    _base_of(tmp_path / "bazel", "aaa", checkout, os.getpid())
    _base_of(tmp_path / "bazel", "bbb", tmp_path / "gone", _dead_pid())
    asked: list[Path] = []

    def shutdown(path: Path) -> int:
        asked.append(path)
        assert (tmp_path / "bazel-disk").exists()
        return 0

    _stores.empty_disk_cache(tmp_path, checkout, shutdown=shutdown)
    assert asked == [checkout]


def test_empty_disk_cache_refuses_while_another_checkouts_server_runs(
    tmp_path: Path,
) -> None:
    """Another checkout's running server may be building from the cache:
    refused with a ``Fix:`` naming its ``bazel shutdown``, nothing removed,
    no server stopped."""
    cache = _filled_disk_cache(tmp_path)
    checkout = tmp_path / "checkout"
    other = tmp_path / "other"
    checkout.mkdir()
    other.mkdir()
    _base_of(tmp_path / "bazel", "aaa", other, os.getpid())
    with pytest.raises(ValueError, match=r"(?s)Fix: .*bazel shutdown.*other"):
        _stores.empty_disk_cache(tmp_path, checkout, shutdown=_never)
    assert (cache / "ac" / "00" / "old").exists()


def test_empty_disk_cache_refuses_when_the_shutdown_fails(tmp_path: Path) -> None:
    """A server that would not stop keeps the cache: refused, nothing
    removed."""
    cache = _filled_disk_cache(tmp_path)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    _base_of(tmp_path / "bazel", "aaa", checkout, os.getpid())
    with pytest.raises(ValueError, match="Fix: "):
        _stores.empty_disk_cache(tmp_path, checkout, shutdown=lambda _: 1)
    assert (cache / "cas" / "ff" / "new").exists()


def test_empty_disk_cache_on_the_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--empty-disk-cache`` names what went and exits 0; a refusal is its
    message and exit 2."""
    calls: list[tuple[Path, Path]] = []

    def empty(root: Path, checkout: Path, **_: object) -> list[Path]:
        calls.append((root, checkout))
        return [root / "bazel-disk"]

    monkeypatch.setattr(_stores, "cache_root_of", lambda _: tmp_path / "root")
    monkeypatch.setattr(_stores, "empty_disk_cache", empty)
    assert _stores.cli(["--empty-disk-cache"], tmp_path) == 0
    assert calls == [(tmp_path / "root", tmp_path)]
    assert f"removed {tmp_path / 'root' / 'bazel-disk'}" in capsys.readouterr().out

    def refuse(*_: object, **__: object) -> list[Path]:
        raise ValueError("refused.\nFix: do this")

    monkeypatch.setattr(_stores, "empty_disk_cache", refuse)
    assert _stores.cli(["--empty-disk-cache"], tmp_path) == 2
    assert "Fix: do this" in capsys.readouterr().out


def _never(checkout: Path) -> int:
    """A shutdown that must not be asked."""
    raise AssertionError(f"shutdown asked for {checkout}")
