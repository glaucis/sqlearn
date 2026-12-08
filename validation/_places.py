"""GitHub's places: each one's runner, and what runs there on which machine.

``just <task> linux ...`` starts ``bazel.yml`` on the places of ``BAZEL``;
the machines and their stages are the old ``run.yml``'s, until part 7b's
task 13 deletes it.

The one table the Mac, the runners, the workflows' tests and the caches' slots
read (docs/specs/archived/github-actions.md). It imports the standard library only: a
runner reads it before it has an environment.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from validation import _words

SLOTS = ("wheel", "site")
"""The caches' slots beside the machines' own names."""


@dataclass(frozen=True)
class Stage:
    """One command of a stage, without its place and its depth.

    Attributes
    ----------
    words : tuple of str
        The task, then its types.
    options : tuple of str
        The options before the task, as ``flavor=release``.
    depth : str
        Its depth whatever the run's is; none is the run's.
    """

    words: tuple[str, ...]
    options: tuple[str, ...] = ()
    depth: str = ""


@dataclass(frozen=True)
class Machine:
    """One runner's work in a whole place.

    Attributes
    ----------
    name : str
        One word; the name of its cache's slot.
    stages : tuple of tuple of Stage
        In order: a failed stage stops those after it.
    minutes : int
        Its timeout.
    """

    name: str
    stages: tuple[tuple[Stage, ...], ...]
    minutes: int = 360


@dataclass(frozen=True)
class Place:
    """One of GitHub's runners, by our name for it.

    Attributes
    ----------
    name : str
        The system and the processor, as ``linux-x64``.
    runner : str
        The label GitHub serves it under.
    machines : tuple of Machine
        What a whole run of the place is.
    env : mapping of str to str
        The environment its builds need.
    wheel : bool
        Whether a wheel is built there.
    staged : bool
        Whether it is left out of ``everywhere``, being brought up.
    """

    name: str
    runner: str
    machines: tuple[Machine, ...]
    env: Mapping[str, str] = field(default_factory=dict)
    wheel: bool = True
    staged: bool = False


# At fast: a runner starts empty, and deep would only empty it again.
_MODULE = (Stage(("build", "module"), depth="fast"),)

_MACOS = (
    Machine(
        "proof",
        (
            _MODULE,
            (
                Stage(("check", "all")),
                Stage(("test", "python", "engine", "sql")),
                Stage(("validate", "all")),
            ),
            (Stage(("build", "engine", "docs")),),
        ),
    ),
    # Coverage runs the Python tests, so the slow tools need the module too.
    Machine(
        "slow",
        (
            _MODULE,
            (Stage(("test", "sanitize", "leaks", "fuzz", "coverage", "mutate")),),
        ),
    ),
)

_LINUX = (
    Machine(
        "proof",
        (
            _MODULE,
            (
                Stage(("check", "lockfile")),
                Stage(("test", "engine", "sanitize", "python"), ("flavor=release",)),
            ),
        ),
    ),
)

_WINDOWS = (
    Machine(
        "proof",
        (
            _MODULE,
            (
                Stage(("test", "engine"), ("flavor=release",)),
                Stage(("test", "engine"), ("flavor=debug",)),
                Stage(("test", "engine"), ("flavor=dev",)),
                Stage(("test", "python")),
            ),
        ),
    ),
)

# The locked Clang compiles everything on Linux (ADR 0085). The engine's CMake takes
# it by itself; the compiler's stamp, and so each cache's key, read it here.
_LOCKED = Path(__file__).resolve().parents[1] / "tools/.pixi/envs/default/bin"
_CLANG = {"CC": str(_LOCKED / "clang"), "CXX": str(_LOCKED / "clang++")}
# The image has MinGW's gcc too, and scikit-build-core would take Visual
# Studio's generator, which ccache does not work through (run 46338800539).
_MSVC = {"CC": "cl", "CXX": "cl", "CMAKE_GENERATOR": "Ninja"}

PLACES: dict[str, Place] = {
    place.name: place
    for place in (
        Place("macos-arm64", "xcode-27", _MACOS),
        Place("linux-x64", "ubuntu-24.04", _LINUX, _CLANG),
        Place("linux-arm64", "ubuntu-24.04-arm", _LINUX, _CLANG),
        # Outside `everywhere` until the port resumes (#89).
        Place("windows-x64", "windows-2025", _WINDOWS, _MSVC, staged=True),
        Place("windows-arm64", "windows-11-arm", _WINDOWS, _MSVC, staged=True),
    )
}
"""Each place by its name, in the order the words give them."""

BAZEL = ("macos-arm64", "linux-x64", "linux-arm64", "windows-x64", "windows-arm64")
"""The places ``bazel.yml`` builds and tests on, each its runner's label once
(``tests/checks/test_actions.py`` holds its ``runs-on`` to them); macOS on
GitHub's ``xcode-27`` since part 7b's task 11, its Xcode the one
``tools/expected.toml`` names for the runner. The stages above are
``run.yml``'s and ``verify.yml``'s until task 13 deletes them."""


def machine(place: str, name: str) -> Machine:
    """Return one machine of a place.

    Parameters
    ----------
    place : str
        The place.
    name : str
        The machine's name.

    Returns
    -------
    Machine
        The machine.

    Raises
    ------
    Refused
        When the place, or the machine there, does not exist.
    """
    if place in PLACES:
        for one in PLACES[place].machines:
            if one.name == name:
                return one
    msg = f"{place} has no machine {name}"
    raise _words.Refused(msg)


def chosen(places: Sequence[str]) -> tuple[list[str], list[str]]:
    """Return the places to run of those named, and those left out.

    Parameters
    ----------
    places : sequence of str
        The places a command's words name.

    Returns
    -------
    tuple of (list of str, list of str)
        A staged place is left out when an unstaged one is named beside it, as
        ``everywhere`` does; a system's own name runs it.
    """
    ready = [p for p in places if not PLACES[p].staged]
    if not ready:
        return list(places), []
    return ready, [p for p in places if PLACES[p].staged]
