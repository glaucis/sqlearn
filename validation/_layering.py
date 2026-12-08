"""The layering check: each C++ group's ``deps`` against what it includes.

A group's ``deps`` (``sq_group``, ``engine/bazel/group.bzl``) decide what a
change to it rebuilds and retests. This check reads Bazel's manifest of the
groups (``//engine:groups``: each ``sq_group``'s name, folder and group
dependencies, with the shared directories) and the files themselves, and
holds no list of allowed layers of its own. The rules:

1. A group's files (``engine/src/<name>/``) and its tests
   (``engine/tests/<name>/``) include only their own group and the groups
   its ``deps`` name.
2. ``deps`` names every group in the closure of the groups it names:
   ``deps`` is not transitive.
3. Every ``deps`` entry is in the closure of the groups the group's own
   files include (its tests do not count). Otherwise it is stale, and makes
   a change rerun what it cannot affect.
4. ``deps`` has no cycle.
5. No group includes a shared directory (``engine/src/bindings``).
6. No include of a group or its tests climbs out with ``..``: it names a
   header by its path from ``engine/src``, so its group can be read.
7. Every folder under ``engine/src`` is a group of the manifest or a shared
   directory: a folder the manifest leaves out would be checked by none of
   these rules.

An include names a group when its path's first part is a group's name, as
the groups' include root, ``engine/src``, resolves it; ``"..."`` and
``<...>`` count alike, and so does an include in a comment, so the check
fails safe. Includes of the standard library and third parties name no
group. A group's files are those git lists, untracked ones included and
ignored ones left out (every file, outside a repository).
``//engine:layering_test`` runs it with ``--manifest``, from the runfiles'
root, which holds the groups' files (``engine/bazel/layering.bzl``).
"""

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

INCLUDE_ROOT = "engine/src"
"""Where the groups' includes resolve (``sq_target_options``)."""

TESTS = "engine/tests"
"""The directory holding each group's tests, one directory per group."""

_INCLUDE = re.compile(r'#\s*include\s*[<"]([^>"]+)[>"]')
"""An include directive, anywhere on its line: a comment's counts too."""


@dataclass(frozen=True)
class Declared:
    """Where a build declares a group's dependencies, for the fixes."""

    word: str
    """What the build calls them: ``deps``."""
    place: str
    """Where they are written, ``{name}`` the group's name."""

    def where(self, name: str) -> str:
        """Return the fix's place of group `name`'s dependencies."""
        return f"{self.word} of {name} in {self.place.format(name=name)}"


BAZEL = Declared("deps", "its sq_group (engine/src/{name}/BUILD.bazel)")
"""Bazel's groups (``engine/bazel/group.bzl``)."""


class Unreadable(Exception):  # noqa: N818  (what cannot be read, not an error of ours)
    """The manifest could not be read; its message says what."""


@dataclass(frozen=True)
class Group:
    """One C++ group of the manifest.

    Attributes
    ----------
    name : str
        The group's name, as ``sq_group`` has it.
    dir : str
        Its directory, relative to the root (``engine/src/<name>``).
    depends : tuple of str
        The groups it is built on.
    """

    name: str
    dir: str
    depends: tuple[str, ...]


