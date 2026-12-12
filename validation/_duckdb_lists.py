"""The check of DuckDB's lists at a version bump: what Bazel builds DuckDB
from against what DuckDB's own CMake files build at the pin.

Bazel builds DuckDB with its own rules (engine/bazel/third_party/
duckdb_targets.bzl): its src/ found by pattern, one unity group a folder, its
third-party libraries and parquet's by explicit lists, the allocator chosen
by place, a few definitions of its own, and DuckDB's architecture flags in
engine/bazel/flags.bzl. A new DuckDB can add a source, a folder, a group of
another kind, a definition, a source chosen by place, an extension or a flag
that those rules would compile wrongly or not at all, with no error. This
check reads DuckDB's CMake files, as far as they decide what is compiled, and
names each difference, one line each.

``targets`` is what Bazel builds DuckDB from, as
``//engine/bazel/duckdb/tests:duckdb_lists`` writes it (``sq_duckdb_lists``):
each key a list. ``unity:<folder>`` a unity group's sources (``name:<folder>``
its name), ``file:<folder>`` the sources compiled a source a unit,
``chosen:<folder>`` the sources a place chooses (every place's),
``archive:<name>`` src/'s archives of their own, ``third_party:<library>``,
``extension:<name>`` an extension's third-party sources, ``extensions``,
``python:<folder>`` duckdb-python's objects, ``define:<folder>`` the
definitions a folder of src/ adds, and ``architecture:<place>`` the flags.
Paths are DuckDB's from its root, duckdb-python's from its own.

CMake is read, not run: a small reader of its commands
(``add_subdirectory``, ``set``, ``list(APPEND)``, ``add_library``,
``add_library_unity``, ``add_executable``, ``build_extension_library``,
``nanobind_add_module``, ``add_definitions``,
``target_compile_definitions``), following each ``if`` with ``CONDITIONS``:
a branch our build takes is read, one it never takes skipped, one a place
decides (jemalloc's) gives the sources it holds as chosen by place, and one
the check does not know is a difference of its own until it is taught here.

Compile options (``add_compile_options``, ``target_compile_options``) are not
compared: DuckDB's flags are flags.bzl's ``SQ_DUCKDB_*``, held to each place's
reference by //engine/bazel/duckdb/tests' flags tests.

``differences`` gives the lines that fail the check; ``information`` those
that do not: the source order of a group, which Bazel gives by name (part 5's
ruling) where CMake lists them, and group names that are not CMake's.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

CONDITIONS: Mapping[str, bool] = {
    "CLANG_TIDY": False,
    "ENABLE_EXTENSION_LOAD": True,
    "ENABLE_BUILTIN_HTTPLIB": True,
    "OVERRIDE_NEW_DELETE": False,
    "FORCE_QUERY_LOG": False,
    "GENERATE_EXTENSION_ENTRIES": False,
    "DEBUG_STACKTRACE": False,
    "${DISABLE_THREADS}": False,
    "${ENABLE_UNITTEST_CPP_TESTS}": False,
}
"""The conditions of DuckDB's CMake our build decides one way on every
place, as duckdb-python's cmake/duckdb_loader.cmake and DuckDB's own
defaults set them: no clang-tidy run, extensions loadable and httplib built
in, new and delete not overridden, no forced query log, no generated
extension entries, no debug stack traces, threads, and no C++ unit tests (the
SQL runner alone). A condition of several, joined by ``NOT``, ``AND``,
``OR`` and parentheses, is decided from these where they decide it."""

PLACE_CONDITIONS: Mapping[str, str] = {
    "JEMALLOC_ENABLED": "jemalloc, DuckDB's allocator on Linux alone",
    "WIN32": "Windows (re2's definitions there)",
}
"""The conditions a place decides: their sources are chosen by place, as
Bazel's ``chosen:<folder>`` must say, and a third-party library's definitions
under one are Bazel's ``define:<folder> if <condition>``."""

GENERATED: Mapping[str, str] = {
    "local_extension_repository.cpp": "src/main/extension's, not built by Bazel",
    "extension_test_paths.cpp": "test/helpers', from its template",
}
"""The sources CMake generates into its build folder, named through a
variable, that the check knows; any other source named through a variable
is a difference, since the check cannot follow it."""

SOURCE_PROPERTIES: Mapping[str, int] = {
    "extension/core_functions/scalar/date/CMakeLists.txt": 1,
}
"""The files that set a source's properties (``set_source_files_properties``),
and how many times: today the one /Ob1 for core_functions' date group under
MSVC on arm64. Bazel follows none, so any other is a difference."""

FROM_THE_ROOT: Mapping[str, str] = {
    "DUCKDB_BUILD_LIBRARY": "extension/extension_build_tools.cmake",
}
"""The definitions Bazel gives src/ that DuckDB gives every compile of its
tree from another file than src/CMakeLists.txt, and that file, which must
still hold ``add_definitions(-D<name>)``."""

NOT_OURS: Mapping[tuple[str, ...], str] = {
    ("-Xarch_arm64", "-mcpu=apple-m1"): "a universal macOS build",
    (
        "-march=haswell",
        "-mtune=generic",
    ): "Windows with Clang (ours is MSVC, which takes none)",
    ("-march=x86-64-v2", "-mtune=generic"): "the EXTENSION profile (ours is CLI)",
}
"""The architecture flags scripts/architecture_flags.cmake sets for a build
that is none of ours, each with why."""

