"""An Arrow dataset is hashed on every read (#115, spec §4.6).

Tomas: "Keep them hashed". A dataset's filter is held only in a private
attribute (the trial's T11), so sqlearn cannot tell by public facts whether
files were filtered, and each read hashes the rows DuckDB gives. These tests
need pyarrow, which has no Windows arm64 wheel (SQ_WINDOWS_NOT_BUILT).
"""

import _duckdb
import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq
import pytest

from sqlearn import _native
from tests.library._changes import assert_key

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


@pytest.fixture(autouse=True)
def _fresh_session():
    """Each test starts and leaves the session at its defaults."""
    engine._reset_session()
    yield
    engine._reset_session()


def _write_dataset(folder):
    """Write two years of two files, two rows each, and return the dataset."""
    for year in (2024, 2025):
        (folder / f"year={year}").mkdir()
        for part in (0, 1):
            pq.write_table(
                pa.table({"a": [part, part + 1]}),
                str(folder / f"year={year}" / f"p{part}.parquet"),
            )
    return ds.dataset(str(folder), partitioning="hive")


def test_an_arrow_dataset_is_hashed_on_every_read(tmp_path, reads):
    """Two reads of one dataset are two full reads, and a file rewritten
    between them moves the key.
    Break: `hash_object` (inputs.cpp) keys a dataset by its file list and
    schema, as a file input is keyed, so a rewritten file keeps the key and
    the second read is not a full read.
    """
    dataset = _write_dataset(tmp_path)
    first = assert_key(dataset, changed=False, before=None)
    before = reads()
    again = _native.read(dataset).key
    assert reads() - before == 1
    assert again == first
    pq.write_table(
        pa.table({"a": [50, 51]}),
        str(tmp_path / "year=2024" / "p0.parquet"),
    )
    assert_key(dataset, changed=True, before=first)


def test_a_filtered_arrow_dataset_is_keyed_by_the_rows_it_gives(tmp_path):
    """A filtered dataset lists the same files, and DuckDB honours its
    private filter: 4 of the 8 rows. Its key is the key of those 4 rows,
    not of the 8 the files hold.
    Break: `hash_object` (inputs.cpp) keys a dataset by its public file list
    (the trial's T11), so the filtered dataset gets the unfiltered key.
    """
    dataset = _write_dataset(tmp_path)
    filtered = dataset.filter(ds.field("year") == 2025)
    whole = assert_key(dataset, changed=False, before=None)
    part = assert_key(filtered, changed=True, before=whole)
    # A content key is (kind, scheme, row count, hash, schema).
    _, _, whole_rows, *_ = _native.read(dataset).key
    _, _, part_rows, *_ = _native.read(filtered).key
    assert whole_rows == 8
    assert part_rows == 4
    assert part != whole
