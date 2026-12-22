"""Run the pieces of a command and say what happened to each.

``just test local engine sql deep`` hands its words here. A task's types are
the justfile's private recipes ``_<task>-<type>``, in the files' order, so what
can be typed and what exists are the same list; a type's facts are its recipe's
``[metadata]``:

- ``options=flavor seconds``: the options it reads;
- ``systems=macos linux``: where it exists, every system when absent;
- ``memory``: a benchmark's, which ``validation._bench`` says is due or not;
- ``bazel``: Bazel runs its tests (``validation._bazel``'s ``SELECTIONS``);
- ``rows``: the full tier's rows of ``engine/bazel/full.sh`` run it
  (``validation._bazel``'s ``ROWS``), each one Bazel run;
- ``full``: the full tier's, as the rows' types are: ``verify`` runs it at
  ``deep`` alone;
- ``by-hand``: ``verify`` leaves it out.

Bazel's caches are the only memory (ruling 5 of part 7a): ``fast`` takes a
test's cached result, ``deep`` runs every test afresh, and ``sweep`` runs
both and fails on a test cached in the first that fails in the second, a
missed rerun. ``dry=yes`` asks Bazel which tests are out of date
(``--check_tests_up_to_date``) and runs nothing; at ``deep`` or ``sweep``
every test would run afresh, so a test type asks Bazel nothing. A piece Bazel
does not run has no cache, so it would run.

A command's Bazel types run in one Bazel run, ahead of the rest, each its own
row of the closing table, read from the run's build events. Each other piece
is run by ``just`` itself, its output passing through, every one even when an
earlier one failed; the first failure's code is the command's. A
piece that skips itself writes why to the file ``SQ_REPORT`` names. The closing
table is printed and kept, the ten newest, in ``sqlearn-checks/logs/`` of git's
common directory.

``verify`` (ruling 8 of part 7a) runs, at ``fast``, the by-change tier, every
test less the full tier's, in one Bazel run (``_bazel.tier``), each Bazel
type's row read from its events and one for the tests of no type, with the
plain checks and ``build module`` started beside it; at ``deep``, every row
of full.sh's place afresh, with the plain checks, ``build module`` and the
full tier's plain types beside it; at ``sweep``, ``fast`` then ``deep``. It
never runs a by-hand type, nor ``bench`` (ADR 0072).
"""

import concurrent.futures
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

from validation import _bazel, _bazel_runs, _stores, _tools, _words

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

IN_THE_MACHINE = ("check", "test", "validate", "build")
"""The tasks ``linux-vm`` and ``windows-vm`` run in the machines on this
Mac."""

MACHINE_NAMES = {"linux-vm": "the Linux machine", "windows-vm": "the Windows machine"}
"""Each machine on this Mac, as a sentence names it."""

BUILT_IN_THE_MACHINE = ("engine", "module", "docs")
"""The types ``build linux-vm`` builds: what lands in Bazel's output or in
``build/``, the machine's own volumes. The rest write into the checkout,
which the machine shares with the Mac (``dist/``, the site, the stubs, the
API's list, the results, the compile database), so the machine never builds
them."""

VERIFIED = ("check", "test", "validate", "build")
"""The tasks ``verify`` runs, in order: never ``bench`` (ADR 0072), nor
``fmt`` (a proof changes no file)."""

LOCKFILE = ("check", "lockfile")
"""The type whose recipe is ``verify``'s gate (``_lockfile``): when the gate
passed, it is not run again."""

UNTYPED = "by change, of no type"
"""``verify``'s row of the by-change tier's tests no type selects (the
module's, the SQL runner's, the root's, the runners')."""

USES_TOOLS = ("check", "test", "validate", "build", "fmt", "bench", "verify", "loop")
"""The tasks that use the tools, proved before one starts; ``clean`` and ``fetch``
work without them."""

CLOSED = 141
"""The exit code when nothing reads what is printed any more."""

