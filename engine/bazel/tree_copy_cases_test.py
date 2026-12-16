"""Hold the test trees' copier (engine/bazel/tree_copy.py) to made-up lists.

The copy sq_tree and sq_folder make is checked whole by
//engine/bazel/tests/pytest:tree_test; this checks the copier alone, cheaply:
each line of the list a file or a folder copied at its place, a real file
never a link, a folder's links followed, an empty list an empty folder, and
a missing source refused naming it. It copies the whole list in one process:
one `cp` a file made one test's tree on Windows arm64 take about 9 minutes
(1,746 files, push run 49801158307).

    tree_copy_cases_test.py
"""

import os
import sys
import tempfile
from pathlib import Path

from engine.bazel.tree_copy import copy_list


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _list(root: Path, rows: list[tuple[str, str]]) -> Path:
    return _write(root / "list.copies", "".join(f"{s}\t{p}\n" for s, p in rows))


def check_a_file_lands_at_its_place(root: Path) -> None:
    """Check a file is copied to its place as a real file."""
    source = _write(root / "out" / "a.py", "a")
    copies = _list(root, [(str(source), "engine/bazel/a.py")])
    copy_list(root / "tree", copies)
    placed = root / "tree" / "engine" / "bazel" / "a.py"
    assert placed.read_text(encoding="utf-8") == "a"
    assert not placed.is_symlink()


def check_a_linked_file_lands_as_a_real_file(root: Path) -> None:
    """Check a linked file lands as a real file: the sandbox links every input."""
    target = _write(root / "real.py", "r")
    try:
        os.symlink(target, root / "link.py")
    except OSError:  # Windows without the right to make links
        return
    copy_list(root / "tree", _list(root, [(str(root / "link.py"), "a/link.py")]))
    placed = root / "tree" / "a" / "link.py"
    assert placed.read_text(encoding="utf-8") == "r"
    assert not placed.is_symlink()


def check_a_folder_is_copied_with_its_links_followed(root: Path) -> None:
    """Check a folder is copied whole, its links' files as real files."""
    folder = root / "kit"
    _write(folder / "x" / "one.txt", "1")
    target = _write(root / "elsewhere.txt", "2")
    try:
        os.symlink(target, folder / "two.txt")
    except OSError:  # Windows without the right to make links
        _write(folder / "two.txt", "2")
    copies = _list(root, [(str(folder), "ext/kit")])
    copy_list(root / "tree", copies)
    kit = root / "tree" / "ext" / "kit"
    assert (kit / "x" / "one.txt").read_text(encoding="utf-8") == "1"
    assert (kit / "two.txt").read_text(encoding="utf-8") == "2"
    assert not (kit / "two.txt").is_symlink()


def check_an_empty_list_makes_an_empty_folder(root: Path) -> None:
    """Check an empty list still makes the folder."""
    copy_list(root / "tree", _list(root, []))
    assert (root / "tree").is_dir()
    assert not any((root / "tree").iterdir())


def check_a_missing_source_is_refused_by_name(root: Path) -> None:
    """Check a missing source stops the copy, naming it."""
    copies = _list(root, [(str(root / "gone.py"), "gone.py")])
    message = ""
    try:
        copy_list(root / "tree", copies)
    except FileNotFoundError as error:
        message = str(error)
    assert "gone.py" in message, "a missing source was copied"


def main() -> int:
    """Run every check in a folder of its own."""
    checks = [
        check_a_file_lands_at_its_place,
        check_a_linked_file_lands_as_a_real_file,
        check_a_folder_is_copied_with_its_links_followed,
        check_an_empty_list_makes_an_empty_folder,
        check_a_missing_source_is_refused_by_name,
    ]
    for check in checks:
        with tempfile.TemporaryDirectory() as folder:
            check(Path(folder))
    print(f"{len(checks)} checks passed")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
