"""The linear algebra (eigh, cholesky, solve, inv) against numpy's.

Run by ``just bench local linalg deep``, only on Tomas's go-ahead (ADR 0072,
0081). The functions are built where LAPACK is (Accelerate on macOS,
OpenBLAS on Linux); elsewhere the script says so and measures nothing.

Three parts (spec §4.5 of ``docs/specs/native-engine-phase-3a.md``):

- **the functions**: each against numpy's (``numpy.linalg.eigh``,
  ``cholesky``, ``solve``, ``inv``) on the same matrix, of 10 to 4,096
  columns (`SIZES`); sqlearn's time is the whole SQL call over a table of one
  row, the LIST conversion in and out included, the answer left in DuckDB
  (one entry of it fetched), as numpy's is left in numpy;
- **PCA's learn end to end**: ``sqlearn_eigh((sqlearn_gram(...)).xtx)`` in
  one query, against the same in two steps, ``sqlearn_gram`` then numpy's
  ``eigh``, at 50, 200 and 500 columns of 1,000,000 rows (`PCA_WIDTHS`);
- **many matrices at once**: the same per group, ``GROUP BY`` of 5 and of 64
  groups (`GROUP_COUNTS`), against numpy's ``eigh`` in a loop over the
  groups' matrices; and 5 and 64 stored matrices of order `STORED_ORDER`,
  one a row group (`spread_matrices`) so DuckDB's threads share them,
  against numpy in a loop.

numpy is measured twice (`NUMPY_ONE`, `NUMPY_THREADS`): on one thread, the
bar, since each sqlearn call runs on one core inside DuckDB's threads; and at
its defaults, threaded, for what a numpy user sees. One thread is set before
numpy loads its library (`ONE_THREAD`: Accelerate's ``VECLIB_MAXIMUM_THREADS``,
which ``threadpoolctl`` does not see, and OpenBLAS's), then held with
``threadpoolctl.threadpool_limits(1)``; the child reports what
``threadpoolctl`` found. The other children have every one of those
variables removed (`environment`), so a shell that sets one cannot hold
threaded numpy to one thread unseen; each child reports what it ran with.
The bar: sqlearn at least single-threaded numpy's
speed at every size.

Each method runs in a child interpreter of its own (`child`), on data the
script writes once (ADR 0053: generated here, never shipped): the matrices
from numpy's random generator (`matrix`), the tables from DuckDB's ``hash``
(`generator`, gram's data). Before any method is timed its answer is
checked: sqlearn's residuals within the linalg group's test bounds, in its
child before its runs (`check_answer`); for the eigenvalue parts, every
method's answer taken once, untimed, and held to sqlearn's
(`timed_after_check`, `check_values`) before any of them is timed. A
refusal stops the run. Then each runs once as a warm-up and `RUNS` times;
the median is kept, with the child's peak memory.

The variants the spec leaves to measurement (dsyevd against dsyevr, dgesvx
against dgesv with dgecon, Accelerate's threads for one large matrix) are
not here: they exist only in the groups' development copies, never in the
module this script times, and ``bench_linalg`` measures them
(``engine/bench/bench_linalg.cpp``).
"""

import json
import os
import resource
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import numpy as np

from validation.sqlearn.gram import validate_gram
from validation.sqlearn.linalg import validate_linalg

PAGE = "docs/benchmarks/linalg.md"
GROUPS = ("linalg",)

SIZES = (10, 50, 200, 500, 1_000, 4_096)
"""The functions' orders (spec §4.5)."""

FUNCTIONS = ("eigh", "cholesky", "solve", "inv")

PCA_WIDTHS = (50, 200, 500)
"""PCA's columns, the sizes Phase 2 measured."""

ROWS = 1_000_000
"""The rows of PCA's tables."""

GROUP_COUNTS = (5, 64)
"""The groups of the many-matrices part."""

GROUP_WIDTH = 200
"""The columns of the grouped tables: each group's Gram matrix of order 200."""

