"""The benchmarks that are out of date, and the one run on request.

No check runs a benchmark (ADR 0072): ``due`` only lists, and ``run`` is what
``just bench local <name> deep`` calls after Tomas's go-ahead. A benchmark is a
page script in ``validation/benchmarks`` or a C++ program of ``engine/bench``
(``bench_<name>.cpp``) that Bazel builds on this place.

Its identity comes from Bazel's outputs (ruling 11 of part 7a's plan): a
group's is the SHA-256 of its ``:<group>_module`` archive in ``release``
(``bazel cquery``), with the groups it is built on; a C++ program's is its own
program's bytes in ``release`` (a benchmark) or ``profile`` (its profile); a
page script's is its bytes, the groups its ``GROUPS`` names, the module in
``build/module/`` it imports, and the Python it times (``src``, ``validation``
and the settings). The machine is in each. A benchmark is due when no clean
record has its identity. A script names its page and its groups in two module
constants, ``PAGE`` and ``GROUPS`` (None for every group), read here without
running the script; ``GROUPS`` is held to Bazel's manifest of the groups
(``//engine:groups``): a group it has not is refused with a ``Fix:`` line,
and a group it has whose archive Bazel does not build here leaves the script
out.

The records are one file for each benchmark, ``bench-<name>`` and
``profile-<name>``, in ``sqlearn-checks/`` of git's common directory
(``records_dir``, ``load_record``, ``save_record``). A run records its wall
time, its cores (user plus system time over the wall time, of the child), its
peak memory and the load (``uptime``) before and after. A run that ends on a
busy machine (``loaded``: not idle before it started, or the load after it
less the run's own share of it, ``_load.loaded_after``) is marked
``loaded``: it is kept, but only a clean record (``clean``) clears "due" or
gives the last numbers.
"""

import ast
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from validation import _bazel, _load

SCRIPTS = Path("validation/benchmarks")
"""Where the page scripts are, relative to the root."""

PROGRAMS = Path("engine/bench")
"""Where the sources of the C++ programs are, relative to the root."""

MODULE = Path("build/module")
"""The module ``.venv`` imports, which a page script times (``just build
local module``), relative to the root."""

MANIFEST = "//engine:groups"
"""Bazel's manifest of the groups (``engine/bazel/layering.bzl``)."""

MANIFEST_FILE = Path("engine/groups.json")
"""Where a test's copy of the checkout holds the manifest (its short path)."""

FLAVORS = ("release", "profile")
"""The flavours a benchmark's program is built in: release for the
benchmark, profile for its profile."""

RECORDS = "sqlearn-checks"
"""The records' folder, in git's common directory."""

KEPT = 20
"""How many records of one benchmark are kept, the newest."""

SETTINGS = (
    "pyproject.toml",
    "uv.lock",
    ".python-version",
    "justfile",
    ":(glob)just/*.just",
)
"""The settings a page script runs under, beside the Python it times."""

PYTHON = ("src", "validation")
"""The Python a page script times: the library, and the validation (every
helper a script imports, and the cases)."""

_KEY = "bench"
_PROFILE_KEY = "profile"

_EXPRESSION = (
    'str(target.label) + "\\t" + "\\t".join([f.path for f in target.files.to_list()])'
)
"""What ``cquery`` prints of a target: its label, then each of its files."""

_PROGRAMS_QUERY = 'kind("cc_binary", //engine/bench:all)'
_MODULES_QUERY = 'filter(":[A-Za-z0-9_]+_module$", //engine/src/...)'


class Unreadable(Exception):  # noqa: N818  (the name _queue and _profile catch)
    """What a benchmark's identity needs could not be read; its message says
    what, with a ``Fix:`` line."""


@dataclass(frozen=True)
class Due:
    """One benchmark out of date, and what its last run measured.

    Attributes
    ----------
    name : str
        The script's name, or ``bench_<name>`` for a C++ program.
    page : str
        The page it feeds (``docs/benchmarks/*.md``); empty for a program
        that prints its table and has none.
    last_seconds, last_cores, last_peak_mb : float or None
        The newest clean record's wall time, cores and peak memory; None when it
        never ran. A profile has seconds only.
    kind : str
        ``"bench"`` for a benchmark, ``"profile"`` for the profile of a C++
        program (``profile-<name>`` records).
    """

    name: str
    page: str
    last_seconds: float | None
    last_cores: float | None
    last_peak_mb: float | None
    kind: str = "bench"


