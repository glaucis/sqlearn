"""sqlearn's build backend: an editable install that compiles nothing.

``uv sync`` installs sqlearn editable through this backend (pyproject.toml's
``[build-system]``, ``backend-path = ["engine/backend"]``): a wheel holding
``sqlearn.pth``, which puts the checkout's ``src/`` then ``build/module/`` on
the import path, and sqlearn's metadata, its version setuptools-scm's. The
module, DuckDB with sqlearn's C++, is Bazel's: ``just build local module``
copies it into ``build/module/`` (``validation/_module.py``). The wheel users
install is Bazel's too (``just build local package``), so a wheel or an sdist
is refused here.

The hooks are PEP 517's and PEP 660's. Its one requirement, setuptools-scm,
is the ``build`` group's, installed in the project's environment, where uv
builds sqlearn without isolation (``no-build-isolation-package``), offline.
METADATA is written by the writer Bazel's site uses
(``engine/bazel/metadata.py``), so the two agree field for field.

When ``SQ_BACKEND_MARK`` names a file, ``build_editable`` writes it: the
proof that uv ran this backend rather than reusing a cached build
(``tests/engine/test_backend.py``).
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import os
import tomllib
import zipfile
from pathlib import Path
from types import ModuleType

CHECKOUT = Path(__file__).resolve().parents[2]
"""The checkout this backend is part of: the project uv builds."""

NAME = "sqlearn"
TAG = "py3-none-any"
REFUSED = (
    "sqlearn's build backend makes the editable install alone: the module "
    "and the wheel are built by Bazel.\nFix: just build local package (the "
    "wheel is Bazel's)"
)

WHEEL = f"""Wheel-Version: 1.0
Generator: sqlearn_backend
Root-Is-Purelib: true
Tag: {TAG}
"""


def _writer() -> ModuleType:
    """Return Bazel's METADATA writer, ``engine/bazel/metadata.py``, by path."""
    path = CHECKOUT / "engine" / "bazel" / "metadata.py"
    spec = importlib.util.spec_from_file_location("sq_metadata", path)
    if spec is None or spec.loader is None:
        msg = f"{path} cannot be imported"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _version() -> str:
    """Return sqlearn's version, setuptools-scm's from git."""
    import setuptools_scm

    return setuptools_scm.get_version(root=str(CHECKOUT))


def _metadata(version: str) -> str:
    """Return sqlearn's METADATA at `version`, from ``[project]`` and the README."""
    pyproject = tomllib.loads((CHECKOUT / "pyproject.toml").read_text(encoding="utf-8"))
    readme = (CHECKOUT / "README.md").read_text(encoding="utf-8")
    return _writer().metadata(pyproject["project"], readme, version)


def _dist_info(version: str) -> str:
    """Return the dist-info folder's name at `version`."""
    return f"{NAME}-{version}.dist-info"


def _write_metadata(metadata_directory: str) -> str:
    """Write the dist-info's METADATA under `metadata_directory`; its name."""
    version = _version()
    folder = Path(metadata_directory) / _dist_info(version)
    folder.mkdir(parents=True, exist_ok=True)
    # Bytes, as the wheel holds them: text mode writes CRLF on Windows.
    (folder / "METADATA").write_bytes(_metadata(version).encode())
    return folder.name


def _record_line(name: str, data: bytes) -> str:
    """Return the RECORD line of the file `name` holding `data`."""
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
    return f"{name},sha256={digest.decode()},{len(data)}"


def get_requires_for_build_editable(config_settings: object = None) -> list[str]:
    """Nothing beyond ``[build-system].requires`` (PEP 660)."""
    return []


def get_requires_for_build_wheel(config_settings: object = None) -> list[str]:
    """Nothing beyond ``[build-system].requires`` (PEP 517)."""
    return []


def prepare_metadata_for_build_editable(
    metadata_directory: str,
    config_settings: object = None,
) -> str:
    """Write sqlearn's dist-info, METADATA alone (PEP 660); return its name."""
    return _write_metadata(metadata_directory)


def prepare_metadata_for_build_wheel(
    metadata_directory: str,
    config_settings: object = None,
) -> str:
    """Write the same dist-info, which ``uv lock`` reads (PEP 517)."""
    return _write_metadata(metadata_directory)


def build_editable(
    wheel_directory: str,
    config_settings: object = None,
    metadata_directory: object = None,
) -> str:
    """Write the editable wheel into `wheel_directory`; return its file name.

    It holds ``sqlearn.pth`` (the checkout's ``src``, then ``build/module``)
    and the dist-info (METADATA, WHEEL, RECORD), nothing compiled.
    """
    version = _version()
    info = _dist_info(version)
    pth = f"{CHECKOUT / 'src'}\n{CHECKOUT / 'build' / 'module'}\n"
    files = {
        f"{NAME}.pth": pth.encode(),
        f"{info}/METADATA": _metadata(version).encode(),
        f"{info}/WHEEL": WHEEL.encode(),
    }
    record = [_record_line(name, data) for name, data in files.items()]
    files[f"{info}/RECORD"] = ("\n".join([*record, f"{info}/RECORD,,"]) + "\n").encode()
    name = f"{NAME}-{version}-{TAG}.whl"
    with zipfile.ZipFile(Path(wheel_directory) / name, "w") as wheel:
        for member, data in files.items():
            wheel.writestr(zipfile.ZipInfo(member, (1980, 1, 1, 0, 0, 0)), data)
    mark = os.environ.get("SQ_BACKEND_MARK")
    if mark:
        Path(mark).write_text(f"{name}\n", encoding="utf-8")
    return name


def build_wheel(
    wheel_directory: str,
    config_settings: object = None,
    metadata_directory: object = None,
) -> str:
    """Refused: the wheel is Bazel's."""
    raise RuntimeError(REFUSED)


def build_sdist(
    sdist_directory: str,
    config_settings: object = None,
) -> str:
    """Refused: sqlearn has no sdist; the wheel is Bazel's."""
    raise RuntimeError(REFUSED)