STORED_ORDER = 500
"""The order of the stored matrices, one a row."""

RUNS = 5
"""The timed runs of each method, after one warm-up; the median is kept."""

CHILD_CAP = 3_600.0
"""The most seconds one child may take, its warm-up and runs together: a
guard against a hung call, not part of the bar."""

SQLEARN, NUMPY_ONE, NUMPY_THREADS = "sqlearn", "numpy_one_thread", "numpy"
METHODS = (SQLEARN, NUMPY_ONE, NUMPY_THREADS)

ONE_THREAD = {
    "VECLIB_MAXIMUM_THREADS": "1",
    "OPENBLAS_NUM_THREADS": "1",
    "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
}
"""Each library's thread variable, set before numpy loads it: Accelerate's
(numpy's library on macOS, which ``threadpoolctl`` cannot see), OpenBLAS's
(numpy's on Linux), OpenMP's and MKL's."""

BOUND = 64
"""The residual bounds, in units of p · ε times the norms, of the linalg
group's tests (``engine/tests/linalg``): A V - V Λ and Vᵀ V - I for eigh,
L Lᵀ - A for cholesky, A x - b for solve, A X - I for inv."""

EPS = float(np.finfo(np.float64).eps)

SEED = 20_261_203


# The data.


def matrix(p: int, offset: int = 0) -> np.ndarray:
    """Return a symmetric, strictly diagonally dominant p x p matrix.

    Entries uniform in ±1 from numpy's generator, mirrored so the matrix is
    exactly symmetric, the diagonal raised by p + 1: positive definite and
    well conditioned (rcond near 1), so all four functions take it and none
    refuses it. `offset` picks another matrix of the same order.
    """
    rng = np.random.default_rng([SEED, p, offset])
    upper = np.triu(rng.uniform(-1.0, 1.0, (p, p)))
    a = upper + np.triu(upper, 1).T
    a[np.diag_indices(p)] += p + 1
    return a


def right_hand_side(p: int) -> np.ndarray:
    """Return solve's b: p values uniform in ±1."""
    return np.random.default_rng([SEED + 1, p]).uniform(-1.0, 1.0, p)


def names(width: int) -> list[str]:
    """Return the columns' names, ``x0`` to ``x<width - 1>``."""
    return [f"x{k}" for k in range(width)]


def generator(width: int, rows: int) -> str:
    """Return the SQL of a table: gram's data, with the groups' keys.

    The columns are those of ``validation.benchmarks.gram.generator``
    (multiples of 1/16 below 128 from ``hash``), with ``g5`` and ``g64``, the
    row's number modulo 5 and 64, before them.
    """
    if width > 4_096:
        msg = f"{width:,} columns: at most 4,096"
        raise ValueError(msg)
    columns = ", ".join(
        f"(hash(i * 4096 + {k}) % 2048)::DOUBLE / 16 AS x{k}" for k in range(width)
    )
    keys = ", ".join(f"(i % {g})::INTEGER AS g{g}" for g in GROUP_COUNTS)
    return f"SELECT {keys}, {columns} FROM range({rows}) AS r(i)"


def load_matrices(
    con: duckdb.DuckDBPyConnection, table: str, stack: np.ndarray
) -> None:
    """Write `stack` (matrices x p x p) into `table` as ``(g, a DOUBLE[][])``.

    Through a flat scan of numpy's arrays, one entry a row, the rows and
    then the matrix gathered in order by DuckDB: no Python list of 16 million
    floats at 4,096.
    """
    count, p, _ = stack.shape
    g, i, j = np.meshgrid(
        np.arange(count, dtype=np.int64),
        np.arange(p, dtype=np.int64),
        np.arange(p, dtype=np.int64),
        indexing="ij",
    )
    flat = {"g": g.ravel(), "i": i.ravel(), "j": j.ravel(), "v": stack.ravel()}
    con.register("flat", flat)
    con.execute(
        f"CREATE OR REPLACE TABLE {table} AS SELECT g, list(r ORDER BY i) AS a FROM "
        "(SELECT g, i, list(v ORDER BY j) AS r FROM flat GROUP BY g, i) GROUP BY g"
    )
    con.unregister("flat")


