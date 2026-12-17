"""Reading an input (`sqlearn._native.read`, spec §4.2 and §4.3): what
DuckDB's Python reads, read in place through duckdb-python's own replacement
scan and keyed by its content; a string or a path as the table or file it
names, keyed by the file, by a database file's table, or by the content; and
the refusals (a relation of another database, a busy connection).

The kinds that need pyarrow (Arrow and Polars objects, and a pandas Series,
which pandas 3 exports as an Arrow stream) are in
test_inputs_arrow.py, which Windows skips: pyarrow has no Windows arm64 wheel.
"""

import gc
import hashlib
import os
import sys
import warnings
import weakref
from pathlib import Path
from typing import cast
from unittest import mock

import _duckdb
import duckdb
import numpy as np
import pandas as pd
import pytest

import sqlearn as sq
from sqlearn import _native
from sqlearn.errors import SqlearnError, SqlearnWarning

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
    assert source.key[:2] == ("content", 2)  # the content key's scheme
    assert source.key[2] == len(rows)
    assert source.key[4] == tuple(schema)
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
    assert first.key[0] == "content"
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


def test_an_object_whose_type_name_is_no_valid_text_is_refused():
    """A type whose module name holds a lone surrogate, which UTF-8 cannot
    hold, is named with the surrogate escaped in DuckDB's refusal, not a
    crash."""

    class T:
        pass

    T.__module__ = "\udc80mod"
    with pytest.raises(SqlearnError, match=r"(?s)\\udc80mod\.T passed.*Fix: "):
        _native.read(T())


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
    assert source.key[:3] == ("content", 2, 2)
    assert source.key[4] == (("a", "INTEGER"), ("b", "VARCHAR"))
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


def _write(path, text, mtime_ns=None):
    """Write `text`'s bytes as given (no newline turned into Windows' CRLF, so
    a file's size is the same on every place), and set its time."""
    path.write_bytes(text.encode())
    if mtime_ns is not None:
        os.utime(path, ns=(mtime_ns, mtime_ns))


def _file_entry(path):
    """The key's entry `read` gives one local file: `(path, size, mtime_ns,
    ctime_ns, birth_ns, identity, identity_high, device, bytes, footer)`, each fact
    Python's `os.stat` shows checked, the rest (the birth time everywhere,
    Windows' change time, identity and volume) left to the C++ test of the
    facts, which reads them as the system gives them. Each test's file is
    written just before it is read, so it is too fresh to be known by its
    facts alone (#115): its key holds its bytes' SHA-256, and no footer
    (a CSV is not Parquet)."""
    stat = os.stat(path)
    real = os.path.realpath(path)
    content = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if sys.platform == "win32":
        # Python 3.12's st_ctime is the creation time here, not ChangeTime.
        return (
            real,
            stat.st_size,
            stat.st_mtime_ns,
            mock.ANY,
            mock.ANY,
            mock.ANY,
            mock.ANY,
            mock.ANY,
            content,
            None,
        )
    if sys.platform == "darwin":
        device = stat.st_dev & 0xFFFFFFFF
    else:
        device = (os.major(stat.st_dev) << 32) | os.minor(stat.st_dev)
    return (
        real,
        stat.st_size,
        stat.st_mtime_ns,
        stat.st_ctime_ns,
        mock.ANY,
        stat.st_ino,
        0,
        device,
        content,
        None,
    )


def test_a_file_key_changes_when_the_file_changes(tmp_path):
    """A file is keyed by its facts (real path, size, times, identity and
    device): a path
    and its text agree, and a rewrite changes the key."""
    path = tmp_path / "d.csv"
    _write(path, "a\n1\n", 1_000_000_000)
    first = _native.read(path)
    assert first.relation.fetchall() == [(1,)]
    assert [name for name, _ in first.schema] == ["a"]
    assert first.key[0] == "file"
    assert _native.read(str(path)).key == first.key
    _write(path, "a\n1\n2\n", 2_000_000_000)
    second = _native.read(str(path))
    assert second.key != first.key
    assert second.relation.fetchall() == [(1,), (2,)]


def test_a_file_stable_key_is_its_facts(tmp_path, monkeypatch):
    """A file's stable key is its facts, the real path first, whatever folder
    it was named from."""
    path = tmp_path / "d.csv"
    _write(path, "a\n1\n", 1_000_000_000)
    monkeypatch.chdir(tmp_path)
    stable = _native.read("d.csv").stable_key()
    assert stable == ("file", (_file_entry(path),))
    (entry,) = cast("tuple[tuple[object, ...], ...]", stable[1])
    assert entry[:3] == (str(path.resolve()), 4, 1_000_000_000)
    _write(path, "a\n1\n", 2_000_000_000)
    assert _native.read(path).stable_key() != stable


