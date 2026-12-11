"""Hold the licence facts' mapper to made-up compiles and a made-up map.

The real facts (//engine/module:licence_facts_test) cannot be planted
cheaply: each plant reruns DuckDB's step or the module's link. So the
mapper's two filters are tested here: an entry of the step's compile
database whose object the link did not take is dropped, with its sources
and include folders, and one it took is kept; an include folder under which
no declared file lies is left out, and one holding a declared file is kept,
but a main-repository folder the step names with no declared file fails,
unless allowed by name, as does the execution root itself and a folder of
a local repository other than the step's own sources; every include flag,
joined or not, is placed; an absolute path no include flag consumed (a long
or glued form of one) is refused; of /Applications only an Xcode's
`.app` is the system's; and of GNU ld's map (Linux) every member is read,
one of an archive kept whole too, its LOAD lines are the files, the
lock's sysroot and compiler runtime alone are excused, and the map is
copied for the licence check byte for byte.

    licence_facts_cases_test.py
"""

import posixpath
import shlex
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from engine.bazel.licence_facts import (
    STEP_MISSING_ALLOWED,
    Placer,
    UndeclaredFolderError,
    UnplacedError,
    compiled,
    copy_map,
    flagged,
    gnu_files,
    gnu_members,
    link,
    linked_entries,
    map_files,
    map_members,
    unlisted_files,
)

ROOT = "/Users/x/sqlearn_cache/bazel/0123/execroot/_main"
"""A made-up execution root."""

STEP = "engine/bazel/duckdb/step"
"""The step's build under ``_sq_duckdb_step``."""

BUILD = f"{ROOT}/bazel-out/cfg/_sq_duckdb_step/{STEP}"
"""Its folder, where every entry of its database runs."""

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
"""Where the step's archives lie."""

MAP = f"""# Path: bazel-out/cfg/bin/engine/module/_duckdb.abi3.so
# Arch: arm64
# Object files:
[  0] linker synthesized
[  1] bazel-out/cfg/bin/engine/module/libregistration.lo(registration_loader.o)
[  2] bazel-out/cfg/bin/engine/bazel/duckdb/lib/libduckdb_static.a(ub_src_common.cpp.o)
# Sections:
# Address\tSize\tSegment\tSection
[  3] {BUILD}/not/an/object(listed_after_the_objects.cpp.o)
"""
"""A made-up ld64 map: one member of a step's archive linked."""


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
"""A made-up GNU ld map: a step member included for a reference, one of an
archive loaded whole named only by its section, the lock's files."""


def entry(source: str, output: str, include: str) -> dict:
    """One made-up entry of the step's compile database."""
    return {
        "directory": BUILD,
        "command": f"clang++ -I{include} -o {output} -c {source}",
        "file": source,
        "output": output,
    }


LINKED = entry(
    f"{DUCKDB}/src/common/ub_src_common.cpp",
    "duckdb-python/duckdb/src/common/CMakeFiles/x.dir/ub_src_common.cpp.o",
    f"{DUCKDB}/src/include",
)
"""An entry whose object the link took."""

NOT_LINKED = entry(
    f"{DUCKDB}/test/unittest.cpp",
    "duckdb-python/duckdb/test/CMakeFiles/unittest.dir/unittest.cpp.o",
    f"{DUCKDB}/third_party/catch",
)
"""A stand-in entry of DuckDB's test runner, which the module never links."""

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
    """Check GNU ld's map: its members, its files, the lock's folders excused."""
    members = set(gnu_members(GNU_MAP))
    expected = {
        (f"{STEP_LIB}libduckdb_static.a", "ub_src_common.cpp.o"),
        (
            f"{LOCK}/bin/../lib/gcc/x86_64-conda-linux-gnu/16.2.0/libstdc++.a",
            "new_op.o",
        ),
        ("bazel-out/cfg/bin/engine/libwhole.a", "kept.o"),
    }
    if members != expected:
        failures.append(f"read GNU ld's members as {sorted(members)}")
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
    if not refused(lambda: gnu_members("Linker script and memory map\n")):
        failures.append("read a GNU map with no LOAD line")
    kept = linked_entries([LINKED, NOT_LINKED], gnu_members(GNU_MAP), STEP_LIB)
    if kept != [LINKED]:
        failures.append(f"kept {[e['file'] for e in kept]} of GNU ld's map")


def map_cases(failures: list[str]) -> None:
    """Check that the map's filter refuses to empty itself."""
    members = map_members(MAP)
    if {m for _, m in members} != {"registration_loader.o", "ub_src_common.cpp.o"}:
        failures.append(f"read the map's members as {sorted(members)}")
    kept = linked_entries([LINKED, NOT_LINKED], members, STEP_LIB)
    if kept != [LINKED]:
        failures.append(f"kept {[e['file'] for e in kept]}, not the linked entry")
    if not refused(
        lambda: linked_entries([LINKED], map_members("# Object files:\n"), STEP_LIB)
    ):
        failures.append("took a map with no member")
    orphan = MAP.replace(
        "# Sections:",
        f"[  9] {STEP_LIB}libduckdb_static.a(orphan.cpp.o)\n# Sections:",
    )
    if not refused(lambda: linked_entries([LINKED], map_members(orphan), STEP_LIB)):
        failures.append("took a step archive's member that no entry compiles")
    elsewhere = MAP.replace(STEP_LIB, "bazel-out/cfg/bin/engine/moved/lib/")
    if not refused(lambda: linked_entries([LINKED], map_members(elsewhere), STEP_LIB)):
        failures.append("took a map with no member of the step's archives")


