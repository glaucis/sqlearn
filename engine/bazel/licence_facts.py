"""Write the licence check's facts (engine/bazel/licences.bzl).

Run by Bazel's own Python with ``-I``, it reads what the module's compiles
read (the libraries' sources and include folders, one a line: DuckDB's
among them, which Bazel compiles since part 5 of the build loop), the paths
of every file those compiles are declared to read, the module's link inputs
and its linker's map, and writes into ``--out``:

- ``compiled.txt``: each source, header and include folder, placed as
  THIRD_PARTY.md's rows name places, one a line, sorted; a library's
  headers are placed file by file, as its sources are, so a header read
  through no include folder of its own (a repository's root) still needs
  its row;
- ``link.txt``: each input of the link, an output of Bazel relative to bin,
  so it lies inside the folder, the build; any other relative path, a file
  of the source tree, as ``../../<path>``, so it lies outside, where the
  check refuses it as it refuses a library from outside CMake's build, and
  a relative ``-L`` or ``-F`` folder likewise; other flags and absolute
  paths as the link names them.

A place, by where the path lies:

- the main repository: its path there;
- a local repository (``--local <canonical name>=<place>``): under its place;
  an include folder of it or of the main repository under which no declared
  file lies (``--declared``) is left out, as the check leaves a missing one
  out of CMake's compile database: nothing can be read through it. A
  folder DuckDB's step names is another matter, since its compiles run
  outside the sandbox and could read an undeclared file there. Of
  duckdb-python the step's sources are every file
  (``@duckdb_python//:sources``), so a folder of that repository with no
  declared file under it is empty or missing, and is left out. Of the main
  repository the step reads only its project and pins, so a folder it
  names there with no declared file under it fails the action, but for
  the two of :data:`STEP_MISSING_ALLOWED`, DuckDB's own relative paths
  resolved from the project, which do not exist;
- Bazel's output folder ``bazel-out/<configuration>/bin/``: ``<build>/<rest>``,
  and Bazel's ``_virtual_includes/<target>`` its package's folder; what it
  makes for an external repository (``bin/external/<repository>/``), as that
  repository's own path is placed, but a file it generates for a local
  repository, which lies in no folder of the checkout:
  ``<build>/<its place>/<rest>``;
- DuckDB's step's own CMake build (``bazel-out/<configuration>/_sq_duckdb_step/
  <package>/<name>/``): ``<build>/<rest>``, as CMake's build of the wheel names
  the same files today; but its ``nanobind/``, the copy step.sh makes of the
  hub's package, is that package's (``<hub>/site-packages/nanobind/<rest>``);
- a package of the pip hub ``--hub`` (its repositories, or Bazel's
  repository contents cache they lie in): ``<hub>/site-packages/<rest>``;
- rules_python's interpreter: ``<its name>/include/<rest>``, its headers;
  any other path of it is refused, since nothing else of it is compiled;
- the SDK's and the compiler's folders, absolute: as they are.

What reads DuckDB's CMake step's compile database (`compiled`'s `report`,
:func:`linked_entries`, the placing of the step's build) is no longer given
one by :func:`main`: the module links no archive of the step's. It stays,
held by its cases, while the step builds the SQL tests' runner, and goes
with the step. Of the step's compile database only the entries whose
object the module's link took were read (``--map``, the linker's map:
each archive member it loaded): the step also compiles DuckDB's test runner and its demo
extensions, which the module never links. An entry is matched by its
object's name, so two objects of one name keep both entries: the check may
read more than is linked, never less. The action fails when the map names
no member (its format moved) or none of the step's archives (they moved),
when a member of the step's archives matches no entry, and when the map
names a file the link took, an archive, an object or a library, that the
link's facts do not: module.bzl's ``link`` group rebuilds them from the
libraries, so a file a library's options name (a bare ``libx.dylib``, an
``x.o``, a ``-Wl,`` path) would reach the module unchecked. Only the SDK's
files (``--sdk``, the toolchain's ``-isysroot``) and the compiler's runtime
in the same Xcode's toolchain are excused, each folder anchored by its
``/``; a line of the object list it cannot read fails too. On Linux the map
is GNU ld's (``--map-format gnu``): its members are every ``archive(member)``
it names, its files its ``LOAD`` lines; the lock's sysroot and compiler
runtime (``--system``) are excused, and the map is copied into the folder as
``_duckdb.map`` (``--copy-map``), where the check reads them, each needing
its row of THIRD_PARTY.md.

The roots Bazel puts on every compile's quote path (the main repository's,
each external repository's and their twins under ``bin``) are no library's:
no file is read through them but by its path in a library's folder below.
Any other path fails, naming it, with a ``Fix:`` line.
"""