def test_a_glob_reads_all_matches_in_order(tmp_path):
    """A glob reads every match, each file in its key."""
    _write(tmp_path / "b.csv", "a\n2\n")
    _write(tmp_path / "a.csv", "a\n1\n")
    source = _native.read(str(tmp_path / "*.csv"))
    assert sorted(source.relation.fetchall()) == [(1,), (2,)]
    kind, files = source.key
    assert kind == "file"
    assert isinstance(files, tuple)
    assert [Path(entry[0]).name for entry in files] == ["a.csv", "b.csv"]
    assert files == (_file_entry(tmp_path / "a.csv"), _file_entry(tmp_path / "b.csv"))


def test_a_glob_matching_nothing_is_named(tmp_path):
    """A pattern with no match raises an error naming it."""
    pattern = str(tmp_path / "*.parquet")
    with pytest.raises(SqlearnError, match=r"\*\.parquet"):
        _native.read(pattern)
    with pytest.raises(SqlearnError, match=r"No file matches"):
        _native.read(Path(pattern))


def test_parquet_and_json_are_read(tmp_path):
    """Parquet and JSON files are read, whatever the case of the suffix."""
    con = engine._connection()
    con.sql("SELECT 1 AS a").write_parquet(str(tmp_path / "p.PARQUET"))
    _write(tmp_path / "j.json", '[{"a": 5}]')
    assert _native.read(tmp_path / "p.PARQUET").relation.fetchall() == [(1,)]
    assert _native.read(tmp_path / "j.json").relation.fetchall() == [(5,)]


def test_a_file_duckdb_cannot_read_is_refused_with_its_reason(tmp_path):
    """A file DuckDB reads no format of is DuckDB's refusal, with a Fix: line."""
    path = tmp_path / "no_suffix"
    path.write_bytes(b"\x00\x01")
    with pytest.raises(SqlearnError, match=r"(?s)cannot read .*no_suffix.*Fix: "):
        _native.read(path)


def test_a_path_is_a_file_even_when_a_table_has_its_name(tmp_path, monkeypatch):
    """A string names the table; the same text as a path names the file."""
    _write(tmp_path / "d.csv", "a\n1\n2\n")
    monkeypatch.chdir(tmp_path)
    engine._connection().execute('CREATE TABLE "d.csv" AS SELECT 9 AS a')
    assert _native.read("d.csv").relation.fetchall() == [(9,)]
    assert _native.read(Path("d.csv")).relation.fetchall() == [(1,), (2,)]


def test_a_table_name_is_keyed_by_its_content():
    """A table is read by name; adding a row or editing one in place changes
    its key, equal content keeps it."""
    con = engine._connection()
    con.execute("CREATE TABLE t AS SELECT 1 AS a")
    first = _native.read("t")
    assert first.relation.fetchall() == [(1,)]
    assert first.key[0] == "content"
    assert _native.read("T").key == first.key
    con.execute("INSERT INTO t VALUES (2)")
    second = _native.read("t")
    assert second.key != first.key
    assert second.relation.fetchall() == [(1,), (2,)]
    con.execute("UPDATE t SET a = 3 WHERE a = 2")
    assert _native.read("t").key not in {first.key, second.key}


def test_a_missing_table_is_named():
    """A name that is no table and no file raises an error naming it."""
    with pytest.raises(
        SqlearnError, match=r"'nowhere' is not a file or a table on the connection"
    ):
        _native.read("nowhere")


def test_a_table_or_relation_key_holds_its_schema():
    """Renaming a table's column, keeping its rows, changes its key."""
    con = engine._connection()
    con.execute("CREATE TABLE r AS SELECT 1 AS a")
    first = _native.read("r")
    con.execute("ALTER TABLE r RENAME COLUMN a TO b")
    assert _native.read("r").key != first.key
    assert _native.read("r").key[-1] == (("b", "INTEGER"),)
    assert _native.read(con.sql("SELECT 1 AS a")).key[-1] == (("a", "INTEGER"),)


def test_an_in_memory_table_has_a_stable_key():
    """An in-memory table, a view and a relation are keyed by their content,
    which is the same in any process."""
    con = engine._connection()
    con.execute("CREATE TABLE stable_t AS SELECT 1 AS a")
    con.execute("CREATE VIEW stable_v AS FROM stable_t")
    for data in ("stable_t", "stable_v", con.sql("SELECT 1 AS a")):
        source = _native.read(data)
        assert source.stable_key() == source.key
        assert source.key == _native.read(pd.DataFrame({"a": [1]}, dtype="int32")).key


