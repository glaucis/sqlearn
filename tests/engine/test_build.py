"""The package's DuckDB is the one built from the submodules, inside sqlearn."""

import importlib.metadata
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import _duckdb
import duckdb
import pytest

from tests import _justfile

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / "engine" / "cmake" / "duckdb_package.cmake"
LINE = '__version__: str = _dist_version("duckdb")'
REFUSAL = (
    "duckdb/_version.py changed upstream: review the substitution in"
    " engine/cmake/duckdb_package.cmake"
)
OFFICIAL = ("core_functions", "json", "parquet", "icu")


def test_duckdb_is_sqlearns_build():
    """DuckDB is v2.0.1 from the pinned commit, and sqlearn's own files."""
    assert duckdb.__version__ == "2.0.1"
    assert duckdb.build_info()["duckdb_commit"].startswith("8d78114e90")
    from duckdb import _build_info

    assert duckdb.build_info()["duckdb_version"] == _build_info.DUCKDB_VERSION
    files = importlib.metadata.distribution("sqlearn").files or []
    assert "duckdb/__init__.py" in {f.as_posix() for f in files}
    with pytest.raises(importlib.metadata.PackageNotFoundError):
        importlib.metadata.distribution("duckdb")


def test_the_official_extensions_are_compiled_in(tmp_path):
    """The four official extensions are linked in and answer without a LOAD."""
    con = duckdb.connect()
    rows = con.execute(
        "SELECT extension_name, loaded, install_mode FROM duckdb_extensions()"
        " WHERE extension_name IN ('core_functions', 'json', 'parquet', 'icu')"
    ).fetchall()
    assert sorted(rows) == sorted((n, True, "STATICALLY_LINKED") for n in OFFICIAL)
    assert con.execute("""SELECT json_extract('{"a":1}', '$.a')""").fetchone() == ("1",)
    path = (tmp_path / "t.parquet").as_posix()
    con.execute(f"COPY (SELECT 42 AS x) TO '{path}' (FORMAT parquet)")
    assert con.execute(f"SELECT x FROM read_parquet('{path}')").fetchall() == [(42,)]
    assert con.execute("SELECT now() AT TIME ZONE 'Europe/London'").fetchone()


def _substitute(tmp_path, text):
    """Run the substitution on a stand-in `_version.py` holding `text`."""
    source = tmp_path / "_version.py"
    source.write_text(text)
    out = tmp_path / "out" / "_version.py"
    script = tmp_path / "run.cmake"
    script.write_text(
        f'include("{PACKAGE.as_posix()}")\n'
        f'sq_duckdb_version_file("{source.as_posix()}" "{out.as_posix()}" "2.0.1")\n'
    )
    done = subprocess.run(
        ["cmake", "-P", str(script)], capture_output=True, text=True, check=False
    )
    return done, out


@pytest.mark.skipif(shutil.which("cmake") is None, reason="no cmake")
def test_the_version_substitution_refuses_a_changed_file(tmp_path):
    """The one line is replaced; a file without it, or with it twice, fails."""
    done, out = _substitute(tmp_path, f"import x\n{LINE}\nrest = 1\n")
    assert done.returncode == 0, done.stderr
    assert out.read_text() == 'import x\n__version__: str = "2.0.1"\nrest = 1\n'
    for text in ("import x\n", f"{LINE}\n{LINE}\n"):
        done, _ = _substitute(tmp_path, text)
        assert done.returncode != 0
        assert REFUSAL in " ".join(done.stderr.split())


@pytest.mark.skipif(
    sys.platform != "darwin" or shutil.which("otool") is None, reason="macOS only"
)
def test_the_module_and_the_wheel_target_macos_27():
    """The floor is macOS 27 (ADR 0062): the module's minos and the wheel tag."""
    done = subprocess.run(
        ["otool", "-l", _duckdb.__file__], capture_output=True, text=True, check=True
    )
    assert "cmd LC_BUILD_VERSION" in done.stdout, done.stdout[:500]
    build = done.stdout.split("cmd LC_BUILD_VERSION", 1)[1]
    assert re.search(r"^\s*minos 27\.0$", build, re.M), build[:200]
    wheel = importlib.metadata.distribution("sqlearn").read_text("WHEEL") or ""
    tags = re.findall(r"^Tag: (\S+)$", wheel, re.M)
    assert tags, wheel
    assert all(t.endswith("-macosx_27_0_arm64") for t in tags), tags


@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("readelf") is None, reason="Linux only"
)
def test_the_module_needs_no_libstdcxx():
    """It holds libstdc++ and libgcc (ADR 0085), so a user's machine needs neither,
    and it is told to look for a library nowhere in this checkout."""
    said = subprocess.run(
        ["readelf", "-d", _duckdb.__file__], capture_output=True, text=True, check=True
    ).stdout
    needed = re.findall(r"\(NEEDED\).*\[(.*)\]", said)
    assert any(name.startswith("libc.so") for name in needed), said
    assert not [n for n in needed if re.match(r"lib(stdc\+\+|gcc_s|c\+\+)", n)]
    assert "tools/.pixi" not in said


