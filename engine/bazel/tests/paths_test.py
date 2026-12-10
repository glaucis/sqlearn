"""Hold //:checked_paths to the files of //:checked_files.

    paths_test.py <checked_paths.txt> <every file of //:checked_files ...>

The list is the sorted workspace-relative paths of the files, one a line. That
it is written at analysis, so no file's content is an input of its action, is
held by `sq_path_list_has_no_input_test` (engine/bazel/paths_test.bzl).
"""

import sys
from pathlib import Path


def test_the_path_list_names_every_checked_file() -> None:
    """The list equals the rootpaths of //:checked_files, sorted."""
    listed = Path(sys.argv[1]).read_text().splitlines()
    # A root file's rootpath is written "./name".
    declared = sorted(a.removeprefix("./") for a in sys.argv[2:])
    assert listed == declared, (
        f"{len(listed)} listed, {len(declared)} declared; differ: "
        f"{sorted(set(listed) ^ set(declared))[:5]}"
    )


if __name__ == "__main__":
    test_the_path_list_names_every_checked_file()
