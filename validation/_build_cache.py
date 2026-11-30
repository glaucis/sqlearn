"""The build cache's two stores of ccache on a runner.

DuckDB's compiled files are in one, read-only once made; sqlearn's in the other,
saved again by each run that passed (docs/specs/github-actions.md §6.5). ccache
copies each hit of the first into the second, so the copies are dropped before
the second is saved. Standard library only: the runner has built nothing.
"""

import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath, PureWindowsPath

OURS = "ccache"
"""sqlearn's store, a folder of the runner's scratch space."""

DUCKDB = "ccache-duckdb"
"""DuckDB's store, beside it."""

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
        p for key, paths in _objects(store).items() if key in theirs for p in paths
    ]
    for path in copies:
        path.unlink()
    return len(copies)


def environment(temp: str, restored: str) -> dict[str, str]:
    """Return what ccache is told.

    Parameters
    ----------
    temp : str
        The runner's scratch folder.
    restored : str
        ``true`` when DuckDB's store was restored, as ``actions/cache`` says.

    Returns
    -------
    dict of str to str
        Where sqlearn's store is, and DuckDB's beside it, read-only when it was
        restored, else filled by this run.
    """
    windows = PureWindowsPath(temp)
    path = windows if windows.drive else PurePosixPath(temp)
    url = f"file:///{(path / DUCKDB).as_posix().lstrip('/')}"
    readonly = " read-only=true" if restored == "true" else ""
    return {"CCACHE_DIR": str(path / OURS), "CCACHE_REMOTE_STORAGE": url + readonly}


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
    told = environment(f"/host{temp}", restored)
    given = " ".join(f"{name}='{value}'" for name, value in told.items())
    return f'PATH="/host{temp}/ccache-bin:$PATH" {given}'


def cli(argv: Sequence[str], env: Mapping[str, str]) -> int:
    """Write ccache's environment for the job or the container, or trim sqlearn's store.

    Parameters
    ----------
    argv : sequence of str
        ``env``, ``container`` or ``trim``.
    env : mapping of str to str
        The environment.

    Returns
    -------
    int
        0, or 2 for another word.
    """
    if argv == ["env"]:
        found = environment(env["RUNNER_TEMP"], env.get("RESTORED", ""))
        with Path(env["GITHUB_ENV"]).open("a", encoding="utf-8") as out:
            out.writelines(f"{name}={value}\n" for name, value in found.items())
        return 0
    if argv == ["container"]:
        temp = env["RUNNER_TEMP"]
        for store in (OURS, DUCKDB):
            (Path(temp) / store).mkdir(exist_ok=True)
        said = container(temp, env.get("RESTORED", ""))
        with Path(env["GITHUB_ENV"]).open("a", encoding="utf-8") as out:
            out.write(f"CIBW_ENVIRONMENT_LINUX={said}\n")
        return 0
    if argv == ["trim"]:
        temp = Path(env["RUNNER_TEMP"])
        count = trim(temp / OURS, temp / DUCKDB)
        print(f"{count} copies of DuckDB's objects dropped")  # noqa: T201
        return 0
    usage = "usage: python -m validation._build_cache env|container|trim"
    print(usage, file=sys.stderr)  # noqa: T201
    return 2


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:], os.environ))