_SOURCE = re.compile(r"\.(c|cc|cpp|cxx)$")
_DEFINE = re.compile(r"-D([A-Za-z_][A-Za-z0-9_]*)")
_NAME = re.compile(r'^"?([A-Za-z_][A-Za-z0-9_]*)')
_VARIABLE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")
_OBJECTS = re.compile(r"^\$<TARGET_OBJECTS:([A-Za-z0-9_]+)>$")
_ARCHITECTURE = re.compile(r'set\(DUCKDB_ARCHITECTURE_FLAGS\s+"([^"]*)"\)')
_PROFILE = re.compile(r'set\(DUCKDB_OPTIMIZATION_PROFILE\s+"([A-Z]+)"')
_EXTENSION_LOAD = re.compile(r"^\s*duckdb_extension_load\((\w+)", re.MULTILINE)
_BUILD_EXTENSIONS = re.compile(r'_duckdb_set_default\(BUILD_EXTENSIONS\s+"([^"]*)"\)')
_BLOCKS = {
    "function": "endfunction",
    "macro": "endmacro",
    "foreach": "endforeach",
    "while": "endwhile",
}
_LIBRARY_KINDS = {"STATIC", "SHARED", "OBJECT", "INTERFACE", "MODULE"}

# The scope's entry that holds the folder's add_definitions, a name no CMake
# variable can have.
_DIRECTORY = "\0definitions"


@dataclass(frozen=True)
class _Item:
    """One value of a CMake list, and the conditions it was given under."""

    text: str
    conditions: tuple[str, ...]


@dataclass
class _Library:
    """One library or program a CMake file makes."""

    name: str
    command: str
    kind: str
    folder: str
    file: str
    items: list[_Item]
    conditions: tuple[str, ...]

    @property
    def unity(self) -> bool:
        """Whether CMake compiles it as one unity group."""
        return self.command == "add_library_unity"

    def sources(self) -> dict[str, tuple[str, ...]]:
        """Return its sources, each a path from the root read, and its conditions."""
        found: dict[str, tuple[str, ...]] = {}
        for item in self.items:
            if _SOURCE.search(item.text) and "$" not in item.text:
                path = _join(self.folder, item.text)
                found.setdefault(
                    path, tuple(dict.fromkeys(self.conditions + item.conditions))
                )
        return found

    def objects(self) -> list[str]:
        """Return the names of the libraries whose objects it takes."""
        return [m.group(1) for item in self.items if (m := _OBJECTS.match(item.text))]

    def generated(self) -> list[str]:
        """Return the sources it names through a variable, as written."""
        return [
            item.text
            for item in self.items
            if _SOURCE.search(item.text) and "$" in item.text
        ]


@dataclass
class _Define:
    """The definitions one target_compile_definitions gives a target."""

    folder: str
    file: str
    target: str
    names: list[str]
    conditions: tuple[str, ...]


@dataclass
class _Read:
    """What the reader found under one root."""

    libraries: list[_Library] = field(default_factory=list)
    defines: list[_Define] = field(default_factory=list)
    directory: dict[str, list[_Item]] = field(default_factory=dict)
    """Each folder's add_definitions, its parent's before it was added among
    them, as CMake gives every target of the folder: each name an item."""
    unfollowed: list[str] = field(default_factory=list)
    """What the check cannot follow, one line each."""
    missing: list[Path] = field(default_factory=list)
    properties: dict[str, int] = field(default_factory=dict)

    def library(self, name: str) -> "_Library | None":
        """Return the library of that name, the first made."""
        return next(
            (library for library in self.libraries if library.name == name), None
        )


def _join(folder: str, path: str) -> str:
    """Return ``path`` under ``folder``, ``..`` resolved, as a POSIX path."""
    parts: list[str] = []
    for part in PurePosixPath(folder, path).parts:
        if part == "..":
            if parts:
                parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


def _commands(text: str) -> list[tuple[str, list[str], str]]:
    """Return a CMake file's commands: name (lower case), arguments, raw text."""
    commands: list[tuple[str, list[str], str]] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "#":
            i = text.find("\n", i)
            i = n if i < 0 else i
            continue
        match = re.compile(r"[A-Za-z_][A-Za-z0-9_]*").match(text, i)
        if not match:
            i += 1
            continue
        name = match.group(0)
        j = match.end()
        while j < n and text[j] in " \t":
            j += 1
        if j >= n or text[j] != "(":
            i = match.end()
            continue
        depth, k, args, token, quoted = 1, j + 1, [], "", False
        start = k
        while k < n and depth:
            c = text[k]
            if quoted:
                if c == "\\" and k + 1 < n:
                    token += text[k : k + 2]
                    k += 2
                    continue
                if c == '"':
                    quoted = False
                token += c
            elif c == '"':
                quoted = True
                token += c
            elif c == "#":
                end = text.find("\n", k)
                k = n if end < 0 else end
                continue
            elif c == "(":
                depth += 1
                token += c
            elif c == ")":
                depth -= 1
                if depth:
                    token += c
            elif c.isspace():
                if token:
                    args.append(token)
                token = ""
            else:
                token += c
            k += 1
        if token:
            args.append(token)
        commands.append(
            (name.lower(), [_unquoted(a) for a in args], text[start : k - 1])
        )
        i = k
    return commands


def _unquoted(argument: str) -> str:
    """Return an argument without the quotes around it, when it is all quoted."""
    if len(argument) >= 2 and argument[0] == argument[-1] == '"':
        return argument[1:-1]
    return argument


def _condition(arguments: Sequence[str]) -> str:
    """Return an ``if``'s condition as one line."""
    return " ".join(arguments)