AFRESH = "would run: every test of it, afresh"
"""A dry run's row of a type Bazel would run afresh, at ``deep`` or ``sweep``."""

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
        Whether a benchmark's queue says it is due (``validation._bench``).
    by_hand : bool
        Whether ``verify`` leaves it out: it writes a committed file, or
        repeats another type.
    bazel : bool
        Whether Bazel runs its tests, in the command's one Bazel run.
    rows : bool
        Whether the full tier's rows run it, Bazel's caches its memory.
    full : bool
        Whether it is the full tier's, though no row runs it: ``verify``
        runs it at ``deep`` alone.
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
    full: bool = False

    @property
    def recipe(self) -> str:
        """The private recipe that runs it."""
        return f"_{self.task}-{self.name}"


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
            full="full" in facts,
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


def run_piece(kind: Type, depth: str, root: Path, *, kept: Path | None = None) -> Done:
    """Run one piece, and return what happened to it.

    With `kept`, its output goes to that file, not through, so pieces run
    side by side do not mix theirs (``_beside``).
    """
    if kept is None:
        _say(f"\n== {kind.task} {kind.name} ({depth})")
    piece = f"{kind.task}-{kind.name}"
    env = {name: value for name, value in os.environ.items() if name != "SQ_ROWS"}
    start = time.monotonic()
    with contextlib.ExitStack() as stack:
        scratch = stack.enter_context(tempfile.TemporaryDirectory())
        out = None if kept is None else stack.enter_context(kept.open("w"))
        report = Path(scratch) / "report"
        try:
            code = subprocess.run(
                _just(root, kind.recipe, depth),
                cwd=root,
                env={**env, "SQ_REPORT": str(report), "SQ_PIECE": piece},
                check=False,
                stdout=out,
                stderr=None if out is None else subprocess.STDOUT,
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


def logs(root: Path) -> Path:
    """Return the closing tables' folder: ``sqlearn-checks/logs`` in git's
    common directory, shared by every worktree."""
    common = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return (root / common).resolve() / "sqlearn-checks" / "logs"


def _log(text: str, root: Path) -> None:
    """Keep the closing table, the ``LOGS`` newest of them."""
    directory = logs(root)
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
    """Return what a dry run says of one piece Bazel does not run: it has no
    cache, so it would run, but a benchmark the queue does not find due and
    a ``clean stale`` with nothing stale."""
    if kind.task == "bench" and depth == "fast":
        # Imported here: the queue asks Bazel for its outputs, which the
        # command needs nowhere else.
        from validation import _bench

        try:
            due = [d.kind for d in _bench.due(root) if d.name == kind.name]
        except _bench.Unreadable as error:
            return Done(kind.name, f"would run: {error}")
        if not due:
            return Done(kind.name, "would be skipped: measured on the same build")
        return Done(kind.name, f"would run: its {', '.join(due)} out of date")
    if (kind.task, kind.name) == ("clean", "stale") and depth == "fast":
        found = [_stores.shown(f, root) for f in _stores.stale(root)]
        found += [str(copy) for copy in _stores.oldest(1)]
        if not found:
            return Done(kind.name, "would be skipped: nothing is stale")
        return Done(kind.name, f"would run: {', '.join(found)}")
    return Done(kind.name, "would run")


def _bazel_pieces(
    kinds: Sequence[Type], depth: str, root: Path
) -> tuple[dict[str, Done], int]:
    """Run the Bazel types `kinds` in one Bazel run, and return each one's
    row by its recipe, and Bazel's code.

    One query names every type's tests (``_bazel.found``); a type that names
    no test fails alone, and the others still run. At ``sweep`` the tests run
    at ``fast``, then afresh, and a test cached in the first that fails in
    the second is named, a missed rerun (``_bazel.sweep``). The types share
    one flavour: the command's ``flavor=`` when a type reads it, else
    ``dev``.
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
    if dry and depth != "fast":
        # Afresh every test would run: Bazel is asked nothing. A build keeps
        # no results to rerun, so a build type is still asked.
        for recipe in [r for r, s in chosen.items() if not s[0].build_only]:
            del chosen[recipe]
            done[recipe] = Done(by_recipe[recipe].name, AFRESH)
        if not chosen:
            return done, 0
    found = _found(root, chosen, by_recipe, done)
    if not found:
        return done, 1
    # The tests in one Bazel run; builds alone (bazel build) in a second.
    runs: dict[bool, list[str]] = {}
    for recipe in found:
        built = {s.build_only for s in chosen[recipe]}
        runs.setdefault(built.pop(), []).append(recipe)
    code = 0
    rows: list[_bazel.Row] = []
    holes: list[str] = []
    for build_only, recipes in runs.items():
        labels = sorted({label for r in recipes for label in found[r]})
        with tempfile.TemporaryDirectory() as scratch:
            events = Path(scratch) / "events.json"
            try:
                if depth == "sweep" and not dry:
                    ran, events, missed = _bazel.sweep(
                        root,
                        labels,
                        build_only=build_only,
                        flavor=flavor,
                        folder=Path(scratch),
                    )
                    holes += missed
                else:
                    ran = _bazel.test(
                        root,
                        labels,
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
    _bazel.say_missed(holes)
    seconds = time.monotonic() - start
    for each in rows:
        kind = by_recipe[each.type]
        stopped = code == STOPPED
        missed_here = [h for h in holes if h in found[each.type]]
        said = "stopped" if stopped else each.said
        if missed_here and not stopped:
            said = f"failed: {len(missed_here)} missed rerun(s), {each.said}"
        result = STOPPED if stopped else (each.code or (1 if missed_here else 0))
        done[each.type] = Done(kind.name, said, result, seconds)
    for recipe in found:
        done.setdefault(recipe, Done(by_recipe[recipe].name, "stopped", STOPPED))
    return done, code


def _found(
    root: Path,
    chosen: dict[str, tuple[_bazel.Selection, ...]],
    by_recipe: dict[str, Type],
    done: dict[str, Done],
) -> dict[str, list[str]]:
    """Return each type's labels, by one query; a type that names none, or a
    query that fails, gets its failing row in `done`."""
    try:
        found = _bazel.found(root, chosen) if chosen else {}
    except _bazel.QueryFailed as error:
        _say(str(error), error=True)
        for recipe in chosen:
            done[recipe] = Done(by_recipe[recipe].name, "failed: Bazel's query", 1)
        return {}
    for recipe, names in list(found.items()):
        if not names:
            kind = by_recipe[recipe]
            _say(str(_bazel.no_tests(f"{kind.task} {kind.name}")), error=True)
            done[recipe] = Done(kind.name, "failed: it selects no test", 1)
            del found[recipe]
    return found


def _pieces(chosen: Sequence[Type], depth: str, root: Path) -> tuple[list[Done], int]:
    """Run each piece that exists here, and return what happened and the code.

    The Bazel types run first, in one Bazel run (``_bazel_pieces``); a type
    of the full tier's rows runs its own (its recipe, which reads
    ``dry=``); every other piece by its recipe, or at ``dry=yes`` named.
    """
    here = system()
    dry = os.environ.get("SQ_DRY") == "yes"
    by_bazel, bazel_code = _bazel_pieces(
        [kind for kind in chosen if kind.bazel and here in kind.systems], depth, root
    )
    done: list[Done] = []
    several = len({kind.task for kind in chosen}) > 1
    for kind in chosen:
        name = f"{kind.task} {kind.name}" if several else kind.name
        if here not in kind.systems:
            done.append(Done(name, f"left out: not on {_words.NAMES[here]}"))
            continue
        if kind.bazel:
            done.append(replace(by_bazel[kind.recipe], name=name))
            continue
        if bazel_code == STOPPED:
            return done, STOPPED
        if dry and not kind.rows:
            done.append(replace(_would(kind, depth, root), name=name))
            continue
        done.append(replace(run_piece(kind, depth, root), name=name))
        if done[-1].code == STOPPED:
            return done, STOPPED
    if bazel_code == STOPPED:
        return done, STOPPED
    return done, next((d.code for d in done if d.code != 0), bazel_code)


def _warn(root: Path, *, stores: bool = False) -> None:
    """Print, with `stores`, the stale folders' warning if any.

    A warning that cannot be made changes nothing: the pieces' result stands.
    """
    if not stores:
        return
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        warning = _stores.warning(root)
        if warning:
            _say(f"\n{warning}")


def _trim(keep: int, root: Path) -> None:
    """Keep the `keep` newest of uv's copies of this checkout, when it is ours."""
    if root.resolve() == HOME:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            _stores.trim(keep, None, HOME)


