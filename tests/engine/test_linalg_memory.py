"""The linear algebra's working memory is DuckDB's: the copy of the matrix, the
answer and LAPACK's workspace come from DuckDB's buffer allocator, counted
against memory_limit, and a call that cannot fit is refused with Why: and Fix:
before any work (docs/specs/native-engine-phase-3a.md §4.3).

The assertions are DuckDB's own accounting, exact and the same from run to
run, as tests/engine/test_gram_memory.py's are: a 1,024-order eigh needs about
42 MB of working memory, refused under a limit of 16 MB, answered under
256 MB, and DuckDB holds no more memory after either query than before it.
That the memory is counted at all is proved apart: under a limit sqlearn's
own check passes, the call is stopped by DuckDB alone once a table holds part
of the limit, and answers once it does not. The order is small enough for a
second: the proofs do not need the largest (the width limit's own tests are
in sqlearn_cholesky.test).
"""

import re

import duckdb
import pytest

ORDER = 1024
IDENTITY = (
    f"list_transform(range({ORDER}), lambda i:"
    f" list_transform(range({ORDER}), lambda j: (i = j)::DOUBLE))"
)
"""An identity built in SQL, its working memory far past a small limit."""


def _in_use(con: duckdb.DuckDBPyConnection) -> int:
    # Not the object cache: it is DuckDB's own, by design.
    row = con.execute(
        "SELECT coalesce(sum(memory_usage_bytes), 0) FROM duckdb_memory()"
        " WHERE tag <> 'OBJECT_CACHE'"
    ).fetchone()
    assert row is not None
    return int(row[0])


def _connect(limit: str) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    registered = con.execute(
        "SELECT count(*) FROM duckdb_functions() WHERE function_name = 'sqlearn_eigh'"
    ).fetchone()
    if not registered or registered[0] == 0:
        pytest.skip("sqlearn_eigh is not built here")
    con.execute(f"SET memory_limit = '{limit}'")
    return con


def test_eigh_past_the_memory_limit_is_refused_naming_it() -> None:
    """Under 16 MB, a 1,024-order eigh is refused with Why: naming
    memory_limit: its working memory is checked before it is taken. DuckDB
    holds no more memory after the refusal than before."""
    con = _connect("16MB")
    before = _in_use(con)

    with pytest.raises(duckdb.OutOfMemoryException) as refused:
        con.execute(f"SELECT len(sqlearn_eigh({IDENTITY}).values)").fetchone()

    text = str(refused.value)
    assert "sqlearn_eigh: " in text
    assert "\nWhy: " in text
    assert "memory_limit" in text.split("\nWhy: ")[1].split("\nFix: ")[0]
    assert "\nFix: " in text
    assert _in_use(con) <= before


def test_eigh_within_the_memory_limit_answers_and_gives_it_back() -> None:
    """Under 256 MB the same call answers, and DuckDB holds no more memory
    after it than before: the working memory is given back."""
    con = _connect("256MB")
    before = _in_use(con)

    row = con.execute(
        f"SELECT len(e.values), list_min(e.values), list_max(e.values)"
        f" FROM (SELECT sqlearn_eigh({IDENTITY}) AS e)"
    ).fetchone()

    assert row == (ORDER, 1.0, 1.0)
    assert _in_use(con) <= before


def _need_mb() -> float:
    """The least working memory of the 1,024-order eigh, as sqlearn's own
    refusal states it, in MB."""
    con = _connect("16MB")
    with pytest.raises(duckdb.OutOfMemoryException) as refused:
        con.execute(f"SELECT sqlearn_eigh({IDENTITY})").fetchone()
    found = re.search(r"at least about ([0-9.]+) MB", str(refused.value))
    assert found is not None
    return float(found.group(1))


HELD_ROWS = 3_000_000
"""About 27 MB of doubles in an in-memory table, which DuckDB counts and,
with no temporary directory, cannot offload."""
HEADROOM_MB = 16
"""The limit is the call's least and this: sqlearn's own check passes, and
the call fits alone, but not beside the table, which is larger than this."""