_TOKEN = re.compile(r"\(|\)|[^\s()]+")
_ONE = re.compile(r"[^\s()]+")
_BINARY = {
    "STREQUAL",
    "STRLESS",
    "STRGREATER",
    "MATCHES",
    "EQUAL",
    "LESS",
    "GREATER",
    "LESS_EQUAL",
    "GREATER_EQUAL",
    "IN_LIST",
    "VERSION_EQUAL",
    "VERSION_LESS",
    "VERSION_GREATER",
    "VERSION_LESS_EQUAL",
    "VERSION_GREATER_EQUAL",
}
_UNARY = {"DEFINED", "TARGET", "EXISTS", "COMMAND", "POLICY", "IS_DIRECTORY"}


def _both(left: "bool | None", right: "bool | None") -> "bool | None":
    """Return AND of two decided-or-not values."""
    if left is False or right is False:
        return False
    return True if left and right else None


def _either(left: "bool | None", right: "bool | None") -> "bool | None":
    """Return OR of two decided-or-not values."""
    if left is True or right is True:
        return True
    return False if left is False and right is False else None


def _evaluate(tokens: list[str], i: int) -> "tuple[bool | None, int]":
    """Read an OR of ANDs from ``tokens[i:]``; return its value and where it ends."""

    def unary(i: int) -> "tuple[bool | None, int]":
        if tokens[i] == "NOT":
            value, i = unary(i + 1)
            return (None if value is None else not value), i
        if tokens[i] == "(":
            value, i = _evaluate(tokens, i + 1)
            if tokens[i] != ")":
                raise IndexError(i)
            return value, i + 1
        if tokens[i] in _UNARY:
            return None, i + 2
        if i + 1 < len(tokens) and tokens[i + 1] in _BINARY:
            return None, i + 3
        return CONDITIONS.get(tokens[i]), i + 1

    def conjunction(i: int) -> "tuple[bool | None, int]":
        value, i = unary(i)
        while i < len(tokens) and tokens[i] == "AND":
            right, i = unary(i + 1)
            value = _both(value, right)
        return value, i

    value, i = conjunction(i)
    while i < len(tokens) and tokens[i] == "OR":
        right, i = conjunction(i + 1)
        value = _either(value, right)
    return value, i


def _taken(condition: str) -> "bool | None":
    """Return whether our build takes a condition; None when a place decides it.

    None too when the check does not know it.
    """
    if condition in CONDITIONS:
        return CONDITIONS[condition]
    tokens = _TOKEN.findall(condition)
    try:
        value, end = _evaluate(tokens, 0)
    except IndexError:
        return None
    return value if end == len(tokens) else None


def _not(condition: str) -> str:
    """Return a condition's negation: of one word, NOT and it; of more, NOT (...)."""
    if condition.startswith("NOT ") and _ONE.fullmatch(condition.removeprefix("NOT ")):
        return condition.removeprefix("NOT ")
    if _ONE.fullmatch(condition):
        return "NOT " + condition
    return f"NOT ({condition})"


def _place_of(condition: str) -> "str | None":
    """Return the place condition a condition is, or its negation is, or None."""
    base = condition.removeprefix("NOT ")
    return base if base in PLACE_CONDITIONS else None


