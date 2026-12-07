"""The linear algebra's benchmark: its data, its checks, its children's replies.

The tests use matrices of order 10 at most and tables of a thousand rows, and
fake the children's processes; they never make the benchmark's data nor time
its workload (ADR 0072).
"""

import json
import subprocess
from pathlib import Path
from typing import cast

import duckdb
import numpy as np
import pytest

from validation import _bench
from validation.benchmarks import linalg
from validation.sqlearn.linalg import validate_linalg

REPO = Path(__file__).resolve().parents[2]

needs_linalg = pytest.mark.skipif(
    not validate_linalg.built(), reason="the linear algebra is not built here"
)


def test_the_script_names_its_page_and_the_linalg_group():
    """The queue reads them from the file without running it."""
    assert linalg.PAGE == "docs/benchmarks/linalg.md"
    assert linalg.GROUPS == ("linalg",)
    script = REPO / "validation" / "benchmarks" / "linalg.py"
    assert _bench._constants(script) == (linalg.PAGE, linalg.GROUPS)
    assert (REPO / linalg.PAGE).is_file()


def test_the_linalg_group_is_in_bazels_manifest():
    """On every platform: a typo in GROUPS is refused, not left out."""
    groups = _bench.read_manifest(REPO / _bench.MANIFEST_FILE)
    assert set(linalg.GROUPS) <= set(groups)


@needs_linalg
def test_where_the_linear_algebra_is_built_the_queue_lists_both_benchmarks():
    """The script and the variants' program, from Bazel's manifest."""
    groups = _bench.read_manifest(REPO / _bench.MANIFEST_FILE)
    names = [b.name for b in _bench._benchmarks(REPO, groups)]
    assert "linalg" in names
    assert "bench_linalg" in names
    assert "linalg" not in _bench.not_built(REPO, groups)


def test_the_sizes_are_the_specs():
    """Spec §4.5: 10 to 4,096 columns; PCA at Phase 2's widths; 5 and 64 groups."""
    assert linalg.SIZES == (10, 50, 200, 500, 1_000, 4_096)
    assert linalg.PCA_WIDTHS == (50, 200, 500)
    assert linalg.GROUP_COUNTS == (5, 64)
    assert linalg.GROUP_WIDTH in linalg.PCA_WIDTHS


@pytest.mark.parametrize("p", [1, 2, 10])
def test_the_matrix_is_exactly_symmetric_and_positive_definite(p):
    """Every function takes it: mirrored bit for bit, its least eigenvalue
    above 1."""
    a = linalg.matrix(p)
    assert np.array_equal(a, a.T)
    assert np.linalg.eigvalsh(a).min() > 1
    assert np.array_equal(a, linalg.matrix(p))
    assert not np.array_equal(a, linalg.matrix(p, 1))


def test_the_tables_carry_the_groups_keys_and_gram_columns():
    """g5 and g64, then x0 to x<width - 1>, the rows asked for."""
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t AS {linalg.generator(3, 1_000)}")
    columns = [row[0] for row in con.execute("DESCRIBE t").fetchall()]
    assert columns == ["g5", "g64", "x0", "x1", "x2"]
    row = con.execute("SELECT count(*), count(DISTINCT g5), count(DISTINCT g64) FROM t")
    assert row.fetchone() == (1_000, 5, 64)
    with pytest.raises(ValueError, match="at most 4,096"):
        linalg.generator(4_097, 1)


def test_matrices_load_as_rows_in_order():
    """Each stored matrix reads back as itself: row i is a[i]."""
    stack = np.stack([linalg.matrix(3, k) for k in range(2)])
    con = duckdb.connect()
    linalg.load_matrices(con, "ms", stack)
    rows = con.execute("SELECT g, a FROM ms ORDER BY g").fetchall()
    assert [g for g, _ in rows] == [0, 1]
    for g, a in rows:
        assert np.array_equal(np.array(a), stack[g])


def _numpy_parts(function, a, b):
    if function == "eigh":
        values, columns = np.linalg.eigh(a)
        return [values, columns.T.ravel()]
    if function == "cholesky":
        return [np.linalg.cholesky(a).ravel()]
    if function == "solve":
        return [np.linalg.solve(a, b)]
    return [np.linalg.inv(a).ravel()]


