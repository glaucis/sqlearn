"""MSVC as a C++ toolchain of ours (docs/specs/bazel.md, §6.2; part 8a's
ruling 4): no flag of its own, rule-based, as Xcode's clang and the locked
LLVM are (apple.bzl, llvm.bzl).

- `sq_msvc_tools(...)`: the macro the repository @sq_msvc calls
  (repos.bzl) on Windows, with what vcvarsall.bat gave there: cl.exe,
  link.exe and lib.exe by path, and class (a) of §6.2, the environment
  every action runs in (INCLUDE, LIB, LIBPATH, and the PATH folders
  vcvarsall.bat added, none of the runner's own), which also tells Bazel's
  check of what a compile includes that the SDK's and MSVC's headers are
  the system's.
- `sq_msvc_elsewhere(names)`: what @sq_msvc writes on any other system: the
  same labels, each failing at use with a Fix: line, as nothing builds
  with MSVC there (the toolchain is Windows' alone).
- `sq_msvc_toolchain(name, args)`: the toolchain itself, in
  //engine/bazel/toolchain: class (b), Bazel's own arguments in MSVC's
  spelling, each named for what it does, and class (c), `/Brepro`, the one
  setting that makes MSVC's bytes repeatable. Every legacy feature of
  rules_cc (GCC's spelling: -c, -o, -I, -MD, -MF, -Wl,) is off by the
  feature `no_legacy_features`, so the line is these arguments and the
  target's own options alone (probe:args_test holds it).

What this toolchain does not offer: `layering_check`, which is Clang's module
maps and which cl has not (ruling 15: a package that asks for it gets
nothing here; macOS and Linux keep holding the layering); `/IMPLIB:` and
`/DEF:`, which nothing of ours asks for yet.
"""

load("@rules_cc//cc/toolchains:args.bzl", "cc_args")
load("@rules_cc//cc/toolchains:artifacts.bzl", "cc_artifact_name_pattern")
load("@rules_cc//cc/toolchains:feature.bzl", "cc_feature")
load("@rules_cc//cc/toolchains:nested_args.bzl", "cc_nested_args")
load("@rules_cc//cc/toolchains:tool.bzl", "cc_tool")
load("@rules_cc//cc/toolchains:tool_map.bzl", "cc_tool_map")
load("@rules_cc//cc/toolchains:toolchain.bzl", "cc_toolchain")

# Every tool's input: a changed tool's identity reruns every action of it.
_IDENTITY = "@sq_tools_identity//:identity"

# MSVC's three tools, each the name of its file in the repository's bin/,
# a link to the folder vcvarsall.bat put first (repos.bzl, _tools).
SQ_MSVC_TOOLS = ["cl.exe", "link.exe", "lib.exe"]

def sq_msvc_tools(env, includes):
    """Declare MSVC's tools, and the environment every action of them runs in.

    Args:
        env: INCLUDE, LIB, LIBPATH and PATH, as vcvarsall.bat set them.
        includes: The folders of INCLUDE, allowed to Bazel's check of what a
            compile includes.
    """
    for tool in SQ_MSVC_TOOLS:
        cc_tool(
            name = tool.removesuffix(".exe"),
            src = "bin/" + tool,
            data = [_IDENTITY],
            visibility = ["//visibility:private"],
        )

    cc_tool_map(
        name = "tools",
        tools = {
            "@rules_cc//cc/toolchains/actions:c_compile": ":cl",
            "@rules_cc//cc/toolchains/actions:cpp_compile_actions": ":cl",
            "@rules_cc//cc/toolchains/actions:link_actions": ":link",
            "@rules_cc//cc/toolchains/actions:ar_actions": ":lib",
        },
        visibility = ["//visibility:public"],
    )

    # (a) The environment of every compile, archive and link: where cl finds
    # the SDK's and its own headers (INCLUDE), where link finds their
    # libraries (LIB, LIBPATH), and the folders of the tools it starts
    # (PATH). Bazel's check told that INCLUDE's folders are the system's.
    cc_args(
        name = "system",
        actions = [
            "@rules_cc//cc/toolchains/actions:compile_actions",
            "@rules_cc//cc/toolchains/actions:link_actions",
            "@rules_cc//cc/toolchains/actions:ar_actions",
        ],
        env = env,
        allowlist_absolute_include_directories = includes,
        visibility = ["//visibility:public"],
    )

    native.exports_files(["material"])

def _unavailable_impl(ctx):
    fail(("@sq_msvc//:{} is MSVC's, which is Windows' alone, and this is no Windows.\n" +
          "Fix: build it on Windows, with Visual Studio's C++ tools for the processor " +
          "(the toolchains //engine/bazel/toolchain:msvc_on_windows_*)").format(ctx.label.name))

