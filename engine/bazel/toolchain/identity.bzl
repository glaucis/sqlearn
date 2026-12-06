"""The tools' identity as an input of both C++ toolchains (docs/specs/bazel.md,
§6.2): the repository @sq_tools_identity holds one file, `identity`, the
SHA-256 of this machine's part of tools/pixi.lock (each package's URL and
SHA-256), of the packages installed under tools/.pixi (one line a package,
`installed <name>`), of tools/expected.toml and of `xcodebuild -version`.
Every tool of the toolchains has it among its inputs, so a tool that moves
reruns every compile and link, as validation/_tools.py's identity does for
the checks.

Bazel does not track a tool outside the workspace by itself: the compiler's
bytes behind its 190 KB starter, the SDK's headers. The repository is made
again when one of the files it reads changes (each is watched), or when
DEVELOPER_DIR does.

The tools that run are those installed, not those the lock names: a package
installed and not locked, or locked and not installed, fails the repository
with `Fix: bash tools/fetch.sh` (installed.bzl), and the folder conda-meta,
one file a package installed, is watched.
"""

load(":installed.bzl", "sq_installed_problems")

# pixi's name for this machine's platform, as validation/_tools.py's place().
_PLACES = {
    ("mac os x", "aarch64"): "osx-arm64",
    ("linux", "amd64"): "linux-64",
    ("linux", "x86_64"): "linux-64",
    ("linux", "aarch64"): "linux-aarch64",
}

def _locked(text, place):
    """Return this place's packages in tools/pixi.lock, each `<url> <sha256>`."""
    urls = []
    digests = {}
    part = ""
    where = ""
    url = ""
    for line in text.split("\n"):
        if line and not line.startswith((" ", "-")):
            part = line
            where = ""
        elif part == "environments:" and line.startswith("      ") and line.endswith(":") and not line.startswith("      -"):
            where = line.strip().removesuffix(":")
        elif part == "environments:" and where == place and line.startswith("      - conda: "):
            urls.append(line.removeprefix("      - conda: "))
        elif part == "packages:" and line.startswith("- conda: "):
            url = line.removeprefix("- conda: ")
        elif part == "packages:" and line.startswith("  sha256: ") and url:
            digests[url] = line.removeprefix("  sha256: ")
    if not urls:
        fail("tools/pixi.lock locks nothing for {}.\nFix: bash tools/fetch.sh, after a lock that names this place".format(place))
    lines = []
    for each in urls:
        if each not in digests:
            fail("tools/pixi.lock has no SHA-256 of {}.\nFix: lock the tools again as docs/architecture/setup.md says, then bash tools/fetch.sh".format(each))
        lines.append("{} {}".format(each, digests[each]))
    return lines

def sq_digest(rctx, path):
    """Return the SHA-256 of a file, by the system's own program.

    Args:
        rctx: The repository rule's context, which runs the program.
        path: The file.

    Returns:
        Its SHA-256, in hexadecimal.
    """
    if rctx.os.name == "mac os x":
        command = ["/usr/bin/shasum", "-a", "256", str(path)]
        fix = "/usr/bin/shasum is macOS's own: repair the system's, or run Bazel where it is"
    else:
        command = ["sha256sum", str(path)]
        fix = "install coreutils, whose sha256sum Bazel finds on the PATH"
    done = rctx.execute(command, timeout = 60)
    if done.return_code != 0:
        fail("{} failed: {}\nFix: {}".format(" ".join(command), done.stderr.strip(), fix))
    return done.stdout.split(" ")[0]

def _installed(rctx, tools, locked):
    """Return the packages installed under tools/.pixi, sorted; fail when they are not the lock's."""
    meta = tools.get_child(".pixi").get_child("envs").get_child("default").get_child("conda-meta")
    if not meta.exists:
        fail("No tools are installed: {} is missing.\nFix: bash tools/fetch.sh".format(meta))

    # A package installed or taken away makes the repository again.
    rctx.watch_tree(meta)
    installed = sorted([each.basename for each in meta.readdir() if each.basename.endswith(".json")])
    problems = sq_installed_problems(locked, installed)
    if problems:
        # The last line of problems is installed.bzl's Fix: line; it is
        # written here too, so this call says how to fix it.
        fail("The tools installed are not tools/pixi.lock's:\n" + "\n".join(problems[:-1]) + "\nFix: bash tools/fetch.sh")
    return [name.removesuffix(".json") for name in installed]

def _impl(rctx):
    place = _PLACES.get((rctx.os.name, rctx.os.arch))
    if place == None:
        fail("No tools are locked for {} on {}.\nFix: build on macOS arm64, Linux x86-64 or Linux aarch64, the places tools/pixi.lock names (Windows waits for #89)".format(rctx.os.name, rctx.os.arch))
    tools = rctx.workspace_root.get_child("tools")
    lock = tools.get_child("pixi.lock")
    expected = tools.get_child("expected.toml")
    rctx.watch(lock)
    rctx.watch(expected)
    locked = _locked(rctx.read(lock), place)
    material = [place] + locked + ["installed " + name for name in _installed(rctx, tools, locked)]
    material.append("tools/expected.toml " + rctx.read(expected))
    if rctx.os.name == "mac os x":
        environment = {}
        developer = rctx.getenv("DEVELOPER_DIR", "")
        if developer:
            environment["DEVELOPER_DIR"] = developer
        else:
            done = rctx.execute(["xcode-select", "--print-path"], timeout = 60)
            developer = done.stdout.strip()
        if developer:
            # Another Xcode in the same place makes the repository again.
            rctx.watch(rctx.path(developer.removesuffix("/")).dirname.get_child("version.plist"))
        done = rctx.execute(["xcodebuild", "-version"], environment = environment, timeout = 60)
        if done.return_code != 0:
            fail("xcodebuild -version failed: {}\nFix: install an Xcode of a build tools/expected.toml accepts, then sudo xcode-select --switch to it".format(done.stderr.strip()))
        material.append("xcodebuild -version " + done.stdout.strip())
    rctx.file("material", "\n".join(material) + "\n")
    identity = sq_digest(rctx, rctx.path("material"))
    rctx.delete("material")
    rctx.file("identity", identity + "\n")
    rctx.file("BUILD.bazel", """# Written by engine/bazel/toolchain/identity.bzl.
exports_files(["identity"])
""")

sq_tools_identity = repository_rule(
    implementation = _impl,
    environ = ["DEVELOPER_DIR"],
    local = True,
    doc = "The digest of this machine's tools, an input of every C++ tool.",
)
