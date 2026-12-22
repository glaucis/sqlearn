"""Bazel's own Python and the files of the lock's packages, for DuckDB's
binding objects and the bindings (docs/specs/bazel.md, §6.5).

rules_python gives a package as a Python library, and the interpreter through
its toolchain; the compiles and the link want files and paths. These rules
take them from there, so nothing is read from .venv.

- `sq_python_interpreter`: the interpreter of the Python toolchain in force,
  its executable the target's one file, the runtime's files its runfiles.
- `sq_package_files(srcs, prefix, names)`: the files of a wheel's repository
  whose path under `site-packages/` starts with `prefix`; with `names`,
  exactly the files `<prefix><name>`, each of which must be there.
- A label of the hub is taken through engine/bazel/platforms.bzl's
  `sq_on_our_platforms`: the hub holds each package for the machine it runs
  on, since pip.parse reads uv.lock for the host platform: macOS arm64's
  wheels on the Mac, Linux x86-64's or aarch64's on a runner, with no
  change to MODULE.bazel.
- `SQ_DEFAULT_PYTHON` and `SQ_PYTHON_VERSIONS`: the version a target runs on
  when it names none, and every version MODULE.bazel gives a toolchain and a
  hub, the default first. The default must be `python.defaults`'s in
  MODULE.bazel, the flag's value at the top level: the transition to release
  sets the flag back to it (engine/bazel/release.bzl).
- `sq_package_headers(srcs, includes, plain_includes)`: the headers under
  each of `includes` (paths under `site-packages/`), each folder a system
  include, as a cc_library of the package's headers would give them, and
  under each of `plain_includes`, each folder a plain one (`-I`), as a
  package's own CMake gives its include folder to its own compiles.
- `SQ_WINDOWS_PYTHON_VERSIONS` and `sq_python_compatibility(version)`: the
  versions Windows' tests run on, 3.12 alone (ruling 10 of part 8a's plan),
  and the target_compatible_with of a target on `version`: incompatible on
  Windows for 3.13 and 3.14, compatible everywhere else.
- `sq_stable_abi_library(name, library)`: the file `library` of the Python
  toolchain's stable-ABI headers' link, `python3.lib` on Windows, where the
  module links against it; `""` gives no file, macOS's and Linux's, where a
  module leaves CPython's symbols to the interpreter.
"""

load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("//engine/bazel:platforms.bzl", "SQ_NOT_ON_WINDOWS")

_SITE = "/site-packages/"

SQ_DEFAULT_PYTHON = "3.12"

# The versions of python.toolchain and pip.parse in MODULE.bazel: keep the
# three lists in step.
SQ_PYTHON_VERSIONS = [SQ_DEFAULT_PYTHON, "3.13", "3.14"]

# The version the docs build on, and every check that runs Sphinx or numpydoc
# (the docs and docstrings checks, their own tests): pyproject.toml's docs
# group holds them on 3.13 alone, Sphinx 9.1.1 (3.12's last) capping docutils
# below the release that fixed two advisories.
SQ_DOCS_PYTHON = "3.13"

# The versions Windows' tests run on: 3.12 alone, as just/test.just runs
# them today (ruling 10 of
# docs/plans/archived/2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md).
SQ_WINDOWS_PYTHON_VERSIONS = [SQ_DEFAULT_PYTHON]

def sq_python_compatibility(version):
    """Return the target_compatible_with of a target on Python `version`.

    Args:
        version: One of SQ_PYTHON_VERSIONS.

    Returns:
        `[]` for a version of SQ_WINDOWS_PYTHON_VERSIONS, compatible
        everywhere; SQ_NOT_ON_WINDOWS for another.
    """
    if version not in SQ_PYTHON_VERSIONS:
        fail("{} is no version of {}.\nFix: name one MODULE.bazel gives a toolchain and a hub".format(version, SQ_PYTHON_VERSIONS))
    return [] if version in SQ_WINDOWS_PYTHON_VERSIONS else SQ_NOT_ON_WINDOWS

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
    if ctx.attr.names:
        by_name = {_in_site(f.path).removeprefix(ctx.attr.prefix): f for f in files}
        missing = [name for name in ctx.attr.names if name not in by_name]
        if missing:
            fail("{} has no {} under site-packages/{}.\n".format(ctx.attr.srcs, ", ".join(missing), ctx.attr.prefix) +
                 "Fix: name the files the package's own build lists (its wheel's layout may have moved)")
        files = [by_name[name] for name in ctx.attr.names]
    return [DefaultInfo(files = depset(files))]

sq_package_files = rule(
    implementation = _package_files_impl,
    doc = "The files of a wheel's repository under one folder of site-packages/.",
    attrs = {
        "names": attr.string_list(
            doc = "The files, by their paths after `prefix`; empty, every file under it.",
        ),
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
    folders = {}
    for kind in ["includes", "plain_includes"]:
        folders[kind] = []
        for include in getattr(ctx.attr, kind):
            found = _under(files, include.rstrip("/") + "/")
            if not found:
                fail("No file of {} is under site-packages/{}.\n".format(ctx.attr.srcs, include) +
                     "Fix: name an include folder the package has")
            path = found[0].path
            folders[kind].append(path[:len(path) - len(_in_site(path))] + include.rstrip("/"))
            headers.extend(found)
    context = cc_common.create_compilation_context(
        headers = depset(headers),
        includes = depset(folders["plain_includes"]),
        system_includes = depset(folders["includes"]),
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
            doc = "The include folders given as system ones, as paths under site-packages/.",
        ),
        "plain_includes": attr.string_list(
            doc = "The include folders given as plain ones (-I), as paths under site-packages/.",
        ),
        "srcs": attr.label_list(
            doc = "The wheel's extracted files (`@<hub>//<package>:extracted_whl_files`).",
            allow_files = True,
            mandatory = True,
        ),
    },
    provides = [CcInfo],
)

def _stable_abi_library_impl(ctx):
    toolchain = ctx.toolchains["@rules_python//python/cc:toolchain_type"].py_cc_toolchain
    found = []
    if ctx.attr.library:
        if not toolchain.headers_abi3:
            fail("The Python C toolchain gives no stable-ABI headers, so no {}.\n".format(ctx.attr.library) +
                 "Fix: register rules_python's own (python.toolchain in MODULE.bazel)")
        for linker_input in toolchain.headers_abi3.providers_map["CcInfo"].linking_context.linker_inputs.to_list():
            for library in linker_input.libraries:
                for file in [library.interface_library, library.dynamic_library, library.static_library]:
                    if file and file.basename == ctx.attr.library and file not in found:
                        found.append(file)
        if len(found) != 1:
            fail("The Python toolchain's stable-ABI headers link {} {} times, not once: {}.\n".format(ctx.attr.library, len(found), found) +
                 "Fix: name the import library its runtime has (libs/ of rules_python's Windows interpreter)")
    return [DefaultInfo(files = depset(found))]

sq_stable_abi_library = rule(
    implementation = _stable_abi_library_impl,
    doc = "The import library of the Python toolchain's stable ABI, or no file.",
    attrs = {
        "library": attr.string(
            doc = "The library's file name, as `python3.lib`; empty for none.",
            mandatory = True,
        ),
    },
    toolchains = ["@rules_python//python/cc:toolchain_type"],
)
