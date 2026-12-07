"""Import sqlearn and duckdb from the folder Bazel makes, in Bazel's Python.

The imports test (//engine/module:module_imports_test): the site folder
(engine/bazel/site.bzl) is one a Python imports from as it is, with the one
binary Bazel links (engine/bazel/module.bzl). sqlearn and duckdb import from
it: sqlearn says the build's version (the flag //engine:version's, from
//engine:version_file), duckdb the pinned 2.0.1; the binary
registers its five extensions when it loads, sqlearn's among them, which
the loader's list must name; the binary has the place's name
(`_duckdb.abi3.so` on macOS and Linux, `_duckdb.pyd` on Windows); the
functions the extension registers where gram and linalg are built (SQ_GRAM,
SQ_LINALG: macOS and Linux, on their BLAS) are there, and on Windows, where
neither is built (no BLAS, #89), they are not; on Windows the binary
names python3.dll, the stable ABI's, and no python3XY.dll of one version
(part 8b's task 10: its import table's names, read as the binary's bytes);
and nothing comes from .venv.

    module_imports_test.py <the site folder> <the version file> \
        <the binary's name> <with | without the BLAS functions>
"""

import os
import re
import sys
from pathlib import Path

DUCKDB = "2.0.1"
"""DuckDB's tag in engine/cmake/pins.cmake, without its "v"."""

DUCKDB_COMMIT = "8d78114e90"
"""DuckDB's commit in engine/cmake/pins.cmake, cut to ten digits as
sqlearn_version() gives it."""

LOADED = ("core_functions", "json", "parquet", "icu", "sqlearn")
"""The extensions the loader registers that duckdb_extensions() lists; the
two capabilities (httplib, loadable_extensions) are not extensions it
shows."""

BLAS_FUNCTIONS = (
    "sqlearn_gram",
    "sqlearn_gram_target",
    "sqlearn_eigh",
    "sqlearn_cholesky",
    "sqlearn_solve",
    "sqlearn_inv",
)
"""What the extension registers under SQ_GRAM and SQ_LINALG
(engine/extension/src/sqlearn_extension.cpp), where gram and linalg are
built: macOS and Linux, not Windows (engine/extension/BUILD.bazel)."""

WITH_BLAS = {"with": True, "without": False}
"""The fourth argument: whether the place builds the BLAS functions."""


