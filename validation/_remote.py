"""Start a command's runs on GitHub, wait for them, and print their table.

``just test linux x64 python`` starts ``run.yml`` on the branch checked out,
with the words as its inputs (docs/specs/archived/github-actions.md §4). Each run writes
its pieces' rows to an artifact, read back when it ends; a run whose rows
cannot be read has failed, whatever else is known of it.
"""

import contextlib
import json
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from validation import _command, _places, _words

Gh = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]

INTERVAL = "60"
"""How many seconds between two looks at a run."""


VERSION = "2022-11-28"
"""GitHub's API as this module knows it, whichever `gh` asks by default."""

LOOKS = 5
"""How often a wait that ended before its run is taken up again."""


@dataclass(frozen=True)
class Start:
    """One run to start.

    Attributes
    ----------
    workflow : str
        Its file under ``.github/workflows/``.
    inputs : mapping of str to str
        What it is given.
    """

    workflow: str
    inputs: Mapping[str, str]

    def tables(self) -> list[str]:
        """Return the names of the tables its run should write.

        Returns
        -------
        list of str
            One for a piece or a wheel; for ``verify`` one for each machine and
            each wheel of its places.
        """
        if self.workflow == "run.yml":
            words = [
                self.inputs[k].replace(" ", "+") for k in ("place", "task", "types")
            ]
            return ["-".join(words)]
        if self.workflow == "wheels.yml":
            return [f"{self.inputs['place']}-build-package"]
        places = [_places.PLACES[name] for name in self.inputs["places"].split()]
        machines = [f"{p.name}-verify-{m.name}" for p in places for m in p.machines]
        return machines + [f"{p.name}-build-package" for p in places if p.wheel]


@dataclass(frozen=True)
class _Run:
    """A run started: GitHub's id and its address."""

    id: int
    url: str
    tables: list[str]


class _GhError(Exception):
    """``gh`` could not do what was asked; its text is what the user reads."""


def _real_gh(args: Sequence[str]) -> "subprocess.CompletedProcess[str]":
    """Run ``gh`` with `args`, capturing its output."""
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=False)


def _say(text: str, *, error: bool = False) -> None:
    """Print `text`, to standard error when it is a refusal."""
    print(text, file=sys.stderr if error else sys.stdout, flush=True)


def _split(
    task: str,
    words: _words.Words,
    kinds: Mapping[str, _command.Type],
    places: Sequence[str],
) -> tuple[list[tuple[str, list[str]]], list[_command.Done]]:
    """Return each place with its types that exist there, and those left out."""
    found, left = [], []
    for place in places:
        system = place.partition("-")[0]
        here = [name for name in words.types if system in kinds[name].systems]
        left += [
            _command.Done(
                f"{place}_{task}_{name}", f"left out: not on {_words.NAMES[system]}"
            )
            for name in words.types
            if name not in here
        ]
        if here:
            found.append((place, here))
    if not found:
        system = places[0].partition("-")[0]
        lines = [
            f"{task} {name} does not run on {_words.NAMES[system]}: it exists on "
            f"{' and '.join(_words.NAMES[s] for s in kinds[name].systems)}."
            for name in words.types
        ]
        raise _words.Refused("\n".join(lines))
    return found, left


