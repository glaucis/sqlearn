"""The CMake presets name the builds spec §3.9 lists, and none of them, nor
the flag files they read, turns on fast math."""

import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from validation import _llvm

REPO = Path(__file__).resolve().parents[2]

WHEEL_BUILD = Path("build") / sys.implementation.cache_tag
"""CMake's build of the wheel (``build/<cache tag>``), until it goes."""
ENGINE = REPO / "engine"
PRESETS = ENGINE / "CMakePresets.json"

# Flags that let the compiler change a floating-point result (ADR 0063).
FAST_MATH = re.compile(
    r"-ffast-math|-Ofast|-funsafe-math-optimizations|-fassociative-math"
    r"|-freciprocal-math|-ffinite-math-only|-fno-signed-zeros"
)


def _configure_presets() -> dict[str, dict[str, Any]]:
    """Return the configure presets of CMakePresets.json, by name."""
    data = json.loads(PRESETS.read_text())
    return {p["name"]: p for p in data["configurePresets"]}


def test_every_preset_named_in_the_spec_exists() -> None:
    """Spec §3.9's presets, and llvm-dev, are in CMakePresets.json."""
    assert {"dev", "debug", "release", "profile", "llvm-dev"} <= set(
        _configure_presets()
    )


def test_every_preset_builds_in_its_own_directory() -> None:
    """Each preset builds in engine/build/<preset>."""
    presets = _configure_presets()
    for name, preset in presets.items():
        if preset.get("hidden"):
            continue
        binary_dir = preset.get("binaryDir")
        parent = preset
        while binary_dir is None and "inherits" in parent:
            inherits = parent["inherits"]
            parent = presets[inherits if isinstance(inherits, str) else inherits[0]]
            binary_dir = parent.get("binaryDir")
        assert binary_dir == "${sourceDir}/build/${presetName}", name


def _our_cmake_files() -> list[Path]:
    """Every CMake file of ours under engine/: git lists only the files this
    repository tracks, so no submodule's (DuckDB, nanobind, the test libraries)
    is among them."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "engine"],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split("\0")
    return sorted(
        REPO / name
        for name in listed
        if name and name.endswith((".cmake", "CMakeLists.txt"))
    )


def _code(text: str) -> str:
    """Return `text` without its # comments."""
    return "\n".join(line.split("#", 1)[0] for line in text.splitlines())


def _wheel_defines() -> str:
    """Return pyproject.toml's [tool.scikit-build.cmake.define] table, as text."""
    text = (REPO / "pyproject.toml").read_text()
    start = text.index("[tool.scikit-build.cmake.define]")
    end = text.find("\n[", start + 1)
    return text[start : end if end != -1 else len(text)]


def test_the_sql_tests_program_is_built_for_the_wheels_macos() -> None:
    """The sqllogic preset's macOS deployment target is the wheel's, so the SQL
    tests run what ships. It was expected to let ccache serve files both
    builds compile alike; measured, it does not (13 hits of 1,642 in run
    46300063853, issue #91)."""
    pyproject = tomllib.loads((REPO / "pyproject.toml").read_text())
    overrides = pyproject["tool"]["scikit-build"]["overrides"]
    wheel = next(
        o["cmake"]["define"]["CMAKE_OSX_DEPLOYMENT_TARGET"]
        for o in overrides
        if o["if"].get("platform-system") == "^darwin$"
    )
    cache = _configure_presets()["sqllogic"]["cacheVariables"]
    assert cache.get("CMAKE_OSX_DEPLOYMENT_TARGET") == wheel == "27.0"


def test_no_preset_sets_fast_math() -> None:
    """No preset, no CMake file of ours and no define of the wheel's build has a
    flag that changes floating-point results."""
    files = _our_cmake_files()
    assert ENGINE / "extension" / "CMakeLists.txt" in files
    assert ENGINE / "extension" / "sqlearn_config.cmake" in files
    assert ENGINE / "tests" / "CMakeLists.txt" in files
    texts = [PRESETS.read_text(), _wheel_defines()]
    texts += [p.read_text() for p in files]
    for text in texts:
        assert not FAST_MATH.search(_code(text))


