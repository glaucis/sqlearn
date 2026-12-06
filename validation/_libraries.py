"""The libraries' review (``just check local libraries``).

``docs/architecture/libraries.md`` holds one verdict for each library the
repository pulls in: kept or replaced, and why. This check keeps the page
whole: :func:`used` reads the six places a library is named, :func:`reviewed`
the page's rows, and the check fails naming each library with no row and each
row whose library is gone. A new dependency, submodule or locked tool then
cannot arrive without a verdict.

The six sources, nothing else: the rows of ``THIRD_PARTY.md``'s two tables,
the submodules' paths (``.gitmodules``), the locked tools' names
(``tools/pixi.toml``), the Python packages of ``pyproject.toml``'s
``[project].dependencies`` and ``[dependency-groups]``, the programs
``tools/checksums.txt`` pins, each by its project's name on GitHub, and the
rule sets ``MODULE.bazel`` depends on (its ``bazel_dep`` names).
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

THIRD_PARTY = "THIRD_PARTY.md"
SUBMODULES = "Submodules"
TOOLS = "Locked tools"
PACKAGES = "Python packages"
PROGRAMS = "Pinned programs"
RULE_SETS = "Bazel's rule sets"
SOURCES = (THIRD_PARTY, SUBMODULES, TOOLS, PACKAGES, PROGRAMS, RULE_SETS)
"""The sources, each the heading (``## ...``) of its table on the page."""

HEADERS = frozenset({"Rule set"})
"""A table's header cell that is no row: the rule sets' (the others' is
``Library``, which ``_licences.table_rows`` leaves out itself)."""

BAZEL_DEP = re.compile(r"(?m)^bazel_dep\(\s*name\s*=\s*\"([^\"]+)\"")
"""A ``bazel_dep`` of ``MODULE.bazel`` at a line's start (never one in a
comment): the rule set's name, its first argument."""

RELEASE = re.compile(r"https://github\.com/[^/]+/([^/]+)/releases/download/")
"""An address of ``tools/checksums.txt``: the project's name is the
repository's."""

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


def _pinned(root: Path) -> set[str]:
    """Return the project of each address ``tools/checksums.txt`` pins."""
    text = (root / "tools/checksums.txt").read_text(encoding="utf-8")
    return {found.group(1) for found in RELEASE.finditer(text)}


def _rule_sets(root: Path) -> set[str]:
    """Return the name of each ``bazel_dep`` of ``MODULE.bazel``."""
    text = (root / "MODULE.bazel").read_text(encoding="utf-8")
    return {found.group(1) for found in BAZEL_DEP.finditer(text)}


def _submodules(root: Path) -> set[str]:
    """Return the last part of each submodule's path."""
    parser = configparser.ConfigParser()
    parser.read(root / ".gitmodules", encoding="utf-8")
    return {Path(parser[s]["path"]).name for s in parser.sections()}


def used(root: Path) -> dict[str, set[str]]:
    """Return the names of the libraries the repository pulls in, by source.

    Parameters
    ----------
    root : Path
        The repository's root.

    Returns
    -------
    dict of str to set of str
        For each source (the page's heading for its table, :data:`SOURCES`),
        the names it holds, each as the source spells it: THIRD_PARTY.md's
        first column, the submodules' folder names, the locked tools', the
        Python packages', the pinned programs' projects and the rule sets'.
    """
    third = (root / "THIRD_PARTY.md").read_text(encoding="utf-8")
    manifest = tomllib.loads((root / "tools/pixi.toml").read_text(encoding="utf-8"))
    return {
        THIRD_PARTY: {cells[0] for cells in _licences.table_rows(third)},
        SUBMODULES: _submodules(root),
        TOOLS: _pixi(manifest),
        PACKAGES: _python(root),
        PROGRAMS: _pinned(root),
        RULE_SETS: _rule_sets(root),
    }


def reviewed(root: Path) -> dict[str, set[str]]:
    """Return the names the review page has a row for, by source.

    Parameters
    ----------
    root : Path
        The repository's root.

    Returns
    -------
    dict of str to set of str
        For each source, the first column of the page's table under its
        heading.
    """
    page = (root / PAGE).read_text(encoding="utf-8")
    return {
        source: {
            cells[0]
            for cells in _licences.table_rows(page, f"## {source}")
            if cells[0] not in HEADERS
        }
        for source in SOURCES
    }


def cli(argv: Sequence[str]) -> int:
    """Check the repository the current directory is in; print each problem.

    Parameters
    ----------
    argv : sequence of str
        Unused; the check takes no arguments.

    Returns
    -------
    int
        0 when each source's names are the rows of its table, else 1.
    """
    del argv
    root = Path.cwd()
    pulled, rows = used(root), reviewed(root)
    found = False
    for source in SOURCES:
        for name in sorted(pulled[source] - rows[source]):
            found = True
            print(  # noqa: T201
                f"{name}: named by {source}, with no row in its table on {PAGE}",
                file=sys.stderr,
            )
        for name in sorted(rows[source] - pulled[source]):
            found = True
            print(  # noqa: T201
                f"{name}: a row under {source} on {PAGE}, which names no such library",
                file=sys.stderr,
            )
    if found:
        print(  # noqa: T201
            f"Fix: give each library a row in the table of each source that "
            f"names it on {PAGE} (kept or replaced, and why), and remove the "
            "rows of libraries a source no longer names",
            file=sys.stderr,
        )
        return 1
    count = sum(len(names) for names in pulled.values())
    print(f"libraries: {count} entries in {len(SOURCES)} sources, each with a verdict")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
