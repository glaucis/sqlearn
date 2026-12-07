"""Run the pieces of a command and say what happened to each.

``just test local engine sql deep`` hands its words here. A task's types are
the justfile's private recipes ``_<task>-<type>``, in the files' order, so what
can be typed and what exists are the same list; a type's facts are its recipe's
``[metadata]``:

- ``options=flavor seconds``: the options it reads;
- ``systems=macos linux``: where it exists, every system when absent;
- ``memory``: it remembers what it passed on, so ``fast`` can skip it;
- ``bazel``: Bazel runs its tests (``validation._bazel``'s ``SELECTIONS``);
- ``rows``: the full tier's rows of ``engine/bazel/full.sh`` run it
  (``validation._bazel``'s ``ROWS``), each one Bazel run, remembering
  nothing of their own;
- ``by-hand``: ``verify`` leaves it out.

A command's Bazel types run in one Bazel run, ahead of the rest, each its own
row of the closing table, read from the run's build events. Each other piece
is run by ``just`` itself, its output passing through, every one even when an
earlier one failed; the first failure's code is the command's. A
piece that skips itself writes why to the file ``SQ_REPORT`` names. The closing
table is printed and kept, the ten newest, in ``sqlearn-checks/logs/`` of git's
common directory.
"""

import contextlib
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from validation import _bazel, _checks, _memory, _stores, _sweep, _tools, _tree, _words

OPTIONS = {
    "dry": "no",
    "flavor": "dev",
    "python": "3.12",
    "seconds": "60",
    "profile": "no",
    "out": "_site",
}
"""The options a command takes, with their defaults, each ``SQ_<NAME>``."""

HOME = Path(__file__).resolve().parents[1]
"""This checkout: a scratch repository's command never touches uv's cache."""

LOGS = 10
"""How many closing tables are kept, the newest."""

REFUSED = 2
"""The exit code of a command that ran nothing because of how it was typed."""

VERIFIED = ("check", "test", "validate", "build")
"""The tasks ``verify`` runs, in order."""

USES_TOOLS = ("check", "test", "validate", "build", "fmt", "bench", "verify")
"""The tasks that use the tools, proved before one starts; ``clean`` and ``fetch``
work without them."""

