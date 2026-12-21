"""The Mac's stores, with their sizes and ages (``just stores``).

A store is a cache or a build folder. ``docs/architecture/stores.md`` lists
them all, each with an owner, a bound and what removes it; ``stores`` is the
Mac's rows of that page, in its order, and ``report`` prints them. This module
imports the standard library only.
"""

import contextlib
import datetime
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

COPY_PREFIX = "sq-check-"
"""The folders ``engine/bazel/check_main.py``'s ``copy_root`` makes in the
system's temporary folder, when the test's own lies under a checkout's
settings; the check removes its own, and one it left is stale after
``COPY_HOURS``."""

COPY_HOURS = 24
"""A check's copy made more than this many hours ago is stale: no check
runs for a day (ruling 14 of part 7a)."""

RETIRED = (
    ("build", "cpython-*"),
    ("build", "coverage-*"),
    ("build", "audit-self"),
    ("engine", "build"),
    ("engine", ".compiler-stamp"),
    (".", ".venvs"),
    ("docs", "_build"),
    ("docs/_static", "mathjax"),
    ("docs/_static", ".mathjax.*"),
)
"""What CMake's build, the old selection and the old commands left in the
checkout, as (folder, pattern): nothing makes any of them since part 7 of
the move to Bazel (#106), so each is stale whatever its age, and
``clean local stale`` removes it once. ``build/module/`` and
``build/profiles/`` are made still, and stay."""

RETIRED_RECORDS = ("sqlearn-passed", "sqlearn-validation")
"""The old commands' records in git's common directory, beside
``sqlearn-checks``: the passed trees and the validation runners' records,
which nothing writes or reads since part 7."""

RECORDS = "sqlearn-checks"
"""The records' folder in git's common directory."""

KEPT_RECORDS = ("bench-*", "profile-*", "logs", "passes", "*.tmp")
"""What of ``RECORDS`` is made still: the benchmarks' and profiles' records
(``validation/_bench.py``), the record of passes (``validation/_passes.py``,
which ``trim_passes`` holds to its bound), a record being written
(``save_record``'s ``tmp*.tmp``, which another worktree's clean must not cut
from under it) and the commands' closing tables (``validation/_command.py``'s
``logs``). Every other entry is an old check's record, stale."""

BAZEL_OUTPUT_ROOT = "bazel"
"""Bazel's output root in the cache root, as ``.bazelrc.cache``'s ``startup
--output_user_root`` gives it (``tools/bazel_cache_rc.sh``): its install base,
and one output base a checkout."""

BAZEL_DISK_CACHE = "bazel-disk"
"""Bazel's disk cache in the cache root, as ``.bazelrc.cache``'s
``--disk_cache`` gives it, shared by every checkout."""

BAZEL_REPOSITORY_CACHE = "bazel-repo"
"""Bazel's repository cache in the cache root, as ``.bazelrc.cache``'s
``--repository_cache`` gives it: the rule sets' downloads, and the repo
contents cache under ``contents/``."""

RETIRED_STORES = ("duckdb-ccache", "duckdb-sanitize-ccache")
"""The folders of the cache root that DuckDB's CMake step kept, its ccache
and the sanitized DuckDB's: nothing uses either since Bazel builds DuckDB
(part 5 of the build loop), so ``trim_root`` removes each it finds, whatever
its age, once."""

CACHE_ROOT_SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "cache_root.sh"
"""The script that names the cache root when ``SQ_CACHE`` does not."""

_BLOCK = 512
"""The unit of ``st_blocks``, whatever the file system's block size."""


@dataclass(frozen=True)
class Store:
    """One cache or build folder on this machine.

    Attributes
    ----------
    name : str
        The name in the first column of the page's Mac table.
    path : Path
        Where it is.
    created_by : str
        What creates it.
    bound : str
        What limits its size.
    cleaned_by : str
        What removes it, today.
    also : tuple of Path
        Other paths that count in its size, beside `path`.
    exclude : tuple of Path
        Paths under `path` that another store counts.
    pattern : str
        When given, only the direct children of `path` that match it count,
        and `path` itself is not the store's.
    """

    name: str
    path: Path
    created_by: str
    bound: str
    cleaned_by: str
    also: tuple[Path, ...] = ()
    exclude: tuple[Path, ...] = ()
    pattern: str = ""


def _git_dir(root: Path) -> Path:
    """Return git's common directory for `root`, or ``root/.git``."""
    fallback = root / ".git"
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--git-common-dir"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return fallback
    return (root / out) if out else fallback


