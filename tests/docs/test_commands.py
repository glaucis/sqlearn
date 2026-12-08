"""Every command the docs and the messages name is one that exists.

Run by ``check local links`` when a Markdown file or the justfile changed, and
with the tooling tests.
"""

import re

from tests import _justfile

TASKS = ("check", "test", "validate", "build", "fmt", "fetch", "bench", "clean")
TASKS += ("verify",)
"""The words that take a place, so are never a whole command."""

CURRENT = (
    "CLAUDE.md",
    "README.md",
    "THIRD_PARTY.md",
    "docs/architecture/*.md",
    ".github/**/*.yml",
    ".githooks/*",
    "engine/bazel/duckdb/CMakeLists.txt",
    "engine/cmake/*.cmake",
    "pyproject.toml",
    "validation/*.py",
    "just/*.just",
)
"""What describes the commands as they are; a spec or a plan is history."""


def test_nothing_that_is_current_names_a_command_that_is_gone():
    """``just <word>`` is a public recipe, and no old name stands in backticks;
    and a task is never named as a whole command, which says no place."""
    recipes = _justfile.dump()["recipes"]
    dashed = [name for name in _justfile.OLD if "-" in name]
    gone = re.compile(rf"`(?:{'|'.join(map(re.escape, dashed))})`")
    typed = re.compile(r"[`'\"(]just ((?:[a-z]+=\S+ )*)([a-z_][a-z0-9_-]*)")
    bare = re.compile(rf"`just (?:{'|'.join(TASKS)})`")
    wrong = []
    for spec in CURRENT:
        for path in sorted(_justfile.REPO.glob(spec)):
            text = path.read_text(encoding="utf-8")
            for match in typed.finditer(text):
                if match.group(2) not in recipes:
                    wrong.append(f"{path.name}: {match.group(0)}")
            for other in (gone, bare):
                wrong += [f"{path.name}: {m.group(0)}" for m in other.finditer(text)]
    assert not wrong, "\n".join(wrong)