import argparse
import os
import re
import shlex
import sys
from pathlib import Path, PurePosixPath

SYSTEM = re.compile(
    r"^/Applications/Xcode[^/]*\.app/"
    r"|^/Library/Developer/"
    r"|^/usr/include/"
    r"|^/usr/lib/clang/"
)
"""The SDK's and the compiler's folders, kept as they are: of /Applications
an Xcode's ``.app`` alone, so a folder named like one (``XcodeEvil/``) is
not the system's; validation/_licences.py's SYSTEM holds the same."""

FOLDER_FLAGS = (
    "-I",
    "-isystem",
    "-iquote",
    "-idirafter",
    "-F",
    "-iframework",
    "-isysroot",
    "--sysroot",
)
"""The flags whose value is a folder a compile reads headers from; the same
as engine/bazel/licences.bzl's ``_FOLDER_FLAGS``, which reads a library's."""

FILE_FLAGS = ("-include", "-imacros")
"""The flags whose value is a file a compile reads; licences.bzl's
``_FILE_FLAGS``."""

LONGER_FLAGS = ("-isystem-after", "-iframeworkwithsysroot", "-include-pch")
"""Clang's flags whose names begin with one of FOLDER_FLAGS or FILE_FLAGS:
clang reads the longest name, so these are not those flags with a value.
The facts do not read them, and refuse them; licences.bzl's
``_LONGER_FLAGS``."""

NOT_PATHS = ("-D", "-U")
"""The flags whose joined value is no path read, a macro's definition. A
computed include (``-DHDR="/x.h"`` with ``#include HDR``) goes unseen."""

MODULE_NAME = "-fmodule-name="
"""A module's name (Bazel's layering check gives ``-fmodule-name=//<label>``),
which reads as a path from its ``//`` and names none; licences.bzl's
``_LAYERING_CHECK`` takes it, and the module maps Bazel writes, in a
library's lines. The step's CMake gives neither."""

GLUED_ABSOLUTE = re.compile(r"^-[^=/]*=?(/.*)$")
"""A flag joined to a path holding ``/``, with ``=`` or without:
``-cxx-isystem/x``, ``--include-directory=/x``; errs on the side of
refusing."""

STEP_SOURCES = "duckdb_python"
"""The local repository every file of which DuckDB's step declares
(``@duckdb_python//:sources``): a folder of it with no declared file under
it is empty or missing."""

STEP_NANOBIND = "nanobind"
"""The folder of DuckDB's step's build that holds step.sh's copy of the pip
hub's nanobind package: its files are placed as that package's."""

STEP_MISSING_ALLOWED = (
    "engine/bazel/duckdb/third_party/zstd/include",
    "engine/bazel/duckdb/tools/cpp",
)
"""The folders of the main repository DuckDB's step names that do not exist:
DuckDB's own relative paths, resolved from the step's project under
engine/bazel/duckdb/. Any other folder of it the step names must hold a
declared file."""

LIBRARY_SUFFIXES = (".a", ".lo", ".o", ".so", ".dylib")
"""What a library's srcs give the link, not a compile."""

