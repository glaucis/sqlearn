"""The copy a Python test runs from (engine/bazel/tree.bzl's sq_tree).

The tree test (//engine/bazel/tests/pytest:tree_test), over
`tree_test_subject`, a copy of one file of this package, tools/pixi.lock and
one exported file of the local repository duckdb_python: the copy holds
exactly those three files, each at its place in the repository (the local
repository's at its path in MODULE.bazel), none a link; and a file's
`Path.resolve()` stays in the copy, so a test that finds the repository by
`Path(__file__).resolve().parents[n]` finds the copy, never the checkout.
It declares no justfile, so the copy holds sq_tree's placeholder at the
root, which `just` refuses with a `Fix:` line: a `just` that searches upward
from the copy never reaches the checkout's through Bazel's execroot.

The sandbox stages a folder Bazel made as a folder of links, one a file, to
the folder itself in Bazel's output tree: that folder is the copy, its real
path the one the main runs a test from (engine/bazel/pytest_main.py).

    tree_test.py <the copy, as the runfiles hold it> <just>
"""

import subprocess
import sys
from pathlib import Path

EXPECTED = {
    "engine/bazel/tests/pytest/fixtures/test_two_pass.py",
    "tools/pixi.lock",
    "engine/duckdb-python/external/duckdb/extension/loader/"
    "static_extension_autoregister.cpp",
}
"""The paths the copy holds, each at its place in the repository."""

PLACEHOLDER = "justfile"
"""The placeholder sq_tree writes when a target declares no justfile."""

FIX = "Fix: add //:justfiles to its data"
"""What `just` names when it meets the placeholder."""


def _files(folder: Path) -> set[str]:
    return {
        path.relative_to(folder).as_posix()
        for path in folder.rglob("*")
        if not path.is_dir()
    }


def main(given: str, just: str) -> int:
    """Return 0 when every property holds; print each that does not."""
    failures = []
    staged = Path(given).absolute()
    # This file's own path in the runfiles leads to the checkout's source.
    checkout = Path(__file__).resolve().parents[4]

    whole = EXPECTED | {PLACEHOLDER}
    found = _files(staged)
    if found != whole:
        failures.append(
            f"The copy holds {sorted(found)}, not {sorted(whole)}.\n"
            "Fix: sq_tree copies each file of srcs to its place (engine/bazel/tree.bzl)"
        )

    place = sorted(EXPECTED)[0]
    copy = (staged / place).resolve().parents[len(Path(place).parts) - 1]
    if _files(copy) != whole:
        failures.append(
            f"The copy {copy} holds {sorted(_files(copy))}, not {sorted(whole)}.\n"
            "Fix: sq_tree copies each file of srcs to its place (engine/bazel/tree.bzl)"
        )
    if copy.is_relative_to(checkout):
        failures.append(
            f"The copy {copy} lies in the checkout {checkout}.\n"
            "Fix: the copy is an output of Bazel (engine/bazel/tree.bzl)"
        )

    for place in sorted(EXPECTED & found):
        if (copy / place).is_symlink():
            failures.append(
                f"{copy / place} is a link, not a file of the copy.\n"
                "Fix: sq_tree copies, never links (engine/bazel/tree.bzl)"
            )
        resolved = (staged / place).resolve()
        reached = next(
            (parent for parent in resolved.parents if parent in (copy, checkout)),
            None,
        )
        if reached != copy:
            failures.append(
                f"{place} resolves to {resolved}, whose parents reach {reached}, "
                f"not the copy {copy}.\n"
                "Fix: the copy holds files, never links into the checkout "
                "(engine/bazel/tree.bzl)"
            )

    done = subprocess.run(
        [str(Path(just).absolute()), "--summary"],
        cwd=copy / "tools",
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode == 0 or FIX not in done.stderr:
        failures.append(
            f"just --summary in the copy gave {done.returncode}: "
            f"{done.stdout}{done.stderr}\n"
            "Fix: sq_tree writes a placeholder justfile just refuses, naming "
            f"{FIX!r}, when a target declares none (engine/bazel/tree.bzl)"
        )

    for failure in failures:
        print(failure)  # noqa: T201
    if not failures:
        print(f"The copy {copy} holds its {len(EXPECTED)} files and the placeholder.")  # noqa: T201
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
