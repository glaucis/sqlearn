"""Read DuckDB's step's records, for its tests.

step_flags_test.py and step_paths_test.py read CMake's cache, as name and value
(`cache`). step_paths_test.py reads every path the records name
(`path_failures`): each argument of each compile, split by its shape, and each
value of the cache, split on CMake's `;`. An absolute path must be under one of
the places the step may read; a relative one is first resolved against the
compile's folder (or the cache's), so a `../..` that leaves them is seen. An
argument of a flag the reader does not know is read as a path from its first
`/` on (`-B/x`), so an unknown shape fails closed; the system's named tools
are taken only as a whole argument or value, never glued to a flag; and a
path through Bazel's execution root only under the folders the step declares
(`EXECUTION_ROOT`). step_paths_cases_test.py holds this reader to made-up
records.
"""

import json
import os
import re
import shlex
from collections.abc import Iterator
from pathlib import Path
from typing import Any

GLUED = (
    "-isysroot",
    "-isystem",
    "-iquote",
    "-idirafter",
    "-iframework",
    "-iprefix",
    "-imacros",
    "-include",
    "--sysroot",
    "-MF",
    "-MT",
    "-MQ",
    "-I",
    "-L",
    "-F",
    "-o",
)
"""Flags whose path may be glued to them (`-I/x`), the longest first; given
apart (`-isystem /x`), the path is an argument of its own, read as one."""

SEPARATORS = re.compile(r"[;:,\[\]]")
"""What lists a value's parts: CMake's lists, colon and comma lists, and the
brackets of CMake's find-package messages."""

TEXT_ONLY = {
    "~/.duckdb/extensions": "DuckDB's extension folder at run time, compiled in as "
    "text (EXTENSION_DIRECTORIES), never read by the build",
}
"""Words shaped like paths that name nothing the build reads, each with why."""

SYSTEM_TOOLS = {
    "/usr/bin/git": "the step asks its two submodules' commits (sq_check_submodule)",
    "/usr/bin/uname": "DuckDB's CMake asks the machine's name",
    "/usr/bin/nm": "CMake's binutils, found and never run by the step's targets",
    "/usr/bin/objdump": "CMake's binutils, found and never run",
    "/usr/bin/strip": "CMake's binutils, found and never run (nothing installs)",
    "/usr/bin/install_name_tool": "CMake's binutils, found and never run",
    "/usr/bin/gcov": "CMake's coverage tool, found and never run",
    "/usr/include": "CMAKE_INSTALL_OLDINCLUDEDIR, a name: nothing installs",
}
"""The system's paths the records may name, each with why, each as a whole
argument or value alone (`/usr/bin/git`, never `-I/usr/bin/git`); any other
under /usr or /bin fails, as any other place does."""

EXECUTION_ROOT = re.compile(r"^(?P<root>.*/execroot/[^/]+)(?P<rest>/.*)?$")
"""A path through an execution root: its root (`<output base>/execroot/_main`)
and what follows it."""

THROUGH_EXECUTION_ROOT = (
    "/external/",
    "/bazel-out/",
    "/engine/bazel/duckdb/",
    "/engine/cmake/",
)
"""The folders of the execution root the step may read: the repositories,
Bazel's outputs, and the two of engine/ it declares (its CMake project and
engine/cmake's helpers). The rest of the root are links into the checkout,
which it does not declare."""


def cache(path: Path) -> dict[str, str]:
    """Return CMakeCache.txt's entries, each name without its type."""
    return cache_entries(path.read_text(encoding="utf-8"))


def cache_entries(text: str) -> dict[str, str]:
    """Return a cache's entries, each name without its type, from its text."""
    entries = {}
    for line in text.splitlines():
        if not line or line.startswith(("#", "//")) or "=" not in line:
            continue
        key, _, value = line.partition("=")
        entries[key.partition(":")[0]] = value
    return entries


def _parts(value: str) -> Iterator[tuple[str, bool]]:
    """Yield the parts of a value that could be paths, each with whether plain.

    A part `@file` (a response file) is its file, and `NAME=/x` its value:
    neither is plain, the part as it stands in a list of the value.
    """
    for part in SEPARATORS.split(
        value.replace("\\", "").replace('"', "").replace("'", "")
    ):
        word = part.strip()
        name, equals, after = word.partition("=")
        if equals and "/" not in name:
            word = after
        word = word.removeprefix("@")
        if word and "://" not in word and ("/" in word or word.startswith("~")):
            yield word, word == part.strip()


