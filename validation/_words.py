"""How a command's words are read: ``just <task> <where> <what ...> [depth]``.

Three checks, the same for every task (docs/specs/justfile.md §5.4): the first
word is the place, a system's processor being part of it; the last word is the
depth when it is one; every word between is a type of the task. Anything else
is refused with what to type instead, so a slip never runs the wrong thing.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

DEPTHS = ("fast", "deep", "sweep")
"""How far earlier passes are trusted; the first is the default."""

TIERS = {"fast": "change", "deep": "full", "sweep": "full"}
"""Each depth as a tier of ``bazel.yml`` on GitHub: ``fast`` the by-change
tier, ``deep`` and ``sweep`` the full tier, every row afresh (part 7b's ruling
15: a runner keeps no record to compare a sweep with)."""

SYSTEMS = {
    "macos": ("arm64",),
    "linux": ("x64", "arm64"),
    "windows": ("x64", "arm64"),
}
"""Each system on GitHub's runners and the processors it has there."""

NAMES = {"macos": "macOS", "linux": "Linux", "windows": "Windows"}
"""Each system as a sentence names it."""

PROCESSORS = ("x64", "arm64")
"""The processors, by our own two words (ADR 0083)."""

MACHINES = ("linux-vm", "windows-vm")
"""The machines on this Mac: ``linux-vm`` the Linux one
(``validation/_linux_vm.py``), ``windows-vm`` the Windows one
(``validation/_windows_vm.py``)."""

PLACES = ("local", *SYSTEMS, "everywhere", *MACHINES)
"""The words a command's place may start with."""

RESERVED = frozenset({*DEPTHS, *PLACES, *PROCESSORS, "all"})
"""The words with a meaning of their own: no type has one as its name."""

RENAMED = {"preset": "flavor"}
"""The options that took another name, each by its old one: ``preset=``
named a CMake preset, ``flavor=`` names Bazel's config (``.bazelrc``)."""


class Refused(Exception):  # noqa: N818
    """A command that runs nothing; its text is what the user reads."""


@dataclass(frozen=True)
class Words:
    """A command's words, read.

    Attributes
    ----------
    places : tuple of str
        ``("local",)``, a machine's (``("linux-vm",)``,
        ``("windows-vm",)``), or each runner's place, as
        ``linux-x64``.
    types : tuple of str
        The types, each once, in the task's own order; none for ``verify``.
    depth : str
        ``fast``, ``deep`` or ``sweep``.
    """

    places: tuple[str, ...]
    types: tuple[str, ...]
    depth: str


def _place(task: str, words: Sequence[str]) -> tuple[tuple[str, ...], list[str]]:
    """Return the places `words` starts with, and the words after them."""
    known = ", ".join(PLACES)
    if not words:
        msg = f"say where: just {task} <{'|'.join(PLACES)}> ..."
        raise Refused(msg)
    first, *rest = words
    if first in SYSTEMS:
        processors = SYSTEMS[first]
        if rest and rest[0] in PROCESSORS:
            chosen = rest.pop(0)
            if chosen not in processors:
                has = " and ".join(processors)
                msg = f"{NAMES[first]} has {has} alone, not {chosen}"
                raise Refused(msg)
            processors = (chosen,)
        return tuple(f"{first}-{p}" for p in processors), rest
    if first == "everywhere":
        return tuple(f"{s}-{p}" for s, ps in SYSTEMS.items() for p in ps), rest
    if first in ("local", *MACHINES):
        return (first,), rest
    msg = f"{first} is not a place: the first word says where ({known})"
    raise Refused(msg)


def _listed(task: str, types: Sequence[str]) -> str:
    """Return the sentence naming the types of `task`."""
    return f"the types of {task}: {', '.join(types)}"


def _refuse_word(task: str, word: str, types: Sequence[str]) -> Refused:
    """Return the refusal of `word`, which is no type of `task`."""
    if word in DEPTHS:
        why = f"{word} is the depth, and comes last"
    elif word in PROCESSORS:
        why = f"{word} follows a system: just {task} linux {word} ..."
    elif word in PLACES:
        why = f"{word} is a place, and comes first"
    else:
        why = f"{word} is not a type of {task}"
    return Refused(f"{why}; {_listed(task, types)}")


def read(task: str, words: Sequence[str], types: Sequence[str] | None) -> Words:
    """Read the words after `task`.

    Parameters
    ----------
    task : str
        The first word of the command, as the messages name it.
    words : sequence of str
        The words typed after it.
    types : sequence of str or None
        The task's types, in its own order; None for ``verify``, which takes
        none.

    Returns
    -------
    Words
        The places, the types and the depth.

    Raises
    ------
    Refused
        When the words are not a command; nothing is to run.
    ValueError
        When a type has a reserved word as its name.
    """
    clash = sorted(RESERVED & set(types or ()))
    if clash:
        msg = f"a type of {task} has a reserved word as its name: {', '.join(clash)}"
        raise ValueError(msg)
    options = [w for w in words if "=" in w]
    if options:
        others = [w for w in words if "=" not in w]
        msg = (
            f"{options[0]} is an option, and stands before the task.\n"
            f"Fix: write it before the task: "
            f"just {' '.join([*options, task, *others])}"
        )
        raise Refused(msg)
    places, rest = _place(task, words)
    depth = rest.pop() if rest and rest[-1] in DEPTHS else DEPTHS[0]
    if types is None:
        if rest:
            msg = f"{task} takes no type, it means everything: not {rest[0]}"
            raise Refused(msg)
        return Words(places, (), depth)
    for word in rest:
        if word != "all" and word not in types:
            raise _refuse_word(task, word, types)
    if not rest:
        msg = f"nothing runs with no type named; {_listed(task, types)}, all"
        raise Refused(msg)
    chosen = tuple(t for t in types if "all" in rest or t in rest)
    return Words(places, chosen, depth)


def options(environ: Mapping[str, str], defaults: Mapping[str, str]) -> dict[str, str]:
    """Return each option a command was given, else its default.

    ``just flavor=tsan test local engine`` sets the justfile's variable,
    exported as ``SQ_FLAVOR``. An option of an old name is empty unless
    typed.

    Parameters
    ----------
    environ : mapping of str to str
        The environment the command runs in.
    defaults : mapping of str to str
        Each option the command takes, with its default.

    Returns
    -------
    dict of str to str
        Each option of `defaults` with its value.

    Raises
    ------
    Refused
        When an option of an old name (``RENAMED``) is given.
    """
    for old, new in RENAMED.items():
        given = environ.get(f"SQ_{old.upper()}", "")
        if given:
            msg = (
                f"{old}= is {new}= now, the name of Bazel's config.\n"
                f"Fix: just {new}={given} ..."
            )
            raise Refused(msg)
    return {
        name: environ.get(f"SQ_{name.upper()}", default)
        for name, default in defaults.items()
    }