_unavailable = rule(
    implementation = _unavailable_impl,
    doc = "A label of @sq_msvc on a system other than Windows: it fails at use.",
)

def sq_msvc_elsewhere(names):
    """Declare each of MSVC's labels, failing at use: this is not Windows.

    Args:
        names: The labels' names.
    """
    for name in names:
        _unavailable(name = name, visibility = ["//visibility:public"])

# Rules_cc's actions, by the set each argument is given on.
_COMPILE = "@rules_cc//cc/toolchains/actions:compile_actions"
_SOURCE_COMPILE = "@rules_cc//cc/toolchains/actions:source_compile_actions"
_HEADER = "@rules_cc//cc/toolchains/actions:cpp_header_parsing"
_LINK = "@rules_cc//cc/toolchains/actions:link_actions"
_DYNAMIC_LINK = "@rules_cc//cc/toolchains/actions:dynamic_library_link_actions"
_ARCHIVE = "@rules_cc//cc/toolchains/actions:cpp_link_static_library"
_VARIABLES = "@rules_cc//cc/toolchains/variables:"

def _libraries(name, link):
    """The nested arguments of the objects and libraries an archive or a link takes.

    Each object as it is; on a link, an interface library as it is, and an
    archive as it is or, when every object of it is kept (alwayslink), as
    /WHOLEARCHIVE:.

    Args:
        name: The prefix of the nested arguments' names.
        link: True for a link, False for an archive.

    Returns:
        The label of the arguments that iterate over the libraries.
    """
    library = _VARIABLES + "libraries_to_link"
    cc_nested_args(
        name = name + "_object_file_group",
        args = ["{object}"],
        format = {"object": library + ".object_files"},
        iterate_over = library + ".object_files",
        requires_equal = library + ".type",
        requires_equal_value = "object_file_group",
    )
    nested = [":" + name + "_object_file_group"]
    for kind in ["object_file", "interface_library"] if link else ["object_file"]:
        cc_nested_args(
            name = "{}_{}".format(name, kind),
            args = ["{library}"],
            format = {"library": library + ".name"},
            requires_equal = library + ".type",
            requires_equal_value = kind,
        )
        nested.append(":{}_{}".format(name, kind))
    if link:
        cc_nested_args(
            name = name + "_static_library_whole",
            args = ["/WHOLEARCHIVE:{library}"],
            format = {"library": library + ".name"},
            requires_true = library + ".is_whole_archive",
        )
        cc_nested_args(
            name = name + "_static_library_part",
            args = ["{library}"],
            format = {"library": library + ".name"},
            requires_false = library + ".is_whole_archive",
        )
        cc_nested_args(
            name = name + "_static_library",
            nested = [
                ":{}_static_library_whole".format(name),
                ":{}_static_library_part".format(name),
            ],
            requires_equal = library + ".type",
            requires_equal_value = "static_library",
        )
        nested.append(":{}_static_library".format(name))
    cc_nested_args(
        name = name + "_each",
        iterate_over = library,
        nested = nested,
    )
    return ":{}_each".format(name)

