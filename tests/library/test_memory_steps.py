"""Running out of memory while steps learn or a file or frame is handed over
(ADR 0078, spec §4.4.1 of docs/specs/archived/native-engine-g3-steps.md): an
`SqlearnError` naming the steps learning in the failed run, why, the fixes
for the connection, and DuckDB's own first line; the median blamed, and
``approx=True`` offered, only when a step learning in that run sorts.

Each case runs under a small ``memory_limit``, on one thread unless it says
otherwise, with spilling off (no ``temp_directory``, which also keeps DuckDB
from making one where a test may not write), on rows
DuckDB generates (sqlearn ships no data), so it fails within a second on any
place.
"""

import re
from pathlib import Path

import _duckdb
import duckdb
import pytest

import sqlearn as sq
from sqlearn import _native
from sqlearn.errors import SqlearnError

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)

ROWS = 3_000_000
"""Rows every value distinct: an exact median's sort and a mode's counts each
hold far more than the 64 MB limit, a mean's sum nothing."""

SAYS = r" DuckDB says: Out of Memory Error: [^\n]*"
"""DuckDB's first line, whose words are DuckDB's own."""

OWN_MEMORY = (
    "give DuckDB more memory with sq.set_config(memory=...), whose half is the "
    "memory_limit of sqlearn's own connection"
)
PASSED_MEMORY = (
    "give DuckDB more memory with SET memory_limit = '...' on the connection "
    "passed to sq.set_config(connection=...)"
)
PASSED_THREADS = "run it on fewer threads with SET threads = 1 on that connection"
APPROX = "pass approx=True to the median, which is close but not exact"


@pytest.fixture(autouse=True)
def _fresh_session():
    """Each test starts and leaves the session at its defaults."""
    engine._reset_session()
    yield
    engine._reset_session()


def tight(con: duckdb.DuckDBPyConnection, threads: int = 1) -> None:
    """Make `con` spill nothing, on `threads` threads, and write the view
    `big`, every value of `x` and `y` distinct, generated as it is read."""
    con.execute(f"SET threads = {threads}")
    con.execute("SET temp_directory = ''")
    con.execute(
        "CREATE VIEW big AS SELECT i::DOUBLE AS x, i::DOUBLE AS y "
        f"FROM range({ROWS}) r(i)"
    )


def own() -> duckdb.DuckDBPyConnection:
    """sqlearn's own connection at a 64 MB memory_limit (half the budget)."""
    sq.set_config(memory="128MB")
    con = engine._connection()
    assert isinstance(con, duckdb.DuckDBPyConnection)
    tight(con)
    return con


def message(error: pytest.ExceptionInfo[SqlearnError]) -> str:
    """Return the error's text, checked to be a plain `SqlearnError`."""
    assert type(error.value) is SqlearnError
    return str(error.value)


def test_a_median_out_of_memory_is_blamed():
    """An exact median's sort past the limit names the step, blames the
    median with its page, and offers approx=True; one thread leaves fewer
    threads out. Break: the sort not read from the run's passes, or the
    message not made: the median line is missing."""
    own()
    with pytest.raises(SqlearnError) as error:
        sq.impute.median("x").learn("big")
    assert re.fullmatch(
        re.escape(
            "DuckDB ran out of memory while learning step 'median' (step 1). "
            "Why: an exact median or quantile sorts its column, and DuckDB's "
            "memory_limit is too small for it (docs/benchmarks/median-reach.md). "
            f"Fix: {OWN_MEMORY}, or {APPROX}."
        )
        + SAYS,
        message(error),
    )


def test_a_mode_out_of_memory_does_not_blame_a_median():
    """A mode's counts past the limit name the step and blame the limit, never
    a median. Break: every out of memory blamed on a sort."""
    own()
    with pytest.raises(SqlearnError) as error:
        sq.impute.mode("x").learn("big")
    assert re.fullmatch(
        re.escape(
            "DuckDB ran out of memory while learning step 'mode' (step 1). "
            "Why: DuckDB's memory_limit is too small for what the step learns. "
            f"Fix: {OWN_MEMORY}."
        )
        + SAYS,
        message(error),
    )


def test_a_quantile_sort_out_of_memory_offers_approx_only_for_a_median():
    """An exact sort that is not a median's (a scaler's iqr spread) blames the
    sort but offers no approx=True: only the median takes it. Break: approx
    offered for any sort: the iqr scaler's Fix names the median."""
    own()
    with pytest.raises(SqlearnError) as error:
        sq.scale.standard("x", center=None, spread="iqr").learn("big")
    assert re.fullmatch(
        re.escape(
            "DuckDB ran out of memory while learning step 'standard' (step 1). "
            "Why: an exact median or quantile sorts its column, and DuckDB's "
            "memory_limit is too small for it (docs/benchmarks/median-reach.md). "
            f"Fix: {OWN_MEMORY}."
        )
        + SAYS,
        message(error),
    )