def _words(value: str) -> Iterator[str]:
    """Yield the parts of a value that could be paths."""
    for word, _ in _parts(value):
        yield word


def argument_paths(argument: str) -> Iterator[tuple[str, bool]]:
    """Yield the paths one compile argument names, by its shape.

    Each with whether it stands alone, a whole part of a list and glued to
    no flag, as a tool named in SYSTEM_TOOLS must.
    """
    if not argument.startswith("-"):
        yield from _parts(argument)
        return
    if "=" in argument:
        yield from ((word, False) for word in _words(argument.partition("=")[2]))
        return
    if argument.startswith(("-Wl,", "-Wa,")):
        yield from ((word, False) for word in _words(argument[4:]))
        return
    for flag in GLUED:
        if argument.startswith(flag) and len(argument) > len(flag):
            yield from ((word, False) for word in _words(argument[len(flag) :]))
            return
    # A flag the reader does not know (-B/x, -working-directory/x,
    # -cxx-isystem/x): what follows its first / is read as a path, so an
    # unknown shape fails unless the path is allowed.
    if "/" in argument:
        yield from ((word, False) for word in _words(argument[argument.index("/") :]))


def _outside(
    word: str, folder: str, places: tuple[str, ...], whole: bool
) -> str | None:
    """Return the path a word names when it is outside `places`, else None.

    `whole` says the word stands alone, a whole part of an argument or a
    value glued to no flag, as a tool of SYSTEM_TOOLS must to be taken.
    """
    if word in TEXT_ONLY or (whole and word in SYSTEM_TOOLS):
        return None
    if word.startswith("~"):
        return word
    path = os.path.normpath(
        word if word.startswith("/") else os.path.join(folder, word)
    )
    if whole and path in SYSTEM_TOOLS:
        return None
    if not (path + "/").startswith(places):
        return path
    through = EXECUTION_ROOT.match(path)
    if through and not ((through["rest"] or "/") + "/").startswith(
        THROUGH_EXECUTION_ROOT
    ):
        return path
    return None


def _entry_words(entry: dict[str, Any]) -> Iterator[tuple[str, bool]]:
    """Yield every word of a compile entry that could be a path, and whether whole."""
    arguments = entry.get("arguments") or shlex.split(entry["command"])
    for argument in arguments:
        yield from argument_paths(argument)
    for key in ("file", "directory", "output"):
        if key in entry:
            yield from _parts(entry[key])


def path_failures(
    texts: dict[str, str], places: tuple[str, ...], named: dict[str, str]
) -> list[str]:
    """Return each path the records name outside `places`.

    `texts` holds a record's text by its name (compile_commands.json,
    CMakeCache.txt); `places` the folders the step may read, each ending with
    `/`; `named` places to call by what they are (a .venv, Homebrew).
    """
    failures = []
    found: list[tuple[str, str]] = []
    database = texts.get("compile_commands.json")
    if database is not None:
        for number, entry in enumerate(json.loads(database), start=1):
            where = f"compile_commands.json, entry {number} ({entry.get('file', '?')})"
            found.extend(
                (where, path)
                for word, whole in _entry_words(entry)
                if (path := _outside(word, entry["directory"], places, whole))
            )
    text = texts.get("CMakeCache.txt")
    if text is not None:
        folder = cache_entries(text).get("CMAKE_CACHEFILE_DIR", "/")
        for number, line in enumerate(text.splitlines(), start=1):
            if not line or line.startswith(("#", "//")) or "=" not in line:
                continue
            where = f"CMakeCache.txt:{number} ({line.partition(':')[0]})"
            value = line.partition("=")[2]
            for piece in value.split(";"):
                try:
                    arguments = shlex.split(piece)
                except ValueError:
                    arguments = piece.split()
                found.extend(
                    (where, path)
                    for argument in arguments
                    for word, whole in argument_paths(argument)
                    if (path := _outside(word, folder, places, whole))
                )
    for where, path in found:
        what = next((what for what, place in named.items() if place in path), None)
        why = f"names {what}" if what else "names a place the step may not read"
        failures.append(f"{where} {why}: {path}")
    return failures
