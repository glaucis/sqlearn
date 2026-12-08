"""Place Bazel's module where ``.venv`` imports it (``just build local module``).

``uv sync`` installs sqlearn editable and compiles nothing: its ``sqlearn.pth``
names the source tree's ``src/``, then ``build/module/`` (the build backend,
``engine/backend/sqlearn_backend.py``). This copies into ``build/module/`` what
Bazel's site (``//engine/module:site``) holds beside sqlearn: the module, the
``duckdb``, ``adbc_driver_duckdb`` and ``_duckdb-stubs`` packages, and the
module's linker map (``//engine/module:_duckdb.map``), which the crash report
reads there. Never the site's ``sqlearn/`` (``import sqlearn`` stays the
source tree's) or its ``sqlearn-*.dist-info`` (two distributions of one name
would be found). Copies, not links: Bazel's output folders move with the last
command's configuration and are pruned.

Run as ``python -m validation._module <site> <map> <dest>``.
"""

from __future__ import annotations

import filecmp
import shutil
import sys
from pathlib import Path

MAP_NAME = "_duckdb.map"
"""The map's name in the destination, where the crash report reads it."""


def _left_out(relative: Path) -> bool:
    """Whether the site's member `relative` is sqlearn's own, never placed."""
    top = relative.parts[0]
    dist_info = top.startswith("sqlearn-") and top.endswith(".dist-info")
    return top == "sqlearn" or dist_info


def place(site: Path, map_file: Path, dest: Path) -> list[Path]:
    """Make `dest` hold the site's members but sqlearn's, and the map.

    Parameters
    ----------
    site : Path
        Bazel's site folder.
    map_file : Path
        The module's linker map.
    dest : Path
        The folder ``.venv`` imports the module from; made when missing.

    Returns
    -------
    list of Path
        The files copied, in `dest`: only those whose bytes changed, so a
        second placing of the same site copies nothing. A file `dest` held
        that the site has not is removed.
    """
    wanted = {
        p.relative_to(site): p
        for p in sorted(site.rglob("*"))
        if p.is_file() and not _left_out(p.relative_to(site))
    }
    wanted[Path(MAP_NAME)] = map_file
    if dest.exists():
        for old in sorted(dest.rglob("*"), reverse=True):
            relative = old.relative_to(dest)
            if old.is_file() or old.is_symlink():
                if relative not in wanted:
                    old.unlink()
            elif not any(p.is_relative_to(relative) for p in wanted):
                old.rmdir()
    copied: list[Path] = []
    for relative, source in wanted.items():
        target = dest / relative
        if target.is_file() and filecmp.cmp(source, target, shallow=False):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.chmod(0o644)
            target.unlink()
        shutil.copyfile(source, target)
        # Bazel's outputs are read-only; the copy is ours to replace.
        target.chmod(0o755 if source.stat().st_mode & 0o100 else 0o644)
        copied.append(target)
    return copied


def main(argv: list[str]) -> int:
    """Place the site `argv[0]` and the map `argv[1]` into `argv[2]`.

    Parameters
    ----------
    argv : list of str
        The site, the map and the destination.

    Returns
    -------
    int
        0, or 2 for arguments not taken.
    """
    if len(argv) != 3:
        print(  # noqa: T201
            "usage: python -m validation._module <site> <map> <dest>", file=sys.stderr
        )
        return 2
    site, map_file, dest = (Path(a) for a in argv)
    copied = place(site, map_file, dest)
    print(f"{dest}: {len(copied)} files copied")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
