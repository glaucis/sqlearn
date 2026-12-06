"""sq_openblas_step: OpenBLAS's step, the one action that builds OpenBLAS, Linux's
BLAS and LAPACK, with its own CMake and the locked Ninja, and hands Bazel its
static archive and installed headers: Bazel's form of
engine/cmake/blas.cmake's ExternalProject, with its arguments.

- Its own configuration is `sq_release_transition`, as DuckDB's step's
  (engine/bazel/duckdb/step.bzl): OpenBLAS takes no flavour of ours, so one
  command that builds both flavours builds it once.
- Its action, `SqOpenblasStep`, runs outside the sandbox (a sandbox of its
  twelve thousand files costs more than the build's own reads) and asks for
  every core; step.sh counts them itself, so the action's key is the same on
  any machine. It has no ccache: its outputs are cached whole, by Bazel, and
  a moved pin or tool builds it again (2 to 3 minutes on a runner,
  measured 2026-12-04).
- Its build folder is made afresh at each run, beside the configuration's
  bin/, and removed when the step passes.
- Its compiler is the toolchain's C compiler, the locked Clang, with no
  launcher and none of our flags: OpenBLAS's kernels and numerics are its own
  (spec §4.3 of docs/specs/archived/native-engine-phase-2.md). Its archiver
  is the locked LLVM's (@sq_build_tools' llvm-ar and llvm-ranlib), as CMake
  finds beside the locked Clang outside Bazel.
- Its outputs: `lib/libopenblas.a`, each installed header under
  `include/openblas/`, and `report/CMakeCache.txt`, the record that its tests
  read (openblas_records_test). step.sh fails when OpenBLAS installs a header
  the outputs do not name, or names one it does not install.
- Its CcInfo gives its headers' folder as a system include, so our warnings
  (as errors) never reach OpenBLAS's headers; //engine/bazel/blas:openblas
  is the cc_library of the archive and the headers.
"""

load("@rules_cc//cc:find_cc_toolchain.bzl", "use_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("@sq_build_tools//:defs.bzl", "CORES")
load("//engine/bazel:platforms.bzl", "sq_cc_toolchain")
load("//engine/bazel:release.bzl", "sq_release_transition")

_ARCHIVE = "lib/libopenblas.a"
_HEADERS = "include/openblas/"
_RECORD = "report/CMakeCache.txt"

def _every_core(_os, _inputs):
    """The step's resources: every core, which its Ninja runs on (-j)."""
    return {"cpu": CORES}

def _one(files, suffix, what):
    """Return the one file whose path ends with suffix; fail naming `what`."""
    found = [f for f in files if f.path.endswith(suffix)]
    if len(found) != 1:
        fail("OpenBLAS's step found {} files ending {} for {}, not one.\nFix: point the step's attribute for {} at a target holding one such file (engine/bazel/blas/step.bzl)".format(len(found), suffix, what, what))
    return found[0]

def _impl(ctx):
    if not ctx.attr.target:
        fail("OpenBLAS's step was given no TARGET for this place.\nFix: name OpenBLAS's TARGET for it in //engine/bazel/blas:step (engine/cmake/blas.cmake's: PRESCOTT on x86-64, ARMV8 on arm64)")
    toolchain = sq_cc_toolchain(ctx)
    sources = ctx.files._sources
    cmake = _one(ctx.files._cmake, "/bin/cmake", "CMake")
    ninja = _one(ctx.files._ninja, "/bin/ninja", "Ninja")
    ar = _one(ctx.files._binutils, "/bin/llvm-ar", "the archiver")
    ranlib = _one(ctx.files._binutils, "/bin/llvm-ranlib", "the archive's index")
    pins = _one(ctx.files._pins, "/pins.cmake", "the pins")

    by_path = {}
    for f in ctx.outputs.outs:
        rest = f.short_path.removeprefix(ctx.label.package + "/")
        by_path[rest] = f
    if _ARCHIVE not in by_path or _RECORD not in by_path:
        fail("OpenBLAS's step writes {} and {} among its outputs, not {}.\nFix: name both in the step's outs (engine/bazel/blas/BUILD.bazel)".format(_ARCHIVE, _RECORD, sorted(by_path.keys())))
    headers = [f for path, f in by_path.items() if path.startswith(_HEADERS)]
    if not headers or len(headers) + 2 != len(by_path):
        fail("Each output of OpenBLAS's step is {}, {} or a header under {}, and one header at least.\nFix: name them so in the step's outs (engine/bazel/blas/BUILD.bazel)".format(_ARCHIVE, _RECORD, _HEADERS))

    arguments = ctx.actions.args()
    arguments.add("--cmake", cmake)
    arguments.add("--ninja", ninja)
    arguments.add("--c", toolchain.c)
    arguments.add("--ar", ar)
    arguments.add("--ranlib", ranlib)
    arguments.add("--pins", pins)
    arguments.add("--source", sources[0].owner.workspace_root)
    arguments.add("--target", ctx.attr.target)

    # Beside bin/, never inside it: no target's output can land there.
    arguments.add("--build", "{}/_sq_openblas_step/{}/{}".format(ctx.bin_dir.path.rpartition("/")[0], ctx.label.package, ctx.label.name))
    arguments.add("--archive", by_path[_ARCHIVE])
    arguments.add("--record", by_path[_RECORD])
    arguments.add("--include", headers[0].dirname)
    arguments.add_all([f.basename for f in headers], before_each = "--header")

    ctx.actions.run(
        executable = ctx.executable._script,
        arguments = [arguments],
        inputs = depset(
            [pins] + sources + ctx.files._cmake + ctx.files._ninja + ctx.files._binutils,
            transitive = [toolchain.toolchain.all_files],
        ),
        outputs = ctx.outputs.outs,
        mnemonic = "SqOpenblasStep",
        progress_message = "Building OpenBLAS with its CMake, on every core (%{label})",
        # Only the system's own folders: never the PATH of the shell Bazel
        # started in.
        env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
        use_default_shell_env = False,
        execution_requirements = {"no-sandbox": "1"},
        resource_set = _every_core,
    )

    folder = headers[0].dirname
    context = cc_common.create_compilation_context(
        headers = depset(headers),
        system_includes = depset([folder]),
    )
    return [
        DefaultInfo(files = depset(ctx.outputs.outs)),
        CcInfo(compilation_context = context),
    ]

sq_openblas_step = rule(
    implementation = _impl,
    cfg = sq_release_transition,
    doc = "OpenBLAS's step: its CMake run over the submodule, its archive and headers handed to Bazel.",
    attrs = {
        "outs": attr.output_list(
            doc = "Every output: `lib/libopenblas.a`, `report/CMakeCache.txt` and each header OpenBLAS installs, `include/openblas/<header>`.",
            mandatory = True,
        ),
        "target": attr.string(
            doc = "OpenBLAS's TARGET, the processor its common code is built for: engine/cmake/blas.cmake's.",
            mandatory = True,
        ),
        "_binutils": attr.label(default = "@sq_build_tools//:binutils"),
        "_cmake": attr.label(default = "@sq_build_tools//:cmake"),
        "_ninja": attr.label(default = "@sq_build_tools//:ninja"),
        "_pins": attr.label(default = "//engine:cmake/pins.cmake", allow_single_file = True),
        "_script": attr.label(default = ":step.sh", executable = True, cfg = "exec", allow_single_file = True),
        "_sources": attr.label(default = "@openblas//:sources"),
    },
    fragments = ["cpp"],
    provides = [CcInfo],
    toolchains = use_cc_toolchain(),
)
