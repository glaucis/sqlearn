"""A child pytest, with xdist's workers, keeps its folders in the test's own.

As `test__tests_report` starts `pytest -n 2`: given no `--basetemp`, the
child's controller makes its base folder under pytest's temporary root,
`pytest-of-<user>` in the system's folder by default, shared by every
target running at once. PYTEST_DEBUG_TEMPROOT, which the main sets, is that
root. The child's root is its own folder, whatever lies above it.
"""

import os
import subprocess
import sys
from pathlib import Path

INNER = """
import os
from pathlib import Path


def test_one(tmp_path, request):
    (Path(os.environ["SQ_OUT"]) / "one").write_text(str(tmp_path.resolve()))
    (Path(os.environ["SQ_OUT"]) / "root").write_text(str(request.config.rootpath))


def test_two(tmp_path):
    (Path(os.environ["SQ_OUT"]) / "two").write_text(str(tmp_path.resolve()))
"""


def test_a_child_pytests_folders_are_the_tests_own(tmp_path: Path) -> None:
    """Both workers' tmp_path lie under TEST_TMPDIR."""
    inner = tmp_path / "inner"
    inner.mkdir()
    (inner / "test_inner.py").write_text(INNER)
    # The child's root is its own folder: else it climbs to the first config
    # above, on Windows the execroot (no sandbox), whose spawn files come and
    # go while the child's collection lists the folder.
    (inner / "pytest.ini").write_text("[pytest]\n")
    out = tmp_path / "out"
    out.mkdir()
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-n", "2", "-p", "no:cacheprovider", "-q"],
        cwd=inner,
        env={**os.environ, "SQ_OUT": str(out)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    scratch = Path(os.environ["TEST_TMPDIR"]).resolve()
    for name in ("one", "two"):
        folder = Path((out / name).read_text())
        assert folder.is_relative_to(scratch), folder
    root = Path((out / "root").read_text()).resolve()
    assert root == inner.resolve(), root
