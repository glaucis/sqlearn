"""Tag and try the Linux wheel in the manylinux image (``just build local package``).

The wheel is built on the runner by the locked Clang, against the lock's glibc
2.28 (ADR 0085). It is refused when a library in it needs a newer glibc, or one
that is not glibc's. ``auditwheel repair`` needs ``patchelf``, which the lock has
not, so it runs where both are: the manylinux image (``tools/images.txt``), which
gives the wheel its one tag. The image then tries it, on CPython 3.12, 3.13 and
3.14: installed from a folder that holds it and what ``uv.lock`` says it needs,
which is nothing (ADR 0104), it runs ``_wheel.SMOKE``, a query, and an error
caught as ``duckdb.Error``. No container has the network or the checkout. Only a
wheel that passed takes the place of the built one, so one that was not tried
keeps a tag no release ships.

``--tried`` takes a wheel its build tagged already (Bazel's, ``sq_wheel``):
nothing is repaired or changed; ``auditwheel show`` reads it in the image,
which needs no ``patchelf``, and must agree with this file's own reads of
its ELF and its tag before it is tried.

Standard library only, with Docker, curl and the locked ``llvm-readelf``.
"""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import zipfile
from collections.abc import Sequence
from pathlib import Path

from validation import _llvm, _wheel

HOME = Path(__file__).resolve().parents[1]
"""This checkout."""

LOCK = HOME / "uv.lock"
"""Where what the wheel needs is locked, each with its SHA-256."""

IMAGES = HOME / "tools" / "images.txt"
"""The image of each place, by its digest."""

PYTHONS = ("3.12", "3.13", "3.14")
"""The image's Pythons that the wheel is tried on."""

FLOOR = (2, _wheel.GLIBC_FLOOR)
"""The newest glibc a symbol may need."""

GLIBCS = re.compile(r"(lib(c|m|dl|pthread|rt)|ld-linux-(x86-64|aarch64))\.so\.\d+")
"""glibc's own libraries, which every machine it is on has."""

PLACES = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}
"""The place of each processor, as a wheel's tag names it."""

PAUSES = (5, 15, 45)
"""How many seconds pass before each other try of the pull."""

MINUTES = 20
"""How long one command may take: a pull of 600 MB, or a module that hangs."""

READ = ("--dyn-syms", "--dynamic", "--version-info", "--wide")
"""What is asked of ``llvm-readelf``: the symbols, what is needed, and the versions
that are needed, some of them by no symbol."""

AGAIN = "then just build local package"

TRIAL = (
    _wheel.SMOKE
    + """
import os

answer = duckdb.connect().execute("SELECT sum(i) FROM range(5) t(i)").fetchone()
if answer != (10,):
    sys.exit(f"a query answered {answer!r}, not (10,)")
try:
    duckdb.connect().execute("SELECT no_column_has_this_name")
except duckdb.Error:
    pass
else:
    sys.exit("an error was not raised as duckdb.Error")
python = ".".join(str(part) for part in sys.version_info[:2])
glibc = os.confstr("CS_GNU_LIBC_VERSION")
print(f"tried sqlearn {version} on CPython {python}, {glibc}")
"""
)
"""Run in the image, with the wheel's version as the one argument; its last line
says what it ran on."""

INSTALL = """
"/opt/python/$1-$1/bin/python" -m venv /tmp/tried
/tmp/tried/bin/python -m pip install --quiet --disable-pip-version-check \\
    --no-index --find-links /wheels "/wheels/$2"
exec /tmp/tried/bin/python -c "$4" "$3"
"""
"""What each Python's container runs: its arguments are the Python's tag, the
wheel's name, its version, and the trial."""


class Refused(Exception):  # noqa: N818
    """The wheel cannot be tagged or tried; its text says why, with a ``Fix:``."""


def image(text: str, place: str) -> str:
    """Return the image of a place.

    Parameters
    ----------
    text : str
        ``tools/images.txt``'s.
    place : str
        As ``linux-x64``.

    Returns
    -------
    str
        Its name and its digest.

    Raises
    ------
    Refused
        When the place has none, or two, or one that is not manylinux_2_28's for
        its processor, named by its digest alone: a tag moves.
    """
    arch = next(a for a, p in PLACES.items() if p == place)
    lines = [x.partition(" ") for x in text.splitlines() if not x.startswith("#")]
    named = [found for name, _, found in lines if name == place]
    pinned = rf"quay\.io/pypa/manylinux_2_{FLOOR[1]}_{arch}@sha256:[0-9a-f]{{64}}"
    if len(named) != 1 or not re.fullmatch(pinned, named[0]):
        msg = (
            f"tools/images.txt must name one image for {place}, and has: "
            f"{', '.join(named) or 'none'}.\n"
            f"Fix: give it quay.io/pypa/manylinux_2_{FLOOR[1]}_{arch}@sha256: and "
            "the digest cibuildwheel pins"
        )
        raise Refused(msg)
    return named[0]


