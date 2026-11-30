"""Run the pieces of a command and say what happened to each.

``just test local engine sql deep`` hands its words here. A task's types are
the justfile's private recipes ``_<task>-<type>``, in the files' order, so what
can be typed and what exists are the same list; a type's facts are its recipe's
``[metadata]``:

- ``options=preset seconds``: the options it reads;
- ``systems=macos linux``: where it exists, every system when absent;
- ``memory``: it remembers what it passed on, so ``fast`` can skip it.

Each piece is run by ``just`` itself, its output passing through, every one
even when an earlier one failed; the first failure's code is the command's. A
piece that skips itself writes why to the file ``SQ_REPORT`` names. The closing
table is printed and kept, the ten newest, in ``sqlearn-checks/logs/`` of git's
common directory.
"""

import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from validation import _checks, _words

OPTIONS = {
    "dry": "no",
    "preset": "dev",
    "python": "3.12",
    "seconds": "60",
    "profile": "no",
    "out": "_site",
}
"""The options a command takes, with their defaults, each ``SQ_<NAME>``."""

LOGS = 10
"""How many closing tables are kept, the newest."""

REFUSED = 2
"""The exit code of a command that ran nothing because of how it was typed."""

STOPPED = 130
"""The exit code of a piece the user stopped (Control-C)."""


@dataclass(frozen=True)
class Type:
    """One type of a task, as its recipe declares it.

    Attributes
    ----------
    task, name : str
        The two words of it.
    doc : str
        The last line of its comment.
    options : tuple of str
        The options it reads.
    systems : tuple of str
        The systems it exists on.
    memory : bool
        Whether it remembers what it passed on.
    """

    task: str
    name: str
    doc: str
    options: tuple[str, ...]
    systems: tuple[str, ...]
    memory: bool


@dataclass(frozen=True)
class Done:
    """What happened to one piece: its words for the table, its code, its time."""

    name: str
    said: str
    code: int = 0
    seconds: float | None = None


