"""The repositories that make each compiler outside the workspace visible to
cc_tool (docs/specs/bazel.md, §6.2): @sq_apple_clang, Xcode's clang, and
@sq_locked_llvm, the clang of tools/.pixi/envs/default (ADR 0084); and
@sq_build_tools, the locked CMake, Ninja and ccache that DuckDB's step runs
(engine/bazel/duckdb/step.bzl), with this machine's cores and the step's
ccache store.

Each writes, for each tool, a small wrapper that runs the tool by its absolute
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

_WRAPPER = """#!/bin/sh
# Written by engine/bazel/toolchain/repos.bzl: runs {tool} with the arguments
# Bazel gives, the word __BAZEL_EXECUTION_ROOT__ replaced by the folder the
# action runs in, in the arguments and in a params file (@file) an argument
# names, which is read from a copy. Nothing else is added.
set -u
root=$(pwd -P)
PWD=$root
export PWD
word=__BAZEL_EXECUTION_ROOT__

# replace TEXT NEEDLE WITH: TEXT with every NEEDLE replaced by WITH, by the
# shell alone, so no character of WITH (as & or |) is read as syntax.
replace() {{
    rest=$1
    made=
    while :; do
        case $rest in
        *"$2"*)
            made=$made${{rest%%"$2"*}}$3
            rest=${{rest#*"$2"}}
            ;;
        *)
            break
            ;;
        esac
    done
    printf '%s' "$made$rest"
}}

copies=
count=0
output=
previous=
for argument do
    shift
    case $argument in
    *"$word"*)
        argument=$(replace "$argument" "$word" "$root")
        ;;
    @*)
        # A params file with the word: a copy with the root in its place,
        # each line so changed quoted, as clang reads a response file.
        file=${{argument#@}}
        if [ -f "$file" ] && grep -qF "$word" "$file"; then
            if [ -z "$copies" ]; then
                copies=$(mktemp -d "${{TMPDIR:-/tmp}}/sq_params.XXXXXX")
            fi
            count=$((count + 1))
            copy=$copies/$count.params
            while IFS= read -r line || [ -n "$line" ]; do
                case $line in
                *"$word"*)
                    line=$(replace "$line" "$word" "$root")
                    line=$(replace "$line" '\\' '\\\\')
                    line=$(replace "$line" '"' '\\"')
                    line="\\"$line\\""
                    ;;
                esac
                printf '%s\\n' "$line"
            done <"$file" >"$copy"
            argument=@$copy
        fi
        ;;
    esac
    if [ "$previous" = -o ]; then
        output=$argument
    fi
    previous=$argument
    set -- "$@" "$argument"
done
case $output in
*.processed) ;;
*)
    if [ -z "$copies" ]; then
        exec "{tool}" "$@"
    fi
    ;;
