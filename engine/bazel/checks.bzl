"""sq_checks: format, lint, spelling and docstrings, one test a kind a
directory; sq_check: one test of a check of the whole repository (typing,
devdata, the workflows) (docs/specs/bazel.md §6.8;
docs/plans/archived/2026-12-05-bazel-part-6a-the-checks-of-each-file.md, "The grain").

- `sq_checks(exclude = {})`: for each directory of the package's files (a
  glob of the package, `**`, less `exclude`, a dictionary of a glob pattern to
  the reason its files are left out), the tests `format_<dir>`, `lint_<dir>`
  and `spelling_<dir>` where it holds files of the kind; the package's own
  folder's are `format`, `lint` and `spelling`. `<dir>` is the folder under
  the package, each `/` a `_`. Each is a `py_test` of
  engine/bazel/check_main.py, run from an `sq_tree` copy of the directory's
  files of the kind and the settings their tools read, tagged `check` and
  `check_<kind>`, so `--test_tag_filters=check_format` runs every format
  test. It also makes `:checked_files`, every file it takes, and
  `:excluded_files`, every file `exclude` leaves out, each with the same
  filegroup of every package directly below it, for //:checks_cover_test;
  and `:python_files`, its Python files and those of the packages below,
  which //:typing_test declares; `:checked_bazel_files`, its Bazel files
  and those below, which //engine/bazel/tests:one_home_test reads; and
  `:check_tests`, the labels of the package's tests tagged `check` and
  those of the packages below, one a line, which
  //engine/bazel/tests:full_rows_test holds to the full tier's rows. It reads the package's rules as they stand when it is called, so it
  is called last: a check made after it fails the analysis, naming it, by
  the macro that made it (sq_check, sq_tidy_test, sq_iwyu_test,
  sq_validate_test, sq_layering_test) or, made by any other, by the
  finalizer `:checks_after`, which reads the package once all is made.
  A package below one that calls it and does not call it itself fails the
  analysis of its parent's filegroups, naming it: Bazel's own message, "no
  such target '//<package>:excluded_files'" (or `:checked_files`),
  "referenced by '//<parent>:excluded_files'". Fix: call `sq_checks()` in
  that package's BUILD.bazel (load it from //engine/bazel:checks.bzl).

What each kind takes, by the file's name (check_main.py's STEPS):

- format: Python (`.py`, `.pyi`), Markdown, C++ (`.cpp`, `.hpp`), CMake
  (`CMakeLists.txt`, `.cmake`) and Bazel's own files (`BUILD.bazel`, `.bzl`,
  `MODULE.bazel`, `REPO.bazel`);
- lint: Python, Markdown and Bazel's own files;
- spelling: every file;
- docstrings: the `.py` files under src/ (numpydoc, pydoclint).

- `sq_check(name, kind, files, settings = [], tools = {}, deps = [],
  size = "small", placed = {}, tags = [])`: one test of the main's kind
  over `files`, from an `sq_tree` copy of them and of `settings` (and of
  `placed`, each at its own place), tagged `check`, `check_<kind>` and
  `tags`: //:typing_test,
  //:devdata_test, //:workflows_test, //:docs_test.
- `sq_paths(name, srcs)`: a file listing the paths of `srcs`' files from
  the checkout's root, one a line, empty when they have none, for an
  argument `$(rootpaths)` would refuse on an empty filegroup
  (//:checks_cover_test's `--excluded-from`: a fresh checkout, the runner's,
  has nothing to exclude).

The settings a test's copy holds are those of the tools it runs alone, so a
setting's change reruns the tests that read it: pyproject.toml (ruff, rumdl,
typos), engine/.clang-format (clang-format), .gersemirc and the CMake
functions its definitions name (gersemi), engine/bazel/buildifier_warnings.txt
(buildifier's lint).
"""

load("@rules_python//python:py_test.bzl", "py_test")
load(":compile_commands.bzl", "sq_compile_units")
load(":platforms.bzl", "sq_check_compatibility")
load(":tree.bzl", "sq_tree")