def test_our_sources_never_contract_to_fma() -> None:
    """Our sources compile with FMA contraction off (spec §3.9): warnings.cmake
    sets it in code, not in a comment, and gives it to every target."""
    code = _code((ENGINE / "cmake" / "warnings.cmake").read_text())
    assert re.search(r"set\(\s*SQ_FP_OPTIONS\s+-ffp-contract=off\s*\)", code)
    function = code[code.index("function(sq_target_warnings") :]
    assert "${SQ_FP_OPTIONS}" in function.split("endfunction()")[0]


def _wheel_build(name: str) -> list[Path]:
    """The file `name` of the wheel's build, in a list, or an empty list.

    That build's folder alone: `just test local python sweep` leaves a coverage build
    beside it in build/, whose name sorts first.
    """
    found = REPO / WHEEL_BUILD / name
    return [found] if found.is_file() else []


def _sq_warnings(build: Path) -> list[str]:
    """Return the flags of SQ_WARNINGS in warnings.cmake that `build` takes:
    every compiler's, then Clang's additions when its compiler is Clang
    (-Wlifetime-safety only where the compiler took it, the cache says)."""
    code = _code((ENGINE / "cmake" / "warnings.cmake").read_text())
    flags = re.search(r"set\(\s*SQ_WARNINGS\s+(.*?)\)", code, re.S)
    assert flags
    found: list[str] = flags.group(1).split()
    assert "-Wconversion" in found and "-Werror" in found
    if not _is_clang(build):
        return found
    for added in re.findall(r"list\(APPEND SQ_WARNINGS ([^)]*)\)", code):
        found += added.split()
    if _cached(build, "SQ_TAKES_LIFETIME_SAFETY") != "1":
        found.remove("-Wlifetime-safety")
    return found


def _cached(build: Path, name: str) -> str:
    """Return the value `build`'s CMake cache holds for `name`, or ""."""
    text = (build / "CMakeCache.txt").read_text()
    match = re.search(rf"^{name}:\w+=(.*)$", text, re.M)
    return str(match.group(1)) if match else ""


def _is_clang(build: Path) -> bool:
    """Return whether `build`'s C++ compiler is Clang (Apple's or LLVM's)."""
    found = sorted(build.glob("CMakeFiles/*/CMakeCXXCompiler.cmake"))
    assert found, build
    return bool(re.search(r'CMAKE_CXX_COMPILER_ID "\w*Clang"', found[0].read_text()))


def test_the_wheel_compiles_our_sources_with_the_strict_flags() -> None:
    """The wheel's build gives the groups, bindings and extension the strict flags
    its compiler has, with Clang's -Wunsafe-buffer-usage off in the raw layer
    alone (ADR 0065), and its standard library's hardening."""
    builds = _wheel_build("compile_commands.json")
    if not builds:
        pytest.skip("no wheel build here yet: uv sync makes one")
    commands = json.loads(builds[0].read_text())
    ours = [
        c
        for c in commands
        if c["file"].startswith(str(ENGINE / "src"))
        or c["file"].startswith(str(ENGINE / "extension"))
    ]
    files = {Path(c["file"]).name for c in ours}
    assert {
        "error.cpp",
        "parse_version.cpp",
        "version.cpp",
        "buffer.cpp",
        "module.cpp",
        "connection.cpp",
        "sqlearn_extension.cpp",
    } <= files
    build = builds[0].parent
    raw = str(ENGINE / "src" / "raw")
    warnings = _sq_warnings(build)
    clang = _is_clang(build)
    # The standard library's own checks: libc++'s fast mode, or libstdc++'s
    # assertions (hardening.cmake).
    if _cached(build, "SQ_STDLIB_IS_LIBCXX") == "1":
        hardening = "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_FAST"
    else:
        hardening = "-D_GLIBCXX_ASSERTIONS"
    for command in ours:
        flags = command["command"].split()
        for flag in (*warnings, "-ffp-contract=off"):
            assert flag in flags, (command["file"], flag)
        if clang:
            in_raw = command["file"].startswith(raw)
            assert ("-Wunsafe-buffer-usage" in flags) != in_raw, command["file"]
        assert hardening in flags, command["file"]