BAZEL_OUT = re.compile(r"^bazel-out/[^/]+/(bin|_sq_duckdb_step)(?:/(.*))?$")
"""Bazel's output folder of one configuration, its bin or the step's build."""

CONTENTS_CACHE = re.compile(r"/contents/[0-9a-f]{64}/[^/]+/site-packages/(.*)$")
"""A repository's files in Bazel's repository contents cache."""


class UnplacedError(Exception):
    """A path no rule places."""


class UndeclaredFolderError(UnplacedError):
    """A folder DuckDB's step names, with no declared file under it.

    Of the main repository, the execution root itself among them, or of a
    local repository other than :data:`STEP_SOURCES`.
    """


def _normal(path: str) -> str:
    """Return a path with ``.`` and ``..`` folded, as the compiler reads it."""
    parts: list[str] = []
    for part in PurePosixPath(path).parts:
        if part == "..":
            if parts and parts[-1] not in ("/", ".."):
                parts.pop()
            else:
                parts.append(part)
        elif part != ".":
            parts.append(part)
    if not parts:
        return "."
    return str(PurePosixPath(*parts))


class Placer:
    """Places paths of one execution root, relative or absolute."""

    def __init__(
        self,
        local: dict[str, str],
        hub: str,
        execroot: str,
        step_build: str,
        declared: list[str],
    ) -> None:
        """Keep what places a path.

        The local repositories' places, the hub's name, the execution root,
        the step's build (``<package>/<name>`` under ``_sq_duckdb_step``)
        and the declared files' paths, relative to the execution root.
        """
        self.local = local
        self.hub = hub
        self.execroot = execroot.rstrip("/")
        self.step_build = step_build.strip("/")
        self.folders = {
            str(folder) for path in declared for folder in PurePosixPath(path).parents
        }

    def _missing(self, relative: str) -> bool:
        """Return whether no declared file lies under an include folder.

        Nothing can be read through such a folder, so it is left out, as the
        check leaves a missing one out of CMake's compile database.
        """
        return _normal(relative) not in self.folders

    def _external(
        self, repository: str, rest: str, *, include: bool, step: bool = False
    ) -> str | None:
        """Place a path of an external repository.

        None for its root as an include folder, which Bazel puts on every
        compile's quote path, and for a missing include folder of a local one;
        one DuckDB's step names (`step`) is refused instead
        (:class:`UndeclaredFolderError`), but of :data:`STEP_SOURCES`.
        """
        if include and not rest and not step:
            return None
        if repository in self.local:
            if include and self._missing(f"external/{repository}/{rest}"):
                if step and repository.rpartition("+")[2] != STEP_SOURCES:
                    raise UndeclaredFolderError(f"external/{repository}/{rest}")
                return None
            return (
                f"{self.local[repository]}/{rest}" if rest else self.local[repository]
            )
        if repository.startswith(f"rules_python++pip+{self.hub}_"):
            head, _, tail = rest.partition("site-packages/")
            if not head and tail:
                return f"{self.hub}/site-packages/{tail}"
        if repository.startswith("rules_python++python+") and (
            rest == "include" or rest.startswith("include/")
        ):
            # The interpreter's headers alone: nothing else of it is compiled.
            return f"{repository.removeprefix('rules_python++python+')}/{rest}"
        raise UnplacedError(f"external/{repository}/{rest}")

    def place(
        self, path: str, *, include: bool = False, step: bool = False
    ) -> str | None:
        """Return where `path` lies, as the rows name places.

        None when it is a root no library is read through, or a missing
        include folder of the main or a local repository. A main-repository
        include folder DuckDB's step names (`step`) with no declared file
        under it is refused instead (:class:`UndeclaredFolderError`), but
        for :data:`STEP_MISSING_ALLOWED`: the step's compiles run outside
        the sandbox, and could read an undeclared file there. So is the
        execution root itself, and a local repository's folder with no
        declared file, but of :data:`STEP_SOURCES`.
        """
        shown = path
        path = _normal(path)
        if path.startswith("/"):
            cached = CONTENTS_CACHE.search(path)
            if cached:
                return f"{self.hub}/site-packages/{cached.group(1)}"
            if SYSTEM.match(path):
                return path
            if path == self.execroot:
                relative = "."
            elif path.startswith(self.execroot + "/"):
                relative = path[len(self.execroot) + 1 :]
            else:
                raise UnplacedError(shown)
        else:
            relative = path
        if relative == ".":
            if include and step:
                raise UndeclaredFolderError(shown)
            if include:
                return None
            raise UnplacedError(shown)
        out = BAZEL_OUT.match(relative)
        if out:
            kind, rest = out.group(1), out.group(2) or ""
            if kind == "_sq_duckdb_step":
                build = self.step_build
                if rest != build and not rest.startswith(build + "/"):
                    raise UnplacedError(shown)
                inside = rest[len(build) + 1 :]
                if inside == STEP_NANOBIND or inside.startswith(STEP_NANOBIND + "/"):
                    return f"{self.hub}/site-packages/{inside}"
                return f"<build>/{inside}" if inside else "<build>"
            if "/_virtual_includes/" in f"/{rest}":
                rest = rest.partition("_virtual_includes/")[0].rstrip("/")
                if not rest.startswith("external/"):
                    return rest or None
            if rest.startswith("external/"):
                # What Bazel makes for an external repository is that
                # repository's: its generated files, its include folders'
                # twins, its packages' virtual includes. A file Bazel
                # generates for a local repository (DuckDB's unity wrappers,
                # describe files and version headers, made in
                # duckdb-python's) lies in no folder of the checkout: it is
                # placed in the build, under the repository's place.
                repository, _, inside = rest.removeprefix("external/").partition("/")
                if not include and inside and repository in self.local:
                    return f"<build>/{self.local[repository]}/{inside}"
                return self._external(repository, inside, include=include, step=step)
            if not rest:
                if include:
                    return None
                raise UnplacedError(shown)
            return f"<build>/{rest}"
        if relative.startswith("external/"):
            repository, _, rest = relative.removeprefix("external/").partition("/")
            return self._external(repository, rest, include=include, step=step)
        if relative.startswith(("bazel-out/", "../")):
            raise UnplacedError(shown)
        if include and self._missing(relative):
            if step and _normal(relative) not in STEP_MISSING_ALLOWED:
                raise UndeclaredFolderError(shown)
            return None
        return relative


