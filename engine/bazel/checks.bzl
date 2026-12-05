"""sq_checks: format, lint and spelling, one test a kind a directory
(docs/specs/bazel.md §6.8; docs/plans/2026-12-05-bazel-part-6a-the-checks-of-each-file.md,
"The grain").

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
  filegroup of every package directly below it, for //:checks_cover_test.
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
- spelling: every file.

The settings a test's copy holds are those of the tools it runs alone, so a
setting's change reruns the tests that read it: pyproject.toml (ruff, rumdl,
typos), engine/.clang-format (clang-format), .gersemirc and the CMake
functions its definitions name (gersemi), engine/bazel/buildifier_warnings.txt
(buildifier's lint).
"""

load("@rules_python//python:py_test.bzl", "py_test")
load(":tree.bzl", "sq_tree")

_MAIN = "//engine/bazel:check_main.py"
_PYTHON_TOOLS = "//engine/bazel:check_tools"
_CLANG_FORMAT = "@sq_locked_llvm//:clang-format"
_BUILDIFIER = "@sq_build_tools//:buildifier"

_PYPROJECT = "//:pyproject"
_CLANG_FORMAT_SETTINGS = "//engine:clang_format_settings"
_GERSEMI_SETTINGS = "//:gersemi_settings"
_WARNINGS = "//engine/bazel:buildifier_warnings.txt"
_WARNINGS_PLACE = "engine/bazel/buildifier_warnings.txt"

_KINDS = ("format", "lint", "spelling")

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

def sq_check_plan(files):
    """Return each directory's files of each kind.

    A pure function of the package's files, so its cases are data
    (engine/bazel/tests/checks/checks_test.bzl).

    Args:
        files: The files of the package, each a path under it.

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
            if kind != "spelling" and sort not in _TAKES[kind]:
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
    if kind == "spelling":
        found.append(_PYPROJECT)
    return found

# What every package leaves out: files of one machine alone, which git
# ignores there (.git/info/exclude) and no folder of REPO.bazel's holds.
_EVERYWHERE = {
    "**/.DS_Store": "macOS's Finder writes it, on one machine alone",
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
    plan = sq_check_plan(files)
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
                deps = [_PYTHON_TOOLS],
                tags = ["check", "check_" + kind],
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
    native.filegroup(
        name = "excluded_files",
        srcs = native.glob(patterns, allow_empty = True) + [prefix + b + ":excluded_files" for b in below],
        visibility = ["//:__subpackages__"],
    )
