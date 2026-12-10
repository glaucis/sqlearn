"""The proof that the tools are the locked ones (``python -m validation._tools``).

``tools/fetch.sh`` installs what ``tools/pixi.lock`` and ``tools/checksums.txt``
name (ADR 0084). pixi does not look at a file again once it is there, so
:func:`problems` does:

- each package the lock names for this machine is installed with the lock's
  SHA-256, and no other is;
- each file of each package has the SHA-256 its record has, and nothing else
  lies in the environment;
- each link stays inside, and leads to the file whose SHA-256 its record has, or,
  where the record has none that proves it (a folder, or a file of another
  package, as ``clang`` itself is), where ``tools/links.txt`` says;
- each program of the environment's ``bin`` can run, and the environment was
  installed in this folder: pixi writes the folder's path into files, so a copied
  checkout's tools are the first one's;
- pixi, gitleaks, Bazel and buildifier have the SHA-256 ``checksums.txt``
  gives their programs (Bazel's and buildifier's are their release binaries
  themselves, no archive);
- ``tools/bin`` holds the chosen links alone, each leading where the fetch led
  it, to a program that can run;
- on macOS, the Xcode xcrun takes (``DEVELOPER_DIR``, else xcode-select's) is of
  a build ``tools/expected.toml`` accepts: no lock holds it, and it compiles what
  ships.

It finds a tool that was replaced, damaged or half installed, and one that
another put first. It is no defence against whoever can write to the checkout:
they can change a package's record, or this file. ``tools/commitlint`` and the
files the proof reads are the repository's own: git shows a change to them.

A file is hashed again only when its size, its times or its inode moved since it
was last hashed and found right (:data:`REMEMBERED`); ``deep`` hashes every one.
It imports the standard library alone: it runs before the project's environment
exists.
"""

import contextlib
import functools
import hashlib
import json
import os
import platform
import plistlib
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

LINKED = (
    "cmake",
    "ctest",
    "ninja",
    "ccache",
    "actionlint",
    "zizmor",
    "include-what-you-use",
    "iwyu_tool.py",
)
"""The tools of the environment ``tools/bin`` links to, as the fetch does."""

ARCHIVES = {
    "osx-arm64": ("pixi-aarch64-apple-darwin.tar.gz", "darwin_arm64.tar.gz"),
    "linux-64": ("pixi-x86_64-unknown-linux-musl.tar.gz", "linux_x64.tar.gz"),
    "linux-aarch64": ("pixi-aarch64-unknown-linux-musl.tar.gz", "linux_arm64.tar.gz"),
}
"""Each place's pixi archive, and how its gitleaks archive's name ends."""

BAZEL = {
    "osx-arm64": "darwin-arm64",
    "linux-64": "linux-x86_64",
    "linux-aarch64": "linux-arm64",
}
"""How each place's Bazel release binary's name ends: the binary is the program,
pinned as it is served."""

BUILDIFIER = {
    "osx-arm64": "darwin-arm64",
    "linux-64": "linux-amd64",
    "linux-aarch64": "linux-arm64",
}
"""How each place's buildifier release binary's name ends (``buildifier-<x>``):
the binary is the program, pinned as it is served."""

PROGRAMS = ("pixi", "gitleaks", "bazel", "buildifier")
"""The programs of ``tools/.pixi-bin``: pixi, which the fetch runs, then those
``tools/bin`` links to."""

ENVIRONMENT = "tools/.pixi/envs/default"
"""Where pixi installs, in the checkout."""

REMEMBERED = ".sq-proved.json"
"""The file under ``tools/.pixi`` with each file's size, times, inode and SHA-256
when it was found right."""

SETTLED = 2
"""How old a file is, in seconds, before it is remembered: one changed in the
same instant could have the same times."""

SHOWN = 20
"""How many problems are named; the rest are counted."""

_PIXIS_OWN = frozenset(
    {"CACHEDIR.TAG"}
    | {
        f"conda-meta/{name}"
        for name in (
            ".pixi-environment-fingerprint",
            "history",
            "pixi",
            "pixi_env_prefix",
        )
    }
)
"""What pixi writes in an environment beside its packages' files."""

NOT_RUN = frozenset({"bin/commitlint.cmd", "bin/ksu"})
"""What lies in the environment's ``bin`` and cannot run, as its package has it."""

_EMPTY = hashlib.sha256(b"").hexdigest()
"""An empty file's SHA-256, and what pixi's record has for a link that led to
nothing when its package was made: it proves nothing."""

_NO_TOOLS = "No tools are locked for this machine"
"""What is said where the fetch would refuse too."""