@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("nm") is None, reason="Linux only"
)
def test_the_module_keeps_its_library_to_itself():
    """Seen from outside, its libstdc++ could take the place of another module's."""
    said = subprocess.run(
        ["nm", "-D", "--defined-only", _duckdb.__file__],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    names = {line.split()[-1].partition("@")[0] for line in said.splitlines()}
    assert "PyInit__duckdb" in names
    runtime = r"__cxa_|__gxx_|_Unwind_|_ZNSt6locale|_ZNSt8ios_baseC|_ZSt4cout"
    assert not [n for n in sorted(names) if re.match(runtime, n)]


def test_only_clangs_module_holds_its_library():
    """The release's GCC links as it did: its own toolset decides what is inside."""
    text = (REPO / "engine" / "CMakeLists.txt").read_text()
    code = re.sub(r"\s+", " ", re.sub(r"#.*", "", text))
    assert (
        'if(CMAKE_SYSTEM_NAME STREQUAL "Linux") '
        'if(CMAKE_CXX_COMPILER_ID STREQUAL "Clang") '
        "target_link_options( _duckdb PRIVATE -static-libstdc++ -static-libgcc "
        '"LINKER:--exclude-libs,libstdc++.a:libgcc.a:libgcc_eh.a" ) endif() endif()'
    ) in code
    assert code.count("-static-libstdc++") == 1


STAMP = "engine/.compiler-stamp"


def _stamp(tmp_path, version):
    """Run the real compiler-stamp recipe in `tmp_path` with a c++ that prints
    `version`; return the stamp file."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "c++").write_text(f"#!/bin/sh\necho '{version}'\n")
    (bin_dir / "c++").chmod(0o755)
    _justfile.copy(tmp_path)
    env = {
        **{k: v for k, v in os.environ.items() if k != "CXX"},
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "SQ_LLVM_ROOT": str(tmp_path / "llvm"),
    }
    subprocess.run(
        ["just", "_compiler-stamp"], cwd=tmp_path, env=env, check=True, text=True
    )
    return tmp_path / STAMP


@pytest.mark.parametrize(
    ("system", "expected"), [("Linux", "clang 23"), ("Darwin", "the host's")]
)
def test_the_stamp_names_the_compiler_that_compiles(tmp_path, system, expected):
    """On Linux it is the locked Clang (ADR 0085), never the host's c++."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "uname").write_text(f"#!/bin/sh\necho {system}\n")
    (tmp_path / "bin" / "uname").chmod(0o755)
    (tmp_path / "llvm" / "bin").mkdir(parents=True)
    (tmp_path / "llvm" / "bin" / "clang++").write_text("#!/bin/sh\necho clang 23\n")
    (tmp_path / "llvm" / "bin" / "clang++").chmod(0o755)
    stamp = _stamp(tmp_path, "the host\x27s".replace("'", "'\\''"))
    assert stamp.read_text().splitlines()[0] == expected


@pytest.mark.parametrize(("system", "moves"), [("Linux", True), ("Darwin", False)])
def test_the_stamp_names_the_locked_clangs_packages(tmp_path, system, moves):
    """Where it compiles the module, the same version built again is another
    compiler; a linter is none. The cache's key is of the stamp."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "uname").write_text(f"#!/bin/sh\necho {system}\n")
    (tmp_path / "bin" / "uname").chmod(0o755)
    meta = tmp_path / "llvm" / "conda-meta"
    meta.mkdir(parents=True)
    (meta / "libllvm23-23.1.6-h1_1.json").write_text("{}")
    first = _stamp(tmp_path, "the same").read_text()
    (meta / "zizmor-1.33.1-h1_0.json").write_text("{}")
    assert _stamp(tmp_path, "the same").read_text() == first
    (meta / "libllvm23-23.1.6-h1_1.json").rename(meta / "libllvm23-23.1.6-h1_2.json")
    assert (_stamp(tmp_path, "the same").read_text() != first) == moves


def test_a_compiler_change_is_a_cache_key_of_the_build(tmp_path):
    """uv rebuilds the module when the compiler changes: the stamp of its
    identity is one of pyproject's cache keys, git ignores it, and the recipe
    rewrites it only when the compiler changed, since uv keys a file on its
    modification time."""
    import tomllib

    keys = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["uv"][
        "cache-keys"
    ]
    assert {"file": STAMP} in keys
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", STAMP], cwd=REPO, check=False
    )
    assert ignored.returncode == 0
    stamp = _stamp(tmp_path, "clang version 21.0.0")
    assert "clang version 21.0.0" in stamp.read_text()
    before = stamp.stat().st_mtime_ns
    _stamp(tmp_path, "clang version 21.0.0")
    assert stamp.stat().st_mtime_ns == before
    _stamp(tmp_path, "clang version 22.0.0")
    assert "clang version 22.0.0" in stamp.read_text()


def test_the_stamp_names_msvc_by_its_banner(tmp_path):
    """MSVC's cl takes no --version: run alone it prints its banner, the
    compiler's version and target, to standard error, and exits with an
    error. The stamp holds that banner, so the cache key changes with MSVC."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    banner = "Microsoft (R) C/C++ Optimizing Compiler Version 19.50.35717 for x64"
    (bin_dir / "cl").write_text(
        f"#!/bin/sh\n[ $# -eq 0 ] || exit 3\necho '{banner}' >&2\n"
        "echo 'usage: cl [ option... ] filename... [ /link linkoption... ]' >&2\n"
        "exit 2\n"
    )
    (bin_dir / "cl").chmod(0o755)
    _justfile.copy(tmp_path)
    env = {
        **os.environ,
        "CXX": "cl",
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
    }
    subprocess.run(
        ["just", "_compiler-stamp"], cwd=tmp_path, env=env, check=True, text=True
    )
    assert (tmp_path / STAMP).read_text().splitlines()[0] == banner


def _recipe(name: str) -> tuple[str, list[str]]:
    """Return a justfile recipe's header line and its body's lines, stripped."""
    justfile = _justfile.text()
    body = justfile[justfile.index(f"\n{name}:") + 1 :]
    end = body.find("\n\n")
    lines = body[: end if end >= 0 else None].splitlines()
    return lines[0], [x.strip() for x in lines[1:]]


def test_sqlearn_builds_in_the_project_environment_with_its_exact_build_pins():
    """uv builds sqlearn in the project's environment, at a path that does not
    change, so ccache reuses the binding objects; the build group installed
    there holds exactly the build system's pins."""
    import tomllib

    config = tomllib.loads((REPO / "pyproject.toml").read_text())
    uv = config["tool"]["uv"]
    assert sorted(config["dependency-groups"].get("build", [])) == sorted(
        config["build-system"]["requires"]
    )
    assert "build" in uv["default-groups"]
    assert uv.get("no-build-isolation-package") == ["sqlearn"]


@pytest.mark.parametrize("recipe", ["_lockfile", "upgrade"])
def test_a_recipe_that_locks_installs_the_build_tools_first(recipe):
    """uv reads sqlearn's version from its build backend to lock, and without
    isolation finds the backend only in the project's environment: a recipe
    that locks installs the build group first, so it works in an empty one."""
    header, _ = _recipe(recipe)
    assert header.split(":", 1)[1].split() == ["_tools-build"]
    _, body = _recipe("_tools-build")
    assert body == ["uv sync --frozen --inexact --only-group build"]


def test_the_wheel_is_built_in_isolation():
    """The wheel is built in a clean environment of its own, never from the
    project's: --no-config leaves out [tool.uv], so its
    no-build-isolation-package too."""
    assert "\n    uv build --wheel --no-config\n" in _justfile.text()


def test_setup_stamps_the_compiler_before_anything_builds():
    """So the build it starts sees a compiler change; the tasks that build do
    it by a dependency (tests/checks/test_tasks.py)."""
    _, lines = _recipe("setup")
    skipped = ("#", "set ", "j=(")
    commands = [x for x in lines if x and not x.startswith(skipped)]
    at = next(i for i, x in enumerate(commands) if "_compiler-stamp" in x)
    assert at < commands.index("uv sync --locked")
    # What it names may be what was just fetched.
    assert at > commands.index("bash tools/fetch.sh")


def test_without_the_module_import_sqlearn_says_why_and_how_to_fix(monkeypatch):
    """No _duckdb module (the official duckdb installed over sqlearn's, then
    uninstalled): importing sqlearn fails with Why: and Fix:, not a bare
    ModuleNotFoundError."""
    for name in [n for n in sys.modules if n == "sqlearn" or n.startswith("sqlearn.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "_duckdb", None)
    with pytest.raises(ImportError) as raised:
        import sqlearn  # noqa: F401
    text = str(raised.value)
    assert "the _duckdb module, is missing" in text
    assert "Why:" in text
    assert "Fix:" in text
    assert isinstance(raised.value.__cause__, ImportError)


def test_a_module_that_is_not_sqlearns_build_is_refused(tmp_path):
    """A _duckdb that is not sqlearn's build (the official one, say) holds no
    engine: loading it is refused with Why:, naming its path, and Fix:."""
    from sqlearn import _native

    other = tmp_path / "_duckdb.abi3.so"
    other.write_bytes(b"not sqlearn's engine")
    with pytest.raises(ImportError) as raised:
        _native.load(str(other))
    text = str(raised.value)
    assert "its engine is not in the duckdb module" in text
    assert str(other) in text
    assert "Fix:" in text
