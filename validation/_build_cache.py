"""The build cache's two stores of ccache on a runner.

DuckDB's compiled files are in one, read-only once made; sqlearn's in the other,
saved again by each run that passed (docs/specs/archived/github-actions.md §6.5). ccache
copies each hit of the first into the second, so the copies are dropped before
the second is saved. Standard library only: the runner has built nothing.
"""

import filecmp
import os
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath, PureWindowsPath

OURS = "ccache"
"""sqlearn's store, a folder of the runner's scratch space."""

DUCKDB = "ccache-duckdb"
"""DuckDB's store, beside it."""

RESULT = b"\xcc\xac\x01\x00"
"""How a compile's result starts: ccache's mark, its format, the kind."""

NOT_OBJECTS = frozenset({"CACHEDIR.TAG", "stats"})
"""ccache's own files in a store."""


def _objects(store: Path) -> dict[str, list[Path]]:
    """Return each object of a store by its name, the path's parts joined."""
    found: dict[str, list[Path]] = {}
    for folder, names, files in store.walk(follow_symlinks=False):
        if folder == store and "tmp" in names:
            names.remove("tmp")
        for name in files:
            path = folder / name
            if name not in NOT_OBJECTS and not path.is_symlink():
                key = "".join(path.relative_to(store).parts)
                found.setdefault(key, []).append(path)
    return found


def _spare(ours: Path, theirs: Path) -> bool:
    """Whether an object of sqlearn's store is of no use beside DuckDB's.

    A result always is: the same name is the same answer. A manifest is only
    when it is the same still: a changed header is written into the copy, and
    the read-only store cannot take it.
    """
    with ours.open("rb") as file:
        head = file.read(len(RESULT))
    return head == RESULT or filecmp.cmp(ours, theirs, shallow=False)


def trim(store: Path, duckdb: Path) -> int:
    """Delete from a store each object that DuckDB's has too.

    Parameters
    ----------
    store : Path
        sqlearn's store.
    duckdb : Path
        DuckDB's.

    Returns
    -------
    int
        How many files were deleted; none when DuckDB's store is not there.
    """
    theirs = _objects(duckdb)
    copies = [
        path
        for key, paths in _objects(store).items()
        for path in paths
        if key in theirs and _spare(path, theirs[key][0])
    ]
    for path in copies:
        path.unlink()
    return len(copies)


def environment(temp: str, restored: str, fills: str) -> dict[str, str]:
    """Return what ccache is told.

    Parameters
    ----------
    temp : str
        The runner's scratch folder.
    restored : str
        ``true`` when DuckDB's store was restored, as ``actions/cache`` says.
    fills : str
        ``true`` when this job is the one that fills it.

    Returns
    -------
    dict of str to str
        Where sqlearn's store is, and DuckDB's beside it: read-only when it was
        restored, written by the job that fills it, and for another job none,
        since what it wrote there would be saved by nobody.
    """
    windows = PureWindowsPath(temp)
    path = windows if windows.drive else PurePosixPath(temp)
    url = f"file:///{(path / DUCKDB).as_posix().lstrip('/')}"
    told = {"CCACHE_DIR": str(path / OURS)}
    if restored == "true":
        told["CCACHE_REMOTE_STORAGE"] = f"{url} read-only=true"
    elif fills == "true":
        told["CCACHE_REMOTE_STORAGE"] = url
    return told


def container(temp: str, restored: str) -> str:
    """Return what the Linux wheels' container is told of ccache.

    Parameters
    ----------
    temp : str
        The runner's scratch folder, which the container sees under ``/host``.
    restored : str
        As ``environment``'s.

    Returns
    -------
    str
        cibuildwheel's ``environment``: the runner's own ccache, a static build,
        and the runner's two stores.
    """
    told = environment(f"/host{temp}", restored, "true")
    given = " ".join(f"{name}='{value}'" for name, value in told.items())
    return f'PATH="/host{temp}/ccache-bin:$PATH" {given}'


def cli(argv: Sequence[str], env: Mapping[str, str]) -> int:
    """Write ccache's environment for the job or the container, trim sqlearn's store.

    Parameters
    ----------
    argv : sequence of str
        ``env``, ``container``, ``trim`` or ``evict``.
    env : mapping of str to str
        The environment.

    Returns
    -------
    int
        0, or 2 for another word.
    """
    if argv == ["env"]:
        found = environment(
            env["RUNNER_TEMP"], env.get("RESTORED", ""), env.get("FILLS", "")
        )
        with Path(env["GITHUB_ENV"]).open("a", encoding="utf-8") as out:
            out.writelines(f"{name}={value}\n" for name, value in found.items())
            out.write(f"SQ_CACHE_START={int(time.time())}\n")
        return 0
    if argv == ["evict"]:
        start = env.get("SQ_CACHE_START")
        if not start:
            print("The run noted no beginning: nothing dropped")  # noqa: T201
            return 0
        # ccache marks what it answers with, so what is older was not used.
        age = max(int(time.time()) - int(start), 0) + 1
        done = subprocess.run(
            ["ccache", "--evict-older-than", f"{age}s"], env=dict(env), check=False
        )
        return done.returncode
    if argv == ["container"]:
        temp = env["RUNNER_TEMP"]
        for store in (OURS, DUCKDB):
            (Path(temp) / store).mkdir(exist_ok=True)
        said = container(temp, env.get("RESTORED", ""))
        with Path(env["GITHUB_ENV"]).open("a", encoding="utf-8") as out:
            out.write(f"CIBW_ENVIRONMENT_LINUX={said}\n")
        return 0
    if argv == ["trim"]:
        if env.get("RESTORED") != "true":
            print("DuckDB's layer was not restored: nothing dropped")  # noqa: T201
            return 0
        temp = Path(env["RUNNER_TEMP"])
        count = trim(temp / OURS, temp / DUCKDB)
        print(f"{count} copies of DuckDB's objects dropped")  # noqa: T201
        return 0
    usage = "usage: python -m validation._build_cache env|container|trim|evict"
    print(usage, file=sys.stderr)  # noqa: T201
    return 2


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:], os.environ))
