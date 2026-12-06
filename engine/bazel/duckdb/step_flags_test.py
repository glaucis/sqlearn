"""Hold DuckDB's step to the flags the wheel's CMake build gives each part.

The step's flags test (//engine/bazel/duckdb:step_flags_test), on the step's
own records: DuckDB, duckdb-python and nanobind get CMake's Release defaults
and their own flags, none of ours (docs/specs/bazel.md §6.5), and every
compile goes through the locked ccache with engine/cmake/ccache.cmake's
compiler check, so an object of one compiler never serves another.

    step_flags_test.py <compile_commands.json> <CMakeCache.txt> <place> [<flavour>]

`place` is the platforms package's name of the place built on
(`macos_arm64`, `linux_x86_64`, `linux_aarch64`, `windows_x86_64`,
`windows_aarch64`): DuckDB's architecture profile, the deployment target on
macOS and the compiler check are its own. On Windows (part 8b's task 8,
#89) the compiler is MSVC's cl, whose flags are written in CMake's
spellings with `/` or `-` alike (cl reads both), so each is held in one
spelling (`msvc_spelling`): CMake's Release levels and the static C runtime
on every compile, duckdb-python's and nanobind's definitions and `/bigobj`
on theirs, C++17 on every C++ compile, no debug information (the 2 GB lesson
of docs/questions/windows-what-works-and-what-fails.md, §4.7), no other
runtime and no flag of ours (engine/bazel/flags.bzl's MSVC lines: the
warnings, the hardening, the sanitizer, C++23, Control Flow Guard, and the
bindings' deprecation define); ccache checks cl by its content
(engine/cmake/ccache.cmake), and it is `just runner tools`' ccache through
@sq_build_tools' link, not the lock's.
`flavour` is the step's, `release` by default, or `sanitize`: the sanitized
DuckDB (//engine/bazel/duckdb:step_sanitized, macOS alone), whose every
compile carries dev's sanitizers beside Release's levels, as CMake's
sqllogic-sanitize preset gives every object (engine/sqllogic/CMakeLists.txt,
lines 41-58), compiled by the locked LLVM, whose check is its packages'.
"""

import json
import os
import shlex
import sys
from pathlib import Path

from engine.bazel.duckdb.step_records import cache

RELEASE = ("-O3", "-DNDEBUG")
"""Release's level, on every compile of DuckDB's on macOS and Linux."""

WINDOWS = ("windows_x86_64", "windows_aarch64")
"""The places where MSVC compiles the step."""

MSVC_RELEASE = ("/O2", "/Ob2", "/DNDEBUG", "/MT")
"""CMake's Release levels under MSVC, and the static C runtime (CMake's
MultiThreaded, as DuckDB, duckdb-python and the step's project set it), on
every compile of the step's on Windows: flags.bzl's _MSVC_RELEASE_BUILD_TYPE
and _MSVC_RUNTIME, read from today's Windows lines (runs 47638261902,
47638264887)."""

MSVC_CXX_NEEDS = ("/std:c++17",)
"""duckdb-python's standard, as CMake writes it for MSVC."""

MSVC_DUCKDB_PYTHON_OWN = (
    "/bigobj",
    "/DDUCKDB_STATIC_BUILD",
    "/DNB_DOMAIN=duckdb",
    "/DPy_LIMITED_API=0x030C0000",
)
"""duckdb-python's own under MSVC: /bigobj (its CMakeLists.txt) and its
interface's definitions."""

MSVC_NANOBIND_OWN = (
    "/bigobj",
    "/DNB_BUILD",
    "/DNB_COMPACT_ASSERTIONS",
    "/D_CRT_SECURE_NO_WARNINGS",
    "/DPy_LIMITED_API=0x030C0000",
)
"""nanobind's own under MSVC (nanobind_build_library, nanobind-config.cmake):
/bigobj, and its definitions, _CRT_SECURE_NO_WARNINGS among them."""

