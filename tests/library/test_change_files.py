"""A local file or glob never gives a stale data key (#115, spec §4.6).

A file is keyed by every fact its file system keeps (path, size, times,
identity, device). Each test reads before and after a change with
`assert_file_key`: the key must be the key a fresh full read gives (never
stale), and must differ from the key before when the content differs. The
trial (T13) found these ways a file changes; a rewrite under one clock tick
is still an expected failure until part 4's too-fresh rule."""

import os
import shutil
import sys
import threading
from pathlib import Path
from typing import cast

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


def assert_file_key(data, *, changed, before):
    """Read `data`; its key must be the oracle's and differ from `before`
    exactly when `changed` (a file is keyed by its stat: no full read)."""
    key = _native.read(data).key
    assert key == engine._fresh_key(data)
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


def test_a_file_touched_without_change_keeps_its_content(shape):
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


def test_a_file_replaced_by_rename_gets_a_new_key(shape):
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


def test_a_file_deleted_and_made_anew_gets_a_new_key(shape):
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


def test_a_glob_gaining_or_losing_a_file_gets_a_new_key(tmp_path):
    """A glob's key follows the set of files it matches.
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
    shape,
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


_SETTLE = 0.1  # seconds a FIFO's writer waits after each close


class _Feeder:
    """A thread that opens a FIFO for writing again and again, writing the
    same text each time, so each of DuckDB's opens reads it whole; stopped
    by `stop`, which opens the FIFO itself to free a writer waiting for a
    reader."""

    def __init__(self, path, text):
        self.path = path
        self.text = text
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        while not self.done.is_set():
            try:
                with open(self.path, "w") as fifo:
                    if not self.done.is_set():
                        fifo.write(self.text)
            except BrokenPipeError:
                pass  # a reader that closed before reading: the next open
            # Let the reader that saw this text's end close the FIFO before
            # the next open: a writer opening while it is still open would
            # hand it the text twice.
            self.done.wait(_SETTLE)

    def stop(self):
        self.done.set()
        # Free a writer waiting in open: a reader that does not wait.
        reader = os.open(self.path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            self.thread.join(timeout=10)
        finally:
            os.close(reader)
        assert not self.thread.is_alive(), "the FIFO's writer did not stop"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFO on Windows")
def test_a_file_without_facts_is_keyed_by_its_content(tmp_path, reads):
    """A path naming a FIFO, which is not a regular file, has no facts that
    follow its data: it is keyed by its content hash, as a remote file is,
    the oracle's key, and read without a crash.
    Break: `key_named` (reading.cpp) keys the matches by their facts even
    when `file_key` gave none (`named.content` left unset), so the key is an
    empty `("file", ())` and the content's changes are not seen.
    """
    path = tmp_path / "f.csv"
    os.mkfifo(path)
    feeder = _Feeder(path, "a\n1\n")
    try:
        before = reads()
        source = _native.read(path)
        assert reads() - before == 1
        assert source.key[0] == "content"
        assert source.key == engine._fresh_key(path)
        assert source.relation.fetchall() == [(1,)]
    finally:
        feeder.stop()
    other = _Feeder(path, "a\n2\n")
    try:
        assert _native.read(path).key != source.key
    finally:
        other.stop()


def test_a_file_rewritten_within_one_clock_tick_gets_a_new_key(tmp_path):
    """Two same-size writes under one modification and change time (a
    coarse clock). Where none share a time in 2000 writes (macOS, most
    Linux) no stale key can come from a tie, and the test passes; Linux
    kernels before multigrain timestamps, and Windows, do tie. There the key
    after the tie must not equal the key of the first state: today it does,
    an expected failure until part 4's too-fresh rule.
    Break (macOS, Linux without ties): none; a coarse clock in `file_facts`
    (facts.cpp) makes ties, and the expected failure shows.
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
    if entry[8] is None:
        pytest.xfail("part 4: the too-fresh rule")
