"""The validation runners under Bazel: a runner's test, and the copy of results.

    validate_main.py test --tree <copy> <module>
    validate_main.py results [<area> ...]

`test` is the main of `//validation:validate_<area>_test`
(validation/BUILD.bazel's sq_validate_test): it runs ``python -m validation
--out "$TEST_UNDECLARED_OUTPUTS_DIR" <module>`` from a copy of what the
target declares (engine/bazel/tree.bzl), copied again into TEST_TMPDIR, so
the runner finds the copy's files and nothing of the checkout's. The runner
prints its counts; a failed case fails the test (ADR 0016).

`results` is the main of `bazel run //validation:results -- <area> ...`: it
copies each area's results and the environment from that runner test's last
outputs (``bazel-testlogs``) into the checkout, refusing a run that failed
or is missing (validation/__main__.py's copy_results). A test never writes
the tree; this run does, and only those files.
"""

import argparse
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path


def _test(tree: Path, module: str) -> int:
    """Run the runner `module` from a copy of `tree`, its outputs Bazel's."""
    for name in ("TEST_TMPDIR", "TEST_UNDECLARED_OUTPUTS_DIR"):
        if not os.environ.get(name):
            sys.exit(f"{name} is not set.\nFix: run it as a test, with bazel test")
    root = Path(os.environ["TEST_TMPDIR"]).absolute() / "root"
    shutil.copytree(tree, root, symlinks=False, dirs_exist_ok=True)
    # Bazel's copy is read-only, and the runner writes nothing under the root.
    for path in root.rglob("*"):
        path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    environment = {
        **os.environ,
        # The copy first, then what Bazel put on this test's import path:
        # the module's site folder and the lock's packages.
        "PYTHONPATH": os.pathsep.join([str(root), *sys.path[1:]]),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    out = os.environ["TEST_UNDECLARED_OUTPUTS_DIR"]
    command = [sys.executable, "-m", "validation", "--out", out, module]
    return subprocess.run(command, cwd=root, env=environment, check=False).returncode


def _results(areas: list[str]) -> int:
    """Copy the areas' last passed results into the checkout `bazel run` names."""
    workspace = os.environ.get("BUILD_WORKSPACE_DIRECTORY")
    if not workspace:
        sys.exit(
            "BUILD_WORKSPACE_DIRECTORY is not set.\n"
            "Fix: tools/bin/bazel run //validation:results -- <area> ..."
        )
    from validation import __main__ as entry

    repo = Path(workspace)
    return entry.copy_results(areas, repo / "bazel-testlogs", repo)


def main(argv: list[str]) -> int:
    """Parse ``test --tree <copy> <module>`` or ``results [<area> ...]`` and run."""
    parser = argparse.ArgumentParser(prog="validate_main.py")
    commands = parser.add_subparsers(dest="command", required=True)
    test = commands.add_parser("test", help="run one runner as a Bazel test")
    test.add_argument("--tree", type=Path, required=True)
    test.add_argument("module")
    results = commands.add_parser("results", help="copy results into the tree")
    results.add_argument("areas", nargs="*")
    arguments = parser.parse_args(argv)
    if arguments.command == "test":
        return _test(arguments.tree, arguments.module)
    return _results(arguments.areas)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
