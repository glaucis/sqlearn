"""The repositories that make each compiler outside the workspace visible to
cc_tool (docs/specs/bazel.md, §6.2): @sq_apple_clang, Xcode's clang,
@sq_locked_llvm, the clang of tools/.pixi/envs/default (ADR 0084), and
@sq_msvc, Visual Studio's MSVC on Windows (part 8a's ruling 4); and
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
(apple.bzl, llvm.bzl, msvc.bzl), which writes the arguments by name.

On Windows no wrapper is written: Bazel starts an action's tool itself
(CreateProcess), which runs no shell script, and MSVC's line names no
execution root to put in place (msvc.bzl: no prefix map). There `_tools`
links the one folder of MSVC's tools as bin/, so cl.exe runs from beside the
files it loads.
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
    if rctx.os.name.startswith("windows"):
        # Each tool is the file of its name in one folder, linked as bin/:
        # cl.exe finds its compiler's DLLs beside it.
        folders = {str(rctx.path(tool).dirname): True for tool in tools.values()}
        named = [name for name, tool in tools.items() if rctx.path(tool).basename.lower() != name.lower()]
        if len(folders) != 1 or named:
            fail("The tools {} are not each its name in one folder.\nFix: give _tools the tools of one folder, by their own names".format(tools))
        rctx.symlink(folders.keys()[0], "bin")
        return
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

# The locked LLVM's labels on Windows, where tools/pixi.lock locks nothing
# (ADR 0084): names, so the packages that load @sq_locked_llvm//:defs.bzl or
# name one load there, as @sq_apple_clang's do on Linux. What uses one is not
# built on Windows (its checks, part 8a's ruling 9); the toolchain itself is
# incompatible there (engine/bazel/toolchain/BUILD.bazel).
_LLVM_ON_WINDOWS = """# Written by engine/bazel/toolchain/repos.bzl: the locked LLVM, which Windows has not.
package(default_visibility = ["//visibility:public"])

exports_files([
    "bin/clang++",
    "defs.bzl",
    "module.modulemap",
])
""" + "".join(["""
filegroup(name = "{}")
""".format(name) for name in [
    "clang-format",
    "clang-tidy",
    "cov",
    "nm",
    "objdump",
    "profdata",
    "readelf",
    "standard_library_run_path",
    "symbolizer",
    "system",
    "tools",
]])

def _locked_llvm_impl(rctx):
    if rctx.os.name.startswith("windows"):
        rctx.file("bin/clang++", "")
        rctx.file("module.modulemap", "")
        rctx.file("defs.bzl", "# Written by engine/bazel/toolchain/repos.bzl: no lock on Windows.\nSYSROOT = \"\"\n")
        rctx.file("BUILD.bazel", _LLVM_ON_WINDOWS)
        return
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
        #.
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

# MSVC (part 8a's ruling 4): Visual Studio's C++ tools of the image, found by
# vswhere, their environment from vcvarsall.bat for the machine's own
# processor, never a cross build. Each processor's name in the registry,
# vcvarsall.bat's argument for it, the component that holds its tools, and
# cl's banner's last words.
_MSVC_PROCESSORS = {
    "amd64": struct(registry = "AMD64", vcvarsall = "amd64", component = "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", banner = "for x64", asan = "x86_64"),
    "aarch64": struct(registry = "ARM64", vcvarsall = "arm64", component = "Microsoft.VisualStudio.Component.VC.Tools.ARM64", banner = "for ARM64", asan = "aarch64"),
}

# What vcvarsall.bat runs in: the system's own values alone, each read from
# Bazel's client, so the runner's tool cache, Git's folders and the job's
# variables (a PATH, an INCLUDE already set) cannot reach it. ComSpec,
# PATHEXT and PROCESSOR_ARCHITECTURE are the system's too: cmd starts its
# `for /f` commands by ComSpec and finds them by PATHEXT, and vcvarsall.bat
# reads the processor.
_MSVC_KEPT = ["SystemRoot", "ProgramData", "ProgramFiles", "ProgramFiles(x86)", "TEMP"]

# What the actions take of vcvarsall.bat's answer: INCLUDE, LIB, LIBPATH
# whole, and the PATH folders it added.
_MSVC_TAKEN = ["INCLUDE", "LIB", "LIBPATH"]

def _msvc_fix(processor):
    """Return MSVC's Fix: line for a processor, as registry names it."""
    return ("install Visual Studio's C++ tools for {} (the image's Visual Studio, as vswhere finds it); " +
            "on GitHub, a windows-2025 or windows-11-arm runner has them").format(processor)

