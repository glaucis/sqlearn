"""The repositories that make each compiler outside the workspace visible to
cc_tool (docs/specs/bazel.md, §6.2): @sq_apple_clang, Xcode's clang, and
@sq_locked_llvm, the clang of tools/.pixi/envs/default (ADR 0084); and
@sq_build_tools, the locked CMake, Ninja and ccache that DuckDB's step runs
(engine/bazel/duckdb/step.bzl), with this machine's cores (for the step's
resource_set) and the step's ccache store, and the locked include-what-you-use
(with the mappings it ships), actionlint and zizmor that the checks run, and
buildifier, a pinned release binary (tools/checksums.txt).
@sq_locked_llvm also links the same LLVM's clang-tidy and clang-format.

Each writes, for each tool, a small wrapper (wrapper.sh, its @TOOL@ the
tool), through the one loop `_tools`, that runs the tool by its absolute
path, so the compiler finds its own resource folder and standard library as
it does outside Bazel. The wrapper adds no argument: it only puts the
execution root in place of the word __BAZEL_EXECUTION_ROOT__, which the
toolchain's repeatable-build settings name (-ffile-prefix-map, -oso_prefix),
since the root is known only when the action runs: in the arguments, and in a
copy of a params file a long link writes them to.

What the compiler finds of the machine (the SDK, the folders of its built-in
headers) is read here, once, and handed to the toolchain's own macro
(apple.bzl, llvm.bzl), which writes the arguments by name.
"""

# What each failure of a repository below says to do, after its "Fix: ":
# Xcode's for Xcode's clang, the lock's for the locked LLVM, which is Linux's
# toolchain too.
_XCODE_FIX = "install an Xcode of a build tools/expected.toml accepts, then sudo xcode-select --switch to it"

_LLVM_FIX = ("bash tools/fetch.sh, which installs the locked LLVM; " +
             "on macOS it compiles against the SDK of an Xcode tools/expected.toml accepts")

def _run(rctx, command, fix, environment = {}):
    """Return a command's output, stripped; fail with `fix` on its Fix: line when it fails."""
    done = rctx.execute(command, environment = environment, timeout = 60)
    if done.return_code != 0:
        fail("{} failed: {}\nFix: {}".format(
            " ".join([str(c) for c in command]),
            done.stderr.strip(),
            fix,
        ))
    return done.stdout.strip()

def _tools(rctx, tools, dsymutil = ""):
    """Write a wrapper bin/<name> for each tool of `tools`: the one loop of them.

    Every toolchain's repository rule calls it (Xcode's clang, the locked
    LLVM, and MSVC's at part 8's task 3), so a wrapper is written one way.

    Args:
        rctx: The repository's context.
        tools: Each wrapper's name to the absolute path of the tool it runs.
        dsymutil: The dsymutil a link that asks for a .dSYM runs after the
            tool (macOS alone); empty elsewhere.
    """
    template = Label("//engine/bazel/toolchain:wrapper.sh")

    # Watched, so an edit of the wrapper writes every wrapper again.
    rctx.watch(template)
    text = rctx.read(template)
    for name, tool in tools.items():
        rctx.file("bin/" + name, text.replace("@TOOL@", tool).replace("@DSYMUTIL@", dsymutil), executable = True)

def _builtin_includes(rctx, compiler, arguments, fix):
    """Return the folders the compiler searches for <...> headers by itself."""
    done = rctx.execute(
        [compiler, "-E", "-x", "c++", "-v", "/dev/null", "-o", "/dev/null"] + arguments,
        timeout = 60,
    )
    if done.return_code != 0:
        fail("{} found no headers of its own: {}\nFix: {}".format(compiler, done.stderr.strip(), fix))
    folders = []
    reading = False
    for line in done.stderr.splitlines():
        if line.startswith("#include <...> search starts here:"):
            reading = True
        elif line.startswith("End of search list."):
            reading = False
        elif reading:
            # The path as the compiler names it in a dependency file, and the
            # folder it leads to.
            folder = line.strip().removesuffix(" (framework directory)")
            for each in [folder, str(rctx.path(folder).realpath)]:
                if each not in folders:
                    folders.append(each)
    if not folders:
        fail("{} named no folders of its own headers.\nFix: {}".format(compiler, fix))
    return folders

def _resource_share(rctx, compiler, fix):
    """Return the compiler's resource folder's share/, as named and as it leads.

    A sanitized compile records the sanitizer's ignore list there
    (asan_ignorelist.txt) among what it read, and Bazel's check of what a
    compile includes refuses an absolute path it was not told of.
    """
    done = rctx.execute([compiler, "-print-resource-dir"], timeout = 60)
    if done.return_code != 0:
        fail("{} named no resource folder: {}\nFix: {}".format(compiler, done.stderr.strip(), fix))
    share = done.stdout.strip() + "/share"
    real = str(rctx.path(share).realpath)
    return [share] if real == share else [share, real]

