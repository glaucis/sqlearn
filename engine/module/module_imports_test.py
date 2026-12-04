"""Import sqlearn and duckdb from the folder Bazel makes, in Bazel's Python.

The imports test (//engine/module:module_imports_test): the site folder
(engine/bazel/site.bzl) is one a Python imports from as it is, with the one
binary Bazel links (engine/bazel/module.bzl). sqlearn and duckdb import from
it: sqlearn says the build's version (the flag //engine:version's, from
//engine:version_file), duckdb the pinned 2.0.1; the binary
registers its five extensions when it loads, sqlearn's among them, which
the loader's list must name; and nothing comes from .venv.

    module_imports_test.py <the site folder> <the version file>
"""

import os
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


def main(site: str, version_file: str) -> int:
    """Return 0 when every check passes, 1 when one fails, each said."""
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
    sys.exit(main(sys.argv[1], sys.argv[2]))
