"""The wheel's check, validation/_wheel.py, on the wheel Bazel packs.

//engine/wheel:wheel_test runs `_wheel.main` with `--site-packages`, numpy's
folder of this test's own Python: its name and members (the static
findings), abi3audit, and the smoke, installed without uv
(`_wheel.install`). On Linux, where the wheel is tagged manylinux_2_28 by
its build and never repaired, validation/_manylinux.py's two reads too:
its libraries' ELF (`elf_findings`, by the locked llvm-readelf) and its tag
(`tag_findings`), each finding a failure.

    wheel_test.py <the wheel> <the locked llvm-readelf>
"""

import os
import platform
import sys
from pathlib import Path

import numpy

from validation import _manylinux, _wheel


def linux_findings(wheel: str, readelf: str) -> list[str]:
    """Return `_manylinux`'s ELF and tag findings on `wheel`; none off Linux."""
    if not sys.platform.startswith("linux"):
        return []
    # _llvm.root() reads SQ_LLVM_ROOT, the folder above bin/, not the PATH.
    os.environ["SQ_LLVM_ROOT"] = str(Path(readelf).absolute().parent.parent)
    try:
        return _manylinux.elf_findings(Path(wheel)) + _manylinux.tag_findings(
            Path(wheel), platform.machine()
        )
    except _manylinux.Refused as refused:
        return [str(refused)]


def main(wheel: str, readelf: str) -> int:
    """Return 1 on a Linux finding, else `_wheel.main`'s answer on `wheel`."""
    found = linux_findings(wheel, readelf)
    for finding in found:
        print(f"{Path(wheel).name}: {finding}", file=sys.stderr)  # noqa: T201
    if found:
        print(  # noqa: T201
            "Fix: the wheel must run on glibc 2.28 with no other library and be "
            "tagged manylinux_2_28 of its processor (engine/wheel/BUILD.bazel, "
            "sq_wheel's platform_tag; engine/bazel/module.bzl)",
            file=sys.stderr,
        )
        return 1
    # abi3audit runs as `sys.executable -m abi3audit`: the child imports
    # what this test does.
    os.environ["PYTHONPATH"] = os.pathsep.join(
        str(Path(entry).absolute()) for entry in sys.path if entry
    )
    numpy_folder = Path(numpy.__file__).parents[1]
    return _wheel.main(["--site-packages", str(numpy_folder), wheel])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