def _module_map(rctx, folders, fix):
    """Write module.modulemap, the toolchain's own module.

    Every header of the compiler's built-in folders, textual, so the layering
    check takes them as the system's (as rules_cc's
    generate_system_module_map.sh does).
    """
    real = []
    for folder in folders:
        path = str(rctx.path(folder).realpath)
        if path not in real:
            real.append(path)
    done = rctx.execute(
        ["/bin/sh", "-c", """set -eu
echo 'module "crosstool" [system] {'
for folder do
    find "$folder" -type f \\( -name "*.h" -o -name "*.def" -o -name "*.inc" -o -path "*/c++/*" \\)
done | LC_ALL=C sort -u | sed 's/^\\(.*\\)$/  textual header "\\1"/'
echo '}'
""", "sh"] + real,
        timeout = 120,
    )
    if done.return_code != 0:
        fail("The toolchain's module map could not be written: {}\nFix: {}".format(done.stderr.strip(), fix))
    rctx.file("module.modulemap", done.stdout)

def _sdk_folders(rctx, sdk):
    """Return the SDK's folder, as named and as it leads.

    A compile records its SDKSettings.json among what it read.
    """
    real = str(rctx.path(sdk).realpath)
    return [sdk] if real == sdk else [sdk, real]

def _developer(rctx, fix):
    """Return the developer folder xcrun takes: DEVELOPER_DIR, else xcode-select's."""
    named = rctx.getenv("DEVELOPER_DIR", "")
    if not named:
        named = _run(rctx, ["xcode-select", "--print-path"], fix)
    if named.endswith(".app"):
        named += "/Contents/Developer"

    # Watched, so another Xcode in the same place makes the repository again.
    rctx.watch(rctx.path(named).dirname.get_child("version.plist"))
    return named

def _write(rctx, macro, values):
    """Write the repository's BUILD file: one call of the toolchain's macro."""
    rctx.file("BUILD.bazel", """# Written by engine/bazel/toolchain/repos.bzl from what this machine has.
load("@@//engine/bazel/toolchain:{macro}.bzl", "sq_{macro}_tools")

sq_{macro}_tools(
{values}
)
""".format(macro = macro, values = "\n".join(["    {} = {},".format(k, repr(v)) for k, v in values.items()])))

def _apple_clang_impl(rctx):
    if rctx.os.name != "mac os x":
        # Xcode's clang is macOS's alone: names for the toolchain's labels,
        # which nothing builds elsewhere (it is incompatible there).
        rctx.file("module.modulemap", "")
        rctx.file("BUILD.bazel", """# Written by engine/bazel/toolchain/repos.bzl: Xcode's clang, macOS only.
exports_files(["module.modulemap"])

filegroup(name = "system", visibility = ["//visibility:public"])

filegroup(name = "tools", visibility = ["//visibility:public"])

filegroup(name = "symbolizer", visibility = ["//visibility:public"])
""")
        return
    developer = _developer(rctx, _XCODE_FIX)
    environment = {"DEVELOPER_DIR": developer}
    sdk = _run(rctx, ["xcrun", "--sdk", "macosx", "--show-sdk-path"], _XCODE_FIX, environment)
    clang = _run(rctx, ["xcrun", "--find", "clang"], _XCODE_FIX, environment)
    tools = {
        "clang": clang,
        "clang++": _run(rctx, ["xcrun", "--find", "clang++"], _XCODE_FIX, environment),
        "libtool": _run(rctx, ["xcrun", "--find", "libtool"], _XCODE_FIX, environment),
    }

    # Xcode's dsymutil, which a link run by a wrapper may ask for (wrapper.sh),
    # and its atos, AddressSanitizer's symbolizer under Xcode's clang
    # (engine/bazel/compile_test.bzl, sq_canary), linked to as the readers of
    # the locked LLVM are (llvm.bzl).
    dsymutil = _run(rctx, ["xcrun", "--find", "dsymutil"], _XCODE_FIX, environment)
    _tools(rctx, tools, dsymutil)
    rctx.symlink(_run(rctx, ["xcrun", "--find", "atos"], _XCODE_FIX, environment), "bin/atos")
    includes = _builtin_includes(rctx, clang, ["-isysroot", sdk], _XCODE_FIX)
    _module_map(rctx, includes, _XCODE_FIX)
    _write(rctx, "apple", {
        "sdk": sdk,
        "includes": includes + _sdk_folders(rctx, sdk) + _resource_share(rctx, clang, _XCODE_FIX),
    })

