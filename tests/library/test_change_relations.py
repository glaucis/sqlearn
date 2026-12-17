"""A DuckDB relation never gives a stale data key (#115, spec §4.6).

Each test reads before and after a change with `assert_key`, which holds the
key to the key a fresh full read gives (never stale), to differing exactly
when the content does, and to the full reads stated. A relation over tables,
views and local files nobody changed is keyed by its sign with no read (part
5, E1); one over anything else (a frame, a table function, a file too fresh)
is hashed on every read. The Arrow dataset's tests are in
test_change_datasets.py, which needs pyarrow.
"""

import _duckdb
import duckdb
import pandas as pd
import pytest

import sqlearn as sq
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


@pytest.fixture
def facts_alone():
    """No file written in the past is too fresh while the test runs: its
    facts alone decide, as for a file left alone for a while."""
    engine._set_fresh_margin(0)
    yield
    engine._set_fresh_margin(10.0)


def test_a_relation_over_a_changed_table_gets_a_new_key():
    """A relation over a table: each write to the table moves the key.
    Break: `content_key` (keys.cpp) hashes only the row count and the schema
    (`SELECT count(*), 0`), so an UPDATE that keeps both keeps the key.
    """
    con = engine._connection()
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    relation = con.sql("SELECT x FROM t WHERE x > 0")
    first = assert_key(relation, changed=False, before=None)
    # Nobody wrote to the table: its sign gives the key with no read.
    assert_key(relation, changed=False, before=first, reads=0)
    con.execute("UPDATE t SET x = x + 10")
    second = assert_key(relation, changed=True, before=first)
    con.execute("INSERT INTO t VALUES (3)")
    assert_key(relation, changed=True, before=second)
    con.execute("UPDATE t SET x = x - 10 WHERE x > 10")
    con.execute("DELETE FROM t WHERE x = 3")
    assert_key(relation, changed=False, before=first)


def test_a_relation_of_a_cursor_over_a_changed_table_gets_a_new_key():
    """A relation made by a cursor of the session's database: a write through
    the session's own connection moves its key.
    Break: `hash_object` (inputs.cpp) caches the key by the relation's text,
    so the same text over new rows keeps the old key.
    """
    con = engine._connection()
    con.execute("CREATE TABLE shared AS SELECT 7 AS a")
    relation = con.cursor().sql("SELECT a FROM shared")
    first = assert_key(relation, changed=False, before=None)
    con.execute("UPDATE shared SET a = 8")
    second = assert_key(relation, changed=True, before=first)
    other = con.cursor()
    other.execute("INSERT INTO shared VALUES (9)")
    assert_key(relation, changed=True, before=second)


def test_a_relation_with_a_variable_changed_gets_a_new_key():
    """A relation reading a SQL variable gives other rows when the variable
    is set again, though the table and the text are the same.
    Break: `content_key` (keys.cpp) keys a relation by the tables its text
    names (a sources key), which a variable is not.
    """
    con = engine._connection()
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    con.execute("SET VARIABLE v = 100")
    relation = con.sql("SELECT x + getvariable('v') AS y FROM t")
    first = assert_key(relation, changed=False, before=None)
    con.execute("SET VARIABLE v = 200")
    second = assert_key(relation, changed=True, before=first)
    con.execute("SET VARIABLE v = 100")
    assert_key(relation, changed=False, before=first)
    assert second != first


def test_a_relation_joining_a_frame_gets_a_new_key_when_the_frame_changes():
    """A relation joining a table to a pandas frame registered by name: the
    name registered again to a changed frame moves the key, the table and the
    text not having changed.
    Break: `content_key` (keys.cpp) keys a relation by its tables alone and
    leaves out the frames its text reads.
    """
    con = engine._connection()
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2), (3)) v(x)")
    frame = pd.DataFrame({"x": [1, 2, 3], "w": [10, 20, 30]})
    con.register("frame", frame)
    relation = con.sql("SELECT t.x, frame.w FROM t JOIN frame USING (x) ORDER BY t.x")
    first = assert_key(relation, changed=False, before=None)
    con.register("frame", frame.assign(w=[10, 99, 30]))
    second = assert_key(relation, changed=True, before=first)
    con.register("frame", frame)
    assert_key(relation, changed=False, before=first)
    assert second != first


