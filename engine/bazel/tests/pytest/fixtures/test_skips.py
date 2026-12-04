"""One test that skips, beside one that passes."""

import pytest


def test_passes() -> None:
    """Passes."""
    assert True


def test_skips() -> None:
    """Skips, as a test does that finds no tool."""
    pytest.skip("no tool here")