def _flag_value(argument: str, flag: str) -> str | None:
    """Return the value `argument` joins to `flag`, "" for the flag alone, or None.

    Any value joined to a flag is the flag's (``-includeconfig.h``), as
    clang reads it, but for the flags of :data:`LONGER_FLAGS`, which
    :func:`flagged` refuses first.
    """
    if argument == flag:
        return ""
    if argument.startswith(flag + "="):
        return argument[len(flag) + 1 :]
    if argument.startswith(flag) and not flag.startswith("--"):
        return argument[len(flag) :]
    return None


def _absolute(argument: str) -> str | None:
    """Return the absolute path an argument names, alone or joined to a flag."""
    if argument.startswith("/"):
        return argument
    if argument.startswith((*NOT_PATHS, MODULE_NAME)):
        return None
    joined = GLUED_ABSOLUTE.match(argument)
    return joined.group(1) if joined else None


def flagged(arguments: list[str], source: str = "") -> tuple[list[str], list[str]]:
    """Return the folders and the files a compile command's include flags name.

    Each flag is read separate from its value (``-I x``), joined to it
    (``-Ix``), or with ``=`` (``--sysroot=x``), as licences.bzl's
    ``_flagged`` reads a library's; ``-Xclang`` passes its next argument
    on, read as an argument. A flag of :data:`LONGER_FLAGS` is refused
    (:class:`UnplacedError`). Any other absolute path, alone or joined
    to another flag (clang's long and glued forms, ``-cxx-isystem/x``,
    ``--include-directory=/x``, a path passed on by ``-Xclang``), is
    refused (:class:`UnplacedError`) unless it is the system's
    (:data:`SYSTEM`): what it names would be read unseen. The program, the
    first argument, and the compile's own `source` are not refused.
    """
    folders: list[str] = []
    files: list[str] = []
    unconsumed: list[str] = []
    it = iter(arguments[1:])
    for argument in it:
        if argument == "-Xclang":
            # It passes the next argument on; read that as an argument.
            continue
        if argument.startswith(LONGER_FLAGS):
            raise UnplacedError(
                f"{argument} (a longer flag the licence facts do not read)"
            )
        for flag in FILE_FLAGS + FOLDER_FLAGS:
            value = _flag_value(argument, flag)
            if value is None:
                continue
            if not value:
                value = next(it, "")
                if value == "-Xclang":
                    value = next(it, "")
            if value:
                (files if flag in FILE_FLAGS else folders).append(value)
            break
        else:
            path = _absolute(argument)
            if path and argument != source and not SYSTEM.match(_normal(path)):
                unconsumed.append(argument)
    if unconsumed:
        raise UnplacedError(
            f"{', '.join(unconsumed)} (a path no include flag consumed)"
        )
    return folders, files