def sq_msvc_toolchain(name, args, **kwargs):
    """Declare the MSVC toolchain `name`, its arguments in MSVC's spelling.

    Args:
        name: The toolchain's name.
        args: The arguments given before MSVC's own (the system's, the
            flavour's guard).
        **kwargs: The cc_toolchain's other attributes.
    """
    prefix = name + "_"

    # (b) A banner on no line of the log.
    cc_args(
        name = prefix + "nologo",
        actions = [_COMPILE, _LINK, _ARCHIVE],
        args = ["/nologo"],
    )

    # (c) The one setting that makes MSVC's bytes repeatable: no timestamp
    # in an object, an archive or a program, a hash of its content in its
    # place (ruling 4). The objects record the execution root's path, which
    # the short output root fixes (ruling 5).
    cc_args(
        name = prefix + "repeatable",
        actions = [_COMPILE, _LINK, _ARCHIVE],
        args = ["/Brepro"],
    )

    # (b) A header compiled alone (parse_headers), as C++ whatever its
    # extension, into the file Bazel declares for it (<header>.processed): a
    # compile, not cl's /Zs, which checks the syntax and writes nothing, so
    # Bazel, which wants its output, fails the action (run 47631340636);
    # with no wrapper on Windows (repos.bzl, _tools), nothing could write
    # the empty file the Clang toolchains' wrapper writes.
    cc_args(
        name = prefix + "parse_headers_args",
        actions = [_HEADER],
        args = ["/TP"],
    )

    # (b) The target's definitions.
    cc_args(
        name = prefix + "defines",
        actions = [_SOURCE_COMPILE],
        args = ["/D{define}"],
        format = {"define": _VARIABLES + "preprocessor_defines"},
        iterate_over = _VARIABLES + "preprocessor_defines",
    )

    # (b) The include paths: cl has no quoted folder, so the quoted and the
    # plain ones are each /I, in that order; the system ones are external
    # folders, /external:I, whose warnings /external:W0 (below) turns off, as
    # the Clang toolchains' -isystem does and as CMake gives a SYSTEM target's
    # folders under MSVC: a package's headers given as system folders
    # (sq_package_headers, nanobind's, whose C4864 our /WX made an error,
    # run 47674946503) warn no more than CMake's build lets them.
    include_args = []
    for kind, option in [
        ("quote_include_paths", "/I"),
        ("include_paths", "/I"),
        ("system_include_paths", "/external:I"),
    ]:
        cc_args(
            name = prefix + kind,
            actions = [_SOURCE_COMPILE],
            args = [option + "{folder}"],
            format = {"folder": _VARIABLES + kind},
            iterate_over = _VARIABLES + kind,
        )
        include_args.append(":" + prefix + kind)

    # (b) The copts and --copt: where engine/bazel/flags.bzl's flags arrive.
    cc_args(
        name = prefix + "compile_flags",
        actions = [_COMPILE],
        args = ["{flag}"],
        format = {"flag": _VARIABLES + "user_compile_flags"},
        iterate_over = _VARIABLES + "user_compile_flags",
        requires_not_none = _VARIABLES + "user_compile_flags",
    )

    # (b) The source, a header parsed alone among them, compiled without a
    # link.
    cc_args(
        name = prefix + "source",
        actions = [_COMPILE],
        args = [
            "/c",
            "{source}",
        ],
        format = {"source": _VARIABLES + "source_file"},
        requires_not_none = _VARIABLES + "source_file",
    )

    # (b) The object written.
    cc_args(
        name = prefix + "object",
        actions = [_COMPILE],
        args = ["/Fo{output}"],
        format = {"output": _VARIABLES + "output_file"},
        requires_not_none = _VARIABLES + "output_file",
    )

    # (b) A library's archive: what lib writes, then its objects.
    cc_args(
        name = prefix + "archive_output",
        actions = [_ARCHIVE],
        args = ["/OUT:{output}"],
        format = {"output": _VARIABLES + "output_execpath"},
        requires_not_none = _VARIABLES + "output_execpath",
    )
    cc_args(
        name = prefix + "archive_objects",
        actions = [_ARCHIVE],
        nested = [_libraries(prefix + "archived", link = False)],
        requires_not_none = _VARIABLES + "libraries_to_link",
    )

    # (b) A link: what link writes, a library's /DLL, its objects and
    # archives, then the linkopts.
    cc_args(
        name = prefix + "link_output",
        actions = [_LINK],
        args = ["/OUT:{output}"],
        format = {"output": _VARIABLES + "output_execpath"},
        requires_not_none = _VARIABLES + "output_execpath",
    )
    cc_args(
        name = prefix + "dll",
        actions = [_DYNAMIC_LINK],
        args = ["/DLL"],
    )
    cc_args(
        name = prefix + "link_libraries",
        actions = [_LINK],
        nested = [_libraries(prefix + "linked", link = True)],
        requires_not_none = _VARIABLES + "libraries_to_link",
    )
    cc_args(
        name = prefix + "link_flags",
        actions = [_LINK],
        args = ["{flag}"],
        format = {"flag": _VARIABLES + "user_link_flags"},
        iterate_over = _VARIABLES + "user_link_flags",
        requires_not_none = _VARIABLES + "user_link_flags",
    )

    # (b) A long link's arguments in a file, which link and lib read.
    cc_args(
        name = prefix + "param_file",
        actions = [_LINK, _ARCHIVE],
        args = ["@{file}"],
        format = {"file": _VARIABLES + "linker_param_file"},
        requires_not_none = _VARIABLES + "linker_param_file",
    )

    # The features, each Bazel's own name.

    # No legacy feature of rules_cc: each spells Bazel's arguments as GCC
    # does (-c, -o, -I, -MD, -MF, -Wl,), and the arguments above are MSVC's.
    cc_feature(
        name = prefix + "no_legacy_features",
        feature_name = "no_legacy_features",
    )

    # A program for Windows: Bazel names its files so, and copies a DLL it
    # loads beside it.
    cc_feature(
        name = prefix + "copy_dynamic_libraries_to_binary",
        feature_name = "copy_dynamic_libraries_to_binary",
    )
    cc_feature(
        name = prefix + "targets_windows",
        feature_name = "targets_windows",
        implies = [":" + prefix + "copy_dynamic_libraries_to_binary"],
    )

    # What each compile includes, as cl prints it (/showIncludes) and
    # Bazel reads it, in place of GCC's dependency file; in English, which
    # Bazel parses (VSLANG, as rules_cc's own feature sets it).
    cc_args(
        name = prefix + "show_includes",
        actions = [_COMPILE],
        args = ["/showIncludes"],
        env = {"VSLANG": "1033"},
    )
    cc_feature(
        name = prefix + "parse_showincludes",
        args = [":" + prefix + "show_includes"],
        feature_name = "parse_showincludes",
    )

    # No stripping: a program's <name>.stripped, which Bazel declares for
    # every cc_binary, is the program itself (MSVC has no strip; its debug
    # information is in the .pdb beside the program, below), as rules_cc's
    # own MSVC toolchain has it.
    cc_feature(
        name = prefix + "no_stripping",
        feature_name = "no_stripping",
    )

    # The program's .pdb, which link.exe writes beside it under /debug
    # (every flavour's link line, engine/bazel/flags.bzl): rules_cc declares
    # <stem>.pdb an output of the link, and .bazelrc's --remote_download_regex
    # fetches it beside the program when the link came from the disk cache,
    # so a test that reads the program's symbols (the asan canary's report,
    # crash_test's stack) finds them. Undeclared, a cached link came without
    # it (part 8a's task 6, runs 47651223628 and 47651226443); declared but
    # not fetched, too (run 47653060942: Bazel fetches only what a command
    # asks for, and no runfile names the .pdb). A
    # program linked without /debug turns it off (features =
    # ["-generate_pdb_file"]): link.exe then writes none.
    cc_feature(
        name = prefix + "generate_pdb_file",
        feature_name = "generate_pdb_file",
    )

    # A param file in the quoting link and lib read.
    cc_feature(
        name = prefix + "windows_quoting_for_param_files",
        feature_name = "windows_quoting_for_param_files",
    )

    # An archive's objects in a param file too, as a link's: lib's command
    # line is held to CreateProcessW's 32,767 characters, which DuckDB's
    # core archive, src/'s and its third-party objects together, passes
    # (part 5 of the build loop, task 6).
    cc_feature(
        name = prefix + "archive_param_file",
        feature_name = "archive_param_file",
    )

    # Another repository's include folders as external ones, their warnings
    # off: the same as CMake's SYSTEM on the third-party targets, as the
    # Clang toolchains' -isystem.
    cc_args(
        name = prefix + "external_include_paths_args",
        actions = [_SOURCE_COMPILE],
        args = ["/external:W0"],
    )
    cc_args(
        name = prefix + "external_include_folders",
        actions = [_SOURCE_COMPILE],
        args = ["/external:I{folder}"],
        format = {"folder": _VARIABLES + "external_include_paths"},
        iterate_over = _VARIABLES + "external_include_paths",
        requires_not_none = _VARIABLES + "external_include_paths",
    )
    cc_feature(
        name = prefix + "external_include_paths",
        args = [
            ":" + prefix + "external_include_paths_args",
            ":" + prefix + "external_include_folders",
        ],
        feature_name = "external_include_paths",
    )

    # A header compiled alone: off until a package turns it on.
    cc_feature(
        name = prefix + "parse_headers",
        feature_name = "parse_headers",
    )

    # Windows' names of what the toolchain writes.
    patterns = []
    for category, extension in [
        ("object_file", ".obj"),
        ("static_library", ".lib"),
        ("alwayslink_static_library", ".lo.lib"),
        ("executable", ".exe"),
        ("dynamic_library", ".dll"),
        ("interface_library", ".if.lib"),
    ]:
        cc_artifact_name_pattern(
            name = prefix + category,
            category = "@rules_cc//cc/toolchains/artifacts:" + category,
            prefix = "",
            extension = extension,
        )
        patterns.append(":" + prefix + category)

    enabled = [
        ":" + prefix + "no_legacy_features",
        ":" + prefix + "targets_windows",
        ":" + prefix + "parse_showincludes",
        ":" + prefix + "no_stripping",
        ":" + prefix + "generate_pdb_file",
        ":" + prefix + "windows_quoting_for_param_files",
        ":" + prefix + "archive_param_file",
        ":" + prefix + "external_include_paths",
    ]
    cc_toolchain(
        name = name,
        args = args + [":" + prefix + each for each in [
            "nologo",
            "repeatable",
            "parse_headers_args",
            "defines",
        ]] + include_args + [":" + prefix + each for each in [
            "compile_flags",
            "source",
            "object",
            "archive_output",
            "archive_objects",
            "link_output",
            "dll",
            "link_libraries",
            "link_flags",
            "param_file",
        ]],
        artifact_name_patterns = patterns,
        compiler = "msvc-cl",
        enabled_features = enabled,
        known_features = enabled + [
            ":" + prefix + "copy_dynamic_libraries_to_binary",
            ":" + prefix + "parse_headers",
        ],
        supports_header_parsing = True,
        supports_param_files = True,
        tool_map = "@sq_msvc//:tools",
        **kwargs
    )
