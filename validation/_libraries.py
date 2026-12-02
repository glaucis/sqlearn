"""The libraries' review (``just check local libraries``).

``docs/architecture/libraries.md`` holds one verdict for each library the
repository pulls in: kept or replaced, and why. This check keeps the page
whole: :func:`used` reads the four places a library is named, :func:`reviewed`
the page's rows, and the check fails naming each library with no row and each
row whose library is gone. A new dependency, submodule or locked tool then
cannot arrive without a verdict.

The four sources, nothing else: the rows of ``THIRD_PARTY.md``'s two tables,
the submodules' paths (``.gitmodules``), the locked tools' names
(``tools/pixi.toml``) and the Python packages of ``pyproject.toml``'s
``[project].dependencies`` and ``[dependency-groups]``.
"""

import configparser
import re
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

from validation import _licences

PAGE = "docs/architecture/libraries.md"
"""The review page, from the repository's root."""

REQUIREMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
"""The name at the start of a Python requirement, before any extras, version
or marker."""


def _requirement(text: str) -> str | None:
    """Return the package name of a requirement string, or None."""
    found = REQUIREMENT.match(text.strip())
    return found.group(0) if found else None


def _python(root: Path) -> set[str]:
    """Return the packages of ``pyproject.toml``'s dependencies and groups."""
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    texts = list(data.get("project", {}).get("dependencies", []))
    for group in data.get("dependency-groups", {}).values():
        texts.extend(item for item in group if isinstance(item, str))
    return {name for text in texts if (name := _requirement(text))}


def _pixi(table: object) -> set[str]:
    """Return the names under every ``dependencies`` table of the lock's
    manifest, whatever the platform or feature that holds it."""
    found: set[str] = set()
    if isinstance(table, dict):
        for key, value in table.items():
            if key == "dependencies" or key.endswith("-dependencies"):
                found.update(value)
            else:
                found.update(_pixi(value))
    return found


def _submodules(root: Path) -> set[str]:
    """Return the last part of each submodule's path."""
    parser = configparser.ConfigParser()
    parser.read(root / ".gitmodules", encoding="utf-8")
    return {Path(parser[s]["path"]).name for s in parser.sections()}


def used(root: Path) -> set[str]:
    """Return the names of the libraries the repository pulls in.

    Parameters
    ----------
    root : Path
        The repository's root.

    Returns
    -------
    set of str
        Each name as its source spells it: THIRD_PARTY.md's first column, the
        submodules' folder names, the locked tools' and the Python packages'.
    """
    third = (root / "THIRD_PARTY.md").read_text(encoding="utf-8")
    names = {cells[0] for cells in _licences.table_rows(third)}
    names |= _submodules(root)
    manifest = tomllib.loads((root / "tools/pixi.toml").read_text(encoding="utf-8"))
    names |= _pixi(manifest)
    return names | _python(root)


def reviewed(root: Path) -> set[str]:
    """Return the names the review page has a row for.

    Parameters
    ----------
    root : Path
        The repository's root.

    Returns
    -------
    set of str
        The first column of every table on the page.
    """
    page = (root / PAGE).read_text(encoding="utf-8")
    return {cells[0] for cells in _licences.table_rows(page)}


def cli(argv: Sequence[str]) -> int:
    """Check the repository the current directory is in; print each problem.

    Parameters
    ----------
    argv : sequence of str
        Unused; the check takes no arguments.

    Returns
    -------
    int
        0 when the page's rows are the libraries pulled in, else 1.
    """
    del argv
    root = Path.cwd()
    pulled, rows = used(root), reviewed(root)
    missing, extra = sorted(pulled - rows), sorted(rows - pulled)
    for name in missing:
        print(f"{name}: pulled in, with no row on {PAGE}", file=sys.stderr)  # noqa: T201
    for name in extra:
        print(f"{name}: a row on {PAGE}, pulled in by nothing", file=sys.stderr)  # noqa: T201
    if missing or extra:
        print(  # noqa: T201
            f"Fix: give each library pulled in a row on {PAGE} (kept or "
            "replaced, and why), and remove the rows of libraries that are gone",
            file=sys.stderr,
        )
        return 1
    print(f"libraries: {len(pulled)} libraries, each with a verdict")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
