"""The wheel's check, validation/_wheel.py, on the wheel Bazel packs.

//engine/wheel:wheel_test runs `_wheel.main` with `--site-packages`, numpy's
folder of this test's own Python: its name and members (the static
findings), abi3audit, and the smoke, installed without uv
(`_wheel.install`).

    wheel_test.py <the wheel>
"""

import os
import sys
from pathlib import Path

import numpy

from validation import _wheel


def main(wheel: str) -> int:
    """Return `_wheel.main`'s answer on `wheel`."""
    # abi3audit runs as `sys.executable -m abi3audit`: the child imports
    # what this test does.
    os.environ["PYTHONPATH"] = os.pathsep.join(
        str(Path(entry).absolute()) for entry in sys.path if entry
    )
    numpy_folder = Path(numpy.__file__).parents[1]
    return _wheel.main(["--site-packages", str(numpy_folder), wheel])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
