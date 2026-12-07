"""The sqlearn_gram benchmark: its SQL, its agreement check and its cap.

The tests use a few thousand rows of three columns and fake children; they
never make the benchmark's data nor time its workload (ADR 0072).
"""

import io
import json
import sys
import time
from pathlib import Path

import duckdb
import numpy as np
import pytest

from validation import _bench
from validation.benchmarks import gram
from validation.sqlearn.gram import validate_gram

REPO = Path(__file__).resolve().parents[2]

posix_only = pytest.mark.skipif(
    sys.platform == "win32",
    reason="the children wait with select on a pipe and os.wait4, POSIX's (#89)",
)

needs_gram = pytest.mark.skipif(
    not validate_gram.built(), reason="sqlearn_gram is not built here"
)


def _table(rows: int = 4_096, width: int = 3) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t AS {gram.generator(width, rows)}")
    return con


def _exact(con: duckdb.DuckDBPyConnection, width: int = 3) -> validate_gram.Exact:
    columns = con.execute("SELECT * FROM t").fetchnumpy()
    return gram.exact(np.column_stack([columns[c] for c in gram.names(width)]))


def _nearest(exact: validate_gram.Exact, width: int = 3) -> validate_gram.Answer:
    return validate_gram.Answer(
        n=exact.n,
        mean=[float(exact.mean(i)) for i in range(width)],
        xtx=[[float(exact.xtx(i, j)) for j in range(width)] for i in range(width)],
    )


def test_the_script_names_its_page_and_the_gram_group():
    """The queue reads them from the file without running it."""
    assert gram.PAGE == "docs/benchmarks/gram.md"
    assert gram.GROUPS == ("gram",)
    script = REPO / "validation" / "benchmarks" / "gram.py"
    assert _bench._constants(script) == (gram.PAGE, gram.GROUPS)
    assert (REPO / gram.PAGE).is_file()


@pytest.mark.parametrize("width", [1, 3, 50, 500])
def test_the_sql_has_a_covar_pop_for_every_pair_in_one_select(width):
    """p(p + 1)/2 covar_pop terms, p avg and one count: 125,250 at 500."""
    query = gram.sql(width, "t")
    assert query.count("covar_pop(") == width * (width + 1) // 2
    assert query.count("avg(") == width
    assert query.count("count(*)") == 1
    assert query.count("SELECT") == 1


def test_the_sql_answer_is_duckdbs_count_avg_and_covar_pop_times_n():
    """The matrix assembled from the row is symmetric, covar_pop times n."""
    con = _table(rows=10)
    got = gram.sql_method(con, 3, "t")
    row = con.execute("SELECT covar_pop(x0, x2) * count(*), avg(x1) FROM t").fetchone()
    assert row is not None
    assert got.n == 10
    assert got.xtx[0][2] == got.xtx[2][0] == row[0]
    assert got.mean[1] == row[1]


def test_the_data_are_the_same_rows_whatever_the_count():
    """The first rows of a larger call are a smaller one's: the sample's."""
    con = duckdb.connect()
    small = con.execute(gram.generator(2, 100)).fetchall()
    large = con.execute(gram.generator(2, 1_000)).fetchall()
    assert large[:100] == small
    values = np.array(large).ravel()
    assert np.all(values * 16 == np.round(values * 16))
    assert values.min() >= 0
    assert values.max() < 128


def test_the_exact_moments_are_the_runners_on_data_it_can_take():
    """Over values in one binade, which the runner's limbs take, the same."""
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE t AS SELECT 64 + (hash(i, k) % 1024)::DOUBLE / 16 AS v,"
        " i, k FROM range(1000) r(i), range(3) c(k)"
    )
    rows = con.execute("PIVOT t ON k USING first(v) GROUP BY i ORDER BY i")
    columns = np.array([r[1:] for r in rows.fetchall()], dtype=float)
    ours, theirs = gram.exact(columns), validate_gram.exact(columns)
    for i in range(3):
        assert ours.mean(i) == theirs.mean(i)
        for j in range(3):
            assert ours.xtx(i, j) == theirs.xtx(i, j)


