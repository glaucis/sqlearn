"""Read a crash report (``just crash-report <file>``).

The crash handler writes addresses, not names (it may not allocate in a
signal): each frame's address, the image it falls in and that image's load
address. This turns them into names and says whose code each frame is.

The module's names come from the linker's map, ``build/module/_duckdb.map``,
copied there with the module by ``just build local module`` (Bazel's
``//engine/module:_duckdb.map``): nanobind links the module with ``-x -S``, which
keeps none of sqlearn's (hidden) names in the binary, so ``atos`` alone would
name a sqlearn frame after the DuckDB symbol before it. The map lists every
symbol with the object it came from, so a frame's owner is read from that
object: sqlearn's groups and extension, DuckDB's library and extensions,
nanobind, cpptrace. ld64's map on macOS, GNU ld's on Linux; both read into
one ``Map``. Frames of other images are named by ``atos`` on macOS and
``addr2line`` on Linux, and owned by Python (its library or program) or the
system.

A user's report is read with the map of the release that wrote it
(``--map``, a release asset), checked against the build line in the file
beside it (``<map>.build``); without ``--map``, the map placed beside the
module, checked against the sqlearn installed here.
"""

from __future__ import annotations

import bisect
import ctypes
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

MODULE = "_duckdb.abi3.so"
"""The image sqlearn's and DuckDB's code is in."""

MAP_NAME = "_duckdb.map"
"""The linker's map of the module, placed beside it in ``MODULE_DIR``."""

MODULE_DIR = Path("build") / "module"
"""Where ``just build local module`` places the module and its map."""


@dataclass(frozen=True)
class Frame:
    """One line of a report's stack: ``pc`` or ``#<n>``."""

    label: str
    """``pc`` for the faulting instruction, ``#0`` and on for the stack."""
    address: int
    """The code address."""
    image: str | None
    """The image's path; None when the handler knew none."""
    load: int | None
    """The image's load address; None without an image."""


@dataclass(frozen=True)
class Report:
    """What a report says."""

    signal: str
    """The signal's name, such as ``SIGSEGV``."""
    build: str
    """The build line, as ``sqlearn._native.describe()`` gives it."""
    frames: tuple[Frame, ...]
    """The faulting instruction, then the stack, innermost first."""


@dataclass(frozen=True)
class Symbol:
    """A code symbol of the map."""

    start: int
    """Its address in the module, from the module's load address."""
    size: int
    """Its size in bytes."""
    name: str
    """Its mangled name."""
    source: str
    """The object file it came from, as the map gives it."""


@dataclass(frozen=True)
class Named:
    """A frame with its owner and its name."""

    label: str
    """As the frame's."""
    owner: str
    """``sqlearn``, ``DuckDB``, ``nanobind``, ``cpptrace``, ``Python`` or
    ``system``; ``unknown`` when neither the map nor ``atos`` names it."""
    name: str
    """The function, demangled; empty when unknown."""


FRAME = re.compile(
    r"^(pc|#\d+) 0x([0-9a-fA-F]+) (?:(.+?) \(load address 0x([0-9a-fA-F]+)\)|\(.*\))$"
)
"""A frame's line: its label, address, and the image and its load address
(none for the program or an address in no image)."""

SYMBOL = re.compile(r"^0x([0-9A-Fa-f]+)\t0x([0-9A-Fa-f]+)\t\[ *(\d+)\] (.+)$")
"""A line of the map's symbols: address, size, object file, name."""

NOT_CODE = ("FDE for:", "CIE", "literal string:", "ltmp")
"""Map entries that name no function: unwind entries, strings, labels."""

GNU_START = "Linker script and memory map"
"""The line after which GNU ld's map lists the sections; its absence means
ld64's."""

GNU_SECTION = re.compile(r"^ (\S+)\s+0x([0-9a-fA-F]+)\s+0x([0-9a-fA-F]+)\s+(\S.*)$")
"""GNU ld's input section on one line: name, address, size, object file."""

GNU_SECTION_NAME = re.compile(r"^ (\.\S+)$")
"""A long input section's name, alone: its address, size and object follow."""

GNU_SECTION_REST = re.compile(r"^\s+0x([0-9a-fA-F]+)\s+0x([0-9a-fA-F]+)\s+(\S.*)$")
"""The rest of a long input section's line: address, size, object file."""

GNU_SECTION_FUNCTION = re.compile(r"^\.text(?:\.(?:unlikely|hot|startup|exit))?\.(.+)$")
"""A function's own section (-ffunction-sections): its mangled name after
``.text.``, or after ``.text.unlikely.`` for GCC's cold part of it."""

