"""Hold the licence facts' mapper to made-up compiles and a made-up map.

The real facts (//engine/module:licence_facts_test) cannot be planted
cheaply: each plant reruns the module's link. So the mapper is tested here:
an include folder under which no declared file lies is left out, and one
holding a declared file is kept; a library's include folder outside every
row is refused; of /Applications only an Xcode's `.app` is the system's;
the map's files the link facts lack are reported, the system's alone
excused; and of GNU ld's map (Linux) its LOAD lines are the files, the
lock's sysroot and compiler runtime alone are excused, and the map is
copied for the licence check byte for byte.

    licence_facts_cases_test.py
"""

import posixpath
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from engine.bazel.licence_facts import (
    Placer,
    UnplacedError,
    compiled,
    copy_map,
    gnu_files,
    link,
    map_files,
    unlisted_files,
)

ROOT = "/Users/x/sqlearn_cache/bazel/0123/execroot/_main"
"""A made-up execution root."""

DUCKDB = f"{ROOT}/external/+new_local_repository+duckdb_python/external/duckdb"
"""DuckDB's sources, through the execution root."""

LOCAL = {
    "+new_local_repository+duckdb_python": "engine/duckdb-python",
    "+new_local_repository+newlib": "engine/third_party/newlib",
}
"""The local repositories of the cases."""

XCODE_SDK = (
    "/Applications/Xcode.app/Contents/Developer/Platforms/MacOSX.platform/"
    "Developer/SDKs/MacOSX27.2.sdk"
)
"""A made-up SDK, whose libraries the map names and the facts need not."""

TOOLCHAIN = (
    "/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain"
)
"""The made-up SDK's Xcode's toolchain, whose clang runtime the map may name."""

STEP_LIB = "bazel-out/cfg/bin/engine/bazel/duckdb/lib/"
"""Where a made-up DuckDB's archives lie."""

MAP = f"""# Path: bazel-out/cfg/bin/engine/module/_duckdb.abi3.so
# Arch: arm64
# Object files:
[  0] linker synthesized
[  1] bazel-out/cfg/bin/engine/module/libregistration.lo(registration_loader.o)
[  2] bazel-out/cfg/bin/engine/bazel/duckdb/lib/libduckdb_static.a(ub_src_common.cpp.o)
# Sections:
# Address\tSize\tSegment\tSection
[  3] {ROOT}/not/an/object(listed_after_the_objects.cpp.o)
"""
"""A made-up ld64 map: one member of DuckDB's archive linked."""


LOCK = "/home/runner/work/sqlearn/sqlearn/tools/.pixi/envs/default"
"""A made-up lock's environment."""

LOCK_SYSTEM = (
    f"{LOCK}/x86_64-conda-linux-gnu/sysroot/",
    f"{LOCK}/lib/gcc/x86_64-conda-linux-gnu/",
)
"""Its sysroot and compiler runtime, as licences.bzl gives them."""

GNU_MAP = f"""Archive member included to satisfy reference by file (symbol)

{STEP_LIB}libduckdb_static.a(ub_src_common.cpp.o)
                              bazel-out/cfg/bin/engine/x.o (duckdb::Foo(int))
{LOCK}/bin/../lib/gcc/x86_64-conda-linux-gnu/16.2.0/libstdc++.a(new_op.o)
                              {STEP_LIB}libduckdb_static.a(ub_src_common.cpp.o) (f())

Discarded input sections

Memory Configuration

Linker script and memory map

LOAD {LOCK}/x86_64-conda-linux-gnu/sysroot/usr/lib64/crti.o
LOAD bazel-out/cfg/bin/engine/x.o
LOAD bazel-out/cfg/bin/engine/libwhole.a
LOAD {STEP_LIB}libduckdb_static.a
LOAD {LOCK}/x86_64-conda-linux-gnu/sysroot/usr/lib64/libdl.so
LOAD {LOCK}/bin/../lib/gcc/x86_64-conda-linux-gnu/16.2.0/libstdc++.a
LOAD linker stubs
 .text          0x1000       0x10 bazel-out/cfg/bin/engine/libwhole.a(kept.o)
"""
"""A made-up GNU ld map: a member included for a reference, one of an
archive loaded whole named only by its section, the lock's files."""


DECLARED = [
    "external/+new_local_repository+duckdb_python/external/duckdb/src/include/duckdb.hpp",
    "external/+new_local_repository+duckdb_python/external/duckdb/test/unittest.cpp",
    "external/+new_local_repository+duckdb_python/external/duckdb/third_party/catch/catch.hpp",
]
"""The declared files: none under ``third_party/libpg_query/include``."""


def refused(call: Callable[[], object]) -> bool:
    """Return whether `call` fails the action (SystemExit) or refuses a path."""
    try:
        call()
    except (SystemExit, UnplacedError):
        return True
    return False


