"""sqlearn_gram holds only its states: data several times DuckDB's
memory_limit streams through it, and what it allocates does not grow with the
rows (spec Phase 2, "larger than memory").

The assertion is DuckDB's own accounting, which is exact and does not vary
from run to run: everything sqlearn_gram allocates comes from DuckDB's counted
allocators (Phase 2, Task 2), so a design whose memory grew with the rows would stop
the larger query with DuckDB's out-of-memory error, and one that kept memory
after the query shows in duckdb_memory(). A process's peak
(``ru_maxrss``) was tried first and rejected: a Parquet scan alone moves it by
10 to 17 MB between identical runs, more than a leak of several blocks.
"""

from pathlib import Path

import duckdb
import pytest

COLUMNS = 64
LIMIT_MB = 48
"""The least limit at which sqlearn_gram passes at 2 threads is 40 MB (the
scan alone 32 MB, measured with 5 runs each at 16, 24, 32, 40, 48 and 64):
the limit is that and 8 MB of headroom, which a leak must exceed."""
BYTES_PER_ROW = COLUMNS * 8
SMALL_ROWS = 65_536
"""32 MB of doubles: under the limit."""
LARGE_ROWS = 8 * SMALL_ROWS
"""256 MB of doubles, over five times the limit."""


def _write(path: Path, rows: int) -> None:
    # sin() of distinct arguments does not compress, so the file is about as
    # large as the doubles are. Small row groups bound the scan's buffers.
    columns = ", ".join(f"sin(i * {k + 1}.7) AS x{k}" for k in range(COLUMNS))
    con = duckdb.connect()
    con.execute(
        f"COPY (SELECT {columns} FROM range({rows}) t(i)) TO '{path}'"
        " (FORMAT parquet, ROW_GROUP_SIZE 8192)"
    )
    con.close()


def _in_use(con: duckdb.DuckDBPyConnection) -> int:
    # Not the object cache: it keeps the file's metadata, by design.
    row = con.execute(
        "SELECT coalesce(sum(memory_usage_bytes), 0) FROM duckdb_memory()"
        " WHERE tag <> 'OBJECT_CACHE'"
    ).fetchone()
    assert row is not None
    return int(row[0])


def _gram(path: Path) -> tuple[int, int, int]:
    """Run sqlearn_gram over the file under the limit with 2 threads (the scan
    keeps a row group's buffers per thread, and at the limit eight stop a plain
    sum() with an out-of-memory error: not sqlearn_gram's doing); return the
    rows it counted, and DuckDB's memory in use before and after."""
    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{LIMIT_MB}MB'")
    con.execute("SET threads = 2")
    columns = ", ".join(f"x{i}" for i in range(COLUMNS))
    before = _in_use(con)
    row = con.execute(
        f"SELECT sqlearn_gram({columns}).n FROM read_parquet(?)", [str(path)]
    ).fetchone()
    assert row is not None
    after = _in_use(con)
    con.close()
    return int(row[0]), before, after


@pytest.mark.parametrize("rows", [SMALL_ROWS, LARGE_ROWS])
def test_gram_streams_data_larger_than_the_memory_limit(
    tmp_path: Path, rows: int
) -> None:
    """At 1 and 8 times the rows, under the same limit, the query returns
    the right count, and DuckDB holds no more memory after it than before.
    Memory kept per slice (a 2 MB block each, 64 columns) is caught twice:
    by the count after the query, which is exact, so one leaked block in 256
    slices (one 2 MB block in the larger run, 4 bytes a row) fails it, and by
    the limit, which stops the larger run once the leaks pass the 8 MB of
    headroom (one block in 32 slices was shown to)"""
    registered = (
        duckdb.connect()
        .execute(
            "SELECT count(*) FROM duckdb_functions()"
            " WHERE function_name = 'sqlearn_gram'"
        )
        .fetchone()
    )
    if not registered or registered[0] == 0:
        pytest.skip("sqlearn_gram is not built here")
    path = tmp_path / "rows.parquet"
    _write(path, rows)
    if rows == LARGE_ROWS:
        assert path.stat().st_size > 4 * LIMIT_MB * 1024 * 1024, (
            "not larger than memory"
        )

    counted, before, after = _gram(path)

    assert counted == rows
    assert after <= before, (before, after)
