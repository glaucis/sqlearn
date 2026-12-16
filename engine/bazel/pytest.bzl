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
  copy, never on Windows (`sq_python_compatibility`). A file whose every
  test is slow is `slow_only`: `<name>_slow` alone, since a target that runs
  no test fails, and a `not slow` target of it would run none; its main
  fails on a test not marked slow, which no tier would then run.
- `sq_skip_arguments(skips_on, allowed_skips = {}, prefix = "")`: a
  target's `skips_on` (`{"linux": {id: reason}, "macos": {id: reason},
  "windows": {id: reason}}`, the skips of one system alone) as each
  system's `--allowed-skip` arguments, `{"linux": [...], "macos": [...],
  "windows": [...]}`, which sq_pytest hands to one select (`sq_by_place`).
  A pure function, so its refusals are tested as data: an empty reason, a
  system it does not know, an id under both linux and macos, or under one
  system and in `allowed_skips`.
- `SQ_WINDOWS_SKIPPED` and `SQ_WINDOWS_NOT_BUILT`: the test files whose
  targets are incompatible on Windows (part 8's ruling 18): the first, the
  one list of them, the folders of the Mac's and Linux's tooling; the
  second, each with its reason, the files whose subject Windows does not
  build or run (ruling 10). `sq_pytest_files` refuses, at loading, a list
  that is not as it must be (`_windows_faults`): an entry of the first
  twice, a file of the second under the first, with no reason or not a
  test file under tests/, and a file of the second in its package that is
  not one of the package's ported test files.
- `sq_pytest_files(files, not_ported, options = {})`: one `sq_pytest` a file
  of `options`, named as the file without `.py`; a file of `not_ported` gets
  none, and loading fails when a file of `files` is in neither. It also
  gives the package's share of the Python coverage gate: `:coverage_tree`,
  one copy of every file its gate files declare; `:coverage_arguments`, their
  `--file`, `--slow-file` (a file with a slow twin), `--deselect`,
  `--allowed-skip` (macOS's skips_on among them) and `--writable`
  arguments, one a line; and `:coverage_deps`, what they import. A gate
  file is one whose 3.12 target runs by change from a copy: a `tree` file
  reads the checkout itself, which a copy cannot give, and a `slow_only`
  file has no by-change target (its one test is the full tier's
  larger-than-memory run).
- `sq_pytest_coverage_test(name, packages)`: the Python coverage gate
  (`//tests:coverage_test`, full, 3.12, macOS): every gate file of
  `packages` in one pytest under pytest-cov, from their copies merged into
  one root, then the slow tests of each `--slow-file` in a second pass into
  the same data, with `[tool.coverage.report]`'s floor judged after it. `bazel coverage` was tried
  for this (task 10 of part 5; the index plan's "Part 5b, as built") and
  not kept: it found no coverage at all, and
  failed every target that imports the module (its C++ coverage step wants
  gcov).
"""

load("@bazel_skylib//rules:write_file.bzl", "write_file")
load("@rules_python//python:py_library.bzl", "py_library")
load("@rules_python//python:py_test.bzl", "py_test")
load("@sq_msvc//:defs.bzl", "MSVC_ENV")
load("//engine/bazel/python:package.bzl", "SQ_DEFAULT_PYTHON", "SQ_PYTHON_VERSIONS", "sq_python_compatibility")
load(":platforms.bzl", "SQ_NOT_ON_WINDOWS", "sq_by_place", "sq_on_our_platforms")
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

# git among the tests' tools on Windows alone, whose system folders hold
# none (a git read in a test's copy finds it on the PATH there);
# macOS and Linux keep the system's.
SQ_TEST_GIT = sq_by_place(
    "the tests' git",
    linux_aarch64 = [],
    linux_x86_64 = [],
    macos_arm64 = [],
    windows_aarch64 = ["@sq_test_tools//:git"],
    windows_x86_64 = ["@sq_test_tools//:git"],
)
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

# The systems a skip may be of: macOS arm64, Linux on both its places, and
# Windows on both its places.
_SYSTEMS = ("linux", "macos", "windows")

# The tests of the Mac's and Linux's tooling, which no Windows job runs
# (docs/specs/windows.md §4.8; their tests assume a POSIX shell and tools):
# each folder's targets are incompatible on Windows, the one list of them
# since tests/conftest.py's skip of the old commands went (part 7's task 18).
SQ_WINDOWS_SKIPPED = (
    "tests/checks/",
    "tests/docs/",
    "tests/githooks/",
    "tests/validation/",
)

# The test files outside SQ_WINDOWS_SKIPPED whose targets are incompatible
# on Windows all the same, each with its reason: each would run no test
# there (every one of its tests skips on Windows, and a target that runs
# none fails, engine/bazel/pytest_main.py), since its subject is not built
# or run there (part 8's rulings 10 and 18).
SQ_WINDOWS_NOT_BUILT = {
    "tests/engine/test_crash_report.py": (
        "the crash report on a POSIX signal, every test of it skipped on " +
        "win32 today (none ran in run 46355408635); Windows' crash report, " +
        "read with MSVC's map, is stage 3 of #89"
    ),
    "tests/engine/test_gram_memory.py": (
        "sqlearn_gram, not built on Windows: the gram group needs BLAS, off " +
        "there as CMake's SQ_BLAS is (ruling 10); its test skips there today"
    ),
    "tests/engine/test_linalg_memory.py": (
        "sqlearn_eigh and the other linear algebra, not built on Windows: " +
        "the linalg group needs LAPACK, off there as CMake's SQ_LAPACK is " +
        "(ruling 10); its tests skip there today"
    ),
    "tests/library/test_change_datasets.py": (
        "the Arrow dataset's tests, which need pyarrow, which has no Windows " +
        "arm64 wheel; one list serves both Windows places, so Windows " +
        "x86-64 skips them too"
    ),
    "tests/library/test_inputs_arrow.py": (
        "the inputs that need pyarrow (Arrow and Polars objects, a pandas " +
        "Series), which " +
        "has no Windows arm64 wheel; one list serves both Windows places, " +
        "so Windows x86-64 skips them too"
    ),
}

def _on_windows(place):
    """Return whether the test file at `place` runs on Windows."""
    return not place.startswith(SQ_WINDOWS_SKIPPED) and place not in SQ_WINDOWS_NOT_BUILT

def _windows_faults(package, files):
    """Return each fault of the two Windows lists, as `fail` would say it.

    Args:
        package: The package being loaded, as `tests/engine`.
        files: Its ported test files.

    Returns:
        A list of messages, each with its Fix: line; empty when all is well.
    """
    found = []
    seen = {}
    for entry in SQ_WINDOWS_SKIPPED:
        if entry in seen and not seen[entry]:
            found.append("{} is twice in SQ_WINDOWS_SKIPPED.\nFix: name it once".format(entry))
        seen[entry] = entry in seen
    for file, reason in sorted(SQ_WINDOWS_NOT_BUILT.items()):
        if file.startswith(SQ_WINDOWS_SKIPPED):
            found.append(("{} is in SQ_WINDOWS_NOT_BUILT and under SQ_WINDOWS_SKIPPED.\n" +
                          "Fix: take it out of SQ_WINDOWS_NOT_BUILT").format(file))
        if not reason.strip():
            found.append(("{} is in SQ_WINDOWS_NOT_BUILT with no reason.\n" +
                          "Fix: say why its subject is not built on Windows").format(file))
        if not (file.startswith("tests/") and file.endswith(".py")):
            found.append(("{} in SQ_WINDOWS_NOT_BUILT is not a test file under tests/.\n" +
                          "Fix: name the file as tests/<path>.py").format(file))
        elif file.rpartition("/")[0] == package and file.rpartition("/")[2] not in files:
            found.append(("{} in SQ_WINDOWS_NOT_BUILT is no ported test file of {}.\n" +
                          "Fix: take it out, or name the file it became " +
                          "(engine/bazel/pytest.bzl)").format(file, package))
    return found

def sq_skip_arguments(skips_on, allowed_skips = {}, prefix = ""):
    """Return each system's `--allowed-skip` arguments of `skips_on`.

    Args:
        skips_on: A system of _SYSTEMS to `<file>::<test>` to the reason it
            may skip there alone.
        allowed_skips: The target's skips on every system, which no id of
            `skips_on` may repeat.
        prefix: Written before each id: the package, as `tests/checks/`.

    Returns:
        A dict of each system of _SYSTEMS to its arguments, `[]` for none.
    """
    unknown = [system for system in skips_on if system not in _SYSTEMS]
    if unknown:
        fail(("skips_on names {}, a system it does not know.\n" +
              "Fix: list a skip under one of {}").format(", ".join(unknown), ", ".join(_SYSTEMS)))
    for system, reasons in skips_on.items():
        for id, reason in reasons.items():
            if not reason.strip():
                fail(("skips_on[\"{}\"] names {} with no reason.\n" +
                      "Fix: say why it skips there, in the test's own skipif " +
                      "reason").format(system, id))
            if id in allowed_skips:
                fail(("skips_on[\"{}\"] names {}, under one system and in allowed_skips.\n" +
                      "Fix: list it in allowed_skips alone if it skips on every " +
                      "system, else in skips_on alone").format(system, id))
    both = [id for id in skips_on.get("linux", {}) if id in skips_on.get("macos", {})]
    if both:
        fail(("skips_on names {} under both linux and macos.\n" +
              "Fix: list a skip of every system in allowed_skips").format(", ".join(both)))
    arguments = {}
    for system in _SYSTEMS:
        arguments[system] = []
        for id in skips_on.get(system, {}):
            arguments[system].extend(["--allowed-skip", _quoted(prefix + id)])
    return arguments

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
        skips_on = {},
        deselect = {},
        placed = {},
        msvc = False,
        python_versions = SQ_PYTHON_VERSIONS,
        size = None,
        shard_count = None,
        tags = []):
    """One test file, run by pytest from a copy of what it declares.

    Args:
        name: The target's name; `<name>_slow` is its slow tier.
        src: The test file, in this package.
        data: What the test reads beyond SQ_SUITE, each at its place.
        deps: Python libraries the test imports beyond the lock's packages.
        tree: Run from the checkout, not a copy, for a test that reads the
            working tree itself (the installed tools, git's state): `data`
            names what it reads, and the tools' identity is among its inputs.
        external: Tag it `external`, so it runs every time, and `no-cache`,
            so its results never enter a cache: for a test whose reads
            cannot be named more narrowly than the repository.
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
        skips_on: `{"linux": {id: reason}, "macos": {id: reason},
            "windows": {id: reason}}`, the skips of one system alone
            (sq_skip_arguments), each as allowed_skips on that system and a
            skip not allowed elsewhere; `windows` only for a file Windows
            runs (neither SQ_WINDOWS_SKIPPED's nor SQ_WINDOWS_NOT_BUILT's).
        deselect: `<file>::<test>` to the reason it is not run.
        placed: A label of one file or folder to a place of its own in the
            copy (engine/bazel/tree.bzl).
        msvc: The test runs MSVC's tools (cl, and the CMake of its Visual
            Studio): on Windows the main puts @sq_msvc's environment
            (MSVC_ENV, vcvarsall.bat's) on the test's, never the runner's
            PATH; elsewhere it is empty, and the test takes its tools as
            every test does.
        python_versions: The Pythons it runs on, 3.12 among them: 3.12's
            targets by change, each other's, `<name>_py313` (and
            `<name>_slow_py313`), in the full tier.
        size: Bazel's size of `<name>` and of `<name>_slow`, each test's
            timeout the size's own; None, `<name>` is medium and its slow
            tier large.
        shard_count: Bazel's shards of `<name>` and of `<name>_slow`, run at
            once, each the tests whose place in collection order is its
            index modulo the count (engine/bazel/pytest_main.py); None, one.
            For a slow file, about one shard per 30 s of its time. The
            coverage gate still runs the file whole, once.
        tags: Tags of every target of the file, beside those made here: a
            `check_<type>` tag makes it that type of `just check`
            (validation/_bazel.py's SELECTIONS).
    """
    if tree and placed:
        fail("{}: placed is for a copy, and tree = True runs from the checkout.\nFix: drop one".format(name))
    if shard_count != None and (type(shard_count) != "int" or shard_count < 2):
        fail(("{}: shard_count is {}; it must be a whole number of 2 or more.\n" +
              "Fix: give 2 or more, or leave it out for one shard").format(name, shard_count))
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
    by_system = sq_skip_arguments(skips_on, allowed_skips, native.package_name() + "/")

    # The ids' shape alone: sq_skip_arguments has refused an empty reason,
    # and has written each id with its package.
    for system, reasons in skips_on.items():
        _ids("skips_on[\"{}\"]".format(system), src, reasons)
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

    system_skips = sq_by_place(
        "the skips of one system (skips_on)",
        macos_arm64 = by_system["macos"],
        linux_x86_64 = by_system["linux"],
        linux_aarch64 = by_system["linux"],
        windows_x86_64 = by_system["windows"],
        windows_aarch64 = by_system["windows"],
    )

    # The files of the Mac's and Linux's tooling, and those whose subject
    # Windows does not build, are not Windows' (ruling 18).
    windows = [] if _on_windows(place) else SQ_NOT_ON_WINDOWS
    if skips_on.get("windows") and not _on_windows(place):
        fail(("skips_on[\"windows\"] of {} names skips of a file not run on Windows " +
              "(SQ_WINDOWS_SKIPPED, SQ_WINDOWS_NOT_BUILT).\n" +
              "Fix: take them out, or the file out of those lists").format(place))

    tags = list(tags)
    if external:
        # no-cache: its results never enter the disk cache, which it would
        # grow on every run (part 5's two-run probe, bazel.yml's `changed`).
        tags.extend(["external", "no-cache"])
    if exclusive:
        tags.append("exclusive")

    common = dict(
        srcs = [_MAIN],
        main = _MAIN,
        data = files + [_TOOLS, _TOOLS_PROGRAM, _TOOLS_BIN, _IDENTITY, _GITCONFIG] + SQ_TEST_GIT,
        deps = ["//tests:requirements"] + deps + (
            ["//engine/module:site_lib"] if imports_sqlearn else []
        ),
        # No __init__.py is made: the tests import by the copy's own layout.
        legacy_create_init = 0,
        # MSVC's environment, empty but on Windows, which the main puts on
        # the test's (SQ_MSVC_PATH first on PATH).
        env = {"SQ_MSVC_" + key: value for key, value in MSVC_ENV.items()} if msvc else {},
        shard_count = shard_count,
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

        # Windows' tests run on 3.12 alone (ruling 10 of part 8a's plan):
        # the other versions' twins are incompatible there.
        on = on | {"target_compatible_with": sq_python_compatibility(version) + windows}
        if not slow_only:
            py_test(
                name = name + suffix,
                # Bazel splits args as a shell does: the quotes keep the marks one.
                args = args + uv + ["--marks", "'not slow'"] + system_skips,
                size = size or "medium",
                tags = tags + tier,
                **(common | on)
            )
        if slow or slow_only:
            py_test(
                name = name + "_slow" + suffix,
                args = args + uv + ["--marks", "slow"] + system_skips,
                # A slow tier is large unless given a size; its timeout is
                # the size's own (large's long), as `<name>`'s is.
                size = size or "large",
                tags = tags + ["full"],
                **(common | on)
            )

def sq_pytest_files(files, not_ported = {}, options = {}):
    """One sq_pytest a ported test file, named as the file without `.py`.

    Every file of `files` is in `options` or in `not_ported`, so a new test
    file is never left without a target unseen.

    Args:
        files: The package's test files, `glob(["test_*.py"])`.
        not_ported: A file to its fate and reason, as `"R: the SQL tests
            under CTest"`: it gets no target (none by default).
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

    # The Windows lists, and the package's files of SQ_WINDOWS_NOT_BUILT
    # among its ported files, so a renamed or deleted file is not left named.
    faults = _windows_faults(native.package_name(), [f for f in files if f not in not_ported])
    if faults:
        fail("\n\n".join(faults))
    gate = []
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
        opts = options.get(file, {})
        if not opts.get("tree", False) and not opts.get("slow_only", False):
            gate.append((file, opts))
    _coverage_share(gate)

def _coverage_share(gate):
    """The package's share of the Python coverage gate, from its gate files.

    Args:
        gate: Each gate file of the package with its sq_pytest arguments.
    """
    package = native.package_name()
    srcs = {}
    placed = {}
    arguments = []
    deps = []
    writable = False
    for file, opts in gate:
        data = opts.get("data", [])
        if type(data) != "list":
            fail(("{}'s data is not a list, which the coverage gate's copy reads.\n" +
                  "Fix: give it as a list of labels").format(file))
        for label in [file] + SQ_SUITE + data:
            srcs[str(native.package_relative_label(label))] = True
        for label, place in opts.get("placed", {}).items():
            placed[str(native.package_relative_label(label))] = place
        arguments.extend(["--file", package + "/" + file])
        if opts.get("slow", False):
            # Its slow tests, which its `_slow` target runs on 3.12, in the
            # gate's second pass, as the old gate's slow pass.
            arguments.extend(["--slow-file", package + "/" + file])
        for id in _ids("deselect", file, opts.get("deselect", {})):
            arguments.extend(["--deselect", id])
        allowed = _ids("allowed_skips", file, opts.get("allowed_skips", {}))
        allowed += [package + "/" + id for id in opts.get("skips_on", {}).get("macos", {})]
        for id in allowed:
            arguments.extend(["--allowed-skip", id])
        writable = writable or opts.get("writable", False)
        if opts.get("deps"):
            name = file.removesuffix(".py") + "_coverage_deps"
            py_library(
                name = name,
                deps = opts["deps"],
                testonly = True,
                visibility = ["//visibility:private"],
            )
            deps.append(":" + name)
        if opts.get("imports_sqlearn", False):
            deps.append("//engine/module:site_lib")
    if writable:
        arguments.append("--writable")
    sq_tree(
        name = "coverage_tree",
        srcs = sorted(srcs),
        placed = placed,
        testonly = True,
        visibility = ["//tests:__pkg__"],
    )
    write_file(
        name = "coverage_arguments",
        out = "coverage_arguments.txt",
        content = arguments + [""],
        testonly = True,
        visibility = ["//tests:__pkg__"],
    )
    py_library(
        name = "coverage_deps",
        deps = {d: True for d in deps}.keys(),
        testonly = True,
        visibility = ["//tests:__pkg__"],
    )

_COVERAGE_PACKAGES = [
    "@sqlearn_pypi//coverage",
    "@sqlearn_pypi//pytest_cov",
]

def sq_pytest_coverage_test(name, packages):
    """The Python coverage gate: every gate file of `packages` in one pytest.

    Args:
        name: The test's name.
        packages: The packages of test files, each with sq_pytest_files'
            share of the gate (`:coverage_tree`, `:coverage_arguments`,
            `:coverage_deps`).
    """
    args = []
    data = []
    deps = []
    for package in packages:
        tree = "{}:coverage_tree".format(package)
        listed = "{}:coverage_arguments".format(package)
        args.extend(["--root", "$(rootpath {})".format(tree), "@$(rootpath {})".format(listed)])
        data.extend([tree, listed])
        deps.append("{}:coverage_deps".format(package))
    py_test(
        name = name,
        srcs = [_MAIN],
        main = _MAIN,
        args = args + [
            "--tools",
            "$(rootpath {})".format(_TOOLS_PROGRAM),
            "--tools-bin",
            "$(rootpath {})".format(_TOOLS_BIN),
            "--gitconfig",
            "$(rootpath {})".format(_GITCONFIG),
            "--uv-python",
            _DEFAULT_PYTHON,
            "--marks",
            "'not slow'",
            # The first pass's slow tests run in the second (--slow-file).
            "--slow-twin",
            "--coverage",
        ],
        data = data + [_TOOLS, _TOOLS_PROGRAM, _TOOLS_BIN, _IDENTITY, _GITCONFIG],
        deps = ["//tests:requirements"] + deps + sq_on_our_platforms(_COVERAGE_PACKAGES),
        legacy_create_init = 0,
        # Every gate file's tests in one run, one after another: several
        # minutes on this Mac.
        size = "large",
        tags = [
            "full",
            "no-cache",
        ],
        target_compatible_with = ["@platforms//os:macos"],
    )