class _Reader:
    """Reads the CMake files under one root."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.read = _Read()

    def file(self, folder: str) -> dict[str, list[_Item]]:
        """Read ``<folder>/CMakeLists.txt``; return its scope's variables."""
        scope: dict[str, list[_Item]] = {}
        self._read(folder, "CMakeLists.txt", scope, (), None)
        return scope

    def _read(
        self,
        folder: str,
        name: str,
        scope: dict[str, list[_Item]],
        conditions: tuple[str, ...],
        parent: dict[str, list[_Item]] | None,
    ) -> None:
        path = self.root / folder / name
        relative = _join(folder, name)
        if not path.is_file():
            self.read.missing.append(path)
            return
        commands = _commands(path.read_text(encoding="utf-8"))
        # Each frame: the conditions before this branch, and its own.
        frames: list[tuple[list[str], str | None]] = []
        skip_to: list[str] = []
        for command, arguments, raw in commands:
            if skip_to:
                if command == skip_to[-1]:
                    skip_to.pop()
                elif command in _BLOCKS:
                    skip_to.append(_BLOCKS[command])
                continue
            if command in _BLOCKS:
                skip_to.append(_BLOCKS[command])
                continue
            if command == "if":
                frames.append(([], _condition(arguments)))
                continue
            if command == "elseif" and frames:
                before, own = frames[-1]
                frames[-1] = ([*before, own] if own else before, _condition(arguments))
                continue
            if command == "else" and frames:
                before, own = frames[-1]
                frames[-1] = ([*before, own] if own else before, None)
                continue
            if command == "endif" and frames:
                frames.pop()
                continue
            here = list(conditions)
            skipped = False
            for before, own in frames:
                for condition in [_not(b) for b in before] + ([own] if own else []):
                    taken = _taken(condition)
                    if taken is False:
                        skipped = True
                    elif taken is None:
                        here.append(condition)
            if skipped:
                continue
            self._command(
                folder,
                relative,
                command,
                arguments,
                raw,
                scope,
                tuple(dict.fromkeys(here)),
                parent,
            )
        # add_definitions reaches every target of the folder, made before it
        # or after: the folder's whole list, once it is read.
        self.read.directory[folder] = list(scope.get(_DIRECTORY, []))

    def _items(
        self,
        arguments: Iterable[str],
        scope: Mapping[str, list[_Item]],
        conditions: tuple[str, ...],
    ) -> list[_Item]:
        items: list[_Item] = []
        for argument in arguments:
            match = _VARIABLE.match(argument)
            if match:
                items += [
                    _Item(i.text, tuple(dict.fromkeys(conditions + i.conditions)))
                    for i in scope.get(match.group(1), [])
                ]
            else:
                items.append(_Item(argument, conditions))
        return items

    def _command(
        self,
        folder: str,
        file: str,
        command: str,
        arguments: list[str],
        raw: str,
        scope: dict[str, list[_Item]],
        conditions: tuple[str, ...],
        parent: dict[str, list[_Item]] | None,
    ) -> None:
        if command == "add_subdirectory" and arguments and "$" not in arguments[0]:
            # A folder added takes its parent's definitions as they are now.
            child = dict(scope)
            self._read(
                _join(folder, arguments[0]), "CMakeLists.txt", child, conditions, scope
            )
        elif command == "set" and arguments:
            values = list(arguments[1:])
            into = scope
            if "CACHE" in values:
                values = values[: values.index("CACHE")]
            if values and values[-1] == "PARENT_SCOPE":
                values = values[:-1]
                into = parent if parent is not None else scope
            into[arguments[0]] = self._items(values, scope, conditions)
        elif command == "list" and len(arguments) >= 2 and arguments[0] == "APPEND":
            scope[arguments[1]] = scope.get(arguments[1], []) + self._items(
                arguments[2:], scope, conditions
            )
        elif (
            command
            in (
                "add_library",
                "add_library_unity",
                "add_executable",
                "build_extension_library",
                "nanobind_add_module",
            )
            and arguments
        ):
            rest = arguments[1:]
            kind = ""
            while rest and (
                rest[0] in _LIBRARY_KINDS
                or rest[0] in ("EXCLUDE_FROM_ALL", "NO_WARNINGS", "NB_STATIC")
            ):
                kind = rest[0] if rest[0] in _LIBRARY_KINDS else kind
                rest = rest[1:]
            items = self._items(rest, scope, conditions)
            library = _Library(
                arguments[0], command, kind, folder, file, items, conditions
            )
            self.read.libraries.append(library)
            for text in library.generated():
                if PurePosixPath(text).name not in GENERATED:
                    self.read.unfollowed.append(
                        f"{folder}: CMake's {library.name} names the source {text}, "
                        "which the check cannot follow"
                    )
        elif command == "add_definitions":
            names = [_Item(name, conditions) for name in _DEFINE.findall(raw)]
            scope[_DIRECTORY] = scope.get(_DIRECTORY, []) + names
        elif command == "target_compile_definitions" and len(arguments) >= 2:
            names = [
                m.group(1)
                for a in arguments[1:]
                if a not in ("PRIVATE", "PUBLIC", "INTERFACE") and (m := _NAME.match(a))
            ]
            self.read.defines.append(
                _Define(folder, file, arguments[0], names, conditions)
            )
        elif command == "target_sources" and arguments:
            sources = [a for a in arguments[1:] if _SOURCE.search(a)]
            if sources:
                self.read.unfollowed.append(
                    f"{folder}: target_sources({arguments[0]} ...) adds "
                    f"{', '.join(sources)}, which the check cannot follow"
                )
        elif command == "file" and arguments and arguments[0].startswith("GLOB"):
            variable = arguments[1] if len(arguments) > 1 else ""
            self.read.unfollowed.append(
                f"{folder}: file({arguments[0]} {variable} ...) finds files by a "
                "pattern, which the check cannot follow"
            )
        elif command == "set_source_files_properties":
            self.read.properties[file] = self.read.properties.get(file, 0) + 1


def _unknown(conditions: Iterable[str]) -> list[str]:
    """Return the conditions neither our build nor a place decides."""
    return [c for c in conditions if _taken(c) is None and _place_of(c) is None]


@dataclass
class _Folder:
    """A folder's sources as CMake compiles them: always, or chosen by place."""

    names: list[str] = field(default_factory=list)
    kinds: set[bool] = field(default_factory=set)
    order: list[str] = field(default_factory=list)
    branches: dict[str, set[tuple[str, ...]]] = field(default_factory=dict)

    def add(self, library: _Library, sources: Mapping[str, tuple[str, ...]]) -> None:
        """Add a library's sources."""
        self.names.append(library.name)
        self.kinds.add(library.unity)
        for path, conditions in sources.items():
            if path not in self.branches:
                self.order.append(path)
            places = tuple(c for c in conditions if _place_of(c))
            self.branches.setdefault(path, set()).add(places)

    def chosen(self) -> dict[str, str]:
        """Return the sources a place chooses, each with its condition."""
        chosen: dict[str, str] = {}
        for path, branches in self.branches.items():
            if () in branches:
                continue
            singles = {b[0] for b in branches if len(b) == 1}
            if any(_not(s) in singles for s in singles):
                continue
            chosen[path] = " AND ".join(
                sorted({_place_of(c) or c for b in branches for c in b})
            )
        return chosen