ROW_GROUP = 122_880
"""DuckDB's rows a row group: the unit its threads scan, one task each."""


def spread_matrices(
    con: duckdb.DuckDBPyConnection, table: str, stack: np.ndarray
) -> None:
    """Write `stack` into `table`, one matrix a row group, so DuckDB's threads
    share them.

    A table of 64 rows is one row group, which one thread scans: its 64 calls
    would run one after another. Here each matrix is the one row with a
    matrix among `ROW_GROUP` (its other rows NULL), each inserted on its own
    so it fills one row group exactly; DuckDB hands its threads row groups,
    so the calls run on as many threads as it has, each one LAPACK call on one
    core, as many matrices at once do (spec §4.5).
    """
    load_matrices(con, "stacked", stack)
    con.execute(f"CREATE OR REPLACE TABLE {table} (g INTEGER, a DOUBLE[][])")
    for k in range(stack.shape[0]):
        con.execute(
            f"INSERT INTO {table} SELECT g, a FROM stacked WHERE g = {k} "
            f"UNION ALL SELECT NULL, NULL FROM range({ROW_GROUP - 1})"
        )
    con.execute("DROP TABLE stacked")


# What each method runs: one call, returning what the check reads.


SQL = {
    "eigh": "SELECT (sqlearn_eigh(a)).values[1] FROM m",
    "cholesky": "SELECT sqlearn_cholesky(a)[1][1] FROM m",
    "solve": "SELECT (sqlearn_solve(a, b)).x[1] FROM m",
    "inv": "SELECT (sqlearn_inv(a)).inv[1][1] FROM m",
}
"""sqlearn's timed queries: the whole call, one entry fetched."""

_FULL = {
    "eigh": (
        "SELECT unnest((sqlearn_eigh(a)).values) FROM m",
        "SELECT unnest(flatten((sqlearn_eigh(a)).vectors)) FROM m",
    ),
    "cholesky": ("SELECT unnest(flatten(sqlearn_cholesky(a))) FROM m",),
    "solve": ("SELECT unnest((sqlearn_solve(a, b)).x) FROM m",),
    "inv": ("SELECT unnest(flatten((sqlearn_inv(a)).inv)) FROM m",),
}
"""sqlearn's whole answers, flattened, for the check before the timing."""

NUMPY: dict[str, Callable[[np.ndarray, np.ndarray], object]] = {
    "eigh": lambda a, _: np.linalg.eigh(a),
    "cholesky": lambda a, _: np.linalg.cholesky(a),
    "solve": np.linalg.solve,
    "inv": lambda a, _: np.linalg.inv(a),
}


def _column(con: duckdb.DuckDBPyConnection, sql: str) -> np.ndarray:
    got = con.execute(sql).fetchnumpy()
    return np.asarray(next(iter(got.values())), dtype=np.float64)