def test_answers_at_the_exact_values_agree():
    """The doubles nearest the exact values are within every bound."""
    con = _table()
    exact = _exact(con)
    nearest = _nearest(exact)
    answers = {gram.GRAM: nearest, gram.SQL: nearest, gram.NUMPY: nearest}
    assert gram.agreement(answers, exact, 3) == gram.Agreement([], [])


def test_one_column_has_no_off_diagonal_and_still_agrees():
    """At one column there is no off-diagonal entry to measure: not an error."""
    con = _table(width=1)
    exact = _exact(con, width=1)
    nearest = _nearest(exact, width=1)
    answers = {gram.GRAM: nearest, gram.SQL: nearest, gram.NUMPY: nearest}
    assert gram.agreement(answers, exact, 1) == gram.Agreement([], [])


@pytest.mark.parametrize("method", gram.METHODS)
@pytest.mark.parametrize("entry", [(0, 1), (1, 1)])
def test_an_answer_1e_6_off_is_refused_and_named(method, entry):
    """An entry of XᵀX 1e-6 of its size away is refused, whoever gives it."""
    con = _table()
    exact = _exact(con)
    off = _nearest(exact)
    i, j = entry
    off.xtx[i][j] *= 1 + 1e-6
    kind = "diagonal" if i == j else "off-diagonal"
    judged = gram.agreement({method: off}, exact, 3)
    assert len(judged.refused) == 1
    assert judged.refused[0].startswith(f"{method}: {kind} xtx[{i}][{j}]")


def test_a_mean_1e_6_off_is_refused():
    """The means are measured too, in their own ULPs."""
    con = _table()
    exact = _exact(con)
    off = _nearest(exact)
    off.mean[2] *= 1 + 1e-6
    judged = gram.agreement({gram.SQL: off}, exact, 3)
    assert len(judged.refused) == 1
    assert judged.refused[0].startswith("duckdb_sql: mean mean[2]")


def test_a_count_one_off_is_refused_whoever_gives_it():
    """The count is exact for every method."""
    con = _table()
    exact = _exact(con)
    off = _nearest(exact)
    off = gram.validate_gram.Answer(n=off.n + 1, mean=off.mean, xtx=off.xtx)
    for method in gram.METHODS:
        assert (
            gram.agreement({method: off}, exact, 3)
            .refused[0]
            .startswith(f"{method}: n n")
        )


def _ulps_off(exact, ulps: float) -> gram.validate_gram.Answer:
    """The nearest answer with xtx[0][0] moved by `ulps` of its plain scale."""
    answer = _nearest(exact)
    plain = float(exact.xtx(0, 0))
    answer.xtx[0][0] = plain + ulps * float(np.spacing(plain))
    return answer


def test_sqlearn_gram_is_refused_past_its_bound_where_a_reference_is_not():
    """Thirty ULPs off: past sqlearn's 16, inside a reference's anomaly line of 64."""
    con = _table()
    exact = _exact(con)
    answer = _ulps_off(exact, 30)
    assert gram.agreement({gram.GRAM: answer}, exact, 3).refused
    assert gram.agreement({gram.SQL: answer}, exact, 3) == gram.Agreement([], [])


def test_a_reference_past_the_anomaly_line_is_reported_not_refused():
    """Two hundred ULPs off: DuckDB's covar_pop is a hundred or more off by
    design (Welford's)."""
    con = _table()
    exact = _exact(con)
    judged = gram.agreement({gram.SQL: _ulps_off(exact, 200)}, exact, 3)
    assert judged.refused == []
    assert len(judged.anomalies) == 1
    assert judged.anomalies[0].startswith("duckdb_sql: diagonal xtx[0][0]")


def test_a_reference_past_a_plain_sums_worst_case_is_refused():
    """More ULPs off than the rows, plus two: no order of summing reaches it."""
    con = _table(rows=1_000)
    exact = _exact(con)
    line = gram.plain_sum_line(exact.n)
    assert (
        gram.agreement({gram.SQL: _ulps_off(exact, line - 5)}, exact, 3).refused == []
    )
    assert gram.agreement({gram.SQL: _ulps_off(exact, line + 5)}, exact, 3).refused


