"""Reading Arrow and Polars objects in place (`sqlearn._native.read`, spec
§4.2 and §4.3): the kinds of test_inputs.py that need pyarrow, which has no
Windows arm64 wheel, so Windows skips this file
(engine/bazel/skipped_on_windows.txt).
"""

import _duckdb
import pandas as pd
import polars as pl
import pyarrow as pa
import pyarrow.dataset as ds
import pytest

from sqlearn import _native
from sqlearn.errors import SqlearnError

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


@pytest.fixture(autouse=True)
def _fresh_session():
    """Each test starts and leaves the session at its defaults."""
    engine._reset_session()
    yield
    engine._reset_session()


def _catalogue():
    """Return the tables and views of the session's connection, the user's
    own: what a read in place must leave as it was."""
    con = engine._connection()
    tables = con.sql(
        "SELECT table_name FROM duckdb_tables() WHERE database_name <> '__sqlearn_feed'"
    ).fetchall()
    views = con.sql(
        "SELECT view_name FROM duckdb_views() WHERE NOT internal"
    ).fetchall()
    return sorted(tables), sorted(views)


def _read_in_place(data, rows, schema):
    """Read `data`, check it was read in place with these rows and schema,
    and that equal data read again gives the same key.

    Returns
    -------
    Source
        The source read.
    """
    before = _catalogue()
    source = _native.read(data)
    assert source.relation.fetchall() == rows
    assert [(name, str(dtype)) for name, dtype in source.schema] == schema
    assert _catalogue() == before
    assert source.key[0] == "content"
    assert source.key[1] == 2  # the content key's scheme
    assert source.key[2] == len(rows)
    assert source.key[4] == tuple(schema)
    assert source.stable_key() == source.key
    assert _native.read(data).key == source.key
    return source


class _Stream:
    """An object that exports an Arrow stream and nothing else."""

    def __init__(self, table):
        self._table = table

    def __arrow_c_stream__(self, requested_schema=None):
        return self._table.__arrow_c_stream__(requested_schema)


class _Array:
    """An object that exports one Arrow array and nothing else."""

    def __init__(self, batch):
        self._batch = batch

    def __arrow_c_array__(self, requested_schema=None):
        return self._batch.__arrow_c_array__(requested_schema)


_ROWS = [(1, "x"), (2, "y")]
_SCHEMA = [("a", "BIGINT"), ("b", "VARCHAR")]
_COLUMNS = {"a": [1, 2], "b": ["x", "y"]}


def test_a_pandas_series_is_read_in_place():
    """A pandas Series is read as DuckDB reads one, its one column `value`:
    pandas 3 exports it as an Arrow stream, so DuckDB needs pyarrow for it."""
    _read_in_place(
        pd.Series([4, 5, 6], name="s"), [(4,), (5,), (6,)], [("value", "BIGINT")]
    )


def test_a_polars_frame_is_read_in_place():
    """A Polars DataFrame is read through Arrow, its key its content."""
    frame = pl.DataFrame(_COLUMNS)
    source = _read_in_place(frame, _ROWS, _SCHEMA)
    assert _native.read(frame.clone()).key == source.key


def test_a_polars_lazy_frame_is_read():
    """A LazyFrame is run by Polars once, into sqlearn's copy; equal results,
    equal keys."""
    lazy = pl.LazyFrame(_COLUMNS).filter(pl.col("a") > 0)
    before = _catalogue()
    source = _native.read(lazy)
    assert source.relation.fetchall() == _ROWS
    assert [(name, str(dtype)) for name, dtype in source.schema] == _SCHEMA
    assert _catalogue() == before
    copies = engine._connection().sql(
        "SELECT count(*) FROM duckdb_tables() WHERE database_name = '__sqlearn_feed'"
    )
    assert copies.fetchall() == [(1,)]
    assert _native.read(lazy).key == source.key
    assert _native.read(pl.DataFrame(_COLUMNS)).key == source.key


