"""One Bazel target a Python test file (docs/specs/bazel.md §6.7;
docs/plans/archived/2026-12-04-bazel-part-3-python-tests-and-wheel.md, "Settled before
this plan").

Each test file is a `py_test` of Bazel's own Python, run by our main
(engine/bazel/pytest_main.py) from a copy of what it declares
(engine/bazel/tree.bzl), with the lock's packages (`//tests:requirements`)
and the tests' tools (`@sq_test_tools`).

- `SQ_SUITE`: what every test reads, whatever its file: pyproject.toml (the
  pytest settings), validation's modules, the suite's own files under tests/
  and the locked tools' files. None of them is a file of engine/.
- `sq_pytest(name, src, ...)`: the target `<name>` of the test file `src`,
  run with the marks `not slow`, and `<name>_slow`, its slow tier, when
  `slow`. Each runs on Python 3.12, the default, by change; for each other
  version of `python_versions` it has a twin, `<name>_py313` and
  `<name>_slow_py313`, on that version and in the full tier, from the same
  copy. A file whose every test is slow is `slow_only`: `<name>_slow`
  alone, since a target that runs no test fails, and a `not slow` target of
  it would run none; its main fails on a test not marked slow, which no tier
  would then run.
- `sq_pytest_files(files, not_ported, options = {})`: one `sq_pytest` a file
  of `options`, named as the file without `.py`; a file of `not_ported` gets
  none, and loading fails when a file of `files` is in neither.
"""

load("@rules_python//python:py_test.bzl", "py_test")
load("//engine/bazel/python:package.bzl", "SQ_DEFAULT_PYTHON", "SQ_PYTHON_VERSIONS")
load(":tree.bzl", "sq_tree")

SQ_SUITE = [
    "//:pyproject",
    "//tests:suite",
    "//tools:locked",
    "//validation:sources",
]

_MAIN = "//engine/bazel:pytest_main.py"

_TOOLS = "@sq_test_tools//:bin"
_TOOLS_PROGRAM = "@sq_test_tools//:bin/just"
_TOOLS_BIN = "@sq_test_tools//:tools_bin"
_IDENTITY = "@sq_test_tools//:identity"
_GITCONFIG = "//tests:bazel.gitconfig"

# The default's targets set no python_version: py_test's transition would
# set the Starlark setting, and a test that changes one is built in a folder
# of its own.
_DEFAULT_PYTHON = SQ_DEFAULT_PYTHON

def _quoted(id):
    """Return an id quoted, as Bazel splits args as a shell does."""
    if "'" in id:
        fail("The id {} holds a ' that its quotes cannot.\nFix: name a test whose id has none".format(id))
    return "'{}'".format(id)

def _ids(kind, src, reasons):
    """Return the ids of `reasons` under the package, failing on an empty reason."""
    ids = []
    for id, reason in reasons.items():
        if not reason.strip():
            fail(("{} of {} names {} with no reason.\n" +
                  "Fix: say why, in a reason Tomas reads in the index plan").format(kind, src, id))
        if not id.startswith(src + "::"):
            fail(("{} of {} names {}, not a test of {}.\n" +
                  "Fix: name it <file>::<test>, with its parameters, as {}::<test>").format(kind, src, id, src, src))
        ids.append(native.package_name() + "/" + id)
    return ids

