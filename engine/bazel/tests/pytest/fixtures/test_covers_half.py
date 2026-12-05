"""One test that calls one of the two functions of the copy's package."""

import pkg


def test_used() -> None:
    """Calls the one function a test reaches."""
    assert pkg.used() == 1
