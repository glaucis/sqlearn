"""sq_coverage_test: the coverage gate of our C++ under Bazel
(docs/specs/bazel.md, §6.9), Bazel's form of the C++ half of
`just test local coverage`.

The flavour coverage compiles our sources and programs with Clang's
source-based coverage (engine/bazel/flags.bzl). The test runs
validation/_coverage.py on the programs it is given, each with its
arguments (`--run`), their profiles in TEST_TMPDIR, then merges them with the
locked llvm-profdata and gates llvm-cov's report of engine/src outside
bindings/: at least 95 % of the lines, and no `.cpp` of
engine/src that no program compiles. It fails as `_coverage.py` fails: a
program failing, no profile written ("nothing was measured"), a report of no
file, a source unmeasured, or the lines below the floor.

The groups are the subpackages of engine/src/ but bindings/ and expr/,
which no coverage program runs (expr's program links DuckDB, whose
libraries the locked LLVM does not build on macOS): each gives
its test program, `:test_<group>`, run with no argument, and its sources,
`:<group>_sources` (engine/bazel/group.bzl); whatever `.cpp` or `.hpp` lies
under engine/src/ outside any package is read too. So a new group is
measured, and a new source read wherever it is put, compiled or not. The
replays and their corpora are named by hand (engine/BUILD.bazel).

llvm-cov names a group's header by the `_virtual_includes` folder Bazel
compiled it from; `_coverage.py` maps those folders back to engine/src/
(`-path-equivalence`), so the totals count the headers under their source
paths, while the printed table still shows Bazel's `_virtual_includes`
names for them.

`bazel coverage` was tried first (task 10 of part 5) and not kept: its
totals were not the old CMake gate's (its lcov counted no header line, and the
crash group's children went unmeasured), and it put the coverage flags on
the module's release objects too, failing their args tests; the index plan
(docs/plans/2026-12-03-bazel.md, "Part 5b, as built") has every number.

Built in coverage alone (`--config=llvm --config=coverage`, macOS's), and
tagged `full`: the full tier runs it, never the by-change tier. It reruns
every program each time (`no-cache`), as the old command did.
"""

load("@rules_python//python:py_test.bzl", "py_test")

_COVERAGE = Label("//validation:_coverage.py")
_COV = Label("@sq_locked_llvm//:cov")
_PROFDATA = Label("@sq_locked_llvm//:profdata")

# coverage alone, on macOS: its programs carry the instrumentation;
# elsewhere the test is incompatible.
_IN_COVERAGE = ["@platforms//os:macos"] + select({
    Label("//engine:flavor_coverage"): [],
    "//conditions:default": [Label("@platforms//:incompatible")],
})

# The folders of engine/src/ the report leaves out (_coverage.py's LEFT_OUT
# and -ignore-filename-regex): the bindings, built in the wheel alone and
# run from Python, and the compositor, expression, hand-over, query, session, step and
# built-in steps' libraries, whose test programs link DuckDB, not built in the
# coverage flavour (engine/bazel/duckdb/library.bzl).
_LEFT_OUT = ["bindings", "compose", "expr", "feed", "query", "session", "step", "steps"]

def _groups():
    """Return the groups: the subpackages of src/ but those left out, by name."""
    return [
        p.removeprefix("src/")
        for p in native.subpackages(include = ["src/*"], allow_empty = True)
        if p.removeprefix("src/") not in _LEFT_OUT
    ]

def _sources():
    """Return every source the gate reads under engine/src/.

    Each group's `:<group>_sources`, and the files under src/ outside any
    subpackage, globbed here.
    """
    loose = native.glob(
        ["src/**/*.cpp", "src/**/*.hpp"],
        exclude = ["src/{}/**".format(folder) for folder in _LEFT_OUT],
        allow_empty = True,
    )
    return loose + ["//engine/src/{}:{}_sources".format(g, g) for g in _groups()]

def sq_coverage_test(name, replays, **kwargs):
    """A test, `:<name>`, that runs the groups' programs and `replays` under coverage and gates their report.

    Called from engine/BUILD.bazel, whose subpackages under src/ are the
    groups.

    Args:
        name: The test's name.
        replays: A replay program to the labels of the files it is run on,
            each on its command line after it (its kept corpus), as the
            replay tests run it (engine/fuzz/BUILD.bazel).
        **kwargs: The py_test's other attributes.
    """
    runs = {"//engine/src/{}:test_{}".format(g, g): [] for g in _groups()} | replays
    args = ["--llvm", "$(rootpath {})".format(_COV)]
    data = [_COV, _PROFDATA] + _sources()
    for program, files in runs.items():
        args += ["--run", "$(rootpath {})".format(program)]
        args += ["$(rootpaths {})".format(f) for f in files]
        data += [program] + files
    py_test(
        name = name,
        srcs = [_COVERAGE],
        main = _COVERAGE,
        args = args,
        data = data,
        deps = [Label("//validation:lib")],
        # About 5 s on this Mac, most of it gram's tests at -O0.
        size = "small",
        timeout = "moderate",
        tags = [
            "full",
            "no-cache",
        ],
        target_compatible_with = _IN_COVERAGE,
        **kwargs
    )