def _step_build(report: list[dict]) -> tuple[str, str]:
    """Return the execution root and the step's build under it.

    The build is ``<package>/<name>`` after ``_sq_duckdb_step/``, the folder
    each entry of the step's compile database runs in.
    """
    folders = {entry["directory"] for entry in report}
    marker = "/bazel-out/"
    if len(folders) == 1:
        (folder,) = folders
        execroot, _, rest = folder.partition(marker)
        build = rest.partition("/_sq_duckdb_step/")[2]
        if execroot and build:
            return execroot, build
    msg = (
        f"DuckDB's step's compile database runs in {sorted(folders)}, not in "
        "one folder under bazel-out/<configuration>/_sq_duckdb_step/.\nFix: "
        "build the step again (bazel build //engine/bazel/duckdb:step)"
    )
    raise SystemExit(msg)


def compiled(
    placer: Placer, sources: list[str], includes: list[str], report: list[dict]
) -> set[str]:
    """Return every place the compiles read; fail on one no rule places."""
    found: set[str] = set()
    unplaced: list[str] = []
    undeclared: list[str] = []

    def add(path: str, *, include: bool, step: bool = False) -> None:
        try:
            place = placer.place(path, include=include, step=step)
        except UndeclaredFolderError as error:
            undeclared.append(str(error))
            return
        except UnplacedError as error:
            unplaced.append(str(error))
            return
        if place is not None:
            found.add(place.rstrip("/") if place != "/" else place)

    for source in sources:
        # A library's srcs give the link its archives and objects, which the
        # link's facts hold; every other kind is read by a compile.
        if not source.endswith(LIBRARY_SUFFIXES):
            add(source, include=False)
    for include in includes:
        add(include, include=True)
    for entry in report:
        directory = entry["directory"]
        arguments = entry.get("arguments") or shlex.split(entry["command"])
        add(str(PurePosixPath(directory, entry["file"])), include=False)
        try:
            folders, files = flagged(arguments, entry["file"])
        except UnplacedError as error:
            unplaced.append(str(error))
            continue
        for include in folders:
            add(str(PurePosixPath(directory, include)), include=True, step=True)
        for file in files:
            add(str(PurePosixPath(directory, file)), include=False)
    if undeclared:
        listed = "\n".join(f"  {p}" for p in sorted(set(undeclared)))
        msg = (
            f"DuckDB's step names these folders of the main repository, with "
            f"no declared file under them:\n{listed}\nIts compiles run "
            "outside the sandbox, so a file there would be read unseen.\nFix: "
            "make the step's sources hold the folder's files "
            "(engine/bazel/duckdb/step.bzl), or, when the folder does not "
            "exist, name it in STEP_MISSING_ALLOWED "
            "(engine/bazel/licence_facts.py)"
        )
        raise SystemExit(msg)
    if unplaced:
        listed = "\n".join(f"  {p}" for p in sorted(set(unplaced)))
        msg = (
            f"These paths of the module's compiles have no place the licence "
            f"check reads:\n{listed}\nFix: place them in engine/bazel/"
            "licence_facts.py, by the kind of folder they lie in (a local "
            "repository joins _LOCAL_REPOSITORIES in engine/bazel/tree.bzl)"
        )
        raise SystemExit(msg)
    return found


