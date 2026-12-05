"""sq_mutate_test: mutation testing of our C++ with Mull under Bazel
(docs/specs/bazel.md, §6.9), Bazel's form of `just test local mutate`.

The flavour mutate compiles our sources with Mull's plugin (@sq_mull), every
mutant of engine/mull.yml's paths built into the objects, each off until
mull-runner turns it on (engine/bazel/flags.bzl, _MULL_PLUGIN). The test runs
validation/_mutate.py on the group programs it is given, by path
(`--programs`), with mull-runner and mull-reporter from @sq_mull and
MULL_CONFIG the declared engine/mull.yml; it fails as `_mutate.py` fails: a
survivor mull.yml gives no reason for, an entry whose mutant no longer
survives, a report of no mutant at all (the plugin not on the line, no
mull.yml found, or its paths matching nothing), or Mull itself failing.
Mull's report is kept in the test's outputs
(bazel-testlogs/<test>/test.outputs/).

Built in mutate alone (`--config=llvm --config=mutate`, macOS's), and
tagged `full`: the full tier runs it, never the by-change tier. Every mutant
runs each time (`--no-cache`, as the old command), so its result never
enters Bazel's caches either (`no-cache`).
"""

load("@rules_python//python:py_test.bzl", "py_test")

_MUTATE = Label("//validation:_mutate.py")

# mutate alone: its objects carry the mutants; elsewhere the test is
# incompatible.
_IN_MUTATE = select({
    Label("//engine:flavor_mutate"): [],
    "//conditions:default": [Label("@platforms//:incompatible")],
})

def sq_mutate_test(name, programs, **kwargs):
    """A test, `:<name>`, that runs Mull on `programs` and judges the survivors.

    Args:
        name: The test's name.
        programs: The group test programs Mull runs, as CMake's PROGRAMS
            (validation/_mutate.py): test_core and test_raw.
        **kwargs: The py_test's other attributes.
    """
    py_test(
        name = name,
        srcs = [_MUTATE],
        main = _MUTATE,
        args = [
            "$(rootpath @sq_mull//:runner)",
            "--programs",
        ] + ["$(rootpath {})".format(p) for p in programs],
        data = programs + [
            Label("@sq_mull//:reporter"),
            Label("@sq_mull//:runner"),
            Label("//engine:mull.yml"),
        ],
        deps = [Label("//validation:lib")],
        # About a minute on this Mac (528 mutants); CMake's runner had no
        # bound of its own.
        size = "medium",
        timeout = "moderate",
        tags = [
            "full",
            "no-cache",
        ],
        target_compatible_with = _IN_MUTATE,
        **kwargs
    )
