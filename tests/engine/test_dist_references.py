"""The 4-ULP gate's points through sqlearn's own duckdb module on every
place, Windows included, where no validation runner runs (part 8a's rulings
9 and 10; spec §4.4 of docs/specs/native-engine-phase-3b.md, as amended):
mpmath's committed references (validation/sqlearn/dist/dist.references.json.gz)
against the 32 functions' answers, with `validate_dist`'s own measure, bar
and open list.
"""

from typing import Any

import pytest

from validation.sqlearn.dist import references, validate_dist


@pytest.fixture(scope="module")
def data() -> dict[str, Any]:
    """The committed references."""
    return references.read()


def test_the_references_are_the_writers_grid(data: dict[str, Any]) -> None:
    """The file holds the grid the writer makes now, at its version, its
    values as written."""
    assert validate_dist.drift(data) == []


def test_every_point_is_within_the_bar_or_listed(data: dict[str, Any]) -> None:
    """Each answer is within 4 ULPs of mpmath's value, or its point is on
    the open list (or ruled) for this place; no listed point is within the
    bar, measured past its listed ULPs, or off the grid."""
    where = validate_dist.place()
    found = validate_dist.findings(validate_dist.measure(data), where)
    assert not found, validate_dist.report(found, where)


def test_the_file_covers_the_32_functions_in_both_precisions(
    data: dict[str, Any],
) -> None:
    """Every function has double points and float points of its own."""
    names = {
        f"sqlearn_{family}_{kind}"
        for family in references.FAMILIES
        for kind in references.KINDS
    }
    assert len(names) == 32
    by = references.points(data)
    for precision in references.PRECISIONS:
        assert set(by[precision]) == names


def test_the_cpp_float_references_are_the_files(data: dict[str, Any]) -> None:
    """The C++ header of the float points (test_f32.cpp's references) is the
    one `references.write` makes from the committed file."""
    assert references.FLOAT_HEADER.read_text(encoding="utf-8") == (
        references.float_header(data)
    ), "Fix: just build local results, then commit f32_references.hpp"
