"""The record of passes: which content passed the loop, on which platforms.

A pass is keyed by a git tree: the content that was checked, whatever commit
holds it. ``just loop`` records each platform that passed a tree; the
pre-commit hook asks of the index's tree (``index_tree``) and the pre-push hook
of each pushed tip's (``commit_tree``). The records are one file a tree,
``<tree>.json``, in ``sqlearn-checks/passes/`` of git's common directory, so
every worktree of the checkout shares them; each is written whole, under a
lock, and moved into place, so a reader never sees half of one and two writers
lose neither's platform.

The hooks run this module as a script with the checkout's ``.venv`` Python in
isolated mode (``main``), so it imports the standard library only.
"""

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping
from pathlib import Path

PLATFORMS = ("macos", "linux-arm64", "windows-arm64")
"""The platforms a tree can pass on: the Mac, the Linux machine and the
Windows machine of the build loop."""

RECORDS = "sqlearn-checks"
"""The records' folder in git's common directory (``validation/_stores.py``
keeps ``PASSES`` of it)."""

PASSES = "passes"
"""The record of passes' folder in ``RECORDS``."""

LOCK = ".lock"
"""The file whose lock the writers take, in the passes' folder."""

KEEP = 500
"""How many records the trim keeps, the newest."""

DAYS = 90
"""A record older than this many days is trimmed."""

_TREE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
"""A tree's full name: SHA-1's 40 hexadecimal digits, or SHA-256's 64."""


class PassesError(Exception):
    """git failed, or a record cannot be written; ends with a ``Fix:`` line."""


