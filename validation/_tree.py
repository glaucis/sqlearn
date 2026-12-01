"""The tree that passed every check, remembered with the place it passed in.

Only a committed tree counts, the checks' own outputs aside, so a fast-forward
or a merge to a tree that passed runs nothing again in the same place (Python,
platform, machine, tools), and everything in a new one. The file, ``sqlearn-passed``
in git's common directory, is shared by every worktree.
"""

import subprocess
from pathlib import Path

from validation import _checks, _tools

KEPT = 50
"""How many passed trees are kept, the newest."""


def _git(root: Path, *args: str) -> str:
    """Return what git prints in `root`."""
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


def checkable(root: Path) -> str | None:
    """Return HEAD's tree when only the checks' outputs differ from it.

    Parameters
    ----------
    root : Path
        The repository's working tree.

    Returns
    -------
    str or None
        The tree; None when anything else differs, Markdown included.
    """
    specs = ("--", ".", *_checks.OUTPUTS)
    edited = _git(root, "status", "--porcelain", "--untracked-files=all", *specs)
    return None if edited else _git(root, "rev-parse", "HEAD^{tree}")


def _file(root: Path) -> Path:
    """Return the file the passed trees are in."""
    common = _git(root, "rev-parse", "--git-common-dir")
    return (root / common) / "sqlearn-passed"


def _lines(root: Path) -> list[str]:
    """Return each passed tree with its place, oldest first."""
    path = _file(root)
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def passed(tree: str | None, root: Path) -> bool:
    """Return whether `tree` passed in today's place.

    Parameters
    ----------
    tree : str or None
        The tree (``checkable``).
    root : Path
        The repository's working tree.

    Returns
    -------
    bool
        False for None, which names no tree.
    """
    return tree is not None and f"{tree} {_checks.place()}" in _lines(root)


def _write(tree: str, place: str, root: Path) -> None:
    """Add `tree` and `place` as the newest, the ``KEPT`` newest kept."""
    line = f"{tree} {place}"
    lines = [x for x in _lines(root) if x != line] + [line]
    path = _file(root)
    new = path.with_name(f"{path.name}.new")
    new.write_text("\n".join(lines[-KEPT:]) + "\n", encoding="utf-8")
    new.replace(path)


def remember(tree: str | None, place: str, root: Path) -> str:
    """Remember `tree` in `place`, when both are still today's.

    Parameters
    ----------
    tree : str or None
        The tree, taken before the checks ran.
    place : str
        The place, taken before the checks ran.
    root : Path
        The repository's working tree.

    Returns
    -------
    str
        What to say: that it is remembered, or why not.
    """
    if tree is None or tree != checkable(root):
        return (
            "Not remembered: a file other than an output of the checks differed "
            "from the last commit, or the commit changed, while the checks ran. "
            "Commit, then run this again."
        )
    if place != _checks.place():
        return (
            "Not remembered: the place the checks run in (Python, platform, "
            "machine, tools) changed while they ran. Run them again."
        )
    if not _tools.trusted():
        return (
            "Not remembered: the tools are not the locked ones, or no longer. "
            "Run just doctor, then this again."
        )
    _write(tree, place, root)
    return f"Checked tree {tree}: remembered."


def forget(tree: str | None, root: Path) -> None:
    """Take `tree` out of the passed ones, in every place: it failed.

    Parameters
    ----------
    tree : str or None
        The tree; None names none.
    root : Path
        The repository's working tree.
    """
    lines = _lines(root)
    kept = [line for line in lines if line.split(" ", 1)[0] != tree]
    if kept != lines:
        path = _file(root)
        new = path.with_name(f"{path.name}.new")
        new.write_text("".join(f"{line}\n" for line in kept), encoding="utf-8")
        new.replace(path)