GNU_SYMBOL = re.compile(r"^\s+0x([0-9a-fA-F]+)\s+(\S+)$")
"""A symbol of the input section above it: address, name."""

OURS = re.compile(r"^bazel-out/[^/]+/bin/engine/(?:src/(?P<group>[^/]+)|extension)/")
"""An object of sqlearn's: a group's (``engine/src/<group>``) or the
extension's, in Bazel's output folder of any configuration
(``bazel-out/<cfg>/bin/``), as an archive's member
(``…/engine/src/core/libcore_module.lo(error.o)``) or an object linked alone
(``…/engine/src/core/_objs/core_module/error.o``). The group is read as
``_coverage.VIRTUAL`` reads a header's: the folder after ``engine/src``."""

DUCKDBS = re.compile(r"^bazel-out/[^/]+/bin/engine/(?:bazel/duckdb|module)/")
"""An object of DuckDB's: the libraries DuckDB's step builds
(``engine/bazel/duckdb/lib/``, nanobind's among them, owned before this is
read), and the module's registration of DuckDB's static extensions
(``engine/module/libregistration.lo``, duckdb-python's loader files)."""

HANDLER = ("sq::crash::", "cpptrace::", "_sigtramp")
"""The crash handler's own frames, and the system's signal trampoline that
calls it: on every report's stack, never the crash."""

PLAIN_DUCKDB = (
    "Fix: reproduce it in plain DuckDB 2.0.1 (the official duckdb package, in "
    "an environment of its own) with the SQL sqlearn ran, on made-up data "
    "shaped like the user's, never their data: a crash there is DuckDB's, to "
    "report on DuckDB's issue tracker and explain to the user; none there "
    "means sqlearn's calls reached DuckDB in a state it does not expect, and "
    "it is sqlearn's to fix."
)


def parse(text: str) -> Report:
    """Return what the report `text` says.

    Parameters
    ----------
    text : str
        The report, as the crash handler wrote it.

    Returns
    -------
    Report
        Its signal, build line and frames; empty fields for lines it lacks.
    """
    signal = re.search(r"^signal: (\S+)", text, re.MULTILINE)
    build = re.search(r"^build: (.*)$", text, re.MULTILINE)
    frames = []
    for line in text.splitlines():
        found = FRAME.match(line)
        if not found:
            continue
        label, address, image, load = found.groups()
        if image == "(the program)":
            # The loader gave the program no name: nothing to name it with.
            image, load = None, None
        frames.append(
            Frame(
                label,
                int(address, 16),
                image,
                int(load, 16) if load is not None and image is not None else None,
            )
        )
    return Report(
        signal=signal.group(1) if signal else "",
        build=build.group(1) if build else "",
        frames=tuple(frames),
    )


def _gnu_symbols(text: str) -> list[Symbol]:
    """The code symbols of GNU ld's map `text`.

    A symbol runs to the next one in its input section, the last to the
    section's end; several names at one address (a constructor's aliases)
    are one symbol, the first named. GNU ld lists only the link's global
    symbols, so a function of internal linkage (an anonymous namespace's, a
    static one, GCC's cold part) has no symbol line: in its own section
    (-ffunction-sections, as sqlearn's own code is built on Linux) it is
    named from the section's name; in an object without them it falls in
    the global function before it, whose owner is its own. Only ``.text``
    input sections hold code; the discarded ones come before `GNU_START`
    and are not read.
    """
    symbols: list[Symbol] = []
    section: tuple[str, int, int, str] | None = None
    names: list[tuple[int, str]] = []
    pending = ""

    def flush() -> None:
        if section is not None and section[0].startswith(".text"):
            name, start, size, source = section
            own = GNU_SECTION_FUNCTION.match(name)
            if not names and own and size > 0:
                symbols.append(Symbol(start, size, own.group(1), source))
            starts = sorted({a for a, _ in names})
            first = {}
            for address, name in names:
                first.setdefault(address, name)
            for i, address in enumerate(starts):
                end = starts[i + 1] if i + 1 < len(starts) else start + size
                if end > address:
                    symbols.append(
                        Symbol(address, end - address, first[address], source)
                    )
        names.clear()

    for line in text.split(GNU_START, 1)[-1].splitlines():
        if found := GNU_SYMBOL.match(line):
            if section is not None:
                names.append((int(found.group(1), 16), found.group(2)))
            continue
        if found := GNU_SECTION_REST.match(line):
            if pending:
                flush()
                section = (
                    pending,
                    int(found.group(1), 16),
                    int(found.group(2), 16),
                    found.group(3),
                )
                pending = ""
            continue
        flush()
        section = None
        if found := GNU_SECTION.match(line):
            name, address, size, source = found.groups()
            section = (name, int(address, 16), int(size, 16), source)
        elif found := GNU_SECTION_NAME.match(line):
            pending = found.group(1)
    flush()
    return symbols