MSVC_NEVER_EXACT = (
    "/W4",
    "/WX",
    "/permissive-",
    "/Zc:__cplusplus",
    "/std:c++23",
    "/std:c++latest",
    "/guard:cf",
    "/fp:precise",
    "/D_MSVC_STL_HARDENING=1",
    "/D_SILENCE_CXX20_OLD_SHARED_PTR_ATOMIC_SUPPORT_DEPRECATION_WARNING",
    "/DWIN32_LEAN_AND_MEAN",
)
"""Flags of ours under MSVC (engine/bazel/flags.bzl's _MSVC_* lines, the
bindings' deprecation define of engine/CMakeLists.txt) that no compile of
the step may carry. NOMINMAX is not among them: DuckDB's re2 defines it
itself on Windows (run 47662437067)."""

RESOURCE_SUFFIXES = (".rc",)
"""A resource script, which CMake compiles with the Windows SDK's rc.exe on
Windows (DuckDB's version.rc): no compiler's, so no part's flags hold."""

MSVC_NEVER_PREFIX = (
    "/Z7",
    "/Zi",
    "/ZI",
    "/MD",
    "/MTd",
    "/fsanitize",
    "/arch:",
    "/w44",
)
"""Debug information (none in Release, the Windows log's §4.7), the DLL or
debug runtime, a sanitizer, an architecture profile (DuckDB gives MSVC
none), and our warnings raised to level 4 (`/w44<number>`, flags.bzl's
_MSVC_WARNINGS)."""

PLACE_NEEDS = {
    "macos_arm64": ("-mmacosx-version-min=27.0", "-mcpu=apple-m1"),
    "linux_x86_64": ("-march=x86-64-v3", "-mtune=generic"),
    "linux_aarch64": ("-march=armv8-a", "-mtune=generic"),
}
"""What every compile of DuckDB's carries on each place besides: the
deployment target on macOS (ADR 0062), and DuckDB's own architecture profile
(its scripts/architecture_flags.cmake), as the wheel's build gives each
(build/cpython-312/compile_commands.json, 2026-12-04 on macOS; the `today`
job's of runs 47429466735 and 47429472295 on Linux)."""

PLACE_NEVER = {
    "macos_arm64": ("-march=", "-mtune="),
    "linux_x86_64": ("-mcpu=", "-mmacosx-version-min="),
    "linux_aarch64": ("-mcpu=", "-mmacosx-version-min="),
}
"""Another place's flags, which no compile of the step may carry there."""

DUCKDB_CXX_NEEDS = ("-std=c++17",)
"""What every C++ compile of DuckDB's carries besides: duckdb-python's standard."""

DUCKDB_PYTHON_OWN = (
    "-fPIC",
    "-DDUCKDB_STATIC_BUILD",
    "-DNB_DOMAIN=duckdb",
    "-DPy_LIMITED_API=0x030C0000",
)
"""What every compile of duckdb-python's carries besides DuckDB's flags, as
the wheel's build gives each of its 41: its interface's definitions
(_duckdb_dependencies)."""

NANOBIND_OWN = (
    "-fPIC",
    "-fvisibility=hidden",
    "-fno-strict-aliasing",
    "-fno-stack-protector",
    "-DNB_BUILD",
    "-DNB_COMPACT_ASSERTIONS",
    "-DPy_LIMITED_API=0x030C0000",
)
"""What every compile of nanobind's carries besides DuckDB's flags, as the
wheel's build gives each of its 11: nanobind's own
(nanobind_build_library)."""

SANITIZERS = ("-fsanitize=address,undefined", "-fno-sanitize-recover=all")
"""What every compile of the sanitized step carries besides: dev's sanitizers
(engine/bazel/flags.bzl's _DEV_SANITIZERS), a finding failing the program."""

LOCKED_LLVM = "/tools/.pixi/envs/default/bin/clang"
"""The locked LLVM's clang (ADR 0084), as the sanitized step's compiler runs
it: that compiler is the locked LLVM toolchain's wrapper
(@sq_locked_llvm//:bin/clang, engine/bazel/toolchain/repos.bzl), which
`exec`s the locked clang (or clang++) by its absolute path."""