def place_cases(failures: list[str], placer: Placer) -> None:
    """Check that headers are placed as sources, the interpreter's includes alone."""
    found = compiled(placer, ["external/+new_local_repository+newlib/x.h"], [], [])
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
    kinds = {PurePosixPath(p).suffix for p in compiled(placer, srcs, [], [])}
    if kinds != {".inl", ".tcc", ".def", ".cppm"}:
        failures.append(
            f"kept the srcs of kinds {sorted(kinds)}, not every compiled one"
        )
    generated = "bazel-out/cfg/bin/external/+new_local_repository+duckdb_python"
    found = compiled(placer, [f"{generated}/core_x/ub_duckdb_x.cpp"], [], [])
    if found != {"<build>/engine/duckdb-python/core_x/ub_duckdb_x.cpp"}:
        failures.append(
            f"placed a file generated for a local repository as {sorted(found)}"
        )
    if not refused(lambda: compiled(placer, ["external/+unknown+lib/y.h"], [], [])):
        failures.append("placed a header of an unknown repository")
    interpreter = "external/rules_python++python+python_3_12_x"
    if placer.place(f"{interpreter}/include/python3.12", include=True) != (
        "python_3_12_x/include/python3.12"
    ):
        failures.append("did not place the interpreter's include folder")
    if not refused(lambda: placer.place(f"{interpreter}/lib/libpython3.12.a")):
        failures.append("placed a path of the interpreter outside include/")


def flag_cases(failures: list[str], placer: Placer) -> None:
    """Check that every include flag of a compile is placed.

    A library's copts reach the facts as its compile's flags
    (licences.bzl, _flagged); the step's entries name theirs in its
    database. Either way a folder or file outside every row is refused.
    """
    if not refused(lambda: compiled(placer, [], ["/opt/homebrew/include"], [])):
        failures.append("took a library's include folder /opt/homebrew/include")
    for flags in (
        "-isystem/opt/homebrew/include",
        "-isystem /opt/homebrew/include",
        "-iquote /opt/homebrew/include",
        "-idirafter /opt/homebrew/include",
        "-F/opt/homebrew/Frameworks",
        "-iframework /opt/homebrew/Frameworks",
        "--sysroot=/opt/homebrew",
        "--sysroot /opt/homebrew",
        "-isysroot /opt/homebrew",
        "-include /opt/homebrew/include/forced.h",
        "-imacros /opt/homebrew/include/macros.h",
    ):
        step = {**LINKED, "command": f"c++ {flags} -c x.cpp"}
        if not refused(lambda step=step: compiled(placer, [], [], [step])):
            failures.append(f"took the step's {flags}")
    sdk = {**LINKED, "command": f"c++ -isysroot {XCODE_SDK} -c x.cpp"}
    if XCODE_SDK not in compiled(placer, [], [], [sdk]):
        failures.append("did not keep the step's SDK, its -isysroot, as it is")


def unconsumed_cases(failures: list[str], placer: Placer) -> None:
    """Check that an absolute path no include flag consumed is refused.

    Clang's long and glued forms of an include flag are not the flags of
    FOLDER_FLAGS or FILE_FLAGS: read as nothing, the folder or file they
    name would be read unseen. A flag passed on by -Xclang is read, and
    what it names placed: refused outside every place.
    """
    for flags in (
        "-cxx-isystem/abs/x",
        "--include-directory=/abs/x",
        "-Xclang -include -Xclang /abs/x.h",
        "-iframeworkwithsysroot/abs",
        "-isystem-after/abs",
    ):
        step = {**LINKED, "command": f"c++ {flags} -c x.cpp"}
        if not refused(lambda step=step: compiled(placer, [], [], [step])):
            failures.append(f"took {flags}, an absolute path no flag consumed")
    for flags in ("-include-pch /abs/x.pch", "-isystem-after rel/x"):
        try:
            flagged(shlex.split(f"c++ {flags} -c x.cpp"))
            failures.append(f"took {flags}, a longer flag the facts do not read")
        except UnplacedError:
            pass
    # A value joined to a long flag is the flag's, as clang reads it: placed,
    # never dropped.
    for flags, expected in (
        ("-includeconfig.h", ([], ["config.h"])),
        ("-isystemthird_party/x", (["third_party/x"], [])),
        ("-Xclang -include -Xclang /usr/include/x.h", ([], ["/usr/include/x.h"])),
    ):
        try:
            found = flagged(shlex.split(f"c++ {flags} -c x.cpp"))
            if found != expected:
                failures.append(f"read {flags} as {found}, not {expected}")
        except UnplacedError as error:
            failures.append(f"refused {flags}: {error}")
    sdk = ["c++", "-cxx-isystem", f"{XCODE_SDK}/usr/include/c++/v1", "-c", "x.cpp"]
    try:
        flagged(sdk)
    except UnplacedError:
        failures.append("refused an unconsumed path of the SDK, the system's")
    source = f"{DUCKDB}/src/x.cpp"
    try:
        flagged([f"{ROOT}/bin/clang++", "-o", "x.o", "-c", source], source)
    except UnplacedError:
        failures.append("refused the compiler or the entry's own source")
    # A module's name reads as a path from its `//`, and names none
    # (licences.bzl's _LAYERING_CHECK takes it in a library's lines too).
    try:
        flagged(["c++", "-fmodule-name=//engine/src/core:core", "-c", "x.cpp"])
    except UnplacedError:
        failures.append("refused -fmodule-name=//engine/src/core:core, a module's name")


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


