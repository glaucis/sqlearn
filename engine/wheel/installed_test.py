"""The wheel installed, then checked by its own Python.

//engine/wheel:installed_test installs the wheel Bazel packs with
validation/_wheel.py's `install` (no uv, no other package beside it), then
runs installed_checks.py with the environment's Python, isolated (`-I`), from
an empty folder.

    installed_test.py <the wheel> <installed_checks.py>
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from validation import _wheel


def main(wheel: str, checks: str) -> int:
    """Return the checks' exit code, or 1 when the wheel is refused."""
    scratch = Path(os.environ.get("TEST_TMPDIR") or tempfile.mkdtemp())
    try:
        python = _wheel.install(Path(wheel), scratch / "env")
    except ValueError as refused:
        print(refused, file=sys.stderr)  # noqa: T201
        return 1
    away = scratch / "away"
    away.mkdir()
    done = subprocess.run(
        [str(python), "-I", str(Path(checks).absolute())], cwd=away, check=False
    )
    return done.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
