"""Reading an in-memory input: what DuckDB's Python reads, read in place
through duckdb-python's own replacement scan and keyed by its content
(`sqlearn._native.read`, spec §4.2 and §4.3).

The kinds that need pyarrow (Arrow and Polars objects, and a pandas Series,
which pandas 3 exports as an Arrow stream) are in
test_inputs_arrow.py, which Windows skips: pyarrow has no Windows arm64 wheel.
"""

import gc
import weakref

import _duckdb
import duckdb
import numpy as np
import pandas as pd
import pytest

import sqlearn as sq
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
    tables = con.sql("SELECT table_name FROM duckdb_tables()").fetchall()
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
    assert source.key[0] == "frame"
    assert source.key[1] == len(rows)
    assert source.key[3] == tuple(schema)
    assert source.stable_key() == source.key
    assert source.origin is None
    assert _native.read(data).key == source.key
    return source


def test_a_pandas_frame_is_read_in_place():
    """A pandas DataFrame is read where it lives, its key its content."""
    df = pd.DataFrame({"age": [1, 2, 3], "x": [0.5, 1.5, 2.5]})
    source = _read_in_place(
        df, [(1, 0.5), (2, 1.5), (3, 2.5)], [("age", "BIGINT"), ("x", "DOUBLE")]
    )
    assert isinstance(source.relation, duckdb.DuckDBPyRelation)
    assert _native.read(df.copy()).key == source.key


def test_a_numpy_array_is_read():
    """A 1-D array is one column; a 2-D array is read as DuckDB reads it."""
    _read_in_place(np.array([1.0, 2.0]), [(1.0,), (2.0,)], [("column0", "DOUBLE")])
    _read_in_place(
        np.array([[1, 2, 3], [4, 5, 6]]),
        [(1, 4), (2, 5), (3, 6)],
        [("column0", "BIGINT"), ("column1", "BIGINT")],
    )


def test_a_dict_of_columns_is_read():
    """A dict of numpy columns is read in place, DuckDB's numpy scan."""
    columns = {"a": np.array([1, 2]), "b": np.array([0.5, 1.5])}
    _read_in_place(columns, [(1, 0.5), (2, 1.5)], [("a", "BIGINT"), ("b", "DOUBLE")])


def test_an_edited_frame_gets_a_new_key():
    """Changing one value changes the frame's key; equal frames agree."""
    df = pd.DataFrame({"age": [1, 2, 3], "city": ["a", "b", "c"]})
    first = _native.read(df)
    assert first.key == _native.read(df.copy()).key
    df.loc[0, "age"] = 999
    assert first.key[0] == "frame"
    assert _native.read(df).key != first.key


def test_reordered_rows_get_a_new_key():
    """The same rows in another order give another key."""
    df = pd.DataFrame({"age": [1, 2, 3]})
    assert (
        _native.read(df).key != _native.read(df.iloc[::-1].reset_index(drop=True)).key
    )
    assert _native.read(df.iloc[::-1]).relation.fetchall() == [(3,), (2,), (1,)]
    assert _native.read(df).relation.fetchall() == [(1,), (2,), (3,)]


def test_renamed_or_swapped_columns_get_a_new_key():
    """The same values under other names, or of another type, get another key."""
    df = pd.DataFrame({"a": [1.0, 2.0, 4.0], "b": [50.0, 60.0, 70.0]})
    swapped = pd.DataFrame({"b": [1.0, 2.0, 4.0], "a": [50.0, 60.0, 70.0]})
    renamed = df.rename(columns={"a": "z"})
    keys = {_native.read(df).key, _native.read(swapped).key, _native.read(renamed).key}
    assert len(keys) == 3
    assert _native.read(df).key != _native.read(df.astype("float32")).key


def test_a_numpy_array_written_gets_a_new_key():
    """Writing into an array in place changes its key."""
    array = np.array([1.0, 2.0, 3.0])
    first = _native.read(array).key
    array[1] = 20.0
    assert _native.read(array).key != first
    array[1] = 2.0
    assert _native.read(array).key == first


def test_two_frames_do_not_collide():
    """Two frames read one after the other keep their own data."""
    a = _native.read(pd.DataFrame({"x": [1]}))
    b = _native.read(pd.DataFrame({"x": [2]}))
    assert a.relation.fetchall() == [(1,)]
    assert b.relation.fetchall() == [(2,)]


def test_a_dropped_source_releases_its_frame():
    """The registration, and so the reference to the frame, go with the
    source: the store never keeps the user's data alive."""
    df = pd.DataFrame({"a": [1, 2]})
    ref = weakref.ref(df)
    source = _native.read(df)
    relation = source.relation
    del source
    gc.collect()
    with pytest.raises(duckdb.InvalidInputException, match="released"):
        relation.fetchall()
    del df, relation
    gc.collect()
    assert ref() is None


