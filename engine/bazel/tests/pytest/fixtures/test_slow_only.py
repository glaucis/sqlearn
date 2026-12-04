"""Tests of the slow tier alone, as a file of a slow_only target holds."""

import pytest


@pytest.mark.slow
def test_slow_one() -> None:
    """Passes, in the slow tier."""
    assert True


@pytest.mark.slow
def test_slow_two() -> None:
    """Passes, in the slow tier."""
    assert True