def main(site: str, version_file: str, binary: str, blas: str) -> int:
    """Return 0 when every check passes, 1 when one fails, each said."""
    if blas not in WITH_BLAS:
        print(  # noqa: T201
            f"The fourth argument is {blas!r}, not one of {', '.join(WITH_BLAS)}.\n"
            "Fix: give the test the place's word (engine/module/BUILD.bazel)",
            file=sys.stderr,
        )
        return 1
    version = Path(version_file).read_text(encoding="utf-8").strip()
    import _duckdb
    import duckdb

    import sqlearn

    failures = []

    def check(passed: bool, said: str, fix: str) -> None:
        if passed:
            print(said)  # noqa: T201
        else:
            failures.append(f"Not so: {said}\nFix: {fix}")

    check(
        sqlearn.__version__ == version,
        f"sqlearn.__version__ is {version!r} (it is {sqlearn.__version__!r})",
        "the site folder's sqlearn-<version>.dist-info/METADATA says the "
        "flag's version (sq_site, engine/bazel/site.bzl)",
    )
    check(
        duckdb.__version__ == DUCKDB,
        f"duckdb.__version__ is {DUCKDB!r} (it is {duckdb.__version__!r})",
        "duckdb/_version.py's version line is replaced by the pinned "
        "version (sq_site, engine/bazel/site.bzl)",
    )

    connection = duckdb.connect()
    line = connection.sql("SELECT sqlearn_version()").fetchall()[0][0]
    start = f"sqlearn {version}, DuckDB {DUCKDB} ({DUCKDB_COMMIT})"
    check(
        line.startswith(start),
        f"SELECT sqlearn_version() starts {start!r} (it is {line!r})",
        "the loader registers sqlearn (//engine/module:registration_loader) and the "
        "build identity reads the flag //engine:version",
    )
    loaded = {
        name
        for (name,) in connection.sql(
            "SELECT extension_name FROM duckdb_extensions() WHERE loaded"
        ).fetchall()
    }
    missing = [name for name in LOADED if name not in loaded]
    check(
        not missing,
        f"duckdb_extensions() gives {', '.join(LOADED)} as loaded "
        f"(missing: {', '.join(missing) or 'none'})",
        "name each in the loader's list (//engine/module:registration_loader)",
    )
    registered = {
        name
        for (name,) in connection.sql(
            "SELECT DISTINCT function_name FROM duckdb_functions() "
            "WHERE starts_with(function_name, 'sqlearn_')"
        ).fetchall()
    }
    if WITH_BLAS[blas]:
        missing = [name for name in BLAS_FUNCTIONS if name not in registered]
        check(
            not missing,
            f"the extension registers {', '.join(BLAS_FUNCTIONS)} "
            f"(missing: {', '.join(missing) or 'none'})",
            "compile gram_function.cpp and linalg_functions.cpp with SQ_GRAM "
            "and SQ_LINALG where gram and linalg are built "
            "(engine/extension/BUILD.bazel)",
        )
    else:
        present = [name for name in BLAS_FUNCTIONS if name in registered]
        check(
            not present,
            f"the extension registers none of {', '.join(BLAS_FUNCTIONS)} "
            f"(it registers: {', '.join(present) or 'none'})",
            "leave gram_function.cpp, linalg_functions.cpp, SQ_GRAM and "
            "SQ_LINALG out where no BLAS is built (engine/extension/BUILD.bazel)",
        )
    check(
        os.path.basename(_duckdb.__file__ or "") == binary,
        f"the binary is {binary} (it is {_duckdb.__file__})",
        "name the module by the place (sq_module's out, engine/module/BUILD.bazel)",
    )

    if binary.endswith(".pyd") and _duckdb.__file__:
        # The DLLs a Windows binary imports are named in its import table as
        # plain text: the stable ABI's is python3.dll.
        named = sorted(
            {
                m.decode().lower()
                for m in re.findall(
                    rb"python3\d*\.dll",
                    Path(_duckdb.__file__).read_bytes(),
                    re.IGNORECASE,
                )
            }
        )
        check(
            named == ["python3.dll"],
            "the binary imports python3.dll alone of Python's DLLs "
            f"(it names {', '.join(named) or 'none'})",
            "link the module against python3.lib, the stable ABI's, never "
            "python3XY.lib (engine/bazel/module.bzl)",
        )

    folder = os.path.realpath(site)
    for module, file in [
        ("_duckdb", _duckdb.__file__),
        ("duckdb", duckdb.__file__),
        ("sqlearn", sqlearn.__file__),
    ]:
        if file is None:
            check(
                False,
                f"{module} is imported from a file (its __file__ is None)",
                "import it from the site folder (:site_lib), not as a "
                "namespace package",
            )
            continue
        # A package's file is its __init__.py, one folder below the site.
        place = os.path.dirname(os.path.abspath(file))
        if module != "_duckdb":
            place = os.path.dirname(place)
        check(
            os.path.realpath(place) == folder,
            f"{module} is imported from the site folder {folder} (it is {file})",
            "put :site_lib before anything else that holds it",
        )
    prefix = Path(sys.prefix).resolve()
    check(
        ".venv" not in prefix.parts,
        f"the Python is Bazel's, not .venv's (sys.prefix is {sys.prefix})",
        "run the test with Bazel, whose py_test takes rules_python's interpreter",
    )

    for failure in failures:
        print(failure, file=sys.stderr)  # noqa: T201
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:5]))
