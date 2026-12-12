"""Hold Bazel's Python and its packages to uv.lock.

The lock test (//engine/bazel/python:lock_test): Bazel's Python is its own
3.12, never .venv's, and the nanobind and numpy it holds are the versions
uv.lock names, so DuckDB's binding objects and the bindings compile against
the lock's packages.

    lock_test.py <uv.lock>
"""

import importlib.metadata
import importlib.util
import sys
import tomllib
from pathlib import Path

PACKAGES = ("nanobind", "numpy")
"""The packages DuckDB's binding objects and the bindings take from Bazel's
Python."""

NANOBIND_FILES = ("cmake/darwin-ld-cpython.sym",)
"""What the module's link reads of nanobind's package, from its folder
(//engine/bazel/python:nanobind_cpython_symbols)."""


def locked(lock: Path) -> dict[str, str]:
    """Return the version uv.lock names for each of PACKAGES.

    Raises ValueError when the lock holds two entries of one of them: the
    test cannot tell which the build should have taken.
    """
    data = tomllib.loads(lock.read_text(encoding="utf-8"))
    versions: dict[str, str] = {}
    for entry in data["package"]:
        name = entry["name"]
        if name not in PACKAGES:
            continue
        if name in versions:
            raise ValueError(
                f"uv.lock holds {name} twice ({versions[name]} and {entry['version']})"
            )
        versions[name] = entry["version"]
    return versions


def main(argv: list[str]) -> int:
    """Return 0 when every property holds; print each that does not."""
    failures = []
    if sys.version_info[:2] != (3, 12):
        failures.append(f"Python is {sys.version_info[:2]}, not (3, 12)")
    for where in (sys.prefix, sys.base_prefix, sys.executable):
        if ".venv" in Path(where).resolve().parts:
            failures.append(f"Python is .venv's: {where}")
    versions = locked(Path(argv[1]))
    for name in PACKAGES:
        want = versions.get(name)
        try:
            have = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            have = None
        if want is None or have != want:
            failures.append(f"{name} is {have}, uv.lock names {want}")
    spec = importlib.util.find_spec("nanobind")
    if spec is None or spec.origin is None:
        failures.append("nanobind's package is not importable")
    else:
        folder = Path(spec.origin).parent
        failures.extend(
            f"nanobind's package has no {name} ({folder})"
            for name in NANOBIND_FILES
            if not (folder / name).is_file()
        )
    for failure in failures:
        print(failure, file=sys.stderr)  # noqa: T201
    if failures:
        print(  # noqa: T201
            "Fix: give Bazel the lock's packages (pip.parse in MODULE.bazel), "
            "then tools/bin/bazel mod deps --lockfile_mode=update",
            file=sys.stderr,
        )
        return 1
    held = ", ".join(f"{name} {versions[name]}" for name in PACKAGES)
    print(f"Python {sys.version.split()[0]} at {sys.prefix}: {held}, as uv.lock names")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
