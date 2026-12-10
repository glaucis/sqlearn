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

The places a step may read and the tools it must use (`allowed`,
`forbidden`, `compiler_failures`, `tool_failures`) are shared by the two
steps that run outside the sandbox: DuckDB's (step_paths_test.py) and
OpenBLAS's (engine/bazel/blas/openblas_records_test.py). The system's tools
its records may name are one list a step (`DUCKDB_SYSTEM_TOOLS`,
`OPENBLAS_SYSTEM_TOOLS`), each given to `path_failures`, so one step's
tool is never taken in the other's records.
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

DUCKDB_SYSTEM_TOOLS = {
    "/usr/bin/git": "the step asks its two submodules' commits (sq_check_submodule)",
    "/usr/bin/uname": "DuckDB's CMake asks the machine's name",
    "/usr/bin/nm": "CMake's binutils, found and never run by the step's targets",
    "/usr/bin/objdump": "CMake's binutils, found and never run",
    "/usr/bin/strip": "CMake's binutils, found and never run (nothing installs)",
    "/usr/bin/install_name_tool": "CMake's binutils, found and never run",
    "/usr/bin/gcov": "CMake's coverage tool, found and never run",
    "/usr/include": "CMAKE_INSTALL_OLDINCLUDEDIR, a name: nothing installs",
}
"""The system's paths DuckDB's step's records may name, each with why, each
as a whole argument or value alone (`/usr/bin/git`, never
`-I/usr/bin/git`); any other under /usr or /bin fails, as any other place
does."""

OPENBLAS_SYSTEM_TOOLS = {
    **DUCKDB_SYSTEM_TOOLS,
    "/usr/bin/nproc": "CMake's ProcessorCount, which OpenBLAS's configure runs "
    "for its default NUM_THREADS; the step gives NUM_THREADS=256",
    "/usr/sbin/sysctl": "CMake's ProcessorCount, found and never run on Linux",
}
"""The system's paths OpenBLAS's step's records may name: DuckDB's, which
the same CMake finds, and ProcessorCount's two, which OpenBLAS's configure
alone reads."""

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
    no flag, as a tool of a step's system tools must.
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
    word: str,
    folder: str,
    places: tuple[str, ...],
    whole: bool,
    system_tools: dict[str, str],
) -> str | None:
    """Return the path a word names when it is outside `places`, else None.

    `whole` says the word stands alone, a whole part of an argument or a
    value glued to no flag, as a tool of `system_tools` must to be taken.
    """
    if word in TEXT_ONLY or (whole and word in system_tools):
        return None
    if word.startswith("~"):
        return word
    path = os.path.normpath(
        word if word.startswith("/") else os.path.join(folder, word)
    )
    if whole and path in system_tools:
        return None
    if not (path + "/").startswith(places):
        return path
    through = EXECUTION_ROOT.match(path)
    if through and not ((through["rest"] or "/") + "/").startswith(
        THROUGH_EXECUTION_ROOT
    ):
        return path
    return None


def compile_arguments(entry: dict[str, Any], windows: bool) -> list[str]:
    """Return a compile's arguments, the compiler first.

    The place decides how a command is split, never its text: on Windows
    (`windows`) a command keeps its backslashes (shlex's POSIX rules would
    read each as an escape), split without them, each word's quotes taken
    off; elsewhere by POSIX's rules, a backslash an escape.
    step_arguments_test.py holds this to made-up commands.
    """
    if "arguments" in entry:
        return list(entry["arguments"])
    if windows:
        return [
            word[1:-1] if len(word) > 1 and word[0] == word[-1] == '"' else word
            for word in shlex.split(entry["command"], posix=False)
        ]
    return shlex.split(entry["command"])


def _entry_words(entry: dict[str, Any]) -> Iterator[tuple[str, bool]]:
    """Yield every word of a compile entry that could be a path, and whether whole."""
    arguments = entry.get("arguments") or shlex.split(entry["command"])
    for argument in arguments:
        yield from argument_paths(argument)
    for key in ("file", "directory", "output"):
        if key in entry:
            yield from _parts(entry[key])


