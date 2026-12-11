"""sq_module: the one binary, _duckdb.abi3.so (_duckdb.pyd on Windows), linked
by Bazel (docs/specs/bazel.md §6.6): DuckDB's _duckdb and sqlearn's _native in one
loadable module, every library of ours and of DuckDB's linked into it
statically (DuckDB's compiled by Bazel since part 5 of the build loop, on
Windows still its CMake step's archives), as CMake's _duckdb target linked
them before Bazel.

It is built in the release flavour whatever the command names
(engine/bazel/release.bzl), so one command builds it once, and DuckDB under
it is compiled once.

Its link carries today's options (build/<python>/build.ninja, the
_duckdb.abi3.so edge), each for the reason beside it in `_macos_options`
and `_linux_options`, but CMake's build type's `-O3 -DNDEBUG`, which
today's link carries too and this one does not: an optimisation flag
outside flags.bzl, left for Tomas's ruling (docs/plans/2026-12-03-bazel.md,
"Bazel's module beside today's": 1.6 MB larger without it on macOS). On
macOS the toolchain's `-shared` is turned off for this link alone, so
`-bundle` makes a bundle, as CMake's MODULE library is; on Linux `-shared`
stays, as today's line has it, and the toolchain's run path and the soname
rules_cc gives a shared object are turned off, as today's line has
neither. On Windows (part 8b's task 9, #89) it is a DLL of the stable ABI
(the toolchain's /DLL), linked with what CMake gives the module there:
the release flavour's options but /subsystem:console, a program's alone
(flags.bzl, SQ_MSVC_MODULE_LINK), and the map; DuckDB's archives and ours
are all of the static C runtime (/MT), as the release flavour compiles
ours, and Python's python3.lib comes with Python's stable-ABI headers
(//engine/bazel/python:headers), as CMake's Python::SABIModule gives it.
Elsewhere it fails with a Fix: line (engine/bazel/platforms.bzl).

- `sq_module(name, deps, symbols, out, map)`: the binary `out` and the
  linker's map `map`, from `deps`; its output group `link` is the file
  `<name>.link`, one input of the link a line, as the linker gets it (each
  object and archive, an archive kept whole by `-Wl,-force_load,` or the
  whole-archive pair named alone, `-framework <name>`, `-l<name>`, `-L` and
  `-F` folders, and on Windows each system library named `<name>.lib`),
  which the licence check reads (engine/bazel/licences.bzl).
- `SQ_MODULE_LINK_ALLOWED`: the options it adds to a link on the place it
  is built, as the patterns sq_args_test reads
  (engine/bazel/toolchain/probe/args_test.bzl), for the module's link test.
"""

