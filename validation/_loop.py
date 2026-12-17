"""Run the day-to-day loop's stages, and stop at the first that fails.

``just loop`` runs the stages of the spec's day-to-day flow
(docs/specs/archived/build-loop.md, "The day-to-day flow"; diagram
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

A loop whose every stage passed records the content it passed, as macOS
(``_passes.record``): the working tree's key, taken once after the format
stage (the only stage that writes) and again at the end. Nothing is recorded
when the two differ (a file edited during the run), when a submodule has
working files its HEAD does not hold (the tree names its HEAD alone), nor
for a dry, failing or stopped loop.

Then the Mac drives the machines (``drive``): the Linux machine runs its
stages (``LINUX_STAGES``), then Windows (``WINDOWS_STAGES``), each recorded
for the content the Mac recorded when it passed, the first that does not
pass stopping the loop. ``just loop`` refuses to run on any system but the
Mac's: inside a machine, ``just loop --platform`` runs its stages alone.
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
    writes : bool
        It writes the working files (the formatters): the loop's key is
        taken after it.
    keyed : bool
        Its run takes the loop's key as ``key=`` (the fast checks), so it
        need not take the working tree's key again.
    """

    name: str
    run: Callable[..., int]
    where: frozenset[str]
    covers: tuple[str, ...] = ()
    what: str = ""
    writes: bool = False
    keyed: bool = False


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


def _changed(root: Path, now: str | None = None) -> list[str] | None:
    """Return the files that differ between the working tree (its key
    `now`, taken here when None) and the tree of HEAD's newest
    first-parent commit that passed on macOS, those deleted left out,
    sorted; None when no such commit is recorded (every file).

    Raises
    ------
    _passes.PassesError
        When git fails, with a ``Fix:`` line.
    """
    commit = _passes.newest_passed_ancestor(root, "macos")
    if commit is None:
        return None
    passed = _passes.commit_tree(root, commit)
    if now is None:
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