def newest_glibc(symbols: str) -> tuple[int, int]:
    """Return the newest glibc that a library's symbols need.

    Parameters
    ----------
    symbols : str
        What ``readelf --dyn-syms --wide`` says.

    Returns
    -------
    tuple of (int, int)
        As ``(2, 28)``; ``(0, 0)`` when no symbol is glibc's.
    """
    found = re.findall(r"@GLIBC_(\d+)\.(\d+)", symbols)
    return max(((int(a), int(b)) for a, b in found), default=(0, 0))


def symbol_findings(said: str) -> list[str]:
    """What keeps a library from running on glibc 2.28.

    Parameters
    ----------
    said : str
        What ``readelf`` says of it, asked :data:`READ`.

    Returns
    -------
    list of str
        One line for each symbol of a newer glibc, or of none that has a number,
        for each library it needs that is not glibc's, and for each of
        OpenBLAS's symbols it exports.
    """
    floor = ".".join(str(part) for part in FLOOR)
    found = []
    if newest_glibc(said) == (0, 0):
        found.append("it names no symbol of glibc, so what readelf said is not known")
    for name, version in dict.fromkeys(re.findall(r"(\S+?)@+(GLIBC_\w[\w.]*)", said)):
        numbers = newest_glibc(f"@{version}")
        if numbers == (0, 0) or numbers > FLOOR:
            found.append(
                f"{name} needs {version}, and glibc {floor} is the newest a wheel may "
                "need"
            )
    by_symbols = set(re.findall(r"@+(GLIBC_\w[\w.]*)", said))
    for version in dict.fromkeys(re.findall(r"Name: (GLIBC_\w[\w.]*)", said)):
        numbers = newest_glibc(f"@{version}")
        if version not in by_symbols and (numbers == (0, 0) or numbers > FLOOR):
            found.append(
                f"it needs {version}, and glibc {floor} is the newest a wheel may need"
            )
    for library in re.findall(r"\(NEEDED\)\s+Shared library: \[(.*?)\]", said):
        if not GLIBCS.fullmatch(library):
            found.append(f"it needs {library}, which is not glibc's")
    # OpenBLAS's symbols stay inside the module (--exclude-libs at its link,
    # engine/bazel/module.bzl): exported, one could take the place of another module's
    # BLAS, or the other way round. A defined symbol alone: an undefined one is
    # not exported.
    for name in re.findall(
        r"^\s*\d+:\s+\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+(?!UND\s)\S+\s+"
        r"((?:cblas|openblas)_\w+)",
        said,
        re.MULTILINE,
    ):
        found.append(f"it exports {name}, OpenBLAS's, which must stay hidden")
    # auditwheel clears it only where it grafts a library.
    for folder in re.findall(r"\((?:RPATH|RUNPATH)\)[^\[]*\[(.*?)\]", said):
        found.append(f"it is told to look for libraries in {folder}")
    return found


def elf_findings(wheel: Path) -> list[str]:
    """`symbol_findings` of each library in a wheel, with the library's name.

    Parameters
    ----------
    wheel : Path
        The wheel.

    Returns
    -------
    list of str
        One line per finding, and one when the wheel holds no library.

    Raises
    ------
    Refused
        When ``llvm-readelf`` is not there, or cannot read one.
    """
    readelf = _llvm.bin_dir() / "llvm-readelf"
    found = []
    with zipfile.ZipFile(wheel) as archive, tempfile.TemporaryDirectory() as scratch:
        libraries = [x for x in archive.namelist() if re.search(r"\.so(\.|$)", x)]
        for name in libraries:
            path = Path(scratch) / "library"
            path.write_bytes(archive.read(name))
            command = [str(readelf), *READ, str(path)]
            code, said, wrong = _run(command)
            if code != 0:
                msg = f"{name} cannot be read: {wrong}\nFix: bash tools/fetch.sh"
                raise Refused(msg)
            found += [f"{name}: {one}" for one in symbol_findings(said)]
    return found if libraries else ["it holds no library to read"]


