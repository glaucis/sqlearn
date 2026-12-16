"""The helper of the change tests (#115): read an input, and prove its data
key is the key a fresh full read gives, and moves exactly when it should."""

import _duckdb

from sqlearn import _native

# load binds no private name into sqlearn._native: ask the module.
_engine = _native.load(_duckdb.__file__)


def assert_key(data, *, changed, before):
    """Read `data` and check its key.

    The key must equal the oracle's (a fresh full read), so it is never
    stale; and it must equal `before` exactly when `changed` is false. The
    one `read` call is measured alone: it makes one full read today.

    Parameters
    ----------
    data : object
        What `sqlearn._native.read` takes.
    changed : bool
        Whether the key must differ from `before`.
    before : tuple or None
        The key of an earlier read, or None when there is none to compare.

    Returns
    -------
    tuple
        The key read.
    """
    start = _engine._full_reads()
    key = _native.read(data).key
    assert _engine._full_reads() - start == 1  # today each read hashes
    assert key == _engine._fresh_key(data)
    if before is not None:
        assert (key != before) == changed
    return key