class _Compare:
    """The comparison of one root's CMake files with Bazel's targets."""

    def __init__(self, duckdb_root: Path, targets: Mapping[str, Sequence[str]]) -> None:
        self.root = duckdb_root
        self.targets = targets
        self.failing: list[str] = []
        self.information: list[str] = []
        self.seen: set[str] = set()
        self.order_differs: list[str] = []
        self.names_differ: list[str] = []
        self.reads: list[_Read] = []

    def read_folders(
        self, folders: Iterable[str], root: "Path | None" = None
    ) -> tuple[_Read, dict[str, dict[str, list[_Item]]]]:
        """Read each folder's CMakeLists.txt under ``root``, DuckDB's by default.

        Returns
        -------
        tuple of _Read and dict
            What was found, and each folder's variables.
        """
        reader = _Reader(root or self.root)
        scopes = {folder: reader.file(folder) for folder in folders}
        self.reads.append(reader.read)
        return reader.read, scopes

    def shown(self, path: Path) -> str:
        """Return a path as a line names it: from DuckDB's root, or duckdb-python's."""
        if path.is_relative_to(self.root):
            return path.relative_to(self.root).as_posix()
        return "duckdb-python's " + path.relative_to(self.root.parents[1]).as_posix()

    def missing(self, path: Path) -> None:
        """Name a file the check reads and cannot find."""
        self.failing.append(
            f"{self.shown(path)} is missing, and the check reads it\n"
            "Fix: read where this DuckDB moved it, and declare it in "
            "@duckdb_python//:cmake_lists (engine/bazel/third_party/"
            "duckdb_python.BUILD)"
        )

    def text(self, path: Path) -> str:
        """Return a file's text, or name it missing and return none."""
        if not path.is_file():
            self.missing(path)
            return ""
        return path.read_text(encoding="utf-8")

    def target(self, key: str) -> list[str]:
        """Return a key's list, and mark it read."""
        self.seen.add(key)
        return list(self.targets.get(key, []))

    def run(self) -> None:
        """Compare everything."""
        src, scopes = self.read_folders(["src"])
        self.src(src)
        self.defines(src)
        self.third_party(scopes["src"])
        self.extensions()
        self.runner()
        self.python()
        self.architecture()
        self.unread()
        properties: dict[str, int] = {}
        for read in self.reads:
            for path in read.missing:
                self.missing(path)
            self.failing += read.unfollowed
            for file, count in read.properties.items():
                properties[file] = properties.get(file, 0) + count
        for file in sorted(set(properties) | set(SOURCE_PROPERTIES)):
            found, known = properties.get(file, 0), SOURCE_PROPERTIES.get(file, 0)
            if found != known and not known:
                self.failing.append(
                    f"{file} sets a source's properties (set_source_files_properties), "
                    "which Bazel does not follow"
                )
            elif found != known:
                self.failing.append(
                    f"{file} sets a source's properties {found} times "
                    f"(set_source_files_properties), where the check knows {known}"
                )
        self.failing = list(dict.fromkeys(self.failing))
        if self.order_differs:
            self.information.append(
                f"{len(self.order_differs)} groups list their sources by name in "
                "Bazel (part 5's ruling), "
                f"in another order in CMake: {', '.join(self.order_differs)}"
            )
        if self.names_differ:
            self.information.append(
                f"{len(self.names_differ)} groups are named duckdb_ and their folder "
                "in Bazel, otherwise in CMake: "
                f"{', '.join(self.names_differ)}"
            )

    def conditions_of(
        self, library: _Library, sources: Mapping[str, tuple[str, ...]]
    ) -> bool:
        """Name each unknown condition a library or a source is built under.

        Returns
        -------
        bool
            Whether there was none.
        """
        unknown = dict.fromkeys(
            _unknown(library.conditions)
            + [c for cs in sources.values() for c in _unknown(cs)]
        )
        for condition in unknown:
            self.failing.append(
                f"{library.folder}: CMake's {library.name} ({library.file}) is built "
                f"under if({condition}), "
                "a condition the check does not know"
            )
        return not unknown

    def folders(self, libraries: Iterable[_Library]) -> dict[str, _Folder]:
        """Return the compiled-once libraries' sources by folder."""
        folders: dict[str, _Folder] = {}
        for library in libraries:
            sources = library.sources()
            if not self.conditions_of(library, sources):
                continue
            by_folder: dict[str, dict[str, tuple[str, ...]]] = {}
            for path, conditions in sources.items():
                by_folder.setdefault(str(PurePosixPath(path).parent), {})[path] = (
                    conditions
                )
            for folder, these in by_folder.items():
                folders.setdefault(folder, _Folder()).add(library, these)
        return folders

    def compare_folder(self, folder: str, cmake: _Folder, what: str) -> None:
        """Compare a folder's CMake sources with Bazel's group or units there."""
        unity, per_file = self.target("unity:" + folder), self.target("file:" + folder)
        chosen_bazel = self.target("chosen:" + folder)
        names = list(dict.fromkeys(cmake.names))
        name = ", ".join(names)
        if len(names) > 1:
            self.failing.append(
                f"{folder}: CMake makes {len(names)} libraries of it ({name}), Bazel "
                "one"
            )
        if True in cmake.kinds and per_file and not unity:
            self.failing.append(
                f"{folder}: CMake compiles it as one unity group ({name}, "
                "add_library_unity), Bazel file by file"
            )
        if False in cmake.kinds and unity and not per_file:
            self.failing.append(
                f"{folder}: CMake compiles it file by file ({name}, add_library), "
                "Bazel as one unity group"
            )
        chosen = cmake.chosen()
        bazel = set(unity) | set(per_file)
        for path in cmake.order:
            if path in chosen:
                if path not in chosen_bazel and path not in bazel:
                    self.failing.append(
                        f"{path} is chosen by place in CMake (if {chosen[path]}), in "
                        "no target"
                    )
                elif path not in chosen_bazel:
                    self.failing.append(
                        f"{path} is chosen by place in CMake (if {chosen[path]}), and "
                        "Bazel compiles it on every place"
                    )
            elif path in chosen_bazel:
                self.failing.append(
                    f"{path} is chosen by place in Bazel, and CMake compiles it on "
                    "every place"
                )
            elif path not in bazel:
                self.failing.append(
                    f"{path} in CMake's {what} {folder} ({name}), in no target"
                )
        for path in dict.fromkeys([*unity, *per_file, *chosen_bazel]):
            if path not in cmake.branches:
                self.failing.append(
                    f"{path} in Bazel's {what} {folder}, in no CMake list"
                )
        if unity and True in cmake.kinds:
            listed = [p for p in cmake.order if p in unity]
            if listed != [p for p in unity if p in listed]:
                self.order_differs.append(folder)
            bazel_name = self.target("name:" + folder)
            if bazel_name and bazel_name[0] not in names:
                self.names_differ.append(f"{folder} ({bazel_name[0]}, CMake's {name})")

    def src(self, read: _Read) -> None:
        """Compare src/'s groups, one-source units and archives."""
        archives = [
            lib for lib in read.libraries if lib.kind == "STATIC" and lib.sources()
        ]
        groups = [lib for lib in read.libraries if lib.kind == "OBJECT"]
        for library in read.libraries:
            if library.generated() and not library.sources():
                self.information.append(
                    f"{library.folder}: CMake's {library.name} compiles only a "
                    "generated source, which Bazel does not build"
                )
        folders = self.folders(groups)
        for folder in sorted(folders):
            self.compare_folder(folder, folders[folder], "group")
        for library in archives:
            short = library.name.removeprefix("duckdb_")
            sources = library.sources()
            if not self.conditions_of(library, sources):
                continue
            self.compare_sets(
                list(sources),
                self.target("archive:" + short),
                f"CMake's archive {library.name}",
                f"Bazel's archive {short}",
            )
        self.extra("unity:src/", "group")
        self.extra("file:src/", "group")
        self.extra("archive:", "archive")

    def extra(self, prefix: str, what: str) -> None:
        """Name each source of a Bazel key under ``prefix`` that nothing compared."""
        for key in sorted(self.targets):
            if key.startswith(prefix) and key not in self.seen:
                self.seen.add(key)
                for path in self.targets[key]:
                    self.failing.append(
                        f"{path} in Bazel's {what} {key.split(':', 1)[1]}, in no "
                        "CMake list"
                    )

    def every_place(self, sources: Mapping[str, tuple[str, ...]]) -> list[str]:
        """Return the sources CMake builds on every place; name each a place chooses.

        For a list Bazel builds on every place alike (a third-party library
        of src/, an extension's sources outside its folder, duckdb-python's
        objects): a source under a place condition there is a difference of
        its own, never compared as if every place built it.
        """
        kept = []
        for path, conditions in sources.items():
            places = [c for c in conditions if _place_of(c)]
            if places:
                self.failing.append(
                    f"{path} is chosen by place in CMake "
                    f"(if {' AND '.join(places)}); Bazel's lists here are every "
                    "place's"
                )
            elif not _unknown(conditions):
                kept.append(path)
        return kept

    def compare_sets(
        self,
        cmake: Sequence[str],
        bazel: Sequence[str],
        cmake_what: str,
        bazel_what: str,
    ) -> None:
        """Name each source of one list and not the other."""
        for path in cmake:
            if path not in bazel:
                self.failing.append(f"{path} in {cmake_what}, in no target")
        for path in bazel:
            if path not in cmake:
                self.failing.append(f"{path} in {bazel_what}, in no CMake list")

    @staticmethod
    def defined(read: _Read, library: _Library) -> list[_Item]:
        """Return the definitions CMake gives a library: its folder's, and its own."""
        own = [
            _Item(name, define.conditions)
            for define in read.defines
            if define.target == library.name
            for name in define.names
        ]
        return read.directory.get(library.folder, []) + own

    def defines(self, read: _Read) -> None:
        """Compare the definitions of each library of src/ with Bazel's.

        Bazel gives each group and unit ``define:src`` and its folder's
        ``define:<folder>``, and src/'s own archives ``define:src`` alone.
        """
        root = [
            name
            for name, file in FROM_THE_ROOT.items()
            if f"add_definitions(-D{name})" in self.text(self.root / file)
        ]
        base = self.target("define:src")
        for library in read.libraries:
            if library.kind not in ("OBJECT", "STATIC") or not library.sources():
                continue
            cmake = list(root)
            for item in self.defined(read, library):
                odd = _unknown(item.conditions) + [
                    c for c in item.conditions if _place_of(c)
                ]
                for condition in odd:
                    self.failing.append(
                        f"{library.folder}: CMake defines {item.text} ({library.file}) "
                        f"under if({condition}), which Bazel's definitions of src/ "
                        "do not follow"
                    )
                if not odd:
                    cmake.append(item.text)
            own = (
                self.target("define:" + library.folder)
                if library.kind == "OBJECT"
                else []
            )
            bazel = base + own
            for name in dict.fromkeys(cmake):
                if name not in bazel:
                    self.failing.append(
                        f"{library.folder}: CMake defines {name}, Bazel does not"
                    )
            for name in bazel:
                if name not in cmake:
                    self.failing.append(
                        f"{library.folder}: Bazel defines {name}, CMake does not"
                    )

    def library_defines(self, read: _Read, library: _Library) -> None:
        """Compare a third-party library's own definitions with Bazel's.

        Bazel's are ``define:<folder>`` on every place and ``define:<folder> if
        <condition>`` where a place condition holds.
        """
        cmake: dict[str, list[str]] = {}
        for item in self.defined(read, library):
            unknown = _unknown(item.conditions)
            for condition in unknown:
                self.failing.append(
                    f"{library.folder}: CMake defines {item.text} for {library.name} "
                    f"under if({condition}), a condition the check does not know"
                )
            if not unknown:
                places = " AND ".join(item.conditions)
                key = f"define:{library.folder}" + (f" if {places}" if places else "")
                cmake.setdefault(key, []).append(item.text)
        keys = [
            k
            for k in self.targets
            if k == f"define:{library.folder}"
            or k.startswith(f"define:{library.folder} if ")
        ]
        for key in sorted(set(cmake) | set(keys)):
            bazel = self.target(key)
            under = key.partition(" if ")[2]
            where = f" under if({under})" if under else ""
            for name in dict.fromkeys(cmake.get(key, [])):
                if name not in bazel:
                    self.failing.append(
                        f"{library.folder}: CMake defines {name} for "
                        f"{library.name}{where}, Bazel does not"
                    )
            for name in bazel:
                if name not in cmake.get(key, []):
                    self.failing.append(
                        f"{library.folder}: Bazel defines {name} for "
                        f"{library.name}{where}, CMake does not"
                    )

    def third_party(self, src_scope: Mapping[str, list[_Item]]) -> None:
        """Compare the third-party libraries src/ links, and their sources."""
        folders = sorted(
            p.parent.name for p in (self.root / "third_party").glob("*/CMakeLists.txt")
        )
        read, _ = self.read_folders([f"third_party/{f}" for f in folders])
        linked = src_scope.get("DUCKDB_LINK_LIBS", [])
        names = []
        for item in linked:
            unknown = _unknown(item.conditions)
            for condition in unknown:
                self.failing.append(
                    f"src: CMake links {item.text} under if({condition}), a condition "
                    "the check does not know"
                )
            if not unknown:
                names.append(item.text)
        for name in names:
            short = name.removeprefix("duckdb_")
            bazel = self.target("third_party:" + short)
            library = read.library(name)
            if library is None:
                self.failing.append(
                    f"src: CMake links {name}, which no third_party/*/CMakeLists.txt "
                    "makes"
                )
                continue
            sources = library.sources()
            if not self.conditions_of(library, sources):
                continue
            if not bazel:
                self.failing.append(
                    f"third_party: CMake's src/ links {name}, Bazel builds no {short}"
                )
                continue
            self.compare_sets(
                self.every_place(sources),
                bazel,
                f"CMake's library {name}",
                f"Bazel's library {short}",
            )
            self.library_defines(read, library)
        for key in sorted(self.targets):
            if key.startswith("third_party:") and key not in self.seen:
                self.seen.add(key)
                self.failing.append(
                    f"third_party: Bazel builds {key.split(':', 1)[1]}, which CMake's "
                    "src/ does not link"
                )

    def extensions(self) -> None:
        """Compare the extensions, and each one's groups and sources."""
        config = self.text(self.root / "extension" / "extension_config.cmake")
        loader_path = self.root.parents[1] / "cmake" / "duckdb_loader.cmake"
        loader = _BUILD_EXTENSIONS.search(self.text(loader_path))
        cmake = dict.fromkeys(_EXTENSION_LOAD.findall(config))
        python = loader.group(1).split(";") if loader else []
        bazel = self.target("extensions")
        for name in cmake:
            if name not in bazel:
                self.failing.append(
                    f"extension {name}: CMake builds it "
                    "(extension/extension_config.cmake), Bazel does not"
                )
        for name in python:
            if name not in bazel:
                self.failing.append(
                    f"extension {name}: duckdb-python builds it "
                    "(cmake/duckdb_loader.cmake), Bazel does not"
                )
        for name in bazel:
            if name not in cmake:
                self.failing.append(
                    f"extension {name}: Bazel builds it, "
                    "extension/extension_config.cmake loads it not"
                )
            if name not in python:
                self.failing.append(
                    f"extension {name}: Bazel builds it, cmake/duckdb_loader.cmake's "
                    "BUILD_EXTENSIONS lists it not"
                )
        for name in [n for n in bazel if n in cmake]:
            self.extension(name)
        self.extra("unity:extension/", "group")
        self.extra("file:extension/", "units")
        self.extra("extension:", "extension")

    def extension(self, name: str) -> None:
        """Compare one extension: its groups, its units and its third-party sources."""
        top = f"extension/{name}"
        read, _ = self.read_folders([top])
        archive = next(
            (
                lib
                for lib in read.libraries
                if lib.command == "build_extension_library" and lib.name == name
            ),
            None,
        )
        if archive is None:
            self.failing.append(
                f"extension {name}: {top}/CMakeLists.txt makes no "
                f"build_extension_library({name} ...)"
            )
            return
        sources = archive.sources()
        if not self.conditions_of(archive, sources):
            return
        taken = set(archive.objects())
        groups = [lib for lib in read.libraries if lib.name in taken]
        folders = self.folders(groups)
        own: dict[str, _Folder] = {}
        outside: dict[str, tuple[str, ...]] = {}
        for path, conditions in sources.items():
            if path.startswith(top + "/"):
                folder = str(PurePosixPath(path).parent)
                own.setdefault(folder, _Folder()).add(
                    _Library(name, "add_library", "OBJECT", top, archive.file, [], ()),
                    {path: conditions},
                )
            else:
                outside[path] = conditions
        for folder in sorted(set(folders) | set(own)):
            if folder in folders and folder in own:
                self.failing.append(
                    f"{folder}: CMake's {name} takes both a unity group and its "
                    "sources a unit each"
                )
            self.compare_folder(
                folder, folders.get(folder) or own[folder], f"extension {name}'s"
            )
        for library in read.libraries:
            if library.unity and library.name not in taken:
                self.information.append(
                    f"{library.folder}: CMake's unity group {library.name}, which no "
                    "archive takes; "
                    f"{name}'s archive compiles its sources itself"
                )
        self.compare_sets(
            self.every_place(outside),
            self.target("extension:" + name),
            f"CMake's extension {name}",
            f"Bazel's extension {name}",
        )

    def runner(self) -> None:
        """Compare the SQL runner: unittest's sources, its objects, test_helpers."""
        read, _ = self.read_folders(["test"])
        unittest = read.library("unittest")
        helpers = read.library("test_helpers")
        if unittest is None or helpers is None:
            self.failing.append(
                "test: CMake makes no unittest or no test_helpers (test/CMakeLists.txt)"
            )
            return
        taken = [lib for lib in read.libraries if lib.name in unittest.objects()]
        unknown_taken = [
            i
            for i in unittest.items
            if _OBJECTS.match(i.text) and _unknown(i.conditions)
        ]
        for item in unknown_taken:
            for condition in _unknown(item.conditions):
                self.failing.append(
                    f"test: CMake's unittest takes {item.text} under if({condition}), "
                    "a condition the check does not know"
                )
        folders = self.folders(
            [
                unittest,
                helpers,
                *[
                    lib
                    for lib in taken
                    if lib.name not in {i.text for i in unknown_taken}
                ],
            ]
        )
        for folder in sorted(folders):
            self.compare_folder(folder, folders[folder], "runner's")
        self.extra("unity:test", "runner's")
        self.extra("file:test", "runner's")

    def python(self) -> None:
        """Compare duckdb-python's objects, each compiled a source a unit."""
        read, _ = self.read_folders(["src"], self.root.parents[1])
        objects: dict[str, list[str]] = {}
        for library in read.libraries:
            sources = library.sources()
            if not self.conditions_of(library, sources):
                continue
            if library.unity:
                self.failing.append(
                    f"{library.folder}: duckdb-python's {library.name} is a unity "
                    "group, Bazel compiles it file by file"
                )
            for path in self.every_place(sources):
                objects.setdefault(str(PurePosixPath(path).parent), []).append(path)
        for folder in sorted(objects):
            self.compare_sets(
                objects[folder],
                self.target("python:" + folder),
                f"duckdb-python's objects of {folder}",
                f"Bazel's objects of {folder}",
            )
        self.extra("python:", "objects of")

    def architecture(self) -> None:
        """Compare DuckDB's architecture flags with flags.bzl's at each place."""
        text = self.text(self.root / "scripts" / "architecture_flags.cmake")
        sets = [
            tuple(f for f in m.split(";") if f) for m in _ARCHITECTURE.findall(text)
        ]
        sets = [s for s in sets if s]
        root = self.text(self.root / "CMakeLists.txt")
        profile = _PROFILE.search(root)
        if not profile or profile.group(1) != "CLI":
            found = profile.group(1) if profile else "none"
            self.failing.append(
                "CMakeLists.txt: DuckDB's default DUCKDB_OPTIMIZATION_PROFILE is "
                f"{found}, flags.bzl's is CLI's"
            )
        places = {
            k.split(":", 1)[1]: tuple(self.target(k))
            for k in sorted(self.targets)
            if k.startswith("architecture:")
        }
        for place, flags in places.items():
            if flags not in sets:
                self.failing.append(
                    f"flags.bzl gives {place} {' '.join(flags)}, which "
                    "scripts/architecture_flags.cmake never sets"
                )
        for flags in dict.fromkeys(sets):
            if flags not in places.values() and flags not in NOT_OURS:
                self.failing.append(
                    f"scripts/architecture_flags.cmake sets {' '.join(flags)}, which "
                    "flags.bzl gives no place"
                )

    def unread(self) -> None:
        """Name each key of the targets the comparison did not read."""
        for key in sorted(self.targets):
            if key not in self.seen and not key.startswith("name:"):
                self.failing.append(f"{key}: a list of Bazel's the check does not read")


