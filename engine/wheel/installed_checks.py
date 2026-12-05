"""What the installed wheel must be, run by the wheel's own Python.

Run by //engine/wheel:installed_test, with the Python of the environment the
wheel is installed in (validation/_wheel.py's `install`), isolated (`-I`),
from an empty folder:

    python -I installed_checks.py

The rows of tests/engine/test_build.py on the installed package, at home
here under Bazel (docs/plans/2026-12-04-bazel-part-3-python-tests-and-
wheel.md, task 6): DuckDB is sqlearn's build and sqlearn's files; the four
official extensions are compiled in and answer; the wheel's tag is that of
the platform it runs on (macOS 27's, or manylinux_2_28's); and import
sqlearn says why and how to fix when the module is missing or is not
sqlearn's build. On Linux DuckDB 2.0.1 holds jemalloc as its allocator
(src/common/allocator), inside libduckdb_static.a, not as an extension, so
duckdb_extensions() lists no jemalloc to check. Prints each check passed;
exits 1 when one fails, each with a `Fix:` line.
"""

import importlib.metadata
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path

DUCKDB = "2.0.1"
"""DuckDB's tag in engine/cmake/pins.cmake, without its "v"."""

DUCKDB_COMMIT = "8d78114e90"
"""The start of DuckDB's commit in engine/cmake/pins.cmake."""

OFFICIAL = ("core_functions", "json", "parquet", "icu")
"""DuckDB's official extensions the wheel compiles in."""

PLATFORMS = {
    ("darwin", "arm64"): "-macosx_27_0_arm64",
    ("linux", "x86_64"): "-manylinux_2_28_x86_64",
    ("linux", "aarch64"): "-manylinux_2_28_aarch64",
}
"""The end of the wheel's tag on each place it is built for: macOS 27 on
arm64, manylinux_2_28 on Linux (ADR 0062; engine/wheel/BUILD.bazel)."""

PLATFORM = PLATFORMS.get((sys.platform, platform.machine()), "")
"""The end of the tag of a wheel for the platform this runs on; empty on
any other, where the check of the tags fails."""

FAILURES: list[str] = []


def check(passed: bool, said: str, fix: str) -> None:
    """Print `said` when it holds; keep it, with its fix, when it does not."""
    if passed:
        print(said)  # noqa: T201
    else:
        FAILURES.append(f"Not so: {said}\nFix: {fix}")


def _from_the_environment() -> None:
    """Check that sqlearn and duckdb are the environment's, not a checkout's."""
    import duckdb

    import sqlearn

    for module in (sqlearn, duckdb):
        file = Path(module.__file__ or "").resolve()
        check(
            file.is_relative_to(Path(sys.prefix).resolve()),
            f"{module.__name__} is imported from the environment {sys.prefix} "
            f"(it is {file})",
            "run this with the environment's Python, -I, from an empty folder",
        )


def _duckdb_is_sqlearns_build() -> None:
    """DuckDB 2.0.1 at the pinned commit, and files of sqlearn's alone."""
    import duckdb
    from duckdb import _build_info

    info = duckdb.build_info()
    check(
        duckdb.__version__ == DUCKDB,
        f"duckdb.__version__ is {DUCKDB} (it is {duckdb.__version__})",
        "the site's duckdb/_version.py says the pinned version (engine/bazel/site.bzl)",
    )
    check(
        info["duckdb_commit"].startswith(DUCKDB_COMMIT),
        f"DuckDB's commit starts {DUCKDB_COMMIT} (it is {info['duckdb_commit']})",
        "build DuckDB at the pinned commit (engine/cmake/pins.cmake)",
    )
    check(
        info["duckdb_version"] == _build_info.DUCKDB_VERSION,
        f"build_info()'s DuckDB version is _build_info's {_build_info.DUCKDB_VERSION} "
        f"(it is {info['duckdb_version']})",
        "write duckdb/_build_info.py from the pins (engine/bazel/site.bzl)",
    )
    files = {
        f.as_posix() for f in importlib.metadata.distribution("sqlearn").files or []
    }
    check(
        "duckdb/__init__.py" in files,
        "duckdb/__init__.py is in sqlearn's RECORD",
        "pack duckdb/ in sqlearn's wheel (engine/bazel/wheel.bzl)",
    )
    try:
        importlib.metadata.distribution("duckdb")
        alone = False
    except importlib.metadata.PackageNotFoundError:
        alone = True
    check(
        alone,
        "no distribution named duckdb is installed",
        "install sqlearn's wheel alone: its duckdb is sqlearn's",
    )


