"""sq_coverage_test: the coverage gate of our C++ under Bazel
(docs/specs/bazel.md, §6.9), Bazel's form of the C++ half of
`just test local coverage`.

The flavour coverage compiles our sources and programs with Clang's
source-based coverage (engine/bazel/flags.bzl). The test runs
validation/_coverage.py on the programs it is given, each with its
arguments (`--run`), their profiles in TEST_TMPDIR, then merges them with the
locked llvm-profdata and gates llvm-cov's report of engine/src outside
bindings/ as CMake's gate does: at least 95 % of the lines, and no `.cpp` of
engine/src that no program compiles. It fails as `_coverage.py` fails: a
program failing, no profile written ("nothing was measured"), a report of no
file, a source unmeasured, or the lines below the floor.

The sources it reads are every group's `:<group>_sources` (engine/bazel/
group.bzl), found as the subpackages of engine/src/ but bindings/, and
whatever `.cpp` or `.hpp` lies under engine/src/ outside any package: a new
source is read wherever it is put, compiled or not.

`bazel coverage` was tried first (task 10 of part 5) and not kept: its
totals were not CMake's gate's (its lcov counted no header line, and the
crash group's children went unmeasured), and it put the coverage flags on
the module's release objects too, failing their args tests; the task's
report has every number.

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

# The folder of engine/src/ the report leaves out (_coverage.py's
# -ignore-filename-regex): built in the wheel alone, and run from Python.
_LEFT_OUT = "bindings"

def sq_coverage_sources():
    """Return the labels of every source the gate reads under engine/src/.

    Called from engine/BUILD.bazel: each subpackage of src/ but bindings/
    gives its `:<group>_sources`, and the files under src/ outside any
    subpackage are globbed here.

    Returns:
        A list of labels and files.
    """
    groups = [
        p.removeprefix("src/")
        for p in native.subpackages(include = ["src/*"], allow_empty = True)
        if p != "src/" + _LEFT_OUT
    ]
    loose = native.glob(
        ["src/**/*.cpp", "src/**/*.hpp"],
        exclude = ["src/{}/**".format(_LEFT_OUT)],
        allow_empty = True,
    )
    return loose + ["//engine/src/{}:{}_sources".format(g, g) for g in groups]

def sq_coverage_test(name, runs, sources, **kwargs):
    """A test, `:<name>`, that runs `runs` under coverage and gates their report.

    Args:
        name: The test's name.
        runs: A program of ours to the labels of the files it is run on,
            each on its command line after it: the group test programs
            (none) and the replays (their kept corpus), as CTest's tests of
            CMake's coverage preset.
        sources: What the report reads under engine/src
            (sq_coverage_sources()).
        **kwargs: The py_test's other attributes.
    """
    args = ["--llvm", "$(rootpath {})".format(_COV)]
    data = [_COV, _PROFDATA] + sources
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