def system() -> str:
    """Return this machine's system, by the grammar's word."""
    return {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")


def _just(root: Path, *args: str) -> list[str]:
    """Return the command running ``just <args>`` on `root`'s justfile."""
    return ["just", "--justfile", str(root / "justfile"), *args]


def dump(root: Path) -> dict[str, Any]:
    """Return `root`'s justfile as data.

    Parameters
    ----------
    root : Path
        The repository's working tree.

    Returns
    -------
    dict
        ``just --dump --dump-format json``, parsed.
    """
    done = subprocess.run(
        _just(root, "--dump", "--dump-format", "json"),
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    found: dict[str, Any] = json.loads(done.stdout)
    return found


def _order(root: Path) -> list[str]:
    """Return the recipes in the files' order: the dump's is by name."""
    files = [root / "justfile", *sorted((root / "just").glob("*.just"))]
    text = "\n".join(path.read_text(encoding="utf-8") for path in files)
    return re.findall(r"^@?([a-zA-Z_][\w-]*)(?: [^\n:]*)?:(?!=)", text, re.MULTILINE)


def types(root: Path, task: str) -> dict[str, Type]:
    """Return the types of `task`, in the files' order.

    Parameters
    ----------
    root : Path
        The repository's working tree.
    task : str
        The task.

    Returns
    -------
    dict of str to Type
        Each type by its name.
    """
    result = {}
    prefix = f"_{task}-"
    order = _order(root)
    recipes = dump(root)["recipes"].values()
    for recipe in sorted(recipes, key=lambda r: order.index(r["name"])):
        if not recipe["name"].startswith(prefix):
            continue
        facts: dict[str, tuple[str, ...]] = {}
        for attribute in recipe["attributes"]:
            if isinstance(attribute, dict):
                for fact in attribute.get("metadata", ()):
                    key, _, value = fact.partition("=")
                    facts[key] = tuple(value.split())
        name = recipe["name"].removeprefix(prefix)
        result[name] = Type(
            task=task,
            name=name,
            doc=recipe["doc"] or "",
            options=facts.get("options", ()),
            systems=facts.get("systems", tuple(_words.SYSTEMS)),
            memory="memory" in facts,
        )
    return result


def _say(text: str, *, error: bool = False) -> None:
    """Print `text`, to standard error when it is a refusal."""
    print(text, file=sys.stderr if error else sys.stdout, flush=True)


def _git(root: Path, *args: str) -> str | None:
    """Return what git says in `root`, None when it fails."""
    done = subprocess.run(
        ["git", *args], cwd=root, check=False, capture_output=True, text=True
    )
    return done.stdout.strip() if done.returncode == 0 else None


def _elsewhere(words: _words.Words, root: Path) -> int:
    """Refuse a place on GitHub: work not pushed first, then every one."""
    dirty = _git(root, "status", "--porcelain") != ""
    here, there = (
        _git(root, "rev-parse", "HEAD"),
        _git(root, "rev-parse", "@{upstream}"),
    )
    if dirty or here != there:
        _say(
            "A runner runs what is pushed, and this work is not pushed: "
            f"{'uncommitted changes' if dirty else 'commits origin does not have'}.\n"
            "Fix: commit and push, then run this again",
            error=True,
        )
        return REFUSED
    _say(
        f"{', '.join(words.places)}: not built yet. The places on GitHub come with "
        "the actions' redesign (docs/specs/github-actions.md §4).\n"
        "Fix: run it here with local, or start the release tier by hand",
        error=True,
    )
    return REFUSED


def _unused(chosen: Sequence[Type]) -> list[str]:
    """Return each option given that no chosen type reads."""
    read = {"dry", *(option for kind in chosen for option in kind.options)}
    return [
        f"{name}={value} changes nothing here: no type named reads it"
        for name, default in OPTIONS.items()
        if name not in read
        and (value := os.environ.get(f"SQ_{name.upper()}", default)) != default
    ]


def _run(kind: Type, depth: str, root: Path) -> Done:
    """Run one piece, and return what happened to it."""
    _say(f"\n== {kind.task} {kind.name} ({depth})")
    piece = f"{kind.task}-{kind.name}"
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as scratch:
        report = Path(scratch) / "report"
        try:
            code = subprocess.run(
                _just(root, f"_{piece}", depth),
                cwd=root,
                env={**os.environ, "SQ_REPORT": str(report), "SQ_PIECE": piece},
                check=False,
            ).returncode
        except KeyboardInterrupt:
            code = STOPPED
        skipped = report.read_text(encoding="utf-8").strip() if report.exists() else ""
    seconds = time.monotonic() - start
    # A child ended by the signal itself is its negative: just gives 130.
    code = STOPPED if code == -2 else code
    if code == STOPPED:
        said = "stopped"
    elif code != 0:
        said = f"failed (exit {code})"
    else:
        said = f"skipped: {skipped}" if skipped else "passed"
    return Done(kind.name, said, code, seconds)


def table(title: str, done: Sequence[Done]) -> str:
    """Return the closing table: each piece, what happened to it, its time.

    Parameters
    ----------
    title : str
        The command, as typed.
    done : sequence of Done
        The pieces, in order.

    Returns
    -------
    str
        The table, one line a piece.
    """
    width = max((len(d.name) for d in done), default=0)
    lines = [f"just {title}"]
    for d in done:
        took = "" if d.seconds is None else f"  {d.seconds:.1f} s"
        lines.append(f"  {d.name:<{width}}  {d.said}{took}")
    return "\n".join(lines)


def _log(text: str, root: Path) -> None:
    """Keep the closing table, the ``LOGS`` newest of them."""
    directory = _checks.record_dir(root) / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now(tz=datetime.UTC).strftime("%Y%m%dT%H%M%S.%f")
    (directory / f"{now}.log").write_text(text + "\n", encoding="utf-8")
    for old in sorted(directory.glob("*.log"))[:-LOGS]:
        old.unlink(missing_ok=True)


def _help(kinds: dict[str, Type]) -> str:
    """Return each type with its line."""
    width = max(map(len, kinds), default=0)
    return "\n".join(f"  {k.name:<{width}}  {k.doc}" for k in kinds.values())


def run(task: str, words: Sequence[str], root: Path) -> int:
    """Run the command ``just <task> <words>``.

    Parameters
    ----------
    task : str
        The task.
    words : sequence of str
        The words typed after it.
    root : Path
        The repository's working tree.

    Returns
    -------
    int
        The first failing piece's code, ``REFUSED`` when the command is not
        one, else 0.
    """
    kinds = types(root, task)
    try:
        read = _words.read(task, words, tuple(kinds))
    except _words.Refused as refused:
        _say(f"{refused}\n{_help(kinds)}", error=True)
        return REFUSED
    if os.environ.get("SQ_DRY", "no") not in ("yes", "no"):
        _say("dry takes yes or no.\nFix: just dry=yes ...", error=True)
        return REFUSED
    if read.places != ("local",):
        return _elsewhere(read, root)
    chosen = [kinds[name] for name in read.types]
    here = system()
    if not any(here in kind.systems for kind in chosen):
        for kind in chosen:
            exists = " and ".join(_words.NAMES[s] for s in kind.systems)
            _say(
                f"{task} {kind.name} does not run on {_words.NAMES[here]}: "
                f"it exists on {exists}.",
                error=True,
            )
        return REFUSED
    for line in _unused(chosen):
        _say(line)
    done: list[Done] = []
    for kind in chosen:
        if here not in kind.systems:
            done.append(Done(kind.name, f"left out: not on {_words.NAMES[here]}"))
        elif os.environ.get("SQ_DRY") == "yes":
            done.append(Done(kind.name, "would run"))
        else:
            done.append(_run(kind, read.depth, root))
            if done[-1].code == STOPPED:
                break
    text = table(" ".join([task, *words]), done)
    _say(f"\n{text}")
    if os.environ.get("SQ_DRY") != "yes":
        _log(text, root)
    return next((d.code for d in done if d.code != 0), 0)


def cli(argv: Sequence[str]) -> int:
    """Run ``<task> <words>`` in the current working tree.

    Parameters
    ----------
    argv : sequence of str
        The task, then the words typed after it.

    Returns
    -------
    int
        ``run``'s exit code.
    """
    task, *words = argv
    return run(task, words, _checks._root())


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
