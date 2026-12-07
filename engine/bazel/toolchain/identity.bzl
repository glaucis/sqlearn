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

On Windows, which tools/pixi.lock does not name (ADR 0084), the tools are the
image's and unlocked, and the identity holds their versions instead (part
8a's ruling 3): Visual Studio's version, cl's banner and the environment
vcvarsall.bat gave the toolchain (@sq_msvc//:material), and what
`cmake --version`, `ninja --version` (Visual Studio's, on that PATH) and
`ccache --version` (the PATH's, `just runner tools`' pinned zip) print. A
moved image reruns every action of the tools.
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
    if rctx.os.name.startswith("windows"):
        # Windows' own program: certutil prints the digest on its second line.
        command = [rctx.getenv("SYSTEMROOT", "C:\\Windows") + "\\System32\\certutil.exe", "-hashfile", str(path), "SHA256"]
        done = rctx.execute(command, timeout = 60)
        lines = done.stdout.strip().splitlines()
        digest = lines[1].strip().replace(" ", "").lower() if done.return_code == 0 and len(lines) > 1 else ""
        if len(digest) != 64:
            fail("{} failed: {}\nFix: certutil.exe is Windows' own: repair the system's, or run Bazel where it is".format(" ".join(command), (done.stderr + done.stdout).strip()))
        return digest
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

# pixi's names of the Windows places, which tools/pixi.lock does not lock.
_WINDOWS = {
    "amd64": "win-64",
    "aarch64": "win-arm64",
}

def _windows_material(rctx):
    """Return Windows' material: MSVC's, then the versions of CMake, Ninja and ccache."""
    place = _WINDOWS.get(rctx.os.arch)
    if place == None:
        fail("No tools are known for {} on {}.\nFix: build on Windows x64 or arm64, with Visual Studio's C++ tools for the processor".format(rctx.os.name, rctx.os.arch))
    msvc = rctx.read(Label("@sq_msvc//:material"))
    path = ""
    for line in msvc.splitlines():
        if line.startswith("PATH="):
            path = line.removeprefix("PATH=")
    material = [place, msvc.strip()]
    for name, fix in [
        ("cmake", "install Visual Studio's CMake (its C++ CMake tools component), which vcvarsall.bat puts on the PATH"),
        ("ninja", "install Visual Studio's Ninja (its C++ CMake tools component), which vcvarsall.bat puts on the PATH"),
    ]:
        found = [each for each in path.split(";") if each and rctx.path(each + "\\" + name + ".exe").exists]
        if not found:
            fail("No folder of MSVC's PATH holds {}.exe: {}.\nFix: {}".format(name, path, fix))
        material.append(_version(rctx, found[0] + "\\" + name + ".exe", fix))
    ccache = rctx.which("ccache")
    if ccache == None:
        fail("ccache is not on the PATH Bazel sees.\nFix: just runner tools <X64|ARM64>, which installs the pinned ccache and puts it on the PATH")
    material.append(_version(rctx, str(ccache), "just runner tools <X64|ARM64>, which installs the pinned ccache"))
    return material

def _version(rctx, program, fix):
    """Return the first line a program prints for --version."""
    done = rctx.execute([program, "--version"], timeout = 60)
    if done.return_code != 0 or not done.stdout.strip():
        fail("{} --version failed: {}\nFix: {}".format(program, done.stderr.strip(), fix))
    return done.stdout.strip().splitlines()[0].strip()

def _impl(rctx):
    if rctx.os.name.startswith("windows"):
        material = _windows_material(rctx)
        rctx.file("material", "\n".join(material) + "\n")
        identity = sq_digest(rctx, rctx.path("material"))
        rctx.delete("material")
        rctx.file("identity", identity + "\n")
        rctx.file("BUILD.bazel", """# Written by engine/bazel/toolchain/identity.bzl.
exports_files(["identity"])
""")
        return
    place = _PLACES.get((rctx.os.name, rctx.os.arch))
    if place == None:
        fail("No tools are locked for {} on {}.\nFix: build on macOS arm64, Linux x86-64 or Linux aarch64, the places tools/pixi.lock names, or Windows x64 or arm64 with Visual Studio".format(rctx.os.name, rctx.os.arch))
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