OBJECT_LINE = re.compile(r"^\[\s*\d+\]\s+(.+?)(?:\(([^()]+)\))?$")
"""A line of the object list of ld64's map: ``[ n] <file>`` or
``[ n] <archive>(<member>)``; a path may hold spaces."""

SYNTHESIZED = "linker synthesized"
"""The object list's line for what the linker makes itself."""


def _object_lines(text: str) -> list[tuple[str, str | None]]:
    """Return each line of the map's object list as (file, member or None).

    Fail on a line it cannot read, so no file of the link is skipped unseen.
    """
    objects = text.partition("# Object files:")[2].partition("# Sections:")[0]
    found = []
    for line in objects.splitlines():
        line = line.strip()
        if not line:
            continue
        parsed = OBJECT_LINE.match(line)
        if not parsed:
            msg = (
                f"A line of the module's linker map's object list is not one "
                f"ld64 writes: {line!r}.\nFix: read the map's lines as ld "
                "writes them (engine/bazel/licence_facts.py, OBJECT_LINE)"
            )
            raise SystemExit(msg)
        if parsed.group(1) != SYNTHESIZED:
            found.append((parsed.group(1), parsed.group(2)))
    return found


def map_members(text: str) -> list[tuple[str, str]]:
    """Return each archive member a linker's map loaded, with its archive.

    Read from the map's object list.
    """
    return [(f, m) for f, m in _object_lines(text) if m is not None]


def linked_entries(
    report: list[dict], members: list[tuple[str, str]], step_lib: str
) -> list[dict]:
    """Return the entries of the step's compile database the link took.

    Fail when the map names no member, none of the step's archives (under
    `step_lib`), or a member of them that no entry compiles.
    """
    if not members:
        msg = (
            "The module's linker map names no archive member, so what it "
            "linked of DuckDB's step cannot be read.\nFix: read the map's "
            "object list as ld writes it (engine/bazel/licence_facts.py, OBJECT_LINE)"
        )
        raise SystemExit(msg)
    if not any(archive.startswith(step_lib) for archive, _ in members):
        msg = (
            f"The module's linker map names no member of DuckDB's step's "
            f"archives ({step_lib}), so the step's compile database cannot be "
            "matched to the link.\nFix: find where the step's archives now "
            "lie (engine/bazel/duckdb/step.bzl), and read them from there"
        )
        raise SystemExit(msg)
    names = {PurePosixPath(entry["output"]).name for entry in report}
    orphans = sorted(
        f"{archive}({member})"
        for archive, member in members
        if archive.startswith(step_lib) and member not in names
    )
    if orphans:
        listed = "\n".join(f"  {o}" for o in orphans)
        msg = (
            f"These members of DuckDB's step's archives were linked, but no "
            f"entry of its compile database compiles them:\n{listed}\nFix: "
            "match the members to the database's objects "
            "(engine/bazel/licence_facts.py, linked_entries)"
        )
        raise SystemExit(msg)
    linked = {member for _, member in members}
    return [e for e in report if PurePosixPath(e["output"]).name in linked]