def tag_findings(wheel: Path, arch: str) -> list[str]:
    """What is wrong with the tag of a repaired wheel.

    Parameters
    ----------
    wheel : Path
        The wheel.
    arch : str
        Its processor, as ``x86_64``.

    Returns
    -------
    list of str
        A line when its name, or its WHEEL file, has another tag than
        ``manylinux_2_28`` of that processor, or one beside it.
    """
    tag = f"manylinux_2_{FLOOR[1]}_{arch}"
    name = _wheel.NAME.match(wheel.name)
    if name is None or name["platform"] != tag:
        return [f"{wheel.name} is not tagged {tag} alone"]
    with zipfile.ZipFile(wheel) as archive:
        inside = [x for x in archive.namelist() if x.endswith(".dist-info/WHEEL")]
        text = "".join(archive.read(x).decode() for x in inside)
    tags = re.findall(r"^Tag: (\S+)\s*$", text, re.MULTILINE)
    if tags != [f"cp312-abi3-{tag}"]:
        return [f"its WHEEL file is tagged {', '.join(tags)}, not {tag} alone"]
    return []


def show_findings(said: str, arch: str) -> list[str]:
    """What ``auditwheel -v show`` says against a wheel tagged by its build.

    Parameters
    ----------
    said : str
        What it printed, wrapped at its width.
    arch : str
        The wheel's processor, as ``x86_64``.

    Returns
    -------
    list of str
        A line unless it names one platform of the wheel, ``manylinux_2_28``
        of that processor or one of an older glibc (the most compatible tag
        its symbols allow, which a wheel tagged ``manylinux_2_28`` meets); a
        line for each library it lists as needed that is not glibc's, read
        from its list or, when it has none, its own word that it needs none;
        and a line for each library it says a tag would need eliminated.
        Words it cannot read are a finding, never a pass.
    """
    text = " ".join(said.split())
    tag = f"manylinux_2_{FLOOR[1]}_{arch}"
    named = re.findall(
        r'is consistent with the following platform tag: "([^"]*)"', text
    )
    if not named:
        return ["auditwheel names no platform of the wheel"]
    # auditwheel names the most compatible tag the wheel's symbols allow
    # (run 47466158710: manylinux_2_26_x86_64 for a wheel tagged 2_28): any
    # manylinux_2_<minor> of the processor up to the floor is one
    # `auditwheel repair --plat <tag>` would take, so the wheel's tag holds.
    found = []
    for one in named:
        minor = _wheel.MANYLINUX.fullmatch(one)
        if not minor or minor[2] != arch or int(minor[1]) > FLOOR[1]:
            found.append(
                f"auditwheel names {one} as its platform, not {tag} or an older "
                f"glibc's of {arch}"
            )
    if len(named) > 1:
        found.append(f"auditwheel names {len(named)} platforms of the wheel, not one")
    heading = "The following external shared libraries are required by the wheel:"
    if heading in text:
        rest = text.partition(heading)[2].lstrip()
        try:
            needed, _ = json.JSONDecoder().raw_decode(rest)
        except ValueError:
            needed = None
        if not isinstance(needed, dict):
            found.append(
                "auditwheel's list of the libraries the wheel needs cannot be read"
            )
        else:
            found += [
                f"auditwheel lists {library}, a library not glibc's, as one it needs"
                for library in needed
                if not GLIBCS.fullmatch(library)
            ]
    elif "The wheel requires no external shared libraries!" not in text:
        found.append(
            "auditwheel says neither which libraries the wheel needs nor that it "
            "needs none"
        )
    for words in re.findall(
        r"the following shared library dependencies will need to be eliminated: "
        r"(.*?)(?= In order to| The |$)",
        text,
    ):
        found.append(f"auditwheel says {words.strip()} must be eliminated for a tag")
    return found


def shown(wheel: Path, image: str, arch: str) -> list[str]:
    """``auditwheel -v show`` of a wheel in the image, read by `show_findings`.

    The wheel's folder is mounted read-only: nothing of it is changed.

    Parameters
    ----------
    wheel : Path
        The wheel, tagged by its build.
    image : str
        The image.
    arch : str
        Its processor, as ``x86_64``.

    Returns
    -------
    list of str
        One line per finding; a non-zero exit is one, with what it said.
    """
    code, said, wrong = _docker(
        image,
        (f"source={wheel.resolve().parent},target=/in,readonly",),
        *("auditwheel", "-v", "show", f"/in/{wheel.name}"),
    )
    if code != 0:
        return [f"auditwheel show exited {code}: {wrong}"]
    return show_findings(said, arch)