class Map:
    """The linker's map of the module: its code symbols, by address.

    Parameters
    ----------
    text : str
        The map, as ld64 (macOS) or GNU ld (Linux) wrote it.
    """

    def __init__(self, text: str) -> None:
        if GNU_START in text:
            self._index(_gnu_symbols(text))
            return
        objects: dict[int, str] = {}
        symbols: list[Symbol] = []
        part = ""
        for line in text.splitlines():
            if line.startswith("# Object files:"):
                part = "objects"
            elif line.startswith("# Symbols:"):
                part = "symbols"
            elif line.startswith(("# Sections:", "# Dead Stripped Symbols:")):
                part = ""
            elif part == "objects":
                found = re.match(r"^\[ *(\d+)\] (.+)$", line)
                if found:
                    objects[int(found.group(1))] = found.group(2)
            elif part == "symbols":
                found = SYMBOL.match(line)
                if not found or found.group(4).startswith(NOT_CODE):
                    continue
                start, size = int(found.group(1), 16), int(found.group(2), 16)
                if size == 0:
                    continue
                source = objects.get(int(found.group(3)), "")
                symbols.append(Symbol(start, size, found.group(4), source))
        self._index(symbols)

    def _index(self, symbols: list[Symbol]) -> None:
        """Keep `symbols` sorted by address, for `symbol_at`."""
        symbols.sort(key=lambda s: s.start)
        self.symbols = symbols
        self._starts = [s.start for s in symbols]

    def symbol_at(self, offset: int) -> Symbol | None:
        """Return the symbol holding `offset` (from the load address).

        Parameters
        ----------
        offset : int
            A frame's address less the module's load address.

        Returns
        -------
        Symbol or None
            The symbol whose bytes hold it; None when none does.
        """
        at = bisect.bisect_right(self._starts, offset) - 1
        if at < 0:
            return None
        symbol = self.symbols[at]
        return symbol if offset < symbol.start + symbol.size else None


def owner_of_object(source: str) -> str:
    """Return whose code the map's object file `source` is.

    Parameters
    ----------
    source : str
        The object's path as the map gives it, relative to Bazel's execroot.

    Returns
    -------
    str
        ``sqlearn``, ``DuckDB``, ``nanobind``, ``cpptrace`` or ``unknown``.
    """
    if "cpptrace" in source:
        return "cpptrace"
    if "nanobind" in source:
        return "nanobind"
    if OURS.match(source):
        return "sqlearn"
    if DUCKDBS.match(source):
        return "DuckDB"
    return "unknown"


def owner_of_image(path: str) -> str:
    """Return whose code an image other than the module is.

    Parameters
    ----------
    path : str
        The image's path.

    Returns
    -------
    str
        ``Python`` for Python's library, program or one of its extension
        modules; ``system`` otherwise.
    """
    name = Path(path).name.lower()
    if (
        "python" in name
        or "Python.framework" in path
        or re.match(r".*\.cpython-\d+.*\.so$", name)
    ):
        return "Python"
    return "system"


def _outside_handler(frames: list[Named]) -> list[Named]:
    """The faulting instruction, then the stack without the handler's frames."""
    return [f for f in frames if f.label == "pc" or not f.name.startswith(HANDLER)]


def verdict(frames: list[Named]) -> str:
    """Say whose code most likely crashed, and what to do about it.

    The nearest frame to the fault that is sqlearn's or DuckDB's decides:
    the faulting instruction itself, else its nearest caller (a fault in a
    system function, memcpy say, is the caller's). The crash handler's own
    frames are left out.

    Parameters
    ----------
    frames : list of Named
        The report's frames, named, the faulting instruction first.

    Returns
    -------
    str
        One paragraph.
    """
    kept = _outside_handler(frames)
    fault = kept[0] if kept else None
    nearest = next((f for f in kept if f.owner in ("sqlearn", "DuckDB")), None)
    where = (
        f"{fault.name or 'an unnamed address'} ({fault.owner})"
        if fault
        else "an unknown place"
    )
    if nearest is None:
        return (
            "Neither sqlearn's nor DuckDB's code crashed: the fault is in "
            f"{where}, and no frame below the crash handler is theirs. Read "
            "the frames for who called it."
        )
    who = "DuckDB's" if nearest.owner == "DuckDB" else "sqlearn's"
    said = f"{who} code crashed: {nearest.name}"
    if nearest is not fault:
        said += f", in a call to {where}"
    if nearest.owner == "DuckDB":
        return f"{said}.\n{PLAIN_DUCKDB}"
    return f"{said}. It is sqlearn's to fix: the frames above show the path."


