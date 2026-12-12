"""Run the day-to-day loop's stages, and stop at the first that fails.

``just loop`` runs the stages of the spec's day-to-day flow
(docs/specs/build-loop.md, "The day-to-day flow"; diagram
docs/workflows/16-proposed-day-to-day.drawio) on this Mac, in order: the
formatters write, the fast checks read the files changed since the newest
macOS pass, Bazel compiles, the C++ tests run, then clang-tidy, the include
check and the headers, the module, the SQL tests and the validations, the
Python tests, and last the rest of what ``just verify local`` runs, so a pass
of every stage stands for what ``verify local`` would have passed, less the
commit messages, the attribution and the vulnerabilities, which depend on
more than the files.

Each Bazel stage is one Bazel command over its types' tests (``_bazel.found``
then ``_bazel.test``), ``--keep_going`` inside it; each other stage runs its
recipes, every one even when one failed. The first stage that fails stops
the loop: nothing after it runs, and the closing table names it and each
stage not run. ``dry=yes`` lists the stages and what each would run, and
runs nothing.
"""

import functools
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from validation import _bazel, _command, _passes

NEVER_RECORDED = ("commits", "attribution", "vulnerabilities")
"""The types of ``check`` that ``verify local`` runs and no stage does: the
commit messages and the vulnerabilities depend on more than the files, so a
pass never stands for them (the spec)."""

EVERY = frozenset({"macos", "linux-arm64", "windows-arm64"})
"""Every platform of the loop (``_passes.PLATFORMS``)."""

UNIX = frozenset({"macos", "linux-arm64"})
"""The Mac and the Linux machine: what can differ between them and is not
Windows' (GitHub's Windows runs engine and python alone)."""

MAC = frozenset({"macos"})
"""The Mac alone: the answer is the same on any machine."""


@dataclass(frozen=True)
class Stage:
    """One stage of the loop.

    Attributes
    ----------
    name : str
        Its row's name in the closing table.
    run : callable
        Runs it in the checkout given, and returns its code: 0 when it
        passed.
    where : frozenset of str
        The platforms it runs on (``_passes.PLATFORMS``).
    covers : tuple of str
        The rows of ``verify local`` it runs, ``<task> <type>`` or
        ``_command.UNTYPED``, from the same lists its run reads.
    what : str
        What it runs, as a dry loop says it.
    """

    name: str
    run: Callable[[Path], int]
    where: frozenset[str]
    covers: tuple[str, ...] = ()
    what: str = ""


class MissingError(Exception):
    """A stage names a type the justfile has no recipe for; its text ends
    with a ``Fix:`` line."""


def _say(text: str, *, error: bool = False) -> None:
    """Print `text` at once, to standard error when it is a refusal."""
    print(text, file=sys.stderr if error else sys.stdout, flush=True)


def _kind(root: Path, task: str, name: str) -> _command.Type | None:
    """Return the type `name` of `task`, or None, saying so, when it does
    not exist on this system.

    Raises
    ------
    MissingError
        When `name` is no type of `task` in `root`'s justfile.
    """
    kind = _command.types(root, task).get(name)
    if kind is None:
        msg = (
            f"{task} {name} is a type of the loop's stages and no recipe "
            f"_{task}-{name} of the justfile.\nFix: correct the stage in "
            "validation/_loop.py's MAC_STAGES, or restore the recipe"
        )
        raise MissingError(msg)
    if _command.system() not in kind.systems:
        _say(f"{task} {name}: left out, not on this system")
        return None
    return kind


def _pieces(root: Path, plain: Sequence[tuple[str, str]]) -> int:
    """Run each recipe of the types `plain`, every one, and return the first
    failure's code; a Ctrl-C (``_command.STOPPED``) stops at once."""
    code = 0
    for task, name in plain:
        kind = _kind(root, task, name)
        if kind is not None:
            done = _command.run_piece(kind, "fast", root)
            _say(f"{task} {name}: {done.said}")
            if done.code == _command.STOPPED:
                return _command.STOPPED
            code = code or done.code
    return code


def _untyped(root: Path) -> list[str]:
    """Return the by-change tier's tests that no type of ``verify`` selects
    (``verify``'s row ``_command.UNTYPED``): the module's, the SQL runner's,
    the root's, the runners'."""
    here = _command.system()
    chosen = [
        selection
        for kind in _command.verified(root, _command.VERIFIED)
        if kind.bazel and not (kind.rows or kind.full) and here in kind.systems
        for selection in _bazel.selections(kind.task, kind.name, {})
    ]
    left_out = "|".join(_bazel.LEFT_OUT)
    tier = (
        f"tests({_bazel.TIER}) except "
        f'attr(tags, "\\b({left_out})\\b", tests({_bazel.TIER}))'
    )
    return sorted(
        label
        for label, tags in _bazel.tagged(root, tier).items()
        if not set(_bazel.LEFT_OUT) & set(tags)
        and not any(s.holds(label, tags) for s in chosen)
    )