def check_answer(
    function: str, a: np.ndarray, b: np.ndarray, parts: Sequence[np.ndarray]
) -> float:
    """Return sqlearn's worst residual over its bound; above 1 is refused.

    Parameters
    ----------
    function : str
        One of `FUNCTIONS`.
    a, b : ndarray
        The matrix (p x p) and solve's right-hand side.
    parts : sequence of ndarray
        The answer flattened as `_FULL` fetches it: eigh's values then its
        vectors (one a row), cholesky's L, solve's x, inv's inverse (rows).

    Returns
    -------
    float
        The largest of the residuals of `BOUND`'s list, each divided by its
        bound.
    """
    p = a.shape[0]
    norm = float(np.abs(a).sum(axis=1).max())
    unit = BOUND * p * EPS
    if function == "eigh":
        values, vectors = parts[0], parts[1].reshape(p, p)
        residual = np.abs(a @ vectors.T - vectors.T * values).max() / (unit * norm)
        orthogonal = np.abs(vectors @ vectors.T - np.eye(p)).max() / unit
        return float(max(residual, orthogonal))
    if function == "cholesky":
        lower = parts[0].reshape(p, p)
        return float(np.abs(lower @ lower.T - a).max() / (unit * norm))
    if function == "solve":
        x = parts[0]
        return float(np.abs(a @ x - b).max() / (unit * norm * np.abs(x).max()))
    inverse = parts[0].reshape(p, p)
    size = float(np.abs(inverse).sum(axis=1).max())
    return float(np.abs(a @ inverse - np.eye(p)).max() / (unit * norm * size))


GRAM_SLACK = max(validate_gram.BOUNDS.values())
"""How much more the eigenvalues of two Gram matrices may differ than those
of one: each ``sqlearn_gram`` call is within this many ULPs of the exact
matrix, its threads merging in any order (validate_gram's bounds)."""


def check_values(
    found: Sequence[float], reference: Sequence[float], grams: bool
) -> float:
    """Return how far two methods' eigenvalues are apart, over the bound.

    The bound is `BOUND` · p · ε · max |λ|, times `GRAM_SLACK` when each
    method computed its own Gram matrix (`grams`). A sanity check, not a
    precision one (``validate_linalg`` is): a wrong answer is off by about
    an eigenvalue's own size.
    """
    found_values = np.asarray(found, dtype=np.float64)
    reference_values = np.asarray(reference, dtype=np.float64)
    if found_values.shape != reference_values.shape:
        return float("inf")
    p = found_values.size
    scale = float(np.abs(reference_values).max()) or 1.0
    bound = BOUND * p * EPS * scale * (GRAM_SLACK if grams else 1.0)
    return float(np.abs(found_values - reference_values).max() / bound)


# The children.


def _gram_sql(width: int) -> str:
    return f"sqlearn_gram({', '.join(names(width))})"


def _function_call(
    method: str, request: dict[str, Any], folder: Path
) -> tuple[Callable[[], object], float | None]:
    """Return one call of `request`'s function, and the checked residual."""
    function, p = request["function"], int(request["size"])
    a = np.load(folder / f"matrix-{p}.npy")
    b = np.load(folder / f"b-{p}.npy")
    if method != SQLEARN:
        return (lambda: NUMPY[function](a, b)), None
    con = duckdb.connect()
    load_matrices(con, "one", a[np.newaxis])
    con.execute("CREATE TABLE m AS SELECT a, ?::DOUBLE[] AS b FROM one", [b.tolist()])
    worst = check_answer(function, a, b, [_column(con, sql) for sql in _FULL[function]])
    query = SQL[function]
    return (lambda: con.execute(query).fetchall()), worst


def _pca_call(
    method: str, request: dict[str, Any], folder: Path
) -> Callable[[], object]:
    """Return one call of PCA's learn, its answer the eigenvalues (per group)."""
    width, groups = int(request["width"]), request.get("groups")
    con = duckdb.connect()
    con.execute("SET enable_progress_bar = false")
    con.execute(f"ATTACH '{folder / f'data-{width}.duckdb'}' AS bench (READ_ONLY)")
    by = "" if groups is None else f"g{groups}"
    key = "" if groups is None else f"{by} AS g, "
    tail = "" if groups is None else f" GROUP BY {by} ORDER BY {by}"
    if method == SQLEARN:
        query = (
            f"SELECT {key}(sqlearn_eigh(({_gram_sql(width)}).xtx)).values "
            f"FROM bench.data{tail}"
        )
        return lambda: [list(row[-1]) for row in con.execute(query).fetchall()]
    query = f"SELECT {key}({_gram_sql(width)}).xtx FROM bench.data{tail}"

    def two_steps() -> list[list[float]]:
        rows = con.execute(query).fetchall()
        return [np.linalg.eigh(np.array(row[-1]))[0].tolist() for row in rows]

    return two_steps


