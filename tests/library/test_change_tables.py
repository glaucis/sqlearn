"""A DuckDB table or view never gives a stale data key (#115, spec §4.6).

Each test reads before and after a change with `assert_key`: the key must be
the key a fresh full read gives (never stale), and must differ from the key
before exactly when the content differs. A read hashes the content, or, for
a table nobody wrote to since its last key or a view nobody wrote under,
recalls that key (#115 part 3);
the later parts of #115 replace more hashes by cheaper questions, and these
tests hold them to the same answers.
"""

import sys
import threading

import _duckdb
import duckdb
import duckdb.sqltypes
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


@pytest.fixture(params=["session", "user"])
def con(request):
    """The session's own connection, then a user's, passed by `set_config`."""
    if request.param == "session":
        yield engine._connection()
        return
    user = duckdb.connect()
    sq.set_config(connection=user)
    yield user
    engine._reset_session()
    user.close()


def _key_of_rows(*values):
    """Return the key of a frame holding these integers: what a table of
    INTEGER `x` holding them is keyed as (equal content, equal key)."""
    return _native.read(pd.DataFrame({"x": list(values)}, dtype="int32")).key


@pytest.mark.parametrize("one_transaction", [True, False])
def test_a_rename_chain_never_gives_a_stale_key(con, one_transaction):
    """Tomas's case: `a`, `b`, `c`; learn from `a`; `a` renamed `d`, then `c`
    renamed `a`. The name `a` now holds other content, `d` the old.
    Break: `content_key` (keys.cpp) hashes nothing: `SELECT count(*), 0`, the schema
    and the row count alone (mutation a).
    """
    con.execute("CREATE TABLE a AS SELECT * FROM (VALUES (1), (2)) v(x)")
    con.execute("CREATE TABLE b AS SELECT * FROM (VALUES (5), (6)) v(x)")
    con.execute("CREATE TABLE c AS SELECT * FROM (VALUES (3), (4)) v(x)")
    first = assert_key("a", changed=False, before=None)
    steps = ["ALTER TABLE a RENAME TO d", "ALTER TABLE c RENAME TO a"]
    if one_transaction:
        con.execute("BEGIN")
        for step in steps:
            con.execute(step)
        con.execute("COMMIT")
    else:
        for step in steps:
            con.execute(step)
    renamed = assert_key("a", changed=True, before=first)
    assert renamed == _key_of_rows(3, 4)
    assert_key("d", changed=False, before=first)
    # The old `c`'s content made `a`'s exact values: the same content, so
    # the key of the first read again, which is right.
    con.execute("UPDATE a SET x = x - 2")
    assert_key("a", changed=False, before=first)


def test_a_table_dropped_and_made_again_with_its_row_count_gets_a_new_key(con):
    """A table dropped and made again with as many rows is other content.
    Break: `content_key` (keys.cpp) hashes nothing: `SELECT count(*), 0`, the schema
    and the row count alone (mutation a).
    """
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    first = assert_key("t", changed=False, before=None)
    con.execute("DROP TABLE t")
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (7), (8)) v(x)")
    assert_key("t", changed=True, before=first)


def test_a_value_changed_and_changed_back_gets_its_first_key_again(con):
    """A, B, A: the key follows the content, not the count of writes.
    Break: `content_key` (keys.cpp) hashes nothing: `SELECT count(*), 0`, the schema
    and the row count alone (mutation a).
    """
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    first = assert_key("t", changed=False, before=None)
    con.execute("UPDATE t SET x = 9 WHERE x = 2")
    middle = assert_key("t", changed=True, before=first)
    con.execute("UPDATE t SET x = 2 WHERE x = 9")
    assert_key("t", changed=False, before=first)
    assert middle != first