def _msvc_env(rctx, name, processor):
    """Return a variable of Bazel's client, by any case Windows gives it."""
    for each in [name, name.upper(), name.lower()]:
        value = rctx.getenv(each, "")
        if value:
            return value
    fail("{} is not set where Bazel runs, and vcvarsall.bat reads it.\nFix: run Bazel with the system's {} set, which Windows sets; {}".format(name, name, _msvc_fix(processor)))

def _msvc_processor(rctx):
    """Return this machine's processor, failing when Bazel is not built for it."""
    wanted = _MSVC_PROCESSORS.get(rctx.os.arch)
    if wanted == None:
        fail("Bazel runs on {}, which MSVC's toolchain does not build for.\nFix: run Bazel on x64 or arm64 Windows, with Visual Studio's C++ tools for AMD64 or ARM64".format(rctx.os.arch))
    root = _msvc_env(rctx, "SystemRoot", wanted.registry)
    done = rctx.execute([
        root + "\\System32\\reg.exe",
        "query",
        "HKLM\\SYSTEM\\CurrentControlSet\\Control\\Session Manager\\Environment",
        "/v",
        "PROCESSOR_ARCHITECTURE",
    ], timeout = 60)
    found = ""
    for line in done.stdout.splitlines():
        words = [word for word in line.replace("\t", " ").split(" ") if word]
        if len(words) == 3 and words[0] == "PROCESSOR_ARCHITECTURE":
            found = words[2]
    if found != wanted.registry:
        # Git's bash is an emulated x64 program on arm64: a Bazel fetched
        # by its answer would be x64 too, and compile x64 objects that run
        # emulated (review focus 1).
        fail("Bazel runs as {} on a machine the registry says is {}: it would compile for the wrong processor.\nFix: bash tools/fetch.sh, which takes the Bazel of the registry's processor, whose Visual Studio's C++ tools for {} then build".format(wanted.registry, found or "unknown", found or "the machine's processor"))
    return wanted

def _msvc_sets(text, marker):
    """Return the variables cmd's `set` printed after a marker line, by upper-case name."""
    values = {}
    reading = False
    for line in text.splitlines():
        line = line.rstrip("\r")
        if line.startswith("::"):
            reading = line == marker
        elif reading and "=" in line:
            name, _, value = line.partition("=")
            values[name.upper()] = value
    return values

def _msvc_install(rctx, processor):
    """Return the folder of the Visual Studio vswhere finds with the processor's C++ tools."""
    vswhere = _msvc_env(rctx, "ProgramFiles(x86)", processor.registry) + "\\Microsoft Visual Studio\\Installer\\vswhere.exe"
    install = _run(rctx, [vswhere, "-latest", "-products", "*", "-requires", processor.component, "-property", "installationPath"], _msvc_fix(processor.registry))
    if not install:
        fail("vswhere finds no Visual Studio with {}.\nFix: {}".format(processor.component, _msvc_fix(processor.registry)))
    return struct(vswhere = vswhere, install = install)

