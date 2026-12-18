"""Fixtures of the library's Python tests that count and check reads (#115).

`reads` counts the content hashes (full reads) since the test began;
`oracle` gives the data key of an input as a fresh full read.
"""

import _duckdb
import pytest

from sqlearn import _native

# load binds no private name into sqlearn._native: ask the module.
_engine = _native.load(_duckdb.__file__)
# The tests run the release build, which leaves built-in steps' declarations
# unchecked: here a wrong one is raised as sqlearn's bug, so a test catches
# it (#126).
_engine._check_built_ins(True)


@pytest.fixture
def reads():
    """Return a function giving the full reads since the test began.

    A test measures around its `read` calls only, never around the oracle's
    own read.
    """
    start = _engine._full_reads()
    return lambda: _engine._full_reads() - start


@pytest.fixture
def oracle():
    """Return a function giving the key a fresh full read of the input gives."""
    return _engine._fresh_key
