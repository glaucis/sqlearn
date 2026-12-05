"""@sq_mull: Mull's runner, reporter and frontend plugin for LLVM 23, from
Mull's GitHub release for macOS arm64 (docs/specs/bazel.md; Bazel's form of
just/fetch.just's _fetch-mull, which part 7 retires).

The two archives are downloaded once into Bazel's repository cache
(docs/architecture/stores.md), each checked against its SHA-256 below. The
plugin names Homebrew's LLVM by its path; it is led to the locked LLVM's
libraries (tools/.pixi/envs/default/lib), the clang it is loaded into, with
`install_name_tool`, and signed again with `codesign`, as _fetch-mull does:
two LLVMs in one clang would not work. A moved lock, or the libraries
themselves, make the repository again.

Mull exists on macOS alone here, as `just fetch local mull`: elsewhere the
repository holds the same names with no file, and nothing builds the
flavour mutate there (engine/bazel/flags.bzl).

The pins are just/fetch.just's: //engine/bazel/tests:mull_pins_test holds
them equal until part 7 deletes that recipe.
"""

# Mull's release, and the SHA-256 of each archive (just/fetch.just's
# mull_version, mull_runner_sha256 and mull_plugin_sha256).
MULL_VERSION = "0.39.1"
MULL_RUNNER_SHA256 = "2ffeb4d0d91199c4c7588b26f018e70a057b2fd784f01421bcbdea0592106e3b"
MULL_PLUGIN_SHA256 = "73521db507f6483b01cb72a263f7c3079164b34c77a771fbc873d87df7ba04bd"

_RELEASE = "https://github.com/mull-project/mull/releases/download/" + MULL_VERSION

# The runner and reporter, and the plugin for LLVM 23, each built on macOS
# 26.7.2 (the archives' names, as just/fetch.just's).
_RUNNER = "Mull-{}-macOS-aarch64-26.7.2.zip".format(MULL_VERSION)
_PLUGIN_ARCHIVE = "Mull-23-{}-LLVM-23.1.4-macOS-aarch64-26.7.2.zip".format(MULL_VERSION)

_PLUGIN = "lib/mull-ir-frontend-23"

# The LLVM libraries the plugin loads: Homebrew's in the release, the locked
# LLVM's once led.
_LIBRARIES = [
    "libLLVM",
    "libclang-cpp",
]
_HOMEBREW = "/opt/homebrew/opt/llvm/lib/{}.23.1.dylib"

_FIX = "bash tools/fetch.sh, which installs the locked LLVM 23"

_BUILD = """# Written by engine/bazel/toolchain/mull.bzl: Mull {version}{where}.
package(default_visibility = ["//visibility:public"])

# The frontend plugin, -fpass-plugin's (engine/bazel/flags.bzl, mutate).
filegroup(
    name = "plugin",
    srcs = {plugin},
)

# mull-runner and mull-reporter (validation/_mutate.py, //engine:mutate_test).
filegroup(
    name = "runner",
    srcs = {runner},
)

filegroup(
    name = "reporter",
    srcs = {reporter},
)
"""

def _run(rctx, command, what):
    done = rctx.execute(command, timeout = 120)
    if done.return_code != 0:
        fail("{} failed: {}\nFix: {}".format(what, done.stderr.strip(), _FIX))
    return done.stdout

def _mull_impl(rctx):
    if rctx.os.name != "mac os x" or rctx.os.arch not in ["aarch64", "arm64"]:
        rctx.file("BUILD.bazel", _BUILD.format(
            version = MULL_VERSION,
            where = ", macOS arm64's alone: none here",
            plugin = [],
            runner = [],
            reporter = [],
        ))
        return
    lib = rctx.workspace_root.get_child("tools").get_child(".pixi").get_child("envs").get_child("default").get_child("lib")
    locked = {}
    for library in _LIBRARIES:
        path = lib.get_child(library + ".23.1.dylib")
        if not path.exists:
            fail("The locked LLVM's {} is not at {}.\nFix: {}".format(library, path, _FIX))
        rctx.watch(path)
        locked[library] = str(path)
    rctx.watch(rctx.workspace_root.get_child("tools").get_child("pixi.lock"))

    for archive, sha256 in [(_RUNNER, MULL_RUNNER_SHA256), (_PLUGIN_ARCHIVE, MULL_PLUGIN_SHA256)]:
        rctx.download_and_extract(
            url = _RELEASE + "/" + archive,
            sha256 = sha256,
            type = "zip",
        )
    for library in _LIBRARIES:
        _run(rctx, ["install_name_tool", "-change", _HOMEBREW.format(library), locked[library], _PLUGIN], "install_name_tool on Mull's plugin")
    _run(rctx, ["codesign", "--force", "--sign", "-", _PLUGIN], "codesign on Mull's plugin")
    named = _run(rctx, ["otool", "-L", _PLUGIN], "otool -L on Mull's plugin")
    for library in _LIBRARIES:
        if locked[library] + " " not in named:
            fail("Mull's plugin does not name {}: it names\n{}\nFix: see with otool -L what it names, and lead that here (engine/bazel/toolchain/mull.bzl)".format(locked[library], named))
    rctx.file("BUILD.bazel", _BUILD.format(
        version = MULL_VERSION,
        where = ", its plugin led to the locked LLVM",
        plugin = repr([_PLUGIN]),
        runner = repr(["bin/mull-runner"]),
        reporter = repr(["bin/mull-reporter"]),
    ))

sq_mull = repository_rule(
    implementation = _mull_impl,
    doc = "Mull's runner, reporter and LLVM 23 plugin, macOS arm64 alone, the plugin led to the locked LLVM.",
)