def map_files(text: str) -> list[str]:
    """Return each file the map's object list names.

    An archive a member was taken from, an object, a library; never the
    linker's own.
    """
    return [f for f, _ in _object_lines(text)]


GNU_HEADING = "Linker script and memory map"
"""The heading of GNU ld's map that its ``LOAD`` lines follow."""

GNU_LOAD = re.compile(r"^LOAD (.+?)\s*$", re.MULTILINE)
"""A file GNU ld opened: an object, an archive, a library."""

GNU_MEMBER = re.compile(r"(?<!\S)([^\s()]+\.a)\(([^\s()]+)\)")
"""An archive member GNU ld's map names, anywhere in it: as included to
satisfy a reference, as the file an input section came from (a member
loaded whole names no reference), or as one whose sections it dropped."""

GNU_OWN = ("linker stubs",)
"""What GNU ld's ``LOAD`` lines name that it makes itself."""


def _gnu(text: str) -> str:
    """Return GNU ld's map, failing on text that is not one."""
    if GNU_HEADING not in text or not GNU_LOAD.search(text):
        msg = (
            f"The module's linker map has no {GNU_HEADING!r} with LOAD lines, "
            "so it is not a map GNU ld writes and what the link took cannot "
            "be read.\nFix: read the map as the linker writes it "
            "(engine/bazel/licence_facts.py, GNU_LOAD)"
        )
        raise SystemExit(msg)
    return text


def gnu_members(text: str) -> list[tuple[str, str]]:
    """Return each archive member GNU ld's map names, with its archive, once."""
    return list(dict.fromkeys(GNU_MEMBER.findall(_gnu(text))))


def gnu_files(text: str) -> list[str]:
    """Return each file GNU ld's map says it opened (its ``LOAD`` lines)."""
    return [f for f in dict.fromkeys(GNU_LOAD.findall(_gnu(text))) if f not in GNU_OWN]


RUNTIME = re.compile(
    r"^(?P<developer>/.+?)/Toolchains/[^/]+\.xctoolchain/usr/lib/clang/[0-9][^/]*/lib/darwin/"
)
"""The compiler's own runtime folder in an Xcode's toolchain."""


def excused(path: str, sdk: str, system: tuple[str, ...] = ()) -> bool:
    """Return whether a file the link took is the system's own.

    On macOS the SDK's (`sdk`, the toolchain's ``-isysroot``), or the
    compiler's runtime in the toolchain of the same Xcode as the SDK
    (``<developer>/Toolchains/<name>.xctoolchain/usr/lib/clang/<version>/
    lib/darwin/``); on Linux one under a folder of `system`, the lock's
    sysroot and compiler runtime, which the check reads from the map
    instead. Each folder ends with ``/``, so a sibling of its name is not
    excused, and the path is normalised first, so ``..`` cannot lead out
    of one.
    """
    # Folded first: a ``..`` after the SDK's or the runtime's folder leads
    # out of it.
    path = os.path.normpath(path)
    if any(path.startswith(os.path.normpath(f) + "/") for f in system if f):
        return True
    if not sdk:
        return False
    if path.startswith(sdk.rstrip("/") + "/"):
        return True
    developer = sdk.partition("/Platforms/")[0]
    runtime = RUNTIME.match(path)
    return bool(runtime and runtime.group("developer") == developer)


def unlisted_files(
    files: list[str], lines: list[str], sdk: str, system: tuple[str, ...] = ()
) -> list[str]:
    """Return the files of the map that the link's facts do not name.

    The system's are left out (:func:`excused`); the facts are the module's
    ``link`` output group, before link() writes them.
    """
    named = set(lines)
    return sorted({f for f in files if f not in named and not excused(f, sdk, system)})