@dataclass(frozen=True)
class _Benchmark:
    name: str
    page: str
    groups: tuple[str, ...] | None
    source: Path
    program: bool = False


@dataclass(frozen=True)
class Outputs:
    """What Bazel builds for the queue on this place, and where.

    Attributes
    ----------
    groups : dict of str to tuple of str
        The manifest: each group with the groups it is built on; empty when
        release was not asked.
    archives : dict of str to tuple of Path
        Each group's ``:<group>_module`` files in release; none for a group
        Bazel does not build here.
    programs : dict of str to dict of str to tuple of Path
        Each flavour asked, with each ``engine/bench`` program and its files;
        none for one Bazel does not build here.
    labels : dict of str to dict of str to str
        Each flavour, with the label of each group (by name) and program.
    """

    groups: dict[str, tuple[str, ...]]
    archives: dict[str, tuple[Path, ...]]
    programs: dict[str, dict[str, tuple[Path, ...]]]
    labels: dict[str, dict[str, str]]

    def built(self) -> set[str]:
        """Return the groups whose archive Bazel builds here."""
        return {name for name, files in self.archives.items() if files}

    def built_programs(self, flavor: str = "release") -> set[str]:
        """Return the programs Bazel builds here in `flavor`."""
        return {name for name, files in self.programs.get(flavor, {}).items() if files}


def read_manifest(path: Path) -> dict[str, tuple[str, ...]]:
    """Return the groups of Bazel's manifest at `path`, each with what it is
    built on.

    Parameters
    ----------
    path : Path
        ``//engine:groups``'s file (``groups.json``).

    Returns
    -------
    dict of str to tuple of str
        Each group's name with the names of the groups it depends on.

    Raises
    ------
    Unreadable
        The file is missing or not a manifest.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        groups = {
            str(entry["name"]): tuple(str(d) for d in entry["depends"])
            for entry in data["groups"]
        }
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Unreadable(
            f"Bazel's manifest of the groups ({path}) could not be read: {error}.\n"
            f"Fix: tools/bin/bazel build --config=release {MANIFEST}"
        ) from error
    return groups


def _bazel_output(root: Path, *argv: str) -> str:
    """Return what Bazel prints for `argv`, run in `root` with the proved Xcode."""
    try:
        done = subprocess.run(
            [_bazel.bazel(root), *argv],
            cwd=root,
            env=_bazel.environment(),
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as error:
        raise Unreadable(
            f"Bazel could not start: {error}.\nFix: just setup (it fetches Bazel)"
        ) from error
    if done.returncode != 0:
        said = done.stderr.strip().splitlines()[-5:]
        raise Unreadable(
            f"bazel {argv[0]} failed (exit {done.returncode}): "
            + " / ".join(said)
            + f"\nFix: run tools/bin/bazel {' '.join(argv[:2])} ... and fix what it"
            " says"
        )
    return done.stdout


def _label(text: str) -> str:
    """Return `text`'s label of the main repository, without ``@@``."""
    return text.removeprefix("@@").removeprefix("@")


def _query(root: Path, flavor: str, expression: str) -> dict[str, tuple[str, ...]]:
    """Return each target of `expression` in `flavor` with its files, as
    Bazel names them (relative to its execution root)."""
    printed = _bazel_output(
        root,
        "cquery",
        f"--config={flavor}",
        "--output=starlark",
        f"--starlark:expr={_EXPRESSION}",
        f"config({expression}, target)",
    )
    found: dict[str, tuple[str, ...]] = {}
    for line in printed.splitlines():
        if not line.strip():
            continue
        label, *files = line.split("\t")
        found[_label(label)] = tuple(f for f in files if f)
    return found