def test_the_wheel_compiles_our_sources_with_the_release_hardening() -> None:
    """The wheel's build gives our sources OpenSSF's release hardening: fortified
    libc calls, the stack protector, and on arm64 branch protection."""
    builds = _wheel_build("compile_commands.json")
    if not builds:
        pytest.skip("no wheel build here yet: uv sync makes one")
    wanted = ["-U_FORTIFY_SOURCE", "-D_FORTIFY_SOURCE=3", "-fstack-protector-strong"]
    if platform.machine() in {"arm64", "aarch64"}:
        wanted.append("-mbranch-protection=standard")
    for build in builds:
        commands = json.loads(build.read_text())
        ours = [c for c in commands if c["file"].startswith(str(ENGINE / "src"))]
        assert ours, build
        for command in ours:
            flags = command["command"].split()
            for flag in wanted:
                assert flag in flags, (build, command["file"], flag)
            fortify = flags.index("-D_FORTIFY_SOURCE=3")
            assert flags.index("-U_FORTIFY_SOURCE") < fortify, (build, command["file"])


TEST_ONLY = re.compile(
    r"-fsanitize\S*|-DSQ_CRASH_TEST_HOOKS\S*"
    r"|\S*third_party/(?:catch2|rapidcheck|nanobench)\S*"
)
"""What only a test build has: a sanitizer, the crash group's test hooks, and
the include paths of the test-only libraries (Catch2, RapidCheck, nanobench)."""


OURS = ("src", "extension", "tests", "fuzz", "bench")
"""The directories of engine/ that hold our sources."""

DEBUG_LEVEL = re.compile(r"-g(?:[0-3]|line-tables-only|line-directives-only)?")
"""A flag that sets the level of debug information (not -grecord-command-line,
which says what to record)."""


def _builds() -> list[tuple[Path, str, list[dict[str, Any]]]]:
    """Each build here with a compile database: its directory, its CMake build
    type and its commands on our sources."""
    found = []
    for database in sorted(
        [
            *(ENGINE / "build").glob("*/compile_commands.json"),
            *(REPO / "build").glob("*/compile_commands.json"),
        ]
    ):
        cache = database.parent / "CMakeCache.txt"
        if not cache.exists():
            continue
        match = re.search(r"^CMAKE_BUILD_TYPE:\w+=(.*)$", cache.read_text(), re.M)
        build_type = match.group(1) if match else ""
        ours = [
            c
            for c in json.loads(database.read_text())
            if any(c["file"].startswith(str(ENGINE / d) + "/") for d in OURS)
        ]
        if ours:
            found.append((database.parent, build_type, ours))
    if not found:
        pytest.skip("no build here yet: uv sync or just build local engine makes one")
    return found


def test_our_compile_lines_carry_one_optimisation_level() -> None:
    """Our sources get the flavour's optimisation and debug levels alone, not
    CMake's build-type defaults beside them: one -O and at most one debug
    level on each line."""
    for build, _, ours in _builds():
        for command in ours:
            flags = command["command"].split()
            levels = [f for f in flags if f.startswith("-O")]
            debug = [f for f in flags if DEBUG_LEVEL.fullmatch(f)]
            assert len(levels) == 1, (build.name, command["file"], levels)
            assert len(debug) <= 1, (build.name, command["file"], debug)


def test_assert_is_off_exactly_where_the_build_type_turns_it_off() -> None:
    """-DNDEBUG reaches our sources where CMake's build type gives it to
    DuckDB's (every type but Debug), so the inline functions of DuckDB's
    headers compile alike in our objects and in DuckDB's."""
    for build, build_type, ours in _builds():
        wanted = build_type not in ("", "Debug")
        for command in ours:
            has = "-DNDEBUG" in command["command"].split()
            assert has == wanted, (build.name, build_type, command["file"])


def test_the_wheel_build_has_nothing_of_the_test_builds() -> None:
    """No compile command of the wheel's build sanitizes, turns on the crash
    group's test hooks, or reads a test-only library's headers: those never
    ship."""
    builds = _wheel_build("compile_commands.json")
    if not builds:
        pytest.skip("no wheel build here yet: uv sync makes one")
    for build in builds:
        commands = json.loads(build.read_text())
        assert commands, build
        found = [
            (c["file"], m.group(0))
            for c in commands
            for m in TEST_ONLY.finditer(c["command"])
        ]
        assert found == [], (build, found[:5])


