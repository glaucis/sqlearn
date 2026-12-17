"""The helper of the change tests (#115): read an input, and prove its data
key is the key a fresh full read gives, and moves exactly when it should."""

import _duckdb

from sqlearn import _native

# load binds no private name into sqlearn._native: ask the module.
_engine = _native.load(_duckdb.__file__)


def assert_key(data, *, changed, before, reads=1):
    """Read `data` and check its key.

    The key must equal the oracle's (a fresh full read), so it is never
    stale; and it must equal `before` exactly when `changed` is false. The
    one `read` call is measured alone: it makes one full read, or none when
    the memory of signs knew the source unwritten since its last key.

    Parameters
    ----------
    data : object
        What `sqlearn._native.read` takes.
    changed : bool
        Whether the key must differ from `before`.
    before : tuple or None
        The key of an earlier read, or None when there is none to compare.
    reads : int or None
        The full reads the `read` call must make exactly: 1, a hash, unless
        the test says 0, a key recalled. None allows either, for the
        Hypothesis state machine alone, whose model does not follow the
        signs; a test with a fixed script states its count.

    Returns
    -------
    tuple
        The key read.
    """
    start = _engine._full_reads()
    key = _native.read(data).key
    # A table nobody wrote to since its last key, or a view nobody wrote
    # under, is recalled, not hashed (#115 part 3); every other read hashes
    # once. The key itself is checked
    # against the oracle below either way.
    made = _engine._full_reads() - start
    assert made in (0, 1)
    if reads is not None:
        assert made == reads, f"{made} full reads, expected {reads}"
    assert key == _engine._fresh_key(data)
    if before is not None:
        assert (key != before) == changed
    return key
