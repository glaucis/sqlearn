"""sqlearn_gram holds only its states: data larger than DuckDB's memory_limit
streams through it, and the peak memory does not grow with the rows (spec
Phase 2, "larger than memory").

Each size runs in a process of its own: ``ru_maxrss`` is a high-water mark for
the whole process, so a second size in the same process could only show what
the first had already reached. The Parquet files are written by the test's
process, so the generating work is not in the peak the program measures. The
program reads the peak before the query and after it; the rise is the query's
alone. Memory kept per batch (a moment or a block per row group, say) grows
the rise with the rows: the larger run, twice the smaller, would rise about
twice as much, and the test compares the two.
"""

import json
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

COLUMNS = 64
LIMIT_MB = 64
BYTES_PER_ROW = COLUMNS * 8
LARGE_ROWS = 4 * LIMIT_MB * 1024 * 1024 // BYTES_PER_ROW
"""About four times the memory limit, as the rows' raw doubles."""
SMALL_ROWS = LARGE_ROWS // 2

PROGRAM = f"""
# Two threads, not DuckDB's default of every core: the Parquet scan holds a
# row group's buffers per thread, and at 64 MB eight threads stop a plain
# sum() of the same file with an out-of-memory error (measured, so not
# sqlearn_gram's doing). Two still give each run two states to merge.
import json, resource, sys
import duckdb

def peak():
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return raw if sys.platform == "darwin" else raw * 1024  # KiB on Linux

path = sys.argv[1]
con = duckdb.connect()
con.execute("SET memory_limit = '{LIMIT_MB}MB'")
con.execute("SET threads = 2")
cols = ", ".join(f"x{{i}}" for i in range({COLUMNS}))
before = peak()
if sys.argv[2] == "gram":
    sql = f"SELECT sqlearn_gram({{cols}}).n FROM read_parquet(?)"
else:  # the control: DuckDB's own scan, summing every column
    total = " + ".join(f"x{{i}}" for i in range({COLUMNS}))
    sql = f"SELECT count(*) + 0 * sum({{total}}) FROM read_parquet(?)"
n, = con.execute(sql, [path]).fetchone()
after = peak()
print(json.dumps({{"n": n, "rise": after - before}}))
"""


def _write(path: Path, rows: int) -> None:
    # sin() of distinct arguments does not compress, so the file is about as
    # large as the doubles are.
    columns = ", ".join(f"sin(i * {k + 1}.7) AS x{k}" for k in range(COLUMNS))
    con = duckdb.connect()
    con.execute(
        f"COPY (SELECT {columns} FROM range({rows}) t(i)) TO '{path}'"
        " (FORMAT parquet, ROW_GROUP_SIZE 8192)"
    )
    con.close()


def _run(path: Path, query: str) -> dict[str, int]:
    done = subprocess.run(
        [sys.executable, "-c", PROGRAM, str(path), query],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    measured: dict[str, int] = json.loads(done.stdout.strip().splitlines()[-1])
    return measured


@pytest.mark.serial
def test_gram_streams_data_larger_than_the_memory_limit(tmp_path: Path) -> None:
    """Serial: beside other tests the peaks are noisy (63 and 72 MB measured
    in the parallel pass). A file of about four times the limit streams
    through; the rise in peak memory stays under the limit and does not grow
    with the rows."""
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
    small, large = tmp_path / "small.parquet", tmp_path / "large.parquet"
    _write(small, SMALL_ROWS)
    _write(large, LARGE_ROWS)
    assert large.stat().st_size > 2 * LIMIT_MB * 1024 * 1024, (
        "the file is not larger than memory"
    )

    first, second = _run(small, "gram"), _run(large, "gram")
    # The control: the scan alone, at the same settings. Its rise is the floor
    # any query over this file pays, so gram's own share is the difference.
    scan_first, scan_second = _run(small, "sum"), _run(large, "sum")
    seen = (first, second, scan_first, scan_second)

    assert (first["n"], second["n"]) == (SMALL_ROWS, LARGE_ROWS), seen
    # Twice the rows must not mean more rise. Measured over 4 runs of each,
    # gram's rise is 41.6 to 44.5 MB at the smaller size and 42.9 to 46.7 MB at
    # the larger (the scan's buffers, 32 to 35 MB by the control, and gram's two
    # blocks and states): the larger is at most about 5 MB above the smaller,
    # and the allowance is 8 MB. Each 2,048-row slice takes a 2 MB block (64
    # columns), 128 more slices in the larger run. Leaking one block in 32
    # (32 bytes per row) was shown to fail here (59.6 against 49.7 + 8 MB);
    # one in 64 passed. So the floor is about 32 bytes kept per row.
    assert second["rise"] < first["rise"] + 8 * 1024 * 1024, seen
    limit = LIMIT_MB * 1024 * 1024
    assert second["rise"] < limit, seen