def test_a_stand_in_holds_answers_to_another_answer():
    """Two answers 1e-6 apart disagree through it; one agrees with itself."""
    con = _table()
    own = _nearest(_exact(con))
    other = _nearest(_exact(con))
    other.xtx[1][1] *= 1 + 1e-6
    held = gram.stand_in(own)
    assert gram.agreement({gram.SQL: own}, held, 3, held_to=8) == gram.Agreement([], [])
    assert len(gram.agreement({gram.SQL: other}, held, 3, held_to=8).refused) == 1


@needs_gram
def test_the_three_methods_agree_on_a_small_table():
    """The real methods, numpy's over several batches, within their bounds."""
    con = _table(rows=8_192)
    exact = _exact(con)
    answers = {
        gram.GRAM: gram.sqlearn_method(con, 3, "t"),
        gram.SQL: gram.sql_method(con, 3, "t"),
        gram.NUMPY: gram.numpy_method(con, 3, "t", batch_bytes=8 * 3 * 1_000),
    }
    assert gram.agreement(answers, exact, 3).refused == []
    assert con.execute(
        "SELECT count(*) FROM duckdb_tables() WHERE table_name = 'centred'"
    ).fetchone() == (0,)


@posix_only
def test_a_child_answers_each_method_over_an_attached_database(tmp_path):
    """The benchmark's own child, on a small file: the protocol end to end."""
    path = tmp_path / "small.duckdb"
    con = duckdb.connect(str(path))
    con.execute(f"CREATE TABLE sample AS {gram.generator(3, 2_000)}")
    con.execute(f"CREATE TABLE data AS {gram.generator(3, 3_000)}")
    con.close()
    worker = gram.Child(gram._child_argv({"database": str(path)}), REPO)
    methods = gram.METHODS if validate_gram.built() else (gram.SQL, gram.NUMPY)
    try:
        for method in methods:
            for source, rows in (("sample", 2_000), ("data", 3_000)):
                request = {"method": method, "source": source, "width": 3}
                reply = worker.ask(request | {"answer": True}, cap=60)
                assert reply is not None
                assert reply.answer is not None
                assert reply.answer.n == rows
                assert reply.seconds >= 0
    finally:
        peak = worker.close()
    assert peak > 0


FAKE = """
import json, sys, time
for k, line in enumerate(sys.stdin):
    if k >= int(sys.argv[1]):
        time.sleep(60)
    print(json.dumps({"seconds": 0.01, "answer": None}), flush=True)
"""


def _fake(fast_runs: int) -> list[str]:
    return [sys.executable, "-I", "-c", FAKE, str(fast_runs)]


@posix_only
def test_a_run_past_the_cap_is_not_finished_and_its_child_is_killed():
    """A fake method slow from its third run: killed at the cap, not waited for."""
    start = time.perf_counter()
    timed = gram.time_method(_fake(2), {"method": "fake"}, cap=0.5, runs=4)
    assert time.perf_counter() - start < 10
    assert timed.median is None
    assert timed.runs == [0.01]


@posix_only
def test_runs_within_the_cap_give_their_median():
    """The warm-up is left out; the median of the runs is kept."""
    timed = gram.time_method(_fake(10), {"method": "fake"}, cap=5, runs=3)
    assert timed.median == 0.01
    assert timed.runs == [0.01, 0.01, 0.01]


@posix_only
def test_a_slow_warm_up_is_not_finished_either():
    """The warm-up is a run under the cap like the others."""
    timed = gram.time_method(_fake(0), {"method": "fake"}, cap=0.5, runs=3)
    assert timed.median is None
    assert timed.runs == []


def test_only_duckdbs_sql_is_capped_at_ten_times_sqlearn_gram():
    """sqlearn_gram has no cap; numpy's is a guard of its own."""
    assert gram._cap_of(gram.SQL, 7.5) == 75.0
    assert gram._cap_of(gram.GRAM, None) is None
    assert gram._cap_of(gram.NUMPY, 1.5) == gram.NUMPY_CAP