def path_failures(
    texts: dict[str, str],
    places: tuple[str, ...],
    named: dict[str, str],
    system_tools: dict[str, str],
) -> list[str]:
    """Return each path the records name outside `places`.

    `texts` holds a record's text by its name (compile_commands.json,
    CMakeCache.txt); `places` the folders the step may read, each ending with
    `/`; `named` places to call by what they are (a .venv, Homebrew);
    `system_tools` the system's paths this step's records may name
    (`DUCKDB_SYSTEM_TOOLS`, `OPENBLAS_SYSTEM_TOOLS`).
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
                if (
                    path := _outside(
                        word, entry["directory"], places, whole, system_tools
                    )
                )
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
                    if (path := _outside(word, folder, places, whole, system_tools))
                )
    for where, path in found:
        what = next((what for what, place in named.items() if place in path), None)
        why = f"names {what}" if what else "names a place the step may not read"
        failures.append(f"{where} {why}: {path}")
    return failures


TOOLCHAIN_TOOLS = ("CMAKE_AR", "CMAKE_RANLIB", "CMAKE_LINKER")
"""The cache entries that must be the toolchain's Xcode's own tools on macOS,
not xcrun's shims, which follow xcode-select's Xcode."""

LINUX_TOOLS = {
    "CMAKE_AR": "llvm-ar",
    "CMAKE_RANLIB": "llvm-ranlib",
    "CMAKE_LINKER": "ld.lld",
}
"""The same entries on Linux, each the locked LLVM's tool as @sq_build_tools
links it under Bazel's output base, never the system's."""


def home() -> Path:
    """Return the user's home folder, from the system, not HOME (a test's own).

    pwd is POSIX's alone: imported here, so the step's flags test, which
    reads CMake's cache through this module, imports it on Windows too.
    """
    import pwd

    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def output_base(record: Path) -> str:
    """Return Bazel's output base, from where a record of the step really is."""
    real = os.path.realpath(record)
    base, found, _ = real.partition("/execroot/")
    if not found:
        raise ValueError(f"{real} is not under an execution root")
    return base


def developer(values: dict[str, str]) -> str:
    """Return the toolchain's developer folder, the SDK's path before Platforms/."""
    sdk = values.get("CMAKE_OSX_SYSROOT", "")
    folder, found, _ = sdk.partition("/Platforms/")
    if not found:
        raise ValueError(f"CMAKE_OSX_SYSROOT is {sdk or 'not set'}, no Xcode's SDK")
    return folder


def forbidden(checkout: Path) -> dict[str, str]:
    """Return places the step must not read, each by what it is."""
    user = home()
    return {
        "a .venv": "/.venv",
        "Homebrew": "/opt/homebrew",
        "/usr/local": "/usr/local",
        "the checkout's build/": f"{checkout}/build/",
        "the checkout's engine/build/": f"{checkout}/engine/build/",
        "uv's cache": f"{user}/.cache/uv",
        "uv's cache (macOS)": f"{user}/Library/Caches/uv",
        "uv's own Pythons": f"{user}/.local/share/uv",
    }


def allowed(base: str, checkout: Path, xcode: str | None) -> tuple[str, ...]:
    """Return the folders the step may read, each ending with /.

    Of Bazel's output base, its repositories and its execution root alone,
    never the whole base; of the root, the reader takes only the folders the
    step declares (step_records.THROUGH_EXECUTION_ROOT). The repo contents
    cache, where the external repositories really are, in the cache root
    beside the output root (tools/bazel_cache_rc.sh: <root>/bazel holds the
    output base, <root>/bazel-repo the repository cache). The toolchain's
    Xcode on macOS; on Linux none, the system root being the lock's, under
    tools/.pixi.
    """
    cache_root = Path(base).parent.parent
    places = (
        f"{base}/external/",
        f"{base}/execroot/",
        f"{cache_root}/bazel-repo/contents/",
        f"{checkout}/tools/.pixi/",
    )
    return (*places, f"{xcode}/") if xcode else places


def tool_failures(values: dict[str, str], base: str, xcode: str | None) -> list[str]:
    """Return each archiver or linker of the cache that is not the toolchain's."""
    failures = []
    if xcode:
        for name in TOOLCHAIN_TOOLS:
            value = values.get(name, "")
            if not value.startswith(xcode + "/"):
                failures.append(
                    f"{name} is {value or 'not set'}, "
                    f"not a tool of the toolchain's Xcode {xcode}"
                )
        return failures
    for name, tool in LINUX_TOOLS.items():
        value = values.get(name, "")
        if not (value.startswith(base + "/") and value.endswith("/bin/" + tool)):
            failures.append(
                f"{name} is {value or 'not set'}, not the locked {tool} "
                f"under Bazel's output base {base}"
            )
    return failures


def compiler_failures(
    values: dict[str, str], base: str, compiler: str, languages: tuple[str, ...]
) -> list[str]:
    """Return each compiler of the cache that is not the toolchain's.

    `compiler` is the toolchain's C compiler as Bazel names it ($(CC)), the
    C++ one beside it with `++`; each must be under Bazel's output base.
    """
    tools = {"C": compiler, "CXX": f"{compiler}++"}
    failures = []
    for language in languages:
        name, tool = f"CMAKE_{language}_COMPILER", tools[language]
        value = values.get(name, "")
        if not (value.startswith(base + "/") and value.endswith("/" + tool)):
            failures.append(
                f"{name} is {value or 'not set'}, not the toolchain's {tool}"
            )
    return failures