def _demangle(names: list[str]) -> dict[str, str]:
    """Demangle the map's names with c++filt, which drops one underscore."""
    if not names:
        return {}
    done = subprocess.run(
        ["c++filt"], input="\n".join(names), capture_output=True, text=True, check=True
    ).stdout.splitlines()
    return dict(zip(names, done, strict=True))


def _loaded_here(address: int, image: str, load: int) -> bool:
    """Whether `image` is loaded in this process at `load`, with `address`
    in it: a library of the system's shared cache, mapped at the same place
    in every process until the next boot."""
    if _dladdr is None:
        return False
    info = _DlInfo()
    if _dladdr(ctypes.c_void_p(address), ctypes.byref(info)) == 0:
        return False
    name = info.dli_fname.decode(errors="replace") if info.dli_fname else ""
    return name == image and info.dli_fbase == load


class _DlInfo(ctypes.Structure):
    """dladdr(3)'s answer."""

    _fields_ = [
        ("dli_fname", ctypes.c_char_p),
        ("dli_fbase", ctypes.c_void_p),
        ("dli_sname", ctypes.c_char_p),
        ("dli_saddr", ctypes.c_void_p),
    ]


def _dladdr_function() -> Callable[..., int] | None:
    """dladdr(3), from the system's C library; None on Windows, which has
    no such function and no C library to open by a null name."""
    if sys.platform == "win32":
        return None
    function = ctypes.CDLL(None).dladdr
    function.argtypes = [ctypes.c_void_p, ctypes.POINTER(_DlInfo)]
    function.restype = ctypes.c_int
    return function


_dladdr = _dladdr_function()


def _atos(image: str, load: int, addresses: list[int]) -> list[str]:
    """Name `addresses` of `image` with atos; an empty name when it cannot.

    A library loaded at the same place here (the system's shared cache, the
    same boot) is named through this process (``atos -p``), which reads the
    cache as loaded, its local symbols too; ``atos -o`` on the library's file
    names it wrong, the file on disk not being the cache's copy. Any other
    image is named from its file.
    """
    if all(_loaded_here(a, image, load) for a in addresses):
        command = ["atos", "-p", str(os.getpid())]
    else:
        command = ["atos", "-o", image, "-l", hex(load)]
    command += [hex(a) for a in addresses]
    try:
        out = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return ["" for _ in addresses]
    names = []
    for line in out.splitlines():
        # "name (in image) (file:line)" or "name (in image) + offset"; a bare
        # address when it knows none.
        name = re.sub(r" \(in [^)]*\).*$", "", line.strip())
        names.append("" if name.startswith("0x") else name)
    return (names + [""] * len(addresses))[: len(addresses)]


def _addr2line(image: str, load: int, addresses: list[int]) -> list[str]:
    """Name `addresses` of `image` with addr2line; an empty name when it cannot.

    addr2line reads the image's file and takes each address as its offset
    from the load address; it answers two lines per address, the function
    (``??`` when it knows none) and its file and line.
    """
    command = ["addr2line", "-f", "-C", "-e", image]
    command += [hex(a - load) for a in addresses]
    try:
        out = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return ["" for _ in addresses]
    lines = out.splitlines()[::2]
    names = ["" if line.strip() == "??" else line.strip() for line in lines]
    return (names + [""] * len(addresses))[: len(addresses)]


def _symbolise(image: str, load: int, addresses: list[int]) -> list[str]:
    """Name `addresses` of an image other than the module, as this system can."""
    if sys.platform == "darwin":
        return _atos(image, load, addresses)
    return _addr2line(image, load, addresses)


