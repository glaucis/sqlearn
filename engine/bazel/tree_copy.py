"""Copy a test tree's files, each to its place, in one process.

sq_tree and sq_folder (engine/bazel/tree.bzl) hand it the folder to make and
a list of lines, each a source and its place parted by a tab: a source file is copied to
``<folder>/<place>``, a source folder with all it holds, links followed, so
the copy holds real files alone. One process copies the whole list: a shell
loop's ``dirname``, ``mkdir`` and ``cp`` a file cost about 9 minutes for one
tree of 1,746 files on Windows arm64, where each starts slowly.

    tree_copy.py <folder> <list>
"""

import shutil
import sys
from pathlib import Path


def copy_list(tree: Path, copies: Path) -> None:
    """Copy each source of the list `copies` to its place under `tree`.

    Parameters
    ----------
    tree : Path
        The folder to make; made even when the list is empty.
    copies : Path
        One line a file or folder, its source and its place parted by a
        tab, a place being a path under `tree`.

    Raises
    ------
    FileNotFoundError
        A source is missing; its path is in the message.
    """
    tree.mkdir(parents=True, exist_ok=True)
    for line in copies.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        source, place = line.split("\t", 1)
        origin, destination = Path(source), tree / place
        destination.parent.mkdir(parents=True, exist_ok=True)
        if origin.is_dir():
            shutil.copytree(origin, destination, symlinks=False, dirs_exist_ok=True)
        elif origin.exists():
            shutil.copy(origin, destination)
        else:
            raise FileNotFoundError(
                f"{source} is listed for {place} and does not exist"
            )


if __name__ == "__main__":
    copy_list(Path(sys.argv[1]), Path(sys.argv[2]))