def outputs(root: Path, flavors: Iterable[str] = FLAVORS) -> Outputs:
    """Return what Bazel builds for the queue in `flavors`, building nothing
    but the manifest.

    Release reads the manifest (``//engine:groups``, built first: a file
    written at analysis, no compile), each group's archive and the programs;
    profile the programs alone. A target Bazel does not build here (one
    incompatible with the place) is listed with no file.

    Parameters
    ----------
    root : Path
        The checkout Bazel runs in.
    flavors : iterable of str
        Of ``FLAVORS``.

    Returns
    -------
    Outputs
        The manifest, the archives and the programs, each file a path.

    Raises
    ------
    Unreadable
        Bazel failed, or the manifest could not be read.
    """
    chosen = [f for f in FLAVORS if f in set(flavors)]
    execroot = Path(_bazel_output(root, "info", "execution_root").strip())
    groups: dict[str, tuple[str, ...]] = {}
    archives: dict[str, tuple[Path, ...]] = {}
    programs: dict[str, dict[str, tuple[Path, ...]]] = {}
    labels: dict[str, dict[str, str]] = {}
    for flavor in chosen:
        expression = _PROGRAMS_QUERY
        if flavor == "release":
            _bazel_output(root, "build", "--config=release", MANIFEST)
            expression = f"{MANIFEST} + {_MODULES_QUERY} + {_PROGRAMS_QUERY}"
        found = _query(root, flavor, expression)
        labels[flavor] = {}
        if flavor == "release":
            manifest = found.get(MANIFEST, ())
            if not manifest:
                raise Unreadable(
                    f"Bazel names no file of {MANIFEST} in release.\n"
                    f"Fix: tools/bin/bazel build --config=release {MANIFEST}"
                )
            groups = read_manifest(execroot / manifest[0])
            dirs = _dirs(execroot / manifest[0])
            for name in groups:
                label = f"//{dirs[name]}:{name}_module"
                labels[flavor][name] = label
                archives[name] = tuple(execroot / f for f in found.get(label, ()))
        programs[flavor] = {}
        for label, files in found.items():
            package, _, name = label.partition(":")
            if package == f"//{PROGRAMS.as_posix()}" and name.startswith("bench_"):
                programs[flavor][name] = tuple(execroot / f for f in files)
                labels[flavor][name] = label
    return Outputs(groups=groups, archives=archives, programs=programs, labels=labels)


def _dirs(path: Path) -> dict[str, str]:
    """Return each group of the manifest at `path` with its folder."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(e["name"]): str(e["dir"]) for e in data["groups"]}


def _constants(script: Path) -> tuple[str, tuple[str, ...] | None]:
    """Return the script's ``PAGE`` and ``GROUPS``, read without running it."""
    found: dict[str, Any] = {}
    try:
        tree = ast.parse(script.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError) as error:
        raise Unreadable(f"{script} could not be read: {error}") from error
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        elif isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id in ("PAGE", "GROUPS"):
                try:
                    found[target.id] = ast.literal_eval(value)
                except ValueError as error:
                    raise Unreadable(
                        f"{script}: {target.id} is not a literal"
                    ) from error
    page, groups = found.get("PAGE"), found.get("GROUPS", ...)
    if not isinstance(page, str):
        raise Unreadable(f"{script} names no PAGE (a string)")
    if groups is ...:
        raise Unreadable(f"{script} names no GROUPS (a tuple or None)")
    if groups is not None and not (
        isinstance(groups, tuple) and all(isinstance(g, str) for g in groups)
    ):
        raise Unreadable(f"{script}: GROUPS is not a tuple of names or None")
    return page, groups


def _benchmarks(
    root: Path,
    groups: dict[str, tuple[str, ...]],
    built: set[str] | None = None,
    programs: set[str] | None = None,
) -> list[_Benchmark]:
    """Return every benchmark here: the page scripts, then the programs.

    A script whose ``GROUPS`` names a group of the manifest (`groups`) that
    Bazel does not build here (`built`; None for every group) is left out:
    it measures nothing here (`not_built`). A group the manifest has not is
    refused, wherever it runs. A program is each ``engine/bench/bench_*.cpp``
    that Bazel builds here (`programs`; None for every one).

    Raises
    ------
    Unreadable
        A script names a group the manifest has not.
    """
    found: list[_Benchmark] = []
    here = set(groups) if built is None else built
    folder = root / SCRIPTS
    for script in sorted(folder.glob("[!_]*.py")) if folder.is_dir() else []:
        page, uses = _constants(script)
        unknown = sorted(set(uses or ()) - set(groups))
        if unknown:
            raise Unreadable(
                f"{script}: GROUPS names {', '.join(unknown)}, which Bazel's "
                f"manifest of the groups ({MANIFEST}) has not.\n"
                f"Fix: name groups of {MANIFEST}: {', '.join(sorted(groups))}"
            )
        if uses is not None and not set(uses) <= here:
            continue
        found.append(_Benchmark(script.stem, page, uses, script))
    sources = sorted((root / PROGRAMS).glob("bench_*.cpp"))
    for source in sources:
        if programs is None or source.stem in programs:
            found.append(_Benchmark(source.stem, "", None, source, program=True))
    return found