def _msvc_impl(rctx):
    if not rctx.os.name.startswith("windows"):
        # MSVC is Windows' alone: its labels, each failing at use, which
        # nothing builds elsewhere (the toolchain is incompatible there).
        rctx.file("defs.bzl", """# Written by engine/bazel/toolchain/repos.bzl: MSVC, Windows only.
MSVC_ENV = {}
MSVC_VERSION = ""
ASAN_RUNTIME_DIR = ""
""")
        rctx.file("BUILD.bazel", """# Written by engine/bazel/toolchain/repos.bzl: MSVC, Windows only.
load("@@//engine/bazel/toolchain:msvc.bzl", "sq_msvc_elsewhere")

exports_files(["defs.bzl"])

sq_msvc_elsewhere(["cl", "link", "lib", "tools", "system", "material"])
""")
        return
    processor = _msvc_processor(rctx)
    root = _msvc_env(rctx, "SystemRoot", processor.registry)
    found = _msvc_install(rctx, processor)
    vswhere = found.vswhere
    install = found.install
    studio = _run(rctx, [vswhere, "-latest", "-products", "*", "-requires", processor.component, "-property", "catalog_productDisplayVersion"], _msvc_fix(processor.registry))
    vcvarsall = install + "\\VC\\Auxiliary\\Build\\vcvarsall.bat"
    if not rctx.path(vcvarsall).exists:
        fail("Visual Studio at {} has no vcvarsall.bat.\nFix: {}".format(install, _msvc_fix(processor.registry)))

    # Another Visual Studio there makes the repository again.
    rctx.watch(vcvarsall)

    # The script: every variable cleared, the system's own set, what that
    # gives printed, then vcvarsall.bat's answer printed.
    system_path = ";".join([root + "\\System32", root, root + "\\System32\\Wbem", root + "\\System32\\WindowsPowerShell\\v1.0\\"])
    kept = ["set \"{}={}\"".format(name, _msvc_env(rctx, name, processor.registry)) for name in _MSVC_KEPT]
    rctx.file("vcvars.bat", "\r\n".join([
        "@echo off",
        "for /f \"delims==\" %%v in ('set') do set \"%%v=\"",
    ] + kept + [
        "set \"ComSpec={}\\System32\\cmd.exe\"".format(root),
        "set \"PATHEXT=.COM;.EXE;.BAT;.CMD\"",
        "set \"PROCESSOR_ARCHITECTURE={}\"".format(processor.registry),
        "set \"PATH={}\"".format(system_path),
        "echo ::before",
        "set",
        "call \"{}\" {} >nul".format(vcvarsall, processor.vcvarsall),
        "if errorlevel 1 exit /b 1",
        "echo ::after",
        "set",
    ]) + "\r\n")
    done = rctx.execute([root + "\\System32\\cmd.exe", "/d", "/c", str(rctx.path("vcvars.bat")).replace("/", "\\")], timeout = 300)
    rctx.delete("vcvars.bat")
    if done.return_code != 0:
        fail("vcvarsall.bat {} failed: {}\nFix: {}".format(processor.vcvarsall, (done.stderr + done.stdout).strip()[-2000:], _msvc_fix(processor.registry)))
    before = _msvc_sets(done.stdout, "::before")
    after = _msvc_sets(done.stdout, "::after")
    env = {}
    for name in _MSVC_TAKEN:
        if not after.get(name):
            fail("vcvarsall.bat {} set no {}: MSVC's environment is not there.\nFix: {}".format(processor.vcvarsall, name, _msvc_fix(processor.registry)))
        env[name] = after[name]
    had = [folder.lower() for folder in before.get("PATH", "").split(";")]
    added = [folder for folder in after.get("PATH", "").split(";") if folder and folder.lower() not in had]
    env["PATH"] = ";".join(added)

    # The tools: cl.exe, link.exe and lib.exe of the first folder vcvarsall.bat
    # added that holds cl.exe, the compiler of its argument.
    tools = [folder for folder in added if rctx.path(folder + "\\cl.exe").exists]
    if not tools:
        fail("No folder vcvarsall.bat {} added holds cl.exe: {}.\nFix: {}".format(processor.vcvarsall, env["PATH"], _msvc_fix(processor.registry)))
    folder = tools[0]
    for name in ["cl.exe", "link.exe", "lib.exe"]:
        if not rctx.path(folder + "\\" + name).exists:
            fail("{} is not beside cl.exe in {}.\nFix: {}".format(name, folder, _msvc_fix(processor.registry)))
    _tools(rctx, {name: folder + "\\" + name for name in ["cl.exe", "link.exe", "lib.exe"]})

    # cl's banner: its version, and the processor it compiles for, which
    # must be the machine's (review focus 1).
    banner = rctx.execute([folder + "\\cl.exe"], environment = env | {"PATH": env["PATH"] + ";" + system_path}, timeout = 60)
    first = [line.strip() for line in (banner.stderr + banner.stdout).splitlines() if "Version" in line]
    if not first or not first[0].endswith(processor.banner):
        fail("cl.exe of {} does not compile {}: {}.\nFix: {}".format(folder, processor.banner, first[0] if first else (banner.stderr + banner.stdout).strip(), _msvc_fix(processor.registry)))
    version = first[0].split("Version ")[1].split(" ")[0]

    # AddressSanitizer's runtime, which a dev test program loads (part 8a's
    # task 4): the folder of the processor's DLL, among those added; empty
    # when none holds it, and the canary of task 4 then fails.
    asan = [each for each in added if rctx.path("{}\\clang_rt.asan_dynamic-{}.dll".format(each, processor.asan)).exists]

    rctx.file("defs.bzl", """# Written by engine/bazel/toolchain/repos.bzl from vcvarsall.bat {arch}.
# The environment of every action of MSVC's toolchain.
MSVC_ENV = {env}
# cl's version, from its banner.
MSVC_VERSION = {version}
# The folder of clang_rt.asan_dynamic-{asan}.dll, or empty.
ASAN_RUNTIME_DIR = {asan_dir}
""".format(
        arch = processor.vcvarsall,
        env = repr(env),
        version = repr(version),
        asan = processor.asan,
        asan_dir = repr(asan[0] if asan else ""),
    ))

    # What the tools' identity reads of MSVC (identity.bzl): Visual Studio,
    # cl's banner and the environment the toolchain takes.
    rctx.file("material", "\n".join([
        "vcvarsall.bat " + processor.vcvarsall,
        "Visual Studio " + studio,
        first[0],
    ] + ["{}={}".format(name, env[name]) for name in _MSVC_TAKEN + ["PATH"]]) + "\n")
    rctx.file("BUILD.bazel", """# Written by engine/bazel/toolchain/repos.bzl from vcvarsall.bat {arch}.
load("@@//engine/bazel/toolchain:msvc.bzl", "sq_msvc_tools")

exports_files(["defs.bzl"])

sq_msvc_tools(
    env = {env},
    includes = {includes},
)
""".format(
        arch = processor.vcvarsall,
        env = repr(env),
        includes = repr([each for each in env["INCLUDE"].split(";") if each]),
    ))