sq_apple_clang = repository_rule(
    implementation = _apple_clang_impl,
    environ = ["DEVELOPER_DIR"],
    local = True,
    doc = "Xcode's clang, its libtool and the SDK, as xcrun finds them under DEVELOPER_DIR.",
)

# The locked LLVM's readers and check tools, each linked into the repository's
# bin/ and a label of its own (llvm.bzl).
_LLVM_READERS = ["llvm-cov", "llvm-nm", "llvm-objdump", "llvm-profdata", "llvm-readelf", "llvm-symbolizer"]
_LLVM_CHECKS = ["clang-tidy", "clang-format"]

def _locked_llvm_impl(rctx):
    root = rctx.workspace_root.get_child("tools").get_child(".pixi").get_child("envs").get_child("default")
    clang = root.get_child("bin").get_child("clang")
    if not clang.exists:
        fail("The locked LLVM is not at {}.\nFix: bash tools/fetch.sh".format(root))
    rctx.watch(clang)

    # The starter's bytes need not move when its package is rebuilt (the trap
    # in HANDOFF.md); the lock names the package, so a moved lock makes the
    # built-in folders and the module map again.
    rctx.watch(rctx.workspace_root.get_child("tools").get_child("pixi.lock"))
    values = {}
    arguments = []
    if rctx.os.name == "mac os x":
        developer = _developer(rctx, _LLVM_FIX)
        values["sdk"] = _run(rctx, ["xcrun", "--sdk", "macosx", "--show-sdk-path"], _LLVM_FIX, {"DEVELOPER_DIR": developer})
        arguments = ["-isysroot", values["sdk"]]

        # Homebrew keeps libc++ in lib/c++, conda-forge in lib
        # (engine/cmake/toolchain-llvm.cmake).
        libcxx = root.get_child("lib").get_child("c++")
        values["libcxx"] = str(libcxx if libcxx.exists else root.get_child("lib"))
        archiver = "llvm-libtool-darwin"
    else:
        values["libcxx"] = str(root.get_child("lib"))
        archiver = "llvm-ar"

    # On macOS the locked dsymutil, which a link run by a wrapper may ask for
    # (wrapper.sh); none elsewhere, where a program holds its own debug lines.
    dsymutil = ""
    if rctx.os.name == "mac os x":
        tool = root.get_child("bin").get_child("dsymutil")
        if not tool.exists:
            fail("The locked dsymutil is not at {}.\nFix: bash tools/fetch.sh".format(tool))
        rctx.watch(tool)
        dsymutil = str(tool)
    _tools(rctx, {
        "clang": str(root.get_child("bin").get_child("clang")),
        "clang++": str(root.get_child("bin").get_child("clang++")),
        "archiver": str(root.get_child("bin").get_child(archiver)),
    }, dsymutil)

    # The readers the tests take (:nm, :objdump, :readelf), links to the
    # locked ones: llvm-nm and llvm-readelf read Mach-O and ELF alike, and
    # llvm-objdump a Mach-O program's libraries (hook_loaded_test);
    # llvm-symbolizer, AddressSanitizer's symbolizer under the locked LLVM
    # (:symbolizer); llvm-cov and llvm-profdata, which read the coverage
    # flavour's profiles (:cov, :profdata; //engine:coverage_test).
    # The check tools of the same LLVM, clang-tidy and clang-format
    # (:clang-tidy, :clang-format), which the checks' tests run.
    for name in _LLVM_READERS + _LLVM_CHECKS:
        tool = root.get_child("bin").get_child(name)
        if not tool.exists:
            fail("The locked {} is not at {}.\nFix: bash tools/fetch.sh".format(name, tool))
        rctx.watch(tool)
        rctx.symlink(tool, "bin/" + name)

    # The environment's records of its packages, beside the wrappers, as
    # they are beside the locked clang: engine/cmake/ccache.cmake finds them
    # from the compiler's folder, and checks the compiler by its packages
    # there (sq_compiler_packages), never by --version alone, which a
    # package built again need not move. DuckDB's step compiles through
    # these wrappers on Linux, and the sanitized DuckDB's on macOS
    # (//engine/bazel/duckdb:step_sanitized). The link is no input of either
    # step: a moved package still reruns it, through the tools' identity
    # (@sq_tools_identity) its tools carry.
    rctx.symlink(root.get_child("conda-meta"), "conda-meta")

    # The lock's sysroot on Linux, which conda's settings file names
    # (probe:conda_config_test); none on macOS.
    sysroot = ""
    if rctx.os.name == "linux":
        triple = {"amd64": "x86_64", "x86_64": "x86_64", "aarch64": "aarch64"}.get(rctx.os.arch, rctx.os.arch)
        sysroot = str(root.get_child(triple + "-conda-linux-gnu").get_child("sysroot"))
    rctx.file("defs.bzl", """# Written by engine/bazel/toolchain/repos.bzl.
SYSROOT = {}
""".format(repr(sysroot)))
    values["includes"] = _builtin_includes(rctx, str(clang), arguments, _LLVM_FIX)
    _module_map(rctx, values["includes"], _LLVM_FIX)
    if "sdk" in values:
        values["includes"] += _sdk_folders(rctx, values["sdk"])
    values["includes"] += _resource_share(rctx, str(clang), _LLVM_FIX)
    _write(rctx, "llvm", values)