def not_built(
    root: Path, groups: dict[str, tuple[str, ...]], built: set[str] | None = None
) -> dict[str, list[str]]:
    """Return each page script left out here, with the groups Bazel does not
    build here.

    Only groups the manifest has: a group named nowhere is `_benchmarks`'
    refusal, not this.

    Parameters
    ----------
    root : Path
        The repository's working tree.
    groups : dict of str to tuple of str
        The manifest's groups (``read_manifest``).
    built : set of str, optional
        The groups Bazel builds here (``Outputs.built``); every group of the
        manifest when omitted.

    Returns
    -------
    dict of str to list of str
        The script's name, and the groups of the manifest it names that are
        not built on this place.
    """
    out: dict[str, list[str]] = {}
    here = set(groups) if built is None else built
    folder = root / SCRIPTS
    for script in sorted(folder.glob("[!_]*.py")) if folder.is_dir() else []:
        _, uses = _constants(script)
        missing = sorted((set(uses or ()) - here) & set(groups))
        if missing:
            out[script.stem] = missing
    return out


def closure(groups: dict[str, tuple[str, ...]], names: Iterable[str]) -> set[str]:
    """Return the groups `names` and every group they are built on.

    Parameters
    ----------
    groups : dict of str to tuple of str
        The manifest's groups.
    names : iterable of str
        The groups used.

    Returns
    -------
    set of str
        The names, with their dependencies, transitively.
    """
    found: set[str] = set()
    pending = list(names)
    while pending:
        name = pending.pop()
        if name in found or name not in groups:
            continue
        found.add(name)
        pending.extend(groups[name])
    return found


def machine() -> str:
    """Return the SHA-256 of the machine alone, without the tools: Python,
    platform, processor.

    What a benchmark is measured in: a linter that moves makes none due. What
    a compiler changes is in a measured program's or archive's bytes.

    Returns
    -------
    str
        The hex digest.
    """
    text = "\0".join((sys.version, platform.platform(), platform.machine()))
    return hashlib.sha256(text.encode()).hexdigest()