def test_the_optimised_flavours_alone_carry_the_release_hardening() -> None:
    """release and profile take the hardening; _FORTIFY_SOURCE needs optimisation,
    so the dev, debug and sanitizer flavours go without it."""
    text = (ENGINE / "cmake" / "hardening.cmake").read_text()
    code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    branches = re.split(r'\n(?:else)?if\(SQ_FLAVOR STREQUAL "', code)
    flavours = {b.split('"', 1)[0]: b for b in branches[1:]}
    assert set(flavours) >= {
        "dev",
        "debug",
        "release",
        "profile",
        "tsan",
        "lsan",
        "tysan",
    }
    for name, body in flavours.items():
        assert ("${SQ_RELEASE_HARDENING}" in body) == (name in {"release", "profile"})


def _stack_clash_probe(tmp_path: Path, compiler: str) -> tuple[bool, str]:
    """Configure a scratch project reading hardening.cmake with `compiler`;
    return the stack clash probe's result and the release hardening."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.29)\n"
        "project(probe LANGUAGES CXX)\n"
        f'include("{(ENGINE / "cmake" / "hardening.cmake").as_posix()}")\n'
        'message(STATUS "PROBE=${SQ_TAKES_STACK_CLASH_PROTECTION}")\n'
        'message(STATUS "HARDENING=${SQ_RELEASE_HARDENING}")\n'
    )
    done = subprocess.run(
        [
            "cmake",
            "-S",
            str(project),
            "-B",
            str(tmp_path / "build"),
            "-G",
            "Ninja",
            f"-DCMAKE_CXX_COMPILER={compiler}",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    lines = done.stdout.splitlines()
    probe = next(x for x in lines if "-- PROBE=" in x).split("=", 1)[1]
    hardening = next(x for x in lines if "-- HARDENING=" in x).split("=", 1)[1]
    return probe in {"1", "ON", "TRUE"}, hardening


@pytest.mark.skipif(
    shutil.which("cmake") is None or shutil.which("ninja") is None,
    reason="cmake and ninja: just doctor",
)
@pytest.mark.parametrize(
    ("compiler", "takes"),
    [
        # Apple clang ignores it on arm64 macOS, and says so as a warning.
        ("c++", False),
        # The locked one on Linux takes it.
        ("locked", True),
    ],
)
def test_the_stack_clash_probe_asks_each_compiler_its_own_way(
    tmp_path: Path, compiler: str, takes: bool
) -> None:
    """The probe passes Clang's -Werror for an unused argument to Clang alone;
    GCC refuses that option, which made the probe false on GCC every time."""
    if compiler == "locked":
        if sys.platform != "linux":
            pytest.skip("Clang on Linux")
        compiler = str(_llvm.bin_dir() / "clang++")
    elif shutil.which(compiler) is None:
        pytest.skip(f"no {compiler} here")
    if compiler == "c++" and not (
        sys.platform == "darwin" and platform.machine() == "arm64"
    ):
        pytest.skip("Apple clang on arm64 macOS")
    found, hardening = _stack_clash_probe(tmp_path, shutil.which(compiler) or "")
    assert found == takes
    assert ("-fstack-clash-protection" in hardening) == takes


BINDINGS_DEFINES = re.compile(
    r"-D(?:DUCKDB_STATIC_BUILD|NB_DOMAIN=\S+|Py_LIMITED_API=\S+)"
)
"""The definitions the bindings' headers are compiled with: DuckDB's static
build, nanobind's domain and Python's stable ABI."""


def _bindings_units(database: Path) -> dict[str, list[str]]:
    """Each headers-alone unit of the bindings in `database`, with its
    arguments."""
    if not database.exists():
        return {}
    return {
        Path(c["file"]).name: shlex.split(c["command"])
        for c in json.loads(database.read_text())
        if "/headers_alone/bindings/" in c["file"]
    }


SITE_PACKAGES = re.compile(r"^.*/lib/python3\.\d+/site-packages/")
"""An environment's site-packages: `just python=all test local python` builds the wheel
from .venvs/py3.X while llvm-dev reads .venv's, the same locked packages."""

PYTHON_HEADERS = re.compile(r"^.*/include/python3\.\d+$")
"""CPython's headers, which that recipe's wheel build takes from the Python it
runs: the stable ABI they are read for is Py_LIMITED_API, compared apart."""


