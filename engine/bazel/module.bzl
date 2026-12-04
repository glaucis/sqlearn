"""sq_module: the one binary, _duckdb.abi3.so, linked by Bazel
(docs/specs/bazel.md §6.6): DuckDB's _duckdb and sqlearn's _native in one
loadable module, every library of ours and of DuckDB's step linked into it
statically, as engine/CMakeLists.txt's _duckdb target links them today.

It is built in the release flavour whatever the command names
(engine/bazel/release.bzl), so one command builds it once, and DuckDB under
it is compiled once.

On macOS its link carries today's options (build/<python>/build.ninja, the
_duckdb.abi3.so edge), each for the reason beside it in `_macos_options`,
but CMake's build type's `-O3 -DNDEBUG`, which today's link carries too and
this one does not: an optimisation flag outside flags.bzl, left for Tomas's
ruling (docs/plans/2026-12-03-bazel.md, "Bazel's module beside today's":
1.6 MB larger without it). The toolchain's `-shared` is turned off for this
link alone, so `-bundle` makes a bundle, as CMake's MODULE library is. Linux
is part 4: elsewhere the module is not built.

- `sq_module(name, deps, symbols, out, map)`: the binary `out` and the
  linker's map `map`, from `deps`; its output group `link` is the file
  `<name>.link`, one input of the link a line, as the linker gets it (each
  object and archive, an archive kept whole by `-Wl,-force_load,` named
  alone, `-framework <name>`, `-l<name>`, `-L` and `-F` folders), which the
  licence check reads (engine/bazel/licences.bzl).
- `SQ_MODULE_LINK_ALLOWED`: the options it adds to a link, as the patterns
  sq_args_test reads (engine/bazel/toolchain/probe/args_test.bzl), for the
  module's link test.
"""

load("@rules_cc//cc:action_names.bzl", "ACTION_NAMES")
load("@rules_cc//cc:find_cc_toolchain.bzl", "find_cc_toolchain", "use_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load(":release.bzl", "sq_release_transition")

# The toolchain's features this link goes without: rules_cc's `-shared` on
# a dynamic library's link, in place of which the module is a bundle
# (`-bundle`), as CMake's MODULE library is on macOS; and the install name a
# dynamic library is given, which a bundle has none of (ld refuses
# -install_name without -dylib).
_UNSUPPORTED = [
    "shared_flag",
    "set_install_name",
]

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

SQ_MODULE_LINK_ALLOWED = [
    "-bundle",
    "-Wl,-headerpad_max_install_names",
    "-Wl,@*/darwin-ld-cpython.sym",
    "-Wl,-dead_strip",
    "-Wl,-x",
    "-Wl,-S",
    "-Wl,-map,*/_duckdb.map",
]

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
    """Return the inputs a link's flags name: frameworks, libraries and folders."""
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
    cc = find_cc_toolchain(ctx)
    features = cc_common.configure_features(
        ctx = ctx,
        cc_toolchain = cc,
        requested_features = ctx.features,
        unsupported_features = ctx.disabled_features + _UNSUPPORTED,
    )
    symbols = ctx.file.symbols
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
        user_link_flags = _macos_options(symbols, ctx.outputs.map),
        additional_inputs = [symbols],
        additional_outputs = [ctx.outputs.map],
        main_output = ctx.outputs.out,
    )
    return [
        DefaultInfo(files = depset([ctx.outputs.out])),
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
        "out": attr.output(doc = "The binary.", mandatory = True),
        "symbols": attr.label(
            doc = "nanobind's darwin-ld-cpython.sym, the symbols left to the interpreter.",
            allow_single_file = True,
            mandatory = True,
        ),
    },
    cfg = sq_release_transition,
    fragments = ["cpp"],
    toolchains = use_cc_toolchain(),
)

# Built by the release's compiler alone, as DuckDB's step is: under
# --config=llvm on macOS it is skipped, never linked against a DuckDB of
# another compiler (engine/bazel/duckdb/BUILD.bazel).
_WITH_THE_STEP = select(
    {
        Label("//engine/bazel/duckdb:apple_on_macos"): [],
        Label("//engine/bazel/duckdb:llvm_on_macos"): ["@platforms//:incompatible"],
    },
    no_match_error = "The module is macOS arm64's alone under Bazel: Linux is part 4 " +
                     "(docs/plans/2026-12-03-bazel.md), Windows waits for #89.\n" +
                     "Fix: build on macOS, or with CMake (engine/CMakeLists.txt)",
)

def sq_module(name, deps, symbols, out = "_duckdb.abi3.so", map = "_duckdb.map", **kwargs):
    """The one binary `out`, linked statically from `deps`, and the linker's map `map`.

    Built in the release flavour whatever the command names, on macOS arm64
    with Xcode's clang alone (skipped under --config=llvm, failing
    elsewhere with a Fix: line).

    Args:
        name: The target's name.
        deps: The libraries the binary links: every object of an
            alwayslink library, what is called of the others.
        symbols: nanobind's darwin-ld-cpython.sym
            (//engine/bazel/python:nanobind_cpython_symbols).
        out: The binary's name.
        map: The linker's map's name.
        **kwargs: Common attributes.
    """
    _module(
        name = name,
        deps = deps,
        symbols = symbols,
        out = out,
        map = map,
        target_compatible_with = _WITH_THE_STEP,
        **kwargs
    )