EXPECTED = "tools/expected.toml"
"""What no lock holds, written down: on macOS, the Xcode builds accepted."""

_REPOSITORY = (
    "tools/commitlint",
    "tools/pixi.lock",
    "tools/checksums.txt",
    "tools/links.txt",
    EXPECTED,
)
"""The repository's own files, whose faults no fetch repairs."""

_XCODE = ("Xcode ", "No Xcode ")
"""How an Xcode's problem begins: its fix is its own."""

_OLD = 3600
"""How old what a killed look left must be, in seconds, before it goes."""

_RUN = secrets.token_hex(16)
"""What names this process: tools that are not the locked ones are its alone."""

_SHA256 = re.compile(r"[0-9a-f]{64}")


def place() -> str | None:
    """Return this machine's platform as pixi names it, None when no tools are
    locked for it."""
    return {
        ("darwin", "arm64"): "osx-arm64",
        ("linux", "x86_64"): "linux-64",
        ("linux", "aarch64"): "linux-aarch64",
    }.get((sys.platform, platform.machine()))


class _UnreadableError(Exception):
    """A file the proof reads is missing or is not what it should be."""


def _read(path: Path) -> str:
    """Return a regular file's text; a pipe would never end."""
    if not stat.S_ISREG(path.stat().st_mode):
        raise OSError(f"{path} is no file")
    return path.read_text(encoding="utf-8")


def _text(root: Path, name: str) -> str:
    """Return the text of one of the repository's files."""
    try:
        return _read(root / name)
    except (OSError, UnicodeDecodeError) as error:
        raise _UnreadableError(f"{name} could not be read: {error}") from error


def _sections(text: str) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Read the lock: the packages of each place, and each package's SHA-256.

    Line by line, and a line of the environments that is not known is refused: one
    skipped could hide a package.
    """
    places: dict[str, list[str]] = {}
    digests: dict[str, str] = {}
    part = where = url = ""
    read: list[str] = []
    for number, line in enumerate(text.split("\n"), 1):
        wrong = _UnreadableError(f"tools/pixi.lock:{number} is not understood: {line}")
        if line and not line.startswith((" ", "-")):
            part, where, url = line, "", ""
            sections = ("version: 7", "platforms:", "environments:", "packages:")
            if line not in sections or line in read:
                raise wrong
            read.append(line)
        elif line.startswith("-") and part not in ("platforms:", "packages:"):
            raise wrong
        elif part == "environments:" and line:
            if re.fullmatch(r"      [a-z0-9-]+:", line):
                where = line.strip(" :")
                if where in places:
                    raise wrong
                places[where] = []
            elif where and line.startswith("      - conda: "):
                places[where].append(line.removeprefix("      - conda: "))
            elif where or line not in (
                "  default:",
                "    channels:",
                "    - url: https://conda.anaconda.org/conda-forge/",
                "    packages:",
            ):
                raise wrong
        elif part == "packages:" and line.startswith("-"):
            url = line.removeprefix("- conda: ")
            if url == line or url in digests:
                raise wrong
            digests[url] = ""
        elif part == "packages:" and line.startswith("  sha256:"):
            found = re.fullmatch(r"  sha256: ([0-9a-f]{64})", line)
            if found is None or not url or digests[url]:
                raise wrong
            digests[url] = found[1]
    if "version: 7" not in read:
        raise _UnreadableError("tools/pixi.lock is not of version 7")
    return places, digests


def _locked(root: Path, where: str) -> dict[str, str]:
    """Return each package the lock names for a place: its URL and SHA-256."""
    name = "tools/pixi.lock"
    places, digests = _sections(_text(root, name))
    if not places.get(where):
        raise _UnreadableError(f"{name} locks nothing for {where}")
    found: dict[str, str] = {}
    for url in places[where]:
        if not digests.get(url) or url in found:
            raise _UnreadableError(f"{name} has no SHA-256 of {url}, or has it twice")
        found[url] = digests[url]
    return found


def _programs(root: Path, where: str) -> dict[str, str]:
    """Return the SHA-256 of pixi's, gitleaks', Bazel's and buildifier's
    programs for a place."""
    name = "tools/checksums.txt"
    pixi, gitleaks = ARCHIVES[where]
    found: dict[str, str] = {}
    for line in _text(root, name).splitlines():
        digest, _, rest = line.partition("  ")
        if rest.startswith("https://"):
            served = rest.rsplit("/", 1)[-1]
            if served.startswith(("pixi-", "gitleaks_")):
                # An archive's address: its program's line follows.
                continue
            if served.startswith("buildifier-"):
                program = "buildifier"
                mine = served == f"buildifier-{BUILDIFIER[where]}"
            elif served.startswith("bazel-"):
                program = "bazel"
                mine = served.endswith(f"-{BAZEL[where]}")
            else:
                raise _UnreadableError(
                    f"{name} has an address of no program it knows: {rest}\n"
                    "Fix: name its program in validation/_tools.py's _programs, "
                    "or take the line out"
                )
        else:
            archive, _, program = rest.partition(":")
            mine = (program == "pixi" and archive == pixi) or (
                program == "gitleaks"
                and archive.startswith("gitleaks_")
                and archive.endswith(f"_{gitleaks}")
            )
        if not mine:
            continue
        if not _SHA256.fullmatch(digest) or program in found:
            raise _UnreadableError(f"{name} has a line it cannot have: {line}")
        found[program] = digest
    for program in PROGRAMS:
        if program not in found:
            raise _UnreadableError(f"{name} has no SHA-256 of {program} for {where}")
    return found


def _listed(root: Path, where: str) -> dict[str, str]:
    """Return where ``tools/links.txt`` says a place's links lead."""
    name = "tools/links.txt"
    found: dict[str, str] = {}
    for line in _text(root, name).splitlines():
        words = line.split(" ")
        if len(words) != 3 or words[0] not in ARCHIVES:
            raise _UnreadableError(f"{name} has a line it cannot have: {line}")
        if words[0] != where:
            continue
        if words[1] in found:
            raise _UnreadableError(f"{name} has {words[1]} twice for {where}")
        found[words[1]] = words[2]
    return found