_MAIN = "//engine/bazel:check_main.py"
_PYTHON_TOOLS = "//engine/bazel:check_tools"
_DOCSTRING_TOOLS = "//engine/bazel:docstring_tools"
_CLANG_FORMAT = "@sq_locked_llvm//:clang-format"
_BUILDIFIER = "@sq_build_tools//:buildifier"

_PYPROJECT = "//:pyproject"
_CLANG_FORMAT_SETTINGS = "//engine:clang_format_settings"
_GERSEMI_SETTINGS = "//:gersemi_settings"
_WARNINGS = "//engine/bazel:buildifier_warnings.txt"
_WARNINGS_PLACE = "engine/bazel/buildifier_warnings.txt"

_KINDS = ("format", "lint", "spelling", "docstrings")

_BAZEL_NAMES = ("BUILD", "BUILD.bazel", "MODULE.bazel", "REPO.bazel", "WORKSPACE", "WORKSPACE.bazel")

def _basename(path):
    return path.rpartition("/")[2]

def _sort(path):
    """Return what reads a file: python, markdown, cxx, cmake, bazel or None."""
    name = _basename(path)
    if name.endswith(".py") or name.endswith(".pyi"):
        return "python"
    if name.endswith(".md"):
        return "markdown"
    if name.endswith(".cpp") or name.endswith(".hpp"):
        return "cxx"
    if name == "CMakeLists.txt" or name.endswith(".cmake"):
        return "cmake"
    if name.endswith(".bzl") or name in _BAZEL_NAMES:
        return "bazel"
    return None

# The sorts each kind takes, and the settings each sort's tool reads.
_TAKES = {
    "format": ("python", "markdown", "cxx", "cmake", "bazel"),
    "lint": ("python", "markdown", "bazel"),
}

_SETTINGS = {
    "format": {
        "cmake": [_GERSEMI_SETTINGS],
        "cxx": [_CLANG_FORMAT_SETTINGS],
        "markdown": [_PYPROJECT],
        "python": [_PYPROJECT],
    },
    "lint": {
        "bazel": [_WARNINGS],
        "markdown": [_PYPROJECT],
        "python": [_PYPROJECT],
    },
}

def _takes(kind, sort, path):
    """Whether a kind's test takes a file of the sort at the repository's path."""
    if kind == "spelling":
        return True
    if kind == "docstrings":
        # today's `src/*.py`: the .py files under src/ alone.
        return path.startswith("src/") and path.endswith(".py")
    return sort in _TAKES[kind]

def sq_check_plan(files, package = ""):
    """Return each directory's files of each kind.

    A pure function of the package's files, so its cases are data
    (engine/bazel/tests/checks/checks_test.bzl).

    Args:
        files: The files of the package, each a path under it.
        package: The package's path, `""` for the root: docstrings take the
            `.py` files under the repository's src/ alone.

    Returns:
        A dict of each directory (`""` for the package's own folder) to a
        dict of each kind it has files of to `(files, sorts)`: the files, in
        order, and the sorts among them.
    """
    plan = {}
    for path in sorted(files):
        folder = path.rpartition("/")[0]
        kinds = plan.setdefault(folder, {})
        sort = _sort(path)
        for kind in _KINDS:
            if not _takes(kind, sort, (package + "/" + path) if package else path):
                continue
            taken, sorts = kinds.setdefault(kind, ([], []))
            taken.append(path)
            if sort and sort not in sorts:
                sorts.append(sort)
    return plan

def sq_check_name(kind, folder):
    """Return the test's name of a kind for a folder under the package."""
    return kind if not folder else kind + "_" + folder.replace("/", "_")

def _settings(kind, sorts):
    """Return the settings' labels of the sorts a kind's test reads, once each."""
    found = []
    for sort in sorts:
        for label in _SETTINGS.get(kind, {}).get(sort, []):
            if label not in found:
                found.append(label)
    if kind in ("spelling", "docstrings"):
        found.append(_PYPROJECT)
    return found

