"""The Mac's stores, with their sizes and ages (``just stores``).

A store is a cache or a build folder. ``docs/architecture/stores.md`` lists
them all, each with an owner, a bound and what removes it; ``stores`` is the
Mac's rows of that page, in its order, and ``report`` prints them. This module
imports the standard library only.
"""

import datetime
import os
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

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
    """

    name: str
    path: Path
    created_by: str
    bound: str
    cleaned_by: str
    also: tuple[Path, ...] = ()
    exclude: tuple[Path, ...] = ()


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


def stores(root: Path, uv_cache: Path | None = None) -> list[Store]:
    """Return the Mac's stores for the checkout at `root`, in the page's order.

    Parameters
    ----------
    root : Path
        The checkout.
    uv_cache : Path, optional
        uv's cache folder; ``uv cache dir`` names it when omitted.

    Returns
    -------
    list of Store
        One per row of the page's Mac table. The shared ones are found by
        ``ccache --get-config cache_dir`` and ``uv cache dir``.
    """
    ccache = _tool_path(
        ["ccache", "--get-config", "cache_dir"], Path.home() / ".cache" / "ccache"
    )
    uv = uv_cache or _tool_path(["uv", "cache", "dir"], Path.home() / ".cache" / "uv")
    wheels = uv / "sdists-v11" / "editable"
    git = _git_dir(root)
    return [
        Store(
            "build/",
            root / "build",
            "uv sync, audit-groups",
            "this Python's two folders and the audit's (planned)",
            "nothing (planned: clean-stale, clean)",
        ),
        Store(
            "engine/build/",
            root / "engine" / "build",
            "build-engine, the presets",
            "one folder a preset",
            "nothing (planned: clean-stale, clean)",
        ),
        Store(
            ".venvs/",
            root / ".venvs",
            "test-python-versions, audit-groups",
            "one a Python, one for coverage",
            "clean (planned: clean-stale)",
        ),
        Store(
            ".venv/",
            root / ".venv",
            "uv sync",
            "one",
            "nothing (uv sync remakes it)",
        ),
        Store(
            "ccache",
            ccache,
            "every build",
            "5 GiB",
            "ccache, at its limit",
        ),
        Store(
            "uv's sqlearn wheels",
            wheels,
            "uv sync, one a commit",
            "none",
            "nothing (planned: clean-stale)",
        ),
        Store(
            "uv's cache, the rest",
            uv,
            "every project",
            "none",
            "nothing (Tomas: uv cache prune)",
            exclude=(wheels,),
        ),
        Store(
            "the checks' records",
            git / "sqlearn-checks",
            "each check",
            "each keeps its newest few",
            "the checks",
            also=(git / "sqlearn-passed", git / "sqlearn-validation"),
        ),
    ]


def size(path: Path) -> int:
    """Return the bytes `path` takes on disk, 0 when it is absent.

    Parameters
    ----------
    path : Path
        A file or a folder. Symlinks count as themselves and are not followed.

    Returns
    -------
    int
        The blocks allocated to everything under `path`, in bytes.
    """
    try:
        info = path.lstat()
    except OSError:
        return 0
    total = info.st_blocks * _BLOCK
    if path.is_symlink() or not path.is_dir():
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
        `exclude`.
    """
    total = sum(size(p) for p in (store.path, *store.also))
    return total - sum(size(p) for p in store.exclude)


def _human(nbytes: int) -> str:
    """Return `nbytes` as a short size, such as ``1.5 GB``."""
    value = float(nbytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1000 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{nbytes} B"
        value /= 1000
    return f"{value:.1f} GB"  # pragma: no cover


def report(root: Path, today: datetime.date) -> str:
    """Return one line a store: name, size, age in days and cleaner.

    Parameters
    ----------
    root : Path
        The checkout.
    today : datetime.date
        The day the age counts to.

    Returns
    -------
    str
        The lines, joined by newlines. A missing store reads ``absent``, size
        0.
    """
    lines = []
    for store in stores(root):
        try:
            modified = datetime.date.fromtimestamp(store.path.lstat().st_mtime)
            age = f"{(today - modified).days} days"
        except OSError:
            age = "absent"
        lines.append(
            f"{store.name:<22} {_human(store_size(store)):>10}  {age:>8}  "
            f"{store.cleaned_by}"
        )
    return "\n".join(lines)


def cli(argv: Sequence[str]) -> int:
    """Print the report for the checkout holding this file.

    Parameters
    ----------
    argv : sequence of str
        The arguments; none are taken.

    Returns
    -------
    int
        The exit code, 0.
    """
    if argv:
        print("usage: python -m validation._stores", file=sys.stderr)  # noqa: T201
        return 2
    root = Path(__file__).resolve().parents[1]
    print(report(root, datetime.date.today()), flush=True)  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