esac
status=0
"{tool}" "$@" || status=$?
if [ -n "$copies" ]; then
    rm -f "$copies"/*.params
    rmdir "$copies"
fi
case $output in
*.processed)
    # A header parsed alone (-fsyntax-only) writes nothing, and Bazel wants
    # the output it declared: an empty file, once the parse passed.
    if [ "$status" -eq 0 ]; then
        : >"$output"
    fi
    ;;
esac
exit "$status"
"""


def _run(rctx, command, environment = {}):
    """Return a command's output, stripped; fail with a Fix: line when it fails."""
    done = rctx.execute(command, environment = environment, timeout = 60)
    if done.return_code != 0:
        fail("{} failed: {}\nFix: install an Xcode of a build tools/expected.toml accepts, then sudo xcode-select --switch to it".format(
            " ".join([str(c) for c in command]),
            done.stderr.strip(),
        ))
    return done.stdout.strip()

def _wrap(rctx, name, tool):
    """Write the wrapper bin/<name> for the tool at an absolute path."""
    rctx.file("bin/" + name, _WRAPPER.format(tool = tool), executable = True)

def _builtin_includes(rctx, compiler, arguments):
    """Return the folders the compiler searches for <...> headers by itself."""
    done = rctx.execute(
        [compiler, "-E", "-x", "c++", "-v", "/dev/null", "-o", "/dev/null"] + arguments,
        timeout = 60,
    )
    if done.return_code != 0:
        fail("{} found no headers of its own: {}".format(compiler, done.stderr.strip()))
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
        fail("{} named no folders of its own headers".format(compiler))
    return folders

def _resource_share(rctx, compiler):
    """Return the compiler's resource folder's share/, as named and as it
    leads: a sanitized compile records the sanitizer's ignore list there
    (asan_ignorelist.txt) among what it read, and Bazel's check of what a
    compile includes refuses an absolute path it was not told of."""
    done = rctx.execute([compiler, "-print-resource-dir"], timeout = 60)
    if done.return_code != 0:
        fail("{} named no resource folder: {}".format(compiler, done.stderr.strip()))
    share = done.stdout.strip() + "/share"
    real = str(rctx.path(share).realpath)
    return [share] if real == share else [share, real]

def _module_map(rctx, folders):
    """Write module.modulemap, the toolchain's own module: every header of the
    compiler's built-in folders, textual, so the layering check takes them as
    the system's (as rules_cc's generate_system_module_map.sh does)."""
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
        fail("The toolchain's module map could not be written: {}".format(done.stderr.strip()))
    rctx.file("module.modulemap", done.stdout)

def _sdk_folders(rctx, sdk):
    """Return the SDK's folder, as named and as it leads: a compile records its
    SDKSettings.json among what it read."""
    real = str(rctx.path(sdk).realpath)
    return [sdk] if real == sdk else [sdk, real]

def _developer(rctx):
    """Return the developer folder xcrun takes: DEVELOPER_DIR, else xcode-select's."""
    named = rctx.getenv("DEVELOPER_DIR", "")
    if not named:
        named = _run(rctx, ["xcode-select", "--print-path"])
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
""")
        return
    developer = _developer(rctx)
    environment = {"DEVELOPER_DIR": developer}
    sdk = _run(rctx, ["xcrun", "--sdk", "macosx", "--show-sdk-path"], environment)
    clang = _run(rctx, ["xcrun", "--find", "clang"], environment)
    tools = {
        "clang": clang,
        "clang++": _run(rctx, ["xcrun", "--find", "clang++"], environment),
        "libtool": _run(rctx, ["xcrun", "--find", "libtool"], environment),
    }
    for name, tool in tools.items():
        _wrap(rctx, name, tool)
    includes = _builtin_includes(rctx, clang, ["-isysroot", sdk])
    _module_map(rctx, includes)
    _write(rctx, "apple", {
        "sdk": sdk,
        "includes": includes + _sdk_folders(rctx, sdk) + _resource_share(rctx, clang),
    })

sq_apple_clang = repository_rule(
    implementation = _apple_clang_impl,
    environ = ["DEVELOPER_DIR"],
    local = True,
    doc = "Xcode's clang, its libtool and the SDK, as xcrun finds them under DEVELOPER_DIR.",
)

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
    values = {"root": str(root)}
    arguments = []
    if rctx.os.name == "mac os x":
        developer = _developer(rctx)
        values["sdk"] = _run(rctx, ["xcrun", "--sdk", "macosx", "--show-sdk-path"], {"DEVELOPER_DIR": developer})
        arguments = ["-isysroot", values["sdk"]]

        # Homebrew keeps libc++ in lib/c++, conda-forge in lib
        # (engine/cmake/toolchain-llvm.cmake).
        libcxx = root.get_child("lib").get_child("c++")
        values["libcxx"] = str(libcxx if libcxx.exists else root.get_child("lib"))
        archiver = "llvm-libtool-darwin"
    else:
        values["libcxx"] = str(root.get_child("lib"))
        archiver = "llvm-ar"
    for name in ["clang", "clang++"]:
        _wrap(rctx, name, str(root.get_child("bin").get_child(name)))
    _wrap(rctx, "archiver", str(root.get_child("bin").get_child(archiver)))
    values["includes"] = _builtin_includes(rctx, str(clang), arguments)
    _module_map(rctx, values["includes"])
    if "sdk" in values:
        values["includes"] += _sdk_folders(rctx, values["sdk"])
    values["includes"] += _resource_share(rctx, str(clang))
    _write(rctx, "llvm", values)

sq_locked_llvm = repository_rule(
    implementation = _locked_llvm_impl,
    environ = ["DEVELOPER_DIR"],
    local = True,
    doc = "The locked LLVM of tools/.pixi/envs/default; on macOS the SDK as xcrun finds it.",
)

# The store of DuckDB's step's ccache (docs/architecture/stores.md), bounded
# by ccache itself (step.sh); validation/_stores.py's DUCKDB_CCACHE names it.
_DUCKDB_CCACHE = "~/.cache/sqlearn/duckdb-ccache"

def _build_tools_impl(rctx):
    root = rctx.workspace_root.get_child("tools").get_child(".pixi").get_child("envs").get_child("default").get_child("bin")
    for name in ["cmake", "ninja", "ccache"]:
        tool = root.get_child(name)
        if not tool.exists:
            fail("The locked {} is not at {}.\nFix: bash tools/fetch.sh".format(name, tool))
        rctx.watch(tool)

        # A link, so the tool finds its own files by its real path, and
        # engine/cmake/tools.cmake knows it for the locked one.
        rctx.symlink(tool, "bin/" + name)

    # The lock names the tools' packages: a moved lock makes this again.
    rctx.watch(rctx.workspace_root.get_child("tools").get_child("pixi.lock"))
    home = rctx.getenv("HOME", "")
    if not home:
        fail("HOME is not set, so DuckDB's ccache ({}) has no place.\nFix: run Bazel with HOME set".format(_DUCKDB_CCACHE))
    done = rctx.execute(["getconf", "_NPROCESSORS_ONLN"], timeout = 60)
    if done.return_code != 0 or not done.stdout.strip().isdigit():
        fail("This machine's cores could not be counted (getconf _NPROCESSORS_ONLN): {}".format(done.stderr.strip()))
    cores = int(done.stdout.strip())
    rctx.file("defs.bzl", """# Written by engine/bazel/toolchain/repos.bzl.
CORES = {cores}
CCACHE_STORE = "{store}"
""".format(cores = cores, store = _DUCKDB_CCACHE.replace("~", home, 1)))
    rctx.file("BUILD.bazel", """# Written by engine/bazel/toolchain/repos.bzl: the locked CMake, Ninja and
# ccache (tools/.pixi/envs/default/bin), for DuckDB's step. Each carries the
# tools' identity, so a tool that moves reruns the step.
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
""".format(name = name) for name in ["cmake", "ninja", "ccache"]]))

sq_build_tools = repository_rule(
    implementation = _build_tools_impl,
    environ = ["HOME"],
    local = True,
    doc = "The locked CMake, Ninja and ccache, for DuckDB's step; its cores and ccache's store.",
)
