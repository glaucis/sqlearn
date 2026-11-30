"""The justfile as the tests read it: every file of it, or as data.

The justfile is the root ``justfile`` and the files it imports from ``just/``,
so a test that copies or reads the root alone sees almost nothing of it.
"""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]


def files() -> list[Path]:
    """Return the root justfile, then each file under ``just/``, by name."""
    return [REPO / "justfile", *sorted((REPO / "just").glob("*.just"))]


def text() -> str:
    """Return the whole justfile's text, a blank line between its files."""
    return "\n\n".join(path.read_text(encoding="utf-8") for path in files())


def copy(to: Path, name: str = "justfile") -> None:
    """Copy the justfile into `to`, the root as `name` and ``just/`` beside it."""
    shutil.copy(REPO / "justfile", to / name)
    shutil.copytree(REPO / "just", to / "just", dirs_exist_ok=True)


def dump() -> dict[str, Any]:
    """Return the justfile as data, whichever file each recipe is in."""
    done = subprocess.run(
        ["just", "--dump", "--dump-format", "json"],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    )
    found: dict[str, Any] = json.loads(done.stdout)
    return found


OLD = frozenset(
    [
        "affected",
        "api-snapshot",
        "audit-groups",
        "bench-engine",
        "bench-queue",
        "benchmarks-due",
        "build-docs",
        "build-engine",
        "build-package",
        "build-site",
        "build-tools",
        "cache-hash",
        "check-docstring-args",
        "check-docstrings",
        "check-licences",
        "check-lockfile",
        "check-no-devdata",
        "check-platform",
        "check-release-assets",
        "check-release-tag",
        "check-secrets",
        "check-spelling",
        "check-stubs",
        "check-types",
        "check-types-mypy",
        "check-wheel",
        "checkable-tree",
        "ci-msvc-env",
        "ci-tools-linux",
        "ci-tools-macos",
        "ci-tools-windows",
        "clean-github-caches",
        "clean-stale",
        "compiler-stamp",
        "coverage-engine",
        "docs",
        "docstrings",
        "done",
        "fetch-inventories",
        "fetch-mathjax",
        "fetch-mull",
        "fmt-engine",
        "fmt-markdown",
        "fmt-python",
        "format",
        "full",
        "fuzz",
        "headers-alone",
        "iwyu-engine",
        "leaks-engine",
        "links",
        "lint",
        "lint-markdown",
        "lint-python",
        "mutate-engine",
        "place",
        "probe-cxx26",
        "profile",
        "release-assets",
        "remember-tree",
        "sanitize",
        "sql",
        "stores-stale",
        "stubs",
        "sweep",
        "sweep-stale",
        "test-all",
        "test-engine",
        "test-engine-changed",
        "test-hooks",
        "test-python-versions",
        "test-sql",
        "tidy",
        "tidy-engine",
        "types",
        "upgrade-dependencies",
        "validate-all",
        "verify-checks",
        "verify-engine",
        "verify-linux",
        "verify-mutate",
        "verify-windows",
        "verify-windows-engine",
    ]
)
"""Names the grammar replaced."""