@pytest.mark.parametrize("function", linalg.FUNCTIONS)
def test_numpys_answers_pass_the_check(function):
    """The residual bounds take a right answer, as the C++ tests do."""
    a, b = linalg.matrix(10), linalg.right_hand_side(10)
    assert linalg.check_answer(function, a, b, _numpy_parts(function, a, b)) <= 1


@pytest.mark.parametrize("function", linalg.FUNCTIONS)
def test_an_answer_off_by_a_millionth_is_refused(function):
    """1e-6 off in one entry is billions of times the bound."""
    a, b = linalg.matrix(10), linalg.right_hand_side(10)
    parts = _numpy_parts(function, a, b)
    parts[-1] = parts[-1].copy()
    parts[-1][3] += 1e-6 * np.abs(parts[-1]).max()
    assert linalg.check_answer(function, a, b, parts) > 1


@needs_linalg
@pytest.mark.parametrize("function", linalg.FUNCTIONS)
def test_sqlearns_answer_is_checked_and_its_call_answers(tmp_path, function):
    """The child's call on a matrix of order 10: within the bound, and the
    timed query returns its one entry."""
    np.save(tmp_path / "matrix-10.npy", linalg.matrix(10))
    np.save(tmp_path / "b-10.npy", linalg.right_hand_side(10))
    request = {"function": function, "size": 10}
    call, worst = linalg._function_call(linalg.SQLEARN, request, tmp_path)
    assert worst is not None and worst <= 1
    [(entry,)] = cast(list[tuple[float]], call())
    assert np.isfinite(entry)
    numpy_call, none = linalg._function_call(linalg.NUMPY_ONE, request, tmp_path)
    assert none is None
    numpy_call()


def test_eigenvalues_are_held_to_each_other():
    """Equal is 0; off by an eigenvalue's size or of another length refused."""
    values = [1.0, 2.0, 3.0]
    assert linalg.check_values(values, values, grams=False) == 0
    assert linalg.check_values([1.0, 2.0, 4.0], values, grams=True) > 1
    assert linalg.check_values([1.0, 2.0], values, grams=False) == float("inf")


def _timed(method, median=1.0):
    return linalg.Timed(method, median, [median], 10.0, None, {})


def test_methods_that_disagree_stop_the_run():
    """One group's eigenvalues off is named; the same answers pass."""
    same = [[1.0, 2.0], [3.0, 4.0]]
    answers = dict.fromkeys(linalg.METHODS, same)
    linalg.agree(answers, "two groups", grams=True)
    answers[linalg.NUMPY_ONE] = [[1.0, 2.0], [3.0, 5.0]]
    with pytest.raises(linalg.DisagreeError, match="group 1"):
        linalg.agree(answers, "two groups", grams=True)


def _fake_children(monkeypatch, answers):
    """Fake each child: a check reply gives `answers[method]`; a timed one is
    recorded in the list returned."""
    timed = []

    def reply(method, request, folder):
        if request.get("check"):
            return {"answer": answers[method], "worst": None}
        timed.append(method)
        return {
            "seconds": [1.0] * (1 + linalg.RUNS),
            "peak_mb": 1.0,
            "worst": None,
            "answer": None,
            "held": None,
            "variables": {},
        }

    monkeypatch.setattr(linalg, "_reply", reply)
    return timed


def test_answers_are_held_to_each_other_before_any_method_is_timed(
    monkeypatch, tmp_path
):
    """A disagreement stops the request with nothing timed; agreement times all."""
    off = {m: [[1.0, 2.0]] for m in linalg.METHODS}
    off[linalg.NUMPY_THREADS] = [[1.0, 3.0]]
    timed = _fake_children(monkeypatch, off)
    with pytest.raises(linalg.DisagreeError):
        linalg.timed_after_check({"part": "stored"}, tmp_path, "stored", False)
    assert timed == []
    timed = _fake_children(monkeypatch, {m: [[1.0, 2.0]] for m in linalg.METHODS})
    found = linalg.timed_after_check({"part": "stored"}, tmp_path, "stored", False)
    assert timed == list(linalg.METHODS)
    assert set(found) == set(linalg.METHODS)


