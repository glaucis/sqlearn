"""Check a release wheel (``just build local package``).

A release has one wheel per platform of ADR 0062 that the workflow builds
(macOS 27 on arm64, manylinux_2_28 on x86_64 and aarch64, Windows on x64
and arm64), each CPython
3.12's stable ABI (``cp312-abi3``), serving every Python from 3.12. A sound
wheel holds ``sqlearn/``, ``duckdb/`` and one ``_duckdb`` module; abi3audit
finds no call outside the stable ABI in it; and installed in an environment
of its own it imports, answers ``sq.version()`` with its own version, and
has DuckDB's official extensions loaded without the network (ADR 0006,
0061).

The wheel is installed one way, without uv or pip (`install`): a ``venv``
of this Python, each member checked against the wheel's ``RECORD``, the
dependencies' folders, each given by ``--site-packages``, named in a ``.pth``
file; Bazel's ``//engine/wheel:wheel_test`` runs it so, where uv has neither
its cache nor the network. On Linux the wheel is also tried in the manylinux
image (``validation/_manylinux.py``).
"""

import base64
import csv
import hashlib
import io
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import venv
import zipfile
from collections.abc import Sequence
from pathlib import Path

NAME = re.compile(
    r"^sqlearn-(?P<version>[^-]+)-(?P<python>[^-]+)-(?P<abi>[^-]+)-(?P<platform>[^-]+)\.whl$"
)
"""A wheel's file name: the distribution, version and its three tags."""

MANYLINUX = re.compile(r"^manylinux_2_(\d+)_(x86_64|aarch64)$")
"""One manylinux tag: its glibc minor version and its architecture."""

GLIBC_FLOOR = 28
"""manylinux_2_28: the oldest glibc the Linux wheels run on."""

WINDOWS = ("win_amd64", "win_arm64")
"""The Windows tags a release ships: 64-bit, x64 and arm64, never win32."""

FIX = "Fix: build the wheel with just build local package, from a clean checkout"

NOT_INSTALLED = (
    "installed: not checked, no folder of its dependencies named.\n"
    "Fix: name each before the wheel, --site-packages <folder> (as "
    "//engine/wheel:wheel_test does): the wheel is installed without uv"
)
"""The answer to a call that names no folder of the wheel's dependencies."""

SMOKE = """
import sys
import duckdb
import sqlearn as sq

version = sys.argv[1]
said = sq.version()
if not said.startswith(f"sqlearn {version}"):
    sys.exit(f"sq.version() is {said!r}, not sqlearn {version}")
loaded = {
    row[0]
    for row in duckdb.connect().execute(
        "SELECT extension_name FROM duckdb_extensions() WHERE loaded"
    ).fetchall()
}
missing = {"core_functions", "json", "parquet", "icu"} - loaded
if missing:
    sys.exit(f"DuckDB's extensions {sorted(missing)} are not loaded")
"""
"""Run in the wheel's environment, with its version as the one argument."""


def _platform_ok(platform: str) -> bool:
    """Whether `platform` is one a release ships."""
    if platform == "macosx_27_0_arm64" or platform in WINDOWS:
        return True
    found = [MANYLINUX.match(part) for part in platform.split(".")]
    if not all(found):
        return False
    return any(int(m.group(1)) == GLIBC_FLOOR for m in found if m) and all(
        int(m.group(1)) <= GLIBC_FLOOR for m in found if m
    )


def static_findings(name: str, members: tuple[str, ...]) -> list[str]:
    """What is wrong with the wheel named `name` holding `members`.

    Parameters
    ----------
    name : str
        The wheel's file name.
    members : tuple of str
        The paths in it.

    Returns
    -------
    list of str
        One line per finding; empty when its name and contents are sound.
    """
    findings = []
    tags = NAME.match(name)
    if tags is None:
        findings.append(f"{name} is not a sqlearn wheel's name")
    elif (tags["python"], tags["abi"]) != ("cp312", "abi3") or not _platform_ok(
        tags["platform"]
    ):
        findings.append(
            f"{name} is not tagged cp312-abi3 for macosx_27_0_arm64, "
            f"manylinux_2_{GLIBC_FLOOR} (x86_64, aarch64) or {', '.join(WINDOWS)}"
        )
    modules = [m for m in members if re.fullmatch(r"_duckdb\.[^/]*(so|pyd)", m)]
    if len(modules) != 1:
        findings.append(f"{name} holds {len(modules)} _duckdb modules, not one")
    for package in ("sqlearn/__init__.py", "duckdb/__init__.py"):
        if package not in members:
            findings.append(f"{name} has no {package}")
    return findings


