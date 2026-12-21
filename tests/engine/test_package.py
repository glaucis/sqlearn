"""The sqlearn package: the bindings alone, until the C++ brings the rest.

Its two refusals (no _duckdb module; one that is not sqlearn's build) are
also the installed wheel's checks (engine/wheel/installed_checks.py): here
they run in the package's own process, where the Python coverage gate
(//tests:coverage_test) counts their lines.
"""

import re
import sys
from pathlib import Path

import pytest

import sqlearn as sq

REPO = Path(__file__).resolve().parents[2]

BUILT_IN = ["core_functions", "parquet", "json", "icu"]
"""DuckDB's extensions the module links (engine/module/BUILD.bazel's
registration), besides sqlearn's own."""


def test_the_package_gives_only_the_bindings_names():
    """sqlearn gives its version, Config, Impute, Model, OneHot, Scale,
    Selector, Step, agg, cols, encode, errors, fn, get_config, impute, out,
    scale, set_config and version(), no more."""
    assert sq.__all__ == [
        "Config",
        "Impute",
        "Model",
        "OneHot",
        "Scale",
        "Selector",
        "Step",
        "__version__",
        "agg",
        "cols",
        "encode",
        "errors",
        "fn",
        "get_config",
        "impute",
        "out",
        "scale",
        "set_config",
        "version",
    ]


def test_an_internal_error_is_a_sqlearn_error():
    """The class the bindings raise for a broken precondition."""
    assert issubclass(sq.errors.InternalError, sq.errors.SqlearnError)


def test_the_public_api_is_the_recorded_one():
    """Every public name and signature is tests/public_api.txt.

    A change to the API rewrites it with `just build local api`, committed
    with the change.
    """
    from tests import public_api

    assert public_api.render() == public_api.RECORD.read_text(encoding="utf-8")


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


def pinned_duckdb_tag():
    """Return the DuckDB release the module is built from: SQ_DUCKDB_TAG in
    engine/cmake/pins.cmake."""
    pins = (REPO / "engine" / "cmake" / "pins.cmake").read_text(encoding="utf-8")
    found = re.search(r'^set\(SQ_DUCKDB_TAG "([^"]+)"\)', pins, re.MULTILINE)
    if found is None:
        raise AssertionError("engine/cmake/pins.cmake sets no `SQ_DUCKDB_TAG`")
    return found.group(1)


def test_every_builtin_extension_loads(tmp_path):
    """Each of DuckDB's extensions the module links loads from the module,
    with no INSTALL, and answers; DuckDB is the pinned release.

    A static initialiser or an extension's archive lost at the link would
    leave the module importable but the extension missing.
    """
    import duckdb

    connection = duckdb.connect()
    for name in BUILT_IN:
        connection.execute(f"LOAD {name}")
    rows = connection.execute(
        "SELECT extension_name, loaded, install_mode FROM duckdb_extensions() "
        "WHERE extension_name IN ('core_functions', 'parquet', 'json', 'icu')"
    ).fetchall()
    assert sorted(rows) == sorted(
        (name, True, "STATICALLY_LINKED") for name in BUILT_IN
    )
    answers = connection.execute(
        "SELECT list_sum([1, 2]), json_extract('{\"a\": 1}', '$.a')::INTEGER, "
        "strftime(TIMESTAMPTZ '2020-01-01 00:00:00+00' AT TIME ZONE 'Asia/Tokyo', "
        "'%H')"
    ).fetchone()
    assert answers == (3, 1, "09")
    written = tmp_path / "answer.parquet"
    connection.execute(f"COPY (SELECT 42 AS x) TO '{written}' (FORMAT parquet)")
    read = connection.execute(f"SELECT x FROM read_parquet('{written}')").fetchall()
    assert read == [(42,)]
    assert connection.execute("SELECT version()").fetchone() == (pinned_duckdb_tag(),)