def _accepted(root: Path) -> list[str]:
    """Return the Xcode builds ``tools/expected.toml`` accepts."""
    try:
        builds = tomllib.loads(_text(root, EXPECTED))["xcode"]["builds"]
    except (tomllib.TOMLDecodeError, KeyError, TypeError) as error:
        raise _UnreadableError(f"{EXPECTED} is not understood: {error!r}") from error
    if (
        not isinstance(builds, list)
        or not builds
        or not all(isinstance(b, str) and b for b in builds)
    ):
        raise _UnreadableError(f"{EXPECTED}'s xcode.builds is no list of builds")
    return builds


def _developer() -> Path | None:
    """Return the developer folder xcrun takes: ``DEVELOPER_DIR``, else the one
    xcode-select chose."""
    named = os.environ.get("DEVELOPER_DIR", "")
    if not named:
        try:
            done = subprocess.run(
                ["xcode-select", "--print-path"],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        named = done.stdout.strip() if done.returncode == 0 else ""
    if not named:
        return None
    folder = Path(named)
    # xcrun takes an Xcode's .app too.
    return folder / "Contents" / "Developer" if folder.suffix == ".app" else folder


def _xcode_problems(root: Path) -> list[str]:
    """Return the Xcode in use, unless it is of a build tools/expected.toml
    accepts."""
    builds = _accepted(root)
    folder = _developer()
    build = None
    if folder is not None:
        with (
            contextlib.suppress(OSError, plistlib.InvalidFileException, ValueError),
            (folder.parent / "version.plist").open("rb") as handle,
        ):
            build = plistlib.load(handle).get("ProductBuildVersion")
    accepts = f"{EXPECTED} accepts {', '.join(builds)}"
    accepts += " alone" if len(builds) == 1 else ""
    if not isinstance(build, str) or not build:
        where = (
            "xcode-select names no developer folder"
            if folder is None
            else f"{folder} has no version.plist beside it"
        )
        return [f"No Xcode is in use ({where}), and {accepts}"]
    if build in builds:
        return []
    return [f"Xcode {build} is in use ({folder}), and {accepts}"]


def _xcode_fix(xcode: Sequence[str]) -> None:
    """Print the ``Fix:`` line of the Xcode problems `xcode`, if any."""
    if any(p.startswith("No Xcode ") for p in xcode):
        print(  # noqa: T201
            "Fix: install an Xcode of an accepted build, then sudo xcode-select "
            "--switch /Applications/<its name>.app (or set DEVELOPER_DIR)",
            file=sys.stderr,
        )
    elif xcode:
        print(  # noqa: T201
            "Fix: use an accepted Xcode (DEVELOPER_DIR, or sudo xcode-select "
            f"--switch); to accept this one, add its build to {EXPECTED}'s builds",
            file=sys.stderr,
        )


def developer_dir() -> str | None:
    """Return the developer folder of the Xcode the proof accepts, for Bazel.

    ``just`` hands it to every Bazel command it starts as ``DEVELOPER_DIR``,
    so an ``xcode-select`` to another Xcode changes nothing it builds.

    Returns
    -------
    str or None
        The folder, as ``DEVELOPER_DIR`` or xcode-select names it; None off
        macOS, or when the Xcode in use is not one ``tools/expected.toml``
        accepts (the proof then refuses the command first, and
        ``python -m validation._tools developer`` refuses full.sh).
    """
    if sys.platform != "darwin":
        return None
    try:
        if _xcode_problems(_checkout()):
            return None
    except _UnreadableError:
        return None
    folder = _developer()
    return None if folder is None else str(folder)


def identity(root: Path) -> str:
    """Return what tools the repository asks for on this machine.

    Parameters
    ----------
    root : Path
        The checkout.

    Returns
    -------
    str
        A SHA-256 over this place's packages and programs, the same whether
        they are installed or not, and whatever other places lock; a fixed
        text where no tools are locked.

    Raises
    ------
    ValueError
        When the lock or the checksums cannot be read.
    """
    where = place()
    if where is None:
        return "no tools are locked for this machine"
    try:
        named = {
            "tools/commitlint": hashlib.sha256(
                _text(root, "tools/commitlint").encode()
            ).hexdigest(),
            **_locked(root, where),
            **_programs(root, where),
            **{f"link {path}": to for path, to in _listed(root, where).items()},
        }
        if where == "osx-arm64":
            named["xcode"] = " ".join(sorted(_accepted(root)))
    except _UnreadableError as error:
        raise ValueError(str(error)) from error
    lines = [where, *(f"{name} {digest}" for name, digest in sorted(named.items()))]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def _own() -> Path:
    """Return the checkout, or the copy of one's files, that holds this file."""
    return Path(__file__).resolve().parents[1]


def _checkout() -> Path:
    """Return the checkout whose tools are used: ``SQ_TOOLS``'s, else this one."""
    tools = os.environ.get("SQ_TOOLS", "")
    return Path(tools).parent.parent if os.path.isabs(tools) else _own()


def token() -> str:
    """Return what ``SQ_PROVED`` says once the tools were proved: which tools, of
    which lock. Left in a shell, it proves no others.

    Returns
    -------
    str
        Empty when the lock cannot be read, which nothing ever says.
    """
    root = _checkout()
    try:
        return f"{root / 'tools' / 'bin'} {identity(root)}"
    except ValueError:
        return ""


def proved() -> bool:
    """Return whether the command around this one proved these tools."""
    said = token()
    return bool(said) and os.environ.get("SQ_PROVED") == said


def in_use() -> str:
    """Return what tools the checks run with, as the place they run in names them.

    Returns
    -------
    str
        The lock's identity (:func:`identity`), when the tools the ``PATH`` finds
        are the locked ones, and a command proved them or they hold when looked at
        here; where none are locked, a fixed text. Else a text of this process
        alone, which nothing recorded by another has: :func:`trusted` is then
        False.
    """
    others = f"not the locked tools {_RUN}"
    root = _checkout()
    try:
        found = identity(root)
    except ValueError:
        return others
    if place() is None:
        return found
    if not _first(root) or not (proved() or _hold(root, found)):
        return others
    return found


def trusted() -> bool:
    """Return whether what passed may be recorded: the tools are still the locked
    ones, looked at again now that it ran.

    Returns
    -------
    bool
        Always, where no tools are locked.
    """
    if place() is None:
        return True
    return not in_use().startswith("not ") and not problems(_checkout())


def _folder() -> Path | None:
    """Return the folder of tools ``SQ_TOOLS`` names, None unless it is a
    checkout's own ``tools/bin``, by its whole path."""
    named = Path(os.environ.get("SQ_TOOLS", ""))
    return (
        named if named.is_absolute() and named.parts[-2:] == ("tools", "bin") else None
    )


def _first(root: Path) -> bool:
    """Return whether what a check finds by name is what the proof looks at: each
    chosen tool first on the ``PATH``, and LLVM where it is locked."""
    folder = _folder()
    if folder is None:
        return False
    llvm = os.environ.get("SQ_LLVM_ROOT")
    if llvm and Path(llvm) != root / ENVIRONMENT:
        return False
    return all(
        shutil.which(name) == str(folder / name)
        for name in (*LINKED, *PROGRAMS[1:], "commitlint")
    )


@functools.lru_cache
def _hold(root: Path, found: str) -> bool:
    """Return whether the tools are those of the lock `found`, looked at once: what
    is recorded is looked at again."""
    return not problems(root) and not _lent(root, _own())


def _lent(root: Path, own: Path) -> list[str]:
    """Return how the files here lock other tools than those of the checkout that
    lends its own."""
    found = []
    for name in _REPOSITORY:
        here = own / name
        if root.resolve() != own.resolve() and here.is_file():
            there = root / name
            if not there.is_file() or here.read_bytes() != there.read_bytes():
                found.append(f"{name} is not the one that {root}'s tools are of")
    return found


def _digest(path: Path) -> str:
    """Return the SHA-256 of a file's bytes."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


@dataclass
class _Entry:
    """One path a package's record lists."""

    package: str
    """The package's name."""
    kind: str
    """``hardlink`` or ``softlink``."""
    original: str
    """The SHA-256 in the package; a link's is the file's it leads to."""
    installed: str
    """The SHA-256 once pixi wrote the environment's path into it."""


@dataclass
class _Proof:
    """One look at an environment."""

    env: Path
    deep: bool
    links: dict[str, str] | None = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    entries: dict[str, _Entry] = field(default_factory=dict)
    read: set[str] = field(default_factory=set)
    known: dict[str, list[Any]] = field(default_factory=dict)
    proved: dict[str, list[Any]] = field(default_factory=dict)

    def records(self, locked: dict[str, str]) -> None:
        """Read each package's record, and hold it against the lock."""
        wanted = dict(locked)
        meta = self.env / "conda-meta"
        for name in sorted(os.listdir(meta)):
            if not name.endswith(".json"):
                continue
            path = meta / name
            self.read.add(f"conda-meta/{name}")
            try:
                if path.is_symlink():
                    raise ValueError("it is a link")
                record = json.loads(_read(path))
                url, digest = record["url"], record["sha256"]
                if not isinstance(url, str) or not isinstance(digest, str):
                    raise TypeError("its address or its SHA-256 is no text")
                for entry in record["paths_data"]["paths"]:
                    self._entry(str(record["name"]), entry)
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                RecursionError,
            ) as error:
                self.problems.append(
                    f"{ENVIRONMENT}/conda-meta/{name} is no package's record "
                    f"({type(error).__name__}: {error})"
                )
                continue
            if url not in wanted:
                self.problems.append(
                    f"{path.stem} is installed, and tools/pixi.lock does not name it"
                )
            elif wanted.pop(url) != digest:
                self.problems.append(
                    f"{path.stem} is installed with another SHA-256 than "
                    "tools/pixi.lock has"
                )
        here = os.path.realpath(meta)
        try:
            prefix = _read(meta / "pixi_env_prefix").strip()
        except (OSError, ValueError):
            prefix = ""
        if prefix != here:
            self.problems.append(
                f"{ENVIRONMENT} was installed in another folder "
                f"({prefix or 'it does not say which'}): its files name that one's"
            )
        self.problems += [
            f"{url.rsplit('/', 1)[-1]} is in tools/pixi.lock and is not installed"
            for url in wanted
        ]

    def _entry(self, package: str, entry: dict[str, Any]) -> None:
        """Note one path of a record, or the problem with it."""
        path = entry["_path"]
        parts = Path(path).parts
        if not parts or Path(path).is_absolute() or ".." in parts:
            raise ValueError(f"it lists the path {path!r}")
        kind = entry["path_type"]
        original = entry.get("sha256") or ""
        installed = entry.get("sha256_in_prefix") or original
        if kind not in ("hardlink", "softlink") or not (
            _SHA256.fullmatch(original) and _SHA256.fullmatch(installed)
        ):
            self.problems.append(
                f"{ENVIRONMENT}/{path}: {package}'s record has no SHA-256 of it, or "
                f"a kind that is not known ({kind})"
            )
            return
        if path in self.entries:
            self.problems.append(
                f"{ENVIRONMENT}/{path} is in two packages, {package} and "
                f"{self.entries[path].package}"
            )
        self.entries[path] = _Entry(package, kind, original, installed)

    def files(self) -> None:
        """Hold each path of the environment against its record."""
        inside = os.path.realpath(self.env)
        seen: set[str] = set()
        for path, found in self._walk(str(self.env), ""):
            entry = self.entries.get(path)
            if entry is None:
                owned = path in _PIXIS_OWN and not found.is_symlink()
                if not owned and path not in self.read and not _finders(found):
                    self.problems.append(f"{ENVIRONMENT}/{path} is no package's")
                continue
            seen.add(path)
            if (entry.kind == "softlink") != found.is_symlink():
                self._wrong(path, entry, "is a link and should be a file")
            elif entry.kind == "softlink":
                self._link(path, entry, found.path, inside)
            elif not found.is_file(follow_symlinks=False):
                self._wrong(path, entry, "is no file")
            else:
                self._file(path, entry, found)
        for path, entry in self.entries.items():
            if path not in seen:
                self._wrong(path, entry, "is missing")
        self.problems += [
            f"tools/links.txt has {path}, which is no package's link"
            for path in self.links or {}
            if path not in self.entries or self.entries[path].kind != "softlink"
        ]

    def _wrong(self, path: str, entry: _Entry, why: str) -> None:
        """Note a problem with a package's path."""
        if entry.kind == "softlink" and "should be" in why:
            why = "is a file and should be a link"
        self.problems.append(f"{ENVIRONMENT}/{path} ({entry.package}) {why}")

    def _walk(self, folder: str, under: str) -> Iterator[tuple[str, os.DirEntry[str]]]:
        """Yield each file and link below a folder, following no link."""
        with os.scandir(folder) as entries:
            for entry in entries:
                path = f"{under}{entry.name}"
                if entry.is_dir(follow_symlinks=False) and path not in self.entries:
                    yield from self._walk(entry.path, f"{path}/")
                else:
                    yield path, entry

    def _link(self, path: str, entry: _Entry, at: str, inside: str) -> None:
        """Hold a link against the file it led to in its package."""
        target = os.path.realpath(at)
        if not target.startswith(inside + os.sep) or self._leaves(path, inside):
            self._wrong(path, entry, f"leads out of the environment, to {target}")
        elif not os.path.exists(target):
            self._wrong(path, entry, "leads to nothing")
        elif self.links is not None and (
            path in self.links or self._unproved(path, at, inside)
        ):
            to = os.readlink(at)
            if self.links.get(path) != to:
                self._wrong(
                    path, entry, f"leads to {to}, as tools/links.txt does not say"
                )

    @staticmethod
    def _leaves(path: str, inside: str) -> bool:
        """Return whether a link goes out at any step of its way, or by a whole
        path: a folder outside may lead back in today and elsewhere tomorrow."""
        todo = path.split("/")[::-1]
        at: list[str] = []
        hops = 0
        while todo:
            part = todo.pop()
            if part == ".." and not at:
                return True
            if part == "..":
                at.pop()
            elif part not in ("", "."):
                here = os.path.join(inside, *at, part)
                if not os.path.islink(here):
                    at.append(part)
                    continue
                to = os.readlink(here)
                hops += 1
                if os.path.isabs(to) or hops > 40:
                    return True
                todo += to.split("/")[::-1]
        return False

    def _unproved(self, path: str, at: str, inside: str) -> bool:
        """Return whether a link's record cannot say where it leads: only the
        SHA-256 of the file it leads to, as its own package has it, can."""
        held = self.entries.get(os.path.relpath(os.path.realpath(at), inside))
        mine = self.entries[path].original
        return mine == _EMPTY or held is None or held.original != mine

    def unproved(self) -> dict[str, str]:
        """Return each link whose record cannot say where it leads, and where it
        does."""
        inside = os.path.realpath(self.env)
        return {
            path: os.readlink(self.env / path)
            for path, entry in sorted(self.entries.items())
            if entry.kind == "softlink"
            and self._unproved(path, str(self.env / path), inside)
        }

    def _file(self, path: str, entry: _Entry, found: os.DirEntry[str]) -> None:
        """Hold a file against its record, hashing it when it must be."""
        info = found.stat(follow_symlinks=False)
        if path.startswith("bin/") and path not in NOT_RUN and not info.st_mode & 0o100:
            self._wrong(path, entry, "cannot run")
        stamp = [info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino]
        known = self.known.get(path)
        if not self.deep and known == [*stamp, entry.installed]:
            self.proved[path] = known
            return
        if _digest(Path(found.path)) != entry.installed:
            self._wrong(path, entry, "is not the file that was installed")
            return
        newest = max(info.st_mtime_ns, info.st_ctime_ns)
        if time.time_ns() - newest >= SETTLED * 1_000_000_000:
            self.proved[path] = [*stamp, entry.installed]