def test_a_view_over_a_file_is_keyed_by_its_content(tmp_path):
    """What is keyed by content, as a remote file is, reads through DuckDB:
    a view over a local file gets a new key when the file changes (the
    network is never needed to prove a URL's path)."""
    path = tmp_path / "d.csv"
    _write(path, "a\n1\n")
    con = engine._connection()
    con.execute(f"CREATE VIEW over_file AS FROM '{path}'")
    first = _native.read("over_file")
    assert first.key[0] == "content"
    _write(path, "a\n7\n")
    assert _native.read("over_file").key != first.key


def test_equal_tables_on_two_connections_share_a_key():
    """Equal content is one key, whichever connection holds it (ADR 0100);
    other content another."""
    a, b, c = duckdb.connect(), duckdb.connect(), duckdb.connect()
    for con, values in ((a, "(1.0), (2.0)"), (b, "(1.0), (2.0)"), (c, "(1.0), (5.0)")):
        con.execute(f"CREATE TABLE t AS SELECT * FROM (VALUES {values}) v(x)")
    keys = []
    for con in (a, b, c):
        sq.set_config(connection=con)
        keys.append(_native.read("t").key)
    assert keys[0] == keys[1]
    assert keys[0] != keys[2]


def test_a_qualified_or_temporary_table_name_is_resolved(tmp_path):
    """A qualified or temporary table name is resolved, a temporary table
    shadowing the database's."""
    path = tmp_path / "db.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE SCHEMA s; CREATE TABLE s.t AS SELECT 1 AS a")
    sq.set_config(connection=con)
    assert _native.read("s.t").key[0] == "content"
    assert _native.read("db.s.t").key == _native.read("s.t").key
    con.execute("CREATE TABLE u AS SELECT 1 AS a; CREATE VIEW v AS FROM u")
    assert _native.read("db.u").key == _native.read("u").key
    assert _native.read("v").key[0] == "content"  # a view: its content
    con.execute("CREATE TEMP TABLE u AS SELECT 2 AS a")
    shadowed = _native.read("u")
    assert shadowed.key[0] == "content"
    assert shadowed.relation.fetchall() == [(2,)]
    con.close()


def _shop(tmp_path):
    """Return a connection to a database file holding `customers`, written,
    and make it the session's."""
    con = duckdb.connect(str(tmp_path / "shop.duckdb"))
    con.execute("CREATE TABLE customers AS SELECT range::DOUBLE AS x FROM range(5000)")
    con.execute("CHECKPOINT")
    sq.set_config(connection=con)
    return con


def test_a_table_in_a_database_file_is_keyed_by_its_content(tmp_path):
    """A table of a database file is keyed by its content, as every table,
    the same in any process."""
    path = tmp_path / "db.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE t AS SELECT 1 AS a")
    sq.set_config(connection=con)
    source = _native.read("t")
    assert source.relation.fetchall() == [(1,)]
    key = source.key
    assert key[:3] == ("content", 2, 1)
    assert key[4] == (("a", "INTEGER"),)
    assert source.stable_key() == key
    con.execute("INSERT INTO t VALUES (2)")
    assert _native.read("t").key != key
    con.close()


def test_a_frame_whose_zero_turns_negative_gets_a_new_key():
    """DuckDB's hash gives 0.0 and -0.0 one value: the key adds the sign."""
    con = duckdb.connect()
    sq.set_config(connection=con)
    keys = []
    for x, y in (("0.0", "0.0"), ("-0.0", "0.0"), ("-0.0", "-0.0")):
        con.execute(
            f"CREATE OR REPLACE TABLE z AS SELECT {x}::DOUBLE AS x, [{y}::DOUBLE] AS y"
        )
        keys.append(_native.read("z").key)
    assert len(set(keys)) == 3
    con.close()


@pytest.mark.parametrize(
    ("kind", "before", "after"),
    [
        ("INTERVAL", "INTERVAL '2 months 3 days'", "INTERVAL '3 months 2 days'"),
        ("HUGEINT", "18446744073709551618", "36893488147419103233"),
        ("UHUGEINT", "18446744073709551618", "36893488147419103233"),
        ("DECIMAL(38, 0)", "18446744073709551618", "36893488147419103233"),
        (
            "UUID",
            "'80000000-0000-0001-0000-000000000001'",
            "'80000000-0000-0002-0000-000000000002'",
        ),
        ("INTERVAL[]", "[INTERVAL '2 months 3 days']", "[INTERVAL '3 months 2 days']"),
    ],
)
def test_a_value_whose_hash_duckdb_folds_gets_a_new_key(kind, before, after):
    """DuckDB's hash gives an INTERVAL's parts, or a 128-bit value's halves,
    swapped one value: the key reads them as text, so an UPDATE swapping
    them is new content."""
    con = duckdb.connect()
    sq.set_config(connection=con)
    con.execute(f"CREATE TABLE iv AS SELECT {before}::{kind} AS i")
    first = _native.read("iv").key
    con.execute(f"UPDATE iv SET i = {after}::{kind}")
    assert _native.read("iv").key != first
    con.close()


