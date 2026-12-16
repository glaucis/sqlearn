"""sq_tree: a copy of the files a Python test declares, each at its place in
the repository (docs/plans/archived/2026-12-04-bazel-part-3-python-tests-and-wheel.md,
"Settled before this plan").

The test files and the validation modules find the repository by
`Path(__file__).resolve().parents[n]`. Run from Bazel's runfiles, that line
resolves through the runfiles' links into the checkout, where every file is
there whether the target declared it or not. Run from this copy, it finds the
copy: real files in one folder, an output of Bazel, so a file not declared is
missing there and the test fails naming it, and a declared file that changes
reruns the test.

- `sq_tree(name, srcs, placed = {})`: the folder `<name>`, holding each file
  of `srcs` copied (a regular file, never a link) at its place: a file of the
  main repository at its path there; a file of a local repository at that
  repository's path in MODULE.bazel (_LOCAL_REPOSITORIES); a folder Bazel
  makes, with what it holds. `placed` maps a label of one file or one folder
  to a place of its own. Analysis fails on a file of any other repository,
  and on two files given one place.
- `sq_folder(name, srcs, prefix)`: the folder `<name>`, holding each file of
  `srcs`, of any repository, at its path in its repository less `prefix`:
  a target of one folder for `placed` (//:mathjax, @sq_mathjax's files).
- The copy holds what its target declares, nothing else: it lies under
  Bazel's execroot, whose links lead to the checkout, so the main runs the
  test from a copy of it in a folder with no checkout file above
  (engine/bazel/pytest_main.py's run_root), and a `just`, git or uv
  searching upward from there finds nothing of the checkout's.
- The copy is built at the default Python whatever version its test runs on
  (sq_default_python_transition): it holds the same files on each, so a
  test's twins on 3.13 and 3.14 share its one copy, with no folder of their
  own (//engine/bazel/tests:tree_folder_py313_test). That is correct today
  because nothing a copy holds differs by version: the main repository's
  and the local repositories' files are sources, and what Bazel builds into
  one (the module, its site folder) is built at 3.12 for every version, an
  abi3 binary. A package of the pip hub, built per version, is refused
  (_place): a twin would get 3.12's.
"""

load(":release.bzl", "sq_default_python_transition")

# The local repositories of MODULE.bazel and their paths in the checkout: a
# file of one is copied where the repository lies, as a test reading it by
# its path in the checkout expects.
_LOCAL_REPOSITORIES = {
    "boost_math": "engine/third_party/boost_math",
    "catch2": "engine/third_party/catch2",
    "cpptrace": "engine/third_party/cpptrace",
    "duckdb_python": "engine/duckdb-python",
    "openblas": "engine/third_party/openblas",
    "rapidcheck": "engine/third_party/rapidcheck",
}

# Public, for the licence facts, which place a local repository's paths as
# the copy does (engine/bazel/licences.bzl).
SQ_LOCAL_REPOSITORIES = _LOCAL_REPOSITORIES

# The same, by each repository's canonical name, which a file's owner holds.
_PLACES = {
    Label("@{}//:BUILD.bazel".format(name)).repo_name: place
    for name, place in _LOCAL_REPOSITORIES.items()
}

def _copy(ctx, folder, copies, sources, mnemonic):
    """Copy the files `copies` lists into `folder`, in one process.

    tree_copy.py copies the whole list: a shell's `dirname`, `mkdir` and `cp`
    a file took about 9 minutes for one tree of 1,746 files on Windows arm64,
    where each process starts slowly (push run 49801158307).

    Args:
        ctx: The rule's context, with its `_copier` and `_python`.
        folder: The folder to make.
        copies: The file of `<source>\t<place>` lines.
        sources: The files the lines name.
        mnemonic: The action's mnemonic.
    """
    python = ctx.attr._python[DefaultInfo]
    ctx.actions.run(
        executable = ctx.file._python,
        arguments = ["-I", ctx.file._copier.path, folder.path, copies.path],
        inputs = depset(
            [copies, ctx.file._copier] + sources,
            transitive = [python.files, python.default_runfiles.files],
        ),
        outputs = [folder],
        mnemonic = mnemonic,
        progress_message = "Copying %{label}'s files",
    )

# The copier and the Python that runs it, Bazel's own, on the machine that
# builds: both rules take them.
_COPIER_ATTRS = {
    "_copier": attr.label(
        allow_single_file = True,
        default = Label("//engine/bazel:tree_copy.py"),
    ),
    "_python": attr.label(
        allow_single_file = True,
        cfg = "exec",
        default = Label("//engine/bazel/python:interpreter"),
    ),
}

