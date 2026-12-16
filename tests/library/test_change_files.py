"""A local file or glob never gives a stale data key (#115, spec §4.6).

Today a file is keyed by its real path, size and modification time. Each test
reads before and after a change with `assert_key`: the key must be the key a
fresh full read gives (never stale), and must differ from the key before
exactly when the content differs. The trial (T13) found these ways a file
changes; two are ones today's key gets wrong, marked as expected failures
until part 4 adds the change time.
"""

import itertools
import os
import shutil
import sys
from pathlib import Path

import _duckdb
import pytest

from sqlearn import _native

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)

_T0 = 1_000_000_000_000_000_000  # a modification time, in nanoseconds


@pytest.fixture(autouse=True)
def _fresh_session():
    """Each test starts and leaves the session at its defaults."""
    engine._reset_session()
    yield
    engine._reset_session()


def _write(path, text, mtime_ns):
    """Write `text`'s bytes as given and set the modification time."""
    path.write_bytes(text.encode())
    os.utime(path, ns=(mtime_ns, mtime_ns))


def assert_key(data, *, changed, before):
    """Read `data`; its key must be the oracle's and differ from `before`
    exactly when `changed` (a file is keyed by its stat: no full read)."""
    key = _native.read(data).key
    assert key == engine._fresh_key(data)
    if before is not None:
        assert (key != before) == changed
    return key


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


def test_a_file_touched_without_change_keeps_its_content(shape):
    """Setting the modification time again changes no byte: the key may move,
    and is the key a fresh read gives; the content reads the same.
    Break: `file_key` (keys.cpp) keeps a key from before the touch, a cache
    of the stat, so the key is no longer the oracle's.
    """
    target, data = shape
    _write(target, "a\n1\n", _T0)
    before = _rows(data())
    assert_key(data(), changed=False, before=None)
    os.utime(target, ns=(_T0 + 5_000_000_000, _T0 + 5_000_000_000))
    assert_key(data(), changed=False, before=None)
    assert _rows(data()) == before


def test_a_file_replaced_by_rename_gets_a_new_key(shape):
    """A new file of another size, with the same modification time, renamed
    over the old one: a new key, and the key is the oracle's.
    Break: `file_key` (keys.cpp) drops the size from `FileStat` (`size * 0`).
    """
    target, data = shape
    folder = target.parent
    _write(target, "a\n1\n", _T0)
    first = assert_key(data(), changed=False, before=None)
    other = folder / "new.tmp"
    _write(other, "a\n1\n2\n3\n", _T0)
    os.replace(other, target)
    second = assert_key(data(), changed=True, before=first)
    assert second != first
    assert (1,) in _rows(data())
    assert (3,) in _rows(data())


def test_a_file_deleted_and_made_anew_gets_a_new_key(shape):
    """The file is deleted, then made again with other content: a new key.
    Break: `file_key` (keys.cpp) drops the modification time from
    `FileStat`, so a new file of the same size keeps the key (this test's
    new file has the same size, as the sizes `"1"` and `"2"` are one byte).
    """
    target, data = shape
    _write(target, "a\n1\n", _T0)
    first = assert_key(data(), changed=False, before=None)
    target.unlink()
    if isinstance(data(), Path):
        with pytest.raises(Exception, match=r"(?i)no file|not exist|not found"):
            _native.read(data())
    _write(target, "a\n2\n", _T0 + 3_000_000_000)
    second = assert_key(data(), changed=True, before=first)
    assert second != first
    assert (2,) in _rows(data())


def test_a_glob_gaining_or_losing_a_file_gets_a_new_key(tmp_path):
    """A glob's key follows the set of files it matches.
    Break: `file_key` (keys.cpp) keeps only the first match in `stats`
    (returns after one file), so a second file leaves the key as it was.
    """
    _write(tmp_path / "d1.csv", "a\n1\n", _T0)
    pattern = str(tmp_path / "d*.csv")
    one = assert_key(pattern, changed=False, before=None)
    _write(tmp_path / "d2.csv", "a\n2\n", _T0)
    two = assert_key(pattern, changed=True, before=one)
    (tmp_path / "d1.csv").unlink()
    only_second = assert_key(pattern, changed=True, before=two)
    assert only_second != one
    _write(tmp_path / "d1.csv", "a\n1\n", _T0)
    assert_key(pattern, changed=False, before=two)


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
        first = assert_key(path, changed=False, before=None)
        _write(path, "a\n1\n2\n", _T0 + 4_000_000_000)
        assert_key(path, changed=True, before=first)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@pytest.mark.xfail(
    sys.platform == "win32", strict=True, reason="part 4: the change time"
)
def test_a_file_rewritten_within_one_clock_tick_gets_a_new_key(tmp_path):
    """Two same-size writes under one modification time (a coarse clock).
    On Windows they happen, and today's key cannot tell them apart. On macOS
    and Linux none of 2000 do (the trial's T13): the premise that a key of
    facts suffices there.
    Break (macOS, Linux): a coarse clock in `last_write_time` (keys.cpp),
    for example truncating `nanoseconds(time)` to whole seconds.
    """
    path = tmp_path / "d.csv"
    stamps = []
    for tries in range(2000):
        path.write_bytes(b"a\n%d\n" % (tries % 2))
        stamps.append(path.stat().st_mtime_ns)
        if sys.platform == "win32" and len(stamps) > 1 and stamps[-1] == stamps[-2]:
            break
    shared = any(a == b for a, b in itertools.pairwise(stamps))
    if sys.platform != "win32":
        assert not shared, "two writes shared a modification time"
        return
    assert shared, "no two writes of 2000 shared a modification time"
    # The file holds the second write; the first, under the same time and
    # size, had the key this one has: the key must still tell them apart.
    real = os.path.realpath(path)
    same_as_first = ("file", ((real, path.stat().st_size, stamps[-1]),))
    assert _native.read(path).key != same_as_first