def locked(lock: str, python: str, arch: str) -> list[tuple[str, str]]:
    """Return what the wheel needs on one Python of the image.

    Parameters
    ----------
    lock : str
        ``uv.lock``'s text.
    python : str
        As ``3.12``.
    arch : str
        The processor, as ``x86_64``.

    Returns
    -------
    list of (str, str)
        Each wheel's address and its SHA-256; none when sqlearn needs none.

    Raises
    ------
    Refused
        When the lock has none that runs there, or two.
    """
    packages = {p["name"]: p for p in tomllib.loads(lock)["package"]}
    tag = "cp" + python.replace(".", "")
    found = []
    # uv writes no dependencies for a package that requires none.
    for needed in packages["sqlearn"].get("dependencies", []):
        name = needed["name"]
        wheels = [
            (wheel["url"], wheel["hash"].removeprefix("sha256:"))
            for wheel in packages[name]["wheels"]
            if _runs(wheel["url"].rpartition("/")[2], tag, arch)
        ]
        if len(wheels) != 1:
            msg = (
                f"uv.lock has {len(wheels)} wheels of {name} for CPython {python}, "
                f"{arch} and glibc {FLOOR[0]}.{FLOOR[1]}, not one.\n"
                "Fix: lock a version of it that has one (uv lock), or teach "
                "validation/_manylinux.py its tag"
            )
            raise Refused(msg)
        found += wheels
    return found


def _runs(name: str, tag: str, arch: str) -> bool:
    """Whether a wheel of this name is of one Python and runs in the image."""
    platforms = name.removesuffix(".whl").split("-")
    if platforms[2:4] != [tag, tag]:
        return False
    found = [_wheel.MANYLINUX.match(part) for part in platforms[-1].split(".")]
    return any(m and m[2] == arch and int(m[1]) <= FLOOR[1] for m in found)


def _run(command: Sequence[str]) -> tuple[int, str, str]:
    """Run a command: its code, its words, and what it says is wrong."""
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=MINUTES * 60,
        )
    except OSError as error:
        return 127, "", str(error)
    except subprocess.TimeoutExpired as error:
        msg = (
            f"{' '.join(command[:4])} took more than {MINUTES} minutes.\n"
            f"Fix: look at what it waits for, {AGAIN}"
        )
        raise Refused(msg) from error
    wrong = done.stderr.strip() or done.stdout.strip() or "it said nothing"
    return done.returncode, done.stdout, wrong


def _docker(image: str, mounts: Sequence[str], *command: str) -> tuple[int, str, str]:
    """Run a command in the image: no network, no pull, as this user."""
    given = [word for mount in mounts for word in ("--mount", f"type=bind,{mount}")]
    return _run(
        [
            *("docker", "run", "--rm", "--pull", "never", "--network", "none"),
            *("--user", f"{os.getuid()}:{os.getgid()}"),
            *("--env", "HOME=/tmp", "--workdir", "/tmp"),
            *given,
            image,
            *command,
        ]
    )


def _pull(image: str) -> None:
    """Put the image on this machine, the one thing Docker fetches."""
    if shutil.which("docker") is None:
        msg = (
            "Docker is not here, and the Linux wheel is tagged and tried in the "
            f"manylinux image.\nFix: build it on GitHub (just build linux package), or "
            f"install Docker, {AGAIN}"
        )
        raise Refused(msg)
    if _run(["docker", "image", "inspect", image])[0] == 0:
        return
    pull = ["docker", "pull", "--quiet", image]
    code, _, wrong = _run(pull)
    for pause in PAUSES:
        if code != 0:
            time.sleep(pause)
            code, _, wrong = _run(pull)
    if code != 0:
        msg = (
            f"{image} could not be pulled: {wrong}\n"
            f"Fix: check the network and that Docker runs, {AGAIN}"
        )
        raise Refused(msg)