sq_locked_llvm = repository_rule(
    implementation = _locked_llvm_impl,
    environ = ["DEVELOPER_DIR"],
    local = True,
    doc = "The locked LLVM of tools/.pixi/envs/default; on macOS the SDK as xcrun finds it.",
)

# The locked LLVM's binary tools on Linux, @sq_build_tools' :binutils: the
# names CMake looks for beside a Clang (CMakeFindBinUtils), the linker among
# them, so it finds none of the system's.
_LINUX_BINUTILS = [
    "llvm-ar",
    "llvm-ranlib",
    "llvm-nm",
    "llvm-objdump",
    "llvm-objcopy",
    "llvm-readelf",
    "llvm-strip",
    "llvm-addr2line",
    "llvm-dlltool",
    "ld.lld",
    # Which CMake looks for beside a Clang for C++ modules.
    "clang-scan-deps",
]

# Of those, what the steps name: the archiver and its index.
_LINUX_ARCHIVER = ["llvm-ar", "llvm-ranlib"]

# The store of DuckDB's step's ccache (docs/architecture/stores.md), bounded
# by ccache itself (step.sh); validation/_stores.py's DUCKDB_CCACHE names it.
_DUCKDB_CCACHE = "~/.cache/sqlearn/duckdb-ccache"

# The sanitized DuckDB's (//engine/bazel/duckdb:step_sanitized, macOS alone),
# a store of its own with its own bound, so neither step's objects evict the
# other's; validation/_stores.py's DUCKDB_SANITIZE_CCACHE names it.
_DUCKDB_SANITIZE_CCACHE = "~/.cache/sqlearn/duckdb-sanitize-ccache"

# The locked tools of @sq_build_tools, each a label of its own: CMake, Ninja
# and ccache, which DuckDB's step runs, the tools' identity among each one's
# files; include-what-you-use, actionlint and zizmor, which the checks' tests
# run, one file each (for $(rootpath)), the identity in its runfiles; and
# buildifier, a pinned release binary of tools/.pixi-bin (tools/checksums.txt),
# not the lock's, the same form.
_STEP_TOOLS = ["cmake", "ninja", "ccache"]
_CHECK_TOOLS = ["include-what-you-use", "actionlint", "zizmor"]
_PINNED_TOOLS = ["buildifier"]

# Where the lock's include-what-you-use keeps the mappings it ships
# (python3.8.imp among them), :iwyu_mappings.
_IWYU_MAPPINGS = "share/include-what-you-use"