def _compare(duckdb_root: Path, targets: Mapping[str, Sequence[str]]) -> _Compare:
    compare = _Compare(duckdb_root, targets)
    compare.run()
    return compare


def differences(duckdb_root: Path, targets: Mapping[str, Sequence[str]]) -> list[str]:
    """Return each difference of DuckDB's CMake files and Bazel's targets.

    One line a difference, between the CMake files under ``duckdb_root`` and
    ``targets``.

    ``duckdb_root`` is DuckDB's folder inside duckdb-python's
    (``external/duckdb``), whose CMake files are read too. A line names a
    source in a CMake list and in no target, or the reverse; a folder CMake
    compiles as one unity group and Bazel file by file, or the reverse; a
    source a place chooses in one and not the other; a definition a folder of
    src/ adds in one and not the other; a third-party library or extension
    built by one alone; an architecture flag one sets and the other lacks; or
    a condition the check does not know.
    """
    return _compare(duckdb_root, targets).failing


def information(duckdb_root: Path, targets: Mapping[str, Sequence[str]]) -> list[str]:
    """Return what differs and fails nothing.

    The groups' source order, their names, and the groups no archive takes.
    """
    return _compare(duckdb_root, targets).information


def write_information(folder: Path, lines: Sequence[str]) -> Path:
    """Write the information lines to ``<folder>/duckdb_lists.txt``, one a line.

    The test writes them into Bazel's undeclared outputs, beside its log,
    where they are read when the check passes too.

    Returns
    -------
    Path
        The file written.
    """
    path = folder / "duckdb_lists.txt"
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    return path