sq_msvc = repository_rule(
    implementation = _msvc_impl,
    local = True,
    doc = "MSVC of the image's Visual Studio on Windows, for the machine's processor: its tools and vcvarsall.bat's environment; elsewhere labels that fail at use.",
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

# The store of DuckDB's step's ccache (docs/architecture/stores.md), a folder
# of the cache root, bounded by ccache itself (step.sh); validation/_stores.py's
# DUCKDB_CCACHE names it.
_DUCKDB_CCACHE = "duckdb-ccache"

# The sanitized DuckDB's (//engine/bazel/duckdb:step_sanitized, macOS alone),
# a store of its own with its own bound, so neither step's objects evict the
# other's; validation/_stores.py's DUCKDB_SANITIZE_CCACHE names it.
_DUCKDB_SANITIZE_CCACHE = "duckdb-sanitize-ccache"

def _cache_root(rctx):
    """Return the cache root, SQ_CACHE as .bazelrc.cache gives it (--repo_env).

    Read from the rc file, never the caller's environment, so a bare
    tools/bin/bazel and a just command give the same value and nothing is
    fetched again at a switch; read through getenv, so a change refetches.
    With none, refused: no guess at the old folder under the home.
    """
    root = rctx.getenv("SQ_CACHE", "").replace("\\", "/").rstrip("/")
    if not root:
        fail("SQ_CACHE is not set for Bazel's repository rules, so DuckDB's ccache ({}) has no place: .bazelrc.cache, which gives it, is missing or old.\nFix: run Bazel as tools/bin/bazel, which writes it (on Windows: bash tools/bazel_cache_rc.sh \"$PWD\" first)".format(_DUCKDB_CCACHE))
    return root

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

# @sq_build_tools' labels on Windows, where tools/pixi.lock locks nothing
# (ADR 0084): the checks' tools are names with no file, so the packages that
# name one load there, as @sq_locked_llvm's are (_LLVM_ON_WINDOWS); no check
# runs on Windows (part 8a's ruling 9), nor BLAS (ruling 10). DuckDB's step's
# CMake, Ninja and ccache are the image's, written by _windows_build_tools.
_BUILD_TOOLS_ON_WINDOWS = """# Written by engine/bazel/toolchain/repos.bzl: Visual Studio's CMake and Ninja, the PATH's ccache.
package(default_visibility = ["//visibility:public"])

exports_files(["defs.bzl"])
""" + "".join(["""
filegroup(name = "{}")
""".format(name) for name in _CHECK_TOOLS + _PINNED_TOOLS + [
    "binutils",
    "iwyu_mappings",
]]) + "".join(["""
filegroup(
    name = "{name}",
    srcs = [
        "{name}/bin/{name}.exe",
        "@sq_tools_identity//:identity",
    ],
)
""".format(name = name) for name in _STEP_TOOLS])

# The ccache of `just runner tools` (just/tools.just), the one DuckDB's step
# takes on Windows: its version, as `ccache --version` prints it first.
_WINDOWS_CCACHE = "4.14.3"

# Where Visual Studio keeps the CMake and Ninja it ships, under its folder
# (part 8a's ruling 3): each linked whole, so cmake.exe finds its share/
# beside its bin/.
_WINDOWS_CMAKE = "\\Common7\\IDE\\CommonExtensions\\Microsoft\\CMake\\CMake"
_WINDOWS_NINJA = "\\Common7\\IDE\\CommonExtensions\\Microsoft\\CMake\\Ninja"

def _windows_build_tools(rctx):
    """Write @sq_build_tools on Windows: Visual Studio's CMake and Ninja, the PATH's ccache.

    The step's tools, each a folder linked as <tool>/bin, so its labels end as
    elsewhere (bin/<tool>.exe): CMake and Ninja of the Visual Studio vswhere
    finds with the processor's C++ tools, as @sq_msvc's; ccache from the PATH,
    `just runner tools`' pinned zip, refused at any other version. The cores
    from NUMBER_OF_PROCESSORS, the store in the cache root (SQ_CACHE, in
    Windows' spelling), which actions/cache saves (stores.md), and what the step's shell needs on
    its PATH: Git's own tools beside the bash Bazel runs (BAZEL_SH), and the
    system's. The checks' tools are labels with no file: no check runs on
    Windows (part 8a's ruling 9).
    """
    processor = _msvc_processor(rctx)
    install = _msvc_install(rctx, processor).install
    for name, folder, program in [
        ("cmake", install + _WINDOWS_CMAKE, "bin\\cmake.exe"),
        ("ninja", install + _WINDOWS_NINJA, "ninja.exe"),
    ]:
        if not rctx.path(folder + "\\" + program).exists:
            fail("Visual Studio at {} has no {} ({}).\nFix: {}, with its C++ CMake tools".format(install, name, folder + "\\" + program, _msvc_fix(processor.registry)))
        rctx.watch(folder + "\\" + program)
        rctx.symlink(folder, name if name == "cmake" else name + "/bin")
    ccache = rctx.which("ccache")
    if ccache == None:
        fail("ccache is not on the PATH Bazel sees, and DuckDB's step compiles through it.\nFix: just runner tools <X64|ARM64>, which installs the pinned ccache {} and puts it on the PATH".format(_WINDOWS_CCACHE))
    done = rctx.execute([str(ccache), "--version"], timeout = 60)
    first = done.stdout.strip().splitlines()[0].strip() if done.stdout.strip() else ""
    if done.return_code != 0 or first != "ccache version " + _WINDOWS_CCACHE:
        fail("The ccache at {} says '{}', not ccache version {}.\nFix: just runner tools <X64|ARM64>, which installs the pinned ccache {} and puts it first on the PATH".format(ccache, first or done.stderr.strip(), _WINDOWS_CCACHE, _WINDOWS_CCACHE))
    rctx.watch(ccache)
    rctx.symlink(ccache.dirname, "ccache/bin")
    cores = rctx.getenv("NUMBER_OF_PROCESSORS", "")
    if not cores.isdigit() or int(cores) < 1:
        fail("NUMBER_OF_PROCESSORS is '{}', so this machine's cores are not known.\nFix: run Bazel with the system's NUMBER_OF_PROCESSORS, which Windows sets; {}".format(cores, _msvc_fix(processor.registry)))
    profile = rctx.getenv("USERPROFILE", "").replace("\\", "/")
    if not profile:
        fail("USERPROFILE is not set, without which DuckDB's step's compiler cache refuses to run.\nFix: run Bazel with the system's USERPROFILE, which Windows sets; {}".format(_msvc_fix(processor.registry)))
    cache_root = _cache_root(rctx)
    shell = rctx.getenv("BAZEL_SH", "").replace("/", "\\")
    if not shell.lower().endswith("\\bin\\bash.exe"):
        fail("BAZEL_SH is {}, not Git for Windows' bin\\bash.exe, beside whose usr\\bin DuckDB's step finds its shell's tools.\nFix: set BAZEL_SH to Git's bash, as bazel.yml does; {}".format(shell, _msvc_fix(processor.registry)))
    git_tools = shell.rpartition("\\bin\\")[0] + "\\usr\\bin"
    root = _msvc_env(rctx, "SystemRoot", processor.registry)
    rctx.file("defs.bzl", """# Written by engine/bazel/toolchain/repos.bzl on Windows.
# The step's resource_set alone, never its command line or environment.
CORES = {cores}
CCACHE_STORE = "{store}"
CCACHE_SANITIZE_STORE = ""
# What DuckDB's step adds to MSVC's environment (engine/bazel/duckdb/step.bzl):
# its shell's tools and the system's after MSVC's PATH, the processor, which
# CMake reads as CMAKE_SYSTEM_PROCESSOR, and the user's profile, which ccache
# refuses to run without (run 47660765041); the same on every runner.
STEP_ENV = {env}
""".format(
        cores = int(cores),
        store = cache_root + "/" + _DUCKDB_CCACHE,
        env = repr({
            "PATH": ";".join([git_tools, root + "\\System32", root]),
            "PROCESSOR_ARCHITECTURE": processor.registry,
            "USERPROFILE": profile.replace("/", "\\"),
        }),
    ))
    rctx.file("BUILD.bazel", _BUILD_TOOLS_ON_WINDOWS)

def _build_tools_impl(rctx):
    if rctx.os.name.startswith("windows"):
        _windows_build_tools(rctx)
        return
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
    # found beside the locked Clang outside Bazel: the steps give the archiver and its index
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
    cache_root = _cache_root(rctx)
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
# Windows' alone (engine/bazel/duckdb/step.bzl).
STEP_ENV = {{}}
""".format(
        cores = cores,
        store = cache_root + "/" + _DUCKDB_CCACHE,
        sanitize_store = cache_root + "/" + _DUCKDB_SANITIZE_CCACHE,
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
    environ = ["SQ_CACHE"],
    local = True,
    doc = "The locked CMake, Ninja and ccache, for DuckDB's step; include-what-you-use, its mappings, actionlint, zizmor and buildifier, for the checks; the cores and ccache's two stores.",
)