def step_folder_cases(failures: list[str], placer: Placer) -> None:
    """Check that the step's main-repository folders need a declared file.

    Its compiles run outside the sandbox, so a folder of the main
    repository it names with no declared file under it could hold one it
    reads unseen: refused, but for the two allowed by name.
    """
    for folder in ("engine/bazel/duckdb/third_party/new/include", "engine/src"):
        step = {**LINKED, "command": f"c++ -I{ROOT}/{folder} -c x.cpp"}
        if not refused(lambda step=step: compiled(placer, [], [], [step])):
            failures.append(f"left out the step's folder {folder}, undeclared")
    for folder in STEP_MISSING_ALLOWED:
        step = {**LINKED, "command": f"c++ -I{ROOT}/{folder} -c x.cpp"}
        if refused(lambda step=step: compiled(placer, [], [], [step])):
            failures.append(f"refused the step's folder {folder}, allowed by name")
    if refused(lambda: compiled(placer, [], ["engine/src/none"], [])):
        failures.append("refused a library's folder with no declared file")
    for folder in (ROOT, f"{ROOT}/external/+new_local_repository+newlib/include"):
        try:
            placer.place(folder, include=True, step=True)
            failures.append(f"left out the step's folder {folder}, undeclared")
        except UnplacedError as error:
            if not isinstance(error, UndeclaredFolderError):
                failures.append(f"refused {folder}, but not as undeclared")


def step_copy_cases(failures: list[str], placer: Placer) -> None:
    """Check that nanobind's copy in the step's build is placed as nanobind.

    step.sh copies nanobind's package into its build folder, so its path
    never moves with the repository cache's unpack folder: its files are
    the pip hub's nanobind, as the package itself is placed.
    """
    for inside, want in (
        (
            "nanobind/src/common.cpp",
            "sqlearn_pypi/site-packages/nanobind/src/common.cpp",
        ),
        ("nanobind/include", "sqlearn_pypi/site-packages/nanobind/include"),
        ("nanobindings/x.cpp", "<build>/nanobindings/x.cpp"),
    ):
        found = placer.place(f"{BUILD}/{inside}")
        if found != want:
            failures.append(f"placed the step's {inside} as {found}, not {want}")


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
    map_cases(failures)
    gnu_cases(failures)
    copy_cases(failures)
    members = map_members(MAP)
    kept = linked_entries([LINKED, NOT_LINKED], members, STEP_LIB)

    placer = Placer(LOCAL, "sqlearn_pypi", ROOT, STEP, DECLARED)
    place_cases(failures, placer)
    missing = f"{DUCKDB}/third_party/libpg_query/include"
    found = compiled(placer, [], [], [{**LINKED, "command": f"c++ -I{missing}"}])
    if any("libpg_query" in p for p in found):
        failures.append("kept an include folder under which no declared file lies")
    found = compiled(placer, [], [], kept)
    for place in (
        "engine/duckdb-python/external/duckdb/src/common/ub_src_common.cpp",
        "engine/duckdb-python/external/duckdb/src/include",
    ):
        if place not in found:
            failures.append(f"lost {place} of the linked entry")
    if any("/test/" in p or "catch" in p for p in found):
        failures.append(f"kept a place of the entry not linked: {sorted(found)}")
    try:
        placer.place("/opt/homebrew/include")
        failures.append("placed /opt/homebrew/include")
    except UnplacedError:
        pass
    flag_cases(failures, placer)
    unconsumed_cases(failures, placer)
    system_cases(failures, placer)
    step_folder_cases(failures, placer)
    step_copy_cases(failures, placer)

    for failure in failures:
        print(failure, file=sys.stderr)  # noqa: T201
    if failures:
        print(  # noqa: T201
            "Fix: read the link's members and the declared files "
            "(engine/bazel/licence_facts.py)",
            file=sys.stderr,
        )
        return 1
    print("an entry not linked dropped, every include flag placed")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
