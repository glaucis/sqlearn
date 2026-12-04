"""Three tests, the first's id the start of the second's.

pytest's `--deselect` of the first drops the second too.
"""


def test_a() -> None:
    """Passes."""
    assert True


def test_a_b() -> None:
    """Passes."""
    assert True


def test_c() -> None:
    """Passes, so the run is not empty."""
    assert True