CLOSED = 141
"""The exit code when nothing reads what is printed any more."""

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
    by_hand : bool
        Whether ``verify`` leaves it out: it writes a committed file, or
        repeats another type.
    bazel : bool
        Whether Bazel runs its tests, in the command's one Bazel run.
    rows : bool
        Whether the full tier's rows run it, Bazel's caches its memory.
    recipe : str
        The private recipe that runs it.
    """

    task: str
    name: str
    doc: str
    options: tuple[str, ...]
    systems: tuple[str, ...]
    memory: bool
    by_hand: bool = False
    bazel: bool = False
    rows: bool = False

    @property
    def recipe(self) -> str:
        """The private recipe that runs it."""
        return f"_{self.task}-{self.name}"


AUDIT = Type("audit", "groups", "", (), ("macos", "linux", "windows"), memory=False)
"""The audit of the claims the skipping relies on, which a sweep ends with."""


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
            by_hand="by-hand" in facts,
            bazel="bazel" in facts,
            rows="rows" in facts,
        )
    return result


def _say(text: str, *, error: bool = False) -> None:
    """Print `text`, to standard error when it is a refusal."""
    print(text, file=sys.stderr if error else sys.stdout, flush=True)


def _set() -> list[tuple[str, str]]:
    """Return each option's variable whose value is not the default's."""
    return [(f"SQ_{name.upper()}", value) for name, value in _given()]


def _given() -> list[tuple[str, str]]:
    """Return each option with its value, where that is not the default."""
    found = _words.options(os.environ, OPTIONS)
    return [
        (name, value)
        for name, value in found.items()
        if value != OPTIONS[name] and name != "dry"
    ]


def _unused(chosen: Sequence[Type]) -> list[str]:
    """Return each option given that no chosen type reads."""
    read = {option for kind in chosen for option in kind.options}
    return [
        f"{name}={value} changes nothing here: no type named reads it"
        for name, value in _given()
        if name not in read
    ]


def _run(kind: Type, depth: str, root: Path) -> Done:
    """Run one piece, and return what happened to it."""
    _say(f"\n== {kind.task} {kind.name} ({depth})")
    piece = f"{kind.task}-{kind.name}"
    kept = {name: value for name, value in os.environ.items() if name != "SQ_ROWS"}
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as scratch:
        report = Path(scratch) / "report"
        try:
            code = subprocess.run(
                _just(root, kind.recipe, *([] if kind is AUDIT else [depth])),
                cwd=root,
                env={**kept, "SQ_REPORT": str(report), "SQ_PIECE": piece},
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


def _would(kind: Type, depth: str, root: Path) -> Done:
    """Return what a dry run says of one piece."""
    if kind.rows:
        # Bazel's caches are its memory: its rows would run, each test from
        # the cache when it passed on the same inputs.
        found = " ".join(_bazel.ROWS.get((kind.name, system()), ()))
        seconds = _words.options(os.environ, OPTIONS)["seconds"]
        if kind.name == "fuzz" and seconds != _bazel.FUZZ_SECONDS:
            return Done(kind.name, f"would run: each merge of the corpus, {seconds} s")
        if kind.name == "leaks":
            return Done(kind.name, f"would run: the leaks_* tests of the row {found}")
        return Done(kind.name, f"would run: full.sh's rows {found}")
    due = _memory.due(kind.task, kind.name, root) if depth == "fast" else None
    if due is None:
        return Done(kind.name, "would run")
    units = [unit for unit, why in due.items() if why]
    if not units:
        nothing = "nothing is stale" if kind.task == "clean" else _checks.UNCHANGED
        return Done(kind.name, f"would be skipped: {nothing}")
    reasons = [f"\n      {unit}: {why}" for unit in units for why in due[unit]]
    return Done(kind.name, f"would run: {', '.join(units)}{''.join(reasons)}")


def _bazel_pieces(
    kinds: Sequence[Type], depth: str, root: Path
) -> tuple[dict[str, Done], int]:
    """Run the Bazel types `kinds` in one Bazel run, and return each one's
    row by its recipe, and Bazel's code.

    One query names every type's tests (``_bazel.found``); a type that names
    no test fails alone, and the others still run. At ``sweep`` Bazel runs as
    at ``deep``. The types share one flavour: the command's ``flavor=`` when
    a type reads it, else ``dev``.
    """
    if not kinds:
        return {}, 0
    dry = os.environ.get("SQ_DRY") == "yes"
    reads = any("flavor" in kind.options for kind in kinds)
    flavor = _words.options(os.environ, OPTIONS)["flavor"] if reads else "dev"
    named = ", ".join(f"{kind.task} {kind.name}" for kind in kinds)
    _say(f"\n== {named} ({depth}, by one Bazel run, flavour {flavor})")
    start = time.monotonic()
    done: dict[str, Done] = {}
    chosen: dict[str, tuple[_bazel.Selection, ...]] = {}
    by_recipe = {kind.recipe: kind for kind in kinds}
    for kind in kinds:
        try:
            chosen[kind.recipe] = _bazel.selections(kind.task, kind.name, os.environ)
        except ValueError as error:
            _say(str(error), error=True)
            done[kind.recipe] = Done(kind.name, "refused: see above", REFUSED)
    try:
        # One query for the command: each label sorted into its types.
        found = _bazel.found(root, chosen) if chosen else {}
    except _bazel.QueryFailed as error:
        _say(str(error), error=True)
        found = {}
        for recipe in chosen:
            done[recipe] = Done(by_recipe[recipe].name, "failed: Bazel's query", 1)
    for recipe, names in list(found.items()):
        if not names:
            kind = by_recipe[recipe]
            _say(str(_bazel.no_tests(f"{kind.task} {kind.name}")), error=True)
            done[recipe] = Done(kind.name, "failed: it selects no test", 1)
            del found[recipe]
    if not found:
        return done, 1
    # The tests in one Bazel run; builds alone (bazel build) in a second.
    runs: dict[bool, list[str]] = {}
    for recipe in found:
        built = {s.build_only for s in chosen[recipe]}
        runs.setdefault(built.pop(), []).append(recipe)
    code = 0
    rows: list[_bazel.Row] = []
    for build_only, recipes in runs.items():
        with tempfile.TemporaryDirectory() as scratch:
            events = Path(scratch) / "events.json"
            try:
                ran = _bazel.test(
                    root,
                    sorted({label for r in recipes for label in found[r]}),
                    build_only=build_only,
                    flavor=flavor,
                    depth="deep" if depth == "sweep" else depth,
                    dry=dry,
                    events=events,
                )
            except KeyboardInterrupt:
                ran = STOPPED
            code = code or ran
            rows += _bazel.rows(
                events, {r: found[r] for r in recipes}, built=build_only
            )
        if code == STOPPED:
            break
    seconds = time.monotonic() - start
    for row in rows:
        kind = by_recipe[row.type]
        said = "stopped" if code == STOPPED else row.said
        done[row.type] = Done(
            kind.name, said, STOPPED if code == STOPPED else row.code, seconds
        )
    for recipe in found:
        done.setdefault(recipe, Done(by_recipe[recipe].name, "stopped", STOPPED))
    return done, code


def _pieces(chosen: Sequence[Type], depth: str, root: Path) -> tuple[list[Done], int]:
    """Run each piece that exists here, and return what happened and the code.

    The Bazel types run first, in one Bazel run (``_bazel_pieces``). At
    ``sweep`` each other piece's memory is asked before it runs: a failure it
    would have skipped is a hole, and the code is then 1. When the Python
    tests are among the pieces, the audit of the groups' claims ends it.
    """
    here = system()
    asked: dict[str, _memory.Units | None] = {}
    if depth == "sweep" and os.environ.get("SQ_DRY") != "yes":
        # All of them before anything runs: what one piece records is never
        # taken for what another remembered. The module first, since the
        # groups' fingerprints are read from its build.
        if root.resolve() == HOME:
            subprocess.run(["uv", "sync", "--locked"], cwd=root, check=False)
        asked = {
            kind.recipe: _memory.due(kind.task, kind.name, root)
            for kind in chosen
            if here in kind.systems and not kind.bazel and not kind.rows
        }
    by_bazel, bazel_code = _bazel_pieces(
        [kind for kind in chosen if kind.bazel and here in kind.systems], depth, root
    )
    done: list[Done] = []
    holes: list[str] = []
    audited = any((k.task, k.name) == ("test", "python") for k in chosen)
    several = len({kind.task for kind in chosen}) > 1
    extra = [AUDIT] if depth == "sweep" and audited else []
    for kind in [*chosen, *extra]:
        name = (
            f"{kind.task} {kind.name}" if several and kind is not AUDIT else kind.name
        )
        name = "audit" if kind is AUDIT else name
        if here not in kind.systems:
            done.append(Done(name, f"left out: not on {_words.NAMES[here]}"))
            continue
        if kind.bazel:
            done.append(replace(by_bazel[kind.recipe], name=name))
            continue
        if bazel_code == STOPPED:
            return done, STOPPED
        if os.environ.get("SQ_DRY") == "yes":
            done.append(replace(_would(kind, depth, root), name=name))
            continue
        done.append(replace(_run(kind, depth, root), name=name))
        if done[-1].code == STOPPED:
            return done, STOPPED
        before = asked.get(kind.recipe)
        if done[-1].code != 0 and before is not None:
            after = _memory.due(kind.task, kind.name, root) or {}
            holes += _memory.missed(before, after, kind.name)
    for hole in holes:
        _say(
            f"\n{hole}: a missed rerun: fast would have skipped it, but it fails "
            f"in full.\n{_sweep.FIX}"
        )
    if bazel_code == STOPPED:
        return done, STOPPED
    if holes:
        return done, 1
    return done, next((d.code for d in done if d.code != 0), bazel_code)


def _warn(root: Path, *, stores: bool = False) -> None:
    """Print the sweep's warning if any, and with `stores` the stale folders'.

    A warning that cannot be made changes nothing: the pieces' result stands.
    """
    today = datetime.date.today()
    tag = sys.implementation.cache_tag or ""
    said: list[str | None] = []
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        said.append(_sweep.stale(root, today))
    if stores:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            said.append(_stores.warning(root, today, tag))
    for warning in said:
        if warning:
            _say(f"\n{warning}")


def _trim(keep: int, root: Path) -> None:
    """Keep the `keep` newest of uv's copies of this checkout, when it is ours."""
    if root.resolve() == HOME:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            _stores.trim(keep, None, HOME)


