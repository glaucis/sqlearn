"""Bazel's own Python and the files of the lock's packages, for DuckDB's step
and the bindings (docs/specs/bazel.md, §6.5).

rules_python gives a package as a Python library, and the interpreter through
its toolchain; the step and the bindings want files and paths. These rules
take them from there, so nothing is read from .venv.

- `sq_python_interpreter`: the interpreter of the Python toolchain in force,
  its executable the target's one file, the runtime's files its runfiles.
- `sq_package_files(srcs, prefix)`: the files of a wheel's repository whose
  path under `site-packages/` starts with `prefix`.
- `sq_on_macos(labels)`: the labels on macOS, a `Fix:` line elsewhere: the
  hub holds each package for this machine alone (macOS arm64), since
  pip.parse reads uv.lock for the host platform. It is one hub of three
  versions, 3.12, 3.13 and 3.14 (MODULE.bazel, one pip.parse a version): a
  label of it gives the package of the version the target is built for.
- `SQ_DEFAULT_PYTHON` and `SQ_PYTHON_VERSIONS`: the version a target runs on
  when it names none, and every version MODULE.bazel gives a toolchain and a
  hub, the default first. The default must be `python.defaults`'s in
  MODULE.bazel, the flag's value at the top level: the transition to release
  sets the flag back to it (engine/bazel/release.bzl).
- `sq_package_headers(srcs, includes)`: the headers under each of `includes`
  (paths under `site-packages/`), each folder a system include, as a
  cc_library of the package's headers would give them.
"""

load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")

_SITE = "/site-packages/"

SQ_DEFAULT_PYTHON = "3.12"

# The versions of python.toolchain and pip.parse in MODULE.bazel: keep the
# three lists in step.
SQ_PYTHON_VERSIONS = [SQ_DEFAULT_PYTHON, "3.13", "3.14"]

_MACOS_ONLY = ("The lock's packages are macOS arm64's alone under Bazel: Linux is part 4 " +
               "(docs/plans/2026-12-03-bazel.md), Windows waits for #89.\n" +
               "Fix: build on macOS, or with CMake and uv (engine/CMakeLists.txt)")

def sq_on_macos(labels):
    """Return `labels` on macOS, and a select that fails elsewhere with a Fix: line."""
    return select({"@platforms//os:macos": labels}, no_match_error = _MACOS_ONLY)

def _in_site(path):
    """Return a path's part under its repository's site-packages/, or None."""
    _, found, rest = ("/" + path).partition(_SITE)
    return rest if found else None

def _under(files, prefix):
    """Return the files whose path under site-packages/ starts with prefix."""
    return [f for f in files if (_in_site(f.path) or "").startswith(prefix)]

def _all_files(srcs):
    return depset(transitive = [src[DefaultInfo].files for src in srcs]).to_list()

def _interpreter_impl(ctx):
    runtime = ctx.toolchains["@rules_python//python:toolchain_type"].py3_runtime
    if not runtime.interpreter:
        fail("The Python toolchain names a system interpreter ({}), not one Bazel holds.\n".format(runtime.interpreter_path) +
             "Fix: register rules_python's own (python.toolchain in MODULE.bazel)")
    return [DefaultInfo(
        files = depset([runtime.interpreter]),
        runfiles = ctx.runfiles(transitive_files = runtime.files),
    )]

sq_python_interpreter = rule(
    implementation = _interpreter_impl,
    doc = "The interpreter of the Python toolchain in force, with its runtime as runfiles.",
    toolchains = ["@rules_python//python:toolchain_type"],
)

def _package_files_impl(ctx):
    files = _under(_all_files(ctx.attr.srcs), ctx.attr.prefix)
    if not files:
        fail("No file of {} is under site-packages/{}.\n".format(ctx.attr.srcs, ctx.attr.prefix) +
             "Fix: name a folder the package has (its wheel's layout may have moved)")
    return [DefaultInfo(files = depset(files))]

sq_package_files = rule(
    implementation = _package_files_impl,
    doc = "The files of a wheel's repository under one folder of site-packages/.",
    attrs = {
        "prefix": attr.string(
            doc = "The start of the files' paths under site-packages/, as `nanobind/cmake/`.",
            mandatory = True,
        ),
        "srcs": attr.label_list(
            doc = "The wheel's extracted files (`@<hub>//<package>:extracted_whl_files`).",
            allow_files = True,
            mandatory = True,
        ),
    },
)

def _package_headers_impl(ctx):
    files = _all_files(ctx.attr.srcs)
    headers = []
    folders = []
    for include in ctx.attr.includes:
        found = _under(files, include.rstrip("/") + "/")
        if not found:
            fail("No file of {} is under site-packages/{}.\n".format(ctx.attr.srcs, include) +
                 "Fix: name an include folder the package has")
        path = found[0].path
        folders.append(path[:len(path) - len(_in_site(path))] + include.rstrip("/"))
        headers.extend(found)
    context = cc_common.create_compilation_context(
        headers = depset(headers),
        system_includes = depset(folders),
    )
    return [
        DefaultInfo(files = depset(headers)),
        CcInfo(compilation_context = context),
    ]

sq_package_headers = rule(
    implementation = _package_headers_impl,
    doc = "A package's headers, each include folder a system include.",
    attrs = {
        "includes": attr.string_list(
            doc = "The include folders, as paths under site-packages/.",
            mandatory = True,
        ),
        "srcs": attr.label_list(
            doc = "The wheel's extracted files (`@<hub>//<package>:extracted_whl_files`).",
            allow_files = True,
            mandatory = True,
        ),
    },
    provides = [CcInfo],
)