def _found(
    root: Path, bazel: Sequence[tuple[str, str]], *, untyped: bool
) -> tuple[dict[str, tuple[_bazel.Selection, ...]], dict[str, list[str]], int]:
    """Return the selections and the labels of the types `bazel` here, and
    of the tests of no type with `untyped`, and a failure's code."""
    chosen: dict[str, tuple[_bazel.Selection, ...]] = {}
    for task, name in bazel:
        if _kind(root, task, name) is not None:
            chosen[f"{task} {name}"] = _bazel.selections(task, name, {})
    try:
        found = _bazel.found(root, chosen) if chosen else {}
        if untyped and (rest := _untyped(root)):
            chosen[_command.UNTYPED] = ()
            found[_command.UNTYPED] = rest
    except _bazel.QueryFailed as error:
        _say(str(error), error=True)
        return chosen, {}, 1
    code = 0
    for named, labels in list(found.items()):
        if not labels:
            _say(str(_bazel.no_tests(named)), error=True)
            del found[named]
            code = 1
    return chosen, found, code


def _bazel_stage(
    root: Path,
    *,
    bazel: Sequence[tuple[str, str]],
    plain: Sequence[tuple[str, str]] = (),
    untyped: bool = False,
) -> int:
    """Run a stage: the recipes of the types `plain`, then the tests of the
    types `bazel` (and with `untyped` the tests of no type) in one Bazel
    command a verb, ``--keep_going``; return the first failure's code."""
    code = _pieces(root, plain)
    if code == _command.STOPPED:
        return code
    chosen, found, failed = _found(root, bazel, untyped=untyped)
    code = code or failed
    runs: dict[bool, list[str]] = {}
    for named in found:
        built = {s.build_only for s in chosen[named]} == {True}
        runs.setdefault(built, []).append(named)
    for built, names in runs.items():
        labels = sorted({label for named in names for label in found[named]})
        with tempfile.TemporaryDirectory() as scratch:
            events = Path(scratch) / "events.json"
            ran = _bazel.test(
                root,
                labels,
                build_only=built,
                flavor="dev",
                depth="fast",
                dry=False,
                events=events,
            )
            rows = _bazel.rows(events, {n: found[n] for n in names}, built=built)
        for each in rows:
            _say(f"{each.type}: {each.said}")
        # A type none of whose tests ran here fails, as in verify.
        code = code or ran or next((r.code for r in rows if r.code), 0)
    return code


