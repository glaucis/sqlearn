"""A slow_only target given `size = "medium"` is medium (engine/bazel/pytest.bzl).

Bazel gives a test its size's timeout when none is named: medium's is 300
seconds, where large's, the slow tier's own default, is 900.
"""

import os

import pytest


@pytest.mark.slow
def test_the_given_size_sets_the_timeout() -> None:
    """TEST_TIMEOUT is medium's 300 seconds, not large's 900."""
    assert os.environ.get("TEST_TIMEOUT") == "300"