def _finders(found: os.DirEntry[str] | Path) -> bool:
    """Return whether it is the file macOS's Finder writes in a folder it shows."""
    return found.name == ".DS_Store" and found.is_file() and not found.is_symlink()


def _remembered(path: Path) -> dict[str, list[Any]]:
    """Return what an earlier look found right; nothing when it is unreadable."""
    try:
        known = json.loads(_read(path))
    except (OSError, ValueError, RecursionError):
        return {}
    return known if isinstance(known, dict) else {}


def _remember(path: Path, proved: dict[str, list[Any]]) -> None:
    """Write what was found right, whole or not at all; a folder that cannot be
    written costs the next look its time, and no more."""
    with contextlib.suppress(OSError):
        for left in path.parent.glob(f"{REMEMBERED}?*"):
            if time.time() - left.lstat().st_mtime > _OLD:
                left.unlink()
    try:
        handle, made = tempfile.mkstemp(dir=path.parent, prefix=REMEMBERED)
    except OSError:
        return
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(proved, out)
        os.replace(made, path)
    except OSError:
        with contextlib.suppress(OSError):
            Path(made).unlink()


def _program_problems(root: Path, programs: dict[str, str]) -> list[str]:
    """Return what is wrong with the programs of ``tools/.pixi-bin``."""
    found = []
    for name, digest in programs.items():
        path = root / "tools" / ".pixi-bin" / name
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            found.append(f"tools/.pixi-bin/{name} is missing, or is a link")
        elif _digest(path) != digest:
            found.append(
                f"tools/.pixi-bin/{name} is not the program tools/checksums.txt pins"
            )
        elif not os.access(path, os.X_OK):
            found.append(f"tools/.pixi-bin/{name} cannot run")
    return found