def test_two_steps_out_of_memory_are_both_named():
    """Two steps learning in the failed run are both named, as DuckDB's error
    cannot say which; the median is blamed, as one of them sorts. Break:
    only the first learner named."""
    own()
    with pytest.raises(SqlearnError) as error:
        engine.chain_learn(
            [sq.impute.mode("x"), sq.impute.median("y")],
            "big",
        )
    text = message(error)
    assert text.startswith(
        "DuckDB ran out of memory while learning one of the steps 'mode' "
        "(step 1), 'median' (step 2). Why: an exact median or quantile sorts"
    )
    assert APPROX in text


def test_writing_a_file_out_of_memory_is_explained(tmp_path: Path):
    """A file written past the limit says the steps were applying, and the
    fixes. Break: DuckDB's error passed through as the file's."""
    sq.set_config(memory="64MB")
    con = engine._connection()
    tight(con)
    con.execute(
        "CREATE VIEW wide AS SELECT repeat(chr(65 + (i % 26)::INT), 1000) AS s "
        "FROM range(300000) r(i)"
    )
    imputer = sq.impute.mode()
    con.execute("SET memory_limit = '1GB'")
    imputer.learn("wide")
    con.execute("SET memory_limit = '32MB'")
    with pytest.raises(SqlearnError) as error:
        imputer.apply("wide", out=sq.out.parquet(tmp_path / "wide.parquet"))
    assert re.fullmatch(
        re.escape(
            "DuckDB ran out of memory while applying the steps. Why: DuckDB's "
            "memory_limit is too small for the data and its steps. "
            f"Fix: {OWN_MEMORY}."
        )
        + SAYS,
        message(error),
    )


def test_a_frame_out_of_memory_is_explained():
    """An array handed over past the limit, its input sorting, says the steps
    were applying. Break: DuckDB's OutOfMemoryException passed through."""
    con = own()
    con.execute("CREATE VIEW sorted AS SELECT x, y FROM big ORDER BY hash(x)")
    scaler = sq.scale.standard()
    con.execute("SET memory_limit = '1GB'")
    scaler.learn("big")
    con.execute("SET memory_limit = '64MB'")
    with pytest.raises(SqlearnError) as error:
        scaler.apply("sorted", out="numpy")
    assert message(error).startswith(
        "DuckDB ran out of memory while applying the steps. Why: DuckDB's "
        "memory_limit is too small for the data and its steps. Fix: "
    )


def test_a_passed_connection_gets_set_statements():
    """A connection the user passed is given SET statements, never
    sq.set_config(memory=...), which limits only sqlearn's own; at two
    threads, fewer threads is offered. Break: the fixes written for
    sqlearn's own connection."""
    con = duckdb.connect()
    con.execute("SET memory_limit = '64MB'")
    tight(con, threads=2)
    sq.set_config(connection=con)
    with pytest.raises(SqlearnError) as error:
        sq.impute.median("x").learn("big")
    assert re.fullmatch(
        re.escape(
            "DuckDB ran out of memory while learning step 'median' (step 1). "
            "Why: an exact median or quantile sorts its column, and DuckDB's "
            "memory_limit is too small for it (docs/benchmarks/median-reach.md). "
            f"Fix: {PASSED_MEMORY}, {PASSED_THREADS}, or {APPROX}."
        )
        + SAYS,
        message(error),
    )


def test_a_parquet_files_wide_row_groups_are_named(tmp_path: Path):
    """An input reading a Parquet file whose widest row group, times the
    threads, is over half the limit adds the row groups' why and fix, every
    column it holds weighed, the median's `x` and a padding of text alike. Break:
    the files not read from the input, or the hint always given."""
    con = own()
    path = tmp_path / "one group.parquet"
    con.execute("SET memory_limit = '1GB'")
    con.execute(
        "COPY (SELECT x, printf('%020d', x::BIGINT) AS pad FROM big) "
        f"TO '{path}' (FORMAT parquet, ROW_GROUP_SIZE {ROWS})"
    )
    con.execute("SET memory_limit = '64MB'")
    with pytest.raises(SqlearnError) as error:
        sq.impute.median().learn(str(path))
    text = message(error)
    assert re.search(
        r"\(docs/benchmarks/median-reach\.md\)\. DuckDB reads a Parquet file one "
        r"row group at a time on each thread, holding every column it reads, and "
        r"the file's largest row group is [\d,]+ MB uncompressed "
        r"\(3,000,000 rows\): one thread reads one within a memory_limit of "
        r"6\d MB\. Fix: ",
        text,
    ), text
    assert (
        f"Fix: {OWN_MEMORY}, write the file with smaller row groups, such as COPY "
        "(FROM 'data.parquet') TO 'smaller.parquet' (FORMAT parquet, "
        "ROW_GROUP_SIZE 20000), or " + APPROX + ". DuckDB says: "
    ) in text