def link(lines: list[str]) -> list[str]:
    """Return the link's inputs as the check reads them against the folder.

    An output of Bazel (under ``bazel-out/<configuration>/bin/``) is written
    relative to bin, so it lies inside the folder, the build; any other
    relative path is a file of the source tree, a prebuilt library, written
    ``../../<path>``, so it lies outside, where it is in the checkout, and
    the check refuses it as it refuses one of CMake's from outside its
    build; flags and absolute paths as the link names them.
    """
    found = []
    for line in lines:
        out = BAZEL_OUT.match(line)
        if out and out.group(1) == "bin" and out.group(2):
            found.append(out.group(2))
        elif line.startswith("bazel-out/"):
            msg = (
                f"{line} is an input of the module's link outside Bazel's bin "
                "folder.\nFix: link only what a target builds"
            )
            raise SystemExit(msg)
        elif line.startswith(("-L", "-F")) and not line[2:].startswith("/"):
            # A folder of the source tree, as a file of it is written.
            folder = BAZEL_OUT.match(line[2:])
            if folder and folder.group(1) == "bin" and folder.group(2):
                found.append(line[:2] + folder.group(2))
            else:
                found.append(f"{line[:2]}../../{line[2:]}")
        elif line.startswith(("-", "/")):
            found.append(line)
        else:
            found.append(f"../../{line}")
    return found


def copy_map(source: Path, out: Path) -> Path:
    """Copy the linker's map into ``out`` as ``_duckdb.map``.

    Parameters
    ----------
    source : Path
        The map the link wrote.
    out : Path
        The facts' folder.

    Returns
    -------
    Path
        The copy.
    """
    copy = out / "_duckdb.map"
    copy.write_bytes(source.read_bytes())
    return copy


def main(argv: list[str]) -> int:
    """Write compiled.txt and link.txt into --out."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--includes", type=Path, required=True)
    parser.add_argument("--link", type=Path, required=True)
    parser.add_argument("--map", type=Path, required=True)
    parser.add_argument("--declared", type=Path, required=True)
    parser.add_argument("--hub", required=True)
    parser.add_argument("--sdk", default="")
    parser.add_argument("--system", action="append", default=[])
    parser.add_argument("--map-format", choices=("ld64", "gnu"), required=True)
    parser.add_argument("--copy-map", action="store_true")
    parser.add_argument("--local", action="append", default=[])
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args(argv)

    local = dict(entry.split("=", 1) for entry in options.local)
    declared = options.declared.read_text(encoding="utf-8").split()
    # DuckDB is compiled by Bazel since part 5 of the build loop: its
    # compiles are the libraries' own, read by the aspect, and no step's
    # compile database is read. The action runs in the execution root.
    placer = Placer(local, options.hub, os.getcwd(), "", declared)
    map_text = options.map.read_text(encoding="utf-8", errors="replace")
    gnu = options.map_format == "gnu"
    found = compiled(
        placer,
        options.sources.read_text(encoding="utf-8").split(),
        options.includes.read_text(encoding="utf-8").split(),
        [],
    )
    lines = options.link.read_text(encoding="utf-8").splitlines()
    files = gnu_files(map_text) if gnu else map_files(map_text)
    missing = unlisted_files(files, lines, options.sdk, tuple(options.system))
    if missing:
        listed = "\n".join(f"  {m}" for m in missing)
        msg = (
            f"The module's linker map names files its link facts lack:\n"
            f"{listed}\nFix: name every library the link takes in sq_module's "
            "link output group (engine/bazel/module.bzl, _link_inputs)"
        )
        raise SystemExit(msg)
    inputs = link(lines)
    options.out.mkdir(parents=True, exist_ok=True)
    (options.out / "compiled.txt").write_text(
        "".join(f"{p}\n" for p in sorted(found)), encoding="utf-8"
    )
    (options.out / "link.txt").write_text(
        "".join(f"{i}\n" for i in inputs), encoding="utf-8"
    )
    if options.copy_map:
        # validation/_licences.py reads it as CMake's map on Linux: what the
        # compiler added to the link by itself, each needing its row.
        copy_map(options.map, options.out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