def _link_problems(root: Path) -> list[str]:
    """Return what is wrong with ``tools/bin``."""
    folder = root / "tools" / "bin"
    if folder.is_symlink() or not folder.is_dir():
        return ["tools/bin is missing, or is a link"]
    wanted = {tool: f"../.pixi/envs/default/bin/{tool}" for tool in LINKED}
    wanted |= {name: f"../.pixi-bin/{name}" for name in PROGRAMS[1:] if name != "bazel"}
    wanted |= {"commitlint": "../commitlint"}
    script = root / "tools" / "commitlint"
    if script.is_symlink() or not script.is_file():
        return ["tools/commitlint is missing, or is a link"]
    if not os.access(script, os.X_OK):
        return ["tools/commitlint cannot run"]
    found = [
        f"tools/bin/{path.name} is not one of the chosen tools"
        for path in sorted(folder.iterdir())
        if path.name not in {*wanted, "bazel"} and not _finders(path)
    ]
    for name, target in wanted.items():
        path = folder / name
        if not path.is_symlink() or os.readlink(path) != target:
            found.append(f"tools/bin/{name} is not the link to {target}")
        elif not os.access(path, os.X_OK) or not path.is_file():
            found.append(f"tools/bin/{name} leads to nothing that can run")
    found += _wrapper_problems(folder / "bazel")
    return found


