"""sq_licence_facts: what the licence check reads of Bazel's graph
(validation/_licences.py; docs/plans/2026-12-04-bazel-part-3-python-tests-
and-wheel.md, "Settled before this plan"): every place compiled behind the
module and every input of its link, written as THIRD_PARTY.md's rows name
places.

- `sq_licence_facts(name, module, step_report)`: the folder `<name>`, with
  `compiled.txt` (every source and include folder of Bazel's compiles under
  `module`, from every C and C++ library's `srcs`, its CcInfo's include
  folders and the include flags of its compiles' command lines, which hold
  its copts, and of DuckDB's step, from its compile database `step_report`)
  and `link.txt` (the module's link inputs, its output group `link`,
  engine/bazel/module.bzl). Of the step's database only the entries whose
  object the module's link took are read (its output group `map`, the
  linker's map), and an include folder of the main or a local repository is
  kept only when a declared file (a library's source or header, a source of
  the step) lies under it. engine/bazel/licence_facts.py writes both and
  places each path; a path it cannot place fails the build, naming it. On
  Linux the folder holds the linker's map too, `_duckdb.map`, from which
  the check reads what the locked Clang added to the link by itself (the
  lock's sysroot and libstdc++, libgcc), as it reads CMake's map.

Built in the release flavour whatever the command names, as the module and
the step are (engine/bazel/release.bzl).
"""