def test_a_polars_lazy_frame_is_run_once(tmp_path):
    """A LazyFrame runs its plan on every read, so it is a stream: run once
    into sqlearn's copy, and its key and its rows stay the same data when its
    file changes after the read."""
    path = tmp_path / "data.csv"
    pl.DataFrame(_COLUMNS).write_csv(path)
    source = _native.read(pl.scan_csv(path))
    pl.DataFrame({"a": [7], "b": ["z"]}).write_csv(path)
    assert source.relation.fetchall() == _ROWS
    assert source.key == _native.read(pl.DataFrame(_COLUMNS)).key


def test_a_record_batch_reader_reads_the_same_rows_twice():
    """A RecordBatchReader hands out its batches once; sqlearn copies it on
    its first read, so the hash and every later read see the same rows."""
    reader = pa.table(_COLUMNS).to_reader()
    source = _native.read(reader)
    assert source.relation.fetchall() == _ROWS
    assert source.relation.fetchall() == _ROWS
    assert source.key == _native.read(pa.table(_COLUMNS)).key


def test_a_record_batch_reader_read_again_is_refused():
    """The reader is spent by its copy: a second read is DuckDB's own
    refusal, as a SqlearnError with a Fix: line."""
    reader = pa.table(_COLUMNS).to_reader()
    _native.read(reader)
    with pytest.raises(SqlearnError, match=r"(?s)already been consumed.*Fix: "):
        _native.read(reader)


def test_a_scanner_reads_the_same_rows_twice():
    """A Scanner over a reader can be scanned once; sqlearn copies it."""
    scanner = ds.Scanner.from_batches(pa.table(_COLUMNS).to_reader())
    source = _native.read(scanner)
    assert source.relation.fetchall() == _ROWS
    assert source.relation.fetchall() == _ROWS


def test_an_arrow_table_is_read_in_place():
    """An Arrow Table is read where it lives."""
    _read_in_place(pa.table(_COLUMNS), _ROWS, _SCHEMA)


def test_an_arrow_dataset_is_read():
    """An Arrow Dataset is read through its scanner."""
    _read_in_place(ds.dataset(pa.table(_COLUMNS)), _ROWS, _SCHEMA)


def test_an_object_with_arrow_c_stream_is_read():
    """Any object exporting `__arrow_c_stream__` is read, read as often as
    sqlearn needs."""
    _read_in_place(_Stream(pa.table(_COLUMNS)), _ROWS, _SCHEMA)


def test_an_object_with_arrow_c_array_is_read():
    """Any object exporting `__arrow_c_array__` alone is read."""
    _read_in_place(_Array(pa.record_batch(_COLUMNS)), _ROWS, _SCHEMA)


def test_a_polars_frame_changed_in_place_gets_a_new_key():
    """Polars frames change in place (spec §4.3, correcting ADR 0076): each
    such change is a new key."""
    frame = pl.DataFrame({"a": [1, 2]})
    keys = [_native.read(frame).key]
    frame.replace_column(0, pl.Series("a", [1, 3]))
    keys.append(_native.read(frame).key)
    frame.insert_column(1, pl.Series("c", [0.5, 1.5]))
    keys.append(_native.read(frame).key)
    frame.extend(pl.DataFrame({"a": [4], "c": [2.5]}))
    keys.append(_native.read(frame).key)
    assert len(set(keys)) == 4
    assert _native.read(frame).relation.fetchall() == [(1, 0.5), (3, 1.5), (4, 2.5)]


def test_a_stream_copied_leaves_a_table_recalled():
    """sqlearn's copy of a stream writes to its own database,
    `__sqlearn_feed`; a table's sign counts the table's database alone
    (#115 part 3, ruling 9), so the copy hashes no table again."""
    con = engine._connection()
    con.execute("CREATE TABLE kept AS SELECT * FROM range(4) v(x)")
    _native.read("kept")
    _native.read(pa.table(_COLUMNS).to_reader())
    start = engine._full_reads()
    _native.read("kept")
    assert engine._full_reads() - start == 0
