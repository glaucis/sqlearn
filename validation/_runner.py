"""What a runner runs: one command, or one machine's stages.

``run.yml`` gives the words as environment variables (``SQ_PLACE``, ``SQ_TASK``,
``SQ_TYPES``, ``SQ_DEPTH``, ``SQ_OPTIONS``): data read here, never a shell's
text. The pieces are run by ``just`` as they are anywhere, and their rows are
written to a file that the run keeps, whatever happened. It imports the standard
library only: nothing is built yet.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from validation import _command, _places, _words

HOME = Path(__file__).resolve().parents[1]
"""This checkout."""

GIVEN = ("SQ_PLACE", "SQ_TASK", "SQ_TYPES", "SQ_DEPTH", "SQ_OPTIONS")
"""What a workflow gives a run."""

Row = dict[str, Any]


def _stages(
    place: str, task: str, types: str, options: str
) -> list[list[_places.Stage]]:
    """Return what the words ask for, refusing what is no command."""
    if task == "verify":
        if place not in _places.PLACES or options:
            msg = f"verify takes a place and a machine: not {place} {options}"
            raise _words.Refused(msg)
        return [list(stage) for stage in _places.machine(place, types).stages]
    if task not in _command.VERIFIED:
        msg = f"{task} does not run on a runner"
        raise _words.Refused(msg)
    for word in types.split():
        if not re.fullmatch(r"[a-z][a-z_]*", word):
            msg = f"{word} is not a type"
            raise _words.Refused(msg)
    named = options.split()
    for option in named:
        name, _, value = option.partition("=")
        if name not in _command.OPTIONS or not re.fullmatch(r"[\w.,/-]+", value):
            msg = f"{option} is not an option"
            raise _words.Refused(msg)
    return [[_places.Stage((task, *types.split()), tuple(named))]]


def _asked(one: _places.Stage, place: str, depth: str) -> list[str]:
    """Return the options of one command: every Python where they are tested."""
    options = list(one.options)
    every = depth != "fast" and place == "macos-arm64" and one.words[0] == "test"
    if every and not any(option.startswith("python=") for option in options):
        options.append("python=all")
    return options


def _name(place: str, task: str, piece: str, options: Sequence[str]) -> str:
    """Return a row's name: the job's, and its options when it has any."""
    return " ".join([f"{place}_{task}_{piece}", *options])


def _run(
    one: _places.Stage, place: str, depth: str, env: Mapping[str, str], root: Path
) -> tuple[int, list[Row]]:
    """Run one command, and return its code and its pieces' rows."""
    task, *types = one.words
    depth = one.depth or depth
    with tempfile.TemporaryDirectory() as scratch:
        rows = Path(scratch) / "rows.json"
        code = subprocess.run(
            ["just", *_asked(one, place, depth), task, "local", *types, depth],
            cwd=root,
            env={**env, "SQ_ROWS": str(rows)},
            check=False,
        ).returncode
        found = json.loads(rows.read_text(encoding="utf-8")) if rows.exists() else []
    for row in found:
        row["name"] = _name(place, task, row["name"], one.options)
    if code != 0 and not any(row["code"] for row in found):
        name = _name(place, task, "+".join(types), one.options)
        found.append(_row(name, f"failed (exit {code})", code))
    return code, found


def _row(name: str, said: str, code: int) -> Row:
    """Return a row of a piece that has no time."""
    return {"name": name, "said": said, "code": code, "seconds": None}


def _all(
    stages: Sequence[Sequence[_places.Stage]],
    place: str,
    depth: str,
    env: Mapping[str, str],
    root: Path,
    table: Path,
) -> tuple[int, list[Row]]:
    """Run the stages in order, none after one that failed.

    The rows so far are written after each command: a timeout or a cancellation
    ends the process where it is.
    """
    first, rows, failed = 0, [], ""
    for stage in stages:
        stopped = failed
        for one in stage:
            said = " ".join([*one.words, *one.options])
            if stopped:
                task, *types = one.words
                rows += [
                    _row(
                        _name(place, task, name, one.options),
                        f"not run: {stopped} failed",
                        0,
                    )
                    for name in types
                ]
                continue
            code, found = _run(one, place, depth, env, root)
            rows += found
            _write(table, rows)
            if code != 0:
                first, failed = first or code, failed or said
    return first, rows