def _build_tools_impl(rctx):
    environment = rctx.workspace_root.get_child("tools").get_child(".pixi").get_child("envs").get_child("default")
    root = environment.get_child("bin")
    for name in _STEP_TOOLS + _CHECK_TOOLS:
        tool = root.get_child(name)
        if not tool.exists:
            fail("The locked {} is not at {}.\nFix: bash tools/fetch.sh".format(name, tool))
        rctx.watch(tool)

        # A link, so the tool finds its own files by its real path, and
        # engine/cmake/tools.cmake knows it for the locked one.
        rctx.symlink(tool, "bin/" + name)

    pinned = rctx.workspace_root.get_child("tools").get_child(".pixi-bin")
    for name in _PINNED_TOOLS:
        tool = pinned.get_child(name)
        if not tool.exists:
            fail("The pinned {} is not at {}.\nFix: bash tools/fetch.sh".format(name, tool))
        rctx.watch(tool)
        rctx.symlink(tool, "bin/" + name)

    # On Linux the locked LLVM's archiver and binary tools too, which CMake
    # finds beside the locked Clang outside Bazel (engine/cmake/blas.cmake's
    # build, the wheel's): the steps give the archiver and its index
    # by name, and DuckDB's finds the rest on its PATH, where this folder comes
    # first. None on macOS, whose steps take Xcode's.
    binutils = []
    if rctx.os.name == "linux":
        for name in _LINUX_BINUTILS:
            tool = root.get_child(name)
            if not tool.exists and name in _LINUX_ARCHIVER:
                fail("The locked {} is not at {}.\nFix: bash tools/fetch.sh".format(name, tool))

            # Another the lock lacks is left out: CMake then finds the
            # system's, which the steps' paths tests refuse unless the step's
            # list of the system's tools names it (step_records.py's
            # DUCKDB_SYSTEM_TOOLS and OPENBLAS_SYSTEM_TOOLS name /usr/bin/nm,
            # objdump and strip, found and never run).
            if tool.exists:
                rctx.watch(tool)
                rctx.symlink(tool, "bin/" + name)
                binutils.append(name)

    # The mappings include-what-you-use ships, each linked, for its checks.
    shipped = environment.get_child(_IWYU_MAPPINGS)
    mappings = sorted([
        path.basename
        for path in (shipped.readdir() if shipped.exists else [])
        if path.basename.endswith(".imp")
    ])
    if not mappings:
        fail("The locked include-what-you-use ships no mapping at {}.\nFix: bash tools/fetch.sh".format(shipped))
    for name in mappings:
        mapping = shipped.get_child(name)
        rctx.watch(mapping)
        rctx.symlink(mapping, _IWYU_MAPPINGS + "/" + name)

    # The lock names the tools' packages: a moved lock makes this again.
    rctx.watch(rctx.workspace_root.get_child("tools").get_child("pixi.lock"))
    home = rctx.getenv("HOME", "")
    if not home:
        fail("HOME is not set, so DuckDB's ccache ({}) has no place.\nFix: run Bazel with HOME set".format(_DUCKDB_CCACHE))
    done = rctx.execute(["getconf", "_NPROCESSORS_ONLN"], timeout = 60)
    if done.return_code != 0 or not done.stdout.strip().isdigit():
        fail("This machine's cores could not be counted (getconf _NPROCESSORS_ONLN): {}\nFix: run Bazel with a PATH that holds getconf, the system's own (/usr/bin/getconf)".format(done.stderr.strip()))
    cores = int(done.stdout.strip())
    rctx.file("defs.bzl", """# Written by engine/bazel/toolchain/repos.bzl.
# The step's resource_set alone, never its command line: step.sh counts the
# cores itself, so the action's key is the same on any machine.
CORES = {cores}
CCACHE_STORE = "{store}"
CCACHE_SANITIZE_STORE = "{sanitize_store}"
""".format(
        cores = cores,
        store = _DUCKDB_CCACHE.replace("~", home, 1),
        sanitize_store = _DUCKDB_SANITIZE_CCACHE.replace("~", home, 1),
    ))
    rctx.file("BUILD.bazel", """# Written by engine/bazel/toolchain/repos.bzl: the locked CMake, Ninja and
# ccache (tools/.pixi/envs/default/bin), for DuckDB's step; include-what-you-use,
# its mappings, actionlint, zizmor and buildifier, for the checks. Each carries the tools'
# identity, so a tool that moves reruns what runs it.
package(default_visibility = ["//visibility:public"])

exports_files(["defs.bzl"])
""" + "".join(["""
filegroup(
    name = "{name}",
    srcs = [
        "bin/{name}",
        "@sq_tools_identity//:identity",
    ],
)
""".format(name = name) for name in _STEP_TOOLS]) + "".join(["""
filegroup(
    name = "{name}",
    srcs = ["bin/{name}"],
    data = ["@sq_tools_identity//:identity"],
)
""".format(name = name) for name in _CHECK_TOOLS + _PINNED_TOOLS]) + """
filegroup(
    name = "iwyu_mappings",
    srcs = {mappings},
    data = ["@sq_tools_identity//:identity"],
)
""".format(mappings = repr([_IWYU_MAPPINGS + "/" + name for name in mappings])) + """
# The locked LLVM's binary tools, on Linux alone; empty on macOS.
filegroup(
    name = "binutils",
    srcs = {srcs},
)
""".format(srcs = repr(["bin/" + name for name in binutils] + (["@sq_tools_identity//:identity"] if binutils else []))))

sq_build_tools = repository_rule(
    implementation = _build_tools_impl,
    environ = ["HOME"],
    local = True,
    doc = "The locked CMake, Ninja and ccache, for DuckDB's step; include-what-you-use, its mappings, actionlint, zizmor and buildifier, for the checks; the cores and ccache's two stores.",
)