def _clean_linux_machine() -> None:
    """Remove the Linux machine's leftovers (``_linux_vm.clean``); a failure
    is a warning line of its own and never the cache root's. Windows has no
    machine, nor the ``fcntl`` and ``SIGHUP`` its module needs: it is left
    out there, and the module imported here alone."""
    if system() == "windows":
        return
    try:
        from validation import _linux_vm

        _linux_vm.clean(say=_say)
    except Exception as error:  # noqa: BLE001 - nothing may fail the command
        _say(
            f"The Linux machine was not cleaned: {error!r}\n"
            "Fix: container system status; the clean runs again tomorrow"
        )


def _compact_windows_machine(cache: Path, now: float) -> None:
    """Compact the Windows machine's disks when due (``_windows_vm.compact``,
    which waits a week between two and never wakes the machine); a failure
    is a warning line of its own. Left out on Windows, as the Linux
    machine's clean, and the module imported here alone."""
    if system() == "windows":
        return
    try:
        from validation import _windows_vm

        _windows_vm.compact(cache, now, say=_say)
    except Exception as error:  # noqa: BLE001 - nothing may fail the command
        _say(
            f"The Windows machine's disks were not compacted: {error!r}\n"
            "Fix: prlctl list -i 'Windows 11'; the clean tries again tomorrow"
        )