def run(env: Mapping[str, str], root: Path, rows: Path) -> int:
    """Run what the environment asks for, and write its rows.

    Parameters
    ----------
    env : mapping of str to str
        The environment, ``GIVEN``'s names in it.
    root : Path
        The repository's working tree.
    rows : Path
        The folder of the rows' file, made.

    Returns
    -------
    int
        The first failing command's code, ``REFUSED`` when the words are no
        command, else 0.
    """
    place, task, types, depth, options = (env.get(name, "") for name in GIVEN)
    table = _table(rows, place, task, types)
    kept = {k: v for k, v in env.items() if k not in GIVEN}
    try:
        if depth not in _words.DEPTHS:
            msg = f"{depth} is not a depth"
            raise _words.Refused(msg)
        stages = _stages(place, task, types, options)
        if place != "macos-arm64" and depth == "sweep":
            # A sweep ends with the audit, up to an hour on every core, which
            # has run on macOS alone.
            depth = "deep"
        code, found = _all(stages, place, depth, kept, root, table)
    except _words.Refused as refused:
        print(refused, file=sys.stderr, flush=True)  # noqa: T201
        code = _command.REFUSED
        found = [_row(f"{place}_{task}", f"refused: {refused}", code)]
    _write(table, found)
    return code


def _table(folder: Path, *words: str) -> Path:
    """Return the file of a run's rows, named by its words: the Mac knows by it
    which one is missing."""
    name = "-".join("+".join(re.findall(r"[\w-]+", word)) for word in words)
    return folder / f"{name}.json"


def _write(rows: Path, found: Sequence[Row]) -> None:
    """Write the rows to the file the run keeps."""
    rows.parent.mkdir(parents=True, exist_ok=True)
    rows.write_text(json.dumps(found, indent=1), encoding="utf-8")


def cli(argv: Sequence[str], env: Mapping[str, str]) -> int:
    """Run what the environment asks for, or write what a workflow asks of the table.

    Parameters
    ----------
    argv : sequence of str
        ``run <folder>``, ``env <place>``, ``matrix <places>``, or
        ``row <folder>`` for a job that is no command.
    env : mapping of str to str
        The environment.

    Returns
    -------
    int
        ``run``'s code; ``REFUSED`` for a place that does not exist.
    """
    what, value = argv
    if what == "run":
        return run(env, HOME, Path(value))
    if what == "matrix":
        named = value.split()
        if value == "everywhere":
            named = _places.chosen(list(_places.PLACES))[0]
        if not named or not set(named) <= set(_places.PLACES):
            print(f"'{value}' is not places", file=sys.stderr)  # noqa: T201
            return _command.REFUSED
        places = [_places.PLACES[name] for name in named]
        machines = [
            {"place": p.name, "machine": m.name} for p in places for m in p.machines
        ]
        wheels = [p.name for p in places if p.wheel]
        with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
            out.write(f"machines={json.dumps(machines)}\n")
            out.write(f"wheels={json.dumps(wheels)}\n")
        return 0
    if what == "row":
        passed = env["SQ_STATUS"] == "success"
        name = f"{env['SQ_PLACE']}_build_package"
        row = _row(name, "passed" if passed else "failed", 0 if passed else 1)
        _write(_table(Path(value), env["SQ_PLACE"], "build", "package"), [row])
        return 0
    if value not in _places.PLACES:
        print(f"{value} is not a place", file=sys.stderr)  # noqa: T201
        return _command.REFUSED
    lines = [f"{k}={v}\n" for k, v in _places.PLACES[value].env.items()]
    with Path(env["GITHUB_ENV"]).open("a", encoding="utf-8") as out:
        out.writelines(lines)
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:], os.environ))