def _close(title: str, done: Sequence[Done], root: Path) -> None:
    """Print the closing table and keep it, then the warnings."""
    text = table(title, done)
    _say(f"\n{text}")
    if os.environ.get("SQ_DRY") == "yes":
        return
    if rows := os.environ.get("SQ_ROWS"):
        given = json.dumps([asdict(d) for d in done])
        Path(rows).write_text(given, encoding="utf-8")
    _log(text, root)
    _trim(_stores.COPIES, root)
    _warn(root, stores=title.startswith("verify"))


def verified(root: Path, tasks: Sequence[str]) -> list[Type]:
    """Return the types ``verify`` runs: every type of `tasks` but the
    by-hand ones, which write a committed file or one of the user's (a proof
    changes neither)."""
    return [
        kind
        for task in tasks
        for kind in types(root, task).values()
        if not kind.by_hand
    ]


def _verify(words: _words.Words, root: Path) -> int:
    """Run every type of every task ``VERIFIED`` names, then remember the tree.

    With an option that changes what is tested, the run is no pass of the tree:
    it is never skipped for one, and never remembered as one.
    """
    dry = os.environ.get("SQ_DRY") == "yes"
    title = f"verify local {words.depth}"
    tree, place = _tree.checkable(root), _checks.place()
    chosen = verified(root, VERIFIED)
    read = {option for kind in chosen for option in kind.options}
    narrowed = [f"{n}={v}" for n, v in _given() if n in read]
    for line in _unused(chosen):
        _say(line)
    if not dry:
        code = subprocess.run(
            _just(root, "_lockfile"), cwd=root, check=False
        ).returncode
        if code != 0:
            _close(title, [Done("lockfile", f"failed (exit {code})", code)], root)
            return code
    if words.depth == "fast" and not narrowed and _tree.passed(tree, root):
        _say(f"Tree {tree} already passed: nothing to run.")
        if not dry:
            _warn(root, stores=True)
        return 0
    if words.depth != "fast" and "SQ_PYTHON" not in dict(_set()):
        os.environ["SQ_PYTHON"] = "all"
    done, code = _pieces(chosen, words.depth, root)
    if dry:
        _close(title, done, root)
        return code
    if code != 0:
        _tree.forget(tree, root)
    elif narrowed:
        _say(f"\nNot remembered: run with {' '.join(narrowed)}, it is not the whole.")
    else:
        if words.depth == "sweep":
            _sweep.save(root, tree)
            if tree is None:
                _say("\nThe tree is uncommitted: the sweep is remembered as HEAD's.")
        _say(f"\n{_tree.remember(tree, place, root)}")
    _close(title, done, root)
    if code == 0 and not narrowed:
        # The builds before the one that passed are of no more use.
        _trim(1, root)
    return code