def _clean_machine(machine: str, words: Sequence[str], root: Path) -> int:
    """Run ``just clean <machine>``: the Linux machine's clean of its
    leftovers on the Mac (``_linux_vm.clean``), or the Windows machine's
    clean inside it and the compaction of its disks (``_windows_vm.clean``),
    now. It takes no type: one is refused with a ``Fix:`` line."""
    if words:
        _say(
            f"clean {machine} takes no type: it cleans all of "
            f"{MACHINE_NAMES[machine]}, not {words[0]}.\nFix: just clean {machine}",
            error=True,
        )
        return REFUSED
    dry = os.environ.get("SQ_DRY", "no") == "yes"
    if machine == "windows-vm":
        from validation import _windows_vm

        return _windows_vm.clean(root, dry=dry)
    if dry:
        print(  # noqa: T201
            "would remove the Linux machine's volumes of checkouts that are "
            "gone and its images of an older tag",
            flush=True,
        )
        return 0
    from validation import _linux_vm

    if not _linux_vm.clean(say=_say):
        _say("The Linux machine had nothing to remove.", error=True)
    return 0


def _clean_merged(words: Sequence[str], root: Path) -> int:
    """Run ``just clean merged``: every machine's Bazel disk cache emptied
    after a merge into ``main`` passed the loop (``validation._merged``). It
    takes no place, type or depth, so ``clean local all`` never runs it; one
    given is refused with a ``Fix:`` line."""
    if words:
        _say(
            f"clean merged takes nothing after it, not {words[0]}: it cleans "
            "the Mac and both machines.\nFix: just clean merged",
            error=True,
        )
        return REFUSED
    from validation import _merged

    return _merged.clean_merged(root, dry=os.environ.get("SQ_DRY", "no") == "yes")


def _trim_root(root: Path) -> None:
    """Keep the cache root within its bounds, when it is due (once a day).

    It never fails the command: an error is a warning line.
    """
    try:
        cache = _stores.cache_root_of(root)
        now = time.time()
        if _stores.due(cache, now):
            _stores.trim_root(cache, now, say=_say, output_root=_stores.output_root())
            _stores.trim_passes(root)
            _clean_linux_machine()
            _compact_windows_machine(cache, now)
    except ValueError as error:
        # cache_root_of's refusal, which carries its own Fix: line.
        _say(f"The cache root was not trimmed: {error}")
    except (OSError, subprocess.SubprocessError) as error:
        _say(
            f"The cache root was not trimmed: {error}\n"
            "Fix: make the cache root readable and writable by you; the clean "
            "runs again at the next command"
        )


def close(title: str, done: Sequence[Done], root: Path) -> None:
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
    _trim_root(root)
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


def _beside(
    kinds: Sequence[Type], depth: str, root: Path, folder: Path
) -> list[concurrent.futures.Future[Done]]:
    """Start the pieces `kinds` side by side, each its output in `folder`."""
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=max(len(kinds), 1))
    started = [
        pool.submit(run_piece, kind, depth, root, kept=folder / kind.recipe)
        for kind in kinds
    ]
    pool.shutdown(wait=False)
    return started