def test_a_relation_over_a_frame_edited_in_place_reads_and_keys_its_old_rows():
    """A frame registered by name and then edited in place (`frame.loc`):
    under pandas copy-on-write the frame gets a new buffer and DuckDB keeps
    reading the old one, so the relation gives the old rows, and its key is
    unchanged and the oracle's.
    Break: a later key reads the frame's current buffer while the relation
    reads the old one, so the key moves though the rows the relation gives
    have not.
    """
    con = engine._connection()
    frame = pd.DataFrame({"x": [1, 2, 3], "w": [10, 20, 30]})
    con.register("frame", frame)
    relation = con.sql("SELECT x, w FROM frame ORDER BY x")
    old = relation.fetchall()
    first = assert_key(relation, changed=False, before=None)
    frame.loc[1, "w"] = 99
    assert relation.fetchall() == old
    assert_key(relation, changed=False, before=first)


def test_a_relation_over_a_frame_named_by_its_variable_keys_the_rows_it_returns():
    """A frame read through the name of the Python variable holding it, then
    edited in place (`df.loc`) and the variable bound again: the relation
    keeps the frame it resolved when made (a shallow copy, which pandas'
    copy-on-write leaves on the old buffer), so it returns its old rows, and
    its key moves exactly when the rows it returns do.
    Break: a key that resolves the name again at each read, so it follows
    the variable while the relation gives its first rows.
    """
    con = engine._connection()
    df = pd.DataFrame({"a": [1, 2, 3]})
    relation = con.sql("SELECT a FROM df ORDER BY a")
    old = relation.fetchall()
    first = assert_key(relation, changed=False, before=None)
    df.loc[0, "a"] = 9
    assert relation.fetchall() == old
    assert_key(relation, changed=False, before=first)
    df = pd.DataFrame({"a": [7, 8, 9]})
    assert relation.fetchall() == old
    assert_key(relation, changed=False, before=first)
    assert con.sql("SELECT a FROM df ORDER BY a").fetchall() == [(7,), (8,), (9,)]


@pytest.mark.parametrize("where", ["session", "user", "user's cursor"])
def test_a_relation_over_an_unchanged_table_and_file_is_keyed_with_no_read(
    where, tmp_path, facts_alone
):
    """A relation over a table and a Parquet file nobody changed is keyed by
    its sign: no full read, no byte read, on sqlearn's own connection, a
    user's, and a relation of a cursor of the user's; a write to the table
    or the file moves the key.
    Break: `key_relation` (reading.cpp) hashing on every read, or its sign
    leaving out the file's facts, so the rewritten file is recalled stale.
    """
    if where == "session":
        con = engine._connection()
    else:
        con = duckdb.connect()
        sq.set_config(connection=con)
    maker = con.cursor() if where == "user's cursor" else con
    path = tmp_path / "p.parquet"
    con.execute(f"COPY (SELECT range AS x, range * 10 AS y FROM range(4)) TO '{path}'")
    con.execute("CREATE TABLE t AS SELECT range AS x FROM range(4)")
    relation = maker.sql(
        f"SELECT t.x, p.y FROM t JOIN read_parquet('{path}') p USING (x) ORDER BY t.x"
    )
    first = assert_key(relation, changed=False, before=None)
    bytes_before = engine._byte_reads()
    assert_key(relation, changed=False, before=first, reads=0)
    assert engine._byte_reads() == bytes_before
    con.execute("UPDATE t SET x = x + 1 WHERE x = 3")
    second = assert_key(relation, changed=True, before=first)
    assert_key(relation, changed=False, before=second, reads=0)
    con.execute(f"COPY (SELECT range AS x, range * 99 AS y FROM range(5)) TO '{path}'")
    assert_key(relation, changed=True, before=second)
    if where != "session":
        engine._reset_session()
        con.close()


def test_a_relation_over_a_frame_is_hashed_every_read(tmp_path, facts_alone):
    """A relation over a frame, or joining a file to a frame, is hashed on
    every read: nothing short of its values shows a frame changed.
    Break: the walk (sources.cpp) allowing the frame's scan, so the frame
    edited and registered again under its name is recalled stale.
    """
    con = engine._connection()
    frame = pd.DataFrame({"x": [1, 2, 3]})
    con.register("fr", frame)
    relation = con.sql("SELECT x FROM fr ORDER BY x")
    first = assert_key(relation, changed=False, before=None)
    assert_key(relation, changed=False, before=first)
    assert_key(con.from_df(frame), changed=False, before=None)
    path = tmp_path / "d.csv"
    path.write_text("x,w\n1,10\n2,20\n")
    joined = con.sql(f"SELECT x, w FROM fr JOIN '{path}' USING (x) ORDER BY x")
    before = assert_key(joined, changed=False, before=None)
    con.register("fr", pd.DataFrame({"x": [1, 1, 2]}))
    assert_key(joined, changed=True, before=before)