def repair(wheel: Path, image: str, out: Path) -> Path:
    """Give a wheel its tag, by the image's auditwheel.

    Parameters
    ----------
    wheel : Path
        The wheel as it was built.
    image : str
        The image.
    out : Path
        An empty folder, for the repaired one.

    Returns
    -------
    Path
        The repaired wheel.

    Raises
    ------
    Refused
        When auditwheel refuses it, or leaves another number of wheels than one.
    """
    arch = wheel.stem.partition("linux_")[2]
    code, _, wrong = _docker(
        image,
        (
            f"source={wheel.resolve().parent},target=/in,readonly",
            f"source={out.resolve()},target=/out",
        ),
        *("auditwheel", "repair", "--plat", f"manylinux_2_{FLOOR[1]}_{arch}"),
        *("--only-plat", "--wheel-dir", "/out", f"/in/{wheel.name}"),
    )
    if code != 0:
        msg = (
            f"auditwheel did not repair {wheel.name}: {wrong}\n"
            f"Fix: what it names must be in manylinux_2_{FLOOR[1]}, {AGAIN}"
        )
        raise Refused(msg)
    made = sorted(out.glob("*.whl"))
    if len(made) != 1:
        msg = (
            f"auditwheel left {len(made)} wheels, not one wheel.\n"
            "Fix: read what it says, in the image tools/images.txt names"
        )
        raise Refused(msg)
    return made[0]


def _fill(folder: Path, python: str, arch: str) -> None:
    """Fetch what the wheel needs on one Python into a folder."""
    for url, sha in locked(LOCK.read_text(encoding="utf-8"), python, arch):
        path = folder / url.rpartition("/")[2]
        code, _, wrong = _run(
            [
                # -q first: no .curlrc, which may name other files to write.
                *("curl", "-q", "--fail", "--location", "--proto", "=https"),
                *("--silent", "--show-error", "--connect-timeout", "30"),
                *("--speed-limit", "1000", "--speed-time", "60"),
                *("--retry", "4", "--retry-all-errors"),
                *("--output", str(path), url),
            ]
        )
        if code != 0:
            msg = (
                f"{url} could not be downloaded: {wrong}\n"
                f"Fix: check the network, {AGAIN}"
            )
            raise Refused(msg)
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != sha:
            msg = (
                f"{url} is not the locked file: its SHA-256 is {actual}, not {sha}.\n"
                "Fix: find out why it changed before locking it again"
            )
            raise Refused(msg)


def tried(wheel: Path, image: str) -> list[str]:
    """Try a manylinux wheel, repaired or tagged by its build, on each Python.

    Parameters
    ----------
    wheel : Path
        The wheel.
    image : str
        The image.

    Returns
    -------
    list of str
        One line for each Python on which it failed, or that did not say that
        the trial ran there, on glibc 2.28.

    Raises
    ------
    Refused
        When what the wheel needs cannot be fetched as it is locked; no
        container has started then.
    """
    arch = wheel.stem.partition("linux_2_28_")[2]
    version = wheel.name.split("-")[1]
    found = []
    with tempfile.TemporaryDirectory() as scratch:
        folders = {python: Path(scratch) / python for python in PYTHONS}
        for python, folder in folders.items():
            folder.mkdir()
            shutil.copyfile(wheel, folder / wheel.name)
            _fill(folder, python, arch)
        for python, folder in folders.items():
            tag = "cp" + python.replace(".", "")
            code, said, wrong = _docker(
                image,
                (f"source={folder.resolve()},target=/wheels,readonly",),
                *("sh", "-euc", INSTALL, "sh", tag, wheel.name, version, TRIAL),
            )
            if code != 0:
                found.append(f"CPython {python}: {wrong} (exit {code})")
                continue
            expected = (
                f"tried sqlearn {version} on CPython {python}, "
                f"glibc {FLOOR[0]}.{FLOOR[1]}"
            )
            if said.splitlines()[-1:] != [expected]:
                found.append(
                    f"CPython {python}: the trial ended with {said.strip()!r}, and "
                    f"not with {expected!r}"
                )
    return found


def _made(wheel: Path) -> str:
    """The processor of a wheel just built, in its name."""
    name = _wheel.NAME.match(wheel.name)
    arch = name["platform"].removeprefix("linux_") if name else ""
    if name is None or not name["platform"].startswith("linux_") or arch not in PLACES:
        msg = (
            f"{wheel.name} is not a Linux wheel just built: its tag is not one of "
            f"{', '.join(f'linux_{a}' for a in PLACES)}.\n"
            "Fix: just build local package, on Linux"
        )
        raise Refused(msg)
    return arch