def _waited(
    kinds: Sequence[Type],
    started: Sequence[concurrent.futures.Future[Done]],
    depth: str,
    folder: Path,
) -> dict[str, Done]:
    """Wait for each piece `_beside` started, print its output, and return
    each one's row by its recipe."""
    done = {}
    for kind, future in zip(kinds, started, strict=True):
        found = future.result()
        _say(f"\n== {kind.task} {kind.name} ({depth}, beside Bazel)")
        kept = folder / kind.recipe
        if kept.exists():
            text = kept.read_text(encoding="utf-8", errors="replace")
            if text:
                print(text, end="" if text.endswith("\n") else "\n", flush=True)  # noqa: T201
        done[kind.recipe] = found
    return done


def _tier(
    bazel_kinds: Sequence[Type], depth: str, root: Path, folder: Path
) -> tuple[dict[str, Done], list[Done], int, Path]:
    """Run the by-change tier in one Bazel run, and return each Bazel type's
    row by its recipe, the row of the tests of no type, Bazel's code and the
    events.

    The types' labels come from one query (``_bazel.found``), the
    selections read with no option, since ``verify`` reads none.
    """
    dry = os.environ.get("SQ_DRY") == "yes"
    by_recipe = {kind.recipe: kind for kind in bazel_kinds}
    done: dict[str, Done] = {}
    chosen = {k.recipe: _bazel.selections(k.task, k.name, {}) for k in bazel_kinds}
    found = _found(root, chosen, by_recipe, done)
    _say(f"\n== the by-change tier ({depth}, by one Bazel run, flavour dev)")
    events = folder / f"tier-{depth}.json"
    start = time.monotonic()
    try:
        code = _bazel.tier(root, depth=depth, dry=dry, events=events)
    except KeyboardInterrupt:
        return done, [], STOPPED, events
    seconds = time.monotonic() - start
    for built in (False, True):
        kinds = {
            r: names
            for r, names in found.items()
            if {s.build_only for s in chosen[r]} == {built}
        }
        for each in _bazel.rows(events, kinds, built=built):
            done[each.type] = Done(
                by_recipe[each.type].name, each.said, each.code, seconds
            )
    typed = {label for names in found.values() for label in names}
    present = events.exists() and events.stat().st_size > 0
    chosen_here = _bazel_runs.selected(events) if present else []
    rest = [label for label in chosen_here if label not in typed]
    untyped = []
    if rest:
        (each,) = _bazel.rows(events, {UNTYPED: rest})
        untyped = [Done(UNTYPED, each.said, each.code, seconds)]
    return done, untyped, code, events


def _rows(root: Path, depth: str, folder: Path) -> tuple[list[Done], int, list[str]]:
    """Run every row of full.sh's place afresh, and return each row's
    line, full.sh's code and the rows' names."""
    here = system()
    try:
        names = _bazel.place_rows(root, here)
    except _bazel.QueryFailed as error:
        _say(str(error), error=True)
        return [Done("rows", "failed: full.sh named no row", 1)], 1, []
    _say(f"\n== every row of full.sh --place {here} ({depth}, afresh)")
    start = time.monotonic()
    try:
        code = _bazel.rows_test(root, (), place=here, depth="deep", events=folder)
    except KeyboardInterrupt:
        return [], STOPPED, names
    seconds = time.monotonic() - start
    done = []
    for name in names:
        each = _bazel.row(folder / f"{name}.json", name)
        done.append(Done(f"row {name}", each.said, each.code, seconds))
    return done, code, names


