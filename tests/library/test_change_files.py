"""A local file or glob never gives a stale data key (#115, spec §4.6).

A file is keyed by every fact its file system keeps (path, size, times,
identity, device). Each test reads before and after a change with
`assert_file_key`: the key must be the key a fresh full read gives (never
stale), and must differ from the key before when the content differs. The
trial (T13) found these ways a file changes. A file whose modification or
change time is within 10 seconds of the read is too fresh to trust its facts:
its key holds its bytes' hash too, so a rewrite under one clock tick is seen."""

import hashlib
import os
import shutil
import sys
from pathlib import Path
from typing import cast

import _duckdb
import pytest

from sqlearn import _native
from sqlearn.errors import SqlearnError

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)

_T0 = 1_000_000_000_000_000_000  # a modification time, in nanoseconds


_MARGIN = 10.0  # the too-fresh rule's margin, in seconds


@pytest.fixture(autouse=True)
def _fresh_session():
    """Each test starts and leaves the session, and the too-fresh margin, at
    their defaults."""
    engine._reset_session()
    engine._set_fresh_margin(_MARGIN)
    yield
    engine._set_fresh_margin(_MARGIN)
    engine._reset_session()


@pytest.fixture(params=["fresh", "facts"])
def freshness(request):
    """Run a change test twice: with every file too fresh, as each is when
    just written (its key holds its bytes' hash), and with the margin 0, so
    its facts alone decide (its key holds no hash). Yields the mode."""
    global _facts_alone
    _facts_alone = request.param == "facts"
    if _facts_alone:
        engine._set_fresh_margin(0)
    yield request.param
    _facts_alone = False


def _write(path, text, mtime_ns):
    """Write `text`'s bytes as given and set the modification time."""
    path.write_bytes(text.encode())
    os.utime(path, ns=(mtime_ns, mtime_ns))


def _sha256(path):
    """Return the lowercase hex SHA-256 of a file's bytes."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def assert_same_as_oracle(key, oracle):
    """Check a file key against the oracle's (a fresh read, the memory
    bypassed). They are equal, but for one difference the rule allows: a
    file learned too fresh keeps its bytes' hash in its key for as long as
    its facts stay the same, while the oracle, remembering nothing, keys it
    by its facts alone once it is no longer fresh. There every fact must be
    equal, and the hash the reader gave must be the file's bytes' now."""
    assert key[0] == oracle[0] == "file"
    assert len(key[1]) == len(oracle[1])
    for entry, expected in zip(key[1], oracle[1], strict=True):
        assert entry[:8] == expected[:8]
        if entry[8] != expected[8]:
            assert expected[8] is None, (entry, expected)
            assert entry[8] == _sha256(entry[0])
        assert entry[9] == expected[9]


_facts_alone = False  # set by `freshness`: no key may hold a hash


def assert_file_key(data, *, changed, before):
    """Read `data`; its key must be the oracle's and differ from `before`
    exactly when `changed` (a file is keyed by its stat: no full read)."""
    key = _native.read(data).key
    assert_same_as_oracle(key, engine._fresh_key(data))
    if _facts_alone:
        files = cast("tuple[tuple[object, ...], ...]", key[1])
        assert all(entry[8] is None for entry in files), key
    if before is not None:
        assert (key != before) == changed
    return key


def _only_entry(data):
    """Return the one match's entry of the file key `read` gives `data`."""
    files = cast("tuple[tuple[object, ...], ...]", _native.read(data).key[1])
    (entry,) = files
    return entry


def _rows(data):
    """Return the rows `read` gives for `data`."""
    return _native.read(data).relation.fetchall()


@pytest.fixture(params=["file", "glob"])
def shape(request, tmp_path):
    """A folder with `d1.csv` (and `d2.csv`), and what names them.

    Returns a tuple: the path of the file under test, and a
    function giving the input (the file as a path, or a glob over the folder).
    """
    folder = tmp_path
    target = folder / "d1.csv"
    if request.param == "file":
        return target, lambda: target
    _write(folder / "d2.csv", "a\n9\n", _T0)
    return target, lambda: str(folder / "d*.csv")


