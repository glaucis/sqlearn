"""The sqlearn package: the bindings alone, until the C++ brings the rest.

Its two refusals (no _duckdb module; one that is not sqlearn's build) are
also the installed wheel's checks (engine/wheel/installed_checks.py), and
tests/engine/test_build.py's under CMake until part 7: here they run in
the package's own process, where the Python coverage gate
(//tests:coverage_test) counts their lines.
"""

import sys

import pytest

import sqlearn as sq


def test_the_package_gives_only_the_bindings_names():
    """sqlearn gives its version, its errors and version(), nothing else."""
    assert sq.__all__ == ["__version__", "errors", "version"]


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