SANITIZE_CHECK = "CCACHE_COMPILERCHECK=string:"
"""The sanitized step's compiler check: the lock's packages, as on Linux. The
wrapper's folder holds a link to the environment's conda-meta
(engine/bazel/toolchain/repos.bzl), so engine/cmake/ccache.cmake checks the
compiler by the digest of its packages (sq_compiler_packages), which a
package built again moves where its --version need not."""

FLAVOURS = ("release", "sanitize")
"""The step's flavours: the release's DuckDB, and the sanitized one."""

NEVER_EXACT = ("-Wconversion", "-std=c++23", "-ffast-math", "-fstack-protector-strong")
"""Flags of ours (or never anyone's) that no compile of the step may carry."""

NEVER_PREFIX = ("-fsanitize", "-Werror", "-D_FORTIFY_SOURCE")
"""The same, for flags that take a value."""

CXX_SUFFIXES = (".cpp", ".cc", ".cxx")
"""A C++ source; the rest the step compiles is C (the describe files)."""

DUCKDB_OUTPUT = "duckdb-python/duckdb/"
"""Where the step's build writes DuckDB's objects: a unity source, written
into the build folder, is DuckDB's by its object's place."""

LOCKED_CCACHE = "tools/.pixi/envs/default/bin/ccache"
"""The locked ccache, as its real path ends (ADR 0084)."""

WINDOWS_CCACHE = "sq_build_tools/ccache/bin/ccache.exe"
"""Windows' ccache, `just runner tools`' pinned one, as @sq_build_tools
links it (engine/bazel/toolchain/repos.bzl): the path CMake is given ends so."""

COMPILER_CHECK = {
    "macos_arm64": "CCACHE_COMPILERCHECK=%compiler% --version",
    "linux_x86_64": "CCACHE_COMPILERCHECK=string:",
    "linux_aarch64": "CCACHE_COMPILERCHECK=string:",
    "windows_x86_64": "CCACHE_COMPILERCHECK=content",
    "windows_aarch64": "CCACHE_COMPILERCHECK=content",
}
"""engine/cmake/ccache.cmake's check, the start of the launcher's word: for
Xcode's clang its --version, which names the real compiler's build, so
another Xcode's objects never serve this one; for the locked Clang on Linux
the digest of the lock's packages (sq_compiler_packages), which a package
built again moves where its --version need not."""

PARTS = {
    "DuckDB's unity sources": lambda f, o: (
        o.startswith(DUCKDB_OUTPUT + "src/") and "/ub_" in f
    ),
    "core_functions": lambda f, o: o.startswith(
        DUCKDB_OUTPUT + "extension/core_functions/"
    ),
    "json": lambda f, o: o.startswith(DUCKDB_OUTPUT + "extension/json/"),
    "parquet": lambda f, o: o.startswith(DUCKDB_OUTPUT + "extension/parquet/"),
    "icu": lambda f, o: o.startswith(DUCKDB_OUTPUT + "extension/icu/"),
    "nanobind": lambda f, o: "/nanobind/src/" in f,
    "duckdb-python's objects": lambda f, o: "/CMakeFiles/python_" in o,
}
"""What the compile database must hold, each by its compiles' file and object:
CMake leaves the submodules' targets out of it when
CMAKE_EXPORT_COMPILE_COMMANDS is set too late (CMakeLists.txt), and a check
of what is absent passes on nothing."""


def slashes(path: str) -> str:
    """Return a path with `/` alone: Windows' records may hold backslashes."""
    return path.replace("\\", "/")


def output(entry: dict) -> str:
    """Return a compile's object, relative to its build folder."""
    return slashes(os.path.relpath(entry.get("output", ""), entry["directory"]))


def source(entry: dict) -> str:
    """Return a compile's source, its path with `/` alone."""
    return slashes(entry["file"])


def msvc_spelling(flag: str) -> str:
    """Return an MSVC flag in one spelling, `/`: cl reads `-MT` as `/MT`."""
    return (
        "/" + flag[1:] if flag.startswith("-") and not flag.startswith("--") else flag
    )


