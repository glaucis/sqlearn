"""sq_validate_test: one validation runner as a Bazel test (ADR 0016;
docs/specs/bazel.md §6.8).

The runners of validation/__main__.py's RUNNERS each have one, in
validation/BUILD.bazel (tests/validation/test___main__.py holds that), and
`bazel run //validation:results -- <area> ...` copies a passed run's files
into the tree (engine/bazel/validate_main.py).
"""

load("@rules_python//python:py_test.bzl", "py_test")
load(":checks.bzl", "sq_before_checks")
load(":platforms.bzl", "sq_check_compatibility", "sq_on_our_platforms")
load(":tree.bzl", "sq_tree")

_MAIN = "//engine/bazel:validate_main.py"

# What a runner imports beyond validation/ and the module: the canonical
# values' mpmath, numpy, pandas, and scikit-learn, whose version the
# results' environment names (_cases.environment).
_RUNNER_PACKAGES = sq_on_our_platforms([
    "@sqlearn_pypi//mpmath",
    "@sqlearn_pypi//numpy",
    "@sqlearn_pypi//pandas",
    "@sqlearn_pypi//scikit_learn",
])

def sq_validate_test(name, runner, data = [], size = "medium"):
    """One validation runner of __main__.RUNNERS as a test (ADR 0016).

    It runs `python -m validation --out "$TEST_UNDECLARED_OUTPUTS_DIR"
    <runner>` from a copy (engine/bazel/validate_main.py), and fails on a
    failed case. By change: it imports the module, so a C++ change reruns
    it. `bazel run //validation:results -- <area>` copies its last passed
    outputs into the tree.

    Call it with `name` and `runner` as keywords:
    tests/validation/test___main__.py's one-target-a-runner case reads the
    two from each call in validation/BUILD.bazel.

    Args:
        name: `validate_<area>_test`, the area the runner's name without
            `validate_`.
        runner: The runner's module, as RUNNERS names it.
        data: Files of validation/ beyond its modules the runner reads (a
            committed reference file), copied at their places.
        size: Bazel's size of the test, its timeout the size's own.
    """
    sq_before_checks("sq_validate_test", name)

    # The copy it runs from: validation/'s modules, nothing else of the
    # checkout (engine/bazel/tree.bzl).
    sq_tree(
        name = name + "_tree",
        srcs = ["//validation:sources"] + data,
        testonly = True,
    )
    py_test(
        name = name,
        srcs = [_MAIN],
        main = _MAIN,
        args = [
            "test",
            "--tree",
            "$(rootpath :{}_tree)".format(name),
            runner,
        ],
        data = [":" + name + "_tree"],
        deps = ["//engine/module:site_lib"] + _RUNNER_PACKAGES,
        legacy_create_init = 0,
        size = size,
        tags = [
            "check",
            "check_validate",
            "validate",
        ],
        # No check runs on Windows (ruling 9 of part 8a's plan), nor do the
        # runners (ruling 10).
        target_compatible_with = sq_check_compatibility(),
    )