# What every package leaves out: files of one machine alone, which git
# ignores there (.git/info/exclude) and no folder of REPO.bazel's holds.
_EVERYWHERE = {
    "**/.DS_Store": "macOS's Finder writes it, on one machine alone",
    "**/*.dtmp": "draw.io's backup of a diagram open in it, on one machine alone",
}

def sq_checks(exclude = {}):
    """The format, lint and spelling tests of each directory of the package.

    Args:
        exclude: A glob pattern under the package to the reason its files are
            checked by none of the three: a file of the pattern is named as
            left out to //:checks_cover_test, never taken.
    """
    for pattern, reason in exclude.items():
        if not reason.strip():
            fail(("sq_checks' exclude names {} with no reason.\n" +
                  "Fix: say why its files are checked by none of format, lint " +
                  "and spelling").format(pattern))
    patterns = list(exclude) + list(_EVERYWHERE)
    files = native.glob(["**"], exclude = patterns, allow_empty = True)
    package = native.package_name()
    plan = sq_check_plan(files, package)
    names = {}
    for folder in sorted(plan):
        for kind in _KINDS:
            if kind not in plan[folder]:
                continue
            taken, sorts = plan[folder][kind]
            name = sq_check_name(kind, folder)
            if name in names:
                fail(("sq_checks names two tests {}: of {} and of {}.\n" +
                      "Fix: rename one of the two folders").format(name, names[name], folder))
            names[name] = folder
            settings = _settings(kind, sorts)
            sq_tree(
                name = name + "_tree",
                srcs = taken + settings,
                testonly = True,
            )
            args = [
                "--kind",
                kind,
                "--root",
                "$(rootpath :{}_tree)".format(name),
            ]
            for path in taken:
                args += ["--file", (package + "/" + path) if package else path]
            for label in settings:
                args += ["--settings", "$(rootpaths {})".format(label)]

            # The settings' labels for their places alone ($(rootpaths)):
            # the tools read the copy's.
            data = [":" + name + "_tree"] + settings
            if kind != "spelling" and "cxx" in sorts:
                args += ["--clang-format", "$(rootpath {})".format(_CLANG_FORMAT)]
                data.append(_CLANG_FORMAT)
            if kind != "spelling" and "bazel" in sorts:
                args += ["--buildifier", "$(rootpath {})".format(_BUILDIFIER)]
                data.append(_BUILDIFIER)
                if kind == "lint":
                    args += ["--buildifier-warnings", _WARNINGS_PLACE]
            py_test(
                name = name,
                size = "small",
                srcs = [_MAIN],
                main = _MAIN,
                args = args,
                data = data,
                deps = [_PYTHON_TOOLS] + ([_DOCSTRING_TOOLS] if kind == "docstrings" else []),
                tags = ["check", "check_" + kind],
                # No check runs on Windows (ruling 9 of part 8a's plan).
                target_compatible_with = sq_check_compatibility(),
                # No __init__.py is made: the main imports nothing of ours.
                legacy_create_init = 0,
            )

    below = native.subpackages(include = ["**"], allow_empty = True)
    if not package:
        # Bazel's links to its output folders (bazel-<name>), which
        # subpackages() lists though REPO.bazel's ignore_directories names
        # them, and which no glob reaches: Bazel holds them deleted.
        below = [b for b in below if not b.startswith("bazel-")]
    prefix = "//" + package + "/" if package else "//"
    native.filegroup(
        name = "checked_files",
        srcs = files + [prefix + b + ":checked_files" for b in below],
        visibility = ["//:__subpackages__"],
    )

    # Bazel's own files of ours, every package's: what
    # //engine/bazel/tests:one_home_test reads.
    native.filegroup(
        name = "checked_bazel_files",
        srcs = [f for f in files if _sort(f) == "bazel"] +
               [prefix + b + ":checked_bazel_files" for b in below],
        visibility = ["//:__subpackages__"],
    )
    native.filegroup(
        name = "python_files",
        srcs = [f for f in files if f.endswith(".py") or f.endswith(".pyi")] +
               [prefix + b + ":python_files" for b in below],
        visibility = ["//:__subpackages__"],
    )

    # The units of the clang-tidy tests made above in the package
    # (engine/bazel/tidy.bzl): one list, of which each unit's source goes to
    # //:checks_cover_test (the file, not the unit, so the filegroup is the
    # same on Linux, where a unit of macOS's alone is not read) and each
    # unit to clangd's compile database (engine/bazel/compile_commands.bzl):
    # a source the cover test holds has its entry.
    units = [
        rule
        for rule in native.existing_rules().values()
        if rule["kind"].startswith("_sq_tidy_unit")
    ]
    native.filegroup(
        name = "tidied_files",
        srcs = [native.package_relative_label(rule["src"]) for rule in units] +
               [prefix + b + ":tidied_files" for b in below],
        visibility = ["//:__subpackages__"],
    )
    sq_compile_units(
        name = "compile_units",
        units = [":" + rule["name"] for rule in units] +
                [prefix + b + ":compile_units" for b in below],
        testonly = True,
        visibility = ["//:__subpackages__"],
    )

    # The source of each include-what-you-use test of a translation unit
    # made above in the package (sq_iwyu_test), for //:checks_cover_test:
    # the file, not the test, so the filegroup is the same on Linux, where
    # the tests are not built.
    included = []
    for rule in native.existing_rules().values():
        if rule["kind"].startswith("_sq_iwyu_unit"):
            included.append(native.package_relative_label(rule["src"]))
    native.filegroup(
        name = "included_files",
        srcs = included + [prefix + b + ":included_files" for b in below],
        visibility = ["//:__subpackages__"],
    )
    native.filegroup(
        name = "excluded_files",
        srcs = native.glob(patterns, allow_empty = True) + [prefix + b + ":excluded_files" for b in below],
        visibility = ["//:__subpackages__"],
    )

    # The labels of the package's tests tagged `check`, made above (its
    # own format, lint and spelling, and those its BUILD.bazel made before
    # this call), and of the packages below: the full tier's rows run each
    # (//engine/bazel/tests:full_rows_test). Labels alone, so nothing of
    # the tests is built for the list.
    made = sorted([
        rule["name"]
        for rule in native.existing_rules().values()
        if _is_check(rule)
    ])
    _check_tests(
        name = "check_tests",
        labels = ["//{}:{}".format(package, test) for test in made],
        below = [prefix + b + ":check_tests" for b in below],
        visibility = ["//:__subpackages__"],
    )

    # A check made after this call, by any macro or none, is missing from
    # :check_tests: the finalizer, run once the package's every rule is
    # made, fails the analysis naming it.
    _checks_after(name = "checks_after", listed = made)