def _git(
    root: Path, args: list[str], *, fix: str, env: Mapping[str, str] | None = None
) -> str:
    """Run git in `root` and return its output, stripped; any failure is a
    `PassesError` ending with `fix`."""
    try:
        done = subprocess.run(
            ["git", *args],
            cwd=root,
            env={**os.environ, **env} if env else None,
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as error:
        raise PassesError(f"git {args[0]} could not run: {error}\n{fix}") from None
    if done.returncode != 0:
        raise PassesError(
            f"git {args[0]} failed ({done.returncode}): {done.stderr.strip()}\n{fix}"
        )
    return done.stdout.strip()


def _fix(root: Path) -> str:
    return f"Fix: check that {root} is a git checkout"


def working_tree(root: Path) -> str:
    """Return the tree of the working files at `root`, as they are: staged,
    unstaged and untracked files, ignored ones left out, each submodule at
    its own HEAD.

    The tree is built through a copy of the index, never the real one, so
    the index, the stash, the refs and the working files are left as they
    were; only its objects are written into the object store.

    Raises
    ------
    PassesError
        When `root` is no git checkout or git fails, with a ``Fix:`` line.
    """
    fix = _fix(root)
    index = root / _git(root, ["rev-parse", "--git-path", "index"], fix=fix)
    with tempfile.TemporaryDirectory(prefix="sqlearn-snapshot-") as scratch:
        temporary = Path(scratch) / "index"
        if index.is_file():
            # copy2 keeps the index's time: git compares a file's times to
            # the second, and reads again an entry no older than the index,
            # so a same-size edit in the second of the index's write is seen
            # as it is by git status. A new time would hide it.
            shutil.copy2(index, temporary)
        env = {"GIT_INDEX_FILE": str(temporary)}
        _git(root, ["add", "--all"], fix=fix, env=env)
        return _git(root, ["write-tree"], fix=fix, env=env)


def index_tree(root: Path) -> str:
    """Return the tree of the index at `root`: what a commit now would hold.

    It is the index ``GIT_INDEX_FILE`` names when set (a hook's partial
    commit), else the checkout's own.

    Raises
    ------
    PassesError
        When git fails (no checkout, or an unmerged path), with a ``Fix:``
        line.
    """
    return _git(
        root,
        ["write-tree"],
        fix=f"Fix: check that {root} is a git checkout with no unmerged path",
    )


def commit_tree(root: Path, commit: str) -> str:
    """Return the tree of `commit` (any name git takes for a commit).

    Raises
    ------
    PassesError
        When `commit` names no commit, with a ``Fix:`` line.
    """
    return _git(
        root,
        ["rev-parse", "--verify", "--end-of-options", f"{commit}^{{tree}}"],
        fix=f"Fix: check that {commit} is a commit of the checkout {root}",
    )


def dirty_submodules(root: Path) -> list[str]:
    """Return each submodule of `root` whose working files differ from its
    HEAD (an edit, or an untracked file), sorted.

    A tree records a submodule's HEAD alone, so a pass of such content would
    name what was not tested. A submodule only moved to another commit is
    not dirty: the tree records that commit. ``.gitmodules``' ``ignore``
    hides nothing.

    Raises
    ------
    PassesError
        When `root` is no git checkout or git fails, with a ``Fix:`` line.
    """
    out = _git(
        root,
        ["status", "--porcelain=v2", "-z", "--ignore-submodules=none"],
        fix=_fix(root),
    )
    dirty = []
    for entry in out.split("\0"):
        # "1 XY <sub> <mH> <mI> <mW> <hH> <hI> <path>": a submodule's <sub> is
        # "S<c><m><u>", m its tracked changes and u its untracked files.
        fields = entry.split(" ", 8)
        if fields[0] != "1" or len(fields) < 9 or not fields[2].startswith("S"):
            continue
        if "M" in fields[2][2] or "U" in fields[2][3]:
            dirty.append(fields[8])
    return sorted(dirty)


def _folder(root: Path) -> Path:
    """Return the passes' folder of `root`, which may not exist yet."""
    common = _git(root, ["rev-parse", "--git-common-dir"], fix=_fix(root))
    return (root / common).resolve() / RECORDS / PASSES


def _read(path: Path) -> frozenset[str]:
    """Return the platforms the record at `path` holds; none when it is
    absent or not a record: that costs a rerun, never a crash."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    platforms = data.get("platforms") if isinstance(data, dict) else None
    if not isinstance(platforms, list):
        return frozenset()
    return frozenset(p for p in platforms if p in PLATFORMS)


@contextlib.contextmanager
def _locked(folder: Path) -> Iterator[None]:
    """Hold the passes' lock while the block runs: one writer at a time,
    across worktrees and processes."""
    with (folder / LOCK).open("a+b") as handle:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    continue
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def record(root: Path, tree: str, platform: str) -> None:
    """Record that `tree` passed on `platform`, beside the platforms it
    passed on already.

    Parameters
    ----------
    root : Path
        The checkout (any worktree of it: the record is shared).
    tree : str
        The tree's full name, as ``working_tree`` gives it.
    platform : str
        One of ``PLATFORMS``.

    Raises
    ------
    PassesError
        When `platform` or `tree` is not one, or the record cannot be
        written, with a ``Fix:`` line.
    """
    if platform not in PLATFORMS:
        raise PassesError(
            f"no platform {platform!r}\nFix: record one of {', '.join(PLATFORMS)}"
        )
    if not _TREE.fullmatch(tree):
        raise PassesError(
            f"{tree!r} is no tree's full name\n"
            "Fix: record the tree working_tree or index_tree gives"
        )
    folder = _folder(root)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with _locked(folder):
            path = folder / f"{tree}.json"
            platforms = sorted(_read(path) | {platform})
            handle, temporary = tempfile.mkstemp(dir=folder, suffix=".tmp")
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as out:
                    json.dump(
                        {"platforms": platforms, "time": time.time(), "tree": tree},
                        out,
                        indent=1,
                        sort_keys=True,
                    )
                os.replace(temporary, path)
            except BaseException:
                Path(temporary).unlink(missing_ok=True)
                raise
    except OSError as error:
        raise PassesError(
            f"the pass of {tree} on {platform} was not recorded: {error}\n"
            f"Fix: make {folder} writable by you"
        ) from None


def passed(root: Path, tree: str) -> frozenset[str]:
    """Return the platforms `tree` passed on; none when it has no record,
    or `tree` is no tree's full name.

    Raises
    ------
    PassesError
        When `root` is no git checkout, with a ``Fix:`` line.
    """
    if not _TREE.fullmatch(tree):
        return frozenset()
    return _read(_folder(root) / f"{tree}.json")


def _records(folder: Path) -> list[Path]:
    """Return the records in `folder`, never the lock nor a file being
    written.

    Raises
    ------
    PassesError
        When `folder` cannot be listed, with a ``Fix:`` line.
    """
    if not folder.is_dir():
        return []
    try:
        return [
            p
            for p in folder.iterdir()
            if p.suffix == ".json" and _TREE.fullmatch(p.stem) and not p.is_symlink()
        ]
    except OSError as error:
        raise PassesError(
            f"the records of passes cannot be listed: {error}\n"
            f"Fix: make {folder} readable by you"
        ) from None


def trim(root: Path, keep: int = KEEP, days: int = DAYS) -> list[Path]:
    """Remove the records past the `keep` newest, and those older than
    `days`, by the time each was last written.

    The trim holds the writers' lock (``record``'s), and reads a record's
    time again just before removing it, so a record written again while
    the trim waited or ran is judged by its new time and kept.

    Returns
    -------
    list of Path
        The records removed; one that cannot be is left for the next trim.

    Raises
    ------
    PassesError
        When `root` is no git checkout, or the records cannot be listed or
        locked, with a ``Fix:`` line.
    """
    folder = _folder(root)
    if not folder.is_dir():
        return []
    try:
        with _locked(folder):
            return _trim_locked(folder, keep, days)
    except OSError as error:
        raise PassesError(
            f"the records of passes were not trimmed: {error}\n"
            f"Fix: make {folder} writable by you"
        ) from None


def _trim_locked(folder: Path, keep: int, days: int) -> list[Path]:
    """Do ``trim``'s work in `folder`, its lock held."""
    dated = []
    for path in _records(folder):
        with contextlib.suppress(OSError):
            dated.append((path.stat().st_mtime, path))
    dated.sort(reverse=True)
    oldest = time.time() - days * 24 * 3600
    removed = []
    for rank, (written, path) in enumerate(dated):
        if rank < keep and written >= oldest:
            continue
        try:
            if path.stat().st_mtime != written:
                continue
            path.unlink()
        except OSError:
            continue
        removed.append(path)
    return removed