def name_frames(report: Report, symbols: Map) -> list[Named]:
    """Name each of `report`'s frames and say whose code it is.

    Parameters
    ----------
    report : Report
        The report.
    symbols : Map
        The module's map, from the build the report was written by.

    Returns
    -------
    list of Named
        One per frame, in the report's order.
    """
    found: dict[int, tuple[str, str]] = {}
    mangled: list[str] = []
    others: dict[tuple[str, int], list[int]] = {}
    for i, frame in enumerate(report.frames):
        if frame.image is None or frame.load is None:
            continue
        if Path(frame.image).name == MODULE:
            symbol = symbols.symbol_at(frame.address - frame.load)
            if symbol is not None:
                found[i] = (owner_of_object(symbol.source), symbol.name)
                mangled.append(symbol.name)
        else:
            others.setdefault((frame.image, frame.load), []).append(i)
    plain = _demangle(sorted(set(mangled)))
    out: dict[int, Named] = {}
    for i, (owner, name) in found.items():
        out[i] = Named(report.frames[i].label, owner, plain.get(name, name))
    for (image, load), indices in others.items():
        names = _symbolise(image, load, [report.frames[i].address for i in indices])
        for i, name in zip(indices, names, strict=True):
            out[i] = Named(report.frames[i].label, owner_of_image(image), name)
    return [
        out.get(i, Named(f.label, "unknown", "")) for i, f in enumerate(report.frames)
    ]


def _installed_build() -> str:
    """The build line of the sqlearn installed here."""
    from sqlearn import _native

    return _native.describe()


def _the_map(repo: Path) -> Path | None:
    """The module's map placed beside it, or None.

    That folder alone: a CMake build's folder under ``build/`` holds another
    link's map.
    """
    found = repo / MODULE_DIR / MAP_NAME
    return found if found.is_file() else None


def main(argv: list[str]) -> int:
    """Print the report `argv[0]`'s frames, named and owned, and the verdict.

    Parameters
    ----------
    argv : list of str
        The report's path, then optionally ``--map`` and a release's map.

    Returns
    -------
    int
        0 when it was read, 1 when it could not be (with a ``Fix:`` line).
    """
    given: Path | None = None
    if len(argv) == 3 and argv[1] == "--map":
        given, argv = Path(argv[2]), argv[:1]
    if len(argv) != 1:
        print(  # noqa: T201
            "Fix: just crash-report <the report's path> [--map <the release's map>]"
        )
        return 1
    report = parse(Path(argv[0]).read_text(encoding="utf-8", errors="replace"))
    if given is not None:
        return _read_with(report, given)
    here = _installed_build()
    if report.build != here:
        print(  # noqa: T201
            f"The report was written by the build\n  {report.build}\nand this "
            f"one is\n  {here}\nso its addresses name nothing here.\nFix: "
            "check out the commit the report's build names, then just build "
            "local module, and read it there; or pass --map with the map of the "
            "release that wrote it"
        )
        return 1
    map_path = _the_map(Path(__file__).resolve().parents[1])
    if map_path is None:
        print(  # noqa: T201
            f"There is no linker map of the module ({MODULE_DIR.as_posix()}/"
            f"{MAP_NAME}), so sqlearn's frames cannot be named.\nFix: just "
            "build local module, which places it beside the module"
        )
        return 1
    return _show(report, map_path)


def _read_with(report: Report, map_path: Path) -> int:
    """Read `report` with a release's map, if the map is of its build."""
    beside = map_path.with_name(f"{map_path.name}.build")
    if not beside.is_file():
        print(  # noqa: T201
            f"The map {map_path} has no build line beside it ({beside.name}), "
            "so whether it is the report's build cannot be checked.\nFix: "
            f"download {beside.name} from the release the map came from, into "
            "the map's folder"
        )
        return 1
    built = beside.read_text(encoding="utf-8").strip()
    if report.build != built:
        print(  # noqa: T201
            f"The report was written by the build\n  {report.build}\nand the "
            f"map is of\n  {built}\nso it would name the frames wrongly.\n"
            "Fix: pass --map with the map of the release whose build the "
            "report names"
        )
        return 1
    return _show(report, map_path)


def _show(report: Report, map_path: Path) -> int:
    """Print `report`'s frames named with the map at `map_path`, then the verdict."""
    frames = name_frames(
        report, Map(map_path.read_text(encoding="utf-8", errors="replace"))
    )
    print(f"{report.signal}, {report.build}")  # noqa: T201
    width = max((len(f.owner) for f in frames), default=0)
    for frame in frames:
        print(f"{frame.label} {frame.owner:<{width}} {frame.name}".rstrip())  # noqa: T201
    print()  # noqa: T201
    print(verdict(frames))  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