@pytest.mark.parametrize(
    ("columns", "before", "after"),
    [
        ("x INTEGER[]", "[]", "NULL"),
        ("i INTEGER, x INTEGER[]", "1, []", "1, NULL"),
        ("x INTEGER[][]", "[[]]", "[NULL]"),
        ("x MAP(INTEGER, INTEGER)", "MAP {}", "NULL"),
        ("x STRUCT(a INTEGER)", "{'a': NULL}", "NULL"),
    ],
)
def test_an_empty_or_null_nested_value_gets_a_new_key(columns, before, after):
    """DuckDB's hash gives an empty and a NULL list or map, and a struct of
    NULLs and a NULL struct, one value: the key reads a nested column's
    text, so a row changed from one to the other is new content."""
    con = duckdb.connect()
    sq.set_config(connection=con)
    con.execute(f"CREATE TABLE n ({columns})")
    con.execute(f"INSERT INTO n VALUES ({before})")
    first = _native.read("n").key
    con.execute("DELETE FROM n")
    con.execute(f"INSERT INTO n VALUES ({after})")
    assert _native.read("n").key != first
    con.close()


@pytest.mark.parametrize(
    "collate", ["SET default_collation = 'nocase'", "COLLATE NOCASE"]
)
def test_text_changed_only_in_letter_case_gets_a_new_key(collate):
    """DuckDB's hash of a VARCHAR follows its collation; the key reads the
    text's bytes, under the connection's default or the column's own."""
    con = duckdb.connect()
    sq.set_config(connection=con)
    if collate.startswith("SET"):
        con.execute(collate)
        con.execute("CREATE TABLE w (s VARCHAR, l VARCHAR[])")
    else:
        con.execute(f"CREATE TABLE w (s VARCHAR {collate}, l VARCHAR[])")
    con.execute("INSERT INTO w VALUES ('A', ['B'])")
    first = _native.read("w").key
    con.execute("UPDATE w SET s = 'a'")
    second = _native.read("w").key
    con.execute("UPDATE w SET l = ['b']")
    assert len({first, second, _native.read("w").key}) == 3
    con.close()


def test_a_table_updated_in_place_gets_a_new_key(tmp_path):
    """A table updated in place and checkpointed gets a new key, and says so."""
    con = _shop(tmp_path)
    first = _native.read("customers", learning=True)
    con.execute("UPDATE customers SET x = x * 2")
    con.execute("CHECKPOINT")
    with pytest.warns(
        SqlearnWarning, match=r"main\.customers in shop\.duckdb"
    ) as caught:
        second = _native.read("customers", learning=True)
    assert caught[0].filename == __file__
    assert second.key != first.key
    assert second.key[2] == first.key[2] == 5000  # the row count is equal
    con.close()


def test_an_unchanged_table_keeps_its_key(tmp_path):
    """Two reads of an unchanged table give equal keys and no warning."""
    con = _shop(tmp_path)
    first = _native.read("customers", learning=True)
    con.execute("CHECKPOINT")  # nothing to write: the blocks stay
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        second = _native.read("customers", learning=True)
    assert second.key == first.key
    con.close()


def test_a_new_table_written_at_its_first_checkpoint_is_not_warned_about(tmp_path):
    """A table not yet written gets its blocks at the checkpoint: the same
    content, so the same key, and no warning."""
    con = duckdb.connect(str(tmp_path / "shop.duckdb"))
    con.execute("CREATE TABLE customers AS SELECT range::DOUBLE AS x FROM range(5000)")
    sq.set_config(connection=con)
    first = _native.read("customers", learning=True)
    con.execute("CHECKPOINT")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        second = _native.read("customers", learning=True)
    assert second.key == first.key
    con.close()


def test_an_edit_before_a_checkpoint_gets_a_new_key(tmp_path):
    """The first edit of a row group, still in the WAL, changes the key."""
    con = _shop(tmp_path)
    con.execute("CREATE TABLE other AS SELECT 1 AS a")
    con.execute("CHECKPOINT")
    first = _native.read("customers", learning=True)
    con.execute("UPDATE other SET a = 2")  # another table: no new key
    assert _native.read("customers", learning=True).key == first.key
    con.execute("UPDATE customers SET x = -x WHERE x = 3")
    with pytest.warns(SqlearnWarning, match="changed since sqlearn last learned"):
        edited = _native.read("customers", learning=True).key
    assert edited != first.key
    con.execute("CHECKPOINT")  # writes the edit seen above: said once only
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert _native.read("customers", learning=True).key == edited  # same content
    con.close()