def starts(
    task: str,
    words: _words.Words,
    options: Sequence[str],
    kinds: Mapping[str, _command.Type],
) -> tuple[list[Start], list[_command.Done]]:
    """Return the runs a command is, and the rows of what it leaves out.

    Parameters
    ----------
    task : str
        The task, or ``verify``.
    words : Words
        The command's words, read.
    options : sequence of str
        The options given, each ``name=value``.
    kinds : mapping of str to Type
        The task's types.

    Returns
    -------
    tuple of (list of Start, list of Done)
        The runs, and a row for each place or piece left out.

    Raises
    ------
    Refused
        When the command is for this machine alone, or exists in no place named.
    """
    if task not in (*_command.VERIFIED, "verify"):
        msg = f"{task} is local alone: a runner's files and times are thrown away"
        raise _words.Refused(msg)
    places, staged = _places.chosen(words.places)
    why = "left out: being brought up, it runs by its own name"
    left = [_command.Done(f"{place}_{task}", why) for place in staged]
    if task == "verify":
        if options:
            msg = f"verify takes no option on GitHub: not {' '.join(options)}"
            raise _words.Refused(msg)
        inputs = {"places": " ".join(places), "depth": words.depth}
        return [Start("verify.yml", inputs)], left
    found, absent = _split(task, words, kinds, places)
    result = []
    for place, types in found:
        rest = [name for name in types if (task, name) != ("build", "package")]
        if rest:
            inputs = {
                "place": place,
                "task": task,
                "types": " ".join(rest),
                "depth": words.depth,
                "options": " ".join(options),
            }
            result.append(Start("run.yml", inputs))
        if len(rest) < len(types):
            result.append(Start("wheels.yml", {"place": place}))
    return result, left + absent


def _git(root: Path, *args: str) -> str | None:
    """Return what git says in `root`, None when it fails."""
    done = subprocess.run(
        ["git", *args], cwd=root, check=False, capture_output=True, text=True
    )
    return done.stdout.strip() if done.returncode == 0 else None


def _branch(root: Path) -> str:
    """Return origin's name of the branch checked out, all of it pushed."""
    if _git(root, "symbolic-ref", "--quiet", "HEAD") is None:
        msg = (
            "No branch is checked out, and GitHub runs a branch.\n"
            "Fix: git switch <the branch>, then run this again"
        )
        raise _words.Refused(msg)
    dirty = _git(root, "status", "--porcelain") != ""
    upstream = _git(root, "rev-parse", "@{upstream}")
    if dirty or _git(root, "rev-parse", "HEAD") != upstream:
        msg = (
            "A runner runs what is pushed, and this work is not pushed: "
            f"{'uncommitted changes' if dirty else 'commits origin does not have'}.\n"
            "Fix: commit and push, then run this again"
        )
        raise _words.Refused(msg)
    name = _git(root, "rev-parse", "--abbrev-ref", "@{upstream}") or ""
    return name.partition("/")[2]


def _ask(gh: Gh, args: Sequence[str]) -> str:
    """Return what ``gh`` prints for `args`."""
    try:
        done = gh(args)
    except FileNotFoundError as error:
        msg = "gh is not installed.\nFix: brew install gh"
        raise _GhError(msg) from error
    if done.returncode != 0:
        msg = f"{done.stderr.strip()}\nFix: gh auth status, then run this again"
        raise _GhError(msg)
    return done.stdout


def _start(one: Start, branch: str, gh: Gh) -> _Run:
    """Start one run on `branch`."""
    where = f"repos/{{owner}}/{{repo}}/actions/workflows/{one.workflow}/dispatches"
    fields = [f"ref={branch}", *(f"inputs[{k}]={v}" for k, v in one.inputs.items())]
    given = [word for value in fields for word in ("--raw-field", value)]
    # In this version GitHub answers nothing unless it is asked to; a typed
    # field, since the answer is asked for by a boolean.
    asked = ["--header", f"X-GitHub-Api-Version: {VERSION}"]
    asked += ["--field", "return_run_details=true"]
    out = _ask(gh, ["api", "--method", "POST", where, *asked, *given])
    try:
        said = json.loads(out)
        return _Run(int(said["workflow_run_id"]), str(said["html_url"]), one.tables())
    except (ValueError, KeyError, TypeError) as error:
        msg = (
            f"GitHub started {one.workflow} and did not say which run it is.\n"
            f"Fix: gh run list --workflow {one.workflow}"
        )
        raise _GhError(msg) from error


