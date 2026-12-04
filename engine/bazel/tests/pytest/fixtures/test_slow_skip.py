"""A test of the slow tier that skips, beside one that is not and passes."""

import pytest


def test_fast() -> None:
    """Passes."""
    assert True


@pytest.mark.slow
def test_slow_skips() -> None:
    """Skips, in the slow tier."""
    pytest.skip("no tool here")
