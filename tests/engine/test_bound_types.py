"""Every nanobind type of sqlearn's own has its live instances counted, since
nanobind's leak report is silenced for the domain sqlearn shares with
duckdb-python (docs/architecture/testing.md)."""

import re
from pathlib import Path

BINDINGS = Path(__file__).resolve().parents[2] / "engine" / "src" / "bindings"

BOUND_TYPE = re.compile(r"\bnb::(?:class_|enum_|exception)\b")
"""How the bindings bind a type of their own."""

TYPE_NAME = re.compile(
    r"\bnb::(?:class_|enum_|exception)\s*<[^>]*>\s*\(\s*\w+\s*,\s*\"(?P<name>[^\"]+)\""
)
"""The Python name a binding gives its type, on the line that binds it."""

COUNTED = {"Aggregate": "_live_aggregates", "Selector": "_live_selectors"}
"""Each type bound, by its Python name, and the hook that counts its live
instances, which its leak test reads (tests/library/test_selectors.py)."""


def test_each_bound_type_has_a_count_of_its_own():
    """A new type fails here until it gets a count and a leak test."""
    sources = sorted(BINDINGS.rglob("*.[ch]pp"))
    assert sources, f"no C++ file under {BINDINGS}: the test would check nothing"
    found = {}
    for path in sources:
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if BOUND_TYPE.search(line):
                named = TYPE_NAME.search(line)
                where = f"{path.relative_to(BINDINGS.parents[2])}:{n}"
                found[named["name"] if named else where] = where
    assert sorted(found) == sorted(COUNTED), (
        f"engine/src/bindings binds {sorted(found)}, and counts {sorted(COUNTED)}.\n"
        "Fix: count the new type's live instances (a hook as _live_selectors), "
        "test that none outlives its last reference, as "
        "tests/library/test_selectors.py does, then add it to COUNTED"
    )
    text = "\n".join(path.read_text() for path in sources)
    for name, hook in COUNTED.items():
        assert f'"{hook}"' in text, f"{name}'s count, {hook}, is not bound"
