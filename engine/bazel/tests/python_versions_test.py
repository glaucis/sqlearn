"""Hold a test on another Python to that Python and the lock's packages.

The versions test (//engine/bazel/tests:python_versions_test) runs on
Python 3.13 by its own `python_version`: the interpreter is Bazel's 3.13,
and the numpy it imports is the version uv.lock names, from the hub's 3.13
packages (MODULE.bazel, one pip.parse a version).

    python_versions_test.py <uv.lock> <major.minor>
"""

import importlib.metadata
import sys
import tomllib
from pathlib import Path


def locked_numpy(lock: Path) -> str:
    """Return the numpy version uv.lock names.

    Raises ValueError when the lock holds numpy twice or not at all: the test
    cannot tell which the hub should have taken.
    """
    data = tomllib.loads(lock.read_text(encoding="utf-8"))
    versions = [
        entry["version"] for entry in data["package"] if entry["name"] == "numpy"
    ]
    if len(versions) != 1:
        raise ValueError(f"uv.lock holds numpy {len(versions)} times: {versions}")
    return versions[0]


def main(argv: list[str]) -> int:
    """Return 0 when the Python and numpy are the ones asked for."""
    want = tuple(int(part) for part in argv[2].split("."))
    failures = []
    if sys.version_info[:2] != want:
        failures.append(f"Python is {sys.version_info[:2]}, not {want}")
    numpy = locked_numpy(Path(argv[1]))
    have = importlib.metadata.version("numpy")
    if have != numpy:
        failures.append(f"numpy is {have}, uv.lock names {numpy}")
    for failure in failures:
        print(failure, file=sys.stderr)  # noqa: T201
    if failures:
        print(  # noqa: T201
            f'Fix: give the test python_version = "{argv[2]}", and Bazel that '
            "Python and its packages (python.toolchain and pip.parse in MODULE.bazel)",
            file=sys.stderr,
        )
        return 1
    print(f"Python {sys.version.split()[0]}: numpy {numpy}, as uv.lock names")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