def test_a_file_touched_without_change_keeps_its_content(shape, freshness):
    """Setting the modification time again changes no byte: the key may move,
    and is the key a fresh read gives; the content reads the same.
    Break: `file_key` (keys.cpp) keeps a key from before the touch, a cache
    of the stat, so the key is no longer the oracle's.
    """
    target, data = shape
    _write(target, "a\n1\n", _T0)
    before = _rows(data())
    assert_file_key(data(), changed=False, before=None)
    os.utime(target, ns=(_T0 + 5_000_000_000, _T0 + 5_000_000_000))
    assert_file_key(data(), changed=False, before=None)
    assert _rows(data()) == before


def test_a_file_replaced_by_rename_gets_a_new_key(shape, freshness):
    """A new file of another size, with the same modification time, renamed
    over the old one: a new key, and the key is the oracle's.
    Break: `file_key` (keys.cpp) drops the size from `FileStat` (`size * 0`).
    """
    target, data = shape
    folder = target.parent
    _write(target, "a\n1\n", _T0)
    first = assert_file_key(data(), changed=False, before=None)
    other = folder / "new.tmp"
    _write(other, "a\n1\n2\n3\n", _T0)
    os.replace(other, target)
    second = assert_file_key(data(), changed=True, before=first)
    assert second != first
    assert (1,) in _rows(data())
    assert (3,) in _rows(data())


def test_a_file_deleted_and_made_anew_gets_a_new_key(shape, freshness):
    """The file is deleted, then made again with other content: a new key.
    Break: `file_key` (keys.cpp) drops the modification time from
    `FileStat`, so a new file of the same size keeps the key (this test's
    new file has the same size, as the sizes `"1"` and `"2"` are one byte).
    """
    target, data = shape
    _write(target, "a\n1\n", _T0)
    first = assert_file_key(data(), changed=False, before=None)
    target.unlink()
    if isinstance(data(), Path):
        with pytest.raises(Exception, match=r"(?i)no file|not exist|not found"):
            _native.read(data())
    _write(target, "a\n2\n", _T0 + 3_000_000_000)
    second = assert_file_key(data(), changed=True, before=first)
    assert second != first
    assert (2,) in _rows(data())


def test_a_glob_gaining_or_losing_a_file_gets_a_new_key(tmp_path, freshness):
    """A glob's key follows the set of files it matches. A file made anew
    with its old bytes and time is a new file (a new change time, perhaps a
    new identity), so the last step's key may move; it is the oracle's.
    Break: `file_key` (keys.cpp) keeps only the first match in `stats`
    (returns after one file), so a second file leaves the key as it was.
    """
    _write(tmp_path / "d1.csv", "a\n1\n", _T0)
    pattern = str(tmp_path / "d*.csv")
    one = assert_file_key(pattern, changed=False, before=None)
    _write(tmp_path / "d2.csv", "a\n2\n", _T0)
    two = assert_file_key(pattern, changed=True, before=one)
    (tmp_path / "d1.csv").unlink()
    only_second = assert_file_key(pattern, changed=True, before=two)
    assert only_second != one
    # d1.csv made anew with its old bytes and time: the same content, but a
    # new file (a new change time, perhaps a new identity), so the key may
    # move; it is the oracle's either way.
    _write(tmp_path / "d1.csv", "a\n1\n", _T0)
    assert_file_key(pattern, changed=False, before=None)
    assert sorted(_rows(pattern)) == [(1,), (2,)]


def _on_virtiofs(path):
    """Say whether `path` is on a virtiofs mount (Linux's /proc/mounts): the
    longest mount point that is a prefix of the path decides."""
    try:
        mounts = Path("/proc/mounts").read_text().splitlines()
    except OSError:
        return False
    real = os.path.realpath(path)
    best = ("", "")
    for line in mounts:
        fields = line.split()
        if len(fields) < 3:
            continue
        point = fields[1].replace("\\040", " ")
        inside = real == point or real.startswith(point.rstrip("/") + "/")
        if inside and len(point) >= len(best[0]):
            best = (point, fields[2])
    return best[1] == "virtiofs"