def link_cases(failures: list[str]) -> None:
    """Check that a prebuilt archive of the source tree lands outside."""
    for prebuilt in (
        "external/+new_local_repository+foo/lib/libz.a",
        "engine/third_party/x/libgpl.a",
    ):
        (written,) = link([prebuilt])
        inside = posixpath.normpath(posixpath.join("/f", written))
        if inside.startswith("/f/"):
            failures.append(f"wrote {prebuilt} as {written}, inside the facts folder")
    (built,) = link(["bazel-out/cfg/bin/engine/libx.a"])
    if built != "engine/libx.a":
        failures.append(f"wrote a built archive as {built}")
    folders = link(["-Lthird_party/lib", "-Fsome/frameworks", "-L/usr/lib"])
    if folders != ["-L../../third_party/lib", "-F../../some/frameworks", "-L/usr/lib"]:
        failures.append(f"wrote the link's folders as {folders}")
    files = map_files(MAP)
    registration = "bazel-out/cfg/bin/engine/module/libregistration.lo"
    static = f"{STEP_LIB}libduckdb_static.a"
    if unlisted_files(files, [registration], XCODE_SDK) != [static]:
        failures.append("missed an archive of the map that the link facts lack")
    if unlisted_files(
        files, [registration, "-framework Accelerate", static], XCODE_SDK
    ):
        failures.append("refused link facts holding every file of the map")
    dylib = "bazel-out/cfg/bin/engine/x/libextra.dylib"
    plain = "engine/x/extra.o"
    excused = [
        f"{XCODE_SDK}/usr/lib/libc++.tbd",
        f"{TOOLCHAIN}/usr/lib/clang/21/lib/darwin/libclang_rt.osx.a",
    ]
    foreign = [
        dylib,
        plain,
        "/Applications/XcodeOther/usr/lib/libfoo.dylib",
        f"{XCODE_SDK}Other/usr/lib/libbar.tbd",
        "/Library/Developer/CommandLineTools/usr/lib/libbaz.a",
        f"{TOOLCHAIN}/usr/lib/libLTO.dylib",
        f"{TOOLCHAIN}/usr/lib/clang/21/lib/libqux.a",
        f"{XCODE_SDK}/../../../../../../../../opt/homebrew/lib/libz.a",
        f"{TOOLCHAIN}/usr/lib/clang/21/lib/darwin/../../../libLTO.dylib",
    ]
    lines = "".join(f"[ {n}] {f}\n" for n, f in enumerate(excused + foreign, start=10))
    more = MAP.replace("# Sections:", lines + "# Sections:")
    reported = unlisted_files(map_files(more), [registration, static], XCODE_SDK)
    if reported != sorted(foreign):
        failures.append(
            "did not report exactly the files outside the SDK and the compiler's "
            f"runtime: {reported}"
        )
    spaced = MAP.replace(
        "# Sections:", "[  8] bazel-out/cfg/bin/my dir/libx.a(m.o)\n# Sections:"
    )
    if "bazel-out/cfg/bin/my dir/libx.a" not in map_files(spaced):
        failures.append("did not read a map line whose path holds a space")
    broken = MAP.replace("# Sections:", "an object line ld never wrote\n# Sections:")
    if not refused(lambda: map_files(broken)):
        failures.append("skipped an object line it could not read")


def gnu_cases(failures: list[str]) -> None:
    """Check GNU ld's map: its files, the lock's folders excused."""
    files = gnu_files(GNU_MAP)
    if "linker stubs" in files or len(files) != 6:
        failures.append(f"read GNU ld's files as {files}")
    named = [
        "bazel-out/cfg/bin/engine/x.o",
        "bazel-out/cfg/bin/engine/libwhole.a",
        f"{STEP_LIB}libduckdb_static.a",
    ]
    if unlisted_files(files, named, "", LOCK_SYSTEM):
        failures.append("refused the lock's sysroot and runtime, which are excused")
    if unlisted_files(files, named, "") != sorted(
        f for f in files if f.startswith("/")
    ):
        failures.append("excused the lock's files with no system folder given")
    foreign = [
        f"{LOCK}/x86_64-conda-linux-gnu/sysrootevil/usr/lib64/libz.a",
        f"{LOCK}/x86_64-conda-linux-gnu/sysroot/../../lib/libz.a",
        f"{LOCK}/lib/gcc/x86_64-conda-linux-gnu/../../libssl.a",
        "/usr/lib64/libssl.a",
        "bazel-out/cfg/bin/engine/libextra.a",
    ]
    more = GNU_MAP + "".join(f"LOAD {f}\n" for f in foreign)
    reported = unlisted_files(gnu_files(more), named, "", LOCK_SYSTEM)
    if reported != sorted(foreign):
        failures.append(
            f"did not report exactly the files outside the lock's folders: {reported}"
        )
    if not refused(lambda: gnu_files(MAP)):
        failures.append("read ld64's map as GNU ld's")
    if not refused(lambda: gnu_files("Linker script and memory map\n")):
        failures.append("read a GNU map with no LOAD line")


