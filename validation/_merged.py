"""The clean after a merge into ``main``: ``just clean merged``.

Once ``main``'s working tree has passed ``just loop`` on the three machines,
each machine's Bazel output base holds ``main``'s whole build, and Bazel's
disk cache (content-addressed, never split by branch) holds only what an
older build left. This empties the Mac's, then the Linux machine's (its
volume trimmed after), then the Windows machine's (its disks compacted
after), and prints each store's size before and after. It removes no
download, no locked tool and no branch (ADR 0105).
"""

import subprocess
import sys
from pathlib import Path

from validation import _linux_vm, _passes, _stores, _windows_vm

REFUSED = 2
"""The code of a clean refused before it starts."""

PLATFORMS = ("macos", "linux-arm64", "windows-arm64")
"""Where ``main``'s tree must have passed ``just loop``, in the loop's order."""

PVM = Path.home() / "Parallels" / f"{_windows_vm.VM_NAME}.pvm"
"""The Windows machine's bundle, whose disk images are measured."""

VOLUMES = (
    Path.home() / "Library" / "Application Support" / "com.apple.container" / "volumes"
)
"""Where Apple's ``container`` keeps each volume's image."""


def _say(text: str) -> None:
    """Write `text` to standard error, at once."""
    sys.stderr.write(f"{text}\n")
    sys.stderr.flush()


def _branch(root: Path) -> str | None:
    """Return the branch checked out at `root`, None when HEAD is detached."""
    done = subprocess.run(
        ["git", "symbolic-ref", "--quiet", "--short", "HEAD"],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip() if done.returncode == 0 else None


def refusal(root: Path) -> str | None:
    """Return why the clean may not run at the checkout `root`, with a
    ``Fix:`` line; None when it may: ``main`` checked out, its working files
    exactly its last commit's, and that tree passed ``just loop`` on every
    one of ``PLATFORMS``."""
    branch = _branch(root)
    if branch != "main":
        where = f"on {branch}" if branch else "on no branch (a detached HEAD)"
        return (
            f"The checkout {root} is {where}: the clean keeps the build of "
            "main alone.\nFix: git switch main, then just loop, then this again"
        )
    try:
        tree = _passes.working_tree(root)
        if tree != _passes.commit_tree(root, "HEAD"):
            return (
                "The working files differ from main's last commit: the build "
                "kept would not be main's.\nFix: commit them or set them aside, "
                "then just loop, then this again"
            )
        passed = _passes.passed(root, tree)
    except _passes.PassesError as error:
        return str(error)
    missing = [p for p in PLATFORMS if p not in passed]
    if missing:
        return (
            f"main's tree has not passed just loop on {', '.join(missing)}: "
            "the machines' builds may not be main's.\nFix: just loop, then "
            "this again"
        )
    return None


def _allocated(path: Path) -> int | None:
    """Return the bytes `path` takes on disk (its blocks, a sparse file's
    holes left out), summed under a folder; None when it is not there."""
    if not path.exists():
        return None
    files = [path] if path.is_file() else [p for p in path.rglob("*") if p.is_file()]
    return sum(f.lstat().st_blocks * 512 for f in files)


def measure(root: Path) -> dict[str, int | None]:
    """Return the size on the Mac of each store the clean shrinks: the
    Mac's cache root, the Linux cache volume's image, each Windows disk;
    None for one not there."""
    cache = _stores.cache_root_of(root)
    return {
        "The Mac's cache root": _stores.size(cache) if cache.exists() else None,
        "The Linux cache volume": _allocated(
            VOLUMES / _linux_vm.CACHE_VOLUME / "volume.img"
        ),
        "Windows C: (harddisk.hdd)": _allocated(PVM / "harddisk.hdd"),
        "Windows D: (harddisk1.hdd)": _allocated(PVM / "harddisk1.hdd"),
    }


def _gb(nbytes: int | None) -> str:
    """Return `nbytes` in GB (10**9 bytes), one decimal; a dash for None."""
    return "-" if nbytes is None else f"{nbytes / 1e9:.1f}"


def table(before: dict[str, int | None], after: dict[str, int | None]) -> str:
    """Return the table of each store's size before, after and freed."""
    rows = [("Store", "Before GB", "After GB", "Freed GB")]
    total = 0
    for name, was in before.items():
        now = after.get(name)
        freed = None if was is None or now is None else was - now
        total += freed or 0
        rows.append((name, _gb(was), _gb(now), _gb(freed)))
    rows.append(("In all", "", "", _gb(total)))
    width = max(len(r[0]) for r in rows)
    return "\n".join(f"{r[0]:<{width}}  {r[1]:>9}  {r[2]:>8}  {r[3]:>8}" for r in rows)


def clean_merged(root: Path, *, dry: bool = False) -> int:
    """Run ``just clean merged`` at the checkout `root`.

    Refused, with nothing run, unless ``refusal`` finds none. Then, in the
    loop's order: the Mac's disk cache emptied (``_stores.empty_disk_cache``;
    its refusal stops the clean before any machine starts), the Linux
    machine's (``_linux_vm.empty_inside``), the Windows machine's
    (``_windows_vm.empty_and_compact``); a machine that fails does not stop
    the next. Last, the table of sizes.

    Parameters
    ----------
    root : Path
        The main checkout.
    dry : bool
        Say what would run, and run, start and remove nothing.

    Returns
    -------
    int
        0; ``REFUSED`` when refused, the Mac's part included; a signal's
        code (130 for Ctrl-C) when one stopped a machine's part, the next not
        started; 1 when a machine's part failed, each named.
    """
    if why := refusal(root):
        _say(why)
        return REFUSED
    try:
        cache = _stores.cache_root_of(root)
    except ValueError as error:
        _say(str(error))
        return REFUSED
    if dry:
        print(  # noqa: T201
            f"would empty Bazel's disk cache in {cache}, "
            "keeping main's build; then in the Linux machine:",
            flush=True,
        )
        _linux_vm.empty_inside(root, dry=True)
        print("then in the Windows machine:", flush=True)  # noqa: T201
        _windows_vm.empty_and_compact(root, dry=True)
        return 0
    before = measure(root)
    try:
        for path in _stores.empty_disk_cache(cache, root):
            print(f"removed {path}", flush=True)  # noqa: T201
    except ValueError as error:
        _say(str(error))
        return REFUSED
    failed = []
    for name, part in (
        ("the Linux machine", _linux_vm.empty_inside),
        ("the Windows machine", _windows_vm.empty_and_compact),
    ):
        code = part(root)
        if 128 < code < 160:
            # Ctrl-C (130) or another signal (128 and its number) inside the
            # part: the machine is back as the part leaves it, and no other
            # starts.
            _say(f"Stopped in {name}: the clean goes no further.")
            return code
        if code:
            failed.append(name)
    print(table(before, measure(root)), flush=True)  # noqa: T201
    if failed:
        _say(
            f"not cleaned: {' and '.join(failed)}, said above.\nFix: read its "
            "message above, then just clean merged again"
        )
        return 1
    return 0