def newest_passed_ancestor(root: Path, platform: str) -> str | None:
    """Return the newest of HEAD's first-parent commits, HEAD included,
    whose tree passed on `platform`; None when none did, or there is no HEAD.

    Raises
    ------
    PassesError
        When `root` is no git checkout, with a ``Fix:`` line.
    """
    folder = _folder(root)
    trees = {p.stem for p in _records(folder) if platform in _read(p)}
    if not trees:
        return None
    try:
        out = _git(
            root, ["log", "--first-parent", "--format=%H %T", "HEAD"], fix=_fix(root)
        )
    except PassesError:
        return None
    for line in out.splitlines():
        commit, _, tree = line.partition(" ")
        if tree in trees:
            return commit
    return None


def _check_index(root: Path) -> int:
    """Print the index's tree; return 0 when macOS passed it, else 1."""
    tree = index_tree(root)
    sys.stdout.write(f"{tree}\n")
    return 0 if "macos" in passed(root, tree) else 1


_ZERO = re.compile(r"0{40}(?:0{24})?")
"""The object name git gives a deleted ref on the pre-push hook's stdin."""


def _pushed_commit(root: Path, sha: str) -> str | None:
    """Return the commit the pushed object `sha` is or points at; None when
    it holds none (a tag of a tree or a blob): no content of a commit is
    pushed, so it needs no pass.

    Raises
    ------
    PassesError
        When the checkout has no object `sha`, with a ``Fix:`` line.
    """
    fix = f"Fix: check that {sha} is an object of the checkout {root}"
    kind = _git(root, ["cat-file", "-t", sha], fix=fix)
    if kind == "commit":
        return sha
    if kind != "tag":
        return None
    try:
        return _git(
            root,
            ["rev-parse", "--verify", "--end-of-options", f"{sha}^{{commit}}"],
            fix=fix,
        )
    except PassesError:
        return None


def _check_push(root: Path) -> int:
    """Read the pre-push hook's stdin; return 0 when each pushed tip's tree
    passed on every platform, else 1, naming each refused ref on stderr.

    Each line is ``<local ref> <local sha> <remote ref> <remote sha>``. The
    tip alone is asked of, not the commits under it (the pre-commit hook
    covered those); a deleted ref needs nothing.
    """
    refused = []
    for line in sys.stdin.read().splitlines():
        fields = line.split()
        if len(fields) != 4:
            raise PassesError(
                f"{line!r} is not git's '<local ref> <local sha> <remote ref> "
                "<remote sha>'\nFix: run check-push from the pre-push hook alone"
            )
        local, sha, remote, _ = fields
        if _ZERO.fullmatch(sha):
            continue
        commit = _pushed_commit(root, sha)
        if commit is None:
            continue
        tree = commit_tree(root, commit)
        missing = [p for p in PLATFORMS if p not in passed(root, tree)]
        if missing:
            refused.append((local, remote, commit, tree, missing))
    for local, remote, commit, tree, missing in refused:
        sys.stderr.write(
            f"{local} -> {remote}: commit {commit} (tree {tree})\n"
            f"  not passed on: {', '.join(missing)}\n"
            "Fix: just loop with that commit checked out, with a clean working"
            " tree (`git status` shows nothing); if it is not HEAD:"
            f" git switch --detach {commit}, then just loop, then git switch -\n"
        )
    return 1 if refused else 0


COMMANDS = {"check-index": _check_index, "check-push": _check_push}
"""The hooks' commands, each run in the checkout the working folder is in:
``check-index`` (the pre-commit hook) exits 0 when macOS passed the staged
tree, 1 when not, printing the tree either way; ``check-push`` (the pre-push
hook) reads git's lines on stdin and exits 0 when every pushed tip passed on
all of ``PLATFORMS``, 1 when not, naming each refused ref and its fix."""


def main(argv: list[str]) -> int:
    """Run the command `argv` names; 2, with a ``Fix:`` line, on an error.

    The hooks run this file as a script, ``.venv``'s Python in isolated mode
    (``python -I validation/_passes.py check-index``): ``-I`` puts neither
    the working folder nor the script's on the import path, so the module
    imports the standard library alone and nothing of the user's
    environment.
    """
    if len(argv) != 1 or argv[0] not in COMMANDS:
        sys.stderr.write(
            f"_passes: no command {' '.join(argv)!r}\n"
            f"Fix: run one of {', '.join(COMMANDS)}\n"
        )
        return 2
    try:
        return COMMANDS[argv[0]](Path.cwd())
    except PassesError as error:
        sys.stderr.write(f"_passes: {error}\n")
        return 2
    except Exception as error:  # noqa: BLE001 - no traceback reaches the user
        sys.stderr.write(
            f"_passes: {argv[0]} failed unexpectedly: "
            f"{type(error).__name__}: {error}\n"
            "Fix: run the hook again; if it fails the same way, report this "
            "line\n"
        )
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
