"""Hold a test on each Python to that Python and the lock's packages.

The versions test runs once a version of MODULE.bazel
(//engine/bazel/tests:python_versions_test on 3.12, the default, and
`python_versions_test_py313` and `_py314` by their own `python_version`):
the interpreter is Bazel's of that version, and the numpy it imports is the
version uv.lock names, from the hub's packages of that version (MODULE.bazel,
one pip.parse a version), on Windows too since part 8b's task 7.

3.12's also reads `--compatibilities`, each version's target_compatible_with
under each place (engine/bazel/tests/python_compatibilities.bzl): Windows'
tests run on 3.12 alone, as `just/test.just` runs them today (ruling 10 of
docs/plans/archived/2026-12-06-bazel-part-8a-bazel-and-msvc-the-engines-tests.md),
every other place on every version.

With `--machine`, the processor the interpreter runs on, as
`platform.machine()` gives it, is the place's: on Windows arm64 an x64
Python would run emulated and pass every other test (part 8a's review focus
1), so the place's own word for its processor is held, and printed with
`sys.version` (part 8b's task 10).

    python_versions_test.py <uv.lock> <major.minor> [--compatibilities <json>]
        [--machine <name>]
"""

import importlib.metadata
import json
import platform
import sys
import tomllib
from pathlib import Path

# The Pythons Windows' tests run on (ruling 10).
WINDOWS_PYTHONS = ("3.12",)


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


def incompatible(label: str) -> bool:
    """Return whether a label is platforms' `incompatible`, however spelt.

    Bazel writes it `@@platforms//:incompatible` or with the canonical
    repository's suffix (`@@platforms+//`).
    """
    repository, _, target = label.partition("//")
    return (
        target == ":incompatible" and repository.lstrip("@").rstrip("+") == "platforms"
    )


def compatibility_problems(read: dict[str, dict[str, list[str]]]) -> list[str]:
    """Return each place whose compatible versions are not ruling 10's.

    `read` is `{place: {version: [label, ...]}}`: a version is compatible at
    a place unless its labels hold `@platforms//:incompatible`.
    """
    if not read:
        return ["No place was read: the compatibilities file is empty"]
    problems = []
    for place, versions in sorted(read.items()):
        compatible = sorted(
            version
            for version, labels in versions.items()
            if not any(incompatible(label) for label in labels)
        )
        want = sorted(WINDOWS_PYTHONS if place.startswith("windows_") else versions)
        if compatible != want:
            problems.append(
                f"{place}: the targets of {compatible} are compatible, "
                f"not those of {want}"
            )
    return problems


def main(argv: list[str]) -> int:
    """Return 0 when the Python, numpy and the compatibilities are as asked."""
    options = dict(zip(argv[3::2], argv[4::2], strict=False))
    if (
        len(argv) < 3
        or len(argv) % 2 == 0
        or not set(options) <= {"--compatibilities", "--machine"}
    ):
        print(  # noqa: T201
            "Fix: python_versions_test.py <uv.lock> <major.minor> "
            "[--compatibilities <json>] [--machine <name>]",
            file=sys.stderr,
        )
        return 2
    want = tuple(int(part) for part in argv[2].split("."))
    # Each kind of failure with the Fix: line that fits it.
    failures: list[tuple[str, str]] = []
    if "--machine" in options:
        print(f"Python {sys.version} on {platform.machine()}")  # noqa: T201
        if platform.machine() != options["--machine"]:
            failures.append(
                (
                    f"Python runs on {platform.machine()}, not the place's "
                    f"{options['--machine']}",
                    "Fix: give the place Bazel's interpreter of its own processor "
                    "(MODULE.bazel's python.toolchain, rules_python's platforms)",
                )
            )
    if "--compatibilities" in options:
        read = json.loads(
            Path(options["--compatibilities"]).read_text(encoding="utf-8")
        )
        failures += [
            (
                problem,
                "Fix: make a version's targets incompatible on Windows by "
                "sq_python_compatibility (engine/bazel/python/package.bzl), "
                "Windows' versions being WINDOWS_PYTHONS",
            )
            for problem in compatibility_problems(read)
        ]
    if sys.version_info[:2] != want:
        failures.append(
            (
                f"Python is {sys.version_info[:2]}, not {want}",
                f'Fix: give the test python_version = "{argv[2]}", and Bazel '
                "that Python (python.toolchain in MODULE.bazel)",
            )
        )
    numpy = locked_numpy(Path(argv[1]))
    have = importlib.metadata.version("numpy")
    if have != numpy:
        failures.append(
            (
                f"numpy is {have}, uv.lock names {numpy}",
                "Fix: give Bazel the lock's packages for that Python "
                "(pip.parse in MODULE.bazel, from uv.lock)",
            )
        )
    for failure, fix in failures:
        print(failure, file=sys.stderr)  # noqa: T201
        print(fix, file=sys.stderr)  # noqa: T201
    if failures:
        return 1
    print(f"Python {sys.version.split()[0]}: numpy {numpy}, as uv.lock names")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