def arguments(entry: dict) -> list[str]:
    """Return a compile's arguments, the compiler first.

    A Windows command keeps its backslashes (shlex's POSIX rules would read
    each as an escape): split without them, each word's quotes taken off.
    """
    if "arguments" in entry:
        return list(entry["arguments"])
    if "\\" in entry["command"]:
        return [
            word[1:-1] if len(word) > 1 and word[0] == word[-1] == '"' else word
            for word in shlex.split(entry["command"], posix=False)
        ]
    return shlex.split(entry["command"])


def is_duckdb(entry: dict) -> bool:
    """Return whether a compile is of DuckDB's tree."""
    return "/external/duckdb/" in source(entry) or output(entry).startswith(
        DUCKDB_OUTPUT
    )


def msvc_needs(entry: dict) -> tuple[str, ...] | None:
    """Return the flags a compile must carry under MSVC, or None for no part held."""
    name = source(entry)
    cxx = MSVC_CXX_NEEDS if name.endswith(CXX_SUFFIXES) else ()
    if PARTS["nanobind"](name, output(entry)):
        return MSVC_RELEASE + cxx + MSVC_NANOBIND_OWN
    if PARTS["duckdb-python's objects"](name, output(entry)):
        return MSVC_RELEASE + cxx + MSVC_DUCKDB_PYTHON_OWN
    if is_duckdb(entry):
        return MSVC_RELEASE + cxx
    return None


def needs(entry: dict, place: str, flavour: str = "release") -> tuple[str, ...] | None:
    """Return the flags a compile must carry, or None for one of no part held."""
    if place in WINDOWS:
        return msvc_needs(entry)
    name = source(entry)
    duckdb = RELEASE + PLACE_NEEDS[place]
    if flavour == "sanitize":
        duckdb += SANITIZERS
    if PARTS["nanobind"](name, output(entry)):
        return duckdb + DUCKDB_CXX_NEEDS + NANOBIND_OWN
    if PARTS["duckdb-python's objects"](name, output(entry)):
        return duckdb + DUCKDB_CXX_NEEDS + DUCKDB_PYTHON_OWN
    if is_duckdb(entry):
        if name.endswith(CXX_SUFFIXES):
            return duckdb + DUCKDB_CXX_NEEDS
        return duckdb
    return None


def flag_failures(
    entries: list[dict], place: str, flavour: str = "release"
) -> list[str]:
    """Return what the compiles carry that they must not, or lack."""
    failures = []
    duckdb = 0
    windows = place in WINDOWS
    never = MSVC_NEVER_PREFIX if windows else NEVER_PREFIX + PLACE_NEVER[place]
    never_exact = MSVC_NEVER_EXACT if windows else NEVER_EXACT
    for entry in entries:
        if source(entry).endswith(RESOURCE_SUFFIXES):
            continue
        args = arguments(entry)
        if windows:
            args = [args[0]] + [msvc_spelling(a) for a in args[1:]]
        name = source(entry)
        for flag in args:
            if flavour == "sanitize" and flag in SANITIZERS:
                continue
            if flag in never_exact or flag.startswith(never):
                failures.append(f"{name} is compiled with {flag}")
        for word in ("/engine/extension/", "/engine/src/"):
            if word in name or any(word in slashes(a) for a in args):
                failures.append(
                    f"{name}: the step compiles nothing of sqlearn's ({word})"
                )
        if is_duckdb(entry):
            duckdb += 1
        wanted = needs(entry, place, flavour)
        if wanted is None:
            continue
        failures.extend(
            f"{name} is compiled without {flag}" for flag in wanted if flag not in args
        )
    for part, belongs in PARTS.items():
        if not any(belongs(source(e), output(e)) for e in entries):
            failures.append(f"the compile database holds no compile of {part}")
    if duckdb == 0:
        failures.append("no compile of DuckDB's is in the compile database")
    return failures