def test_the_same_rows_in_another_order_get_a_new_key(con):
    """The key holds the order of the rows (a pipeline's learning reads in
    it): the same rows reversed are another key, and back again the first.
    Break: `content_key` (keys.cpp) drops `row_number()` from the hash: the rows'
    order no longer counts (mutation b).
    """
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    first = assert_key("t", changed=False, before=None)
    con.execute("CREATE OR REPLACE TABLE t AS SELECT * FROM (VALUES (2), (1)) v(x)")
    assert_key("t", changed=True, before=first)
    con.execute("CREATE OR REPLACE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    assert_key("t", changed=False, before=first)


def test_a_rolled_back_write_keeps_the_key(con):
    """A write rolled back leaves the content, so the key.
    Break: a stateful key (a count per table, or a cache of the last read) that
    a rolled back write, or a second reader, can move or leave stale; no
    mutation of today's source fails it: it holds the later parts to today's
    answers.
    """
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    first = assert_key("t", changed=False, before=None)
    con.execute("BEGIN")
    con.execute("INSERT INTO t VALUES (3)")
    con.execute("ROLLBACK")
    # A rolled back write commits nothing, so moves no count: recalled.
    assert_key("t", changed=False, before=first, reads=0)


def test_a_read_inside_an_open_transaction_keys_what_it_sees():
    """Through a connection whose snapshot is older than another's commit, a
    read keys the data the connection sees (the trial's T6: sums 1, then 101
    once it ends), never the committed data it cannot see.
    Break: `content_key` keeps the schema alone: `SELECT 0, 0` (mutation e).
    Also guards later parts that read the committed state through another
    connection (no mutation of today's source does)
    """
    a = duckdb.connect()
    try:
        b = a.cursor()
        a.execute("CREATE TABLE t AS SELECT 1 AS x")
        sq.set_config(connection=a)
        first = assert_key("t", changed=False, before=None)
        a.execute("BEGIN")
        assert a.sql("SELECT sum(x) FROM t").fetchall() == [(1,)]
        b.execute("INSERT INTO t VALUES (100)")
        inside = assert_key("t", changed=False, before=first)
        assert inside == _key_of_rows(1)
        a.execute("INSERT INTO t VALUES (7)")  # A's own uncommitted write
        own = assert_key("t", changed=True, before=first)
        assert own == _key_of_rows(1, 7)
        a.execute("ROLLBACK")
        assert assert_key("t", changed=True, before=first) == _key_of_rows(1, 100)
    finally:
        engine._reset_session()
        a.close()


def test_a_read_through_an_older_snapshot_then_after_it_ends():
    """The key of a read through an older snapshot is not the key of the same
    table once the snapshot ends: the sums are 1, then 101.
    Break: `content_key` keeps the schema alone: `SELECT 0, 0` (mutation e).
    Also guards a later cache of a key taken inside the transaction.
    """
    a = duckdb.connect()
    try:
        b = a.cursor()
        a.execute("CREATE TABLE t AS SELECT 1 AS x")
        sq.set_config(connection=a)
        a.execute("BEGIN")
        assert a.sql("SELECT sum(x) FROM t").fetchall() == [(1,)]
        b.execute("INSERT INTO t VALUES (100)")
        old = assert_key("t", changed=False, before=None)
        assert old == _key_of_rows(1)
        a.execute("COMMIT")
        assert a.sql("SELECT sum(x) FROM t").fetchall() == [(101,)]
        new = assert_key("t", changed=True, before=old)
        assert new == _key_of_rows(1, 100)
    finally:
        engine._reset_session()
        a.close()


def _write_cursor(con, db_file):
    con.cursor().execute("INSERT INTO t VALUES (100)")


def _write_appender(con, db_file):
    con.append("t", pd.DataFrame({"x": [100]}, dtype="int32"))


def _write_second_connection(con, db_file):
    other = duckdb.connect(db_file)
    try:
        other.execute("INSERT INTO t VALUES (100)")
    finally:
        other.close()


def _write_thread(con, db_file):
    def work():
        con.cursor().execute("INSERT INTO t VALUES (100)")

    thread = threading.Thread(target=work)
    thread.start()
    thread.join()


@pytest.mark.parametrize(
    "write",
    [_write_cursor, _write_appender, _write_second_connection, _write_thread],
    ids=["cursor", "appender", "second_connection", "thread"],
)
def test_a_write_from_another_connection_a_cursor_an_appender_or_a_thread_gets_a_new_key(  # noqa: E501
    write, tmp_path
):
    """However another party writes, the key follows the content.
    Break: `content_key` keeps the schema alone: `SELECT 0, 0` (mutation e).
    Also guards a later write count that misses a writer; mutation a leaves
    it passing, as the row count moves with each insert.
    """
    db_file = str(tmp_path / "w.duckdb")
    con = duckdb.connect(db_file)
    try:
        con.execute("CREATE TABLE t AS SELECT 1 AS x")
        sq.set_config(connection=con)
        first = assert_key("t", changed=False, before=None)
        write(con, db_file)
        assert assert_key("t", changed=True, before=first) == _key_of_rows(1, 100)
    finally:
        engine._reset_session()
        con.close()


def test_use_another_schema_keys_the_table_it_resolves_to(con):
    """`t` is the table of the schema `USE` names, so its key moves with it.
    Break: `table_sql` (strings.cpp) resolves a one-part name to `memory.main.<name>`:
    `USE` and temporary tables are ignored (mutation c2).
    """
    con.execute("CREATE SCHEMA s1; CREATE SCHEMA s2")
    con.execute("CREATE TABLE s1.t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    con.execute("CREATE TABLE s2.t AS SELECT * FROM (VALUES (3), (4)) v(x)")
    con.execute("USE s1")
    first = assert_key("t", changed=False, before=None)
    # The same table under another name: one entry, nobody wrote, no read.
    assert first == assert_key("s1.t", changed=False, before=first, reads=0)
    con.execute("USE s2")
    second = assert_key("t", changed=True, before=first, reads=1)
    assert second == assert_key("s2.t", changed=False, before=second, reads=0)
    con.execute("USE s1")
    # USE is a setting's statement: it moves the settings generation every
    # sign holds (#115 part 3, ruling 8), so one read hashes, with the first
    # key, and the next recalls it.
    assert_key("t", changed=False, before=first, reads=1)
    assert_key("t", changed=False, before=first, reads=0)


def test_a_file_detached_and_another_attached_under_its_name_gets_a_new_key(
    con, tmp_path
):
    """The name `x` stays while the file under it changes.
    Break: `content_key` keeps the schema alone: `SELECT 0, 0` (mutation e).
    """
    for name, value in (("one", 1), ("two", 2)):
        other = duckdb.connect(str(tmp_path / f"{name}.duckdb"))
        other.execute(f"CREATE TABLE t AS SELECT {value} AS x")
        other.close()
    con.execute(f"ATTACH '{tmp_path / 'one.duckdb'}' AS x")
    first = assert_key("x.t", changed=False, before=None)
    con.execute("DETACH x")
    con.execute(f"ATTACH '{tmp_path / 'two.duckdb'}' AS x")
    assert assert_key("x.t", changed=True, before=first) == _key_of_rows(2)


def test_the_same_file_attached_twice_has_one_key(tmp_path):
    """DuckDB refuses a file attached twice under two names in one
    connection; two connections to it share its content, so one key.
    Break: a stateful key (a count per table, or a cache of the last read) that
    a connection's identity, or a second reader, can move or leave stale; no
    mutation of today's source fails it: it holds the later parts to today's
    answers.
    """
    path = str(tmp_path / "shared.duckdb")
    first_con = duckdb.connect(path)
    second_con = None
    try:
        first_con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
        with pytest.raises(duckdb.Error, match="already attached"):
            first_con.execute(f"ATTACH '{path}' AS again")
        second_con = duckdb.connect(path)
        sq.set_config(connection=first_con)
        one = assert_key("t", changed=False, before=None)
        sq.set_config(connection=second_con)
        # One instance for both (DuckDB's cache of instances by path), so
        # one database and one count: recalled.
        assert_key("t", changed=False, before=one, reads=0)
    finally:
        engine._reset_session()
        first_con.close()
        if second_con is not None:
            second_con.close()


def test_a_file_attached_read_only_is_keyed_by_its_content(tmp_path):
    """A file attached read-only gives the key its content gives anywhere.
    Break: a stateful key (a count per table, or a cache of the last read) that
    a file's path or size, a read-only mode, can move or leave stale; no
    mutation of today's source fails it: it holds the later parts to today's
    answers.
    """
    path = str(tmp_path / "ro.duckdb")
    writer = duckdb.connect(path)
    try:
        writer.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    finally:
        writer.close()
    con = duckdb.connect()
    try:
        sq.set_config(connection=con)
        con.execute(f"ATTACH '{path}' AS ro (READ_ONLY)")
        key = assert_key("ro.t", changed=False, before=None)
        assert key == _key_of_rows(1, 2)
        # A read-only file attachment is a doubt on Windows alone, where the
        # trial never ran (#115 part 3): hashed there at every read, recalled
        # elsewhere.
        assert_key(
            "ro.t", changed=False, before=key, reads=1 if sys.platform == "win32" else 0
        )
    finally:
        engine._reset_session()
        con.close()


def test_a_session_reset_forgets_what_it_recalled():
    """A session reset forgets every remembered key: the same connection
    passed again reads its table in full once, with the oracle's key.
    Break: `Session::reset` (bindings/session.cpp) keeps the memory of signs.
    """
    con = duckdb.connect()
    try:
        con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
        sq.set_config(connection=con)
        first = assert_key("t", changed=False, before=None, reads=1)
        engine._reset_session()
        sq.set_config(connection=con)
        assert_key("t", changed=False, before=first, reads=1)
    finally:
        engine._reset_session()
        con.close()


def test_a_temporary_table_over_a_real_one_is_keyed_while_it_exists(con):
    """A temporary table shadows the real one of its name, and its key is its
    own while it exists; the real table's again once it is gone.
    Break: `table_sql` (strings.cpp) resolves a one-part name to `memory.main.<name>`:
    `USE` and temporary tables are ignored (mutation c2).
    """
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    real = assert_key("t", changed=False, before=None)
    con.execute("CREATE TEMP TABLE t AS SELECT * FROM (VALUES (8), (9)) v(x)")
    shadow = assert_key("t", changed=True, before=real)
    assert shadow == _key_of_rows(8, 9)
    con.execute("DROP TABLE temp.main.t")
    # Nobody wrote to the real table, and a table's sign counts its own
    # database alone (#115 part 3, ruling 9): its key is recalled, no read.
    assert_key("t", changed=False, before=real, reads=0)


def test_a_view_redefined_gets_a_new_key(con):
    """A view given another query is other content.
    Break: `content_key` (keys.cpp) hashes nothing: `SELECT count(*), 0`, the schema
    and the row count alone (mutation a).
    """
    con.execute("CREATE VIEW v AS SELECT 1 AS x")
    first = assert_key("v", changed=False, before=None)
    con.execute("CREATE OR REPLACE VIEW v AS SELECT 2 AS x")
    assert_key("v", changed=True, before=first)


def test_a_view_over_a_view_gets_a_new_key_when_the_inner_view_changes(con):
    """A change two views down is a change of the outer view.
    Break: `content_key` (keys.cpp) hashes nothing: `SELECT count(*), 0`, the schema
    and the row count alone (mutation a).
    """
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    con.execute("CREATE VIEW inner_v AS SELECT x FROM t")
    con.execute("CREATE VIEW outer_v AS SELECT x FROM inner_v")
    first = assert_key("outer_v", changed=False, before=None)
    con.execute("CREATE OR REPLACE VIEW inner_v AS SELECT x + 10 AS x FROM t")
    second = assert_key("outer_v", changed=True, before=first)
    con.execute("INSERT INTO t VALUES (3)")
    assert_key("outer_v", changed=True, before=second)


def test_a_view_reading_a_file_a_frame_a_table_function_or_random(con, tmp_path):
    """A view's content is what its query gives now, whatever it reads.
    Break: `content_key` (keys.cpp) hashes nothing: `SELECT count(*), 0`, the schema
    and the row count alone (mutation a). Mutation c2 fails its
    temporary view too.
    """
    path = tmp_path / "d.csv"
    path.write_text("x\n1\n2\n")
    con.execute(f"CREATE VIEW over_file AS FROM read_csv('{path}')")
    file_key = assert_key("over_file", changed=False, before=None)
    path.write_text("x\n1\n5\n")
    assert_key("over_file", changed=True, before=file_key)

    frame = pd.DataFrame({"x": [1, 2]})
    con.register("fr", frame)
    con.execute("CREATE TEMP VIEW over_frame AS FROM fr")
    frame_key = assert_key("over_frame", changed=False, before=None)
    con.register("fr", pd.DataFrame({"x": [1, 3]}))
    assert_key("over_frame", changed=True, before=frame_key)

    # A table function whose output moves with no change to the view.
    con.execute(
        "CREATE VIEW over_fn AS SELECT table_name FROM duckdb_tables() "
        "WHERE NOT internal AND table_name <> 'unrelated' ORDER BY table_name"
    )
    fn_key = assert_key("over_fn", changed=False, before=None)
    con.execute("CREATE TABLE made_later AS SELECT 1 AS x")
    assert_key("over_fn", changed=True, before=fn_key)


def test_a_view_over_random_gives_a_new_key_at_each_read(con, reads):
    """`random()` is another value at each read: two reads, two keys, and one
    full read each (the oracle cannot equal a random answer).
    Break: `content_key` keeps the schema alone: `SELECT 0, 0` (mutation e).
    """
    con.execute("CREATE VIEW r AS SELECT random() AS x FROM range(3)")
    first = _native.read("r").key
    second = _native.read("r").key
    assert first != second
    assert reads() == 2


def test_a_view_holding_a_python_function_is_hashed_on_every_read(con):
    """A user's own function may answer otherwise at any read, whatever it
    declares (ruling 3): a view calling one is hashed each time, and a
    function it holds registered again with another body is seen.
    Break: `function_doubt` (sources.cpp) allows any function whose
    stability is `CONSISTENT`, built-in or not.
    """
    step = {"by": 1}
    con.create_function(
        "bump",
        lambda x: x + step["by"],
        [duckdb.sqltypes.BIGINT],
        duckdb.sqltypes.BIGINT,
        side_effects=False,
    )
    con.execute("CREATE TABLE t AS SELECT * FROM range(3) v(x)")
    con.execute("CREATE VIEW v AS SELECT bump(x) AS y FROM t")
    first = assert_key("v", changed=False, before=None, reads=1)
    assert_key("v", changed=False, before=first, reads=1)
    step["by"] = 5
    assert_key("v", changed=True, before=first, reads=1)


def test_a_python_function_inside_a_lambda_is_hashed_on_every_read(con):
    """A lambda's body is in its function's bind data, not among its
    children: a user's function there is a doubt as anywhere else.
    Break: `expression_doubts` (sources.cpp) skips a lambda's body.
    """
    step = {"by": 1}
    con.create_function(
        "bump",
        lambda x: x + step["by"],
        [duckdb.sqltypes.BIGINT],
        duckdb.sqltypes.BIGINT,
        side_effects=False,
    )
    con.execute("CREATE TABLE t AS SELECT * FROM range(3) v(x)")
    con.execute(
        "CREATE VIEW lam AS SELECT list_transform([x], lambda z: bump(z)) AS y FROM t"
    )
    first = assert_key("lam", changed=False, before=None, reads=1)
    assert_key("lam", changed=False, before=first, reads=1)
    step["by"] = 5
    assert_key("lam", changed=True, before=first, reads=1)


def test_a_setting_changed_under_a_view_gets_a_new_key(con):
    """A setting the view's query reads is part of its content: `TimeZone`
    moves a timestamp cast, `search_path` moves the table a name names.
    Break: `content_key` keeps the schema alone: `SELECT 0, 0` (mutation e).
    """
    con.execute("SET TimeZone = 'UTC'")
    con.execute(
        "CREATE VIEW vz AS "
        "SELECT '2024-06-01 12:00:00+00'::TIMESTAMPTZ::TIMESTAMP AS ts"
    )
    first = assert_key("vz", changed=False, before=None)
    con.execute("SET TimeZone = 'Asia/Tokyo'")
    assert_key("vz", changed=True, before=first)

    con.execute("CREATE SCHEMA s1; CREATE SCHEMA s2")
    con.execute("CREATE TABLE s1.u AS SELECT 1 AS x")
    con.execute("CREATE TABLE s2.u AS SELECT 2 AS x")
    con.execute("SET search_path = 's1'")
    con.execute("CREATE VIEW main.vs AS SELECT x FROM u")
    on_s1 = assert_key("main.vs", changed=False, before=None)
    con.execute("SET search_path = 's2'")
    assert_key("main.vs", changed=True, before=on_s1)


def test_a_variable_changed_under_a_view_gets_a_new_key(con):
    """A variable leaves no trace in a bound plan (the trial's T8), so only
    the content tells: 2024, then 2020.
    Break: `content_key` keeps the schema alone: `SELECT 0, 0` (mutation e).
    """
    con.execute(
        "CREATE TABLE t AS SELECT * FROM (VALUES (2019), (2021), (2025)) v(year)"
    )
    con.execute(
        "CREATE VIEW v AS SELECT year FROM t WHERE year >= getvariable('from_year')"
    )
    con.execute("SET VARIABLE from_year = 2024")
    first = assert_key("v", changed=False, before=None)
    con.execute("SET VARIABLE from_year = 2020")
    assert_key("v", changed=True, before=first)


def test_a_table_and_a_view_over_it_share_a_key(con):
    """The same content is the same key, a table or a view.
    Break: `content_key` keeps the schema alone: `SELECT 0, 0` (mutation e).
    Also guards a key that lets the kind of object in.
    """
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1), (2)) v(x)")
    con.execute("CREATE VIEW v AS FROM t")
    table_key = assert_key("t", changed=False, before=None)
    # A view nobody wrote under is recalled at its second read (#115 part 3).
    assert_key("v", changed=False, before=table_key, reads=1)
    assert_key("v", changed=False, before=table_key, reads=0)
    con.execute("INSERT INTO t VALUES (3)")
    moved = assert_key("t", changed=True, before=table_key)
    assert_key("v", changed=False, before=moved)


def test_an_empty_table_and_one_row_have_different_keys(con):
    """No rows and one row are other content.
    Break: `content_key` keeps the schema alone: `SELECT 0, 0` (mutation e).
    Mutation a leaves it passing: the row count tells no rows from one.
    """
    con.execute("CREATE TABLE t (x INTEGER)")
    empty = assert_key("t", changed=False, before=None)
    con.execute("INSERT INTO t VALUES (1)")
    one = assert_key("t", changed=True, before=empty)
    con.execute("INSERT INTO t VALUES (2)")
    two = assert_key("t", changed=True, before=one)
    assert two != empty
