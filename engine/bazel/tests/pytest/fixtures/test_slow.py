"""One test of the slow tier, beside one that is not."""

import pytest


def test_fast() -> None:
    """Passes."""
    assert True


@pytest.mark.slow
def test_slow() -> None:
    """Passes, in the slow tier."""
    assert True