def launcher_failures(
    entries: list[dict], values: dict[str, str], place: str, flavour: str = "release"
) -> list[str]:
    """Return how a compile could miss the locked ccache or its compiler check.

    The sanitized step's compilers are the locked LLVM's, known to ccache by
    the lock's packages (engine/cmake/ccache.cmake) on macOS too.
    """
    failures = []
    check = COMPILER_CHECK[place]
    if flavour == "sanitize":
        check = SANITIZE_CHECK
        for language, tool in (("C", "clang"), ("CXX", "clang++")):
            compiler = values.get(f"CMAKE_{language}_COMPILER", "")
            runs = f'{LOCKED_LLVM.removesuffix("clang")}{tool}" "$@"'
            text = Path(compiler).read_text(errors="replace") if compiler else ""
            if not any(
                line.strip().startswith('exec "') and line.strip().endswith(runs)
                for line in text.splitlines()
            ):
                failures.append(
                    f"the sanitized step's {language} compiler is "
                    f"{compiler or 'none'}, which runs no locked {tool}"
                )
    ccache = values.get("SQ_CCACHE", "")
    if place in WINDOWS:
        if not slashes(ccache).endswith(WINDOWS_CCACHE):
            failures.append(
                f"the step's ccache is {ccache or 'none'}, not @sq_build_tools' "
                "(just runner tools')"
            )
    elif not Path(ccache).resolve().as_posix().endswith(LOCKED_CCACHE):
        failures.append(f"the step's ccache is {ccache or 'none'}, not the locked one")
    compilers = {}
    for language in ("C", "CXX"):
        launcher = values.get(f"CMAKE_{language}_COMPILER_LAUNCHER", "").split(";")
        if check.endswith(":"):
            found = any(w.startswith(check) and w != check for w in launcher)
        else:
            found = check in launcher
        if not found:
            failures.append(f"{language}'s launcher does not set {check}: {launcher}")
        if not launcher or launcher[-1] != ccache:
            failures.append(
                f"{language}'s launcher does not end with the locked ccache: {launcher}"
            )
        compilers[language] = values.get(f"CMAKE_{language}_COMPILER", "")
    # Windows' paths compared with `/` alone, and in any case (CMake may
    # write the drive's letter in either).
    known = {slashes(c).lower() for c in compilers.values() if c}
    for entry in entries:
        if source(entry).endswith(RESOURCE_SUFFIXES):
            continue
        first = arguments(entry)[0]
        if slashes(first).lower() not in known:
            failures.append(
                f"{entry['file']} is compiled by {first}, "
                "not a compiler the launcher runs"
            )
    return failures


def main(argv: list[str]) -> int:
    """Return 0 when every property holds; print each that does not."""
    entries = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    values = cache(Path(argv[2]))
    place = argv[3] if len(argv) > 3 else ""
    flavour = argv[4] if len(argv) > 4 else "release"
    if flavour not in FLAVOURS:
        print(  # noqa: T201
            f"The flavour {flavour} is not one of {', '.join(FLAVOURS)}.\n"
            "Fix: give the test the step's flavour (engine/bazel/duckdb/BUILD.bazel)",
            file=sys.stderr,
        )
        return 1
    if place not in COMPILER_CHECK:
        print(  # noqa: T201
            f"The place {place or '(none)'} is not one of "
            f"{', '.join(COMPILER_CHECK)}.\n"
            "Fix: give the test the place it runs on (engine/bazel/duckdb/BUILD.bazel)",
            file=sys.stderr,
        )
        return 1
    failures = flag_failures(entries, place, flavour) + launcher_failures(
        entries, values, place, flavour
    )
    for failure in failures[:40]:
        print(failure, file=sys.stderr)  # noqa: T201
    if failures:
        print(  # noqa: T201
            f"{len(failures)} failures in all.\n"
            "Fix: give DuckDB's step no flag of ours (engine/bazel/duckdb/"
            "CMakeLists.txt, step.sh), and its compiles the locked ccache "
            "(sq_ccache, engine/cmake/ccache.cmake)",
            file=sys.stderr,
        )
        return 1
    count = sum(1 for e in entries if is_duckdb(e))
    how = (
        "each with Release's levels and dev's sanitizers"
        if flavour == "sanitize"
        else "each as the wheel's build gives it"
    )
    print(f"{len(entries)} compiles, {count} of DuckDB's, {how}")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
