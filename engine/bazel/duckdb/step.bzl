"""sq_duckdb_step: DuckDB's step (docs/specs/bazel.md §6.5), the one action
that builds DuckDB, its extensions and capabilities, duckdb-python's binding
objects, nanobind and DuckDB's test runner with CMake and Ninja, and hands
Bazel the archives.

It is a rule of our own, not rules_foreign_cc's cmake(): that one deletes its
build folder at each run, hands CMake the toolchain's flags, and has no
supported way to ccache (docs/specs/bazel-inventory.md §8.3).

- Its own configuration is its `flavor`'s: `release` (the default) is
  `sq_release_transition`'s, built in the release flavour whatever the
  command names, so one command that builds both flavours compiles DuckDB
  once (engine/bazel/release.bzl); `sanitize` is the sanitized DuckDB's
  (engine/bazel/sanitize.bzl), built by the locked LLVM with `flags` on
  every compile (CMAKE_C_FLAGS, CMAKE_CXX_FLAGS: flags.bzl's SQ_STEP_FLAGS,
  dev's sanitizers) and its own ccache store, so neither step's objects
  evict the other's.
- Its action, `SqDuckdbStep`, runs outside the sandbox (ccache writes to its
  store, docs/architecture/stores.md, and a sandbox of every source file has
  a new path at each run, which ccache would miss on) and asks for every core.
  Its records, CMake's cache and compile database, are outputs, so tests
  hold what a sandbox would not (step_flags_test, step_paths_test).
- Its inputs are all it reads: the project, the pins and engine/cmake's two
  helpers, the submodules' files, Bazel's Python with numpy's and nanobind's
  files, the toolchain's files and the locked CMake, Ninja and ccache (on
  Linux the locked LLVM's archiver and binary tools too), the last two kinds
  each with the tools' identity. Any of them moved reruns it; ccache under it
  keeps a rerun to minutes, and knows a compiler by its --version on macOS
  and by the lock's packages on Linux (engine/cmake/ccache.cmake), so an
  object of one Xcode, or of one Clang package, never serves another.
- Its compiler is the toolchain's: Xcode's clang on macOS, with the SDK and
  the deployment target the toolchain's line names, and Xcode's archiver and
  linker (DEVELOPER_DIR); the locked Clang on Linux, with no SDK, no
  deployment target and no DEVELOPER_DIR (its system root is the lock's,
  which conda's settings file names), and the locked LLVM's archiver.
- On Windows (part 8b's task 8, #89) the compiler is MSVC's cl, in
  @sq_msvc's environment (MSVC_ENV, vcvarsall.bat's), with the shell's tools
  and the system's after its PATH (@sq_build_tools' STEP_ENV); CMake and
  Ninja are Visual Studio's and ccache `just runner tools`' (part 8a's ruling
  3), unlocked, each with the tools' identity. Bazel starts no shell script
  as an action's program there, so step.sh runs through Bazel's shell
  (run_shell, Git's bash, BAZEL_SH); the archives are `<target>.lib`, and
  CMake is given Python's two import libraries (python3XY.lib and
  python3.lib), which FindPython's Development.Module and SABIModule need on
  Windows.
"""