def _rows(run: _Run, gh: Gh) -> dict[str, list[_command.Done]]:
    """Return the rows of each table a run wrote, by its name."""
    with tempfile.TemporaryDirectory() as scratch:
        args = ["run", "download", str(run.id), "--pattern", "table-*"]
        # What did not come is missing from what is returned, which is said.
        with contextlib.suppress(_GhError):
            _ask(gh, [*args, "--dir", scratch])
        found = {}
        for path in Path(scratch).rglob("*.json"):
            with contextlib.suppress(ValueError, KeyError, TypeError):
                found[path.stem] = [
                    _command.Done(
                        str(row["name"]),
                        str(row["said"]),
                        int(row["code"]),
                        row["seconds"],
                    )
                    for row in json.loads(path.read_text(encoding="utf-8"))
                ]
        return found


def _end(run: _Run, head: str, gh: Gh) -> list[_command.Done]:
    """Wait for one run, and return its rows."""
    name = f"run {run.id}"
    try:
        # Its own code is not asked: what the run ended as is, below.
        for _ in range(LOOKS):
            gh(["run", "watch", str(run.id), "--interval", INTERVAL, "--exit-status"])
            view = ["run", "view", str(run.id), "--json", "headSha,status,conclusion"]
            said = json.loads(_ask(gh, view))
            if said.get("status") == "completed":
                break
    except (_GhError, ValueError, OSError) as error:
        return [_command.Done(name, f"not known: {run.url} ({error})", 1)]
    if said.get("status") != "completed":
        return [_command.Done(name, f"not known: still going, {run.url}", 1)]
    ended = said.get("conclusion")
    tables = _rows(run, gh)
    rows = []
    for table in run.tables:
        why = f"no table: the run ended as {ended}, {run.url}"
        rows += tables.get(table) or [_command.Done(table, why, 1)]
    if ended != "success" and not any(row.code for row in rows):
        why = f"{ended} outside its pieces, {run.url}"
        rows.append(_command.Done(name, why, 1))
    sha = str(said.get("headSha"))
    if sha != head:
        why = f"it ran {sha[:7]}, not this checkout's {head[:7]}, {run.url}"
        rows.append(_command.Done(name, why, 1))
    return rows


def _going(runs: Sequence[_Run]) -> str:
    """Return how each run that goes on is cancelled."""
    return "\n".join(f"{r.url} goes on; to stop it: gh run cancel {r.id}" for r in runs)


def run(
    task: str,
    words: _words.Words,
    options: Sequence[str],
    kinds: Mapping[str, _command.Type],
    root: Path,
    *,
    dry: bool = False,
    gh: Gh = _real_gh,
) -> int:
    """Start a command's runs, wait for them and print their table.

    Parameters
    ----------
    task : str
        The task, or ``verify``.
    words : Words
        The command's words, read.
    options : sequence of str
        The options given, each ``name=value``.
    kinds : mapping of str to Type
        The task's types.
    root : Path
        The repository's working tree.
    dry : bool
        Say what would start, and start nothing.
    gh : callable
        Runs ``gh`` with a list of arguments; the tests replace it.

    Returns
    -------
    int
        The first failing row's code, ``REFUSED`` when a run could not start,
        ``STOPPED`` at Control-C, else 0.
    """
    try:
        wanted, rows = starts(task, words, options, kinds)
        if dry:
            for one in wanted:
                said = " ".join(value for value in one.inputs.values() if value)
                _say(f"would start {one.workflow}: {said}")
            return 0
        branch = _branch(root)
    except _words.Refused as refused:
        _say(str(refused), error=True)
        return _command.REFUSED
    head = _git(root, "rev-parse", "HEAD") or ""
    runs: list[_Run] = []
    try:
        for one in wanted:
            runs.append(_start(one, branch, gh))
            _say(f"{one.workflow}: {runs[-1].url}")
        for going in runs:
            rows += _end(going, head, gh)
    except _GhError as failed:
        _say(str(failed), error=True)
        if runs:
            _say(_going(runs), error=True)
        return _command.REFUSED
    except KeyboardInterrupt:
        _say(f"\n{_going(runs)}")
        return _command.STOPPED
    title = " ".join([task, *words.places, *words.types, words.depth])
    _say(f"\n{_command.table(title, rows)}")
    return next((row.code for row in rows if row.code), 0)
