"""Seven tests that pass: a file split into shards."""

import pytest


@pytest.mark.parametrize("case", range(7))
def test_case(case: int) -> None:
    """Passes."""
    assert case >= 0