def test_every_source_is_freed():
    """Every source is freed when Python drops it: nanobind's leak report has
    none of sqlearn's types to report."""
    gc.collect()
    before = engine._live_sources()
    made = [_native.read(np.array([1.0])) for _ in range(20)]
    assert engine._live_sources() == before + 20
    del made
    gc.collect()
    assert engine._live_sources() == before


def test_anything_else_is_duckdbs_own_refusal():
    """What DuckDB's Python cannot read is refused with DuckDB's reason and a
    Fix: line."""
    with pytest.raises(
        SqlearnError, match=r"(?s)not suitable for replacement scans.*Fix: "
    ):
        _native.read(object())


_FEED = "__sqlearn_feed"


def _copies():
    """Return the tables of sqlearn's private database: the streams' copies."""
    con = engine._connection()
    return con.sql(
        "SELECT table_name FROM duckdb_tables() WHERE database_name = $1",
        params=[_FEED],
    ).fetchall()


def _users_tables(con):
    """Return every table of the connection outside sqlearn's private
    database: the user's own catalogue, temporary tables included."""
    return sorted(
        con.sql(
            "SELECT database_name, schema_name, table_name FROM duckdb_tables() "
            "WHERE database_name <> $1",
            params=[_FEED],
        ).fetchall()
    )


def _capsule():
    """Return an Arrow stream capsule of two rows, which DuckDB's relation
    exports without pyarrow: a stream that can be read once."""
    relation = duckdb.sql("SELECT * FROM (VALUES (1, 'x'), (2, 'y')) AS t(a, b)")
    assert relation is not None
    return relation.__arrow_c_stream__()


def test_an_arrow_stream_capsule_reads_the_same_rows_twice():
    """A capsule can be read once; sqlearn copies it on its first read, so
    the hash and every later read see the same rows."""
    source = _native.read(_capsule())
    assert source.relation.fetchall() == [(1, "x"), (2, "y")]
    assert source.relation.fetchall() == [(1, "x"), (2, "y")]
    assert source.key[:2] == ("frame", 2)
    assert source.key[3] == (("a", "INTEGER"), ("b", "VARCHAR"))
    assert _native.read(_capsule()).key == source.key


def test_a_stream_leaves_no_table_in_the_users_catalogue():
    """The copy goes into sqlearn's private database, never into the user's
    catalogue, not even as a temporary table."""
    con = engine._connection()
    before = _users_tables(con)
    source = _native.read(_capsule())
    assert _users_tables(con) == before
    assert len(_copies()) == 1
    del source


def test_a_stream_works_on_a_read_only_database(tmp_path):
    """A read-only database takes no table, but the private database sqlearn
    attaches is its own, so a stream is still read."""
    path = str(tmp_path / "user.duckdb")
    with duckdb.connect(path) as writer:
        writer.execute("CREATE TABLE kept AS SELECT 1 AS a")
    with duckdb.connect(path, read_only=True) as con:
        sq.set_config(connection=con)
        before = _users_tables(con)
        source = _native.read(_capsule())
        assert source.relation.fetchall() == [(1, "x"), (2, "y")]
        assert _users_tables(con) == before
        assert len(_copies()) == 1
        del source
        gc.collect()
        assert _copies() == []


def test_a_dropped_stream_drops_its_copy():
    """The copy goes with its source: nothing of the stream is kept."""
    first = _native.read(_capsule())
    second = _native.read(_capsule())
    assert len(_copies()) == 2
    del first
    gc.collect()
    assert len(_copies()) == 1
    del second
    gc.collect()
    assert _copies() == []


def test_a_stream_inside_an_open_transaction_is_refused():
    """A copy made inside the user's transaction is seen by it alone and
    could never be dropped, so a stream is refused there, with a Fix: line."""
    con = duckdb.connect()
    con.begin()
    sq.set_config(connection=con)
    with pytest.raises(SqlearnError, match=r"(?s)open transaction.*Fix: Commit"):
        _native.read(_capsule())
    con.rollback()
    assert _native.read(_capsule()).relation.fetchall() == [(1, "x"), (2, "y")]


def test_a_copy_whose_drop_fails_is_dropped_at_the_next_read():
    """A drop that fails, here against another cursor's change to the copy
    not yet committed, is queued and done at the next read."""
    source = _native.read(_capsule())
    [(table,)] = _copies()
    other = engine._connection().cursor()
    other.begin()
    other.execute(f"COMMENT ON TABLE {_FEED}.main.{table} IS 'held'")
    del source
    gc.collect()
    assert _copies() == [(table,)]
    other.rollback()
    kept = _native.read(_capsule())
    assert table not in {name for (name,) in _copies()}
    assert len(_copies()) == 1
    del kept