def _strings(value: Any, what: str) -> tuple[str, ...]:
    """Return `value` as strings, raising ``Unreadable`` when it is not a list."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise Unreadable(f"{what} is not a list of strings")
    return tuple(value)


def read(path: Path) -> tuple[dict[str, Group], tuple[str, ...]]:
    """Return the groups of the manifest at `path` and its shared directories.

    Parameters
    ----------
    path : Path
        Bazel's manifest of the groups (``//engine:groups``, written by each
        ``sq_group``).

    Returns
    -------
    tuple
        Each group by its name, and the shared directories relative to the
        root.

    Raises
    ------
    Unreadable
        The manifest is missing, is not JSON, or does not hold groups whose
        ``depends`` name groups of it.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Unreadable(f"{path} could not be read: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        raise Unreadable(f"{path} holds no list of groups")
    groups: dict[str, Group] = {}
    for item in data["groups"]:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise Unreadable(f"{path}: a group with no name")
        name = item["name"]
        if not isinstance(item.get("dir"), str):
            raise Unreadable(f"{path}: group {name} has no directory")
        if name in groups:
            raise Unreadable(f"{path}: group {name} appears twice")
        groups[name] = Group(
            name=name,
            dir=item["dir"],
            depends=_strings(item.get("depends"), f"{path}: group {name}'s depends"),
        )
    for group in groups.values():
        unknown = sorted(set(group.depends) - set(groups))
        if unknown:
            raise Unreadable(
                f"{path}: group {group.name} depends on unknown {', '.join(unknown)}"
            )
    return groups, _strings(data.get("shared"), f"{path}'s shared directories")


def closure(groups: dict[str, Group], names: Iterable[str]) -> set[str]:
    """Return the groups `names` and every group they depend on, transitively.

    Parameters
    ----------
    groups : dict of str to Group
        The manifest's groups.
    names : iterable of str
        The groups used.

    Returns
    -------
    set of str
        The names, with their dependencies.

    Raises
    ------
    Unreadable
        A name is no group of the manifest.
    """
    found: set[str] = set()
    pending = list(names)
    while pending:
        name = pending.pop()
        if name in found:
            continue
        if name not in groups:
            raise Unreadable(f"no C++ group {name} in the manifest")
        found.add(name)
        pending.extend(groups[name].depends)
    return found


def _say(text: str) -> None:
    """Print `text` at once, before the output of a program run after it."""
    print(text, flush=True)  # noqa: T201


def _includes(path: Path) -> list[tuple[int, str, str]]:
    """Return each include of `path`: its line number, its line, its path."""
    text = path.read_text(encoding="utf-8", errors="replace")
    return [
        (number, line.strip(), match.group(1))
        for number, line in enumerate(text.splitlines(), start=1)
        for match in _INCLUDE.finditer(line)
    ]


def included(path: Path, groups: Iterable[str]) -> set[str]:
    """Return the groups whose headers `path` includes.

    Parameters
    ----------
    path : Path
        A file of C++.
    groups : iterable of str
        The groups' names.

    Returns
    -------
    set of str
        Each group named by the first part of one of the file's includes.
    """
    names = set(groups)
    return {
        first
        for _, _, header in _includes(path)
        if (first := header.split("/", 1)[0]) in names and "/" in header
    }


def _files(root: Path, directory: str) -> list[Path]:
    """Return every file under `directory` of `root`, sorted.

    The files git lists, tracked or untracked but not ignored, or every
    file when `root` is not a repository.
    """
    try:
        listed = subprocess.run(
            ["git", "ls-files", "-z", "-co", "--exclude-standard", "--", directory],
            cwd=root,
            capture_output=True,
            check=True,
            text=True,
        ).stdout.split("\0")
    except (subprocess.CalledProcessError, FileNotFoundError):
        listed = [p.relative_to(root).as_posix() for p in (root / directory).rglob("*")]
    return sorted(root / p for p in listed if p and (root / p).is_file())


def _cycles(groups: dict[str, Group]) -> list[list[str]]:
    """Return each set of groups that depend on one another, sorted."""
    reach = {name: closure(groups, g.depends) for name, g in groups.items()}
    cycles: list[list[str]] = []
    for name in sorted(groups):
        if name not in reach[name] or any(name in c for c in cycles):
            continue
        cycles.append(sorted(n for n in reach[name] if name in reach[n]))
    return cycles


def problems(
    root: Path,
    groups: dict[str, Group],
    *,
    shared: Iterable[str],
    declared: Declared = BAZEL,
    folders: Iterable[str] | None = None,
) -> list[str]:
    """Return what breaks the layering rules, one message per problem.

    Parameters
    ----------
    root : Path
        The repository's root.
    groups : dict of str to Group
        The manifest's groups.
    shared : iterable of str
        The manifest's shared directories, relative to `root`; those under
        ``INCLUDE_ROOT`` are what rule 5 refuses.
    declared : Declared, default ``BAZEL``
        Where the build declares the groups' dependencies, for the fixes.
    folders : iterable of str, optional
        The folders under ``INCLUDE_ROOT`` by name, for rule 7; by default
        the first folder of each file listed there.

    Returns
    -------
    list of str
        Each problem, ending with a ``Fix:`` line: the includes refused
        (climbing out with ``..``, of a shared directory, of a group not
        depended on),
        then, group by group, the dependencies to name and the stale ones,
        then the cycles, then the folders no group nor shared directory
        is. Empty when every rule holds.
    """
    directories = [d.rstrip("/") for d in shared]
    word = declared.word
    found: list[str] = []
    for name in sorted(groups):
        group = groups[name]
        allowed = {name, *group.depends}
        for path in _files(root, group.dir) + _files(root, f"{TESTS}/{name}"):
            where = path.relative_to(root).as_posix()
            for number, line, header in _includes(path):
                first = header.split("/", 1)[0]
                target = f"{INCLUDE_ROOT}/{header}"
                inside = [d for d in directories if target.startswith(f"{d}/")]
                if header.startswith(".."):
                    found.append(
                        f"{where}:{number}: {line}: group {name} includes "
                        f"{header}, which climbs out with .., so the group it "
                        "reaches cannot be read.\n"
                        "Fix: include by the group's path from engine/src "
                        f'(#include "<group>/<header>")'
                    )
                elif inside:
                    found.append(
                        f"{where}:{number}: {line}: group {name} includes "
                        f"{target} of the shared directory {inside[0]}, which "
                        "no group may reach.\n"
                        f"Fix: move what {name} needs into a group, or drop "
                        "the include"
                    )
                elif "/" in header and first in groups and first not in allowed:
                    named = ", ".join(group.depends) or "nothing"
                    found.append(
                        f"{where}:{number}: {line}: group {name} includes "
                        f"{first}, which its {word} ({named}) does not name.\n"
                        f"Fix: add {first} to {declared.where(name)}, or drop "
                        "the include"
                    )
    for name in sorted(groups):
        group = groups[name]
        missing = closure(groups, group.depends) - set(group.depends) - {name}
        for other in sorted(missing):
            found.append(
                f"group {name}'s {word} ({', '.join(group.depends)}) leaves out "
                f"{other}, which they depend on: {word} is not transitive.\n"
                f"Fix: add {other} to {declared.where(name)}"
            )
        reads: set[str] = set()
        for path in _files(root, group.dir):
            reads |= included(path, groups)
        reached = closure(groups, reads - {name})
        for other in sorted(set(group.depends) - reached):
            found.append(
                f"group {name}'s {word} names {other}, which none of "
                f"{group.dir}/ includes, directly or through the groups it "
                f"includes: it is stale, and a change to {other} reruns "
                f"{name}, which it cannot affect.\n"
                f"Fix: remove {other} from {declared.where(name)}"
            )
    for cycle in _cycles(groups):
        found.append(
            f"groups {', '.join(cycle)} depend on one another in a cycle of "
            f"{word}.\n"
            f"Fix: remove the {word} entry that closes the cycle, moving what "
            "the groups share into a group of its own"
        )
    if folders is None:
        folders = {
            p.relative_to(root / INCLUDE_ROOT).parts[0]
            for p in _files(root, INCLUDE_ROOT)
            if len(p.relative_to(root / INCLUDE_ROOT).parts) > 1
        }
    known = {g.dir.rstrip("/") for g in groups.values()} | set(directories)
    for folder in sorted(set(folders)):
        place = f"{INCLUDE_ROOT}/{folder}"
        if place not in known:
            found.append(
                f"{place} is neither a group of the manifest nor a shared "
                "directory, so no rule of the layering reads it.\n"
                "Fix: make it a group (sq_group in its BUILD.bazel), or name "
                "it a shared directory (//engine:groups' shared)"
            )
    return found


def cli(argv: Sequence[str]) -> int:
    """Check the working tree's groups against Bazel's manifest of them.

    Parameters
    ----------
    argv : sequence of str
        The arguments after the program's name: ``--manifest`` (Bazel's
        manifest, ``//engine:groups``), ``--root`` (the repository's root,
        git's top level by default) and ``--folder`` (a folder under
        ``engine/src`` by name, given once a folder; by default those of the
        files listed there).

    Returns
    -------
    int
        0 when every rule holds; 1 when one does not, or the manifest cannot
        be read, each problem printed.
    """
    parser = argparse.ArgumentParser(prog="python -m validation._layering")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--folder", action="append")
    args = parser.parse_args(argv)
    root = args.root
    if root is None:
        root = Path(
            subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        )
    try:
        groups, shared = read(args.manifest)
    except Unreadable as error:
        _say(
            f"Layering: {error}.\n"
            "Fix: build //engine:groups, which each sq_group writes"
        )
        return 1
    found = problems(root, groups, shared=shared, folders=args.folder)
    for problem in found:
        _say(problem)
    if found:
        return 1
    _say(f"Layering: the {BAZEL.word} of {', '.join(sorted(groups))} hold.")
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
