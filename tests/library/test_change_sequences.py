"""Generated sequences of changes never give a stale data key (#115).

A Hypothesis state machine writes to two tables, `a` and `b`, a spare name
`c` and a view `v` over `a`, in any order and inside or outside transactions,
and after every step reads each of them. The key read must be the oracle's
(a fresh full read), so never stale. The model keeps each table's rows as a
sorted multiset and decides only "the same rows or not": the key must differ
from the last one when the rows changed, and equal it when nothing touched
the name since the last read. When only the order may have moved (an update,
a rollback, a rename: DuckDB gives no order without `ORDER BY`, and the order
is part of today's key, #116), the key is held to the oracle's alone.
"""

from collections import Counter

import _duckdb
import duckdb
import pytest
from hypothesis import event, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)

import sqlearn as sq
from sqlearn import _native
from tests.library._changes import assert_key

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)

_TABLES = ("a", "b", "c")
_VALUES = st.integers(min_value=0, max_value=3)
_ROWS = st.lists(_VALUES, max_size=4)

# The view's definitions: what each makes of `a`'s rows, the variable `lo`
# and the time zone's hour of noon UTC.
_VIEWS = {
    "plain": ("SELECT x FROM a", lambda x, lo, hour: x),
    "shifted": ("SELECT x + 10 AS x FROM a", lambda x, lo, hour: x + 10),
    "filtered": (
        "SELECT x FROM a WHERE x >= getvariable('lo')",
        lambda x, lo, hour: x if x >= lo else None,
    ),
    "zoned": (
        "SELECT x + hour('2024-06-01 12:00:00+00'::TIMESTAMPTZ)::INTEGER AS x FROM a",
        lambda x, lo, hour: x + hour,
    ),
}
_ZONES = {"UTC": 12, "Asia/Tokyo": 21, "America/New_York": 8}


def _sql_rows(rows):
    return ", ".join(f"({x})" for x in rows)