def run(task: str, words: Sequence[str], root: Path) -> int:
    """Run the command ``just <task> <words>``.

    Parameters
    ----------
    task : str
        The task, or ``verify``.
    words : sequence of str
        The words typed after it.
    root : Path
        The repository's working tree.

    Returns
    -------
    int
        The first failing piece's code, 1 when a sweep finds a hole,
        ``REFUSED`` when the command is not one, else 0.
    """
    kinds = {} if task == "verify" else types(root, task)
    try:
        read = _words.read(task, words, None if task == "verify" else tuple(kinds))
    except _words.Refused as refused:
        _say(f"{refused}\n{_help(kinds)}".rstrip(), error=True)
        return REFUSED
    if os.environ.get("SQ_DRY", "no") not in ("yes", "no"):
        _say("dry takes yes or no.\nFix: just dry=yes ...", error=True)
        return REFUSED
    try:
        _words.options(os.environ, OPTIONS)
    except _words.Refused as refused:
        _say(str(refused), error=True)
        return REFUSED
    if read.places != ("local",):
        # It needs this module's types and table, so it is imported here.
        from validation import _remote

        given = [f"{name}={value}" for name, value in _given()]
        dry = os.environ.get("SQ_DRY") == "yes"
        return _remote.run(task, read, given, kinds, root, dry=dry)
    if not _proved(task, read.depth):
        return REFUSED
    return _run_here(task, words, read, kinds, root)


def _run_here(
    task: str,
    words: Sequence[str],
    read: _words.Words,
    kinds: dict[str, Type],
    root: Path,
) -> int:
    """Run a command that was read on this machine, its tools proved."""
    if task == "verify":
        return _verify(read, root)
    if not kinds:
        _say(f"{task} has no type yet: nothing to run")
        return 0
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
    if not _known_flavor(chosen, root):
        return REFUSED
    done, code = _pieces(chosen, read.depth, root)
    _close(" ".join([task, *words]), done, root)
    return code


def _known_flavor(chosen: Sequence[Type], root: Path) -> bool:
    """Return whether ``flavor=`` names a flavour of ``.bazelrc``, when a
    Bazel type reads it, saying which it takes when not."""
    if not any(kind.bazel and "flavor" in kind.options for kind in chosen):
        return True
    refused = _bazel.unknown_flavor(root, _words.options(os.environ, OPTIONS)["flavor"])
    if refused is None:
        return True
    _say(refused, error=True)
    return False


def _proved(task: str, depth: str) -> bool:
    """Return whether the tools are the locked ones, saying why not.

    Once a command: the recipes it starts are told that they are. Not on
    Windows, which keeps its own tools.
    """
    if task not in USES_TOOLS or sys.platform == "win32":
        return True
    named = os.environ.get("SQ_LLVM_ROOT")
    locked = Path(_tools.token().rpartition(" ")[0]).parent / ".pixi/envs/default"
    if named and Path(named) != locked:
        _say(f"LLVM is SQ_LLVM_ROOT's, {named}, which no lock names.")
    if depth == "fast" and _tools.proved():
        return True
    if _tools.cli([] if depth == "fast" else ["deep"], quiet=True) != 0:
        return False
    os.environ["SQ_PROVED"] = _tools.token()
    return True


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
    try:
        return run(task, words, _checks._root())
    except BrokenPipeError:
        # The reader went away (| head). Nothing more can be said, and the
        # interpreter's own last flush must not say it either.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return CLOSED


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
