"""When a whole sweep last passed (``just verify local sweep``).

A sweep runs everything and compares it with what ``fast`` would have skipped
(``validation._command``, ``validation._memory``). A pass of the whole, never
of a part, is remembered in ``sweep.json`` in ``_checks.record_dir``, with the
tree swept and the date; ``stale`` warns when that is older than
``CADENCE_DAYS`` or missing, under every command's closing table.
"""

import datetime
import json
import os
import subprocess
import tempfile
from pathlib import Path

from validation import _checks

CADENCE_DAYS: int = 7
"""How many days a sweep counts as recent. Set by Tomas on 2026-11-28."""

SWEEP = "sweep.json"
"""The file in the records' directory holding the last passed sweep."""

FIX = (
    "Fix: run just dry=yes verify local, find the input the check reads but "
    "does not declare, and add it"
)
"""The fix of a missed rerun."""


def save(root: Path, tree: str | None) -> None:
    """Remember that a whole sweep passed today, never half a file.

    Parameters
    ----------
    root : Path
        The repository's working tree.
    tree : str or None
        The tree swept; None, for one that is no commit's, is remembered as
        HEAD's.
    """
    if tree is None:
        tree = subprocess.run(
            ["git", "rev-parse", "HEAD^{tree}"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    saved = {"tree": tree, "date": datetime.date.today().isoformat()}
    directory = _checks.record_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(json.dumps(saved) + "\n")
        os.replace(temporary, directory / SWEEP)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _last(root: Path) -> datetime.date | None:
    """Return the date of the last passed sweep, None when none is readable."""
    path = _checks.record_dir(root) / SWEEP
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        return datetime.date.fromisoformat(saved["date"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def stale(root: Path, today: datetime.date) -> str | None:
    """Return the warning when the last sweep is old or missing, else None.

    Parameters
    ----------
    root : Path
        The repository's working tree.
    today : datetime.date
        The day to measure the sweep's age from.

    Returns
    -------
    str or None
        The warning, ending with its ``Fix:`` line, when no sweep passed
        here or the last is older than ``CADENCE_DAYS``; None otherwise.
    """
    last = _last(root)
    if last is None:
        return "No sweep has passed here.\nFix: run just verify local sweep"
    age = (today - last).days
    if age <= CADENCE_DAYS:
        return None
    return (
        f"The last sweep passed {age} days ago ({last.isoformat()}), more than "
        f"{CADENCE_DAYS}.\nFix: run just verify local sweep"
    )