def sq_pytest(
        name,
        src,
        data = [],
        deps = [],
        tree = False,
        external = False,
        imports_sqlearn = False,
        slow = False,
        slow_only = False,
        exclusive = False,
        writable = False,
        allowed_skips = {},
        deselect = {},
        placed = {},
        python_versions = SQ_PYTHON_VERSIONS,
        size = "medium"):
    """One test file, run by pytest from a copy of what it declares.

    Args:
        name: The target's name; `<name>_slow` is its slow tier.
        src: The test file, in this package.
        data: What the test reads beyond SQ_SUITE, each at its place.
        deps: Python libraries the test imports beyond the lock's packages.
        tree: Run from the checkout, not a copy, for a test that reads the
            working tree itself (the installed tools, git's state): `data`
            names what it reads, and the tools' identity is among its inputs.
        external: Tag it `external`, so it runs every time: for a test whose
            reads cannot be named more narrowly than the repository.
        imports_sqlearn: The test imports sqlearn or duckdb: Bazel's module
            and site folder are its inputs.
        slow: The file has tests marked slow: `<name>_slow` runs them, in the
            full tier.
        slow_only: Every test of the file is marked slow: `<name>_slow` alone
            is made, in the full tier, and no `<name>`, which would run no
            test (a target that runs none fails); a test not marked slow
            fails it.
        exclusive: The test runs alone (`serial` today).
        writable: The test writes under the repository's root: the main runs
            it from a copy of the copy in TEST_TMPDIR (never with tree).
        allowed_skips: `<file>::<test>` (with its parameters) to the reason it
            may skip; a listed test that runs fails the target.
        deselect: `<file>::<test>` to the reason it is not run.
        placed: A label of one file or folder to a place of its own in the
            copy (engine/bazel/tree.bzl).
        python_versions: The Pythons it runs on, 3.12 among them: 3.12's
            targets by change, each other's, `<name>_py313` (and
            `<name>_slow_py313`), in the full tier.
        size: Bazel's size of `<name>`.
    """
    if tree and placed:
        fail("{}: placed is for a copy, and tree = True runs from the checkout.\nFix: drop one".format(name))
    if slow and slow_only:
        fail("{}: slow_only makes the slow tier alone, and slow a twin beside <name>.\nFix: drop one".format(name))
    if tree and writable:
        fail(("{}: writable copies the copy, and tree = True runs from the checkout, " +
              "which a test may not write.\nFix: drop tree, declaring what the test " +
              "reads, or drop writable").format(name))
    unknown = [v for v in python_versions if v not in SQ_PYTHON_VERSIONS]
    if unknown or _DEFAULT_PYTHON not in python_versions:
        fail(("{}: python_versions is {}; each must be one of {}, {} among them.\n" +
              "Fix: name the versions MODULE.bazel gives a toolchain and a hub").format(
            name,
            python_versions,
            SQ_PYTHON_VERSIONS,
            _DEFAULT_PYTHON,
        ))
    place = native.package_name() + "/" + src
    skips = _ids("allowed_skips", src, allowed_skips)
    deselected = _ids("deselect", src, deselect)

    if tree:
        root = "tree"
        # The tools' identity is among every target's data (below).
        files = SQ_SUITE + data + [src]
    else:
        sq_tree(
            name = name + "_tree",
            srcs = [src] + SQ_SUITE + data,
            placed = placed,
            testonly = True,
        )
        root = "$(rootpath :{}_tree)".format(name)
        files = [":{}_tree".format(name)]

    args = [
        "--root",
        root,
        "--file",
        place,
        "--tools",
        "$(rootpath {})".format(_TOOLS_PROGRAM),
        "--tools-bin",
        "$(rootpath {})".format(_TOOLS_BIN),
        "--gitconfig",
        "$(rootpath {})".format(_GITCONFIG),
    ]
    if writable:
        args.append("--writable")
    if slow:
        args.append("--slow-twin")
    for id in skips:
        args.extend(["--allowed-skip", _quoted(id)])
    for id in deselected:
        args.extend(["--deselect", _quoted(id)])

    tags = []
    if external:
        tags.append("external")
    if exclusive:
        tags.append("exclusive")

    common = dict(
        srcs = [_MAIN],
        main = _MAIN,
        data = files + [_TOOLS, _TOOLS_PROGRAM, _TOOLS_BIN, _IDENTITY, _GITCONFIG],
        deps = ["//tests:requirements"] + deps + (
            ["//engine/module:site_lib"] if imports_sqlearn else []
        ),
        # No __init__.py is made: the tests import by the copy's own layout.
        legacy_create_init = 0,
    )
    for version in python_versions:
        # uv runs the test's Python on every version, the default's too:
        # from a copy, its search for .python-version climbs into Bazel's
        # execution root and reads what lies there, never the copy's own.
        uv = ["--uv-python", version]
        if version == _DEFAULT_PYTHON:
            suffix = ""
            on = {}
            tier = []
        else:
            suffix = "_py" + version.replace(".", "")
            on = {"python_version": version}
            tier = ["full"]
        if not slow_only:
            py_test(
                name = name + suffix,
                # Bazel splits args as a shell does: the quotes keep the marks one.
                args = args + uv + ["--marks", "'not slow'"],
                size = size,
                tags = tags + tier,
                **(common | on)
            )
        if slow or slow_only:
            py_test(
                name = name + "_slow" + suffix,
                args = args + uv + ["--marks", "slow"],
                size = "large",
                timeout = "long",
                tags = tags + ["full"],
                **(common | on)
            )

def sq_pytest_files(files, not_ported, options = {}):
    """One sq_pytest a ported test file, named as the file without `.py`.

    Every file of `files` is in `options` or in `not_ported`, so a new test
    file is never left without a target unseen.

    Args:
        files: The package's test files, `glob(["test_*.py"])`.
        not_ported: A file to its fate and reason, as `"D: the scratch CMake
            engine of _ctest"`: it gets no target.
        options: A ported file to the arguments of its sq_pytest (`{}` for
            none).
    """
    missing = [file for file in not_ported if file not in files]
    if missing:
        fail(("not_ported names {}, not a test file of {}.\n" +
              "Fix: take it out of not_ported").format(", ".join(missing), native.package_name()))
    for file, why in not_ported.items():
        if not why.strip():
            fail("not_ported gives {} no fate.\nFix: say its fate and why, as \"D: ...\"".format(file))
    unknown = [file for file in options if file not in files or file in not_ported]
    if unknown:
        fail(("options names {}, not a test file ported in {}.\n" +
              "Fix: take it out of options").format(", ".join(unknown), native.package_name()))
    neither = [file for file in files if file not in options and file not in not_ported]
    if neither:
        fail(("{} in {} is named nowhere: neither ported (options) nor not ported.\n" +
              "Fix: give it its arguments in options ({{}} for none), or its fate in " +
              "not_ported").format(", ".join(neither), native.package_name()))
    for file in files:
        if file in not_ported:
            continue
        if not file.endswith(".py"):
            fail("{} is not a Python file.\nFix: name test files test_*.py".format(file))
        sq_pytest(
            name = file.removesuffix(".py"),
            src = file,
            **options.get(file, {})
        )