def _stored_call(
    method: str, request: dict[str, Any], folder: Path
) -> Callable[[], object]:
    """Return one call over the stored matrices, its answer their eigenvalues."""
    count = int(request["groups"])
    stack = np.load(folder / f"stack-{count}.npy")
    if method != SQLEARN:
        return lambda: [np.linalg.eigh(a)[0].tolist() for a in stack]
    con = duckdb.connect()
    spread_matrices(con, "spread", stack)
    query = (
        "SELECT g, (sqlearn_eigh(a)).values FROM spread WHERE a IS NOT NULL ORDER BY g"
    )
    return lambda: [list(row[1]) for row in con.execute(query).fetchall()]


def _limits() -> list[dict[str, Any]]:
    """Hold numpy's libraries to one thread; return what threadpoolctl saw."""
    # Imported here, in the one-thread child alone, after its variables.
    import threadpoolctl

    threadpoolctl.threadpool_limits(1)
    return [
        {"api": i.get("internal_api"), "threads": i.get("num_threads")}
        for i in threadpoolctl.threadpool_info()
    ]


def child(argv: Sequence[str]) -> int:
    """Run one request, print its times as one JSON line: the child's side.

    `argv` holds one JSON object: the ``method``, the ``part`` (``function``,
    ``pca``, ``stored``), the ``folder`` of the data, and the part's own keys
    (``function`` and ``size``; ``width`` and ``groups``; ``groups``). The
    reply holds the seconds of the warm-up and of each run, the child's peak
    memory, the checked residual (sqlearn's functions), the answer of the
    eigenvalue parts, and the libraries ``threadpoolctl`` held to one thread.
    """
    request = json.loads(argv[0])
    method, folder = request["method"], Path(request["folder"])
    held = _limits() if method == NUMPY_ONE else None
    worst = None
    if request["part"] == "function":
        call, worst = _function_call(method, request, folder)
    elif request["part"] == "pca":
        call = _pca_call(method, request, folder)
    else:
        call = _stored_call(method, request, folder)
    seconds: list[float] = []
    answer: object = None
    if request.get("check"):
        # The answer alone, untimed: the parent holds the methods to each
        # other before any of them is timed.
        answer = call()
    else:
        for _ in range(1 + RUNS):
            start = time.perf_counter()
            call()
            seconds.append(time.perf_counter() - start)
    unit = 1024 * 1024 if sys.platform == "darwin" else 1024
    reply = {
        "seconds": seconds,
        "peak_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / unit,
        "worst": worst,
        "answer": None if request["part"] == "function" else answer,
        "held": held,
        "variables": {name: os.environ.get(name) for name in ONE_THREAD},
    }
    print(json.dumps(reply), flush=True)  # noqa: T201
    return 0


class DisagreeError(Exception):
    """An answer is past its bound; the message says which."""


class ChildFailedError(Exception):
    """A child stopped without a reply, or past its cap."""


@dataclass(frozen=True)
class Timed:
    """One method's times: the median of the runs after the warm-up."""

    method: str
    median: float
    runs: list[float]
    peak_mb: float
    held: list[dict[str, Any]] | None
    variables: dict[str, str | None]


def environment(method: str) -> dict[str, str]:
    """Return the child's environment, its thread variables set explicitly.

    One thread for `NUMPY_ONE` (`ONE_THREAD`); for the others every one of
    those variables removed, so a shell that sets one cannot make threaded
    numpy, or sqlearn's DuckDB, silently run on one thread.
    """
    env = {k: v for k, v in os.environ.items() if k not in ONE_THREAD}
    if method == NUMPY_ONE:
        env.update(ONE_THREAD)
    return env