load("@rules_cc//cc:action_names.bzl", "ACTION_NAMES")
load("@rules_cc//cc:find_cc_toolchain.bzl", "use_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load(":flags.bzl", "SQ_MSVC_MODULE_LINK")
load(":platforms.bzl", "sq_by_place", "sq_cc_toolchain", "sq_with_the_step")
load(":release.bzl", "sq_release_transition")

# The toolchain's features this link goes without on macOS: rules_cc's
# `-shared` on a dynamic library's link, in place of which the module is a
# bundle (`-bundle`), as CMake's MODULE library is on macOS; and the install
# name a dynamic library is given, which a bundle has none of (ld refuses
# -install_name without -dylib).
_UNSUPPORTED_ON_MACOS = [
    "shared_flag",
    "set_install_name",
]

# And on Linux, where `-shared` stays: the soname rules_cc gives a shared
# object, which today's line has none of (a module is loaded by its path,
# never linked against); and the toolchain's run path to the locked
# environment's standard library (engine/bazel/toolchain/llvm.bzl), which
# the module, holding libstdc++ inside it, does not load, and which would
# name a folder of this checkout in its dynamic section (module_link_test
# refuses it on the line, module_linux_test in the binary).
_UNSUPPORTED_ON_LINUX = [
    "set_soname",
    "sq_standard_library_run_path",
]

# And on Windows none: MSVC's toolchain gives a DLL's link /DLL, and has no
# soname, run path or install name (engine/bazel/toolchain/msvc.bzl).
_UNSUPPORTED = {
    "linux": _UNSUPPORTED_ON_LINUX,
    "macos": _UNSUPPORTED_ON_MACOS,
    "windows": [],
}

def _macos_options(symbols, map):
    """Return today's options of the module's link on macOS, in its order, but -O3 -DNDEBUG."""
    return [
        # A loadable module, not a library another links against.
        "-bundle",
        # Room for a later install_name_tool's longer paths (CMake's default
        # on every macOS link).
        "-Wl,-headerpad_max_install_names",
        # The CPython symbols the module leaves for the interpreter to
        # resolve when it loads it (nanobind's darwin-ld-cpython.sym).
        "-Wl,@" + symbols.path,
        # What nothing reaches is dropped; local symbols and the debug map
        # are not kept (nanobind_strip's, in a release build).
        "-Wl,-dead_strip",
        "-Wl,-x",
        "-Wl,-S",
        # The linker's map, which names each object the link took: a crash
        # report's frames, and the shape test's proof that the test builds
        # are not in it.
        "-Wl,-map," + map.path,
    ]

def _linux_options(map):
    """Return today's options of the module's link on Linux, in its order, but -O3 -DNDEBUG."""
    return [
        # Every symbol but the dynamic ones dropped (nanobind_strip's, in a
        # release build).
        "-Wl,-s",
        # libstdc++ and libgcc linked inside it, so a user's machine needs
        # neither (ADR 0085).
        "-static-libstdc++",
        "-static-libgcc",
        # And kept to itself: seen from outside, its libstdc++ could take
        # the place of another module's.
        "-Wl,--exclude-libs,libstdc++.a:libgcc.a:libgcc_eh.a",
        # The linker's map, which names each object the link took: a crash
        # report's frames (GNU ld's map names them by section, the reason
        # for -ffunction-sections, engine/bazel/flags.bzl).
        "-Wl,-Map=" + map.path,
        # OpenBLAS kept to itself too: no other module's BLAS takes its
        # place, nor it theirs.
        "-Wl,--exclude-libs,libopenblas.a",
        # What nothing reaches is dropped (nanobind's, in a release build).
        "-Wl,--gc-sections",
    ]

def _windows_options(map):
    """Return the options CMake gives the module's link on Windows, in its order."""

    # The release flavour's (Control Flow Guard, the .pdb, the link as it
    # is without it), then the linker's map, which names each object the
    # link took (MSVC's own format, docs/specs/windows.md §4.9), as
    # CMake gave it. No /subsystem:console: a program's.
    # link.exe also writes beside the DLL three files no action declares:
    # its .pdb (/DEBUG), and _duckdb.lib and _duckdb.exp, the import library
    # and exports file of a DLL that exports PyInit__duckdb. Nothing reads
    # them until `just crash-report` reads the .pdb at stage 3 of #89, so a
    # link that comes from the disk cache comes without them.
    return SQ_MSVC_MODULE_LINK + ["/MAP:" + map.path]

_ALLOWED_ON_MACOS = [
    "-bundle",
    "-Wl,-headerpad_max_install_names",
    "-Wl,@*/darwin-ld-cpython.sym",
    "-Wl,-dead_strip",
    "-Wl,-x",
    "-Wl,-S",
    "-Wl,-map,*/_duckdb.map",
]

_ALLOWED_ON_LINUX = [
    # The toolchain's own, which this link keeps on Linux.
    "-shared",
    "-Wl,-s",
    "-static-libstdc++",
    "-static-libgcc",
    "-Wl,--exclude-libs,libstdc++.a:libgcc.a:libgcc_eh.a",
    "-Wl,-Map=*/_duckdb.map",
    "-Wl,--exclude-libs,libopenblas.a",
    "-Wl,--gc-sections",
]

_ALLOWED_ON_WINDOWS = [
    # The toolchain's own, a DLL's.
    "/DLL",
] + SQ_MSVC_MODULE_LINK + [
    "/MAP:*/_duckdb.map",
    # The system's libraries the libraries linked pass on: DuckDB's
    # (DUCKDB_SYSTEM_LIBS, //engine/bazel/duckdb), cpptrace's dbghelp
    # (SQ_CPPTRACE_LINK) and raw's psapi (SQ_PSAPI_LINK).
    "ws2_32.lib",
    "rstrtmgr.lib",
    "bcrypt.lib",
    "dbghelp.lib",
    "psapi.lib",
]

SQ_MODULE_LINK_ALLOWED = sq_by_place(
    "the module's link options",
    macos_arm64 = _ALLOWED_ON_MACOS,
    linux_x86_64 = _ALLOWED_ON_LINUX,
    linux_aarch64 = _ALLOWED_ON_LINUX,
    windows_x86_64 = _ALLOWED_ON_WINDOWS,
    windows_aarch64 = _ALLOWED_ON_WINDOWS,
)

def _library_paths(library):
    """Return the files of one library the link takes, as it names them."""
    for file in [library.pic_static_library, library.static_library]:
        if file:
            return [file.path]
    for file in [library.dynamic_library, library.interface_library]:
        if file:
            return [file.path]
    return [f.path for f in (library.pic_objects or library.objects or [])]

def _link_flag_inputs(flags):
    """Return the inputs a link's flags name: frameworks, libraries and folders.

    On Windows a system library is named as a file, `<name>.lib`.
    """
    inputs = []
    pending = None
    for flag in flags:
        if pending:
            inputs.append(pending + flag)
            pending = None
        elif flag == "-framework":
            pending = "-framework "
        elif flag in ("-l", "-L", "-F"):
            pending = flag
        elif flag.startswith(("-l", "-L", "-F")):
            inputs.append(flag)
        elif flag.endswith(".lib") and not flag.startswith("/"):
            inputs.append(flag)
    return inputs

def _link_inputs(cc, features, linking_contexts):
    """Return every input of the module's link, once each, its libraries first."""
    toolchain_flags = cc_common.get_memory_inefficient_command_line(
        feature_configuration = features,
        action_name = ACTION_NAMES.cpp_link_dynamic_library,
        variables = cc_common.create_link_variables(
            cc_toolchain = cc,
            feature_configuration = features,
            is_linking_dynamic_library = True,
        ),
    )
    inputs = []
    flags = []
    for context in linking_contexts:
        for linker_input in context.linker_inputs.to_list():
            for library in linker_input.libraries:
                inputs += _library_paths(library)
            flags += linker_input.user_link_flags
    inputs += _link_flag_inputs(flags) + _link_flag_inputs(toolchain_flags)
    return {i: None for i in inputs}.keys()

def _module_impl(ctx):
    system = ctx.attr.system
    if system == "macos" and not ctx.file.symbols:
        fail("sq_module(name = \"{}\"): no symbols on macOS.\nFix: give it nanobind's darwin-ld-cpython.sym (//engine/bazel/python:nanobind_cpython_symbols)".format(ctx.label.name))
    out = ctx.actions.declare_file(ctx.attr.out)
    found = sq_cc_toolchain(ctx, unsupported = _UNSUPPORTED[system])
    cc = found.toolchain
    features = found.features
    additional_inputs = []
    if system == "macos":
        options = _macos_options(ctx.file.symbols, ctx.outputs.map)
        additional_inputs = [ctx.file.symbols]
    elif system == "linux":
        options = _linux_options(ctx.outputs.map)
    else:
        options = _windows_options(ctx.outputs.map)
    linking_contexts = [dep[CcInfo].linking_context for dep in ctx.attr.deps]
    link = ctx.actions.declare_file(ctx.label.name + ".link")
    ctx.actions.write(link, "".join([i + "\n" for i in _link_inputs(cc, features, linking_contexts)]))
    cc_common.link(
        actions = ctx.actions,
        name = ctx.label.name,
        feature_configuration = features,
        cc_toolchain = cc,
        language = "c++",
        output_type = "dynamic_library",
        link_deps_statically = True,
        linking_contexts = linking_contexts,
        user_link_flags = options,
        additional_inputs = additional_inputs,
        additional_outputs = [ctx.outputs.map],
        main_output = out,
    )
    return [
        DefaultInfo(files = depset([out])),
        OutputGroupInfo(
            map = depset([ctx.outputs.map]),
            link = depset([link]),
        ),
    ]

_module = rule(
    implementation = _module_impl,
    doc = "The one binary, linked from `deps` into a loadable module, with the linker's map.",
    attrs = {
        "deps": attr.label_list(
            doc = "The libraries linked whole or as needed, as each says (alwayslink).",
            providers = [CcInfo],
            mandatory = True,
        ),
        "map": attr.output(doc = "The linker's map.", mandatory = True),
        "out": attr.string(
            doc = "The binary's name, by the place: a Python imports it by that name.",
            mandatory = True,
        ),
        "symbols": attr.label(
            doc = "nanobind's darwin-ld-cpython.sym, the symbols left to the interpreter, on macOS alone.",
            allow_single_file = True,
        ),
        "system": attr.string(
            doc = "The system it is linked for, whose options it takes.",
            mandatory = True,
            values = [
                "linux",
                "macos",
                "windows",
            ],
        ),
    },
    cfg = sq_release_transition,
    fragments = ["cpp"],
    toolchains = use_cc_toolchain(),
)

# Built by the release's compiler alone, as DuckDB's libraries are: under
# --config=llvm on macOS it is skipped, never linked against a DuckDB of
# another compiler (engine/bazel/duckdb/BUILD.bazel); on Linux by the locked
# Clang, the one toolchain there; on Windows by MSVC, the one there.
_WITH_THE_STEP = sq_with_the_step("the module", on_windows = True)

# The system whose options the link takes.
_SYSTEM = sq_by_place(
    "the system of the module's link",
    macos_arm64 = "macos",
    linux_x86_64 = "linux",
    linux_aarch64 = "linux",
    windows_x86_64 = "windows",
    windows_aarch64 = "windows",
)

# The binary's name: CPython's for a module of the stable ABI, `.abi3.so`
# on macOS and Linux, a plain `.pyd` on Windows (nanobind's NB_SUFFIX_S, as
# CMake names it).
SQ_MODULE_NAME = sq_by_place(
    "the module's name",
    macos_arm64 = "_duckdb.abi3.so",
    linux_x86_64 = "_duckdb.abi3.so",
    linux_aarch64 = "_duckdb.abi3.so",
    windows_x86_64 = "_duckdb.pyd",
    windows_aarch64 = "_duckdb.pyd",
)

def sq_module(name, deps, symbols, out = SQ_MODULE_NAME, map = "_duckdb.map", **kwargs):
    """The one binary `out`, linked statically from `deps`, and the linker's map `map`.

    Built in the release flavour whatever the command names, on macOS arm64
    with Xcode's clang alone (skipped under --config=llvm), on Linux x86-64
    and aarch64 with the locked Clang, and on Windows x86-64 and arm64 with
    MSVC, failing elsewhere with a Fix: line.

    Args:
        name: The target's name.
        deps: The libraries the binary links: every object of an
            alwayslink library, what is called of the others.
        symbols: nanobind's darwin-ld-cpython.sym
            (//engine/bazel/python:nanobind_cpython_symbols), read on macOS
            alone: on Linux a shared object leaves what it does not define
            to the interpreter without a list, and on Windows a DLL takes
            it from python3.lib (the file is given there, unread, as
            sq_by_place keeps no branch for None).
        out: The binary's name, SQ_MODULE_NAME's by the place.
        map: The linker's map's name.
        **kwargs: Common attributes.
    """
    _module(
        name = name,
        deps = deps,
        symbols = sq_by_place(
            "the module's symbols file",
            macos_arm64 = symbols,
            linux_x86_64 = None,
            linux_aarch64 = None,
            # sq_by_place reads None as no Windows branch at all, so
            # Windows is given the file, which its link never reads.
            windows_x86_64 = symbols,
            windows_aarch64 = symbols,
        ),
        system = _SYSTEM,
        out = out,
        map = map,
        target_compatible_with = _WITH_THE_STEP,
        **kwargs
    )