def _is_check(rule):
    """Return whether the rule is a test tagged `check`."""
    return rule["kind"].endswith("_test") and "check" in (rule.get("tags") or [])

def _checks_after_impl(name, visibility, listed):  # buildifier: disable=unused-variable
    late = sorted([
        rule["name"]
        for rule in native.existing_rules().values()
        if _is_check(rule) and rule["name"] not in listed
    ])
    if late:
        fail(("{} made after sq_checks(), whose :check_tests lists the " +
              "package's checks made before it.\n" +
              "Fix: call sq_checks() last in {}/BUILD.bazel").format(
            ", ".join(late),
            native.package_name() or "the root's",
        ))

_checks_after = macro(
    doc = "Fail when a test tagged `check` is made after the package's sq_checks().",
    implementation = _checks_after_impl,
    attrs = {
        "listed": attr.string_list(
            doc = "The checks :check_tests lists, by name.",
            configurable = False,
        ),
    },
    finalizer = True,
)

_CheckTestsInfo = provider(
    doc = "The labels of the tests tagged `check` of a package and those below it.",
    fields = {"labels": "A depset of the labels, strings."},
)

def _check_tests_impl(ctx):
    labels = depset(
        ctx.attr.labels,
        transitive = [b[_CheckTestsInfo].labels for b in ctx.attr.below],
    )
    listing = ctx.actions.declare_file(ctx.label.name + ".txt")
    ctx.actions.write(listing, "".join([label + "\n" for label in sorted(labels.to_list())]))
    return [
        _CheckTestsInfo(labels = labels),
        DefaultInfo(files = depset([listing]), runfiles = ctx.runfiles(files = [listing])),
    ]

