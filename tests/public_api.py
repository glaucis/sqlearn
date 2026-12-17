"""The public API, one name per line, as ``tests/public_api.txt`` records it.

Every name in ``sq.__all__`` and in the ``__all__`` of each submodule it
lists, with its ``inspect.signature`` (spec §3.9). ``just build local api``
writes the file; ``test_the_public_api_is_the_recorded_one`` compares. A
change to the public API changes the file, and its commit says why (ADR
0003, 0067).
"""

import inspect
import re
import sys
from pathlib import Path
from types import ModuleType

RECORD = Path(__file__).with_name("public_api.txt")
# What differs between runs or Python versions, and its one spelling here: a
# default's address (``<object object at 0x...>``, its digits in capitals on
# Windows), pathlib's module (``pathlib._local`` from 3.13), and ``typing.``
# before a name (3.14 drops it).
_SAME = (
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "0x..."),
    (re.compile(r"\bpathlib\._local\."), "pathlib."),
    (re.compile(r"\btyping\."), ""),
)


def _line(qualified: str, value: object) -> str:
    """Return `qualified` with its signature, or its type when it has none."""
    if callable(value):
        try:
            return f"{qualified}{inspect.signature(value)}"
        except (TypeError, ValueError):
            pass
    return f"{qualified}: {type(value).__name__}"


def _members(qualified: str, value: object) -> list[tuple[str, object]]:
    """Return the public methods of a group's instance, named under `qualified`.

    A group (``sqlearn._group.Group``) is an object whose methods are the
    public names (``sq.scale.standard``); anything else has none to add.
    """
    from sqlearn._group import Group

    if not isinstance(value, Group):
        return []
    return [
        (f"{qualified}.{name}", getattr(value, name))
        for name in sorted(dir(value))
        if not name.startswith("_") and callable(getattr(value, name))
    ]


def names() -> list[tuple[str, object]]:
    """Return every public name of the imported ``sqlearn`` and its object.

    ``sq.__all__``, each submodule's ``__all__``, and each public method of
    a group's instance, in the order ``render`` writes them.
    """
    import sqlearn

    found: list[tuple[str, object]] = []
    for name in sorted(sqlearn.__all__):
        value = getattr(sqlearn, name)
        found.append((f"sqlearn.{name}", value))
        if isinstance(value, ModuleType):
            for inner in sorted(getattr(value, "__all__", ())):
                inner_value = getattr(value, inner)
                found.append((f"sqlearn.{name}.{inner}", inner_value))
                found.extend(_members(f"sqlearn.{name}.{inner}", inner_value))
        else:
            found.extend(_members(f"sqlearn.{name}", value))
    return found


# The scikit-learn verbs a step does not have: the verbs are learn and apply
# for steps (ADR 0013, 0102).
_OTHER_VERBS = frozenset(
    {
        "fit",
        "fit_transform",
        "fit_predict",
        "learn_apply",
        "partial_fit",
        "transform",
        "inverse_transform",
    }
)


def _underscored(qualified: str) -> bool:
    """Whether a part of the dotted name starts or ends in ``_`` (not a dunder)."""
    for part in qualified.split("."):
        if part.startswith("__") and part.endswith("__"):
            continue
        if part.startswith("_") or part.endswith("_"):
            return True
    return False


def broken(named: list[tuple[str, object]], step_type: type | None = None) -> list[str]:
    """Return one line ``"<name>: <rule>"`` for each rule `named` breaks.

    The rules a check can decide are on ``docs/architecture/api.md``. With no
    `step_type`, ``sqlearn.Step`` is taken when the package has it, and the
    step rules are skipped when it has none.
    """
    if step_type is None:
        import sqlearn

        step_type = getattr(sqlearn, "Step", None)
    lines = []
    for qualified, value in named:
        if isinstance(value, ModuleType):
            continue
        if _underscored(qualified):
            lines.append(
                f"{qualified}: a public name neither starts nor ends in an underscore"
            )
        if step_type is None:
            continue
        step = isinstance(value, type) and issubclass(value, step_type)
        step = step or (not isinstance(value, type) and isinstance(value, step_type))
        if not step:
            continue
        for method in sorted(dir(value)):
            if method in _OTHER_VERBS:
                lines.append(
                    f"{qualified}: a step has no method {method}; the verbs are "
                    "learn and apply"
                )
        if not hasattr(value, "learned"):
            lines.append(f"{qualified}: a step has `.learned`")
    return lines


def render() -> str:
    """Return the public API of the imported ``sqlearn``, one line a name."""
    lines = []
    for qualified, value in names():
        if isinstance(value, ModuleType):
            lines.append(f"{qualified}: module")
        else:
            lines.append(_line(qualified, value))
    text = "\n".join(lines) + "\n"
    for pattern, spelling in _SAME:
        text = pattern.sub(spelling, text)
    return text


if __name__ == "__main__":
    RECORD.write_text(render(), encoding="utf-8")
    sys.stdout.write(f"wrote {RECORD}\n")