def _ready() -> int:
    """Put this machine's image on it, before anything is built."""
    arch = platform.machine()
    try:
        if arch not in PLACES:
            msg = (
                f"No Linux wheel is built on {arch}.\n"
                f"Fix: build it on {' or '.join(PLACES)}"
            )
            raise Refused(msg)
        _pull(image(IMAGES.read_text(encoding="utf-8"), PLACES[arch]))
    except Refused as refused:
        print(refused)  # noqa: T201
        return 1
    return 0


def _tried(wheel: Path) -> int:
    """Show and try a wheel its build tagged ``manylinux_2_28``, never changing it.

    Bazel's wheel (engine/wheel/BUILD.bazel) is tagged by ``sq_wheel`` and not
    repaired, so two reads must agree, either failing closed: its own ELF and
    tag (`elf_findings`, `tag_findings`), and ``auditwheel show`` in the image
    (`shown`); then the image tries it (`tried`).

    Parameters
    ----------
    wheel : Path
        The wheel.

    Returns
    -------
    int
        0, or 1 with why and a ``Fix:`` line.
    """
    name = _wheel.NAME.match(wheel.name)
    tag = name["platform"] if name else ""
    arch = tag.removeprefix(f"manylinux_2_{FLOOR[1]}_")
    try:
        if arch not in PLACES or arch == tag:
            tags = " or ".join(f"manylinux_2_{FLOOR[1]}_{a}" for a in PLACES)
            msg = (
                f"{wheel.name} is not tagged {tags}, so it is not a wheel its "
                "build tagged.\nFix: tag it by its build (sq_wheel's platform_tag, "
                "engine/wheel/BUILD.bazel); a wheel to repair goes without --tried"
            )
            raise Refused(msg)
        named = image(IMAGES.read_text(encoding="utf-8"), PLACES[arch])
        findings = tag_findings(wheel, arch) + elf_findings(wheel)
        if not findings:
            _pull(named)
            findings = shown(wheel, named, arch)
        if not findings:
            findings = tried(wheel, named)
    except Refused as refused:
        print(refused)  # noqa: T201
        return 1
    for finding in findings:
        print(f"{wheel.name}: {finding}")  # noqa: T201
    if findings:
        print(  # noqa: T201
            "Fix: the wheel must run on glibc "
            f"{FLOOR[0]}.{FLOOR[1]} with no other library, tagged so by its build "
            "(engine/wheel/BUILD.bazel, engine/bazel/module.bzl); mend what is "
            "named, then build it again"
        )
        return 1
    print(f"{wheel.name}: tried on CPython 3.12, 3.13 and 3.14")  # noqa: T201
    return 0


def main(argv: Sequence[str]) -> int:
    """Tag the wheel `argv` names, try it, and put it in the built one's place.

    Parameters
    ----------
    argv : sequence of str
        The wheel; or ``--ready``, to fetch the image alone; or ``--tried``
        and a wheel tagged by its build, which is shown and tried and never
        changed (`_tried`).

    Returns
    -------
    int
        0, or 1 with why and a ``Fix:`` line; the wheel is then as it was.
    """
    if list(argv) == ["--ready"]:
        return _ready()
    if argv[:1] == ["--tried"] and len(argv) == 2:
        return _tried(Path(argv[1]))
    if len(argv) != 1:
        print("Fix: just build local package, or name one wheel")  # noqa: T201
        return 1
    wheel = Path(argv[0])
    try:
        arch = _made(wheel)
        named = image(IMAGES.read_text(encoding="utf-8"), PLACES[arch])
        findings = elf_findings(wheel)
        if not findings:
            _pull(named)
            with tempfile.TemporaryDirectory() as scratch:
                repaired = repair(wheel, named, Path(scratch))
                findings = tag_findings(repaired, arch) + elf_findings(repaired)
                if not findings:
                    findings = tried(repaired, named)
                if not findings:
                    # Whole before it has a name that a release ships.
                    part = wheel.parent / f"{repaired.name}.part"
                    shutil.copyfile(repaired, part)
                    part.replace(wheel.parent / repaired.name)
                    wheel.unlink()
    except Refused as refused:
        print(refused)  # noqa: T201
        return 1
    for finding in findings:
        print(f"{wheel.name}: {finding}")  # noqa: T201
    if findings:
        print(  # noqa: T201
            "Fix: the wheel must run on glibc "
            f"{FLOOR[0]}.{FLOOR[1]} with no other library, as the locked Clang links "
            f"it; mend what is named, {AGAIN}"
        )
        return 1
    print(f"{repaired.name}: tried on CPython 3.12, 3.13 and 3.14")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