def _abi3audit(wheel: Path) -> list[str]:
    """abi3audit's findings on `wheel`: calls outside the stable ABI."""
    done = subprocess.run(
        [sys.executable, "-m", "abi3audit", "--strict", str(wheel)],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode == 0:
        return []
    return _failed("abi3audit", done)


def _failed(what: str, done: "subprocess.CompletedProcess[str]") -> list[str]:
    """What a check that failed said, never nothing: a crash has no words."""
    said = (done.stdout + done.stderr).strip()
    return [
        f"{what}: {line}"
        for line in said.splitlines() or [f"it said nothing (exit {done.returncode})"]
    ]


def _record_hash(data: bytes) -> str:
    """A RECORD's hash of `data`: sha256, urlsafe base64 without padding."""
    digest = hashlib.sha256(data).digest()
    return "sha256=" + base64.urlsafe_b64encode(digest).decode().rstrip("=")


def _checked_members(archive: zipfile.ZipFile, wheel: Path) -> dict[str, bytes]:
    """Each member of `archive` and its bytes, checked against its RECORD."""
    fix = "Fix: build the wheel again (tools/bin/bazel build //engine/wheel:wheel)"
    names = [n for n in archive.namelist() if not n.endswith("/")]
    records = [n for n in names if re.fullmatch(r"[^/]+\.dist-info/RECORD", n)]
    if len(records) != 1:
        raise ValueError(
            f"{wheel.name} holds {len(records)} RECORD files, not one.\n{fix}"
        )
    rows = csv.reader(io.StringIO(archive.read(records[0]).decode("utf-8")))
    recorded = {row[0]: row[1:] for row in rows if row}
    members = {}
    for name in names:
        if name.startswith("/") or ".." in name.split("/"):
            raise ValueError(f"{wheel.name} holds {name}, outside its folder.\n{fix}")
        data = archive.read(name)
        if name == records[0]:
            members[name] = data
            continue
        if name not in recorded:
            raise ValueError(
                f"{wheel.name} holds {name}, which its RECORD does not name.\n{fix}"
            )
        digest, size = (recorded[name] + ["", ""])[:2]
        if digest != _record_hash(data) or size != str(len(data)):
            raise ValueError(
                f"{wheel.name}'s {name} is not what its RECORD says "
                f"({digest}, {size} bytes; it is {_record_hash(data)}, "
                f"{len(data)} bytes).\n{fix}"
            )
        members[name] = data
    missing = sorted(set(recorded) - set(names) - {records[0]})
    if missing:
        raise ValueError(
            f"{wheel.name}'s RECORD names {', '.join(missing)}, which it does "
            f"not hold.\n{fix}"
        )
    return members


def install(wheel: Path, into: Path, site_packages: Sequence[Path]) -> Path:
    """Install `wheel` into a new environment at `into`, without uv or pip.

    The environment is a ``venv`` of this Python's base interpreter. Every
    member of the wheel is checked against its ``RECORD`` before anything is
    written; then each is written into the environment's site-packages, and
    ``sq_dependencies.pth`` there names `site_packages`, so the wheel's
    dependencies are imported from where they already are.

    Parameters
    ----------
    wheel : Path
        The wheel.
    into : Path
        The environment's folder; it must not exist yet.
    site_packages : sequence of Path
        The folders the wheel's dependencies are imported from.

    Returns
    -------
    Path
        The environment's Python.

    Raises
    ------
    ValueError
        When a member is missing from ``RECORD`` or differs from it, or a
        file ``RECORD`` names is missing from the wheel, with a ``Fix:``
        line; nothing is installed then.
    FileExistsError
        When `into` exists, with a ``Fix:`` line; it is left as it was.
    """
    if into.exists():
        raise FileExistsError(
            f"{into} exists: install makes the environment itself.\n"
            "Fix: name a folder that does not exist yet"
        )
    with zipfile.ZipFile(wheel) as archive:
        members = _checked_members(archive, wheel)
    venv.EnvBuilder(symlinks=True, with_pip=False).create(into)
    site = Path(
        sysconfig.get_path(
            "purelib", scheme="venv", vars={"base": str(into), "platbase": str(into)}
        )
    )
    for name, data in members.items():
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (site / "sq_dependencies.pth").write_text(
        "".join(f"{Path(folder).absolute()}\n" for folder in site_packages),
        encoding="utf-8",
    )
    return into / "bin" / "python"


def _installed_smoke(wheel: Path, version: str, site_packages: list[Path]) -> list[str]:
    """Install `wheel` with `install` and run `SMOKE` in it, isolated."""
    with tempfile.TemporaryDirectory() as scratch:
        try:
            python = install(wheel, Path(scratch) / "env", site_packages)
        except ValueError as refused:
            return [f"installed: {line}" for line in str(refused).splitlines()]
        # An empty folder, and -I: nothing of the checkout or of the
        # environment's PYTHONPATH is imported instead of the wheel.
        away = Path(scratch) / "away"
        away.mkdir()
        done = subprocess.run(
            [str(python), "-I", "-c", SMOKE, version],
            cwd=away,
            capture_output=True,
            text=True,
            check=False,
        )
    if done.returncode == 0:
        return []
    return _failed("installed", done)


def asset_stem(name: str) -> str:
    """Return the release name of the map beside the wheel named `name`.

    Parameters
    ----------
    name : str
        The wheel's file name.

    Returns
    -------
    str
        ``sqlearn-<version>-<platform>``; of a manylinux wheel's compressed
        tags, the newest.
    """
    tags = NAME.match(name)
    if tags is None:
        raise ValueError(f"{name} is not a sqlearn wheel's name")
    platform = tags["platform"].split(".")[-1]
    return f"sqlearn-{tags['version']}-{platform}"


def _build_line(wheel: Path) -> str:
    """The build line of `wheel`'s sqlearn, installed in an environment of uv's."""
    with tempfile.TemporaryDirectory() as away:
        done = subprocess.run(
            [
                "uv",
                "run",
                "--isolated",
                "--no-project",
                "--with",
                str(wheel.resolve()),
                "python",
                "-c",
                "from sqlearn import _native; print(_native.describe())",
            ],
            cwd=away,
            capture_output=True,
            text=True,
            check=True,
        )
    return done.stdout.strip()


BAZEL_MAP = "/bin/engine/module/"
"""What every line naming an object of the module's own package holds in
Bazel's map of it (``//engine/module:_duckdb.map``), ld64's and GNU ld's
alike: ``bazel-out/<configuration>/bin/engine/module/libregistration.lo``."""


def _assets(wheel: Path, linker_map: Path, out: Path) -> int:
    """Copy `linker_map` into `out` under its release name, its build line beside it.

    Refused, nothing written, unless the map is Bazel's link of the module:
    the crash report names objects by the paths Bazel's map gives them.
    """
    text = linker_map.read_text(encoding="utf-8", errors="replace")
    if BAZEL_MAP not in text:
        print(  # noqa: T201
            f"{linker_map} is not Bazel's map of the module: no object of "
            f"its package (*{BAZEL_MAP}*) is named in it.\n"
            "Fix: pass the map bazel.yml copies out beside the wheel, "
            "//engine/module:_duckdb.map"
        )
        return 1
    stem = asset_stem(wheel.name)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(linker_map, out / f"{stem}.map")
    (out / f"{stem}.map.build").write_text(f"{_build_line(wheel)}\n", encoding="utf-8")
    print(f"{out / stem}.map and .map.build")  # noqa: T201
    return 0


def main(argv: list[str]) -> int:
    """Check the wheel `argv[-1]`; print each finding.

    Parameters
    ----------
    argv : list of str
        ``[wheel]``, or ``["--assets", wheel, map, out]`` to write the
        release's map and build line (`asset_stem`) into ``out``. Before the
        wheel, ``--site-packages <folder>`` (once a folder) installs it with
        `install`, those folders its dependencies': the one way it is
        checked installed, so a wheel with none named is refused.

    Returns
    -------
    int
        0 when the wheel is sound, 1 otherwise (with a ``Fix:`` line).
    """
    if argv[:1] == ["--assets"] and len(argv) == 4:
        return _assets(Path(argv[1]), Path(argv[2]), Path(argv[3]))
    site_packages = []
    while argv[:1] == ["--site-packages"] and len(argv) > 2:
        site_packages.append(Path(argv[1]))
        argv = argv[2:]
    if len(argv) != 1:
        print("Fix: just build local package, or name a wheel's path")  # noqa: T201
        return 1
    wheel = Path(argv[0])
    with zipfile.ZipFile(wheel) as archive:
        members = tuple(archive.namelist())
    findings = static_findings(wheel.name, members)
    if not findings:
        tags = NAME.match(wheel.name)
        version = tags["version"] if tags else ""
        if not site_packages:
            print(NOT_INSTALLED)  # noqa: T201
            return 1
        findings = _abi3audit(wheel) + _installed_smoke(wheel, version, site_packages)
    for finding in findings:
        print(finding)  # noqa: T201
    if findings:
        print(FIX)  # noqa: T201
        return 1
    print(f"{wheel.name}: sound")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
