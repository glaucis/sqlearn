"""The linear algebra's working memory is DuckDB's: the copy of the matrix, the
answer and LAPACK's workspace come from DuckDB's buffer allocator, counted
against memory_limit, and a call that cannot fit is refused with Why: and Fix:
before any work (docs/specs/native-engine-phase-3a.md §4.3).

The assertions are DuckDB's own accounting, exact and the same from run to
run, as tests/engine/test_gram_memory.py's are: a 4,096-order eigh needs about
540 MB of working memory, refused under a limit of 64 MB, answered under 2 GB,
and DuckDB holds no more memory after either query than before it.
"""

import duckdb
import pytest

ORDER = 4096
IDENTITY = (
    f"list_transform(range({ORDER}), lambda i:"
    f" list_transform(range({ORDER}), lambda j: (i = j)::DOUBLE))"
)
"""The identity of the largest order the functions take, built in SQL."""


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
    """Under 64 MB, a 4,096-order eigh is refused with Why: naming
    memory_limit: its working memory is counted, and checked before it is
    taken. DuckDB holds no more memory after the refusal than before."""
    con = _connect("64MB")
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
    """Under 2 GB the same call answers, and DuckDB holds no more memory
    after it than before: the working memory is given back."""
    con = _connect("2GB")
    before = _in_use(con)

    row = con.execute(
        f"SELECT len(e.values), list_min(e.values), list_max(e.values)"
        f" FROM (SELECT sqlearn_eigh({IDENTITY}) AS e)"
    ).fetchone()

    assert row == (ORDER, 1.0, 1.0)
    assert _in_use(con) <= before


def test_a_width_known_at_bind_is_refused_at_bind() -> None:
    """A column of DOUBLE[4096][4096] says its width at bind: under 64 MB the
    call is refused then, with no row read (the table is empty)."""
    con = _connect("64MB")
    con.execute(f"CREATE TABLE m (a DOUBLE[{ORDER}][{ORDER}])")

    with pytest.raises(duckdb.BinderException) as refused:
        con.execute("SELECT sqlearn_inv(a) FROM m").fetchall()

    text = str(refused.value)
    assert "sqlearn_inv: " in text
    assert "memory_limit" in text.split("\nWhy: ")[1].split("\nFix: ")[0]