def _what_a_unit_sees(arguments: list[str]) -> tuple[set[str], set[str]]:
    """A unit's system include directories and its bindings' definitions, a
    directory in an environment's site-packages named by its package alone,
    and CPython's headers by what they are."""
    systems = {
        PYTHON_HEADERS.sub(
            "<python-headers>", SITE_PACKAGES.sub("<site-packages>/", arguments[i + 1])
        )
        for i, a in enumerate(arguments)
        if a == "-isystem"
    }
    return systems, {a for a in arguments if BINDINGS_DEFINES.fullmatch(a)}


def test_headers_alone_builds_the_bindings_headers() -> None:
    """llvm-dev, the build `just check local headers` uses, has a unit for each header
    under engine/src/bindings/, so they build alone with the locked LLVM too, not
    only in the wheel's build with Apple clang."""
    database = ENGINE / "build" / "llvm-dev" / "compile_commands.json"
    if not database.exists():
        pytest.skip("no llvm-dev build here yet: just check local headers makes one")
    headers = sorted(p.stem for p in (ENGINE / "src" / "bindings").glob("*.hpp"))
    assert headers
    units = sorted(Path(name).stem for name in _bindings_units(database))
    assert units == headers


def test_the_bindings_headers_alone_see_what_the_wheel_gives_them() -> None:
    """Each bindings unit of llvm-dev sees the system include directories and
    the definitions the wheel's build gives the same unit, so the two cannot
    drift apart."""
    llvm = _bindings_units(ENGINE / "build" / "llvm-dev" / "compile_commands.json")
    wheels = _wheel_build("compile_commands.json")
    if not llvm or not wheels:
        pytest.skip("needs an llvm-dev build and a wheel build here")
    wheel = _bindings_units(wheels[0])
    assert wheel
    for name, arguments in wheel.items():
        assert name in llvm, name
        assert _what_a_unit_sees(llvm[name]) == _what_a_unit_sees(arguments), name


def test_clangd_reads_bazels_compile_database() -> None:
    """The root .clangd points clangd at the root's compile_commands.json,
    Bazel's, which ``just build local database`` writes, and at no CMake
    database (ruling 13 of part 7a)."""
    text = (REPO / ".clangd").read_text()
    found = re.findall(r"^\s*CompilationDatabase:\s*(\S+)\s*$", text, re.MULTILINE)
    assert found == ["."]