def _listed(pathspecs: Sequence[str], root: Path) -> list[str]:
    """Return the present files under `pathspecs`, tracked or not ignored."""
    out = subprocess.run(
        [
            "git",
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            *pathspecs,
        ],
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout
    names = {n.decode() for n in out.split(b"\0") if n}
    return sorted(n for n in names if (root / n).is_file())


def _files_digest(paths: Iterable[tuple[str, Path]]) -> str:
    """Return the SHA-256 of each named file's name, mode and bytes, sorted."""
    sha = hashlib.sha256()
    for name, path in sorted(paths):
        mode = b"x" if path.stat().st_mode & 0o111 else b"-"
        sha.update(name.encode() + b"\0" + mode + path.read_bytes() + b"\0")
    return sha.hexdigest()


def _python(root: Path) -> str:
    """Return the SHA-256 of the Python a script times, and its settings."""
    names = _listed([*PYTHON, *SETTINGS], root)
    return _files_digest((n, root / n) for n in names)


def _module(root: Path) -> str:
    """Return the SHA-256 of the module in ``build/module/``; ``no module``
    when it is not there."""
    folder = root / MODULE
    if not folder.is_dir():
        return "no module"
    files = [
        p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts
    ]
    return _files_digest((p.relative_to(folder).as_posix(), p) for p in files)


def _bytes(files: Sequence[Path]) -> str:
    """Return the SHA-256 of `files`' bytes; ``not built`` when Bazel names
    none here or one is not in its output folder yet."""
    if not files:
        return "not built"
    try:
        return _files_digest((f.name, f) for f in files)
    except OSError:
        return "not built"


def _identity(
    root: Path, item: _Benchmark, built: Outputs, python: str, flavor: str = "release"
) -> str:
    """Return the SHA-256 of what `item` measures.

    Its name and source, the machine; for a program, its own program's bytes
    in `flavor`; for a script, each group of its ``GROUPS``' closure (every
    group for None) with its archive's bytes, the module and `python`.
    """
    try:
        source = hashlib.sha256(item.source.read_bytes()).hexdigest()
    except OSError as error:
        raise Unreadable(f"{item.source} could not be read: {error}") from error
    parts = [item.name, source, machine()]
    if item.program:
        files = built.programs.get(flavor, {}).get(item.name, ())
        parts.append(f"program\0{flavor}\0{_bytes(files)}")
    else:
        chosen = (
            set(built.groups)
            if item.groups is None
            else closure(built.groups, item.groups)
        )
        parts.extend(
            f"group\0{g}\0{_bytes(built.archives.get(g, ()))}" for g in sorted(chosen)
        )
        parts.extend([f"module\0{_module(root)}", f"python\0{python}"])
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def _here(root: Path, built: Outputs) -> list[_Benchmark]:
    """Return the benchmarks Bazel builds what they measure of here."""
    return _benchmarks(root, built.groups, built.built(), built.built_programs())


def identity(root: Path, name: str, *, profile: bool = False) -> str:
    """Return the SHA-256 of what the benchmark `name` measures, from Bazel's
    outputs.

    Parameters
    ----------
    root : Path
        The repository's working tree.
    name : str
        A benchmark's name, as ``due`` lists it.
    profile : bool
        The identity of the program's profile (its program in ``profile``)
        instead of its benchmark's.

    Returns
    -------
    str
        The hex digest.

    Raises
    ------
    Unreadable
        Bazel or a script could not be read, or `name` is no benchmark here.
    """
    built = outputs(root)
    if profile:
        return profile_identity(root, built, name)
    for item in _here(root, built):
        if item.name == name:
            python = "" if item.program else _python(root)
            return _identity(root, item, built, python)
    raise Unreadable(f"no benchmark {name}: `just dry=yes bench local all` lists them")


def labels(root: Path, flavor: str, name: str | None = None) -> list[str]:
    """Return the labels to build in `flavor` before `name` is measured.

    Parameters
    ----------
    root : Path
        The repository's working tree.
    flavor : str
        Of ``FLAVORS``.
    name : str, optional
        A benchmark's name; every benchmark's when omitted.

    Returns
    -------
    list of str
        For a script in release, the manifest and the archives of its groups'
        closure; for a program, the program in each flavour; sorted, and only
        what Bazel builds here.
    """
    built = outputs(root, (flavor, "release") if flavor != "release" else (flavor,))
    chosen = [i for i in _here(root, built) if name in (None, i.name)]
    found: set[str] = set()
    for item in chosen:
        if item.program and item.name in built.built_programs(flavor):
            found.add(built.labels[flavor][item.name])
        elif not item.program and flavor == "release":
            groups = (
                set(built.groups)
                if item.groups is None
                else closure(built.groups, item.groups)
            )
            found.add(MANIFEST)
            found.update(built.labels["release"][g] for g in groups & built.built())
    return sorted(found)


def records_dir(root: Path) -> Path:
    """Return the records' directory: ``sqlearn-checks`` in git's common one.

    Parameters
    ----------
    root : Path
        The repository's working tree.

    Returns
    -------
    Path
        The directory, which may not exist yet.
    """
    common = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return (root / common).resolve() / RECORDS


def load_record(directory: Path, name: str) -> list[dict[str, Any]]:
    """Return the records `name` in `directory`, oldest first.

    Parameters
    ----------
    directory : Path
        The records' directory (``records_dir``).
    name : str
        The records' file, without ``.json`` (``bench-<name>``).

    Returns
    -------
    list of dict
        The records; none when the file is absent, unreadable or not a list
        of records with a digest: that costs a rerun, never a crash.
    """
    try:
        records = json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(records, list) or not all(
        isinstance(r, dict) and isinstance(r.get("digest"), str) for r in records
    ):
        return []
    return records


def save_record(directory: Path, name: str, record: dict[str, Any]) -> None:
    """Add `record` to the file `name` in `directory`, keeping the newest ``KEPT``.

    Written to a temporary file and moved into place, so a reader (another
    worktree's run) never sees half a file; a write that fails removes it. A
    measurement is kept whatever the tools: it skips no check.

    Parameters
    ----------
    directory : Path
        The records' directory, made when absent.
    name : str
        The records' file, without ``.json``.
    record : dict
        The record, with its ``digest``.
    """
    directory.mkdir(parents=True, exist_ok=True)
    records = [*load_record(directory, name), record][-KEPT:]
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(records, out, indent=1, sort_keys=True)
        os.replace(temporary, directory / f"{name}.json")
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _records(root: Path, name: str, key: str = _KEY) -> list[dict[str, Any]]:
    return load_record(records_dir(root), f"{key}-{name}")


def programs(root: Path) -> list[str]:
    """Return the names of the C++ benchmark programs Bazel builds here.

    Parameters
    ----------
    root : Path
        The repository's working tree.

    Returns
    -------
    list of str
        Each ``bench_<name>``, in ``due``'s order.
    """
    return programs_of(root, outputs(root, ("release",)))


def programs_of(root: Path, built: Outputs) -> list[str]:
    """Return the programs of `built` (``outputs``), as ``programs`` does."""
    return [b.name for b in _here(root, built) if b.program]


def profile_identity(root: Path, built: Outputs, name: str) -> str:
    """Return the identity of the program `name`'s profile from `built`
    (``outputs`` with profile): ``identity(root, name, profile=True)``
    without asking Bazel again.

    Raises
    ------
    Unreadable
        `name` is no program Bazel builds here, or its source is unreadable.
    """
    for item in _here(root, built):
        if item.program and item.name == name:
            return _identity(root, item, built, "", "profile")
    raise Unreadable(f"no benchmark program {name}")


def clean(record: dict[str, Any]) -> bool:
    """Return whether `record` was measured on an idle machine.

    Parameters
    ----------
    record : dict
        A benchmark record; one without ``loaded`` is clean.

    Returns
    -------
    bool
        True unless the record is marked ``loaded``.
    """
    return not record.get("loaded", False)


def _up_to_date(root: Path, labels: Sequence[str], *config: str) -> bool:
    """Return whether Bazel would run no action for `labels`: its
    ``--check_up_to_date``, which builds nothing."""
    if not labels:
        return True
    try:
        _bazel_output(root, "build", *config, "--check_up_to_date", *labels)
    except Unreadable:
        return False
    return True


def _wrapper(name: str, flavor: str) -> str:
    """Return the program `name`'s build_test target in `flavor`
    (engine/bench/BUILD.bazel): the program through the transition, asked in
    dev, without the top-level program's own runfiles."""
    return f"//{PROGRAMS.as_posix()}:{name}_in_{flavor}"


def _out_of_date(
    root: Path, built: Outputs, items: Sequence[_Benchmark]
) -> dict[str, set[str]]:
    """Return the items whose outputs Bazel would rebuild: an edit not yet
    built, whose old bytes on disk would match the last record.

    One question a flavour for every item, then one an item only when that
    fails. A script asks of its groups' archives in release, a program of
    its program in release (``bench``) and in profile (``profile``).

    Returns
    -------
    dict of str to set of str
        ``bench`` and ``profile``, each with the names out of date.
    """
    out: dict[str, set[str]] = {"bench": set(), "profile": set()}
    scripts: dict[str, list[str]] = {}
    for item in items:
        if item.program:
            continue
        groups = (
            set(built.groups)
            if item.groups is None
            else closure(built.groups, item.groups)
        )
        scripts[item.name] = sorted(
            built.labels["release"][g] for g in groups & built.built()
        )
    every = sorted({label for labels in scripts.values() for label in labels})
    if not _up_to_date(root, every, "--config=release"):
        out["bench"] |= {
            name
            for name, labels in scripts.items()
            if not _up_to_date(root, labels, "--config=release")
        }
    programs = [i.name for i in items if i.program]
    for kind, flavor in (("bench", "release"), ("profile", "profile")):
        present = [n for n in programs if n in built.built_programs(flavor)]
        if not _up_to_date(root, [_wrapper(n, flavor) for n in present]):
            out[kind] |= {
                n for n in present if not _up_to_date(root, [_wrapper(n, flavor)])
            }
    return out


def due(root: Path) -> list[Due]:
    """Return the benchmarks and profiles whose identity has no clean record.

    Runs none, and builds only the manifest. An item whose outputs Bazel
    would rebuild (an edit not yet built: ``--check_up_to_date``) is due
    whatever its bytes on disk, which are the last build's. The profiles, one
    for each C++ program, come after the benchmarks.

    Parameters
    ----------
    root : Path
        The repository's working tree.

    Returns
    -------
    list of Due
        Each out-of-date benchmark with what its newest clean record measured
        (a profile's, its seconds only).

    Raises
    ------
    Unreadable
        Bazel, the manifest or a script's constants cannot be read.
    """
    built = outputs(root)
    benchmarks = _here(root, built)
    python = _python(root)
    unbuilt = _out_of_date(root, built, benchmarks)
    out: list[Due] = []
    for item in benchmarks:
        records = [r for r in _records(root, item.name) if clean(r)]
        identity = _identity(root, item, built, "" if item.program else python)
        if item.name not in unbuilt["bench"] and any(
            r["digest"] == identity for r in records
        ):
            continue
        last = records[-1] if records else None
        out.append(
            Due(
                item.name,
                item.page,
                last["seconds"] if last else None,
                last["cores"] if last else None,
                last["peak_mb"] if last else None,
            )
        )
    for item in benchmarks:
        if not item.program:
            continue
        records = [r for r in _records(root, item.name, _PROFILE_KEY) if clean(r)]
        identity = _identity(root, item, built, "", "profile")
        if item.name not in unbuilt["profile"] and any(
            r["digest"] == identity for r in records
        ):
            continue
        out.append(
            Due(
                item.name,
                "",
                records[-1]["seconds"] if records else None,
                None,
                None,
                "profile",
            )
        )
    return out


def program(built: Outputs, name: str, flavor: str) -> Path | None:
    """Return the program `name`'s file in `flavor`, None when Bazel names none.

    Parameters
    ----------
    built : Outputs
        Bazel's outputs (``outputs``).
    name : str
        A program, ``bench_<name>``.
    flavor : str
        Of ``FLAVORS``.

    Returns
    -------
    Path or None
        Its first file: the program.
    """
    files = built.programs.get(flavor, {}).get(name, ())
    return files[0] if files else None


def stale(root: Path, built: Outputs, name: str, flavor: str = "release") -> str | None:
    """Return why the program `name` is not what its sources make, or None.

    Bazel's ``--check_up_to_date`` builds nothing: it fails when any action
    would run. It asks of the program's build_test target in `flavor`,
    ``:<name>_in_<flavor>`` (engine/bench/BUILD.bazel), in dev: the same file
    through the transition, without the top-level program's own runfiles,
    which ``--config=<flavor>`` builds beside it. A program with no file in
    Bazel's output folder was never built.
    """
    path = program(built, name, flavor)
    if path is None or not path.is_file():
        return f"it is not built in {flavor}"
    if not _up_to_date(root, [_wrapper(name, flavor)]):
        return f"{name} is out of date in {flavor}"
    return None


def _uptime() -> str:
    try:
        return subprocess.run(
            ["uptime"], capture_output=True, text=True, check=False
        ).stdout.strip()
    except OSError:
        return "unknown"


@dataclass(frozen=True)
class Measured:
    """What one timed child run showed.

    Attributes
    ----------
    returncode : int
        The child's exit code.
    wall : float
        Its wall time, in seconds.
    cores : float
        User plus system time over the wall time.
    peak_mb : float
        Its peak memory, in MB.
    before, after : str
        The load (``uptime``) before and after the run.
    idle_before : bool
        Whether the machine was idle just before the run started.
    """

    returncode: int
    wall: float
    cores: float
    peak_mb: float
    before: str
    after: str
    idle_before: bool


def measure(argv: Sequence[str], cwd: Path) -> Measured:
    """Run `argv` in `cwd` and time it: the one measuring block of every record.

    Parameters
    ----------
    argv : sequence of str
        The command.
    cwd : Path
        Its working directory.

    Returns
    -------
    Measured
        Its exit code, wall time, cores, peak memory and the load around it.

    Raises
    ------
    OSError
        The command did not start.
    """
    idle_before = _load.idle()
    before = _uptime()
    start = time.perf_counter()
    child = subprocess.Popen(argv, cwd=cwd)
    _, status, usage = os.wait4(child.pid, 0)
    wall = time.perf_counter() - start
    child.returncode = os.waitstatus_to_exitcode(status)
    return Measured(
        returncode=child.returncode,
        wall=wall,
        cores=(usage.ru_utime + usage.ru_stime) / wall,
        peak_mb=usage.ru_maxrss / (1024 * 1024 if sys.platform == "darwin" else 1024),
        before=before,
        after=_uptime(),
        idle_before=idle_before,
    )


def loaded(measured: Measured) -> bool:
    """Return whether a run was measured on a busy machine.

    Parameters
    ----------
    measured : Measured
        The run.

    Returns
    -------
    bool
        True when the machine was not idle before it started, or the load
        after it, less its own share (``_load.loaded_after``), is not idle.
    """
    return not measured.idle_before or _load.loaded_after(measured.cores, measured.wall)


def run(root: Path, name: str) -> int:
    """Run the benchmark `name`, record it when it succeeds, return its exit code.

    Parameters
    ----------
    root : Path
        The repository's working tree, with what `name` measures built
        (``just bench local <name>`` builds it first: ``labels``).
    name : str
        A benchmark's name, as ``due`` lists it.

    Returns
    -------
    int
        The benchmark's exit code; 2 when `name` is no benchmark; 1 when it
        is a C++ program Bazel would rebuild, or has not built (it is never
        built here), or a script of a group not built here.

    Raises
    ------
    Unreadable
        Bazel, the manifest or a script's constants cannot be read.
    """
    built = outputs(root, ("release",))
    chosen = [b for b in _here(root, built) if b.name == name]
    if not chosen:
        missing = not_built(root, built.groups, built.built()).get(name)
        if missing:
            print(  # noqa: T201
                f"{name}: not built on this platform: its group "
                f"{', '.join(missing)} is in {MANIFEST}, and Bazel does not "
                "build it here.\n"
                "Fix: run it on a platform that builds that group."
            )
            return 1
        print(f"no benchmark {name}: `just dry=yes bench local all` lists them")  # noqa: T201
        return 2
    item = chosen[0]
    argv: tuple[str, ...]
    if item.program:
        why = stale(root, built, name)
        if why is not None:
            print(  # noqa: T201
                f"{name}: not run, {why}.\n"
                f"Fix: just bench local {name} deep (it builds the program first)"
            )
            return 1
        argv = (str(program(built, name, "release")),)
    else:
        argv = (sys.executable, "-m", f"validation.benchmarks.{item.name}")
    identity = _identity(root, item, built, "" if item.program else _python(root))
    try:
        measured = measure(argv, root)
    except OSError as error:
        print(f"{name} did not start: {error}")  # noqa: T201
        return 127
    if measured.returncode != 0:
        return measured.returncode
    record = {
        "digest": identity,
        "config": name,
        "files": {},
        "seconds": measured.wall,
        "cores": measured.cores,
        "peak_mb": measured.peak_mb,
        "uptime_before": measured.before,
        "uptime_after": measured.after,
        "loaded": loaded(measured),
    }
    save_record(records_dir(root), f"{_KEY}-{name}", record)
    return 0


def _line(item: Due) -> str:
    if item.kind == "profile":
        if item.last_seconds is None:
            return f"profile {item.name}  never run"
        return f"profile {item.name}  last {item.last_seconds:.1f} s"
    page = item.page or "no page"
    if item.last_seconds is None:
        return f"{item.name}  ({page})  never run"
    return (
        f"{item.name}  ({page})  last {item.last_seconds:.1f} s, "
        f"{item.last_cores:.1f} cores, {item.last_peak_mb:.0f} MB"
    )


def cli(argv: Sequence[str]) -> int:
    """Parse ``due``, ``run <name>`` or ``labels <flavor> [<name>]`` and act
    in the current directory."""
    root = Path.cwd()
    try:
        if argv[:1] == ["due"] and len(argv) == 1:
            listed = due(root)
            for item in listed:
                print(_line(item))  # noqa: T201
            if not listed:
                print("no benchmark is due")  # noqa: T201
            return 0
        if argv[:1] == ["run"] and len(argv) == 2:
            return run(root, argv[1])
        if argv[:1] == ["labels"] and len(argv) in (2, 3) and argv[1] in FLAVORS:
            for label in labels(root, argv[1], argv[2] if len(argv) == 3 else None):
                print(label)  # noqa: T201
            return 0
    except Unreadable as error:
        print(f"benchmarks: {error}", file=sys.stderr)  # noqa: T201
        return 1
    print(  # noqa: T201
        "usage: python -m validation._bench due | run <name> | "
        "labels release|profile [<name>]"
    )
    return 2


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