_check_tests = rule(
    implementation = _check_tests_impl,
    doc = "A file listing the labels of the tests tagged `check` of a package and below, one a line.",
    attrs = {
        "below": attr.label_list(
            doc = "The `:check_tests` of each package directly below.",
            providers = [_CheckTestsInfo],
        ),
        "labels": attr.string_list(doc = "The labels of the package's own checks."),
    },
)

def sq_before_checks(what, name):
    """Fail when the package's sq_checks() has run: it lists the checks made so far.

    Args:
        what: The macro making a check, for the message.
        name: The check's name.
    """
    if native.existing_rule("check_tests") != None:
        fail(("{} {} is made after sq_checks(), whose :check_tests lists the " +
              "package's checks made before it.\n" +
              "Fix: call sq_checks() last in {}/BUILD.bazel").format(
            what,
            name,
            native.package_name() or "the root's",
        ))

def _paths_impl(ctx):
    listing = ctx.actions.declare_file(ctx.label.name + ".txt")
    ctx.actions.write(
        listing,
        "".join([f.short_path + "\n" for f in ctx.files.srcs]),
    )
    return [DefaultInfo(
        files = depset([listing]),
        runfiles = ctx.runfiles(files = [listing]),
    )]

sq_paths = rule(
    implementation = _paths_impl,
    doc = "A file listing the paths of the files of `srcs`, one a line, empty when they have none.",
    attrs = {
        "srcs": attr.label_list(
            doc = "The files listed.",
            allow_files = True,
        ),
    },
)

def sq_check(name, kind, files, settings = [], tools = {}, deps = [], size = "small", placed = {}, tags = []):
    """One test of a check of the whole repository, run by check_main.py.

    Args:
        name: The test's name.
        kind: The main's kind (typing, devdata, workflows, docs).
        files: Labels of the files checked, each given as --file.
        settings: Labels of the settings files its tools read, each given as
            --settings and copied beside the files.
        tools: An option of the main, as `--actionlint`, to the label of the
            program or folder it names.
        deps: Python libraries the main needs beyond ruff's, rumdl's, typos'
            and gersemi's: the kind's own tools.
        size: Bazel's size of the test.
        placed: A label of one file or folder to its place in the copy
            (sq_tree's placed): what the tools read there and do not check
            (MathJax, under the docs).
        tags: Bazel's tags beside `check` and `check_<kind>`
            (`block-network`: the docs).
    """
    sq_before_checks("sq_check", name)
    sq_tree(
        name = name + "_tree",
        # A settings file may be among the files checked (actionlint's).
        srcs = files + [s for s in settings if s not in files],
        placed = placed,
        testonly = True,
    )
    args = [
        "--kind",
        kind,
        "--root",
        "$(rootpath :{}_tree)".format(name),
    ]
    for label in files:
        args += ["--file", "$(rootpaths {})".format(label)]
    for label in settings:
        args += ["--settings", "$(rootpaths {})".format(label)]
    for option, label in tools.items():
        args += [option, "$(rootpath {})".format(label)]
    py_test(
        name = name,
        size = size,
        srcs = [_MAIN],
        main = _MAIN,
        args = args,
        # The files' and settings' labels for their places alone
        # ($(rootpaths)): the tools read the copy's.
        data = [":" + name + "_tree"] + files + [s for s in settings if s not in files] +
               list(tools.values()),
        deps = [_PYTHON_TOOLS] + deps,
        tags = ["check", "check_" + kind] + tags,
        # No check runs on Windows (ruling 9 of part 8a's plan).
        target_compatible_with = sq_check_compatibility(),
        # No __init__.py is made: the main imports nothing of ours.
        legacy_create_init = 0,
    )