def _fast_checks(root: Path, key: str | None = None) -> int:
    """Run ruff, ty, pydoclint, rumdl and typos (``_fast-checks``) on the
    files changed since the newest macOS pass, every file when none is
    recorded; nothing when no file changed. `key` is the working tree's
    key the loop took, None to take it here."""
    try:
        files = _changed(root, key)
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
    Stage(
        "format",
        _format,
        MAC,
        what="fmt python markdown engine bazel (writes)",
        writes=True,
    ),
    Stage(
        "fast checks",
        _fast_checks,
        MAC,
        what="ruff, ty, pydoclint, rumdl and typos on the files changed since "
        "the newest macOS pass",
        keyed=True,
    ),
    _stage("compile", EVERY, _types("build", "engine")),
    _stage("C++ tests", EVERY, _types("test", "engine")),
    _stage("clang-tidy", UNIX, _types("check", "analysis", "includes", "headers")),
    _stage("module", UNIX, (), plain=_types("build", "module")),
    _stage(
        "SQL and validations",
        UNIX,
        (
            *_types("test", "sql"),
            *_types("validate", "gram", "linalg", "dist", "agg", "preprocessing"),
        ),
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


def _machine_stages(platform: str) -> tuple[Stage, ...]:
    """Return the Mac's stages that run on `platform`, in their order; never
    one that writes (the content tested is the Mac's)."""
    return tuple(s for s in MAC_STAGES if platform in s.where and not s.writes)


LINUX_STAGES = _machine_stages("linux-arm64")
"""The Linux machine's stages: engine, the analysis and the headers, the
module, sql, the validations and python."""

WINDOWS_STAGES = _machine_stages("windows-arm64")
"""The Windows machine's stages: engine and python, as GitHub's Windows."""

MACHINE_STAGES = {"linux-arm64": LINUX_STAGES, "windows-arm64": WINDOWS_STAGES}
"""Each machine's platform and its stages (``just loop --platform``)."""

MACHINE_SYSTEMS = {"linux-arm64": "linux", "windows-arm64": "windows"}
"""Each machine's platform and the system it runs on (``_command.system``)."""


def machine_words(platform: str) -> list[str]:
    """Return the words after ``just`` that run `platform`'s stages in its
    machine: ``loop --platform <platform>``."""
    return ["loop", "--platform", platform]


def run_stages(
    root: Path,
    stages: Sequence[Stage],
    *,
    dry: bool,
    after: Callable[[Stage], None] | None = None,
    key: Callable[[], str | None] | None = None,
) -> int:
    """Run `stages` in order, stopping at the first that fails.

    Parameters
    ----------
    root : Path
        The checkout.
    stages : sequence of Stage
        The stages, in order.
    dry : bool
        List the stages and what each would run, and run nothing.
    after : callable, optional
        Called with each stage that passed, before the next starts.
    key : callable, optional
        Returns the loop's key taken so far (None when none yet), handed to
        each keyed stage (``Stage.keyed``) as ``key=``.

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
            if stage.keyed and key is not None:
                code = stage.run(root, key=key())
            else:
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
        elif after is not None:
            after(stage)
    if dry:
        # A dry loop runs nothing: no log is kept, no store trimmed.
        _say(f"\n{_command.table('loop', done)}")
        return 0
    _command.close("loop", done, root)
    return code


def _dirty(root: Path) -> str | None:
    """Return why the content of `root` cannot be recorded because of its
    submodules, ending in a ``Fix:`` line, or None when it can."""
    dirty = _passes.dirty_submodules(root)
    if not dirty:
        return None
    named = ", ".join(dirty)
    return (
        f"the submodule{'s' if len(dirty) > 1 else ''} {named} "
        f"{'have' if len(dirty) > 1 else 'has'} working files "
        "its HEAD does not hold, and a pass records a submodule's HEAD alone: "
        "no pass can be recorded.\n"
        f"Fix: commit or undo the changes inside {named}, then just loop"
    )


def loop(
    root: Path, stages: Sequence[Stage], *, dry: bool, platform: str = "macos"
) -> int:
    """Run `stages` and, when every one passed, record the content they
    passed as passed on `platform` (``keyed_loop``, its code alone)."""
    return keyed_loop(root, stages, dry=dry, platform=platform)[0]


def keyed_loop(
    root: Path, stages: Sequence[Stage], *, dry: bool, platform: str = "macos"
) -> tuple[int, str | None]:
    """Run `stages` and, when every one passed, record the content they
    passed as passed on `platform`; return the code and the key recorded.

    The key, the working tree's content (``_passes.working_tree``), is taken
    after the last stage that writes (before the first stage when none does)
    and again at the end; it is recorded only when the two are the same and
    no submodule is dirty, then the record is trimmed.

    Parameters
    ----------
    root : Path
        The checkout.
    stages : sequence of Stage
        The stages, in order.
    dry : bool
        List the stages and what each would run; run and record nothing.
    platform : str
        The platform the pass is recorded for (``_passes.PLATFORMS``).

    Returns
    -------
    tuple of int and str or None
        The code: ``_command.REFUSED`` when a submodule is dirty before any
        stage runs; the failing stage's code; 1 when the content changed
        during the run, a submodule became dirty, or the record failed;
        else 0. Then the tree recorded, None when none was.
    """
    if dry:
        return run_stages(root, stages, dry=True), None
    keys: list[str] = []
    errors: list[str] = []

    def take(stage: Stage | None) -> None:
        if stage is not None and not stage.writes:
            return
        try:
            keys[:] = [_passes.working_tree(root)]
        except _passes.PassesError as error:
            errors.append(str(error))

    try:
        refused = _dirty(root)
    except _passes.PassesError as error:
        _say(str(error), error=True)
        return _command.REFUSED, None
    if refused is not None:
        _say(refused, error=True)
        return _command.REFUSED, None
    if not any(stage.writes for stage in stages):
        take(None)
    code = run_stages(
        root, stages, dry=False, after=take, key=lambda: keys[0] if keys else None
    )
    if code:
        _say("nothing recorded: a stage did not pass")
        return code, None
    try:
        if errors:
            raise _passes.PassesError(errors[0])
        refused = _dirty(root)
        if refused is not None:
            _say(f"nothing recorded: {refused}", error=True)
            return 1, None
        tree = _passes.working_tree(root)
        if [tree] != keys:
            _say(
                "nothing recorded: the working files changed during the loop "
                "(an edit, or the docs tagger), so the content that passed is "
                "not the content as it stands.\nFix: just loop, once nothing "
                "else is writing the files",
                error=True,
            )
            return 1, None
        _passes.record(root, tree, platform)
        _passes.trim(root)
    except _passes.PassesError as error:
        _say(f"nothing recorded: {error}", error=True)
        return 1, None
    _say(f"recorded: {tree} passed on {platform}")
    _say(_against_head(root, tree))
    return 0, tree


def _against_head(root: Path, tree: str) -> str:
    """Return whether the recorded `tree` is HEAD's content: a push of HEAD
    is asked of HEAD's tree, so a pass of other content does not let it
    through."""
    try:
        head = _passes.commit_tree(root, "HEAD")
    except _passes.PassesError:
        head = None
    if head == tree:
        return (
            f"{tree} is HEAD's content: HEAD can be pushed once it has passed "
            "on all three platforms"
        )
    return (
        f"HEAD differs from {tree}: the working tree holds uncommitted or "
        "formatted files, so a push of HEAD stays refused.\nFix: commit "
        "everything (git add -A, then git commit; the pre-commit hook trusts "
        "the pass), then push"
    )


MACHINES = ("linux-arm64", "windows-arm64")
"""The machines the Mac drives after its own stages, in their order: Linux,
then Windows (the spec, "Windows arm64 in every loop, after Linux"). Their
modules are imported by the functions that drive them, on the Mac alone:
``_linux_vm`` needs ``fcntl``, which Windows lacks, and this module runs
there too (``--platform windows-arm64``)."""


def _why(platform: str, code: int) -> str:
    """Return what a machine's `code` says of its run, for the platforms'
    table."""
    from validation import _linux_vm, _windows_vm

    if code == _linux_vm.MACHINE_DOWN:
        return f"failed (exit {code}): the machine was down"
    if platform == "windows-arm64" and code == _windows_vm.SSH_FAILED:
        return f"failed (exit {code}): ssh could not reach the machine"
    if code == _command.STOPPED:
        return "stopped"
    if code == _command.REFUSED:
        return f"failed (exit {code}): the machine could not run"
    return f"failed (exit {code})"


def _on_machine(root: Path, platform: str, tree: str) -> tuple[int, str]:
    """Run `platform`'s stages in its machine on the content `tree` the Mac
    keyed, and record its pass; return the code and the table's words.

    The Linux machine reads the working files live, so the key is taken
    again after it ran (and a submodule checked); Windows is carried the
    snapshot of `tree` itself, checked to be it before the run.
    """
    from validation import _linux_vm, _windows_vm

    words = machine_words(platform)
    try:
        if platform == "linux-arm64":
            code = _linux_vm.run_words(root, words, dry=False)
        else:
            snap = _windows_vm.snapshot(root)
            if _passes.commit_tree(root, snap) != tree:
                _say(
                    "nothing recorded for windows-arm64: the working files "
                    "changed since the Mac's stages passed, so the snapshot "
                    "is not the content that passed.\nFix: just loop, once "
                    "nothing else is writing the files",
                    error=True,
                )
                return 1, "failed: the working files changed"
            code = _windows_vm.run_words(root, words, dry=False, snapshot=snap)
        if code:
            return code, _why(platform, code)
        if platform == "linux-arm64":
            refused = _dirty(root)
            if refused is not None:
                _say(f"nothing recorded for {platform}: {refused}", error=True)
                return 1, "failed: a submodule changed"
            if _passes.working_tree(root) != tree:
                _say(
                    f"nothing recorded for {platform}: the working files "
                    f"changed while {platform} ran, which reads them live, so "
                    "what it passed is not the content the Mac passed.\nFix: "
                    "just loop, once nothing else is writing the files",
                    error=True,
                )
                return 1, "failed: the working files changed"
        _passes.record(root, tree, platform)
    except (_passes.PassesError, _windows_vm.CarryError) as error:
        _say(f"nothing recorded for {platform}: {error}", error=True)
        return 1, "failed: nothing recorded"
    _say(f"recorded: {tree} passed on {platform}")
    return 0, "passed"


def _dry_drive(root: Path) -> int:
    """List every platform's stages and what each machine would run; run,
    start and record nothing."""
    from validation import _linux_vm, _windows_vm

    run_stages(root, MAC_STAGES, dry=True)
    for platform in MACHINES:
        _say("")
        done = [
            _command.Done(stage.name, f"would run: {stage.what}")
            for stage in MACHINE_STAGES[platform]
        ]
        _say(_command.table(" ".join(machine_words(platform)), done))
        words = machine_words(platform)
        if platform == "linux-arm64":
            _linux_vm.run_words(root, words, dry=True)
        else:
            _windows_vm.run_words(root, words, dry=True)
    return 0


def drive(root: Path, *, dry: bool) -> int:
    """Run ``just loop``: the Mac's stages, recording macOS (``keyed_loop``),
    then the Linux machine's, then Windows', each recorded for the same
    content when it passed; stop at the first platform that did not pass.

    A Mac failure starts no machine. A machine failing, down (its 125 or
    255) or unable to run records nothing for itself, keeps the records of
    the platforms before it, and fails the loop naming every platform not
    passed, with a ``Fix:`` line (decision 2: no override). One machine runs
    at a time, under the machines' lock (``_linux_vm.lock_path``).

    Parameters
    ----------
    root : Path
        The checkout.
    dry : bool
        List every platform's stages and what each machine would run; run,
        start and record nothing.

    Returns
    -------
    int
        0 when every platform passed and was recorded; else the code of the
        first that did not (``keyed_loop``'s, the machine's, or 1 when the
        content changed while a machine ran or its record failed).
    """
    if dry:
        return _dry_drive(root)
    start = time.monotonic()
    code, tree = keyed_loop(root, MAC_STAGES, dry=False)
    done = [
        _command.Done(
            "macos",
            "passed" if not code else f"failed (exit {code})",
            code,
            time.monotonic() - start,
        )
    ]
    for platform in MACHINES:
        if code or tree is None:
            done.append(_command.Done(platform, "not run: a platform before failed"))
            continue
        _say(f"\n== {platform}: its stages in the machine")
        start = time.monotonic()
        code, said = _on_machine(root, platform, tree)
        done.append(_command.Done(platform, said, code, time.monotonic() - start))
    _say(f"\n{_command.table('loop, every platform', done)}")
    missing = [d.name for d in done if d.said != "passed"]
    if not missing:
        if tree is not None:
            _say(_against_head(root, tree))
        return 0
    _say(
        f"not passed: {', '.join(missing)}; a push stays refused until its "
        "tip passed on all three.\nFix: correct what the first of them "
        "says above (a machine down: its own Fix: line), then just loop",
        error=True,
    )
    return code or 1


def _platform(argv: Sequence[str]) -> tuple[str | None, str | None]:
    """Return the machine's platform `argv` names (None on the Mac, for no
    word), or why the words are refused, ending in a ``Fix:`` line."""
    if not argv:
        return None, None
    if argv[0] != "--platform":
        return None, (
            f"loop takes no word but --platform, and was given {' '.join(argv)}: "
            "it runs every stage on this Mac.\nFix: just loop, or just dry=yes loop"
        )
    machines = ", ".join(MACHINE_STAGES)
    if len(argv) != 2 or argv[1] not in MACHINE_STAGES:
        return None, (
            f"loop --platform takes one of {machines}, and was given "
            f"{' '.join(argv[1:]) or 'none'}.\nFix: just loop --platform "
            "linux-arm64 in the Linux machine, or just loop on the Mac"
        )
    platform = argv[1]
    here = _command.system()
    if here != MACHINE_SYSTEMS[platform]:
        return None, (
            f"loop --platform {platform} runs that machine's stages, and this "
            f"is {here}.\nFix: just loop on the Mac, which runs them in the "
            "machine"
        )
    return platform, None


def cli(argv: Sequence[str]) -> int:
    """Run ``just loop``: the Mac's stages, in the checkout holding the
    current directory; with ``--platform <platform>``, inside a machine, its
    stages alone (``MACHINE_STAGES``), and no record (the Mac writes every
    one: the Linux machine shares its checkout).

    Parameters
    ----------
    argv : sequence of str
        The words typed after ``loop``: none, or ``--platform`` and one of
        ``MACHINE_STAGES``.

    Returns
    -------
    int
        ``loop``'s code, or the machine's stages' (``run_stages``);
        ``_command.REFUSED`` for another word, a platform that is not this
        machine's, a ``dry=`` that is neither yes nor no, or tools that are
        not the locked ones; ``_command.CLOSED`` when the reader of its
        output went away.
    """
    platform, refused = _platform(argv)
    if refused is None and platform is None and _command.system() != "macos":
        refused = (
            f"just loop runs on the Mac, which drives the machines, and this is "
            f"{_command.system()}: a loop here would start a machine from "
            "inside one.\nFix: just loop on the Mac; inside a machine, just "
            "loop --platform linux-arm64 (or windows-arm64) runs its stages"
        )
    if refused is not None:
        _say(refused, error=True)
        return _command.REFUSED
    dry = os.environ.get("SQ_DRY", "no")
    if dry not in ("yes", "no"):
        _say("dry takes yes or no.\nFix: just dry=yes loop", error=True)
        return _command.REFUSED
    try:
        root = _command.toplevel()
        if not _command.proved("loop", "fast"):
            return _command.REFUSED
        if platform is not None:
            return run_stages(root, MACHINE_STAGES[platform], dry=dry == "yes")
        return drive(root, dry=dry == "yes")
    except KeyboardInterrupt:
        return _command.STOPPED
    except BrokenPipeError:
        # The reader went away (| head), as _command.cli: nothing more can
        # be said, and the interpreter's own last flush must not say it.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return _command.CLOSED


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