def test_a_relation_of_a_cursor_in_an_open_transaction_is_keyed_by_what_is_committed():
    """A relation made by a cursor whose transaction is open is read on the
    session's connection, which sees what is committed: its key follows the
    commit, never the cursor's own writes before it.
    Break: binding the relation's text on its cursor, which sees the
    uncommitted row, so the key names rows the read does not give.
    """
    con = engine._connection()
    con.execute("CREATE TABLE t AS SELECT 1 AS x")
    cursor = con.cursor()
    cursor.execute("BEGIN")
    cursor.execute("INSERT INTO t VALUES (2)")
    relation = cursor.sql("SELECT x FROM t ORDER BY x")
    first = assert_key(relation, changed=False, before=None)
    assert first[2] == 1
    assert_key(relation, changed=False, before=first, reads=0)
    cursor.execute("COMMIT")
    second = assert_key(relation, changed=True, before=first)
    assert second[2] == 2
    assert_key(relation, changed=False, before=second, reads=0)


def test_a_relation_whose_name_falls_to_a_python_variable_is_hashed():
    """A name no table has falls to DuckDB's lookup of the caller's Python
    variables: a relation there is read through its text, which no count,
    setting or file follows, so the read is hashed every time and the key
    follows the variable bound again.
    Break: the walk (sources.cpp) trusting the variable's subquery, whose
    plan holds tables alone, so the rebound variable is recalled stale.
    """
    con = engine._connection()
    con.execute("CREATE TABLE u AS SELECT range AS x FROM range(10)")
    con.execute("CREATE TABLE rel AS SELECT 1 AS x")
    outer = con.sql("SELECT count(*) AS n, sum(x) AS s FROM rel")
    con.execute("DROP TABLE rel")
    keys = []
    for bound in (5, 1):
        rel = con.sql(f"SELECT x FROM u WHERE x > {bound}")
        assert rel is not None
        for _ in range(2):
            start = engine._full_reads()
            key = _native.read(outer).key
            assert engine._full_reads() - start == 1
            assert key == engine._fresh_key(outer)
            keys.append(key)
    assert keys[0] == keys[1] != keys[2] == keys[3]


def test_a_view_whose_name_falls_to_a_python_variable_is_hashed():
    """The same through a view, bound again by name at every read.
    Break: as above, through `key_named`'s view.
    """
    con = engine._connection()
    con.execute("CREATE TABLE u AS SELECT range AS x FROM range(10)")
    con.execute("CREATE TABLE rel AS SELECT 1 AS x")
    con.execute("CREATE VIEW v AS SELECT count(*) AS n, sum(x) AS s FROM rel")
    con.execute("DROP TABLE rel")
    keys = []
    for bound in (5, 1):
        rel = con.sql(f"SELECT x FROM u WHERE x > {bound}")
        assert rel is not None
        for _ in range(2):
            start = engine._full_reads()
            key = _native.read("v").key
            assert engine._full_reads() - start == 1
            assert key == engine._fresh_key("v")
            keys.append(key)
    assert keys[0] == keys[1] != keys[2] == keys[3]


def test_a_relation_over_a_registered_relation_is_still_recalled():
    """A relation naming a Python relation when it is built holds it as a
    registered source, one object that never changes: read by its sign,
    recalled while nobody writes, and unchanged by the variable bound again.
    Break: making every name a replacement scan gives a doubt, registered
    sources too, so the second read hashes.
    """
    con = engine._connection()
    con.execute("CREATE TABLE u AS SELECT range AS x FROM range(10)")
    rel = con.sql("SELECT x FROM u WHERE x > 5")
    outer = con.sql("SELECT count(*) AS n, sum(x) AS s FROM rel")
    first = assert_key(outer, changed=False, before=None)
    assert_key(outer, changed=False, before=first, reads=0)
    rel = con.sql("SELECT x FROM u WHERE x > 1")
    assert rel is not None
    assert_key(outer, changed=False, before=first, reads=0)
    con.execute("INSERT INTO u VALUES (20)")
    assert_key(outer, changed=True, before=first)
