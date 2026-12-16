"""A DuckDB relation never gives a stale data key (#115, spec §4.6).

A relation is keyed by its rows, so each read hashes them: each test reads
before and after a change with `assert_key`, which holds the key to the key a
fresh full read gives (never stale) and to differing exactly when the content
does. The later parts of #115 keep relations hashed, and these tests hold
them to the same answers. The Arrow dataset's tests are in
test_change_datasets.py, which needs pyarrow.
"""

import _duckdb
import pandas as pd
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


def test_a_relation_over_a_changed_table_gets_a_new_key():
    """A relation over a table: each write to the table moves the key.
    Break: `content_key` (keys.cpp) hashes only the row count and the schema
    (`SELECT count(*), 0`), so an UPDATE that keeps both keeps the key.
    """
    con = engine._connection()
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    relation = con.sql("SELECT x FROM t WHERE x > 0")
    first = assert_key(relation, changed=False, before=None)
    assert_key(relation, changed=False, before=first)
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
