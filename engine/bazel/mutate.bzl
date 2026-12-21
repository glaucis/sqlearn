"""sq_mutate_test: mutation testing of our C++ with Mull under Bazel
(docs/specs/bazel.md, §6.9), Bazel's form of `just test local mutate`.

The flavour mutate compiles our sources with Mull's plugin (@sq_mull), every
mutant of engine/mull.yml's paths built into the objects, each off until
mull-runner turns it on (engine/bazel/flags.bzl, _MULL_PLUGIN). The test runs
validation/_mutate.py on the test programs it is given, by path
(`--programs`), with mull-runner and mull-reporter from @sq_mull and
MULL_CONFIG the declared engine/mull.yml, judging the mutants and entries
under its `scope` (`--scope`); it fails as `_mutate.py` fails: a survivor
mull.yml gives no reason for, an entry whose mutant no longer survives, a
report of no mutant at all (the plugin not on the line, no mull.yml found,
or its paths matching nothing), or Mull itself failing. Mull's report is
kept in the test's outputs (bazel-testlogs/<test>/test.outputs/).

Built in mutate alone (`--config=llvm --config=mutate`, macOS's), and
tagged `full`: the full tier runs it, never the by-change tier. Every mutant
runs each time (the programs share a cache made empty for the run), so its
result never enters Bazel's caches either (`no-cache`).
"""

load("@rules_python//python:py_test.bzl", "py_test")

_MUTATE = Label("//validation:_mutate.py")

# mutate alone: its objects carry the mutants; elsewhere the test is
# incompatible.
_IN_MUTATE = select({
    Label("//engine:flavor_mutate"): [],
    "//conditions:default": [Label("@platforms//:incompatible")],
})

def sq_mutate_test(name, programs, scope, passes = {}, size = "medium", timeout = "moderate", tags = [], **kwargs):
    """A test, `:<name>`, that runs Mull on `programs` and judges the survivors.

    Args:
        name: The test's name.
        programs: The test programs Mull runs, in order, sharing one cache
            of results: the cheap ones first, so a slow one runs only the
            mutants they left alive (validation/_mutate.py).
        scope: The folders under engine/ whose mutants this test runs and
            whose mutants and engine/mull.yml entries it judges (`--scope`):
            a program carries the mutants of every group it links, which
            another test judges.
        passes: For a program of `programs`, its Catch2 test specs, one run
            each in order (`<path>::<spec>`): its quick tests first, its
            slow ones on the mutants they left alive.
        size: The py_test's size.
        timeout: The py_test's timeout.
        tags: Tags beside `full` and `no-cache`.
        **kwargs: The py_test's other attributes.
    """
    py_test(
        name = name,
        srcs = [_MUTATE],
        main = _MUTATE,
        args = [
            "$(rootpath @sq_mull//:runner)",
            "--scope",
        ] + scope + [
            "--programs",
        ] + [
            "$(rootpath {})".format(p) + spec
            for p in programs
            for spec in (["::" + one for one in passes[p]] if p in passes else [""])
        ],
        data = programs + [
            Label("@sq_mull//:reporter"),
            Label("@sq_mull//:runner"),
            Label("//engine:mull.yml"),
        ],
        deps = [Label("//validation:lib")],
        size = size,
        timeout = timeout,
        tags = [
            "full",
            "no-cache",
        ] + tags,
        target_compatible_with = _IN_MUTATE,
        **kwargs
    )
