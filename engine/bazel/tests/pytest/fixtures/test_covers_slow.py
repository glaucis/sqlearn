"""A fast test and a slow one, each calling its own function of `pkg`."""

import pkg
import pytest


def test_fast() -> None:
    """Calls the function the fast tests reach."""
    assert pkg.used() == 1


@pytest.mark.slow
def test_slow() -> None:
    """Calls the function only the slow tests reach."""
    assert pkg.unused() == 2