load("@rules_cc//cc:action_names.bzl", "ACTION_NAMES")
load("@rules_cc//cc:find_cc_toolchain.bzl", "use_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("@sq_build_tools//:defs.bzl", "CCACHE_SANITIZE_STORE", "CCACHE_STORE", "CORES", "STEP_ENV")
load("@sq_msvc//:defs.bzl", "MSVC_ENV")
load("//engine/bazel:platforms.bzl", "sq_cc_toolchain", "sq_with_windows")
load("//engine/bazel:sanitize.bzl", "SQ_SANITIZE_SETTINGS")
load("//engine/bazel/python:package.bzl", "SQ_DEFAULT_PYTHON")

_SUFFIX = "//command_line_option:platform_suffix"
_PYTHON = "@rules_python//python/config_settings:python_version"
_COMPILER = str(Label("//engine/bazel/toolchain:compiler"))

# Each flavour of the step: its ccache store (docs/architecture/stores.md).
_STORES = {
    "release": CCACHE_STORE,
    "sanitize": CCACHE_SANITIZE_STORE,
}

def _to_flavor(settings, attr):
    """The step's configuration: its flavour's.

    The release's is sq_release_transition's (engine/bazel/release.bzl),
    with the compiler set back to the value it had, which adds no folder of
    its own: release.bzl's tests hold the folder (step_folder_test).
    """
    if attr.flavor == "sanitize":
        return SQ_SANITIZE_SETTINGS
    return {
        _SUFFIX: "release",
        _PYTHON: SQ_DEFAULT_PYTHON,
        _COMPILER: settings[_COMPILER],
    }

_step_transition = transition(
    implementation = _to_flavor,
    inputs = [_COMPILER],
    outputs = [_SUFFIX, _PYTHON, _COMPILER],
)

def _every_core(_os, _inputs):
    """The step's resources: every core, which its Ninja runs on (-j)."""
    return {"cpu": CORES}

def _one(files, suffix, what):
    """Return the one file whose path ends with suffix (or suffix.exe, Windows'); fail naming `what`."""
    found = [f for f in files if f.path.endswith(suffix) or f.path.endswith(suffix + ".exe")]
    if len(found) != 1:
        fail("DuckDB's step found {} files ending {} for {}, not one.\nFix: point the step's attribute for {} at a target holding one such file (engine/bazel/duckdb/step.bzl)".format(len(found), suffix, what, what))
    return found[0]

def _value_after(line, flag, what):
    """Return the argument after `flag` in a toolchain's command line."""
    for i in range(len(line) - 1):
        if line[i] == flag:
            return line[i + 1]
    fail("The C++ toolchain gives no {} ({}): DuckDB's step needs it.\nFix: name it in the toolchain's args (engine/bazel/toolchain/)".format(flag, what))

def _value_of(line, prefix, what):
    """Return the value of the `prefix<value>` argument of a command line."""
    for argument in line:
        if argument.startswith(prefix):
            return argument[len(prefix):]
    fail("The C++ toolchain gives no {}… ({}): DuckDB's step needs it.\nFix: name it in the toolchain's args (engine/bazel/toolchain/)".format(prefix, what))

def _sdk(line):
    """Return the SDK the toolchain's compile line names, inside an Xcode."""
    sdk = _value_after(line, "-isysroot", "the SDK")
    if "/Platforms/" not in sdk:
        fail("The C++ toolchain's SDK ({}) is in no Xcode's developer folder (<developer>/Platforms/…): DuckDB's step needs that Xcode's tools.\nFix: install an Xcode of a build tools/expected.toml accepts, then sudo xcode-select --switch to it".format(sdk))
    return sdk

def _on(ctx, attribute):
    """Return whether the step is built for the system of a constraint attribute."""
    return ctx.target_platform_has_constraint(attribute[platform_common.ConstraintValueInfo])

def _toolchain(ctx):
    """Return the toolchain, its compilers, and on macOS its SDK and deployment target."""
    found = sq_cc_toolchain(ctx)
    if _on(ctx, ctx.attr._linux) or _on(ctx, ctx.attr._windows):
        return struct(files = found.toolchain.all_files, c = found.c, cxx = found.cxx, sdk = None, deployment_target = None)
    line = cc_common.get_memory_inefficient_command_line(
        feature_configuration = found.features,
        action_name = ACTION_NAMES.cpp_compile,
        variables = cc_common.create_compile_variables(
            feature_configuration = found.features,
            cc_toolchain = found.toolchain,
        ),
    )
    return struct(
        files = found.toolchain.all_files,
        c = found.c,
        cxx = found.cxx,
        sdk = _sdk(line),
        deployment_target = _value_of(line, "-mmacosx-version-min=", "the deployment target"),
    )

# Git's bash turns an argument that looks like a POSIX path into a Windows
# one before it starts a Windows program: `-DCMAKE_CXX_FLAGS=/W4` reached
# CMake as `C:/Program Files/Git/W4` (runs 47677046692, 47677049611, the
# planted /W4 of part 8b's task 9). The two arguments that carry the
# flavour's flags (step.sh) are left as they are; every path step.sh gives
# is already Windows' own (pwd -W).
_NO_FLAG_CONVERSION = {"MSYS2_ARG_CONV_EXCL": "-DCMAKE_C_FLAGS=;-DCMAKE_CXX_FLAGS="}

def _environment(toolchain, windows):
    """Return the step's environment: the system's PATH, and on macOS DEVELOPER_DIR.

    On Windows MSVC's (INCLUDE, LIB, LIBPATH, and the folders vcvarsall.bat
    put on the PATH), then the shell's tools and the system's folders, the
    processor, and the arguments Git's bash must not convert: each the same
    on every runner of a place, so the
    action's key holds nothing of one runner's (a test of part 8a's task 3
    holds MSVC's).
    """
    if windows:
        return MSVC_ENV | STEP_ENV | _NO_FLAG_CONVERSION | {"PATH": MSVC_ENV["PATH"] + ";" + STEP_ENV["PATH"]}
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
    if toolchain.sdk:
        # The toolchain's Xcode, the one its SDK is in: the archiver and the
        # linker CMake is given (step.sh) are its own, never xcode-select's.
        env["DEVELOPER_DIR"] = toolchain.sdk.partition("/Platforms/")[0]
    return env

def _python_libraries(files):
    """Return Python's two import libraries on Windows: python3XY.lib, python3.lib."""
    libs = [f for f in files.to_list() if f.dirname.endswith("/libs") and f.extension == "lib"]
    stable = [f for f in libs if f.basename == "python3.lib"]
    versioned = [f for f in libs if f.basename.startswith("python3") and f.basename[len("python3"):-len(".lib")].isdigit()]
    if len(stable) != 1 or len(versioned) != 1:
        fail("DuckDB's step found {} and {} among Python's libs/, not one python3XY.lib and one python3.lib.\nFix: give //engine/bazel/python:interpreter rules_python's Windows runtime, whose libs/ holds both".format(
            [f.basename for f in versioned],
            [f.basename for f in stable],
        ))
    return struct(versioned = versioned[0], stable = stable[0])

def _impl(ctx):
    windows = _on(ctx, ctx.attr._windows)
    toolchain = _toolchain(ctx)
    python = ctx.attr._python[DefaultInfo]

    # The interpreter, and its runtime (its standard library) among its
    # runfiles: a moved Python reruns the step.
    python_files = depset(transitive = [python.files, python.default_runfiles.files])
    headers = ctx.attr._python_headers[CcInfo].compilation_context.headers
    sources = ctx.files._sources
    root = sources[0].owner.workspace_root
    cmake = _one(ctx.files._cmake, "/bin/cmake", "CMake")
    ninja = _one(ctx.files._ninja, "/bin/ninja", "Ninja")
    ccache = _one(ctx.files._ccache, "/bin/ccache", "ccache")
    pins = _one(ctx.files._engine_cmake, "/pins.cmake", "the pins")
    nanobind = _one(ctx.files._nanobind, "/nanobind/cmake/nanobind-config.cmake", "nanobind's config")
    numpy = _one(ctx.files._numpy, "/numpy/_core/include/numpy/ndarrayobject.h", "numpy's headers")
    python_h = [f for f in headers.to_list() if f.basename == "Python.h"]
    if len(python_h) != 1:
        fail("DuckDB's step found {} Python.h among Python's headers, not one.\nFix: give //engine/bazel/python:headers one Python's headers alone".format(len(python_h)))

    archives = [f for f in ctx.outputs.outs if f.dirname.endswith("/lib")]
    records = {f.basename: f for f in ctx.outputs.outs if f.dirname.endswith("/report")}
    if sorted(records.keys()) != ["CMakeCache.txt", "compile_commands.json"]:
        fail("DuckDB's step writes report/CMakeCache.txt and report/compile_commands.json, not {}.\nFix: name those two under report/ in the step's outs, and no other (engine/bazel/duckdb/BUILD.bazel)".format(sorted(records.keys())))
    if len(archives) + len(records) != len(ctx.outputs.outs):
        fail("Each output of DuckDB's step is lib/<archive>.a (.lib on Windows) or report/<record>.\nFix: name each of the step's outs under lib/ or report/ (engine/bazel/duckdb/BUILD.bazel)")
    names = [f.basename for f in archives]
    for name in ctx.attr.module_archives:
        if name.removeprefix("lib/") not in names:
            fail("{} is one of the module's archives but not an output of the step.\nFix: name it in the step's outs too, or take it out of module_archives (engine/bazel/duckdb/BUILD.bazel)".format(name))

    arguments = ctx.actions.args()
    arguments.add("--cmake", cmake)
    arguments.add("--ninja", ninja)
    arguments.add("--ccache", ccache)

    # The user's home is in the store's path, the same on every runner; the
    # machine's cores are not given: step.sh counts them, so machines of
    # other sizes share the action's key (step_key_test), and the action asks
    # for every core through its resource_set, which is no part of the key.
    arguments.add("--store", _STORES[ctx.attr.flavor])
    arguments.add("--project", ctx.file._project.dirname)
    arguments.add("--engine-cmake", pins.dirname)
    arguments.add("--duckdb-python", root)
    arguments.add_all(ctx.attr.flags, before_each = "--flag")
    arguments.add("--c", toolchain.c)
    arguments.add("--cxx", toolchain.cxx)
    if toolchain.sdk:
        arguments.add("--sdk", toolchain.sdk)
        arguments.add("--deployment-target", toolchain.deployment_target)
    elif windows:
        libraries = _python_libraries(python_files)
        arguments.add("--python-library", libraries.versioned)
        arguments.add("--python-sabi-library", libraries.stable)
    else:
        arguments.add("--ar", _one(ctx.files._binutils, "/bin/llvm-ar", "the archiver"))
        arguments.add("--ranlib", _one(ctx.files._binutils, "/bin/llvm-ranlib", "the archive's index"))
    arguments.add("--python", ctx.file._python)
    arguments.add("--python-include", python_h[0].dirname)
    arguments.add("--numpy-include", numpy.path.removesuffix("/numpy/ndarrayobject.h"))
    arguments.add("--nanobind", nanobind.dirname)

    # Beside bin/, never inside it: no target's output can land there. On
    # Windows in the output base itself, two folders above the execution
    # root, as _duckdb: beside bin/ an object's path passed cl.exe's 260
    # characters (C1083, 268 characters, run 47661454390); in a first folder
    # there, _sq_step/step_msvc, the longest was still 247 (CMake names an
    # object of a source outside the tree by the source's whole path, run
    # 47662437067), so the name is short, and CMakeLists.txt's
    # CMAKE_OBJECT_PATH_MAX names the longest objects by a hash: 238 at most
    # since (runs 47706575546, 47706581596). The folder's name is fixed, so two step actions at once
    # would empty each other's folder (step.sh's rm -rf): Windows has one
    # step, :step_msvc, built in one configuration alone (the transition to
    # release; step_folder_test holds it), so one such action runs at a
    # time. No lock is taken: a lock a killed action left behind would
    # refuse every later run until removed by hand, where a second step
    # added later fails its own compiles loudly.
    if windows:
        arguments.add("--build", "../../_duckdb")
    else:
        arguments.add("--build", "{}/_sq_duckdb_step/{}/{}".format(ctx.bin_dir.path.rpartition("/")[0], ctx.label.package, ctx.label.name))
    arguments.add("--lib", archives[0].dirname)
    arguments.add("--report", records["CMakeCache.txt"].dirname)
    arguments.add_all(names, before_each = "--archive")
    arguments.add_all([n.removeprefix("lib/") for n in ctx.attr.module_archives], before_each = "--module-archive")

    inputs = depset(
        [ctx.file._project, ctx.file._python] + sources + ctx.files._engine_cmake +
        ctx.files._cmake + ctx.files._ninja + ctx.files._ccache + ctx.files._binutils +
        ctx.files._nanobind + ctx.files._numpy,
        transitive = [toolchain.files, python_files, headers],
    )
    common = dict(
        arguments = [arguments],
        outputs = ctx.outputs.outs,
        mnemonic = "SqDuckdbStep",
        progress_message = "Building DuckDB with CMake, on every core (%{label})",
        # Only what is named here: the system's (git, xcrun's shims),
        # which step.sh puts the locked tools before; never the PATH of the
        # shell Bazel started in.
        env = _environment(toolchain, windows),
        use_default_shell_env = False,
        execution_requirements = {"no-sandbox": "1"},
        resource_set = _every_core,
    )
    if windows:
        # Bazel's shell (BAZEL_SH, Git's bash) runs the script, its
        # arguments "$@".
        ctx.actions.run_shell(
            command = 'sh "{}" "$@"'.format(ctx.executable._script.path),
            inputs = depset([ctx.executable._script], transitive = [inputs]),
            **common
        )
    else:
        ctx.actions.run(executable = ctx.executable._script, inputs = inputs, **common)
    return [DefaultInfo(files = depset(ctx.outputs.outs))]

sq_duckdb_step = rule(
    implementation = _impl,
    cfg = _step_transition,
    doc = "DuckDB's step: the CMake project beside it run over the submodules, its archives handed to Bazel.",
    attrs = {
        "flags": attr.string_list(
            doc = "What every compile of the step carries beyond Release's defaults: flags.bzl's SQ_STEP_FLAGS, " +
                  "read in the step's own configuration.",
        ),
        "flavor": attr.string(
            doc = "The step's flavour: `release`, the wheel's DuckDB, or `sanitize`, the sanitized one " +
                  "(engine/bazel/sanitize.bzl), each with its configuration and its ccache store.",
            default = "release",
            values = ["release", "sanitize"],
        ),
        "module_archives": attr.string_list(
            doc = "The outputs CMake's own _duckdb would link, `lib/<archive>.a` (`lib/<archive>.lib` on Windows); step.sh fails when DuckDB's list differs.",
            mandatory = True,
        ),
        "outs": attr.output_list(
            doc = "Every output: `lib/<archive>.a` (`.lib` on Windows) for each archive handed over, and `report/CMakeCache.txt`, `report/compile_commands.json`.",
            mandatory = True,
        ),
        "_binutils": attr.label(default = "@sq_build_tools//:binutils"),
        "_ccache": attr.label(default = "@sq_build_tools//:ccache"),
        "_cmake": attr.label(default = "@sq_build_tools//:cmake"),
        "_engine_cmake": attr.label_list(
            default = [
                "//engine:cmake/ccache.cmake",
                "//engine:cmake/pins.cmake",
                "//engine:cmake/tools.cmake",
            ],
            allow_files = True,
        ),
        "_nanobind": attr.label(default = "//engine/bazel/python:nanobind_files"),
        "_linux": attr.label(default = "@platforms//os:linux"),
        "_windows": attr.label(default = "@platforms//os:windows"),
        "_ninja": attr.label(default = "@sq_build_tools//:ninja"),
        "_numpy": attr.label(default = "//engine/bazel/python:numpy_include"),
        "_project": attr.label(default = ":CMakeLists.txt", allow_single_file = True),
        "_python": attr.label(default = "//engine/bazel/python:interpreter", allow_single_file = True),
        "_python_headers": attr.label(default = "//engine/bazel/python:headers", providers = [CcInfo]),
        "_script": attr.label(default = ":step.sh", executable = True, cfg = "exec", allow_single_file = True),
        "_sources": attr.label(default = "@duckdb_python//:sources"),
    },
    fragments = ["cpp"],
    toolchains = use_cc_toolchain(),
)

def sq_msvc_archive(name):
    """Return the name MSVC's step gives an archive: `libduckdb_static.a` is `duckdb_static.lib`."""
    return name.removeprefix("lib").removesuffix(".a") + ".lib"

def _archive_branches(names):
    """The select's branches of the step's archives `names`, a list, by flavour and place."""
    return sq_with_windows(
        {
            Label("//engine:flavor_sanitize"): ["sanitized/lib/" + name for name in names],
            "//conditions:default": ["lib/" + name for name in names],
        },
        ["msvc/lib/" + sq_msvc_archive(name) for name in names],
        ["msvc/lib/" + sq_msvc_archive(name) for name in names],
    )

def sq_step_archive(name):
    """Return one step's archive `name`, by the flavour it is linked in and the place.

    The sanitized DuckDB's (`sanitized/lib/<name>`, :step_sanitized) in
    sanitize, MSVC's on Windows (`msvc/lib/<name less lib and .a>.lib`,
    :step_msvc), the release's (`lib/<name>`, :step) everywhere else: the
    targets of engine/bazel/duckdb/BUILD.bazel that hand the archives on
    take the one of the configuration that links them.

    Args:
        name: The archive's file name, as `libduckdb_static.a`.

    Returns:
        A select of its label in the package.
    """
    return select({key: value[0] for key, value in _archive_branches([name]).items()})

def sq_step_archives(names):
    """Return the step's archives `names`, a list, by the flavour they are linked in and the place (sq_step_archive).

    Args:
        names: The archives' file names.

    Returns:
        A select of their labels in the package.
    """
    return select(_archive_branches(names))
