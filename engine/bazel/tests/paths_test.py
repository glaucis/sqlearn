"""Hold sq_paths to the files it lists, on a small set.

    paths_test.py <list.txt> <every file listed ...>

The list is the sorted workspace-relative paths of the files, one a line. That
it is written at analysis, so no file's content is an input of its action, is
held by `sq_paths_has_no_input_test` (engine/bazel/paths_test.bzl).
"""

import sys
from pathlib import Path


def test_the_path_list_names_every_checked_file() -> None:
    """The list equals the rootpaths of the files, sorted."""
    listed = Path(sys.argv[1]).read_text().splitlines()
    # A root file's rootpath is written "./name".
    declared = sorted(a.removeprefix("./") for a in sys.argv[2:])
    assert listed == declared, (
        f"{len(listed)} listed, {len(declared)} declared; differ: "
        f"{sorted(set(listed) ^ set(declared))[:5]}"
    )


if __name__ == "__main__":
    test_the_path_list_names_every_checked_file()
