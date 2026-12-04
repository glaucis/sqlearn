"""A test run in tree mode lies in the checkout, not in a copy."""

from pathlib import Path


def test_its_file_lies_in_the_checkout() -> None:
    """Its real path's root holds MODULE.bazel, and no output folder of Bazel."""
    real = Path(__file__).resolve()
    assert (real.parents[5] / "MODULE.bazel").is_file(), real
    assert "bazel-out" not in real.parts, real