def place_cases(failures: list[str], placer: Placer) -> None:
    """Check that headers are placed as sources, the interpreter's includes alone."""
    found = compiled(placer, ["external/+new_local_repository+newlib/x.h"], [])
    if found != {"engine/third_party/newlib/x.h"}:
        failures.append(f"placed a header as {sorted(found)}")
    srcs = [
        f"external/+new_local_repository+newlib/{name}"
        for name in (
            "a.inl",
            "b.tcc",
            "c.def",
            "d.cppm",
            "e.a",
            "f.lo",
            "g.o",
            "h.dylib",
        )
    ]
    kinds = {PurePosixPath(p).suffix for p in compiled(placer, srcs, [])}
    if kinds != {".inl", ".tcc", ".def", ".cppm"}:
        failures.append(
            f"kept the srcs of kinds {sorted(kinds)}, not every compiled one"
        )
    generated = "bazel-out/cfg/bin/external/+new_local_repository+duckdb_python"
    found = compiled(placer, [f"{generated}/core_x/ub_duckdb_x.cpp"], [])
    if found != {"<build>/engine/duckdb-python/core_x/ub_duckdb_x.cpp"}:
        failures.append(
            f"placed a file generated for a local repository as {sorted(found)}"
        )
    if not refused(lambda: compiled(placer, ["external/+unknown+lib/y.h"], [])):
        failures.append("placed a header of an unknown repository")
    interpreter = "external/rules_python++python+python_3_12_x"
    if placer.place(f"{interpreter}/include/python3.12", include=True) != (
        "python_3_12_x/include/python3.12"
    ):
        failures.append("did not place the interpreter's include folder")
    if not refused(lambda: placer.place(f"{interpreter}/lib/libpython3.12.a")):
        failures.append("placed a path of the interpreter outside include/")


def flag_cases(failures: list[str], placer: Placer) -> None:
    """Check that a library's include folder outside every row is refused.

    A library's copts reach the facts as its compile's flags (licences.bzl,
    _flagged), each folder among the includes.
    """
    if not refused(lambda: compiled(placer, [], ["/opt/homebrew/include"])):
        failures.append("took a library's include folder /opt/homebrew/include")
    if XCODE_SDK not in compiled(placer, [], [XCODE_SDK]):
        failures.append("did not keep the SDK, its -isysroot, as it is")


def system_cases(failures: list[str], placer: Placer) -> None:
    """Check that of /Applications only an Xcode's `.app` is kept as it is."""
    try:
        placer.place("/Applications/XcodeEvil/x.h")
        failures.append("kept /Applications/XcodeEvil/x.h as the system's")
    except UnplacedError:
        pass
    path = "/Applications/Xcode_27.2.app/Contents/x.h"
    try:
        if placer.place(path) != path:
            failures.append(f"did not keep {path} as it is")
    except UnplacedError:
        failures.append(f"refused {path}, an Xcode's")


def copy_cases(failures: list[str]) -> None:
    """Check the map is copied byte for byte, bytes not UTF-8's included."""
    raw = GNU_MAP.encode() + b"LOAD /opt/caf\xe9/libz.a\n"
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "link.map"
        source.write_bytes(raw)
        out = Path(folder) / "facts"
        out.mkdir()
        if copy_map(source, out).read_bytes() != raw:
            failures.append("copied the map's bytes altered")


def main() -> int:
    """Print each case that fails; 1 when one does."""
    failures: list[str] = []
    link_cases(failures)
    gnu_cases(failures)
    copy_cases(failures)

    placer = Placer(LOCAL, "sqlearn_pypi", ROOT, DECLARED)
    place_cases(failures, placer)
    missing = f"{DUCKDB}/third_party/libpg_query/include"
    if compiled(placer, [], [missing]):
        failures.append("kept an include folder under which no declared file lies")
    found = compiled(
        placer, [f"{DUCKDB}/src/common/ub_src_common.cpp"], [f"{DUCKDB}/src/include"]
    )
    for place in (
        "engine/duckdb-python/external/duckdb/src/common/ub_src_common.cpp",
        "engine/duckdb-python/external/duckdb/src/include",
    ):
        if place not in found:
            failures.append(f"lost {place} of a compile")
    try:
        placer.place("/opt/homebrew/include")
        failures.append("placed /opt/homebrew/include")
    except UnplacedError:
        pass
    flag_cases(failures, placer)
    system_cases(failures, placer)

    for failure in failures:
        print(failure, file=sys.stderr)  # noqa: T201
    if failures:
        print(  # noqa: T201
            "Fix: read the link's files and the declared files "
            "(engine/bazel/licence_facts.py)",
            file=sys.stderr,
        )
        return 1
    print("every compile placed, every file of the link named")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