def _wrapper_problems(path: Path) -> list[str]:
    """Return what is wrong with ``tools/bin/bazel``, the script that writes
    Bazel's cache rc and runs the pinned binary (a file, never a link)."""
    if path.is_symlink() or not path.is_file():
        return ["tools/bin/bazel is missing, or is a link"]
    if not os.access(path, os.X_OK):
        return ["tools/bin/bazel cannot run"]
    text = _read(path)
    if "bazel_cache_rc.sh" not in text or ".pixi-bin/bazel" not in text:
        return ["tools/bin/bazel is not the wrapper tools/fetch.sh writes"]
    return []


def problems(root: Path, *, deep: bool = False) -> list[str]:
    """Return what does not hold of the checkout's tools, one line each.

    Parameters
    ----------
    root : Path
        The checkout.
    deep : bool
        Whether to hash every file, those found right before among them.

    Returns
    -------
    list of str
        Empty when they are the locked ones; :data:`SHOWN` at most, and then a
        line that counts the rest.
    """
    where = place()
    if where is None:
        return [_NO_TOOLS]
    try:
        found = _xcode_problems(root) if where == "osx-arm64" else []
        found += _look(root, where, deep=deep)
    except _UnreadableError as error:
        found = [str(error)]
    except (OSError, RecursionError) as error:
        found = [f"The tools could not be read: {error}"]
    if len(found) > SHOWN:
        return [*found[:SHOWN], f"... and {len(found) - SHOWN} more"]
    return found