def test_a_checkpoint_writing_inserted_rows_is_not_warned_about(tmp_path):
    """Rows added, then written by a checkpoint: no edit to warn about."""
    con = _shop(tmp_path)
    _native.read("customers", learning=True)
    con.execute("INSERT INTO customers VALUES (1)")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _native.read("customers", learning=True)  # more rows: a new key, said by it
        con.execute("CHECKPOINT")
        _native.read("customers", learning=True)  # the inserted row written
    con.close()


def test_a_read_not_for_learning_neither_warns_nor_forgets(tmp_path):
    """A read to apply leaves the warning to the next read that learns."""
    con = _shop(tmp_path)
    _native.read("customers", learning=True)
    con.execute("UPDATE customers SET x = -x WHERE x = 3")
    con.execute("CHECKPOINT")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _native.read("customers")
    with pytest.warns(SqlearnWarning, match="changed since sqlearn last learned"):
        _native.read("customers", learning=True)
    con.close()


def test_a_relation_of_a_cursor_is_accepted():
    """A relation of a cursor of the session's database is read (ADR 0100,
    amending ADR 0029)."""
    con = engine._connection()
    con.execute("CREATE TABLE shared AS SELECT 7 AS a")
    cursor = con.cursor()
    source = _native.read(cursor.sql("SELECT a FROM shared"))
    assert source.relation.fetchall() == [(7,)]
    assert source.key == _native.read(con.sql("SELECT a FROM shared")).key


def test_a_join_is_keyed_by_its_rows_in_the_order_it_gives_them():
    """The content key holds each row's number, so it follows the order a
    relation gives its rows (ADR 0100). A JOIN without ORDER BY has no fixed
    order: reading it twice may give two keys, never a stale one. With ORDER
    BY over a unique key its order is fixed, and so is its key (#116: a key
    free of the order)."""
    con = engine._connection()
    con.execute(
        "CREATE TABLE l AS SELECT range AS id, range % 7 AS g FROM range(200000)"
    )
    con.execute("CREATE TABLE r AS SELECT range AS g, range * 10 AS w FROM range(7)")
    join = "SELECT l.id, l.g, r.w FROM l JOIN r USING (g)"
    unordered = [_native.read(con.sql(join)).key for _ in range(2)]
    assert all(key[:3] == ("content", 2, 200000) for key in unordered)
    ordered = {_native.read(con.sql(join + " ORDER BY l.id")).key for _ in range(3)}
    assert len(ordered) == 1


def test_a_relation_of_another_database_is_refused():
    """A relation of another database, or of a closed connection, is refused
    as DuckDB refuses it, saying how to fix it."""
    other = duckdb.connect()
    with pytest.raises(
        SqlearnError,
        match=r"(?s)another DuckDB database.*Fix: call sq\.set_config\(connection=",
    ):
        _native.read(other.sql("SELECT 1 AS a"))
    cursor = engine._connection().cursor()
    closed = cursor.sql("SELECT 1 AS a")
    cursor.close()
    with pytest.raises(SqlearnError, match=r"(?s)connection that is closed.*Fix: "):
        _native.read(closed)


def test_a_replacement_scan_relation_is_read():
    """A relation scanning a Python frame by its name keeps working."""
    frame = pd.DataFrame({"a": [1.0, 3.0]})
    rel = engine._connection().sql("FROM frame")
    source = _native.read(rel)
    del frame, rel
    gc.collect()
    assert source.relation.fetchall() == [(1.0,), (3.0,)]


def test_a_relation_duckdb_cannot_read_is_an_input_error():
    """A relation whose table is gone is named as the input, with a Fix: line."""
    con = engine._connection()
    con.execute("CREATE TABLE gone AS SELECT 1 AS a")
    rel = con.table("gone")
    con.execute("DROP TABLE gone")
    with pytest.raises(
        SqlearnError, match=r"(?s)cannot read the relation.*Fix: check that the tables"
    ):
        _native.read(rel)


def test_a_read_only_database_accepts_a_relation(tmp_path):
    """Reading a relation or a table writes nothing to the user's database."""
    path = str(tmp_path / "user.db")
    with duckdb.connect(path) as writer:
        writer.execute("CREATE TABLE t AS SELECT range::DOUBLE AS x FROM range(10)")
    with duckdb.connect(path, read_only=True) as con:
        sq.set_config(connection=con)
        source = _native.read(con.sql("SELECT * FROM t WHERE x > 1"))
        assert len(source.relation.fetchall()) == 8
        assert len(_native.read("t").relation.fetchall()) == 10