class ChangeSequences(RuleBasedStateMachine):
    """One connection, its tables and view, and the model of their rows."""

    def __init__(self):
        super().__init__()
        engine._reset_session()
        self.con = duckdb.connect()
        sq.set_config(connection=self.con)
        self.tables: dict[str, list[int] | None] = {"a": [1, 2], "b": [], "c": None}
        self.view = "plain"
        self.lo = 1
        self.zone = "UTC"
        # The model at BEGIN, while a transaction is open.
        self.saved: tuple[dict[str, list[int] | None], str] | None = None
        self.touched = set(_TABLES) | {"v"}
        self.last = {}
        self.con.execute("SET TimeZone = 'UTC'")
        self.con.execute("SET VARIABLE lo = 1")
        self.con.execute("CREATE TABLE a (x INTEGER)")
        self.con.execute("INSERT INTO a VALUES (1), (2)")
        self.con.execute("CREATE TABLE b (x INTEGER)")
        self.con.execute(f"CREATE VIEW v AS {_VIEWS['plain'][0]}")

    def teardown(self):
        """Leave the session at its defaults and close the connection."""
        engine._reset_session()
        self.con.close()

    # -- the model -------------------------------------------------------

    def _view_rows(self):
        """Return the view's rows as the model makes them, None without `a`."""
        if self.tables["a"] is None:
            return None
        make = _VIEWS[self.view][1]
        rows = self.tables["a"] or []
        made = (make(x, self.lo, _ZONES[self.zone]) for x in rows)
        return [x for x in made if x is not None]

    def _rows(self, name):
        """Return the model's rows of a name, None when it does not exist."""
        return self._view_rows() if name == "v" else self.tables[name]

    def _touch(self, *names):
        """Mark names whose rows' order a step may have moved."""
        self.touched.update(names)
        if "a" in names:
            self.touched.add("v")

    # -- the writes ------------------------------------------------------

    @rule(name=st.sampled_from(_TABLES), rows=st.lists(_VALUES, min_size=1, max_size=3))
    def insert(self, name, rows):
        """Insert rows into a table that exists."""
        held = self.tables[name]
        if held is None:
            return
        self.con.execute(f"INSERT INTO {name} VALUES {_sql_rows(rows)}")
        self.tables[name] = held + rows
        self._touch(name)

    @rule(name=st.sampled_from(_TABLES), old=_VALUES, new=_VALUES)
    def update(self, name, old, new):
        """Set every `old` value of a table to `new`."""
        held = self.tables[name]
        if held is None:
            return
        self.con.execute(f"UPDATE {name} SET x = {new} WHERE x = {old}")
        self.tables[name] = [new if x == old else x for x in held]
        self._touch(name)

    @rule(name=st.sampled_from(_TABLES), value=_VALUES)
    def delete(self, name, value):
        """Delete every row of a value from a table."""
        held = self.tables[name]
        if held is None:
            return
        self.con.execute(f"DELETE FROM {name} WHERE x = {value}")
        self.tables[name] = [x for x in held if x != value]
        self._touch(name)

    @rule(source=st.sampled_from(_TABLES), into=st.sampled_from(_TABLES))
    def rename(self, source, into):
        """Rename a table to a name not taken."""
        if self.tables[source] is None or self.tables[into] is not None:
            return
        self.con.execute(f"ALTER TABLE {source} RENAME TO {into}")
        self.tables[into], self.tables[source] = self.tables[source], None
        self._touch(source, into)

    @rule(name=st.sampled_from(_TABLES))
    def drop(self, name):
        """Drop a table (the view over `a` stays, unreadable without it)."""
        if self.tables[name] is None:
            return
        self.con.execute(f"DROP TABLE {name}")
        self.tables[name] = None
        self._touch(name)

    @rule(name=st.sampled_from(_TABLES), rows=_ROWS)
    def create(self, name, rows):
        """Make a table under a free name, with these rows."""
        if self.tables[name] is not None:
            return
        self.con.execute(f"CREATE TABLE {name} (x INTEGER)")
        if rows:
            self.con.execute(f"INSERT INTO {name} VALUES {_sql_rows(rows)}")
        self.tables[name] = list(rows)
        self._touch(name)

    @rule(kind=st.sampled_from(sorted(_VIEWS)))
    def replace_view(self, kind):
        """Give the view another query."""
        if self.tables["a"] is None:
            return  # DuckDB binds a view's query when it is made
        self.con.execute(f"CREATE OR REPLACE VIEW v AS {_VIEWS[kind][0]}")
        self.view = kind
        self._touch("v")

    @rule(lo=_VALUES)
    def set_variable(self, lo):
        """Move the variable the filtered view reads."""
        self.con.execute(f"SET VARIABLE lo = {lo}")
        self.lo = lo
        self._touch("v")

    @rule(zone=st.sampled_from(sorted(_ZONES)))
    def set_time_zone(self, zone):
        """Move the time zone the zoned view reads."""
        self.con.execute(f"SET TimeZone = '{zone}'")
        self.zone = zone
        self._touch("v")

    # -- the transactions ------------------------------------------------

    @precondition(lambda self: self.saved is None)
    @rule()
    def begin(self):
        """Open a transaction, keeping the model to roll back to."""
        self.con.execute("BEGIN")
        self.saved = (dict(self.tables), self.view)

    @precondition(lambda self: self.saved is not None)
    @rule()
    def commit(self):
        """Commit the open transaction."""
        self.con.execute("COMMIT")
        self.saved = None

    @precondition(lambda self: self.saved is not None)
    @rule()
    def rollback(self):
        """Roll the open transaction back, and the model with it."""
        self.con.execute("ROLLBACK")
        # The variable and the time zone are not transactional.
        assert self.saved is not None  # the precondition
        self.tables, self.view = self.saved
        self.saved = None
        self._touch(*_TABLES)

    # -- the reads -------------------------------------------------------

    @invariant()
    def every_key_is_the_oracles_and_moves_with_the_rows(self):
        """Read each name that exists: the oracle's key, moved by its rows."""
        for name in (*_TABLES, "v"):
            rows = self._rows(name)
            if rows is None:
                self.last.pop(name, None)
                continue
            seen = self.con.sql(f"SELECT x FROM {name} ORDER BY x").fetchall()
            assert [x for (x,) in seen] == sorted(rows)  # the model is right
            before = self.last.get(name)
            if before is None:
                event("a first read")
                # The model does not follow the signs (a table may be
                # recalled or hashed): the count is free, the key checked.
                key = assert_key(name, changed=False, before=None, reads=None)
            elif Counter(before[1]) != Counter(rows):
                event("other rows: a new key")
                key = assert_key(name, changed=True, before=before[0], reads=None)
            elif name not in self.touched:
                event("untouched: the last key")
                key = assert_key(name, changed=False, before=before[0], reads=None)
            else:  # the same rows, perhaps in another order: the oracle alone
                event("the same rows touched: the oracle's key")
                key = assert_key(name, changed=False, before=None, reads=None)
            self.last[name] = (key, list(rows))
        self.touched = set()


# One rule set, two lengths: the by-change run is short, and the long run (the
# spec's "long generated runs") is marked slow, so it runs in the full tier.
def test_generated_changes_never_give_a_stale_key():
    """Fifty generated sequences of twenty steps."""
    run_state_machine_as_test(
        ChangeSequences,
        settings=settings(
            database=None, max_examples=50, stateful_step_count=20, deadline=None
        ),
    )


@pytest.mark.slow
def test_long_generated_changes_never_give_a_stale_key():
    """Two hundred generated sequences of twenty steps, in the full tier."""
    run_state_machine_as_test(
        ChangeSequences,
        settings=settings(
            database=None, max_examples=200, stateful_step_count=20, deadline=None
        ),
    )