@pytest.mark.parametrize("held", [False, True])
def test_the_working_memory_is_counted_by_duckdb(held: bool) -> None:
    """Under a limit just above the call's least, the call answers alone; with
    a table holding part of the limit, DuckDB's own accounting stops it (its
    message, not sqlearn's): its block is counted beside the table's. Memory
    not counted would answer both times."""
    limit_mb = int(_need_mb()) + HEADROOM_MB
    con = _connect("256MB")
    con.execute("SET temp_directory = ''")
    if held:
        con.execute(
            f"CREATE TABLE held AS SELECT random() AS x FROM range({HELD_ROWS})"
        )
    con.execute(f"SET memory_limit = '{limit_mb}MB'")
    query = f"SELECT len(sqlearn_eigh({IDENTITY}).values)"

    if not held:
        assert con.execute(query).fetchone() == (ORDER,)
        return
    with pytest.raises(duckdb.OutOfMemoryException) as refused:
        con.execute(query).fetchone()
    text = str(refused.value)
    assert "failed to allocate data" in text
    assert "sqlearn_eigh" not in text


def _literal(rows: int, values: int) -> str:
    row = "[" + ", ".join(["1.5"] * values) + "]"
    return "[" + ", ".join([row] * rows) + "]"


def test_a_square_literal_past_the_limit_is_refused_at_bind() -> None:
    """A list literal's width is known at bind, through the cast to
    DOUBLE[][] its DECIMAL values need: EXPLAIN, which runs no row, is
    refused under a limit below its least."""
    con = _connect("1MB")

    with pytest.raises(duckdb.BinderException) as refused:
        con.execute(f"EXPLAIN SELECT sqlearn_inv({_literal(256, 256)})").fetchall()

    square = "256 \N{MULTIPLICATION SIGN} 256"
    assert f"a {square} matrix cannot fit in memory_limit" in str(refused.value)


def test_a_literal_not_square_is_refused_for_its_shape_not_at_bind() -> None:
    """Shape first: a literal of 256 rows of 1 value is not taken for a
    square matrix of order 256 at bind; the row refuses it as not square."""
    con = _connect("1MB")

    con.execute(f"EXPLAIN SELECT sqlearn_inv({_literal(256, 1)})").fetchall()
    with pytest.raises(duckdb.InvalidInputException) as refused:
        con.execute(f"SELECT sqlearn_inv({_literal(256, 1)})").fetchall()

    assert "row 1 of the matrix has 1 value" in str(refused.value)


def test_a_null_b_is_not_refused_at_bind() -> None:
    """A NULL b gives NULL whatever the matrix: no memory to check at bind."""
    con = _connect("1MB")

    for b in ("NULL::DOUBLE[]", "NULL::DOUBLE[][]"):
        row = con.execute(
            f"SELECT sqlearn_solve({_literal(256, 256)}, {b}) IS NULL"
        ).fetchone()
        assert row == (True,)


def test_a_width_known_at_bind_is_refused_at_bind() -> None:
    """A column of DOUBLE[1024][1024] says its width at bind: under 16 MB the
    call is refused then, with no row read (the table is empty)."""
    con = _connect("16MB")
    con.execute(f"CREATE TABLE m (a DOUBLE[{ORDER}][{ORDER}])")

    with pytest.raises(duckdb.BinderException) as refused:
        con.execute("SELECT sqlearn_inv(a) FROM m").fetchall()

    text = str(refused.value)
    assert "sqlearn_inv: " in text
    assert "memory_limit" in text.split("\nWhy: ")[1].split("\nFix: ")[0]


def test_b_not_its_shape_is_refused_for_its_shape_not_for_memory() -> None:
    """Shape first for b too: a b of the wrong length or with a NULL, whether
    a literal (known at bind) or a table's (known only at its row), is
    refused for what it is, not as a call that cannot fit."""
    con = _connect("1MB")
    a = _literal(256, 256)
    short = "[" + ", ".join(["1.5"] * 255) + "]"
    with_null = "[NULL, " + ", ".join(["1.5"] * 255) + "]"
    con.execute(f"CREATE TABLE bt AS SELECT {with_null}::DOUBLE[] AS b")
    cases = {
        f"SELECT sqlearn_solve({a}, {short})": "b has 255 values",
        f"SELECT sqlearn_solve({a}, [{short}])": (
            "right-hand side 1 of b has 255 values"
        ),
        f"SELECT sqlearn_solve({a}, {with_null})": "b has a NULL at value 1",
        f"SELECT sqlearn_solve({a}, b) FROM bt": "b has a NULL at value 1",
    }
    for query, said in cases.items():
        with pytest.raises(duckdb.InvalidInputException) as refused:
            con.execute(query).fetchall()
        assert said in str(refused.value)