@needs_linalg
@pytest.mark.parametrize("groups", [None, 5])
def test_pca_in_one_query_and_in_two_steps_agree(tmp_path, groups):
    """The one query and numpy's two steps give the same eigenvalues."""
    con = duckdb.connect(str(tmp_path / "data-3.duckdb"))
    con.execute(f"CREATE TABLE data AS {linalg.generator(3, 1_000)}")
    con.close()
    request = {"width": 3, "groups": groups}
    answers = {
        m: linalg._pca_call(m, request, tmp_path)()
        for m in (linalg.SQLEARN, linalg.NUMPY_THREADS)
    }
    assert len(cast(list[object], answers[linalg.SQLEARN])) == (
        1 if groups is None else groups
    )
    linalg.agree(answers, "PCA", grams=True)


@needs_linalg
def test_stored_matrices_agree_with_numpys_loop(tmp_path):
    """Five stored matrices: sqlearn's rows and numpy's loop, the same values."""
    np.save(tmp_path / "stack-5.npy", np.stack([linalg.matrix(4, k) for k in range(5)]))
    answers = {
        m: linalg._stored_call(m, {"groups": 5}, tmp_path)()
        for m in (linalg.SQLEARN, linalg.NUMPY_THREADS)
    }
    assert len(cast(list[object], answers[linalg.SQLEARN])) == 5
    linalg.agree(answers, "stored", grams=False)


def test_each_stored_matrix_has_a_row_group_of_its_own():
    """So DuckDB's threads share them: matrix k alone in row group k."""
    stack = np.stack([linalg.matrix(3, k) for k in range(3)])
    con = duckdb.connect()
    linalg.spread_matrices(con, "spread", stack)
    groups = con.execute(
        "SELECT row_group_id, sum(count) FROM pragma_storage_info('spread') "
        "WHERE column_name = 'g' AND segment_type <> 'VALIDITY' GROUP BY ALL ORDER BY 1"
    ).fetchall()
    assert groups == [(k, linalg.ROW_GROUP) for k in range(3)]
    placed = con.execute(
        f"SELECT g, rowid // {linalg.ROW_GROUP}, a FROM spread "
        "WHERE a IS NOT NULL ORDER BY g"
    ).fetchall()
    assert [(g, k) for g, k, _ in placed] == [(0, 0), (1, 1), (2, 2)]
    for g, _, a in placed:
        assert np.array_equal(np.array(a), stack[g])


def test_numpy_on_one_thread_gets_the_variable_of_every_library(monkeypatch):
    """Accelerate's VECLIB_MAXIMUM_THREADS among them; the other children have
    every one of them removed, whatever the shell set."""
    for name in linalg.ONE_THREAD:
        monkeypatch.setenv(name, "1")
    monkeypatch.setenv("SQ_SOMETHING_ELSE", "kept")
    env = linalg.environment(linalg.NUMPY_ONE)
    for name, value in linalg.ONE_THREAD.items():
        assert env[name] == value
    assert "VECLIB_MAXIMUM_THREADS" in linalg.ONE_THREAD
    for method in (linalg.SQLEARN, linalg.NUMPY_THREADS):
        env = linalg.environment(method)
        assert not set(linalg.ONE_THREAD) & set(env)
        assert env["SQ_SOMETHING_ELSE"] == "kept"


def _reply(monkeypatch, stdout, returncode=0):
    def run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, returncode, stdout, "boom")

    monkeypatch.setattr(linalg.subprocess, "run", run)


def test_a_reply_gives_the_median_after_the_warm_up(monkeypatch, tmp_path):
    """The first time is the warm-up, left out; the median of the rest kept."""
    reply = {
        "seconds": [9.0, 1.0, 3.0, 2.0, 5.0, 4.0],
        "peak_mb": 12.0,
        "worst": 0.5,
        "answer": None,
        "held": [],
        "variables": {"OMP_NUM_THREADS": None},
    }
    _reply(monkeypatch, json.dumps(reply) + "\n")
    got = linalg.ask(linalg.SQLEARN, {"part": "function"}, tmp_path)
    assert got.median == 3.0
    assert got.runs == [1.0, 3.0, 2.0, 5.0, 4.0]
    assert got.peak_mb == 12.0
    assert got.variables == {"OMP_NUM_THREADS": None}