load("@rules_cc//cc:action_names.bzl", "ACTION_NAMES")
load("@rules_cc//cc:find_cc_toolchain.bzl", "use_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("@sq_locked_llvm//:defs.bzl", "SYSROOT")
load(":platforms.bzl", "sq_by_place", "sq_cc_toolchain")
load(":release.bzl", "sq_release_transition")
load(":tree.bzl", "SQ_LOCAL_REPOSITORIES")

# The pip hub whose packages' headers a compile reads (MODULE.bazel).
_HUB = "sqlearn_pypi"

# The rules whose srcs a compile reads.
_COMPILING = ["cc_library", "cc_binary", "cc_test"]

# The rules giving CcInfo whose srcs no compile reads, each with why: their
# headers reach the facts through CcInfo.
_HEADERS_ONLY = {
    "sq_package_headers": "a wheel's files, its headers given through CcInfo (engine/bazel/python/package.bzl)",
}

_CompiledInfo = provider(
    doc = "What the compiles under a target read.",
    fields = {
        "flagged_files": "A depset of the files a compile's -include or -imacros names.",
        "flagged_folders": "A depset of the folders a compile's own flags name.",
        "headers": "A depset of the headers the compiles may read.",
        "includes": "A depset of include folders, as the compile names them.",
        "sources": "A depset of source files.",
    },
)

# The actions whose command lines the facts read: a flag given through a
# library's copts reaches its compile's line, and no provider.
_COMPILE_MNEMONICS = ["CppCompile", "ObjcCompile", "ObjcppCompile"]

# The flags whose value is a folder the compile reads headers from, and
# those whose value is a file it reads; licence_facts.py's own lists, which
# read DuckDB's step's compile database, are the same.
_FOLDER_FLAGS = ["-I", "-isystem", "-iquote", "-idirafter", "-F", "-iframework", "-isysroot", "--sysroot"]
_FILE_FLAGS = ["-include", "-imacros"]

# Clang's flags whose names begin with one of those: clang reads the longest
# name, so these are no include flag with a value. The facts refuse them;
# licence_facts.py's LONGER_FLAGS.
_LONGER_FLAGS = ["-isystem-after", "-iframeworkwithsysroot", "-include-pch"]

# The flags whose joined value is no path read, a macro's definition;
# licence_facts.py's NOT_PATHS.
_NOT_PATHS = ["-D", "-U"]

# Bazel's own arguments of the layering check, taken by name: a module's name
# (`-fmodule-name=//engine/src/core:core`, which reads as a path from its
# `//`) and the module maps Bazel writes and the toolchain gives, which name
# a target's headers and add no folder to search. licence_facts.py's
# MODULE_NAME takes the first alone: the step's CMake gives neither.
_LAYERING_CHECK = ["-fmodule-name=", "-fmodule-map-file="]

def _absolute(argument):
    """Return the absolute path an argument names, alone or joined to a flag, or None.

    licence_facts.py's _absolute: a flag joined to a path (`-cxx-isystem/x`,
    `--include-directory=/x`) is read as a path from its first `/`, when no
    `=` comes before it but one right before the `/`; it errs on the side of
    refusing.
    """
    if argument.startswith("/"):
        return argument
    if not argument.startswith("-"):
        return None
    for prefix in _NOT_PATHS + _LAYERING_CHECK:
        if argument.startswith(prefix):
            return None
    slash = argument.find("/")
    if slash < 0:
        return None
    name = argument[1:slash].removesuffix("=")
    return None if "=" in name else argument[slash:]

def _flag_value(argument, flag):
    """Return the value `argument` joins to `flag`, "" when it is the flag alone, or None.

    Any value joined to a flag is the flag's (`-includeconfig.h`), as clang
    reads it, but for the flags of _LONGER_FLAGS, which _flagged refuses
    first.
    """
    if argument == flag:
        return ""
    if argument.startswith(flag + "="):
        return argument[len(flag) + 1:]
    if argument.startswith(flag) and not flag.startswith("--"):
        return argument[len(flag):]
    return None

def _flagged(argv, label):
    """Return (folders, files) the include flags of a command line name.

    Each flag is read separate from its value (`-I x`), joined to it
    (`-Ix`), or with `=` (`--sysroot=x`); `-Xclang` passes its next
    argument on, read as an argument. A flag of _LONGER_FLAGS fails the
    analysis, naming `label`; so does any other absolute path, alone or
    joined to another flag, that no include flag consumes (but
    _LAYERING_CHECK's arguments), as licence_facts.py refuses one in the
    step's compile database: what it names would be read unseen. The
    first element, the tool, is not read.
    """
    folders = []
    files = []
    unconsumed = []
    following = None
    for argument in argv[1:]:
        if argument == "-Xclang":
            continue
        if following != None:
            following.append(argument)
            following = None
            continue
        for longer in _LONGER_FLAGS:
            if argument.startswith(longer):
                fail(("{}'s compile names {}, a longer flag the licence facts do not read: " +
                      "clang reads it as no include flag with a value, and what it names would " +
                      "go unchecked.\nFix: use -isystem, -iframework or -include in the " +
                      "library's copts, or read the flag in engine/bazel/licences.bzl and " +
                      "licence_facts.py").format(label, argument))
        consumed = False
        for flag in _FILE_FLAGS + _FOLDER_FLAGS:
            value = _flag_value(argument, flag)
            if value == None:
                continue
            found = files if flag in _FILE_FLAGS else folders
            if value:
                found.append(value)
            else:
                following = found
            consumed = True
            break
        if not consumed and _absolute(argument) != None:
            unconsumed.append(argument)
    if unconsumed:
        fail(("{}'s compile names {}, a path no include flag consumed: clang reads it, and the " +
              "licence facts would not.\nFix: give it through -I, -isystem, -iquote, -idirafter, " +
              "-F, -iframework or -include in the library's copts, or read its flag in " +
              "engine/bazel/licences.bzl and licence_facts.py").format(label, ", ".join(unconsumed)))
    return folders, files

# The attributes a C or C++ library reaches the libraries under it through.
_DEPS = ["deps", "implementation_deps"]

def _compiled_aspect_impl(target, ctx):
    sources = []
    includes = []
    headers = []

    # A library's srcs, of the rules that compile them: another rule giving
    # CcInfo (a package's headers, sq_package_headers) holds in its srcs
    # what no compile reads, and gives its headers through CcInfo.
    has_srcs = CcInfo in target and bool(getattr(ctx.rule.files, "srcs", []))
    if has_srcs and ctx.rule.kind not in _COMPILING and ctx.rule.kind not in _HEADERS_ONLY:
        fail(("{} ({}) gives CcInfo and has srcs, but is no rule the licence facts know " +
              "to compile them, so what it compiles would be left out.\nFix: add its kind " +
              "to _COMPILING, or to _HEADERS_ONLY with why no compile reads its srcs " +
              "(engine/bazel/licences.bzl)").format(target.label, ctx.rule.kind))
    if has_srcs and ctx.rule.kind in _COMPILING:
        # Every file of them: the mapper leaves out the archives and objects
        # (licence_facts.py, LIBRARY_SUFFIXES), which the link's facts hold.
        sources = ctx.rule.files.srcs
    if CcInfo in target:
        context = target[CcInfo].compilation_context
        headers = [context.headers]
        includes = [
            context.includes,
            context.quote_includes,
            context.system_includes,
            context.framework_includes,
            context.external_includes,
        ]
    folders = []
    files = []
    for action in target.actions:
        if action.mnemonic in _COMPILE_MNEMONICS:
            if action.argv == None:
                fail("{}'s {} action gives no command line, so the include flags of its copts cannot be read.\nFix: read them as this Bazel gives them (engine/bazel/licences.bzl)".format(target.label, action.mnemonic))
            found = _flagged(action.argv, target.label)
            folders.extend(found[0])
            files.extend(found[1])
    under = [
        dep[_CompiledInfo]
        for attr in _DEPS
        for dep in getattr(ctx.rule.attr, attr, [])
        if _CompiledInfo in dep
    ]
    return [_CompiledInfo(
        sources = depset(sources, transitive = [u.sources for u in under]),
        headers = depset(transitive = headers + [u.headers for u in under]),
        includes = depset(transitive = includes + [u.includes for u in under]),
        flagged_folders = depset(folders, transitive = [u.flagged_folders for u in under]),
        flagged_files = depset(files, transitive = [u.flagged_files for u in under]),
    )]

_compiled_aspect = aspect(
    implementation = _compiled_aspect_impl,
    doc = "Every C and C++ library's sources and include folders, under the module.",
    attr_aspects = _DEPS,
)

def _sdk(ctx):
    """Return the SDK the toolchain compiles against, its -isysroot."""
    found = sq_cc_toolchain(ctx)
    line = cc_common.get_memory_inefficient_command_line(
        feature_configuration = found.features,
        action_name = ACTION_NAMES.cpp_compile,
        variables = cc_common.create_compile_variables(
            feature_configuration = found.features,
            cc_toolchain = found.toolchain,
        ),
    )
    for i in range(len(line) - 1):
        if line[i] == "-isysroot":
            return line[i + 1]
    fail("The C++ toolchain gives no -isysroot: the licence facts excuse the SDK's files alone, by it.\nFix: name it in the toolchain's args (engine/bazel/toolchain/)")

def _impl(ctx):
    module = ctx.attr.module
    compiled = module[_CompiledInfo]
    link = module[OutputGroupInfo].link.to_list()
    if len(link) != 1:
        fail("{} gives {} files in its output group link, not one.\nFix: name the module, sq_module's target (engine/bazel/module.bzl)".format(module.label, len(link)))

    sources = ctx.actions.declare_file(ctx.label.name + ".sources")

    # Each library's headers are placed as its sources are, so a header
    # reached through no include folder (a repository's root) still needs
    # its row.
    placed = ctx.actions.args()
    placed.set_param_file_format("multiline")
    placed.add_all(compiled.sources)
    placed.add_all(compiled.headers)

    # A file a compile's -include or -imacros names, as a source is.
    placed.add_all(compiled.flagged_files)
    ctx.actions.write(sources, placed)
    includes = ctx.actions.args()
    includes.set_param_file_format("multiline")
    includes.add_all(compiled.includes)

    # Every folder the compiles' own command lines name, a library's copts
    # among them, which no provider gives.
    includes.add_all(compiled.flagged_folders)
    includes_file = ctx.actions.declare_file(ctx.label.name + ".includes")
    ctx.actions.write(includes_file, includes)

    # The paths of every file the compiles are declared to read: an include
    # folder under which none lies holds nothing they can read. Only the
    # paths are written; the mapper reads no file of them.
    declared = ctx.actions.args()
    declared.set_param_file_format("multiline")
    declared.add_all(compiled.sources)
    declared.add_all(compiled.headers)
    declared.add_all(ctx.files._step_sources)
    declared_file = ctx.actions.declare_file(ctx.label.name + ".declared")
    ctx.actions.write(declared_file, declared)

    linker_map = module[OutputGroupInfo].map.to_list()
    if len(linker_map) != 1:
        fail("{} gives {} files in its output group map, not one.\nFix: name the module, sq_module's target (engine/bazel/module.bzl)".format(module.label, len(linker_map)))

    facts = ctx.actions.declare_directory(ctx.label.name)
    python = ctx.attr._python[DefaultInfo]
    arguments = ctx.actions.args()
    arguments.add("-I")
    arguments.add(ctx.file._mapper)
    arguments.add("--sources", sources)
    arguments.add("--includes", includes_file)
    arguments.add("--step-report", ctx.file.step_report)
    arguments.add("--link", link[0])
    arguments.add("--map", linker_map[0])
    arguments.add("--declared", declared_file)
    arguments.add("--hub", _HUB)
    arguments.add("--map-format", ctx.attr.map_format)
    if ctx.attr.system:
        # On Linux the files of the link the check need not hold to
        # link.txt: the lock's sysroot and the compiler's runtime, which
        # the locked Clang adds by itself. The check reads them from the
        # map instead, copied into the facts (_licences._static_problems).
        arguments.add_all(ctx.attr.system, before_each = "--system")
        arguments.add("--copy-map")
    else:
        # On macOS: the SDK's, and the compiler's runtime in the same Xcode.
        arguments.add("--sdk", _sdk(ctx))
    for name, place in SQ_LOCAL_REPOSITORIES.items():
        arguments.add("--local", "{}={}".format(Label("@{}//:BUILD.bazel".format(name)).repo_name, place))
    arguments.add("--out", facts.path)
    ctx.actions.run(
        executable = ctx.file._python,
        arguments = [arguments],
        inputs = depset(
            [ctx.file._mapper, sources, includes_file, declared_file, ctx.file.step_report, link[0], linker_map[0]],
            transitive = [python.files, python.default_runfiles.files],
        ),
        outputs = [facts],
        mnemonic = "SqLicenceFacts",
        progress_message = "Placing what %{label} compiled and linked",
    )
    return [DefaultInfo(files = depset([facts]))]

_licence_facts = rule(
    implementation = _impl,
    doc = "The folder <name>: compiled.txt and link.txt, what the licence check reads.",
    attrs = {
        "module": attr.label(
            doc = "The module, sq_module's target.",
            aspects = [_compiled_aspect],
            mandatory = True,
        ),
        "step_report": attr.label(
            doc = "DuckDB's step's compile database, report/compile_commands.json.",
            allow_single_file = [".json"],
            mandatory = True,
        ),
        "map_format": attr.string(
            doc = "Who wrote the linker's map: ld64 (macOS) or gnu (GNU ld, Linux).",
            values = ["ld64", "gnu"],
            mandatory = True,
        ),
        "system": attr.string_list(
            doc = "On Linux, the absolute folders of the lock's sysroot and compiler runtime.",
        ),
        "_mapper": attr.label(
            allow_single_file = True,
            default = Label("//engine/bazel:licence_facts.py"),
        ),
        # The mapper's Python, Bazel's own, run on the machine that builds.
        # The sources of DuckDB's step, as the step takes them
        # (engine/bazel/duckdb/step.bzl): what its compiles may read.
        "_step_sources": attr.label(default = Label("@duckdb_python//:sources")),
        "_python": attr.label(
            allow_single_file = True,
            cfg = "exec",
            default = Label("//engine/bazel/python:interpreter"),
        ),
    },
    cfg = sq_release_transition,
    fragments = ["cpp"],
    toolchains = use_cc_toolchain(),
)

def sq_licence_facts(name, module, step_report, **kwargs):
    """The folder `name`: what `module` compiled and linked, as THIRD_PARTY.md names places.

    Args:
        name: The target's name, and its folder's.
        module: The module, sq_module's target (engine/bazel/module.bzl).
        step_report: DuckDB's step's compile database
            (//engine/bazel/duckdb:report/compile_commands.json).
        **kwargs: Common attributes.
    """
    _licence_facts(
        name = name,
        module = module,
        step_report = step_report,
        map_format = sq_by_place(
            "the licence facts' linker map",
            macos_arm64 = "ld64",
            linux_x86_64 = "gnu",
            linux_aarch64 = "gnu",
        ),
        system = sq_by_place(
            "the licence facts' system folders",
            macos_arm64 = [],
            linux_x86_64 = _lock_folders(),
            linux_aarch64 = _lock_folders(),
        ),
        **kwargs
    )

def _lock_folders():
    """Return the lock's sysroot and its compiler runtime's folder, on Linux.

    The sysroot is @sq_locked_llvm's (repos.bzl), `<root>/<triple>/sysroot`;
    the runtime, libstdc++ and libgcc, is `<root>/lib/gcc/<triple>/`, where
    the locked Clang finds them. Empty where there is no sysroot (macOS):
    the mapper then excuses nothing, and a Linux build fails on every file
    of them, never passes unseen.
    """
    if not SYSROOT:
        return []
    triple_folder = SYSROOT.rpartition("/")[0]
    root, _, triple = triple_folder.rpartition("/")
    return [SYSROOT + "/", "{}/lib/gcc/{}/".format(root, triple)]