def _reply(method: str, request: dict[str, Any], folder: Path) -> dict[str, Any]:
    """Run `request` by `method` in a child; return its reply.

    Raises
    ------
    ChildFailedError
        The child failed, or ran past `CHILD_CAP`.
    DisagreeError
        sqlearn's residual is past its bound.
    """
    settings = {**request, "method": method, "folder": str(folder)}
    argv = [sys.executable, "-m", "validation.benchmarks.linalg", "child"]
    try:
        done = subprocess.run(
            [*argv, json.dumps(settings)],
            env=environment(method),
            capture_output=True,
            text=True,
            timeout=CHILD_CAP,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ChildFailedError(
            f"{json.dumps(settings)}: past {CHILD_CAP:.0f} s"
        ) from error
    if done.returncode != 0 or not done.stdout.strip():
        raise ChildFailedError(f"{json.dumps(settings)}: {done.stderr.strip()[-2000:]}")
    got = json.loads(done.stdout.strip().splitlines()[-1])
    if got["worst"] is not None and got["worst"] > 1:
        raise DisagreeError(
            f"{request}: sqlearn's residual is {got['worst']:.3g} times its bound"
        )
    return got


def ask(method: str, request: dict[str, Any], folder: Path) -> Timed:
    """Run `request` by `method` in a child, timed; return its times.

    Raises
    ------
    ChildFailedError
        The child failed, or ran past `CHILD_CAP`.
    DisagreeError
        sqlearn's residual is past its bound.
    """
    got = _reply(method, request, folder)
    runs = got["seconds"][1:]
    return Timed(
        method,
        statistics.median(runs),
        runs,
        got["peak_mb"],
        got["held"],
        got["variables"],
    )


def answer_of(method: str, request: dict[str, Any], folder: Path) -> Any:
    """Run `request` by `method` once in a child, untimed; return its answer."""
    return _reply(method, {**request, "check": True}, folder)["answer"]


def agree(answers: dict[str, Any], what: str, grams: bool) -> None:
    """Hold each method's eigenvalues to sqlearn's, group by group.

    Raises
    ------
    DisagreeError
        A method's eigenvalues are past `check_values`' bound.
    """
    own = answers[SQLEARN]
    for method, answer in answers.items():
        if method == SQLEARN:
            continue
        if len(answer) != len(own):
            raise DisagreeError(f"{what}: {method} gave {len(answer)} answers")
        for k, (theirs, ours) in enumerate(zip(answer, own, strict=True)):
            off = check_values(theirs, ours, grams)
            if off > 1:
                raise DisagreeError(
                    f"{what}, group {k}: {method} is {off:.3g} times the bound"
                )


# The tables.

HEADER = [
    "| Size | sqlearn (s) | numpy, one thread (s) | numpy, threads (s) "
    "| sqlearn / numpy one | sqlearn / numpy threads | sqlearn's peak (MB) |",
    "|---|---|---|---|---|---|---|",
]


def row(label: str, found: dict[str, Timed]) -> str:
    """Return a table's line: the medians, sqlearn's over numpy's, the memory.

    A ratio at most 1 meets the bar against one-threaded numpy.
    """
    own = found[SQLEARN].median
    one, threads = found[NUMPY_ONE].median, found[NUMPY_THREADS].median
    return (
        f"| {label} | {own:.4g} | {one:.4g} | {threads:.4g} "
        f"| {own / one:.2f} | {own / threads:.2f} | {found[SQLEARN].peak_mb:.0f} |"
    )


def _say(*lines: str) -> None:
    for line in lines:
        print(line)  # noqa: T201
    sys.stdout.flush()


def timed_after_check(
    request: dict[str, Any], folder: Path, what: str, grams: bool
) -> dict[str, Timed]:
    """Hold every method's answer to sqlearn's, then time each.

    Every answer is taken first, untimed (`answer_of`), and held to the
    others (`agree`); only then is any method timed.

    Raises
    ------
    DisagreeError
        An answer is past its bound: nothing of `request` is timed.
    """
    answers = {method: answer_of(method, request, folder) for method in METHODS}
    agree(answers, what, grams)
    return _all(request, folder)


def _all(request: dict[str, Any], folder: Path) -> dict[str, Timed]:
    return {method: ask(method, request, folder) for method in METHODS}


def _functions(folder: Path) -> dict[str, Timed]:
    last: dict[str, Timed] = {}
    for p in SIZES:
        np.save(folder / f"matrix-{p}.npy", matrix(p))
        np.save(folder / f"b-{p}.npy", right_hand_side(p))
    for function in FUNCTIONS:
        _say("", f"{function}, one matrix of each order:", *HEADER)
        for p in SIZES:
            found = _all({"part": "function", "function": function, "size": p}, folder)
            last = found
            _say(row(f"{p:,} x {p:,}", found))
    return last


def _make_database(path: Path, width: int) -> None:
    con = duckdb.connect(str(path))
    con.execute("SET enable_progress_bar = false")
    con.execute(f"CREATE TABLE data AS {generator(width, ROWS)}")
    con.close()


def _pca_and_groups(folder: Path) -> None:
    _say("", f"PCA's learn, {ROWS:,} rows:", *HEADER)
    grouped: dict[int, dict[str, Timed]] = {}
    for width in PCA_WIDTHS:
        path = folder / f"data-{width}.duckdb"
        _make_database(path, width)
        request = {"part": "pca", "width": width}
        found = timed_after_check(request, folder, f"PCA at {width} columns", True)
        _say(row(f"{width} columns", found))
        if width == GROUP_WIDTH:
            for groups in GROUP_COUNTS:
                request = {"part": "pca", "width": width, "groups": groups}
                what = f"{groups} groups"
                grouped[groups] = timed_after_check(request, folder, what, True)
        path.unlink()
    _say("", f"PCA's learn per group, {GROUP_WIDTH} columns of {ROWS:,} rows:", *HEADER)
    for groups, found in grouped.items():
        _say(row(f"{groups} groups", found))
    _say(
        "",
        f"Stored matrices of order {STORED_ORDER}, one a row group (DuckDB's threads):",
        *HEADER,
    )
    for count in GROUP_COUNTS:
        stack = np.stack([matrix(STORED_ORDER, k) for k in range(count)])
        np.save(folder / f"stack-{count}.npy", stack)
        request = {"part": "stored", "groups": count}
        what = f"{count} stored matrices"
        found = timed_after_check(request, folder, what, False)
        _say(row(f"{count} matrices", found))


def main() -> int:
    """Check, then time, each part; print its tables as each line is done.

    Returns
    -------
    int
        0; 1 when the linear algebra is not built here, a child fails, or an
        answer is past its bound.
    """
    if not validate_linalg.built():
        print(  # noqa: T201
            f"Not measured: {validate_linalg.NOT_BUILT}.\n"
            "Fix: run it where LAPACK is built (macOS or Linux)."
        )
        return 1
    try:
        with tempfile.TemporaryDirectory(prefix="sqlearn-linalg-") as own:
            folder = Path(own)
            last = _functions(folder)
            _pca_and_groups(folder)
    except DisagreeError as error:
        print(f"The methods disagree: {error}.\nFix: find why before any time is kept.")  # noqa: T201
        return 1
    except ChildFailedError as error:
        print(  # noqa: T201
            f"A child failed: {error}.\n"
            "Fix: run that request by hand (the child's JSON above) and mend what "
            "it says."
        )
        return 1
    held = last[NUMPY_ONE].held if last else None
    _say(
        "",
        f"threadpoolctl held numpy's {held or 'no library it knows'} to one thread.",
        "Each child's thread variables (unset: None):",
        *(f"- {m}: {last[m].variables}" for m in METHODS if m in last),
    )
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["child"]:
        sys.exit(child(sys.argv[2:]))
    sys.exit(main())
