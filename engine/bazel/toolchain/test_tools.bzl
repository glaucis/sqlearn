"""The tests' tools (docs/plans/archived/2026-12-04-bazel-part-3-python-tests-and-wheel.md,
"Settled before this plan"): the repository @sq_test_tools makes visible to
the Python tests what they run by name beside Bazel's own Python:

- `bin/just` and `bin/uv`, links to the programs found on the PATH Bazel's
  client sees (Homebrew's on this Mac: both start everything else, so they
  are outside tools/pixi.lock);
- `git`, a link to the git found there, which //engine/bazel/tests:pins_test
  runs (the system's: the checkout needs it before any lock);
- `tools_bin`, a link to the checkout's tools/bin, the locked tools;
- `versions`, the three lines `just --version`, `uv --version` and
  `git --version` print;
- `identity`, the SHA-256 of the tools' identity (@sq_tools_identity) and of
  `versions`: every Python test has it among its inputs, so a moved tool
  reruns them.

On Windows each link is named with `.exe`, as Windows finds a program on the
PATH (`bin/just.exe`), and `bin/just`, `bin/uv` and `bin/git` are aliases of
them, so every label is the same on every place (part 8b's task 10).

It is not part of the C++ toolchains' identity: a moved uv need not recompile
the C++. The repository is made again when PATH or DEVELOPER_DIR changes, when
a program found moves (each is watched where it really is), or when the tools'
identity does.
"""

load(":identity.bzl", "sq_digest")

# Each program the tests take from the PATH, and how it is installed.
_PROGRAMS = {
    "just": "brew install just",
    "uv": "brew install uv",
    "git": "install git",
}

# On Windows, each program's label as on every other place.
_ALIAS = """
alias(
    name = "bin/{name}",
    actual = "bin/{name}.exe",
)
"""

def _impl(rctx):
    windows = rctx.os.name.startswith("windows")
    suffix = ".exe" if windows else ""
    lines = []
    for name, fix in _PROGRAMS.items():
        program = rctx.which(name)
        if program == None:
            fail("{} is not on the PATH Bazel sees ({}).\nFix: {}".format(name, rctx.getenv("PATH", ""), fix))

        # The program itself, not Homebrew's link to it: an upgrade moves it.
        rctx.watch(program.realpath)
        rctx.symlink(program, "bin/" + name + suffix)
        done = rctx.execute([str(program), "--version"], timeout = 60)
        if done.return_code != 0:
            fail("{} --version failed: {}\nFix: {}".format(program, done.stderr.strip(), fix))
        lines.append(done.stdout.strip())
    rctx.file("versions", "\n".join(lines) + "\n")

    tools_bin = rctx.workspace_root.get_child("tools").get_child("bin")
    if not tools_bin.exists:
        fail("The locked tools are not at {}.\nFix: bash tools/fetch.sh".format(tools_bin))
    rctx.symlink(tools_bin, "tools_bin")

    identity = rctx.path(rctx.attr.identity)
    rctx.file("material", rctx.read(identity) + rctx.read("versions"))
    digest = sq_digest(rctx, rctx.path("material"))
    rctx.delete("material")
    rctx.file("identity", digest + "\n")
    rctx.file("BUILD.bazel", """# Written by engine/bazel/toolchain/test_tools.bzl.
package(default_visibility = ["//visibility:public"])

filegroup(
    name = "bin",
    srcs = [
        "bin/just{suffix}",
        "bin/uv{suffix}",
    ],
)

# git, for the tests that read the checkout's state, the identity in its
# runfiles.
filegroup(
    name = "git",
    srcs = ["bin/git{suffix}"],
    data = ["identity"],
)

# The link itself is the target: a folder, as a source file is.
exports_files([
    "identity",
    "tools_bin",
    "versions",
])
{aliases}""".format(suffix = suffix, aliases = "".join([_ALIAS.format(name = name) for name in _PROGRAMS]) if windows else ""))

sq_test_tools = repository_rule(
    implementation = _impl,
    attrs = {
        "identity": attr.label(
            default = "@sq_tools_identity//:identity",
            allow_single_file = True,
            doc = "The tools' identity, which this repository's identity includes.",
        ),
    },
    environ = [
        "PATH",
        "DEVELOPER_DIR",
    ],
    local = True,
    doc = "just, uv and git from the PATH, the checkout's tools/bin, their versions and an identity, for the tests.",
)