def test_a_file_on_a_shared_folder_gets_a_new_key():
    """On a shared file system (virtiofs, the Linux machine's share) a
    rewrite is still seen. The folder is `SQ_SHARED_FOLDER`; unset, it skips.
    By hand in the Linux machine, from the checkout:
    `container exec -e SQ_SHARED_FOLDER=<checkout>/build/shared
    sqlearn-linux .venv/bin/python -I -m pytest
    tests/library/test_change_files.py -k shared`.
    Break: `file_key` (keys.cpp) drops the size and the modification time.
    """
    shared = os.environ.get("SQ_SHARED_FOLDER")
    if not shared:
        pytest.skip(
            "set SQ_SHARED_FOLDER to a folder on a shared file system "
            "(virtiofs, SMB, NFS) to run it"
        )
    folder = Path(shared) / f"change_files_{os.getpid()}"
    folder.mkdir(parents=True)
    try:
        assert _on_virtiofs(folder), f"{shared} is not on a virtiofs mount"
        path = folder / "d.csv"
        _write(path, "a\n1\n", _T0)
        first = assert_file_key(path, changed=False, before=None)
        _write(path, "a\n1\n2\n", _T0 + 4_000_000_000)
        assert_file_key(path, changed=True, before=first)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_a_file_rewritten_at_the_same_size_with_its_time_put_back_gets_a_new_key(
    shape, freshness
):
    """The same size, the modification time put back: the content differs,
    and the change time, which no tool sets back, gives a new key.
    Break: `file_key` (keys.cpp) keeps `ctime_ns` out of the key (`text_key`
    in inputs.cpp drops it), so the key is the one from before the write.
    """
    target, data = shape
    _write(target, "a\n1\n", _T0)
    first = assert_file_key(data(), changed=False, before=None)
    stat = target.stat()
    target.write_bytes(b"a\n2\n")
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert (2,) in _rows(data())
    assert_file_key(data(), changed=True, before=first)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFO on Windows")
def test_a_path_that_is_not_a_regular_file_is_refused(tmp_path):
    """A path naming a FIFO, which is no regular file, is refused as a path
    matching no file, before DuckDB opens it (a FIFO with no writer would
    block the read).
    Break: `file_key` (keys.cpp) hashes a match that is not a regular file
    instead of skipping it, so the read blocks on the FIFO.
    """
    path = tmp_path / "f.csv"
    os.mkfifo(path)
    with pytest.raises(SqlearnError, match=r"No file matches .*f\.csv"):
        _native.read(path)


def test_a_file_rewritten_within_one_clock_tick_gets_a_new_key(tmp_path):
    """Two same-size writes under one modification and change time (a
    coarse clock). Where none share a time in 2000 writes (macOS, most
    Linux) no stale key can come from a tie, and the test passes; Linux
    kernels before multigrain timestamps, and Windows, do tie. There the key
    after the tie must hold the second write's bytes' hash (the too-fresh
    rule), so it is not the key of the first state.
    Break (macOS, Linux without ties): none; a coarse clock in `file_facts`
    (facts.cpp) makes ties, and with the margin 0 in `file_key` (keys.cpp)
    the stale key shows.
    """
    path = tmp_path / "d.csv"
    real = os.path.realpath(path)
    posix = sys.platform != "win32"

    def seen():
        """The facts Python shows that a rewrite in place can move: size,
        modification time and, off Windows (where Python 3.12's st_ctime is
        the creation time), the change time."""
        stat = path.stat()
        return (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns if posix else None)

    # Prove the key holds those facts first: it is what `read` gives.
    path.write_bytes(b"a\n0\n")
    entry = _only_entry(path)
    size, mtime, ctime = seen()
    assert entry[:3] == (real, size, mtime)
    if posix:
        assert entry[3] == ctime
    stamp = None
    for tries in range(2000):
        path.write_bytes(b"a\n%d\n" % (tries % 2))
        now = seen()
        if now == stamp:
            break
        stamp = now
    else:
        return  # no tie: no stale key can come from one here
    # The file holds the second write. The first had every fact this one has
    # (the same file rewritten in place, its size and times tied), so a key
    # holding no hash of the bytes is the first write's key too.
    entry = _only_entry(path)
    assert entry[8] == _sha256(path)


def test_a_file_written_just_now_is_keyed_by_its_bytes(tmp_path):
    """A file written within the margin is too fresh: its key holds its
    bytes' SHA-256 beside its facts, one byte read a read, and no full read.
    Break: `file_key` (keys.cpp) with the margin 0, so no file is fresh and
    the key holds no hash.
    """
    path = tmp_path / "d.csv"
    path.write_bytes(b"a\n1\n")
    bytes_before = engine._byte_reads()
    full_before = engine._full_reads()
    entry = _only_entry(path)
    assert entry[8] == _sha256(path)
    assert engine._byte_reads() - bytes_before == 1
    assert engine._full_reads() == full_before