def test_a_relation_never_leaves_a_view_in_a_database_file(tmp_path):
    """Nothing is stored in the user's database, even while the source lives."""
    path = str(tmp_path / "user.db")
    con = duckdb.connect(path)
    con.execute("CREATE TABLE t AS SELECT range::DOUBLE AS x FROM range(10)")
    sq.set_config(connection=con)
    source = _native.read(con.sql("SELECT * FROM t WHERE x > 1"))
    con.execute("CHECKPOINT")
    stored = con.sql(
        "SELECT view_name FROM duckdb_views() WHERE NOT temporary AND NOT internal"
    )
    assert stored.fetchall() == []
    assert len(source.relation.fetchall()) == 8
    con.close()


@pytest.mark.parametrize("kind", ["table", "frame", "relation", "file", "stream"])
def test_a_connection_busy_with_the_users_result_is_refused_with_a_fix(kind, tmp_path):
    """An unfinished `execute` result is named, and is still there after."""
    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT range::DOUBLE AS x FROM range(5000)")
    path = tmp_path / "t.parquet"
    con.execute(f"COPY t TO '{path}'")
    sq.set_config(connection=con)
    data = {
        "table": "t",
        "frame": pd.DataFrame({"x": [1.0, 2.0]}),
        "relation": con.table("t"),
        "file": str(path),
        "stream": _capsule(),
    }[kind]
    con.execute("SELECT * FROM t")
    with pytest.raises(SqlearnError, match=r"unfinished result.*Why:.*Fix:"):
        _native.read(data)
    assert len(con.fetchall()) == 5000
    con.close()


def test_a_connection_whose_transaction_aborted_is_refused_with_a_fix():
    """A connection whose open transaction failed refuses every statement
    until it is rolled back: a SqlearnError carrying DuckDB's reason, whose
    Fix: rolls back; once rolled back, the read works."""
    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT 1 AS a")
    sq.set_config(connection=con)
    con.execute("BEGIN")
    with pytest.raises(duckdb.Error):
        con.execute("SELECT error('boom')")
    with pytest.raises(SqlearnError) as raised:
        _native.read("t")
    message = str(raised.value)
    assert "transaction" in message
    assert "Why: " in message
    assert "Current transaction is aborted" in message
    assert "Fix: " in message
    assert "ROLLBACK" in message.split("Fix: ")[1]
    con.execute("ROLLBACK")
    assert _native.read("t").relation.fetchall() == [(1,)]
    con.close()


def test_a_connection_used_inside_its_own_query_is_refused_with_duckdbs_reason():
    """A read from inside the connection's own query is refused, carrying
    DuckDB's reason, not called an unfinished result."""
    con = duckdb.connect()
    sq.set_config(connection=con)
    caught = []

    def inner(x: int) -> int:
        try:
            _native.read("t")
        except SqlearnError as error:
            caught.append(str(error))
        return x

    con.create_function("inner", inner)
    con.execute("CREATE TABLE t AS SELECT 1 AS a")
    con.sql("SELECT inner(a) FROM t").fetchall()
    assert caught  # once a call DuckDB makes
    for message in caught:
        assert "in use" in message
        assert "unfinished result" not in message
        assert "inside a query" in message
        assert "Fix: " in message
    con.close()


@pytest.mark.skipif(
    sys.platform == "win32", reason="Windows paths are text: no undecodable bytes"
)
def test_a_path_with_undecodable_bytes_is_refused(tmp_path):
    """A path whose bytes no text decodes holds a lone surrogate, which
    DuckDB cannot hold: a SqlearnError with a Fix: line."""
    path = Path(os.fsdecode(bytes(tmp_path) + b"/d\xff.csv"))
    with pytest.raises(SqlearnError, match=r"(?s)not valid text.*Fix: "):
        _native.read(path)


def test_a_file_url_is_read_as_a_local_file(tmp_path):
    """A file:// string is a local file: keyed by its facts, read by DuckDB."""
    path = tmp_path / "d.csv"
    _write(path, "a\n1\n", 1_000_000_000)
    url = path.resolve().as_uri()
    source = _native.read(url)
    assert source.relation.fetchall() == [(1,)]
    assert source.key == ("file", (_file_entry(path),))


def test_an_input_names_where_it_comes_from(tmp_path, monkeypatch):
    """A file, a glob or a table of a database file names its origin."""
    _write(tmp_path / "d1.csv", "a\n1\n", 1_000_000_000)
    _write(tmp_path / "d2.csv", "a\n2\n", 1_000_000_000)
    monkeypatch.chdir(tmp_path)
    real = os.path.realpath(tmp_path)
    assert _native.read("d1.csv").origin == ("file", real, "d1.csv")
    assert _native.read(str(tmp_path / "d*.csv")).origin == ("file", real, "d*.csv")
    assert _native.read(tmp_path / "d1.csv").origin == ("file", real, "d1.csv")
    con = duckdb.connect(str(tmp_path / "db.duckdb"))
    con.execute("CREATE TABLE t AS SELECT 1 AS a")
    sq.set_config(connection=con)
    assert _native.read("t").origin == (
        "table",
        os.path.realpath(tmp_path / "db.duckdb"),
        "main.t",
    )
    assert _native.read(pd.DataFrame({"a": [1]})).origin is None
    assert _native.read(con.sql("SELECT 1 AS a")).origin is None
    con.close()