def test_link_options_go_only_on_targets_that_link(tmp_path: Path) -> None:
    """sq_target_flavor gives link options to a program, a shared library and a
    module, and to no static or object library: a PRIVATE link option does
    nothing on those (the guard is by type, so an interface library gets none)."""
    cmake = shutil.which("cmake")
    if cmake is None:
        pytest.skip("no cmake here")
    (tmp_path / "CMakeLists.txt").write_text(
        f"""cmake_minimum_required(VERSION 3.25)
project(probe CXX)
set(SQ_FLAVOR dev CACHE STRING "")
include({(ENGINE / "cmake" / "hardening.cmake").as_posix()})
file(WRITE ${{CMAKE_BINARY_DIR}}/main.cpp "int main() {{ return 0; }}")
file(WRITE ${{CMAKE_BINARY_DIR}}/lib.cpp "int f() {{ return 0; }}")
add_executable(t_exe ${{CMAKE_BINARY_DIR}}/main.cpp)
add_library(t_shared SHARED ${{CMAKE_BINARY_DIR}}/lib.cpp)
add_library(t_module MODULE ${{CMAKE_BINARY_DIR}}/lib.cpp)
add_library(t_static STATIC ${{CMAKE_BINARY_DIR}}/lib.cpp)
add_library(t_object OBJECT ${{CMAKE_BINARY_DIR}}/lib.cpp)
foreach(t t_exe t_shared t_module t_static t_object)
  sq_target_flavor(${{t}})
  get_target_property(opts ${{t}} LINK_OPTIONS)
  get_target_property(iopts ${{t}} INTERFACE_LINK_OPTIONS)
  message(STATUS "PROBE ${{t}} link=[${{opts}}] interface=[${{iopts}}]")
endforeach()
"""
    )
    done = subprocess.run(
        [cmake, "-S", str(tmp_path), "-B", str(tmp_path / "b")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    probes = dict(
        re.findall(r"PROBE (\w+) (link=\[.*?\] interface=\[.*?\])", done.stdout)
    )
    assert set(probes) == {
        "t_exe",
        "t_shared",
        "t_module",
        "t_static",
        "t_object",
    }
    for linked in ("t_exe", "t_shared", "t_module"):
        assert "-fsanitize=address" in probes[linked], probes[linked]
    for unlinked in ("t_static", "t_object"):
        assert "-fsanitize" not in probes[unlinked], probes[unlinked]


@pytest.mark.skipif(
    not (_llvm.bin_dir() / "clang++").exists(), reason="bash tools/fetch.sh"
)
def test_no_source_is_scanned_for_modules(tmp_path: Path) -> None:
    """We have none. Where Clang has its library's, CMake would compile them beside
    ours, and the checks would read another's source as the wheel's."""
    build = tmp_path / "build"
    subprocess.run(
        [
            "cmake",
            "--preset",
            "llvm-dev",
            "-B",
            str(build),
            "-DSQ_HEADERS_ALONE_BINDINGS=OFF",
        ],
        cwd=ENGINE,
        check=True,
        capture_output=True,
    )
    files = [
        entry["file"]
        for entry in json.loads((build / "compile_commands.json").read_text())
    ]
    assert str(ENGINE / "src" / "core" / "version.cpp") in files
    inside = (f"{ENGINE}/", f"{build}/")
    assert [file for file in files if not file.startswith(inside)] == []
    assert "CXX_SCAN" not in (build / "build.ninja").read_text()


@pytest.mark.skipif(sys.platform != "linux", reason="Clang alone is Linux's rule")
@pytest.mark.parametrize("preset", sorted({*_configure_presets()} - {"base", "mutate"}))
def test_every_preset_compiles_with_the_locked_clang(
    tmp_path: Path, preset: str
) -> None:
    """ADR 0085, and dev's leak check comes with it. Mull's plugin is macOS's."""
    subprocess.run(
        [
            "cmake",
            "--preset",
            preset,
            "-B",
            str(tmp_path / "b"),
            "-DSQ_HEADERS_ALONE_BINDINGS=OFF",
        ],
        cwd=ENGINE,
        env={k: v for k, v in os.environ.items() if k not in ("CC", "CXX")},
        check=True,
        capture_output=True,
    )
    cache = (tmp_path / "b" / "CMakeCache.txt").read_text()
    found = {
        path
        for file in (tmp_path / "b" / "CMakeFiles").glob("*/CMakeCXXCompiler.cmake")
        for path in re.findall(
            r'^set\(CMAKE_CXX_COMPILER "(.*)"\)', file.read_text(), re.M
        )
    }
    assert found == {str(_llvm.bin_dir() / "clang++")}
    assert "SQ_STDLIB_IS_LIBCXX:INTERNAL=\n" in cache
    if preset == "dev":
        listing = subprocess.run(
            ["ctest", "--test-dir", str(tmp_path / "b"), "--show-only=json-v1"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        names = {t["name"] for t in json.loads(listing)["tests"]}
        assert {"canary.asan", "canary.lsan", "canary.ubsan"} <= names


def test_the_llvm_toolchain_reads_its_prefix_from_the_environment(
    tmp_path: Path,
) -> None:
    """An LLVM prefix with no clang++ there stops the configure, naming the
    variable that moves it: SQ_LLVM_ROOT, read from the environment."""
    done = subprocess.run(
        ["cmake", "--preset", "llvm-dev", "-B", str(tmp_path / "build")],
        cwd=ENGINE,
        env={**os.environ, "SQ_LLVM_ROOT": str(tmp_path / "nowhere")},
        capture_output=True,
        text=True,
        check=False,
    )
    output = done.stdout + done.stderr
    assert done.returncode != 0
    assert str(tmp_path / "nowhere") in output
    assert "Fix:" in output
    assert "SQ_LLVM_ROOT" in output


def _outside_if_apple(text: str) -> str:
    """Return `text` with every if(APPLE) ... endif() block left out, nested
    blocks counted."""
    kept: list[str] = []
    depth = 0
    for line in _code(text).splitlines():
        stripped = line.strip()
        opens = re.match(r"if\s*\(", stripped) is not None
        if depth == 0 and re.match(r"if\s*\(\s*APPLE\s*\)", stripped):
            depth = 1
            continue
        if depth > 0:
            if opens:
                depth += 1
            elif re.match(r"endif\s*\(", stripped):
                depth -= 1
            continue
        kept.append(line)
    return "\n".join(kept)


def test_the_llvm_toolchain_asks_xcrun_only_on_macos() -> None:
    """The SDK root is Apple's: xcrun and CMAKE_OSX_SYSROOT sit inside
    if(APPLE), so the toolchain configures on Linux."""
    text = (ENGINE / "cmake" / "toolchain-llvm.cmake").read_text()
    outside = _outside_if_apple(text)
    assert "xcrun" in text
    assert "xcrun" not in outside
    assert "CMAKE_OSX_SYSROOT" not in outside


def test_just_names_one_llvm_prefix() -> None:
    """The justfile's LLVM tools come from the same SQ_LLVM_ROOT."""
    done = subprocess.run(
        ["just", "--evaluate", "llvm"],
        cwd=REPO,
        env={**os.environ, "SQ_LLVM_ROOT": "/x"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout == "/x/bin"


def _standard_library_hardening(tmp_path: Path, compiler: str, flavour: str) -> str:
    """Configure a scratch project reading hardening.cmake with `compiler` and
    `flavour`; return the standard library hardening it chose."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.29)\n"
        "project(probe LANGUAGES CXX)\n"
        f'include("{(ENGINE / "cmake" / "hardening.cmake").as_posix()}")\n'
        'message(STATUS "STDLIB_HARDENING=${SQ_HARDENING}")\n'
    )
    done = subprocess.run(
        [
            "cmake",
            "-S",
            str(project),
            "-B",
            str(tmp_path / "build"),
            "-G",
            "Ninja",
            f"-DCMAKE_CXX_COMPILER={compiler}",
            f"-DSQ_FLAVOR={flavour}",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    line = next(x for x in done.stdout.splitlines() if "-- STDLIB_HARDENING=" in x)
    return line.split("=", 1)[1]


@pytest.mark.skipif(
    shutil.which("cmake") is None or shutil.which("ninja") is None,
    reason="cmake and ninja: just doctor",
)
@pytest.mark.parametrize(
    ("compiler", "flavour", "expected"),
    [
        # libc++ (Apple clang): its own modes, fast for the release.
        ("c++", "release", "_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_FAST"),
        ("c++", "dev", "_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE"),
        # libstdc++: its assertions, never _GLIBCXX_DEBUG, which changes the ABI.
        # By Clang, as on Linux (ADR 0085).
        ("locked", "release", "_GLIBCXX_ASSERTIONS"),
        ("locked", "dev", "_GLIBCXX_ASSERTIONS"),
    ],
)
def test_every_flavour_hardens_whichever_standard_library_it_gets(
    tmp_path: Path, compiler: str, flavour: str, expected: str
) -> None:
    """The hardening follows the standard library, not the compiler's name:
    the _LIBCPP_ macros do nothing on libstdc++."""
    if compiler == "c++" and sys.platform != "darwin":
        pytest.skip("Apple clang, on libc++")
    if compiler == "locked":
        if sys.platform != "linux":
            pytest.skip("Clang is on libstdc++ on Linux alone")
        compiler = str(_llvm.bin_dir() / "clang++")
    elif shutil.which(compiler) is None:
        pytest.skip(f"no {compiler} here")
    found = _standard_library_hardening(
        tmp_path, shutil.which(compiler) or compiler, flavour
    )
    assert found == expected


def test_our_linux_code_gives_each_function_its_own_section() -> None:
    """GNU ld's map lists no function of internal linkage; in its own section
    (-ffunction-sections) the crash report reader names it from the section.
    Every flavour of our targets on Linux takes it (sq_target_flavor)."""
    text = _code((ENGINE / "cmake" / "hardening.cmake").read_text())
    body = text.split("function(sq_target_flavor target)", 1)[1].split(
        "endfunction()", 1
    )[0]
    linux = re.search(
        r'if\(CMAKE_SYSTEM_NAME STREQUAL "Linux"\)(.*?)endif\(\)', body, re.DOTALL
    )
    assert linux is not None
    assert "-ffunction-sections" in linux.group(1)
