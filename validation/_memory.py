"""What a type remembers of its passes: whether ``fast`` would run it, and why.

``dry=yes`` shows it, and ``sweep`` compares it with what a full run found: a
piece ``fast`` would have skipped that fails is a hole in the skipping. A type
answers by unit: the C++ labels of ``engine`` and ``sanitize``, the test sets of
``python``, or itself. Nothing is run and no record is written; a preset that
was never built is not built for the answer.
"""

import contextlib
import datetime
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from validation import _bench, _checks, _ctest, _groups, _pytest_sets, _stores

NOT_BUILT = "its build is not there"
"""Why a preset's tests would run where the preset was never built."""

SANITIZERS = ("dev", "tsan", "lsan", "tysan")
"""The sanitizer presets: address and undefined behaviour, then each its own."""

PYTHONS = ("3.12", "3.13", "3.14")
"""The Python versions, the recipe's ``matrix``; the first is the floor."""

NOT_KEPT = "its passes are not remembered"
"""Why a Python past the floor always runs."""

Units = dict[str, list[str]]
"""Each unit with why it would run; no reason is unchanged since a passed run."""


def sanitizers() -> tuple[str, ...]:
    """Return the sanitizer presets this system has (TypeSanitizer: macOS, #87)."""
    return SANITIZERS if sys.platform == "darwin" else SANITIZERS[:-1]


def _preset(preset: str, root: Path) -> Units:
    """Return the labels of `preset`, named with it."""
    if not (root / "engine" / "build" / preset / "CMakeCache.txt").exists():
        return {preset: [NOT_BUILT]}
    return {f"{preset} {k}": v for k, v in _ctest.due(preset, root).items()}


def due(task: str, name: str, root: Path) -> Units | None:
    """Return each unit of a type with why ``fast`` would run it.

    Parameters
    ----------
    task, name : str
        The type.
    root : Path
        The repository's working tree.

    Returns
    -------
    dict of str to list of str, or None
        No reason when a unit is unchanged since a passed run; None when the
        type remembers nothing, so it always runs.
    """
    if (task, name) == ("test", "engine"):
        return _preset(os.environ.get("SQ_PRESET", "dev"), root)
    if (task, name) == ("test", "sanitize"):
        found = [_preset(p, root) for p in sanitizers()]
        return {unit: why for units in found for unit, why in units.items()}
    if (task, name) == ("test", "python"):
        chosen = os.environ.get("SQ_PYTHON", PYTHONS[0])
        versions = PYTHONS if chosen == "all" else chosen.replace(",", " ").split()
        units: Units = {}
        if PYTHONS[0] in versions:
            with contextlib.redirect_stdout(sys.stderr):
                units = _pytest_sets.due(root)
        later = [v for v in versions if v != PYTHONS[0]]
        return units | {f"python {v}": [NOT_KEPT] for v in later}
    if task == "bench":
        try:
            found_due = [d.kind for d in _bench.due(root) if d.name == name]
        except _groups.Unreadable as error:
            return {name: [str(error)]}
        return {name: [f"its {kind} is out of date" for kind in found_due]}
    if (task, name) == ("clean", "stale"):
        tag = sys.implementation.cache_tag or ""
        folders = _stores.stale(root, datetime.date.today(), tag)
        units = {f.relative_to(root).as_posix(): ["not used"] for f in folders}
        return units | {str(c): ["an older copy"] for c in _stores.oldest(1)}
    if name in _checks.TASKS and task in ("check", "test", "build"):
        with contextlib.redirect_stdout(sys.stderr):
            return {name: _checks.why(_checks.TASKS[name], root)}
    return None


def missed(before: Units, after: Units, name: str) -> list[str]:
    """Return the units that failed though ``fast`` would have skipped them.

    Called when the type `name` failed. A unit of many that failed is due
    again after, since its record is dropped; when no unit is named so, but
    every one was unchanged, the failure is the type's own.

    Parameters
    ----------
    before, after : dict of str to list of str
        ``due`` before the full run and after it.
    name : str
        The type.

    Returns
    -------
    list of str
        The units, or the type itself; none when ``fast`` would have run it.
    """
    still: Sequence[str] = [unit for unit, why in before.items() if not why]
    named = [unit for unit in still if after.get(unit)]
    if named:
        return named
    return [name] if before and len(still) == len(before) else []