def _tool_path(command: Sequence[str], fallback: Path) -> Path:
    """Return the folder a tool prints for `command`, or `fallback`."""
    try:
        out = subprocess.run(
            command, check=True, capture_output=True, text=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return fallback
    return Path(out) if out else fallback


def _uv_cache() -> Path:
    """Return uv's cache folder: ``uv`` in the cache root when ``SQ_CACHE`` is
    set, else as ``uv cache dir`` names it."""
    if root := os.environ.get("SQ_CACHE"):
        return Path(root) / "uv"
    return _tool_path(["uv", "cache", "dir"], Path.home() / ".cache" / "uv")


def _pixi_cache() -> Path:
    """Return pixi's cache folder: what its variables name, else ``pixi`` in the
    cache root when ``SQ_CACHE`` is set, else its default."""
    for name in ("PIXI_CACHE_DIR", "RATTLER_CACHE_DIR"):
        if named := os.environ.get(name):
            return Path(named)
    if root := os.environ.get("SQ_CACHE"):
        return Path(root) / "pixi"
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "rattler" / "cache"


def _temp() -> Path:
    """Return the system's temporary folder, where ``check_main.copy_root``
    makes its copies (``tempfile.mkdtemp``)."""
    return Path(tempfile.gettempdir())


def cache_root_of(root: Path) -> Path:
    """Return the cache root: ``SQ_CACHE`` when set, else what
    ``tools/cache_root.sh`` says for the checkout at `root`.

    Raises
    ------
    ValueError
        When the script refuses, with its message and ``Fix:`` line.
    """
    if named := os.environ.get("SQ_CACHE"):
        return Path(named)
    try:
        done = subprocess.run(
            ["bash", str(CACHE_ROOT_SCRIPT)],
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as error:
        message = f"{CACHE_ROOT_SCRIPT} could not run: {error}"
        raise ValueError(f"{message}\nFix: run it with bash on the PATH") from error
    if done.returncode != 0:
        raise ValueError(done.stderr.strip())
    return Path(done.stdout.strip())


def _wheels(uv_cache: Path) -> Path:
    """Return the folder of uv's cache holding sqlearn's editable wheels."""
    return uv_cache / "sdists-v11" / "editable"


def stores(
    root: Path,
    uv_cache: Path | None = None,
    pixi_cache: Path | None = None,
    bazel_output_root: Path | None = None,
    bazel_disk_cache: Path | None = None,
    bazel_repository_cache: Path | None = None,
    temp: Path | None = None,
    cache_root: Path | None = None,
) -> list[Store]:
    """Return the Mac's stores for the checkout at `root`, in the page's order.

    Parameters
    ----------
    root : Path
        The checkout.
    uv_cache : Path, optional
        uv's cache folder; ``uv cache dir`` names it when omitted.
    pixi_cache : Path, optional
        pixi's cache folder; its variables or its default name it when omitted.
    bazel_output_root : Path, optional
        Bazel's output root, its output bases and install bases;
        :data:`BAZEL_OUTPUT_ROOT` of the cache root when omitted.
    bazel_disk_cache : Path, optional
        Bazel's disk cache; :data:`BAZEL_DISK_CACHE` of the cache root when
        omitted.
    bazel_repository_cache : Path, optional
        Bazel's repository cache; :data:`BAZEL_REPOSITORY_CACHE` of the cache root when
        omitted.
    temp : Path, optional
        The system's temporary folder, the checks' copies' place; ``_temp``
        when omitted.
    cache_root : Path, optional
        The cache root, a row of its own, which holds Bazel's stores;
        :func:`cache_root_of` names it when omitted.

    Returns
    -------
    list of Store
        One per row of the page's Mac table.
    """
    pixi = pixi_cache or _pixi_cache()
    uv = uv_cache or _uv_cache()
    wheels = _wheels(uv)
    git = _git_dir(root)
    caches = cache_root or cache_root_of(root)
    output_root = bazel_output_root or caches / BAZEL_OUTPUT_ROOT
    disk_cache = bazel_disk_cache or caches / BAZEL_DISK_CACHE
    repository_cache = bazel_repository_cache or caches / BAZEL_REPOSITORY_CACHE
    return [
        Store(
            "build/module/",
            root / "build" / "module",
            "build local module (Bazel's //engine/module:site, copied)",
            "one, about 80 MB",
            "clean local builds; build local module deep empties it first",
        ),
        Store(
            "build/profiles/",
            root / "build" / "profiles",
            "profile=yes bench local <program> (validation/_profile.py)",
            "the five newest recordings a program",
            "the profile, at its sixth; clean local builds",
        ),
        Store(
            "dist/",
            root / "dist",
            "build local package (Bazel's //engine/wheel:wheel, copied)",
            "one wheel",
            "build local package, at each run; clean local builds",
        ),
        Store(
            "the linters' caches",
            root / ".ruff_cache",
            (
                "fmt local python and markdown, pre-commit typed in the checkout;"
                " mypy and coverage run by hand"
            ),
            "the tools' own",
            "clean local builds",
            also=(
                root / ".rumdl_cache",
                root / ".mypy_cache",
                root / ".coverage",
                # coverage's parallel files, which the cleaner removes too.
                *sorted(root.glob(".coverage.*")),
                root / "htmlcov",
            ),
        ),
        Store(
            ".venv/",
            root / ".venv",
            "uv sync",
            "one",
            "nothing (uv sync remakes it)",
        ),
        Store(
            "The cache root",
            caches,
            "every command of just and of tools/bin/bazel",
            f"{_human(TOTAL)} in all (TOTAL): past it, a warning with a Fix: line",
            "the daily clean (trim_root), at a command's end when .trimmed "
            "is a day old",
        ),
        Store(
            ".trimmed",
            caches / STAMP,
            "the daily clean",
            "one file",
            "nothing (its time is the last clean)",
        ),
        Store(
            "bazel/",
            output_root,
            "every command of tools/bin/bazel",
            "one output base a checkout, one install base a Bazel version",
            "the daily clean: a gone checkout's output base, another version's "
            "install base that no running server uses, created over an hour "
            "ago; by hand: tools/bin/bazel clean --expunge",
        ),
        Store(
            "bazel-disk/",
            disk_cache,
            "every build of tools/bin/bazel",
            f"{BOUNDS[BAZEL_DISK_CACHE] // 2**30} GiB (2**30 bytes), 7 days unused",
            "Bazel, when its server is idle; the daily clean (ac/, cas/)",
        ),
        Store(
            "bazel-repo/",
            repository_cache,
            "tools/bin/bazel fetch, and any command that fetches",
            "10 GB of content_addressable/; contents/ 14 days unused",
            "the daily clean (content_addressable/); Bazel (contents/)",
        ),
        Store(
            "uv's sqlearn wheels",
            wheels,
            "uv sync, one a commit",
            "ten a checkout, the newest alone after a green verify",
            "every command, verify local when it passes, clean local stale",
        ),
        Store(
            "uv's cache, the rest",
            uv,
            "every project run through just",
            f"{_human(BOUNDS['uv'])} (BOUNDS)",
            "the daily clean, whole entries of archive-v0/ and builds-v0/",
            exclude=(wheels,),
        ),
        Store(
            "tools/.pixi/",
            root / "tools" / ".pixi",
            "tools/fetch.sh",
            "one, what the lock names",
            "nothing (tools/fetch.sh remakes it)",
            also=(root / "tools" / "bin",),
        ),
        Store(
            "tools/.pixi-bin/",
            root / "tools" / ".pixi-bin",
            "tools/fetch.sh",
            "pixi, gitleaks, bazel and buildifier, one of each",
            "nothing (tools/fetch.sh remakes it)",
        ),
        Store(
            "pixi's cache",
            pixi,
            "tools/fetch.sh",
            f"{_human(BOUNDS['pixi'])} (BOUNDS)",
            "the daily clean, whole pkgs/ entries with their .lock file",
        ),
        Store(
            ".bazelrc.cache",
            root / ".bazelrc.cache",
            "tools/bin/bazel, before every command (tools/bazel_cache_rc.sh)",
            "one file",
            "nothing (rewritten when its text changes)",
        ),
        Store(
            "compile_commands.json",
            root / "compile_commands.json",
            "just build local database (bazel run //engine/bazel:compile_commands)",
            "one file",
            "nothing (the next run rewrites it; by hand: rm)",
        ),
        Store(
            ".cache/",
            root / ".cache",
            "clangd's index, when it reads the root's compile_commands.json",
            "one shard a file indexed",
            "nothing (by hand: rm -rf)",
        ),
        Store(
            "the benchmarks' records and the logs",
            git / RECORDS,
            "bench local (bench-*, profile-*), every command (logs/)",
            "each benchmark's newest few, the ten newest logs",
            "the benchmarks and the commands; clean local stale (the rest)",
            exclude=(git / RECORDS / "passes",),
        ),
        Store(
            "the record of passes",
            git / RECORDS / "passes",
            "just loop (validation/_passes.py): one <tree>.json a tree passed",
            "the 500 newest records, none older than 90 days",
            "the loop; the daily clean and clean local stale (trim_passes)",
        ),
        Store(
            f"{COPY_PREFIX}*",
            temp or _temp(),
            "a check whose own scratch folder lies under a checkout's settings "
            "(engine/bazel/check_main.py's copy_root)",
            "one a check while it runs",
            f"the check; clean local stale (made {COPY_HOURS} hours ago)",
            pattern=f"{COPY_PREFIX}*",
        ),
    ]


def size(path: Path) -> int:
    """Return the bytes `path` takes on disk, 0 when it is absent.

    Parameters
    ----------
    path : Path
        A file or a folder. Symlinks, and Windows' junctions, count as
        themselves and are not followed.

    Returns
    -------
    int
        The blocks allocated to everything under `path`, in bytes; on
        Windows, whose stat gives no blocks, the files' own sizes.
    """
    try:
        info = path.lstat()
    except OSError:
        return 0
    # Windows' stat has no st_blocks: there a file counts its bytes.
    blocks = getattr(info, "st_blocks", None)
    total = info.st_size if blocks is None else blocks * _BLOCK
    if path.is_symlink() or path.is_junction() or not path.is_dir():
        return total
    try:
        with os.scandir(path) as entries:
            children = [Path(entry.path) for entry in entries]
    except OSError:
        return total
    return total + sum(size(child) for child in children)


def store_size(store: Store) -> int:
    """Return the bytes `store` takes: its paths, less what it excludes.

    Parameters
    ----------
    store : Store
        The store to measure.

    Returns
    -------
    int
        ``size`` of `path` and of each of `also`, less ``size`` of each of
        `exclude`; with a `pattern`, ``size`` of each child of `path` that
        matches it.
    """
    if store.pattern:
        return sum(size(p) for p in sorted(store.path.glob(store.pattern)))
    total = sum(size(p) for p in (store.path, *store.also))
    return total - sum(size(p) for p in store.exclude)


def _children(folder: Path) -> list[Path]:
    """Return the real directories directly under `folder`, sorted."""
    try:
        with os.scandir(folder) as entries:
            found = [Path(e.path) for e in entries if e.is_dir(follow_symlinks=False)]
    except OSError:
        return []
    return sorted(found)


def _copies(temp: Path, now: float) -> list[Path]:
    """Return the checks' copies in `temp` made more than ``COPY_HOURS``
    before `now`.

    A copy is judged by its own folder's time, set when ``mkdtemp`` made it
    and ``root`` was put in it, never by ``root``'s: ``copytree`` gives that
    the copied folder's time, days old for a running check's copy.
    """
    cutoff = now - COPY_HOURS * 3600
    found = []
    for folder in _children(temp):
        if not folder.name.startswith(COPY_PREFIX):
            continue
        with contextlib.suppress(OSError):
            if folder.lstat().st_mtime < cutoff:
                found.append(folder)
    return found


def _real(path: Path) -> bool:
    """Return whether `path` is there and no symlink."""
    return path.exists() and not path.is_symlink()


def _linked(base: Path, root: Path) -> bool:
    """Return whether `base`, or any folder between `root` and it, is a
    symlink, or `base` lies outside `root` once resolved."""
    if not base.is_relative_to(root):
        return True
    parts = base.relative_to(root).parts
    if any((root.joinpath(*parts[: i + 1])).is_symlink() for i in range(len(parts))):
        return True
    return not base.resolve().is_relative_to(root.resolve())


def _retired(root: Path) -> list[Path]:
    """Return what ``RETIRED``, ``RETIRED_RECORDS`` and ``RECORDS`` beside
    ``KEPT_RECORDS`` find, files and folders, never a symlink nor anything
    under one."""
    found = []
    for folder, pattern in RETIRED:
        base = root / folder
        if _linked(base, root) or not base.is_dir():
            continue
        found += [p for p in sorted(base.glob(pattern)) if not p.is_symlink()]
    git = _git_dir(root)
    found += [git / name for name in RETIRED_RECORDS if _real(git / name)]
    records = git / RECORDS
    if records.is_dir() and not records.is_symlink():
        found += [
            p
            for p in sorted(records.iterdir())
            if not p.is_symlink() and not any(p.match(kept) for kept in KEPT_RECORDS)
        ]
    return found


def stale(
    root: Path,
    *,
    temp: Path | None = None,
    now: float | None = None,
) -> list[Path]:
    """Return what is stale of the checkout at `root`, and the checks' copies.

    Parameters
    ----------
    root : Path
        The checkout.
    temp : Path, optional
        The system's temporary folder; ``_temp`` when omitted.
    now : float, optional
        The moment the copies' ages count to; the clock's when omitted.

    Returns
    -------
    list of Path
        What ``RETIRED`` names in the checkout, and in git's common
        directory ``RETIRED_RECORDS`` and every entry of ``RECORDS`` but
        ``KEPT_RECORDS``, files and folders, whatever their age; in `temp`, a
        check's copy (``COPY_PREFIX``) made more than ``COPY_HOURS`` before
        `now`. Symlinks are never listed.
    """
    found = _retired(root)
    found += _copies(temp or _temp(), time.time() if now is None else now)
    return found


def _removable(path: Path, root: Path, temp: Path) -> bool:
    """Return whether `path` is what ``stale`` may remove: a check's copy
    directly in `temp`, or a retired file or folder directly in its base,
    the base no symlink."""
    if not _real(path):
        return False
    if path.parent == temp and path.name.startswith(COPY_PREFIX):
        return path.is_dir()
    return path in _retired(root)


def shown(folder: Path, root: Path) -> str:
    """Return `folder` as said: from `root` when under it, else whole."""
    return str(folder.relative_to(root) if folder.is_relative_to(root) else folder)


def _removed(path: Path) -> bool:
    """Remove the file or folder `path`, read-only files too: a check's copy
    is read-only.

    Return whether it went; one that cannot (another user's, on a shared
    temporary folder) is left for the next time, as ``trim`` leaves one.
    """
    try:
        if not path.is_dir():
            path.unlink()
            return True
        for inner in [path, *path.rglob("*")]:
            if not inner.is_symlink():
                inner.chmod(inner.lstat().st_mode | stat.S_IWUSR)
        shutil.rmtree(path)
    except OSError:
        return False
    return True


def _wheel_count(folder: Path) -> int:
    """Return how many ``sqlearn-*.whl`` files are under `folder`, links not
    followed."""
    return sum(
        1
        for _, _, files in os.walk(folder)
        for name in files
        if name.startswith("sqlearn-") and name.endswith(".whl")
    )


COPIES = 10
"""How many built copies of sqlearn uv may hold between two green runs: a
failed one stays while it is being fixed. A copy of the build backend's
editable wheel is a few kilobytes; one of scikit-build-core's, before the move
to Bazel, about 13 MB."""


def _ours(copy: Path, root: Path) -> bool:
    """Return whether the built `copy` is of the checkout at `root`.

    The build backend's editable wheel holds ``sqlearn.pth``, its first line
    the checkout's ``src``; scikit-build-core's, before it, an ``_editable``
    module naming ``src/sqlearn/``.
    """
    for wheel in copy.glob("sqlearn-*.whl"):
        with contextlib.suppress(OSError, zipfile.BadZipFile, KeyError):
            with zipfile.ZipFile(wheel) as archive:
                names = archive.namelist()
                if "sqlearn.pth" in names:
                    lines = archive.read("sqlearn.pth").decode().splitlines()
                    if lines[:1] == [str(root / "src")]:
                        return True
                hooks = [n for n in names if n.startswith("_editable")]
                text = b"".join(archive.read(n) for n in hooks)
            if f"{root}/src/sqlearn/".encode() in text:
                return True
    return False


def oldest(
    keep: int, uv_cache: Path | None = None, root: Path | None = None
) -> list[Path]:
    """Return uv's built copies of sqlearn but the `keep` newest, oldest first.

    uv keeps one for every commit built and removes none. The cache is every
    project's, so a folder is listed only when it is a real one that holds a
    wheel of sqlearn, and never the one uv's own record (``revision.rev``)
    names.

    Parameters
    ----------
    keep : int
        How many are kept of each checkout's.
    uv_cache : Path, optional
        uv's cache folder; ``uv cache dir`` names it when omitted.
    root : Path, optional
        The one checkout whose copies are listed; every one's when omitted.

    Returns
    -------
    list of Path
        The folders.
    """
    base = _wheels(uv_cache or _uv_cache())
    found = []
    for project in sorted(base.iterdir()) if base.is_dir() else []:
        if project.is_symlink() or not project.is_dir():
            continue
        copies = sorted(
            (
                p
                for p in project.iterdir()
                if p.is_dir() and not p.is_symlink() and any(p.glob("sqlearn-*.whl"))
            ),
            key=lambda p: p.stat().st_mtime,
        )
        if root is not None and not any(_ours(c, root) for c in copies[-1:]):
            continue
        record = project / "revision.rev"
        named = record.read_bytes() if record.is_file() else b""
        found += [c for c in copies[:-keep] if c.name.encode() not in named]
    return found


def trim(
    keep: int, uv_cache: Path | None = None, root: Path | None = None
) -> list[Path]:
    """Remove what ``oldest`` lists.

    Parameters
    ----------
    keep, uv_cache, root
        As ``oldest`` takes them.

    Returns
    -------
    list of Path
        The folders removed; one that cannot be is left for the next time.
    """
    removed = []
    for copy in oldest(keep, uv_cache, root):
        with contextlib.suppress(OSError):
            shutil.rmtree(copy)
            removed.append(copy)
    return removed


BOUNDS_BY_PLATFORM = {
    "macos": {
        BAZEL_DISK_CACHE: 12 * 2**30,
        BAZEL_REPOSITORY_CACHE: 4 * 10**9,
        "uv": 3 * 10**9,
        "pixi": 2_500_000_000,
    },
    "linux": {
        BAZEL_DISK_CACHE: 10 * 2**30,
        BAZEL_REPOSITORY_CACHE: 4 * 10**9,
        "uv": 2 * 10**9,
        "pixi": 2 * 10**9,
    },
    "windows": {
        BAZEL_DISK_CACHE: 10 * 2**30,
        BAZEL_REPOSITORY_CACHE: 4 * 10**9,
        "uv": 2 * 10**9,
        "pixi": 2 * 10**9,
    },
}
"""The bound, in bytes, of each folder of the cache root that ``trim_root``
keeps, one set a machine (Tomas, 2026-12-15: "make it 30+25+25"): the Mac,
the Linux machine and the Windows VM. The oldest files past a bound are
removed. ``bazel-repo`` is bounded by its ``content_addressable/`` alone,
``contents/`` being Bazel's own. The disk cache's is ``.bazelrc``'s
``common:<os>`` ``12G`` or ``10G``, Bazel's ``G`` being 2**30 bytes (its
``ByteSizeConverter``); the others are in GB, 10**9 bytes."""

TOTAL_BY_PLATFORM = {
    "macos": 30 * 10**9,
    "linux": 25 * 10**9,
    "windows": 25 * 10**9,
}
"""What the whole cache root of each machine may hold after ``trim_root``,
every folder of it counted (Bazel's output and install bases among them,
which no bound of ``BOUNDS_BY_PLATFORM`` holds); past it ``trim_root`` warns
and removes nothing more. A machine's bounds and an output base of 6 to 7 GB
fit its total, the Linux and Windows ones with 6 GB."""


def machine(system: str) -> str:
    """The name of a machine's row in ``BOUNDS_BY_PLATFORM``.

    Parameters
    ----------
    system : str
        A ``sys.platform`` value.

    Returns
    -------
    str
        ``"windows"`` for ``win32``, ``"linux"`` for ``linux``, else
        ``"macos"`` (the Mac is the default; no other system runs this).
    """
    if system == "win32":
        return "windows"
    if system.startswith("linux"):
        return "linux"
    return "macos"


BOUNDS = BOUNDS_BY_PLATFORM[machine(sys.platform)]
"""The running machine's bounds, in bytes: its row of ``BOUNDS_BY_PLATFORM``,
chosen by ``sys.platform``."""

TOTAL = TOTAL_BY_PLATFORM[machine(sys.platform)]
"""The running machine's total, in bytes: its row of ``TOTAL_BY_PLATFORM``."""

STAMP = ".trimmed"
"""The file in the cache root whose time is the last ``trim_root``."""

DAY = 24 * 3600
"""How long ``due`` waits between two trims, in seconds."""

RECENT = 3600
"""Nothing read or written within this many seconds is removed."""


PINNED_BAZEL = Path(__file__).resolve().parents[1] / ".bazelversion"
"""The file naming the Bazel version the checkout pins."""


def due(root: Path, now: float) -> bool:
    """Return whether the cache root `root` is due a ``trim_root``: its
    ``.trimmed`` stamp is missing or a day old at `now`. One ``stat``."""
    try:
        return now - (root / STAMP).stat().st_mtime >= DAY
    except OSError:
        return True


def _last_use(path: Path) -> float:
    """Return when `path` was last read or written: the newer of its access
    and modification times, macOS updating the access time lazily."""
    try:
        info = path.lstat()
    except OSError:
        return 0.0
    return max(info.st_atime, info.st_mtime)


def _tree_use(path: Path) -> float:
    """Return the newest `_last_use` of `path` and everything under it."""
    newest = _last_use(path)
    if path.is_dir() and not path.is_symlink():
        for folder, folders, files in os.walk(path):
            for name in (*folders, *files):
                newest = max(newest, _last_use(Path(folder) / name))
    return newest


UNITS: dict[str, tuple[str, ...]] = {
    BAZEL_DISK_CACHE: ("ac", "cas"),
    BAZEL_REPOSITORY_CACHE: ("content_addressable",),
    "uv": ("archive-v0", "builds-v0"),
    "pixi": ("pkgs",),
}
"""Where under each bounded folder ``trim_root`` removes. Bazel's two caches
are content-addressed, so a file is a unit (``gc/`` and ``tmp/`` of the disk
cache, and ``contents/`` of the repository cache, are Bazel's own). In uv's
cache an unpacked wheel under ``archive-v0/`` and a build under ``builds-v0/``
are each one entry, and in pixi's an extracted package under ``pkgs/`` is one,
beside its ``.lock`` file: a unit goes whole or stays whole, never half, and
each of uv's and pixi's other folders (their indexes, downloads and
environments) is left alone."""

_FILE_UNITS = (BAZEL_DISK_CACHE, BAZEL_REPOSITORY_CACHE)


def _units(folder: Path, name: str) -> list[tuple[float, int, list[Path]]]:
    """Return (last use, size, paths) of each unit of the bounded folder
    `folder` called `name`, oldest first.

    A unit's last use is the newest in its whole tree, and its paths are the
    unit and, for a pixi package, its ``.lock`` file.
    """
    found = []
    for part in UNITS.get(name, ()):
        base = folder / part
        if name in _FILE_UNITS:
            paths = [Path(w) / f for w, _, fs in os.walk(base) for f in fs]
        else:
            paths = [c for c in _children(base) if not c.is_symlink()]
        for path in paths:
            lock = path.with_name(path.name + ".lock")
            both = [path, lock] if name == "pixi" and lock.is_file() else [path]
            found.append((_tree_use(path), sum(size(x) for x in both), both))
    return sorted(found, key=lambda unit: unit[0])


def _trim_folder(folder: Path, name: str, bound: int, now: float) -> list[Path]:
    """Remove the oldest units of `folder` until its units hold `bound` bytes
    or less, never one used within ``RECENT`` of `now`; a unit that cannot be
    removed whole is left for the next day."""
    units = _units(folder, name)
    total = sum(nbytes for _, nbytes, _ in units)
    removed = []
    for used, nbytes, paths in units:
        if total <= bound or now - used < RECENT:
            break
        if not all(_removed(path) for path in paths):
            continue
        total -= nbytes
        removed += paths
    return removed


def _file_text(path: Path) -> str | None:
    """Return the stripped text of `path`, or None when unreadable."""
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None


def _pinned_bazel() -> str | None:
    """Return the Bazel version the checkout pins, or None when unknown."""
    return _file_text(PINNED_BAZEL) or None


def _created(path: Path) -> float:
    """Return when the folder `path` was created: its birth time where the
    platform keeps one, else its status-change time; 0 when unreadable."""
    try:
        info = path.lstat()
    except OSError:
        return 0.0
    return float(getattr(info, "st_birthtime", info.st_ctime))


def _alive(pid_file: Path) -> bool:
    """Return whether the Bazel server whose pid `pid_file` records is
    running: a signal 0 reaches it, or it is another user's. On Windows,
    where no signal 0 exists, every recorded server counts as running."""
    text = _file_text(pid_file)
    if text is None or not text.isdigit() or int(text) <= 0:
        return False
    if sys.platform == "win32":
        return True
    try:
        os.kill(int(text), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _served(output_root: Path) -> set[Path]:
    """Return the real paths of the install bases that a running server
    uses: each output base of `output_root` links its own (``install``), and
    records its server's pid in ``server/server.pid.txt``. On Windows the
    link is a junction, which ``is_symlink`` does not see."""
    used = set()
    for base in _children(output_root):
        link = base / "install"
        if base.name == "install" or not (link.is_symlink() or link.is_junction()):
            continue
        if _alive(base / "server" / "server.pid.txt"):
            with contextlib.suppress(OSError, RuntimeError):
                used.add(link.resolve())
    return used


def _stale_bazel(
    output_root: Path, now: float, created: Callable[[Path], float] = _created
) -> list[Path]:
    """Return what of Bazel's output root `output_root` is stale.

    Each output base whose recorded checkout no longer exists and that was
    not used within ``RECENT`` of `now`; and each install base that is not
    the pinned version's, that no running server uses (``_served``), and
    whose folder was not created within ``RECENT`` of `now`, by `created`,
    so that a client that has just unpacked one keeps it until its server
    starts. Neither the access nor the modification times of an install base
    count: judging reads them, and Bazel dates its files ten years ahead.
    """
    found = []
    pinned = _pinned_bazel()
    for base in _children(output_root):
        if base.name == "install":
            if pinned is None:
                continue
            served = _served(output_root)
            for install in _children(base):
                label = _file_text(install / "build-label.txt")
                if (
                    label is not None
                    and label != pinned
                    and install.resolve() not in served
                    and now - created(install) >= RECENT
                ):
                    found.append(install)
            continue
        recorded = _file_text(base / "DO_NOT_BUILD_HERE")
        gone = recorded and not Path(recorded).exists()
        if gone and now - _tree_use(base) >= RECENT:
            found.append(base)
    return found


def _say_out(text: str) -> None:
    """Print `text` to standard output."""
    print(text, flush=True)  # noqa: T201


def trim_root(
    root: Path,
    now: float,
    bounds: Mapping[str, int] = BOUNDS,
    *,
    say: Callable[[str], None] = _say_out,
    created: Callable[[Path], float] = _created,
    output_root: Path | None = None,
) -> list[Path]:
    """Keep the cache root `root` within its bounds, then stamp it.

    Removes, oldest first by last use (the newer of access and modification
    time), the files past each bound of `bounds` (``bazel-repo`` its
    ``content_addressable/`` alone), every Bazel output base whose checkout no
    longer exists, never anything used within the last hour, and every Bazel
    install base but the pinned version's that no running server uses and
    that was not created within the last hour; and ``RETIRED_STORES``, each
    it finds, whatever its age.
    Writes ``.trimmed``, also when it warns. Past ``TOTAL``, the whole root
    measured after trimming, it says a warning with a ``Fix:`` line and
    removes nothing more.

    Parameters
    ----------
    root : Path
        The cache root.
    now : float
        The time, in seconds since the epoch.
    bounds : mapping of str to int
        Each folder's bound in bytes; a folder not named is left alone.
    say : callable, optional
        What the warning is given to; printed to standard output when
        omitted.
    created : callable, optional
        When a folder was created, in seconds since the epoch; its birth time
        (else its status-change time) when omitted.
    output_root : Path, optional
        Bazel's output root, whose output and install bases are judged;
        :data:`BAZEL_OUTPUT_ROOT` of `root` when omitted. The Windows
        machine's lies outside its cache root (``D:/sqb``).

    Returns
    -------
    list of Path
        What was removed; one that cannot be is left for the next day.
    """
    removed: list[Path] = []
    bazel = output_root if output_root is not None else root / BAZEL_OUTPUT_ROOT
    for path in _stale_bazel(bazel, now, created):
        if _removed(path):
            removed.append(path)
    for name in RETIRED_STORES:
        retired = root / name
        if _real(retired) and _removed(retired):
            removed.append(retired)
    for name, bound in bounds.items():
        removed += _trim_folder(root / name, name, bound, now)
    held = size(root)
    if held > TOTAL:
        say(
            f"The cache root {root} holds {_human(held)}, past "
            f"{_human(TOTAL)}, after its daily clean: what remains is within "
            f"its bounds, was used within the last hour, or has no bound "
            f"(Bazel's output bases).\n"
            f"Fix: remove the worktrees you no longer use (git worktree remove "
            f"<path>), whose output bases the next daily clean removes, or "
            f"lower a bound in BOUNDS (validation/_stores.py); the clean "
            f"checks again in a day"
        )
    with contextlib.suppress(OSError):
        stamp = root / STAMP
        stamp.touch()
        os.utime(stamp, (now, now))
    return removed


def _bazel_shutdown(checkout: Path) -> int:
    """Stop the Bazel server of the checkout `checkout` (``SQ_BAZEL``, else
    its locked Bazel); return Bazel's exit code, 127 when it cannot run."""
    from validation import _bazel

    try:
        return subprocess.run(
            [_bazel.bazel(checkout), "shutdown"], cwd=checkout, check=False
        ).returncode
    except OSError:
        return 127


def empty_disk_cache(
    root: Path,
    checkout: Path,
    *,
    output_root: Path | None = None,
    shutdown: Callable[[Path], int] = _bazel_shutdown,
) -> list[Path]:
    """Empty Bazel's disk cache of the cache root `root`, whatever its
    entries' ages: the clean after a merge into ``main``.

    The output bases (``main``'s build) and Bazel's downloads stay. The
    server of `checkout` is stopped first, so nothing writes the cache while
    it goes; another checkout's running server refuses it, and so does a
    server that will not stop: nothing is removed then.

    Parameters
    ----------
    root : Path
        The cache root.
    checkout : Path
        The checkout this clean runs for, whose server it stops.
    output_root : Path, optional
        Bazel's output root, whose servers are judged;
        :data:`BAZEL_OUTPUT_ROOT` of `root` when omitted (the Windows
        machine's is ``D:/sqb``).
    shutdown : callable, optional
        Stops a checkout's server and returns its code;
        ``bazel shutdown`` in it when omitted.

    Returns
    -------
    list of Path
        The disk cache, when it was there and went; else nothing.

    Raises
    ------
    ValueError
        When another checkout's server runs, or a server would not stop,
        with a ``Fix:`` line.
    """
    bazel = output_root if output_root is not None else root / BAZEL_OUTPUT_ROOT
    mine = []
    for base in _children(bazel):
        recorded = _file_text(base / "DO_NOT_BUILD_HERE")
        if not recorded or not _alive(base / "server" / "server.pid.txt"):
            continue
        if Path(recorded).resolve() == checkout.resolve():
            mine.append(checkout)
        elif Path(recorded).exists():
            raise ValueError(
                f"Bazel's server of the checkout {recorded} runs, and may be "
                f"building from the disk cache {root / BAZEL_DISK_CACHE}: it "
                f"is not emptied.\nFix: once its build is done, run "
                f"tools/bin/bazel shutdown in {recorded}, then this again"
            )
    for path in mine[:1]:
        if code := shutdown(path):
            raise ValueError(
                f"Bazel's server of {path} would not stop ({code}): the disk "
                f"cache {root / BAZEL_DISK_CACHE} is not emptied.\nFix: run "
                f"tools/bin/bazel shutdown in {path} and read its message, "
                f"then this again"
            )
    cache = root / BAZEL_DISK_CACHE
    if _real(cache) and _removed(cache):
        return [cache]
    return []


def trim_passes(root: Path) -> list[Path]:
    """Trim the record of passes of the checkout at `root` to its bound
    (``validation/_passes.py``'s ``trim``: the 500 newest, none older than
    90 days), printing each record removed.

    It never fails its caller: a git that fails is a line saying so.

    Returns
    -------
    list of Path
        The records removed.
    """
    from validation import _passes

    if not (_git_dir(root) / RECORDS / _passes.PASSES).is_dir():
        return []
    try:
        removed = _passes.trim(root)
    except _passes.PassesError as error:
        print(f"The record of passes was not trimmed: {error}")  # noqa: T201
        return []
    for path in removed:
        print(f"removed {shown(path, root)}")  # noqa: T201
    return removed


def clean_stale(
    root: Path,
    uv_cache: Path | None = None,
    temp: Path | None = None,
) -> list[Path]:
    """Remove what ``stale`` lists, then trim the record of passes
    (``trim_passes``), then all but the newest of uv's cached sqlearn builds
    (``trim``).

    No ``uv cache`` command that changes the cache or waits for its lock
    runs: one waits for the lock that the ``uv run`` starting the recipe
    holds, and ``uv cache clean sqlearn`` does not reach these builds (issue
    #93). It only asks ``uv cache dir`` where the cache is, when `uv_cache`
    is omitted.

    Parameters
    ----------
    root : Path
        The checkout.
    uv_cache : Path, optional
        uv's cache folder, for the count and size of its sqlearn builds;
        ``uv cache dir`` names it when omitted.
    temp : Path, optional
        The system's temporary folder; ``_temp`` when omitted.

    Returns
    -------
    list of Path
        The files and folders removed. Each is printed with its size, then what was
        freed, then the folder of uv's cached sqlearn builds with their
        count and size left.
    """
    removed = []
    freed = 0
    temp = temp or _temp()
    for folder in stale(root, temp=temp):
        if not _removable(folder, root, temp):
            continue
        nbytes = size(folder)
        if not _removed(folder):
            print(f"left {shown(folder, root)}: it cannot be removed")  # noqa: T201
            continue
        removed.append(folder)
        freed += nbytes
        print(f"removed {shown(folder, root)}  {_human(nbytes)}")  # noqa: T201
    print(f"freed {_human(freed)}")  # noqa: T201
    trim_passes(root)
    copies = trim(1, uv_cache)
    wheels = _wheels(uv_cache or _uv_cache())
    count = _wheel_count(wheels)
    noun = "wheel" if count == 1 else "wheels"
    print(  # noqa: T201
        f"uv's cached sqlearn builds, {wheels}: {len(copies)} removed, "
        f"{count} {noun} left, {_human(size(wheels))}"
    )
    return removed


def warning(root: Path) -> str | None:
    """Return the warning naming what is stale, or None when nothing is.

    Parameters
    ----------
    root : Path
        The checkout.

    Returns
    -------
    str or None
        One line a stale file or folder with its size, then
        ``Fix: just clean local stale``.
    """
    folders = stale(root)
    if not folders:
        return None
    lines = [
        f"Stale on this Mac: {shown(f, root)} ({_human(size(f))})" for f in folders
    ]
    return "\n".join([*lines, "Fix: just clean local stale"])


OUTPUT_ROOT_VARIABLE = "SQ_BAZEL_OUTPUT_ROOT"
"""The variable naming Bazel's output root when it lies outside the cache
root: the Windows machine sets it to ``D:/sqb`` for every command
(``validation._windows_vm``), as its home ``.bazelrc`` puts it there."""


def output_root() -> Path | None:
    """Return Bazel's output root as ``OUTPUT_ROOT_VARIABLE`` names it,
    None when it is not set (the root's own ``bazel/``)."""
    named = os.environ.get(OUTPUT_ROOT_VARIABLE)
    return Path(named) if named else None


def _human(nbytes: int) -> str:
    """Return `nbytes` as a short size, such as ``1.5 GB``."""
    value = float(nbytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1000 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{nbytes} B"
        value /= 1000
    return f"{value:.1f} GB"  # pragma: no cover


def report(
    root: Path,
    today: datetime.date,
    *,
    uv_cache: Path | None = None,
    pixi_cache: Path | None = None,
    bazel_output_root: Path | None = None,
    bazel_disk_cache: Path | None = None,
    bazel_repository_cache: Path | None = None,
    temp: Path | None = None,
    cache_root: Path | None = None,
) -> str:
    """Return one line a store: name, size, age in days and cleaner.

    Parameters
    ----------
    root : Path
        The checkout.
    today : datetime.date
        The day the age counts to.
    uv_cache : Path, optional
        uv's cache folder; ``uv cache dir`` names it when omitted.
    pixi_cache : Path, optional
        pixi's cache folder; its variables or its default name it when omitted.
    bazel_output_root : Path, optional
        Bazel's output root, its output bases and install bases;
        :data:`BAZEL_OUTPUT_ROOT` of the cache root when omitted.
    bazel_disk_cache : Path, optional
        Bazel's disk cache; :data:`BAZEL_DISK_CACHE` of the cache root when
        omitted.
    bazel_repository_cache : Path, optional
        Bazel's repository cache; :data:`BAZEL_REPOSITORY_CACHE` of the cache root when
        omitted.
    temp : Path, optional
        The system's temporary folder; ``_temp`` when omitted.
    cache_root : Path, optional
        The cache root; :func:`cache_root_of` names it when omitted.

    Returns
    -------
    str
        The lines, joined by newlines. A store's age is its folder's own
        modification time, a pattern's its oldest match's; a missing store
        reads ``absent``, size 0.
    """
    lines = []
    for store in stores(
        root,
        uv_cache,
        pixi_cache,
        bazel_output_root,
        bazel_disk_cache,
        bazel_repository_cache,
        temp,
        cache_root,
    ):
        paths = (
            sorted(store.path.glob(store.pattern)) if store.pattern else [store.path]
        )
        try:
            oldest_time = min(p.lstat().st_mtime for p in paths)
            modified = datetime.date.fromtimestamp(oldest_time)
            age = f"{(today - modified).days} days"
        except (OSError, ValueError):
            age = "absent"
        lines.append(
            f"{store.name:<22} {_human(store_size(store)):>10}  {age:>8}  "
            f"{store.cleaned_by}"
        )
    return "\n".join(lines)


def cli(argv: Sequence[str], root: Path | None = None) -> int:
    """Print the report, or the stale warning, or remove what is stale.

    Parameters
    ----------
    argv : sequence of str
        Nothing for the report; ``--stale`` prints the warning, if any, and
        returns 0; ``--clean-stale`` removes what is stale; ``--trim-root``
        runs the daily clean now, due or not (``trim_root``, Bazel's output
        root as ``output_root`` says), and names what it removed: the
        Windows machine's clean on demand; ``--empty-disk-cache`` empties
        Bazel's disk cache (``empty_disk_cache``), each machine's part of the
        clean after a merge.
    root : Path, optional
        The checkout; the one holding this file when omitted.

    Returns
    -------
    int
        The exit code: 0, or 2 for an argument not taken or a disk cache
        not emptied.
    """
    root = root or Path(__file__).resolve().parents[1]
    today = datetime.date.today()
    if list(argv) == ["--stale"]:
        text = warning(root)
        if text:
            print(text, flush=True)  # noqa: T201
        return 0
    if list(argv) == ["--clean-stale"]:
        clean_stale(root)
        return 0
    if list(argv) == ["--empty-disk-cache"]:
        try:
            removed = empty_disk_cache(
                cache_root_of(root), root, output_root=output_root()
            )
        except ValueError as error:
            print(error, flush=True)  # noqa: T201
            return 2
        for path in removed:
            print(f"removed {path}", flush=True)  # noqa: T201
        return 0
    if list(argv) == ["--trim-root"]:
        for path in trim_root(
            cache_root_of(root), time.time(), output_root=output_root()
        ):
            print(f"removed {path}", flush=True)  # noqa: T201
        return 0
    if argv:
        print(  # noqa: T201
            "usage: python -m validation._stores "
            "[--stale | --clean-stale | --trim-root | --empty-disk-cache]",
            file=sys.stderr,
        )
        return 2
    print(report(root, today), flush=True)  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