@posix_only
def test_a_child_that_dies_is_named():
    """A child gone before it answers stops the run with what it was asked."""
    worker = gram.Child([sys.executable, "-I", "-c", "pass"])
    with pytest.raises(gram.ChildDiedError, match="fake"):
        worker.ask({"method": "fake"}, cap=10)
    worker.close()


def test_where_sqlearn_gram_is_not_built_nothing_is_measured(monkeypatch, capsys):
    """It says why and the fix, makes no data, and records no run."""
    monkeypatch.setattr(validate_gram, "built", lambda: False)

    def refuse(*_):
        raise AssertionError("made data")

    monkeypatch.setattr(gram, "_width", refuse)
    assert gram.main() == 1
    out = capsys.readouterr().out
    assert "Not measured: sqlearn_gram is not built here" in out
    assert "Fix:" in out


def test_the_table_records_a_capped_run_as_beaten():
    """A run past the cap shows as not finished, its ratio as beaten."""
    results = {
        50: {
            gram.GRAM: gram.Timed(gram.GRAM, 0.5, [0.5], 1.0),
            gram.SQL: gram.Timed(gram.SQL, None, [], 1.0, gram.NOT_FINISHED),
            gram.NUMPY: gram.Timed(gram.NUMPY, 1.0, [1.0], 1.0),
        }
    }
    lines = gram.table(results)
    assert lines[2] == "| 50 | 0.500 | not finished | 1.000 | beaten | 2.0 |"


def test_numpy_past_its_guard_is_not_finished_not_beaten():
    """numpy is not part of the bar: past its guard it is only not finished."""
    results = {
        500: {
            gram.GRAM: gram.Timed(gram.GRAM, 2.0, [2.0], 1.0),
            gram.SQL: gram.Timed(gram.SQL, 4.0, [4.0], 1.0),
            gram.NUMPY: gram.Timed(gram.NUMPY, None, [], 1.0, gram.NOT_FINISHED),
        }
    }
    lines = gram.table(results)
    assert lines[2] == "| 500 | 2.000 | 4.000 | not finished | 2.0 | not finished |"


def test_a_refusal_names_the_line_it_passed_held_to_included():
    """Held to a stand-in, the line printed is the one applied."""
    con = _table(rows=1_000)
    exact = _exact(con)
    judged = gram.agreement({gram.SQL: _ulps_off(exact, 2_000)}, exact, 3, held_to=8)
    assert judged.refused[0].endswith("(a plain sum's worst 1,009)")


def test_the_larger_file_is_four_times_the_memory_limit():
    """4 GiB of doubles at least, in whole row groups."""
    size = gram.LARGER_ROWS * gram.LARGER_WIDTH * 8
    assert size >= 4 * gram.LARGER_LIMIT_BYTES
    assert gram.LARGER_ROWS % gram.LARGER_ROW_GROUP == 0


def test_the_gram_group_is_in_bazels_manifest():
    """On every platform: a typo in GROUPS is refused, not left out."""
    assert set(gram.GROUPS) <= set(_bench.read_manifest(REPO / _bench.MANIFEST_FILE))


@needs_gram
def test_where_sqlearn_gram_is_built_the_queue_lists_the_benchmark():
    """Its group is in Bazel's manifest, so the queue has it, not hidden."""
    groups = _bench.read_manifest(REPO / _bench.MANIFEST_FILE)
    assert set(gram.GROUPS) <= set(groups)
    names = [b.name for b in _bench._benchmarks(REPO, groups)]
    assert "gram" in names
    assert "gram" not in _bench.not_built(REPO, groups)


OUT_OF_MEMORY = """
import json, sys
for k, line in enumerate(sys.stdin):
    if k >= int(sys.argv[1]):
        reply = {"seconds": 0.5, "answer": None, "out_of_memory": "Out of Memory"}
    else:
        reply = {"seconds": 0.01, "answer": None}
    print(json.dumps(reply), flush=True)
"""


def _out_of_memory(fast_runs: int) -> list[str]:
    return [sys.executable, "-I", "-c", OUT_OF_MEMORY, str(fast_runs)]