def _verify(words: _words.Words, root: Path) -> int:
    """Run ``verify local [fast | deep | sweep]`` (ruling 8 of part 7a).

    It reads no option: each one given is said to change nothing. The
    lockfile is checked first, and a stale one stops it there; one that
    passed is ``check lockfile``'s row, which is not run again.
    """
    dry = os.environ.get("SQ_DRY") == "yes"
    title = f"verify local {words.depth}"
    for name, value in _given():
        _say(f"{name}={value} changes nothing here: verify runs the whole tier")
    for name in OPTIONS:
        if name != "dry":
            os.environ.pop(f"SQ_{name.upper()}", None)
    gate: list[Done] = []
    if not dry:
        start = time.monotonic()
        code = subprocess.run(
            _just(root, "_lockfile"), cwd=root, check=False
        ).returncode
        if code != 0:
            close(title, [Done("check lockfile", f"failed (exit {code})", code)], root)
            return code
        gate = [Done("check lockfile", "passed (first)", 0, time.monotonic() - start)]
    here = system()
    chosen = [
        k
        for k in verified(root, VERIFIED)
        if k.task != "bench" and not (gate and (k.task, k.name) == LOCKFILE)
    ]
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        holes: list[str] = []
        if words.depth == "fast":
            done, code = _verify_fast(chosen, root, folder)
        elif dry:
            done, code = _verify_dry_full(chosen, root, here)
        else:
            if words.depth == "sweep":
                _verify_fast(chosen, root, folder, quiet=True)
            done, code = _verify_full(chosen, root, folder)
            if words.depth == "sweep":
                holes = _bazel.missed(
                    folder / "tier-fast.json", folder / f"{_bazel.TWINS_ROW}.json"
                )
                _bazel.say_missed(holes)
                if holes:
                    done.append(
                        Done("sweep", f"failed: {len(holes)} missed rerun(s)", 1)
                    )
    done = gate + done
    close(title, done, root)
    if dry:
        return code
    code = 1 if holes and code == 0 else code
    if code == 0:
        # The builds before the one that passed are of no more use.
        _trim(1, root)
    return code


def _verify_fast(
    chosen: Sequence[Type], root: Path, folder: Path, *, quiet: bool = False
) -> tuple[list[Done], int]:
    """``verify``'s fast: the by-change tier in one Bazel run, the plain
    pieces beside it; a type of the full tier left to ``deep``. With
    `quiet`, a sweep's first half: no plain piece runs."""
    here = system()
    dry = os.environ.get("SQ_DRY") == "yes"
    bazel_kinds = [k for k in chosen if k.bazel and here in k.systems]
    plain = [
        k for k in chosen if not (k.bazel or k.rows or k.full) and here in k.systems
    ]
    started = [] if dry or quiet else _beside(plain, "fast", root, folder)
    by_recipe, untyped, bazel_code, events = _tier(bazel_kinds, "fast", root, folder)
    if bazel_code == STOPPED:
        return [], STOPPED
    if quiet:
        return [], bazel_code
    if dry:
        would = _bazel.would_run(events)
        _say("\nWould run:" + "".join(f"\n  {label}" for label in would))
        by_recipe |= {k.recipe: _would(k, "fast", root) for k in plain}
    else:
        by_recipe |= _waited(plain, started, "fast", folder)
    done = []
    for kind in chosen:
        name = f"{kind.task} {kind.name}"
        if here not in kind.systems:
            done.append(Done(name, f"left out: not on {_words.NAMES[here]}"))
        elif kind.rows or kind.full:
            done.append(
                Done(name, "left out: the full tier's (just verify local deep)")
            )
        elif kind.recipe in by_recipe:
            done.append(replace(by_recipe[kind.recipe], name=name))
        else:
            done.append(Done(name, "failed: Bazel's run gave no row", 1))
    done += untyped
    return done, next((d.code for d in done if d.code != 0), bazel_code)


def _verify_full(
    chosen: Sequence[Type], root: Path, folder: Path
) -> tuple[list[Done], int]:
    """``verify``'s deep: every row of full.sh's place afresh, the plain
    pieces, ``build module`` and the full tier's plain types beside it."""
    here = system()
    plain = [k for k in chosen if not (k.bazel or k.rows) and here in k.systems]
    started = _beside(plain, "deep", root, folder)
    rows, rows_code, _ = _rows(root, "deep", folder)
    if rows_code == STOPPED:
        return rows, STOPPED
    by_recipe = _waited(plain, started, "deep", folder)
    done = list(rows)
    for kind in plain:
        done.append(replace(by_recipe[kind.recipe], name=f"{kind.task} {kind.name}"))
    for kind in chosen:
        if here not in kind.systems:
            done.append(
                Done(
                    f"{kind.task} {kind.name}", f"left out: not on {_words.NAMES[here]}"
                )
            )
    return done, next((d.code for d in done if d.code != 0), rows_code)


