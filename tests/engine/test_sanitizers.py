"""The sanitizer presets, their canaries, and the build rules beside them.

Each sanitizer has a preset whose canary, a program with the one fault that
sanitizer finds, must be failed by it with its report (`just test local sanitize` runs
them): most stop it at the fault, LeakSanitizer fails it at exit. Beside
them: ccache asks the compiler behind a shim for its version, and a test's
data is files, never a directory.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests import _justfile
from validation import _groups, _llvm

REPO = Path(__file__).resolve().parents[2]
ENGINE = REPO / "engine"
CMAKE = ENGINE / "cmake"
EXPECT = ENGINE / "tests" / "canary" / "expect_finding.cmake"
GAP = ENGINE / "tests" / "tysan" / "expect_gap.cmake"
SANITIZERS = {"tsan": False, "lsan": True, "tysan": True}
"""Each sanitizer preset beside dev, and whether it needs the locked LLVM."""

needs_cmake = pytest.mark.skipif(shutil.which("cmake") is None, reason="no cmake")


def _presets() -> dict[str, dict[str, Any]]:
    """Return the configure presets, by name."""
    data = json.loads((ENGINE / "CMakePresets.json").read_text())
    return {p["name"]: p for p in data["configurePresets"]}


def _resolved(name: str, key: str, presets: dict[str, dict[str, Any]]) -> Any:
    """Return `key` of preset `name`, following its `inherits` chain."""
    preset = presets[name]
    if key in preset:
        return preset[key]
    parents = preset.get("inherits", [])
    for parent in [parents] if isinstance(parents, str) else parents:
        found = _resolved(parent, key, presets)
        if found is not None:
            return found
    return None


def _variable(name: str, variable: str, presets: dict[str, dict[str, Any]]) -> Any:
    """Return cache variable `variable` of preset `name`, inherited or its own."""
    own = presets[name].get("cacheVariables", {})
    if variable in own:
        return own[variable]
    parents = presets[name].get("inherits", [])
    for parent in [parents] if isinstance(parents, str) else parents:
        found = _variable(parent, variable, presets)
        if found is not None:
            return found
    return None


def test_each_sanitizer_has_a_preset_of_its_flavour() -> None:
    """tsan, lsan and tysan build our groups alone, with their flavour;
    lsan and tysan with the locked LLVM, which alone has them on Apple silicon."""
    presets = _presets()
    for name, llvm in SANITIZERS.items():
        assert name in presets
        assert _variable(name, "SQ_FLAVOR", presets) == name
        assert _variable(name, "SQ_ENGINE_ONLY", presets) == "ON"
        toolchain = _resolved(name, "toolchainFile", presets) or ""
        assert toolchain.endswith("toolchain-llvm.cmake") == llvm, name
    data = json.loads((ENGINE / "CMakePresets.json").read_text())
    for kind in ("buildPresets", "testPresets"):
        assert set(SANITIZERS) <= {p["name"] for p in data[kind]}, kind


def test_the_sanitize_type_runs_every_sanitizer_preset() -> None:
    """dev (ASan, UBSan) and each sanitizer preset; what it remembers of them
    is of the same ones."""
    from validation import _memory

    recipe = _justfile.text().split("\n_test-sanitize ", 1)[1].split("\n\n", 1)[0]
    assert "validation._ctest dev tsan lsan" in recipe
    assert "tysan" in recipe
    assert "--all" in recipe
    assert _memory.SANITIZERS == ("dev", "tsan", "lsan", "tysan")


def test_the_sanitize_type_runs_the_sql_tests_under_the_sanitizers() -> None:
    """The extension's SQL tests, under AddressSanitizer with its leak check and
    UndefinedBehaviorSanitizer: the sqllogic build in the dev flavour, with
    the locked LLVM (LeakSanitizer's on Apple silicon). On macOS alone until
    sqlearn_gram is built on Linux (Phase 2, Task 4)."""
    presets = _presets()
    assert presets["sqllogic-sanitize"]["inherits"] == "sqllogic"
    assert _variable("sqllogic-sanitize", "SQ_SQLLOGIC", presets) == "ON"
    assert _variable("sqllogic-sanitize", "SQ_FLAVOR", presets) == "dev"
    toolchain = _resolved("sqllogic-sanitize", "toolchainFile", presets)
    assert toolchain.endswith("toolchain-llvm.cmake")
    data = json.loads((ENGINE / "CMakePresets.json").read_text())
    for kind in ("buildPresets", "testPresets"):
        assert "sqllogic-sanitize" in {p["name"] for p in data[kind]}, kind
    recipe = _justfile.text().split("\n_test-sanitize ", 1)[1].split("\n\n", 1)[0]
    assert '"tysan sqllogic-sanitize"' in recipe


def _expect(tmp_path: Path, script: str) -> subprocess.CompletedProcess[str]:
    """Run the canary check on a shell program `script`, its report regex fixed."""
    program = tmp_path / "canary.sh"
    program.write_text(f"#!/bin/sh\n{script}\n")
    program.chmod(0o755)
    return subprocess.run(
        [
            "cmake",
            "-DREPORT=ERROR: AddressSanitizer: heap-buffer-overflow",
            "-P",
            str(EXPECT),
            str(program),
        ],
        capture_output=True,
        text=True,
        check=False,
    )


@needs_cmake
def test_a_canary_passes_only_when_its_sanitizer_failed_it(tmp_path: Path) -> None:
    """Failed (a non-zero exit) with the sanitizer's report: the canary passes.
    A report the program survived, or a failure for another reason, fails it."""
    report = "echo '==1==ERROR: AddressSanitizer: heap-buffer-overflow' >&2"
    assert _expect(tmp_path, f"{report}\nexit 1").returncode == 0
    survived = _expect(tmp_path, f"{report}\nexit 0")
    assert survived.returncode != 0
    assert "Fix:" in survived.stderr
    other = _expect(tmp_path, "echo 'Segmentation fault' >&2\nexit 139")
    assert other.returncode != 0
    assert "Fix:" in other.stderr


def _gap(tmp_path: Path, script: str) -> subprocess.CompletedProcess[str]:
    """Run the hook's gap check on a shell program `script`."""
    program = tmp_path / "unhooked.sh"
    program.write_text(f"#!/bin/sh\n{script}\n")
    program.chmod(0o755)
    return subprocess.run(
        ["cmake", "-P", str(GAP), str(program)],
        capture_output=True,
        text=True,
        check=False,
    )


TYSAN_REPORT = "echo '==1==ERROR: TypeSanitizer: type-aliasing-violation' >&2"
"""A shell line printing TypeSanitizer's report, as the unhooked program does."""


@needs_cmake
def test_the_gap_check_passes_while_typesanitizer_fails_the_unhooked_program(
    tmp_path: Path,
) -> None:
    """Failed with TypeSanitizer's report: the gap is there, the hook is needed."""
    assert _gap(tmp_path, f"{TYSAN_REPORT}\nexit 1").returncode == 0


@needs_cmake
def test_a_closed_gap_says_to_delete_the_hook(tmp_path: Path) -> None:
    """The unhooked program passed: TypeSanitizer hooks aligned_alloc itself
    now, and the check fails naming what to delete."""
    closed = _gap(tmp_path, "exit 0")
    assert closed.returncode != 0
    text = " ".join(closed.stderr.split())
    assert "TypeSanitizer no longer reports" in text
    assert "Fix: delete the hook (engine/tests/tysan/" in text


@needs_cmake
def test_the_gap_check_fails_a_program_that_failed_without_the_report(
    tmp_path: Path,
) -> None:
    """A failure for another reason says nothing about the gap."""
    other = _gap(tmp_path, "echo 'Segmentation fault' >&2\nexit 139")
    assert other.returncode != 0
    text = " ".join(other.stderr.split())
    assert "without TypeSanitizer's report" in text
    assert "Fix:" in text


def _listed(preset: str) -> dict[str, dict[str, Any]]:
    """Return the CTest tests of a configured preset, by name; skip without it."""
    build = ENGINE / "build" / preset
    if not (build / "CTestTestfile.cmake").exists():
        pytest.skip(f"{preset} is not built here: just test local sanitize")
    listing = subprocess.run(
        ["ctest", "--test-dir", str(build), "--show-only=json-v1"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return {t["name"]: t for t in json.loads(listing)["tests"]}


@pytest.mark.parametrize(
    ("preset", "canaries"),
    [
        (
            "dev",
            # On Linux it is LLVM's Clang, whose leak check is on.
            {"canary.asan", "canary.ubsan"}
            | ({"canary.lsan"} if sys.platform == "linux" else set()),
        ),
        ("tsan", {"canary.tsan"}),
        ("lsan", {"canary.lsan"}),
        ("tysan", {"canary.tysan"}),
    ],
)
def test_each_sanitizer_preset_has_its_canaries_alone(
    preset: str, canaries: set[str]
) -> None:
    """A preset registers its sanitizer's canaries, no other's, and every group."""
    tests = _listed(preset)
    assert {n for n in tests if n.startswith("canary.")} == canaries
    assert {"test_core", "test_raw"} <= set(tests)


needs_macos = pytest.mark.skipif(
    sys.platform != "darwin", reason="TypeSanitizer's hook is for macOS alone"
)


@needs_macos
def test_the_tysan_preset_tests_its_hook_with_it_and_without() -> None:
    """With the hook an exception that reuses freed memory passes; without it
    TypeSanitizer must still report it, or the hook is to be deleted."""
    tests = _listed("tysan")
    assert {n for n in tests if n.startswith("tysan_hook.")} == {
        "tysan_hook.exceptions",
        "tysan_hook.needed",
    }
    assert not [n for n in _listed("dev") if n.startswith("tysan_hook.")]


@needs_macos
def test_every_program_of_tysan_loads_the_hook_but_the_unhooked_one() -> None:
    """A program without the hook can be reported for an exception that
    reuses freed memory (#87), so each one a tysan test runs loads it; the
    one that shows what TypeSanitizer reports without it does not."""
    build = ENGINE / "build" / "tysan"
    hooked: dict[str, bool] = {}
    for test in _listed("tysan").values():
        for argument in test["command"]:
            program = Path(argument)
            if build not in program.parents or not program.is_file():
                continue
            if not os.access(program, os.X_OK):
                continue
            loaded = subprocess.run(
                ["otool", "-L", str(program)],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            hooked[program.name] = "libsq_tysan_hook.dylib" in loaded
    assert {"test_core", "test_raw", "replay_parse_version"} <= set(hooked)
    assert [name for name, has in sorted(hooked.items()) if not has] == [
        "tysan_exception_reuse_unhooked"
    ]


def _group_programs(tests: dict[str, dict[str, Any]]) -> set[str]:
    """Return the groups' test programs among `tests` (test_<group>)."""
    return {n for n in tests if n.startswith("test_")}


def test_only_the_crash_group_is_left_out_of_tysan() -> None:
    """TypeSanitizer cannot see the kernel's writes of siginfo and ucontext,
    which every crash case reads, so the tysan preset leaves out test_crash:
    every other group's program runs under it, as under dev."""
    assert _group_programs(_listed("tysan")) == _group_programs(_listed("dev")) - {
        "test_crash"
    }
    assert "test_crash" in _listed("dev")


@needs_cmake
def test_a_tests_data_directory_is_refused_with_a_fix(tmp_path: Path) -> None:
    """``sq_test_data`` takes files: a directory would hash as nothing."""
    (tmp_path / "data").mkdir()
    script = tmp_path / "run.cmake"
    script.write_text(
        f'include("{(CMAKE / "groups.cmake").as_posix()}")\n'
        f'sq_test_data(test_x "{(tmp_path / "data").as_posix()}")\n'
    )
    done = subprocess.run(
        ["cmake", "-P", str(script)], capture_output=True, text=True, check=False
    )
    assert done.returncode != 0
    text = " ".join(done.stderr.split())
    assert "is a directory" in text
    assert "Fix: name each file it reads" in text


def _launcher(tmp_path: Path, before: str) -> str:
    """Return the C++ launcher ``sq_ccache`` sets, from `before`, ccache faked."""
    fake = tmp_path / "bin" / "ccache"
    fake.parent.mkdir(exist_ok=True)
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    script = tmp_path / "run.cmake"
    script.write_text(
        f'include("{(CMAKE / "ccache.cmake").as_posix()}")\n'
        f"{before}\n"
        f'sq_ccache("{fake.parent.as_posix()}")\n'
        'message(STATUS "CXX=${CMAKE_CXX_COMPILER_LAUNCHER}")\n'
        'message(STATUS "C=${CMAKE_C_COMPILER_LAUNCHER}")\n'
    )
    done = subprocess.run(
        ["cmake", "-P", str(script)], capture_output=True, text=True, check=True
    )
    return done.stdout


@needs_cmake
def test_ccache_asks_the_compiler_behind_a_shim_for_its_version(
    tmp_path: Path,
) -> None:
    """ccache's default check is the compiler's file and time: /usr/bin/c++, the
    xcrun shim, stays the same through an Xcode update, so old objects would
    serve the new compiler. ``sq_ccache`` sets the check to its --version."""
    fake = (tmp_path / "bin" / "ccache").as_posix()
    check = "CCACHE_COMPILERCHECK=%compiler% --version"
    for before in ("", f'set(CMAKE_CXX_COMPILER_LAUNCHER "{fake}")'):
        out = _launcher(tmp_path, before)
        for language in ("CXX", "C"):
            line = next(x for x in out.splitlines() if f"-- {language}=" in x)
            assert check in line, (before, line)
            assert line.endswith(fake), line
    other = _launcher(tmp_path, 'set(CMAKE_CXX_COMPILER_LAUNCHER "/bin/distcc")')
    assert "-- CXX=/bin/distcc" in other


def test_every_build_reads_sq_ccache_before_duckdb() -> None:
    """The presets' builds and the wheel's take the launcher from engine/
    CMakeLists.txt, set before duckdb-python would pick a bare ccache."""
    lists = (ENGINE / "CMakeLists.txt").read_text()
    assert lists.index("sq_ccache(") < lists.index("add_subdirectory(duckdb-python)")
    presets = (ENGINE / "CMakePresets.json").read_text()
    assert "COMPILER_LAUNCHER" not in presets


def _launchers(cache: Path) -> dict[str, str]:
    """Return the C and C++ launchers a configured build's cache holds."""
    lines = cache.read_text().splitlines()
    return {
        language: next(
            x for x in lines if x.startswith(f"CMAKE_{language}_COMPILER_LAUNCHER:")
        )
        for language in ("CXX", "C")
    }


@needs_cmake
@pytest.mark.skipif(shutil.which("ccache") is None, reason="no ccache")
@pytest.mark.parametrize("preset", ["release", "lsan"])
def test_a_presets_build_checks_the_compiler_by_version(
    preset: str, tmp_path: Path
) -> None:
    """A preset configured afresh (Apple clang's, the locked LLVM's) launches
    ccache with the compiler check."""
    subprocess.run(
        ["cmake", "--preset", preset, "-B", str(tmp_path / "build")],
        cwd=ENGINE,
        capture_output=True,
        check=True,
    )
    for language, launcher in _launchers(tmp_path / "build" / "CMakeCache.txt").items():
        # Apple's by its version, the locked Clang by its packages.
        assert re.search(
            r"CCACHE_COMPILERCHECK=(%compiler% --version|string:[0-9a-f]{64});",
            launcher,
        ), language


def test_the_wheels_build_checks_the_compiler_by_version() -> None:
    """The wheel's build, as configured here, launches ccache the same way."""
    cache = REPO / _groups.WHEEL_BUILD / "CMakeCache.txt"
    caches = [cache] if cache.is_file() else []
    if not caches:
        pytest.skip("no wheel build here yet: uv sync makes one")
    for cache in caches:
        for language, launcher in _launchers(cache).items():
            check = r"CCACHE_COMPILERCHECK=(%compiler% --version|string:[0-9a-f]{64});"
            assert re.search(check, launcher), (cache, language)


@pytest.mark.parametrize(
    ("preset", "ours"),
    [
        ("tsan", {"TSAN_OPTIONS": "halt_on_error=1"}),
        ("tysan", {"TYSAN_OPTIONS": "halt_on_error=1"}),
        ("llvm-dev", {"ASAN_OPTIONS": "detect_leaks=1"}),
    ],
)
def test_a_flavours_options_go_before_the_users(
    preset: str, ours: dict[str, str]
) -> None:
    """Each group's test and canary prepend the flavour's options to the user's
    own (ENVIRONMENT_MODIFICATION), never replace them: the sanitizers read
    left to right, so an option the user exported wins, and the checks hash
    the test's property and the user's variable both."""
    tests = _listed(preset)
    for name in (
        "test_core",
        "test_raw",
        *[n for n in tests if n.startswith("canary.")],
    ):
        props = {p["name"]: p["value"] for p in tests[name].get("properties", [])}
        assert "ENVIRONMENT" not in props, name
        wanted = {f"{k}=string_prepend:{v}:" for k, v in ours.items()}
        assert wanted <= set(props.get("ENVIRONMENT_MODIFICATION", [])), name


@needs_cmake
def test_an_environment_entry_without_equals_is_refused(tmp_path: Path) -> None:
    """``sq_test_environment`` takes NAME=options: an entry without ``=`` is
    refused with a Fix: line, not split at -1. hardening.cmake checks the
    compiler, which a script cannot, so the function alone is run."""
    source = (CMAKE / "hardening.cmake").read_text()
    start = source.index("function(sq_test_environment")
    end = source.index("endfunction()", start) + len("endfunction()")
    script = tmp_path / "run.cmake"
    script.write_text(
        source[start:end] + "\n"
        'set(SQ_TEST_ENVIRONMENT "TSAN_OPTIONS")\n'
        "sq_test_environment(test_x)\n"
    )
    done = subprocess.run(
        ["cmake", "-P", str(script)], capture_output=True, text=True, check=False
    )
    assert done.returncode != 0
    text = " ".join(done.stderr.split())
    assert "TSAN_OPTIONS" in text
    assert "Fix:" in text


def test_a_users_option_wins_over_the_flavours() -> None:
    """With TYSAN_OPTIONS=halt_on_error=0 exported, TypeSanitizer lets the
    canary run to its end, and the canary's test fails, as it should."""
    _listed("tysan")
    build = ENGINE / "build" / "tysan"

    def run(options: str | None) -> int:
        env = {k: v for k, v in os.environ.items() if k != "TYSAN_OPTIONS"}
        if options is not None:
            env["TYSAN_OPTIONS"] = options
        return subprocess.run(
            ["ctest", "--test-dir", str(build), "-R", "^canary\\.tysan$"],
            capture_output=True,
            env=env,
            check=False,
        ).returncode

    assert run(None) == 0
    assert run("halt_on_error=0") != 0


def test_only_the_crash_group_is_left_out_of_leaks_engine() -> None:
    """just test local leaks runs every group's program under leaks --atExit but
    test_crash, whose forked children hang under it."""
    justfile = _justfile.text()
    recipe = justfile[justfile.index("\n_leaks-run:") :]
    recipe = recipe[: recipe.index("\n\n")]
    assert re.findall(r"^\s*skip=\((.*)\)$", recipe, re.MULTILINE) == ["test_crash"]


def _leaks_engine(
    tmp_path: Path, programs: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Run the real leaks-engine recipe with the build stubbed out: ctest lists
    `programs` (name to shell body), uv runs this Python."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tests = []
    for name, body in programs.items():
        program = tmp_path / name
        program.write_text(f"#!/bin/sh\n{body}\n")
        program.chmod(0o755)
        tests.append({"name": name, "command": [str(program)]})
    listing = tmp_path / "listing.json"
    listing.write_text(json.dumps({"tests": tests}))
    (bin_dir / "ctest").write_text(f"#!/bin/sh\ncat '{listing}'\n")
    (bin_dir / "uv").write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "assert sys.argv[1:4] == ['run', '--locked', 'python'], sys.argv\n"
        "os.execv(sys.executable, [sys.executable, *sys.argv[4:]])\n"
    )
    for tool in ("ctest", "uv"):
        (bin_dir / tool).chmod(0o755)
    _justfile.copy(tmp_path, "real.just")
    (tmp_path / "justfile").write_text(
        "set allow-duplicate-recipes\nimport 'real.just'\n\n"
        "_engine-build preset *flags:\n    @true\n"
    )
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(
        ["just", "_leaks-run"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_leaks_engine_fails_when_it_finds_no_program(tmp_path: Path) -> None:
    """A build that lists no test_* program fails the check, never passes it."""
    done = _leaks_engine(tmp_path, {"canary.x": "exit 0"})
    assert done.returncode != 0, done.stdout + done.stderr
    assert "no test_* program" in done.stderr
    assert "Fix:" in done.stderr


def test_leaks_engine_shows_a_failing_programs_output(tmp_path: Path) -> None:
    """A program that fails fails the check, and what it printed is shown."""
    done = _leaks_engine(tmp_path, {"test_core": "echo 'REQUIRE failed here'; exit 3"})
    assert done.returncode == 3, done.stdout + done.stderr
    assert "REQUIRE failed here" in done.stdout + done.stderr
    assert "test_core failed or leaked (exit 3)" in done.stderr


def _locked_clang(tmp_path: Path, packages: list[str]) -> Path:
    """A prefix that holds a compiler and the records of its packages."""
    prefix = tmp_path / "prefix"
    shutil.rmtree(prefix / "conda-meta", ignore_errors=True)
    (prefix / "conda-meta").mkdir(parents=True)
    for name in packages:
        (prefix / "conda-meta" / f"{name}.json").write_text("{}")
    (prefix / "bin").mkdir(exist_ok=True)
    # The locked Clang, as the machine's c++ is GCC on Linux: by this name ccache
    # gives it an option that is Clang's alone (run 46761096827).
    real = _llvm.bin_dir() / "clang++"
    if not real.exists():
        pytest.skip("bash tools/fetch.sh")
    compiler = prefix / "bin" / "clang++"
    if not compiler.exists():
        compiler.write_text(f'#!/bin/sh\nexec "{real}" "$@"\n')
        compiler.chmod(0o755)
    return compiler


def _rebuilt(tmp_path: Path, packages: list[str], flavour: str) -> bool:
    """Whether a build compiles again, its compiler's packages being these."""
    compiler = _locked_clang(tmp_path, packages)
    project = tmp_path / "project"
    if not project.exists():
        project.mkdir()
        (project / "a.cpp").write_text("int main() { return 0; }\n")
        (project / "CMakeLists.txt").write_text(
            "cmake_minimum_required(VERSION 3.29)\nproject(scratch LANGUAGES CXX)\n"
            f'include("{(CMAKE / "ccache.cmake").as_posix()}")\nsq_ccache()\n'
            "add_executable(a a.cpp)\n"
        )
    env = {**os.environ, "CCACHE_DIR": str(tmp_path / "ccache")}
    said = ""
    for argv in (
        [
            *("cmake", "-S", str(project), "-B", str(tmp_path / "b"), "-GNinja"),
            f"-DCMAKE_CXX_COMPILER={compiler}",
            f"-DSQ_FLAVOR={flavour}",
        ],
        ["cmake", "--build", str(tmp_path / "b")],
    ):
        said = subprocess.run(
            argv, env=env, capture_output=True, text=True, check=True
        ).stdout
    return "Building CXX" in said


CLANG = ["clang-23-23.1.6-h1_1", "libclang-cpp23.1-23.1.6-h1_1", "ccache-4.14.3-h1_0"]


@needs_cmake
@pytest.mark.skipif(shutil.which("ninja") is None, reason="no ninja")
@pytest.mark.parametrize("flavour", ["release", "mutate"])
def test_a_rebuilt_clang_compiles_everything_again(
    tmp_path: Path, flavour: str
) -> None:
    """The locked clang is a starter, whose version and bytes a package built again
    need not move: what compiles is a library beside it. A linter compiles nothing."""
    assert _rebuilt(tmp_path, CLANG, flavour)
    assert not _rebuilt(tmp_path, CLANG, flavour)
    again = [
        name.replace("cpp23.1-23.1.6-h1_1", "cpp23.1-23.1.6-h1_2") for name in CLANG
    ]
    assert _rebuilt(tmp_path, again, flavour)
    assert not _rebuilt(tmp_path, [*again, "zizmor-1.33.1-h1_0"], flavour)
    assert _rebuilt(tmp_path, [*again, "libfuture-1.0-h1_0"], flavour)


@needs_cmake
@pytest.mark.skipif(shutil.which("ccache") is None, reason="no ccache")
def test_ccache_gives_a_rebuilt_clang_no_old_object(tmp_path: Path) -> None:
    """In another folder, the same source, flags and --version."""

    def misses() -> int:
        out = subprocess.run(
            ["ccache", "--print-stats"],
            env={**os.environ, "CCACHE_DIR": str(tmp_path / "ccache")},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return int(
            next(x for x in out.splitlines() if x.startswith("cache_miss\t"))[11:]
        )

    _rebuilt(tmp_path, CLANG, "release")
    first = misses()
    shutil.rmtree(tmp_path / "b")
    _rebuilt(tmp_path, CLANG, "release")
    assert misses() == first
    shutil.rmtree(tmp_path / "b")
    _rebuilt(tmp_path, [*CLANG[1:], "clang-23-23.1.6-h1_2"], "release")
    assert misses() > first


def test_the_stamp_and_ccache_leave_out_the_same_packages() -> None:
    """What compiles nothing is named once in CMake and once in the stamp."""
    cmake = (CMAKE / "ccache.cmake").read_text()
    setup = (REPO / "just" / "setup.just").read_text()
    (one,) = re.findall(r'"\^\((actionlint\|[a-z|-]+)\)-', cmake)
    (two,) = re.findall(r"'\^\((actionlint\|[a-z|-]+)\)-", setup)
    assert one == two


@needs_cmake
@pytest.mark.parametrize("folder", ["pla[i]n", "pla*n", "pla?n", "a space"])
def test_a_checkouts_name_hides_no_package(tmp_path: Path, folder: str) -> None:
    """CMake reads some letters of a path as a pattern."""
    place = tmp_path / folder
    place.mkdir()
    first = _packages_word(_locked_clang(place, CLANG))
    assert re.fullmatch(r"[0-9a-f]{64}", first)
    assert _packages_word(_locked_clang(place, [*CLANG, "more-1.0-h1_0"])) != first


@needs_cmake
def test_a_clang_reached_by_a_link_is_the_same(tmp_path: Path) -> None:
    """Its packages are beside the program the link leads to."""
    compiler = _locked_clang(tmp_path, CLANG)
    link = tmp_path / "elsewhere" / "clang++"
    link.parent.mkdir()
    link.symlink_to(compiler)
    assert _packages_word(link) == _packages_word(compiler) != ""


@needs_cmake
def test_an_environment_without_records_is_refused(tmp_path: Path) -> None:
    """Nothing would say when its compiler moved."""
    with pytest.raises(subprocess.CalledProcessError) as raised:
        _packages_word(_locked_clang(tmp_path, []))
    assert "Fix: bash tools/fetch.sh deep" in " ".join(raised.value.stderr.split())


def _packages_word(compiler: Path) -> str:
    """What names the packages of a compiler."""
    script = compiler.parent / "say.cmake"
    script.write_text(
        f'include("{(CMAKE / "ccache.cmake").as_posix()}")\n'
        f'set(CMAKE_CXX_COMPILER "{compiler.as_posix()}")\n'
        'sq_compiler_packages(found)\nmessage("${found}")\n'
    )
    done = subprocess.run(
        ["cmake", "-P", str(script)], capture_output=True, text=True, check=True
    )
    return done.stderr.strip()