@posix_only
@pytest.mark.parametrize("method", [gram.SQL, gram.NUMPY])
def test_a_reference_out_of_memory_is_recorded_so(method):
    """DuckDB's own error ends the method's runs; the result says why."""
    timed = gram.time_method(_out_of_memory(2), {"method": method}, cap=10, runs=4)
    assert timed.status == gram.OUT_OF_MEMORY
    assert timed.median is None
    assert timed.runs == [0.01]


@posix_only
def test_sqlearn_gram_out_of_memory_stops_the_run():
    """sqlearn_gram has no excuse: its out-of-memory error is a failure."""
    with pytest.raises(gram.OwnOutOfMemoryError, match="Out of Memory"):
        gram.time_method(_out_of_memory(0), {"method": gram.GRAM}, cap=None, runs=2)


def test_the_child_replies_out_of_memory_instead_of_dying(monkeypatch, capsys):
    """A method raising DuckDB's OutOfMemoryException gets a reply, with the
    seconds until it gave up, and the child goes on to the next request."""

    def short(*_):
        raise duckdb.OutOfMemoryException("Out of Memory Error: failed to allocate")

    monkeypatch.setitem(gram._METHODS, gram.SQL, short)
    request = {"method": gram.SQL, "source": "parquet", "width": 1, "answer": True}
    lines = "\n".join([json.dumps(request)] * 2) + "\n"
    monkeypatch.setattr(sys, "stdin", io.StringIO(lines))
    assert gram.child([json.dumps({"parquet": "never-read.parquet"})]) == 0
    replies = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(replies) == 2
    assert all(r["out_of_memory"].startswith("Out of Memory Error") for r in replies)
    assert all(r["answer"] is None and r["seconds"] >= 0 for r in replies)


def test_the_tables_show_out_of_memory_and_count_duckdbs_as_beaten():
    """DuckDB's SQL out of memory is beaten, as past the cap; numpy's is not."""
    results = {
        200: {
            gram.GRAM: gram.Timed(gram.GRAM, 2.0, [2.0], 1.0),
            gram.SQL: gram.Timed(gram.SQL, None, [], 1.0, gram.OUT_OF_MEMORY),
            gram.NUMPY: gram.Timed(gram.NUMPY, None, [], 1.0, gram.OUT_OF_MEMORY),
        }
    }
    assert gram.table(results)[2] == (
        "| 200 | 2.000 | out of memory | out of memory | beaten | out of memory |"
    )


def test_each_width_is_printed_as_soon_as_it_is_done(monkeypatch, capsys):
    """A later failure loses no timing: the rows taken are already out."""
    monkeypatch.setattr(validate_gram, "built", lambda: True)
    monkeypatch.setattr(gram, "WIDTHS", (1, 2))

    def width(_folder, w, anomalies):
        anomalies.append(f"at {w} columns, an anomaly")
        return {
            gram.GRAM: gram.Timed(gram.GRAM, 1.0, [1.0], 1.0),
            gram.SQL: gram.Timed(gram.SQL, 2.0, [2.0], 1.0),
            gram.NUMPY: gram.Timed(gram.NUMPY, 3.0, [3.0], 1.0),
        }

    def larger(*_):
        raise gram.ChildDiedError("{}")

    monkeypatch.setattr(gram, "_width", width)
    monkeypatch.setattr(gram, "_larger", larger)
    assert gram.main() == 1
    out = capsys.readouterr().out
    assert "| 1 | 1.000 | 2.000 | 3.000 | 2.0 | 3.0 |" in out
    assert "| 2 | 1.000 | 2.000 | 3.000 | 2.0 | 3.0 |" in out
    assert "at 1 columns, an anomaly" in out
    assert out.index("| 2 |") < out.index("A child stopped")


def test_duckdbs_cap_has_a_floor_of_a_minute():
    """At a tiny own time the cap is the floor: milliseconds measure the process,
    not the query. At a large one it is ten times sqlearn_gram's."""
    assert gram.CAP_FLOOR == 60.0
    assert gram._cap_of(gram.SQL, 0.001) == 60.0
    assert gram._cap_of(gram.SQL, 6.0) == 60.0
    assert gram._cap_of(gram.SQL, 12.0) == 120.0