def test_a_table_in_memory_has_no_origin():
    """A table of the in-memory database lives in no file."""
    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT 1 AS a")
    sq.set_config(connection=con)
    assert _native.read("t").origin is None
    con.close()


def test_a_file_that_changed_since_saved_says_how(tmp_path, monkeypatch):
    """The warning names the file as the user would, and what differs."""
    path = tmp_path / "c.csv"
    real = str(path.resolve())
    monkeypatch.chdir(tmp_path)
    origin = ("file", os.path.realpath(tmp_path), "c.csv")
    with pytest.warns(SqlearnWarning) as caught:
        _native.warn_changed_since_saved(
            origin,
            ("file", ((real, 2, 2, 2, None, 7, 0, 1, None),)),
            "p.json",
            ("file", ((real, 1, 1, 1, None, 7, 0, 1, None),)),
        )
    assert str(caught[0].message) == (
        "c.csv changed since the values in p.json were learned (its size or "
        "modification time differs), so sqlearn learned them again. Fix: save "
        "the pipeline again to keep the new values."
    )
    assert caught[0].filename == __file__


def test_a_file_whose_other_facts_changed_since_saved_says_so(tmp_path, monkeypatch):
    """Only the change time differs (a same-size rewrite, its modification
    time put back): the reason names the file system's facts, never an
    empty one."""
    path = tmp_path / "c.csv"
    real = str(path.resolve())
    monkeypatch.chdir(tmp_path)
    origin = ("file", os.path.realpath(tmp_path), "c.csv")
    with pytest.warns(SqlearnWarning) as caught:
        _native.warn_changed_since_saved(
            origin,
            ("file", ((real, 1, 1, 5, None, 7, 0, 1, None),)),
            "p.json",
            ("file", ((real, 1, 1, 4, None, 7, 0, 1, None),)),
        )
    assert str(caught[0].message) == (
        "c.csv changed since the values in p.json were learned (its file "
        "system's facts differ: its change time, identity or device), so "
        "sqlearn learned them again. Fix: save the pipeline again to keep the "
        "new values."
    )


def test_a_file_whose_bytes_alone_changed_since_saved_says_so(tmp_path, monkeypatch):
    """Every fact equal, only the bytes' hash differs (a file saved while
    too fresh, rewritten within its clock's tick): the reason names the
    bytes, never the file system's facts."""
    path = tmp_path / "c.csv"
    real = str(path.resolve())
    monkeypatch.chdir(tmp_path)
    origin = ("file", os.path.realpath(tmp_path), "c.csv")
    with pytest.warns(SqlearnWarning) as caught:
        _native.warn_changed_since_saved(
            origin,
            ("file", ((real, 1, 1, 4, None, 7, 0, 1, "b" * 64, None),)),
            "p.json",
            ("file", ((real, 1, 1, 4, None, 7, 0, 1, "a" * 64, None),)),
        )
    assert str(caught[0].message) == (
        "c.csv changed since the values in p.json were learned (its bytes "
        "differ), so sqlearn learned them again. Fix: save the pipeline again "
        "to keep the new values."
    )


@pytest.mark.parametrize(
    ("saved_bytes", "now_bytes", "reason"),
    [
        # Saved while too fresh, unchanged and no longer fresh after a
        # restart: no bytes differ, only when they were hashed.
        ("a" * 64, None, "its bytes were hashed when saved and are not now"),
        (None, "a" * 64, "its bytes are hashed now and were not when saved"),
    ],
)
def test_a_file_whose_bytes_were_hashed_only_once_never_says_they_differ(
    tmp_path, monkeypatch, saved_bytes, now_bytes, reason
):
    """Every fact equal, one key alone holding the bytes' hash (spec §4.3's
    restart case): the reason says when they were hashed, never that the
    bytes differ."""
    path = tmp_path / "c.csv"
    real = str(path.resolve())
    monkeypatch.chdir(tmp_path)
    origin = ("file", os.path.realpath(tmp_path), "c.csv")
    with pytest.warns(SqlearnWarning) as caught:
        _native.warn_changed_since_saved(
            origin,
            ("file", ((real, 1, 1, 4, None, 7, 0, 1, now_bytes, None),)),
            "p.json",
            ("file", ((real, 1, 1, 4, None, 7, 0, 1, saved_bytes, None),)),
        )
    assert str(caught[0].message) == (
        f"c.csv changed since the values in p.json were learned ({reason}), "
        "so sqlearn learned them again. Fix: save the pipeline again to keep "
        "the new values."
    )


