"""GitHub's places: each one's runner, its environment, and whether it is staged.

``just <task> linux ...`` starts ``bazel.yml`` on the places of ``BAZEL``;
the prepare action writes a place's environment into its job (``env``).

The one table the Mac, the runners and the workflows' tests read
(docs/specs/archived/github-actions.md). It imports the standard library
only: a runner reads it before it has an environment.
"""

import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Place:
    """One of GitHub's runners, by our name for it.

    Attributes
    ----------
    name : str
        The system and the processor, as ``linux-x64``.
    runner : str
        The label GitHub serves it under.
    env : mapping of str to str
        The environment its jobs are given.
    staged : bool
        Whether it is left out of ``everywhere``, being brought up.
    """

    name: str
    runner: str
    env: Mapping[str, str] = field(default_factory=dict)
    staged: bool = False


# The locked Clang compiles everything on Linux (ADR 0085); a job's own
# compiles outside Bazel find it here.
_LOCKED = Path(__file__).resolve().parents[1] / "tools/.pixi/envs/default/bin"
_CLANG = {"CC": str(_LOCKED / "clang"), "CXX": str(_LOCKED / "clang++")}
# The image has MinGW's gcc too: a compile outside Bazel takes MSVC's cl,
# with Ninja (run 46338800539).
_MSVC = {"CC": "cl", "CXX": "cl", "CMAKE_GENERATOR": "Ninja"}

PLACES: dict[str, Place] = {
    place.name: place
    for place in (
        Place("macos-arm64", "xcode-27"),
        Place("linux-x64", "ubuntu-24.04", _CLANG),
        Place("linux-arm64", "ubuntu-24.04-arm", _CLANG),
        # Outside `everywhere` until the port resumes (#89).
        Place("windows-x64", "windows-2025", _MSVC, staged=True),
        Place("windows-arm64", "windows-11-arm", _MSVC, staged=True),
    )
}
"""Each place by its name, in the order the words give them."""

BAZEL = ("macos-arm64", "linux-x64", "linux-arm64", "windows-x64", "windows-arm64")
"""The places ``bazel.yml`` builds and tests on, each its runner's label once
(``tests/checks/test_actions.py`` holds its ``runs-on`` to them); macOS on
GitHub's ``xcode-27`` since part 7b's task 11, its Xcode the one
``tools/expected.toml`` names for the runner."""

REFUSED = 2
"""The code of words that are no command, ``validation._command``'s."""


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


def cli(argv: Sequence[str], env: Mapping[str, str]) -> int:
    """Write a place's environment into the job's, for the steps after it.

    Parameters
    ----------
    argv : sequence of str
        ``env <place>``.
    env : mapping of str to str
        The environment, ``GITHUB_ENV`` the file GitHub reads.

    Returns
    -------
    int
        0; ``REFUSED`` for other words or a place that does not exist,
        nothing written.
    """
    if len(argv) != 2 or argv[0] != "env":
        print("usage: python -m validation._places env <place>", file=sys.stderr)  # noqa: T201
        return REFUSED
    place = argv[1]
    if place not in PLACES:
        print(f"{place} is not a place", file=sys.stderr)  # noqa: T201
        return REFUSED
    lines = [f"{k}={v}\n" for k, v in PLACES[place].env.items()]
    with Path(env["GITHUB_ENV"]).open("a", encoding="utf-8") as out:
        out.writelines(lines)
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:], os.environ))
