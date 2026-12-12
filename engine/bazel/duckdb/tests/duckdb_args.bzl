"""sq_duckdb_args_test: sq_args_test for one of DuckDB's libraries Bazel
builds (engine/bazel/third_party/duckdb_targets.bzl), its compile held to
DuckDB's own flags at each place, exactly: the place's reference, the
compile database DuckDB's CMake step wrote there (its report/
compile_commands.json, MSVC's under msvc/report/ on Windows), read on
2026-12-11 before part 5 of the build loop removed the step: macOS's, Linux
arm64's and Windows arm64's were read from it; Linux x86-64's is Linux
arm64's with its own architecture profile, written from DuckDB's
scripts/architecture_flags.cmake, as no machine here builds it.

Each place's list is given whole, the toolchain's own arguments
(COMPILE_ALLOWED) beside it: every flag of the list must be on each compile
and nothing beyond them and the definitions may be. Include folders and
definitions are written once, Clang's way (`-I`, `-D`); MSVC's `/I` and `/D`
are made of them on Windows.
"""

load("//engine/bazel:platforms.bzl", "sq_by_place")
load("//engine/bazel/toolchain/probe:allowed.bzl", "COMPILE_ALLOWED")
load("//engine/bazel/toolchain/probe:args_test.bzl", "sq_args_test")

# The places a list is given for; Windows' one list serves both its places.
PLACES = [
    "macos_arm64",
    "linux_aarch64",
    "linux_x86_64",
    "windows",
]

def sq_duckdb_by_place(what, values):
    """Return a select of `values`, a dict of PLACES, Windows' for both its places."""
    return sq_by_place(
        what,
        macos_arm64 = values["macos_arm64"],
        linux_aarch64 = values["linux_aarch64"],
        linux_x86_64 = values["linux_x86_64"],
        windows_aarch64 = values["windows"],
        windows_x86_64 = values["windows"],
    )

def _spelled(place, argument):
    """Return `argument`, written Clang's way, as the place's compiler spells it."""
    if place != "windows":
        return argument
    for clang, msvc in [("-I", "/I"), ("-D", "/D")]:
        if argument.startswith(clang):
            return msvc + argument.removeprefix(clang)
    return argument

def sq_duckdb_args_test(name, target, flags, defines, includes = [], never = {}, **kwargs):
    """Hold each compile of `target`, built in release, to DuckDB's flags at each place.

    Args:
        name: The test's name.
        target: The library of @duckdb_python whose compiles are read.
        flags: A dict of PLACES: the place's flags, each on every compile,
            nothing else allowed beside the toolchain's own and `defines`.
        defines: A dict of PLACES: the definitions every compile carries,
            and the only ones it may.
        includes: The include folders every compile names, as `-I`
            patterns with one `*`.
        never: A dict of PLACES: what no compile may carry, exact or
            patterns with one `*`, Clang's way.
        **kwargs: Common test attributes.
    """
    sq_args_test(
        name = name,
        size = "small",
        compile = COMPILE_ALLOWED + sq_duckdb_by_place(name + "'s flags", flags),
        defines = sq_duckdb_by_place(name + "'s definitions", defines),
        in_release = True,
        must = sq_duckdb_by_place(name + "'s required arguments", {
            place: flags[place] + [_spelled(place, i) for i in includes] + [
                _spelled(place, "-D" + d)
                for d in defines[place]
            ]
            for place in PLACES
        }),
        never = sq_duckdb_by_place(name + "'s refused arguments", {
            place: [_spelled(place, n) for n in never.get(place, [])]
            for place in PLACES
        }),
        target = target,
        **kwargs
    )

def sq_flags_and(flags, extra):
    """Return each place's `flags` (a dict of PLACES) with `extra`'s after them, where it has the place."""
    return {p: flags[p] + extra.get(p, []) for p in PLACES}

def sq_on_linux(defines, linux):
    """Return a dict of PLACES: `defines` at every place, and `linux` after them on Linux's two."""
    return {p: defines + (linux if p.startswith("linux_") else []) for p in PLACES}