def _place(file):
    """Return a file's place in the repository, or fail naming its repository."""
    repository = file.owner.repo_name if file.owner else ""
    in_repository = file.short_path
    if in_repository.startswith("../"):
        # ../<canonical name>/<path in that repository>
        in_repository = in_repository.split("/", 2)[2]
    if not repository:
        return in_repository
    if repository in _PLACES:
        return _PLACES[repository] + "/" + in_repository
    if repository.startswith("rules_python++pip+"):
        fail(("{} is a file of a package of the pip hub (@{}), whose files differ by " +
              "Python version, while the copy is built at the default Python for " +
              "every version's twin: a test on 3.13 or 3.14 would read 3.12's.\n" +
              "Fix: take the package through the target's deps, which follow the " +
              "test's own version, not its data").format(file.short_path, repository))
    fail(("{} is a file of the repository @{}, which has no place in the checkout.\n" +
          "Fix: declare a file of this repository or of a local repository of " +
          "MODULE.bazel, or give it a place of its own (placed); a new local " +
          "repository joins _LOCAL_REPOSITORIES (engine/bazel/tree.bzl)").format(file.short_path, repository))

def _impl(ctx):
    places = {}

    def give(file, place, why):
        if place in places and places[place][0] != file:
            fail(("Two files are given one place, {}: {} ({}) and {} ({}).\n" +
                  "Fix: give one of them a place of its own (placed), or declare " +
                  "one of them alone").format(place, places[place][0].path, places[place][1], file.path, why))
        places[place] = (file, why)

    for target in ctx.attr.srcs:
        for file in target[DefaultInfo].files.to_list():
            give(file, _place(file), str(target.label))

    for target, place in ctx.attr.placed.items():
        files = target[DefaultInfo].files.to_list()
        if len(files) != 1 or not place or place.startswith("/") or ".." in place.split("/"):
            fail(("placed gives {} the place \"{}\": a place is a path in the repository, " +
                  "given to a target of one file or one folder ({} has {}).\n" +
                  "Fix: name one file or folder, at a relative path without ..").format(target.label, place, target.label, len(files)))
        give(files[0], place, "placed")

    tree = ctx.actions.declare_directory(ctx.label.name)
    copies = ctx.actions.declare_file(ctx.label.name + ".copies")
    ctx.actions.write(
        copies,
        "".join(["{}\t{}\n".format(places[place][0].path, place) for place in sorted(places)]),
    )
    _copy(ctx, tree, copies, [file for file, _ in places.values()], "SqTree")
    return [DefaultInfo(
        files = depset([tree]),
        runfiles = ctx.runfiles(files = [tree]),
    )]

sq_tree = rule(
    implementation = _impl,
    cfg = sq_default_python_transition,
    doc = "A copy of the files of srcs, each at its place in the repository, in the folder <name>.",
    attrs = _COPIER_ATTRS | {
        "placed": attr.label_keyed_string_dict(
            doc = "A target of one file or folder and its place in the copy, a path in the repository.",
            allow_files = True,
        ),
        "srcs": attr.label_list(
            doc = "The files the copy holds, each at its place in the repository.",
            allow_files = True,
        ),
    },
)

def _folder_impl(ctx):
    folder = ctx.actions.declare_directory(ctx.label.name)
    lines = []
    for file in ctx.files.srcs:
        # The file's path in its own repository.
        path = file.short_path
        if path.startswith("../"):
            path = path.split("/", 2)[2]
        if not path.startswith(ctx.attr.prefix):
            fail(("{} lies outside {}'s prefix {}.\n" +
                  "Fix: name only files under the prefix (sq_folder)").format(file.short_path, ctx.label, ctx.attr.prefix))
        lines.append("{}\t{}\n".format(file.path, path.removeprefix(ctx.attr.prefix)))
    if not lines:
        fail("{} is given no file.\nFix: name the files it holds (sq_folder)".format(ctx.label))
    copies = ctx.actions.declare_file(ctx.label.name + ".copies")
    ctx.actions.write(copies, "".join(sorted(lines)))
    _copy(ctx, folder, copies, ctx.files.srcs, "SqFolder")
    return [DefaultInfo(
        files = depset([folder]),
        runfiles = ctx.runfiles(files = [folder]),
    )]

# sq_folder: one folder holding files of any repository, each at its path in
# that repository less `prefix`, for sq_tree's placed, which takes a target
# of one file or one folder (//:mathjax, MathJax from @sq_mathjax).
sq_folder = rule(
    implementation = _folder_impl,
    doc = "A folder holding the files of srcs, each at its path in its repository less prefix.",
    attrs = _COPIER_ATTRS | {
        "prefix": attr.string(
            doc = "The folder, ending in /, every file lies under; the folder's top.",
            mandatory = True,
        ),
        "srcs": attr.label_list(
            doc = "The files the folder holds.",
            allow_files = True,
        ),
    },
)