def _the_official_extensions_are_compiled_in() -> None:
    """Check the four are linked in, and a JSON, a Parquet and a time zone answer."""
    import duckdb

    con = duckdb.connect()
    rows = con.execute(
        "SELECT extension_name, loaded, install_mode FROM duckdb_extensions()"
        " WHERE extension_name IN ('core_functions', 'json', 'parquet', 'icu')"
    ).fetchall()
    expected = sorted((n, True, "STATICALLY_LINKED") for n in OFFICIAL)
    check(
        sorted(rows) == expected,
        f"{', '.join(OFFICIAL)} are loaded, STATICALLY_LINKED "
        f"(they are {sorted(rows)})",
        "link each into the module (//engine/module:registration)",
    )
    answer = con.execute("""SELECT json_extract('{"a":1}', '$.a')""").fetchone()
    check(answer == ("1",), f"json_extract answers '1' (it is {answer})", "link json")
    with tempfile.TemporaryDirectory() as folder:
        path = (Path(folder) / "t.parquet").as_posix()
        con.execute(f"COPY (SELECT 42 AS x) TO '{path}' (FORMAT parquet)")
        back = con.execute(f"SELECT x FROM read_parquet('{path}')").fetchall()
    check(
        back == [(42,)],
        f"a Parquet file is written and read (it is {back})",
        "link parquet",
    )
    zone = con.execute("SELECT now() AT TIME ZONE 'Europe/London'").fetchone()
    check(bool(zone and zone[0]), f"a time zone answers (it is {zone})", "link icu")


def _the_wheel_targets_this_platform() -> None:
    """Check the installed WHEEL's every tag ends with this platform's tag."""
    wheel = importlib.metadata.distribution("sqlearn").read_text("WHEEL") or ""
    tags = re.findall(r"^Tag: (\S+)$", wheel, re.M)
    check(
        bool(PLATFORM) and bool(tags) and all(t.endswith(PLATFORM) for t in tags),
        f"the installed WHEEL's tags end {PLATFORM or '(no tag of ours here)'} "
        f"on {sys.platform} {platform.machine()} (they are {tags})",
        "pack the wheel for this platform (sq_wheel's platform_tag, "
        "engine/wheel/BUILD.bazel), on macOS arm64 or Linux x86-64 or aarch64",
    )


def _without_the_module_import_sqlearn_says_why_and_how_to_fix() -> None:
    """No _duckdb module: import sqlearn fails with Why: and Fix:."""
    probe = (
        "import sys\n"
        "sys.modules['_duckdb'] = None\n"
        "try:\n"
        "    import sqlearn\n"
        "except ImportError as e:\n"
        "    print(isinstance(e.__cause__, ImportError))\n"
        "    print(str(e))\n"
        "else:\n"
        "    print('imported')\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", probe], capture_output=True, text=True, check=False
    )
    said = done.stdout
    check(
        done.returncode == 0
        and said.startswith("True\n")
        and "the _duckdb module, is missing" in said
        and "Why:" in said
        and "Fix:" in said,
        f"without _duckdb, import sqlearn says why and how to fix (it said {said!r}, "
        f"{done.stderr!r})",
        "keep sqlearn/_native.py's refusal of a missing module",
    )


def _a_module_that_is_not_sqlearns_build_is_refused() -> None:
    """Check a _duckdb not sqlearn's build is refused, naming its path."""
    from sqlearn import _native

    with tempfile.TemporaryDirectory() as folder:
        other = Path(folder) / "_duckdb.abi3.so"
        other.write_bytes(b"not sqlearn's engine")
        try:
            _native.load(str(other))
            text = ""
        except ImportError as refused:
            text = str(refused)
    check(
        "its engine is not in the duckdb module" in text
        and str(other) in text
        and "Fix:" in text,
        f"a module not sqlearn's build is refused, naming its path (it said {text!r})",
        "keep sqlearn/_native.py's refusal of another build",
    )


def main() -> int:
    """Run every check; return 0 when all pass, 1 otherwise."""
    _from_the_environment()
    _duckdb_is_sqlearns_build()
    _the_official_extensions_are_compiled_in()
    _the_wheel_targets_this_platform()
    _without_the_module_import_sqlearn_says_why_and_how_to_fix()
    _a_module_that_is_not_sqlearns_build_is_refused()
    for failure in FAILURES:
        print(failure, file=sys.stderr)  # noqa: T201
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
