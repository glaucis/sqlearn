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
  out of CMake's compile database: nothing can be read through it, every
  compile running in Bazel's sandbox;
- Bazel's output folder ``bazel-out/<configuration>/bin/``: ``<build>/<rest>``,
  and Bazel's ``_virtual_includes/<target>`` its package's folder; what it
  makes for an external repository (``bin/external/<repository>/``), as that
  repository's own path is placed, but a file it generates for a local
  repository, which lies in no folder of the checkout:
  ``<build>/<its place>/<rest>``;
- a package of the pip hub ``--hub`` (its repositories, or Bazel's
  repository contents cache they lie in): ``<hub>/site-packages/<rest>``;
- rules_python's interpreter: ``<its name>/include/<rest>``, its headers;
  any other path of it is refused, since nothing else of it is compiled;
- the SDK's and the compiler's folders, absolute: as they are.

The action fails when the module's linker map (``--map``) names a file the
link took, an archive, an object or a library, that the link's facts do
not: module.bzl's ``link`` group rebuilds them from the libraries, so a file
a library's options name (a bare ``libx.dylib``, an ``x.o``, a ``-Wl,``
path) would reach the module unchecked. Only the SDK's files (``--sdk``, the
toolchain's ``-isysroot``) and the compiler's runtime in the same Xcode's
toolchain are excused, each folder anchored by its ``/``; a line of the
object list it cannot read fails too. On Linux the map is GNU ld's
(``--map-format gnu``): its files are its ``LOAD`` lines; the lock's sysroot
and compiler runtime (``--system``) are excused, and the map is copied into
the folder as ``_duckdb.map`` (``--copy-map``), where the check reads them,
each needing its row of THIRD_PARTY.md.

The roots Bazel puts on every compile's quote path (the main repository's,
each external repository's and their twins under ``bin``) are no library's:
no file is read through them but by its path in a library's folder below.
Any other path fails, naming it, with a ``Fix:`` line.
"""

import argparse
import os
import re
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

LIBRARY_SUFFIXES = (".a", ".lo", ".o", ".so", ".dylib")
"""What a library's srcs give the link, not a compile."""

BAZEL_OUT = re.compile(r"^bazel-out/[^/]+/(bin)(?:/(.*))?$")
"""Bazel's output folder of one configuration, its bin."""

CONTENTS_CACHE = re.compile(r"/contents/[0-9a-f]{64}/[^/]+/site-packages/(.*)$")
"""A repository's files in Bazel's repository contents cache."""


class UnplacedError(Exception):
    """A path no rule places."""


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
        declared: list[str],
    ) -> None:
        """Keep what places a path.

        The local repositories' places, the hub's name, the execution root
        and the declared files' paths, relative to the execution root.
        """
        self.local = local
        self.hub = hub
        self.execroot = execroot.rstrip("/")
        self.folders = {
            str(folder) for path in declared for folder in PurePosixPath(path).parents
        }

    def _missing(self, relative: str) -> bool:
        """Return whether no declared file lies under an include folder.

        Nothing can be read through such a folder, so it is left out, as the
        check leaves a missing one out of CMake's compile database.
        """
        return _normal(relative) not in self.folders

    def _external(self, repository: str, rest: str, *, include: bool) -> str | None:
        """Place a path of an external repository.

        None for its root as an include folder, which Bazel puts on every
        compile's quote path, and for a missing include folder of a local one.
        """
        if include and not rest:
            return None
        if repository in self.local:
            if include and self._missing(f"external/{repository}/{rest}"):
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

    def place(self, path: str, *, include: bool = False) -> str | None:
        """Return where `path` lies, as the rows name places.

        None when it is a root no library is read through, or a missing
        include folder of the main or a local repository.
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
            if include:
                return None
            raise UnplacedError(shown)
        out = BAZEL_OUT.match(relative)
        if out:
            rest = out.group(2) or ""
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
                return self._external(repository, inside, include=include)
            if not rest:
                if include:
                    return None
                raise UnplacedError(shown)
            return f"<build>/{rest}"
        if relative.startswith("external/"):
            repository, _, rest = relative.removeprefix("external/").partition("/")
            return self._external(repository, rest, include=include)
        if relative.startswith(("bazel-out/", "../")):
            raise UnplacedError(shown)
        if include and self._missing(relative):
            return None
        return relative


def compiled(placer: Placer, sources: list[str], includes: list[str]) -> set[str]:
    """Return every place the compiles read; fail on one no rule places."""
    found: set[str] = set()
    unplaced: list[str] = []

    def add(path: str, *, include: bool) -> None:
        try:
            place = placer.place(path, include=include)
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
    # compiles are the libraries' own, read by the aspect. The action runs
    # in the execution root.
    placer = Placer(local, options.hub, os.getcwd(), declared)
    map_text = options.map.read_text(encoding="utf-8", errors="replace")
    gnu = options.map_format == "gnu"
    found = compiled(
        placer,
        options.sources.read_text(encoding="utf-8").split(),
        options.includes.read_text(encoding="utf-8").split(),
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