def test_sqlearn_past_its_residual_bound_stops_the_run(monkeypatch, tmp_path):
    """A worst residual above 1 is refused before any time is kept."""
    reply = {"seconds": [1.0] * 6, "peak_mb": 1.0, "worst": 2.5, "answer": None}
    _reply(monkeypatch, json.dumps({**reply, "held": None, "variables": {}}))
    with pytest.raises(linalg.DisagreeError, match=r"2\.5 times its bound"):
        linalg.ask(linalg.SQLEARN, {"part": "function"}, tmp_path)


def test_a_child_that_fails_or_hangs_is_named(monkeypatch, tmp_path):
    """No reply, or past the cap, stops the run with what was asked."""
    _reply(monkeypatch, "", returncode=1)
    with pytest.raises(linalg.ChildFailedError, match="boom"):
        linalg.ask(linalg.SQLEARN, {"part": "function"}, tmp_path)

    def hang(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(linalg.subprocess, "run", hang)
    with pytest.raises(linalg.ChildFailedError, match="past"):
        linalg.ask(linalg.SQLEARN, {"part": "function"}, tmp_path)


def test_a_line_shows_sqlearn_over_each_numpy():
    """At most 1 against one-threaded numpy meets the bar."""
    found = {
        linalg.SQLEARN: _timed(linalg.SQLEARN, 0.5),
        linalg.NUMPY_ONE: _timed(linalg.NUMPY_ONE, 1.0),
        linalg.NUMPY_THREADS: _timed(linalg.NUMPY_THREADS, 0.25),
    }
    assert (
        linalg.row("10 x 10", found)
        == "| 10 x 10 | 0.5 | 1 | 0.25 | 0.50 | 2.00 | 10 |"
    )


def test_where_the_linear_algebra_is_not_built_nothing_is_measured(monkeypatch, capsys):
    """It says why and the fix, makes no data, and records no run."""
    monkeypatch.setattr(validate_linalg, "built", lambda: False)

    def refuse(*_):
        raise AssertionError("made data")

    monkeypatch.setattr(linalg, "_functions", refuse)
    assert linalg.main() == 1
    out = capsys.readouterr().out
    assert "Not measured:" in out
    assert "Fix:" in out


@needs_linalg
def test_a_check_request_answers_once_and_takes_no_time(tmp_path, capsys):
    """The child's untimed side: the answer and its thread variables, no seconds."""
    np.save(tmp_path / "stack-5.npy", np.stack([linalg.matrix(4, k) for k in range(5)]))
    request = {
        "method": linalg.SQLEARN,
        "part": "stored",
        "groups": 5,
        "folder": str(tmp_path),
        "check": True,
    }
    assert linalg.child([json.dumps(request)]) == 0
    reply = json.loads(capsys.readouterr().out)
    assert reply["seconds"] == []
    assert len(reply["answer"]) == 5
    assert set(reply["variables"]) == set(linalg.ONE_THREAD)


def test_a_singular_matrix_refused_without_why_and_fix_fails(monkeypatch):
    """A refusal of the singular matrix passes only in sqlearn's form, as
    refusal_cases asks of the asymmetric one."""

    def bare(*_args: object) -> object:
        raise duckdb.InvalidInputException("sqlearn_x: refused")

    for name in ("cholesky", "solve", "inv"):
        monkeypatch.setattr(validate_linalg, name, bare)
    m = validate_linalg.Matrix("singular", "a test's", np.eye(2), singular=True)
    ref = cast(validate_linalg.Reference, None)
    out = validate_linalg._singular_cases(cast(duckdb.DuckDBPyConnection, None), m, ref)
    assert [c["step"] for c in out] == list(validate_linalg.STEPS[1:])
    assert {c["result"] for c in out} == {"fail"}