def _changed(root: Path) -> list[str] | None:
    """Return the files that differ between the working tree and the tree
    of HEAD's newest first-parent commit that passed on macOS, those
    deleted left out, sorted; None when no such commit is recorded (every
    file).

    Raises
    ------
    _passes.PassesError
        When git fails, with a ``Fix:`` line.
    """
    commit = _passes.newest_passed_ancestor(root, "macos")
    if commit is None:
        return None
    passed = _passes.commit_tree(root, commit)
    now = _passes.working_tree(root)
    done = subprocess.run(
        ["git", "diff-tree", "-r", "-z", "--name-only", "--no-renames", passed, now],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        msg = (
            f"git diff-tree failed ({done.returncode}): {done.stderr.strip()}\n"
            f"Fix: check that {root} is a git checkout"
        )
        raise _passes.PassesError(msg)
    names = [name for name in done.stdout.split("\0") if name]
    return sorted(name for name in names if (root / name).is_file())


def _fast_checks(root: Path) -> int:
    """Run ruff, ty, pydoclint, rumdl and typos (``_fast-checks``) on the
    files changed since the newest macOS pass, every file when none is
    recorded; nothing when no file changed."""
    try:
        files = _changed(root)
    except _passes.PassesError as error:
        _say(str(error), error=True)
        return 1
    if files == []:
        _say("no file changed since the newest macOS pass: nothing to check")
        return 0
    if files is None:
        _say("no macOS pass is recorded on HEAD's line: every file is checked")
    command = ["just", "--justfile", str(root / "justfile"), "_fast-checks"]
    try:
        return subprocess.run(
            [*command, *(files or ())], cwd=root, check=False
        ).returncode
    except KeyboardInterrupt:
        return _command.STOPPED


def _format(root: Path) -> int:
    """Run every type of ``fmt`` this system has, which write the files."""
    names = list(_command.types(root, "fmt"))
    return _pieces(root, [("fmt", name) for name in names])


def _grouped(covers: Sequence[str]) -> str:
    """Return the rows `covers` as a dry loop says them, the types of one
    task together."""
    groups: dict[str, list[str]] = {}
    for named in covers:
        task, _, kind = named.partition(" ")
        if named == _command.UNTYPED:
            task, kind = named, ""
        groups.setdefault(task, []).append(kind)
    return ", ".join(
        " ".join([task, *(k for k in kinds if k)]) for task, kinds in groups.items()
    )


def _stage(
    name: str,
    where: frozenset[str],
    bazel: Sequence[tuple[str, str]],
    *,
    plain: Sequence[tuple[str, str]] = (),
    untyped: bool = False,
) -> Stage:
    """Return a stage of recipes `plain` and Bazel types `bazel`; what it
    covers and says are read from the same lists it runs."""
    covers = [f"{task} {kind}" for task, kind in (*plain, *bazel)]
    covers += [_command.UNTYPED] if untyped else []
    run = functools.partial(_bazel_stage, bazel=bazel, plain=plain, untyped=untyped)
    return Stage(name, run, where, tuple(covers), _grouped(covers))


def _types(task: str, *names: str) -> tuple[tuple[str, str], ...]:
    """Return the types `names` of `task`, as a stage lists them."""
    return tuple((task, name) for name in names)


MAC_STAGES: tuple[Stage, ...] = (
    Stage("format", _format, MAC, what="fmt python markdown engine bazel (writes)"),
    Stage(
        "fast checks",
        _fast_checks,
        MAC,
        what="ruff, ty, pydoclint, rumdl and typos on the files changed since "
        "the newest macOS pass",
    ),
    _stage("compile", EVERY, _types("build", "engine")),
    _stage("C++ tests", EVERY, _types("test", "engine")),
    _stage("clang-tidy", UNIX, _types("check", "analysis", "includes", "headers")),
    _stage("module", UNIX, (), plain=_types("build", "module")),
    _stage(
        "SQL and validations",
        UNIX,
        (*_types("test", "sql"), *_types("validate", "gram", "linalg")),
    ),
    _stage("Python tests", EVERY, _types("test", "python")),
    _stage(
        "the rest of the tier",
        MAC,
        (
            *_types("check", "format", "lint", "spelling", "typing", "docstrings"),
            *_types("check", "links", "libraries", "devdata", "stubs", "workflows"),
            *_types("build", "docs"),
        ),
        plain=_types("check", "lockfile", "secrets", "leftovers", "files"),
        untyped=True,
    ),
)
"""The Mac's stages, in diagram 16's order."""


def run_stages(root: Path, stages: Sequence[Stage], *, dry: bool) -> int:
    """Run `stages` in order, stopping at the first that fails.

    Parameters
    ----------
    root : Path
        The checkout.
    stages : sequence of Stage
        The stages, in order.
    dry : bool
        List the stages and what each would run, and run nothing.

    Returns
    -------
    int
        The failing stage's code, else 0.
    """
    done: list[_command.Done] = []
    failed: str | None = None
    code = 0
    for at, stage in enumerate(stages, start=1):
        if dry:
            done.append(_command.Done(stage.name, f"would run: {stage.what}"))
            continue
        if failed is not None:
            done.append(_command.Done(stage.name, f"not run: {failed} failed"))
            continue
        _say(f"\n== stage {at} of {len(stages)}: {stage.name}")
        start = time.monotonic()
        try:
            code = stage.run(root)
        except KeyboardInterrupt:
            code = _command.STOPPED
        except MissingError as error:
            _say(str(error), error=True)
            code = 1
        seconds = time.monotonic() - start
        if code == _command.STOPPED:
            said = "stopped"
        elif code:
            said = f"failed (exit {code})"
        else:
            said = "passed"
        done.append(_command.Done(stage.name, said, code, seconds))
        if code:
            failed = stage.name
    if dry:
        # A dry loop runs nothing: no log is kept, no store trimmed.
        _say(f"\n{_command.table('loop', done)}")
        return 0
    _command.close("loop", done, root)
    return code


def cli(argv: Sequence[str]) -> int:
    """Run ``just loop``: the Mac's stages, in the checkout holding the
    current directory.

    Parameters
    ----------
    argv : sequence of str
        The words typed after ``loop``: none is taken.

    Returns
    -------
    int
        ``run_stages``'s code; ``_command.REFUSED`` for a word, a ``dry=``
        that is neither yes nor no, or tools that are not the locked ones.
    """
    if argv:
        _say(
            f"loop takes no word, and was given {' '.join(argv)}: it runs every "
            "stage on this Mac.\nFix: just loop, or just dry=yes loop",
            error=True,
        )
        return _command.REFUSED
    dry = os.environ.get("SQ_DRY", "no")
    if dry not in ("yes", "no"):
        _say("dry takes yes or no.\nFix: just dry=yes loop", error=True)
        return _command.REFUSED
    try:
        root = _command.toplevel()
        if not _command.proved("loop", "fast"):
            return _command.REFUSED
        return run_stages(root, MAC_STAGES, dry=dry == "yes")
    except KeyboardInterrupt:
        return _command.STOPPED


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