def _look(root: Path, where: str, *, deep: bool) -> list[str]:
    """Return everything that does not hold."""
    tools = root / "tools"
    for linked in ("tools", "tools/.pixi", "tools/.pixi/envs", ENVIRONMENT):
        if (root / linked).is_symlink():
            return [f"{linked} is a link, and what it leads to is not this checkout's"]
    if not (root / ENVIRONMENT / "conda-meta").is_dir():
        return [f"The tools are not here: {ENVIRONMENT} is missing"]
    proof = _Proof(root / ENVIRONMENT, deep)
    if not deep:
        proof.known = _remembered(tools / ".pixi" / REMEMBERED)
    programs = _programs(root, where)
    proof.links = _listed(root, where)
    proof.records(_locked(root, where))
    proof.files()
    _remember(tools / ".pixi" / REMEMBERED, proof.proved)
    found = [*_link_problems(root), *_program_problems(root, programs)]
    if (tools / ".pixi" / "config.toml").exists():
        found.append("tools/.pixi/config.toml changes what pixi installs")
    return found + proof.problems


def cli(
    argv: Sequence[str],
    root: Path | None = None,
    environment: Path | None = None,
    *,
    quiet: bool = False,
) -> int:
    """Print what does not hold, and how to repair it.

    Parameters
    ----------
    argv : sequence of str
        Nothing, ``deep`` to hash every file, ``developer`` to print the
        Xcode's folder ``just`` hands Bazel (``developer_dir``), or ``links``
        and a place: the lines that place's ``tools/links.txt`` must have,
        for an environment installed afresh.
    root : Path, optional
        The checkout; when omitted the one whose tools ``SQ_TOOLS`` names, else
        the one holding this file.
    environment : Path, optional
        The environment ``links`` reads; the one of the current folder, as
        ``pixi install --platform`` makes it, when omitted.
    quiet : bool
        Whether to say nothing when everything holds.

    Returns
    -------
    int
        0 when the tools are the locked ones, else 1.

    Raises
    ------
    SystemExit
        When the words are none of these.
    """
    if len(argv) == 2 and argv[0] == "links" and argv[1] in ARCHIVES:
        proof = _Proof(environment or Path(".pixi/envs/default"), deep=True, links=None)
        links: dict[str, str] = {}
        try:
            proof.records({})
            proof.files()
            links = proof.unproved()
        except (OSError, RecursionError) as error:
            proof.problems.append(f"The environment could not be read: {error}")
        # Nothing is locked here, so each record is one the lock does not name.
        wrong = [p for p in proof.problems if "tools/pixi.lock does not name" not in p]
        if wrong or not links:
            for problem in wrong or ["There is no environment here, or no link in it"]:
                print(problem, file=sys.stderr)  # noqa: T201
            print(  # noqa: T201
                "Fix: in a copy of tools/, pixi install --locked --platform "
                f"{argv[1]}, and ask there",
                file=sys.stderr,
            )
            return 1
        for path, to in links.items():
            print(f"{argv[1]} {path} {to}")  # noqa: T201
        return 0
    if list(argv) == ["developer"]:
        # engine/bazel/full.sh's: the Xcode just hands Bazel, nothing off
        # macOS, and a refusal where the proof accepts none, so a bare
        # full.sh never tests under another Xcode than just's.
        developer = developer_dir()
        if developer:
            print(developer)  # noqa: T201
            return 0
        if sys.platform != "darwin":
            return 0
        try:
            found = _xcode_problems(_checkout())
        except _UnreadableError as error:
            print(  # noqa: T201
                f"{error}\nFix: git diff tools, and put right what changed",
                file=sys.stderr,
            )
            return 1
        for problem in found:
            print(problem, file=sys.stderr)  # noqa: T201
        _xcode_fix(found)
        return 1
    if list(argv) not in ([], ["deep"]):
        raise SystemExit(
            "python -m validation._tools takes nothing, deep, developer, or links "
            f"and a place ({', '.join(ARCHIVES)})"
        )
    found = []
    if root is None:
        if not argv and proved():
            return 0
        if os.environ.get("SQ_TOOLS") and _folder() is None:
            print(  # noqa: T201
                f"SQ_TOOLS is {os.environ['SQ_TOOLS']}, which is no checkout's "
                "tools/bin by its whole path.\nFix: unset it, or name such a folder",
                file=sys.stderr,
            )
            return 1
        root = _checkout()
        found = _lent(root, _own())
    if found:
        for problem in found:
            print(problem, file=sys.stderr)  # noqa: T201
        print(  # noqa: T201
            "Fix: bash tools/fetch.sh in this checkout, and no SQ_TOOLS of another's",
            file=sys.stderr,
        )
        return 1
    found = problems(root, deep=bool(argv))
    for problem in found:
        print(problem, file=sys.stderr)  # noqa: T201
    xcode = [p for p in found if p.startswith(_XCODE)]
    rest = [p for p in found if not p.startswith(_XCODE)]
    if rest:
        fix = "bash tools/fetch.sh deep"
        if rest == [_NO_TOOLS]:
            fix = "run it on macOS arm64, or on Linux x86_64 or aarch64"
        elif rest[0].startswith(_REPOSITORY):
            fix = "git diff tools, and put right what changed"
        print(f"Fix: {fix}", file=sys.stderr)  # noqa: T201
    _xcode_fix(xcode)
    if found:
        return 1
    if not quiet:
        print("tools: each is the one that is locked")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