@pytest.mark.parametrize(
    ("saved", "now", "reason"),
    [
        # A key saved before every fact was read: its form, not a fact.
        (
            (1, 1),
            (1, 1, 4, None, 7, 0, 1, None, None),
            "sqlearn now keys its files another way",
        ),
        # Facts and bytes equal, the footer's digest not.
        (
            (1, 1, 4, None, 7, 0, 1, None, (3, "a" * 64)),
            (1, 1, 4, None, 7, 0, 1, None, (3, "b" * 64)),
            "its Parquet footer differs",
        ),
    ],
)
def test_a_file_key_of_another_form_or_footer_says_so(
    tmp_path, monkeypatch, saved, now, reason
):
    """No fact differs: the reason says what does, never the facts."""
    path = tmp_path / "c.csv"
    real = str(path.resolve())
    monkeypatch.chdir(tmp_path)
    origin = ("file", os.path.realpath(tmp_path), "c.csv")
    with pytest.warns(SqlearnWarning) as caught:
        _native.warn_changed_since_saved(
            origin, ("file", ((real, *now),)), "p.json", ("file", ((real, *saved),))
        )
    assert f"were learned ({reason}), so" in str(caught[0].message)


def test_a_glob_that_matches_other_files_says_which(tmp_path):
    """Files that now match or no longer match are named."""
    origin = ("file", str(tmp_path), "d*.csv")
    with pytest.warns(SqlearnWarning) as caught:
        _native.warn_changed_since_saved(
            origin,
            (
                "file",
                (
                    (str(tmp_path / "d1.csv"), 1, 1, 1, None, 7, 0, 1, None),
                    (str(tmp_path / "d3.csv"), 1, 1, 1, None, 8, 0, 1, None),
                ),
            ),
            "p.json",
            (
                "file",
                (
                    (str(tmp_path / "d1.csv"), 1, 1, 1, None, 7, 0, 1, None),
                    (str(tmp_path / "d2.csv"), 1, 1, 1, None, 9, 0, 1, None),
                ),
            ),
        )
    text = str(caught[0].message)
    assert "(it now matches d3.csv; it no longer matches d2.csv)" in text
    assert text.startswith(str(tmp_path / "d*.csv"))  # outside the working folder


def test_a_table_that_changed_since_saved_says_how(tmp_path):
    """A table of a database file is named with its file; rows, then columns,
    then values are what differ; a key of another scheme is sqlearn's
    change, not the data's."""
    origin = ("table", str(tmp_path / "shop.duckdb"), "main.t")
    saved = ("content", 1, 3, 7, (("a", "BIGINT"),))
    for now, why in (
        (("content", 1, 4, 7, (("a", "BIGINT"),)), "its row count differs"),
        (("content", 1, 3, 7, (("b", "BIGINT"),)), "its columns differ"),
        (("content", 1, 3, 8, (("a", "BIGINT"),)), "its values differ"),
        (
            ("content", 2, 3, 7, (("a", "BIGINT"),)),
            "sqlearn now keys its content another way",
        ),
    ):
        with pytest.warns(SqlearnWarning) as caught:
            _native.warn_changed_since_saved(origin, now, "p.json", saved)
        assert str(caught[0].message).startswith(
            f"the table main.t in shop.duckdb changed since the values in "
            f"p.json were learned ({why}), "
        )
    # A key saved before the scheme was in it.
    unschemed = ("content", 3, 7, (("a", "BIGINT"),))
    with pytest.warns(SqlearnWarning, match="sqlearn now keys its content another way"):
        _native.warn_changed_since_saved(origin, saved, "p.json", unschemed)


def test_a_table_read_twice_is_hashed_once(reads):
    """Reading a table twice hashes its content once: nobody wrote to it
    between, so the memory of signs gives the second read its key (#115
    part 3; the count was 2 while every read hashed)."""
    engine._connection().sql("CREATE TABLE counted AS SELECT 1 AS a")
    assert reads() == 0
    first = _native.read("counted").key
    second = _native.read("counted").key
    assert reads() == 1
    assert first == second


def test_the_fresh_key_equals_the_read_key(oracle, tmp_path):
    """The oracle gives the key `read` gives, for a table, a frame and a
    file: the one every later test compares against."""
    engine._connection().sql("CREATE TABLE oracled AS SELECT 1 AS a")
    frame = pd.DataFrame({"a": [1, 2, 3]})
    file = tmp_path / "oracle.csv"
    file.write_text("a\n1\n2\n")
    for data in ("oracled", frame, str(file)):
        assert oracle(data) == _native.read(data).key