def _verify_dry_full(
    chosen: Sequence[Type], root: Path, here: str
) -> tuple[list[Done], int]:
    """``dry=yes verify local deep``: deep reruns every test, so Bazel is
    asked nothing; each row and each plain piece would run."""
    try:
        names = _bazel.place_rows(root, here)
    except _bazel.QueryFailed as error:
        _say(str(error), error=True)
        return [Done("rows", "failed: full.sh named no row", 1)], 1
    done = [
        Done(f"row {name}", "would run: every test of it, afresh") for name in names
    ]
    plain = [k for k in chosen if not (k.bazel or k.rows) and here in k.systems]
    done += [Done(f"{k.task} {k.name}", "would run") for k in plain]
    return done, 0


def _written_on_the_mac(task: str, types: Sequence[str]) -> str | None:
    """Return why ``<task> linux-vm <types>`` is refused, with its ``Fix:``
    line, when a type would write into the checkout the Mac shares; None
    when every type stays on the machine's own disks."""
    if task != "build":
        return None
    written = [name for name in types if name not in BUILT_IN_THE_MACHINE]
    if not written:
        return None
    return (
        f"build {' '.join(written)} would write Linux files into the checkout "
        f"the Mac shares: the Linux machine builds "
        f"{', '.join(BUILT_IN_THE_MACHINE)} alone.\n"
        f"Fix: just build local {' '.join(written)}"
    )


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
    if task == "clean" and words[:1] and words[0] in MACHINE_NAMES:
        return _clean_machine(words[0], words[1:], root)
    if task == "clean" and words[:1] == ["merged"]:
        return _clean_merged(words[1:], root)
    if words[:1] and words[0] in MACHINE_NAMES and task not in IN_THE_MACHINE:
        _say(
            f"{task} does not run in {MACHINE_NAMES[words[0]]}: "
            f"{', '.join(IN_THE_MACHINE)} do.\n"
            f"Fix: just {task} local ..., or one of those in {words[0]}",
            error=True,
        )
        return REFUSED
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
    if read.places == ("linux-vm",):
        if refused := _written_on_the_mac(task, read.types):
            _say(refused, error=True)
            return REFUSED
        # Imported here: it needs fcntl and SIGHUP, which Windows lacks.
        from validation import _linux_vm

        given = [f"{name}={value}" for name, value in _given()]
        dry = os.environ.get("SQ_DRY") == "yes"
        return _linux_vm.run(root, task, read.types, read.depth, options=given, dry=dry)
    if read.places == ("windows-vm",):
        # Imported here, as the Linux machine's: it needs that module.
        from validation import _windows_vm

        given = [f"{name}={value}" for name, value in _given()]
        dry = os.environ.get("SQ_DRY") == "yes"
        return _windows_vm.run(
            root, task, read.types, read.depth, options=given, dry=dry
        )
    if read.places != ("local",):
        # It needs this module's types and table, so it is imported here.
        from validation import _remote

        given = [f"{name}={value}" for name, value in _given()]
        dry = os.environ.get("SQ_DRY") == "yes"
        return _remote.run(task, read, given, kinds, root, dry=dry)
    if not proved(task, read.depth):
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
    close(" ".join([task, *words]), done, root)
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


def proved(task: str, depth: str) -> bool:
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


def toplevel() -> Path:
    """Return the working tree holding the current directory."""
    top = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return Path(top)


def cli(argv: Sequence[str]) -> int:
    """Run ``<task> <words>`` in the current working tree.

    Parameters
    ----------
    argv : sequence of str
        The task, then the words typed after it.

    Returns
    -------
    int
        ``run``'s exit code; ``STOPPED`` for a Ctrl-C no step caught.
    """
    task, *words = argv
    try:
        return run(task, words, toplevel())
    except KeyboardInterrupt:
        # A Ctrl-C no step caught, such as one in the daily clean after the
        # closing table: the shell's code, never a traceback (ADR 0065).
        return STOPPED
    except BrokenPipeError:
        # The reader went away (| head). Nothing more can be said, and the
        # interpreter's own last flush must not say it either.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return CLOSED


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
