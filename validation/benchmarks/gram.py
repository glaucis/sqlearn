"""sqlearn_gram against DuckDB's own SQL for the same answer, and numpy beside.

Run by ``just bench local gram deep``, only on Tomas's go-ahead (ADR 0072,
0081). sqlearn_gram is built where BLAS is (Accelerate on macOS, OpenBLAS on
Linux); elsewhere the script says so and measures
nothing.

Three methods give the count, the means and XᵀX of the centred columns:

- ``sqlearn_gram``: the one aggregate, ``SELECT sqlearn_gram(x0, ...)``;
- ``duckdb_sql``: DuckDB's own SQL, ``count(*)``, ``avg`` of every column and
  ``covar_pop`` of every pair in one ``SELECT`` (``sql``), the matrix
  assembled from it (``covar_pop`` times n);
- ``numpy``: the old method of ADR 0058's step, for context: the means in
  SQL, the centred rows numbered into a temporary table, fetched in batches of
  about 100 MB with ``fetchnumpy``, numpy summing each batch's ``bᵀb``.

Each runs in a child interpreter of its own (``child``), on a database file
the script writes once a width, holding 1,000,000 rows and a sample of the
first 131,072. The child is killed when a run passes its cap (``Child.ask``):
DuckDB's SQL is capped at ten times sqlearn_gram's median time at that width
and at least 60 s (``CAP_FLOOR``), on the sample's check as on the timed runs,
numpy at 600 s, and a run past its cap is recorded as not finished (DuckDB's
counting as beaten).

Before a method is timed, its answer on the sample is measured against the
exact values with the validation runner's own code
(``validation.sqlearn.gram.validate_gram``, judged by `agreement`):
sqlearn_gram is refused past its bounds (``BOUNDS``); DuckDB's SQL and numpy
are references, reported as anomalies past the runner's line
(``_cases.ANOMALY_FACTOR`` times the bounds) and refused only past a plain
sum's worst case (`plain_sum_line`); every count must be exact. A refusal
stops the run before that method is timed. The data are
multiples of 1/16 below 128, so every plain sum of values and of their
products is exact in doubles, in any order: what is left to differ is each
method's centring, which the runner's scale is made for.

Then, at each width, each method runs once as a warm-up and five times; the
median is kept. Last, one run over a Parquet file four times DuckDB's
``memory_limit``, each method once as a warm-up and once timed, with the
child's peak memory (``ru_maxrss``) beside the time, and the answers held to
sqlearn_gram's as the sample's are held to the exact values.
"""

import json
import os
import select
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

import duckdb
import numpy as np

from validation import _cases
from validation.sqlearn.gram import validate_gram

PAGE = "docs/benchmarks/gram.md"
GROUPS = ("gram",)

WIDTHS = (1, 2, 5, 10, 20, 50, 200, 500)
"""The columns measured: the sizes the old engine profile measured (50, 200,
500), and the small ones where DuckDB's few aggregates may be the faster
(Tomas, 2026-12-03)."""

ROWS = 1_000_000
"""The rows timed at each width."""

SAMPLE_ROWS = 131_072
"""The rows of the sample the answers are checked on: the first rows of the
same data, more than one of DuckDB's row groups (122,880), so the threads'
states are merged, and few enough that the exact values fit in memory."""

RUNS = 5
"""The timed runs of each method, after one warm-up; the median is kept."""

CAP_FACTOR = 10
"""DuckDB's SQL may take at most this many times sqlearn_gram's time."""

CAP_FLOOR = 60.0
"""The least cap, in seconds. The cap is there so a statement of 125,250
aggregates cannot run for hours; at 1 column sqlearn_gram takes about a
millisecond, and ten of them measured the child's process (its pipe, select,
the query's setup), not DuckDB's work: every width came out not finished
in the first run (the agent's call after it)."""

NUMPY_CAP = 600.0
"""The most seconds a numpy run may take: a guard, not part of the bar."""

BATCH_BYTES = 100_000_000
"""About how large a numpy batch is, as ADR 0058's step cut them."""

LARGER_WIDTH = 200
LARGER_LIMIT = "1GiB"
LARGER_LIMIT_BYTES = 1 << 30
LARGER_ROW_GROUP = 8_192
LARGER_ROWS = 328 * LARGER_ROW_GROUP
"""The larger-than-memory run: 200 columns of 2,686,976 rows, 4.3 GB of
doubles, written uncompressed, four times the limit of 1 GiB. Row groups of
8,192 rows bound the Parquet scan's buffers (13 MB of doubles a thread), so
DuckDB's default threads fit in the limit with room for the methods' own
memory (Phase 2, Task 6: at the default 122,880 rows a thread's buffers
alone pass a small limit)."""

GRAM, SQL, NUMPY = "sqlearn_gram", "duckdb_sql", "numpy"
METHODS = (GRAM, SQL, NUMPY)

KINDS = validate_gram.KINDS[validate_gram.GRAM]
"""What is measured of an answer: n, the means, the diagonal and the rest."""


def names(width: int) -> list[str]:
    """Return the columns' names, ``x0`` to ``x<width - 1>``."""
    return [f"x{k}" for k in range(width)]


def generator(width: int, rows: int) -> str:
    """Return the SQL that makes the data: multiples of 1/16 below 128.

    Made in SQL from ``hash`` (ADR 0053: sqlearn ships no datasets), so every
    method and every run sees the same rows; the first `rows` of a larger
    call are the rows of a smaller one. One argument, ``i * 4096 + k``, a
    value of its own for every row and column (4,096 columns at most):
    ``hash(i, k)`` combines its arguments so weakly that some columns are
    another's mirror image.
    """
    if width > 4_096:
        msg = f"{width:,} columns: at most 4,096"
        raise ValueError(msg)
    columns = ", ".join(
        f"(hash(i * 4096 + {k}) % 2048)::DOUBLE / 16 AS x{k}" for k in range(width)
    )
    return f"SELECT {columns} FROM range({rows}) AS r(i)"


def sql(width: int, source: str) -> str:
    """Return DuckDB's own SQL for the answer, in one ``SELECT``.

    ``count(*)``, then ``avg`` of each column, then ``covar_pop`` of every pair
    (i, j) with i ≤ j, row by row: width (width + 1) / 2 of them.
    """
    columns = names(width)
    terms = [
        "count(*)",
        *(f"avg({c})" for c in columns),
        *(
            f"covar_pop({columns[i]}, {columns[j]})"
            for i in range(width)
            for j in range(i, width)
        ),
    ]
    return f"SELECT {', '.join(terms)} FROM {source}"


def _assemble(row: Sequence[Any], width: int) -> validate_gram.Answer:
    """Return the answer of `sql`'s row: XᵀX is ``covar_pop`` times n."""
    n = int(row[0])
    means = [float(v) for v in row[1 : 1 + width]]
    xtx = [[0.0] * width for _ in range(width)]
    values = iter(row[1 + width :])
    for i in range(width):
        for j in range(i, width):
            xtx[i][j] = xtx[j][i] = float(next(values)) * n
    return validate_gram.Answer(n=n, mean=means, xtx=xtx)


def sqlearn_method(
    con: duckdb.DuckDBPyConnection, width: int, source: str
) -> validate_gram.Answer:
    """Return sqlearn_gram's answer over `source`."""
    row = con.execute(f"SELECT {GRAM}({', '.join(names(width))}) FROM {source}")
    got = row.fetchone()
    assert got is not None
    value = got[0]
    return validate_gram.Answer(
        n=int(value["n"]),
        mean=list(value["mean"]),
        xtx=[list(r) for r in value["xtx"]],
    )


def sql_method(
    con: duckdb.DuckDBPyConnection, width: int, source: str
) -> validate_gram.Answer:
    """Return DuckDB's own SQL's answer over `source` (`sql`)."""
    row = con.execute(sql(width, source)).fetchone()
    assert row is not None
    return _assemble(row, width)


def numpy_method(
    con: duckdb.DuckDBPyConnection,
    width: int,
    source: str,
    batch_bytes: int = BATCH_BYTES,
) -> validate_gram.Answer:
    """Return the old method's answer over `source` (ADR 0058's step).

    The count and the means in SQL; then the centred rows, numbered with
    ``row_number()``, into a temporary table (DuckDB spills it when it is
    large), fetched by row range in batches of about `batch_bytes`, and each
    batch's ``bᵀb`` added in numpy.
    """
    columns = names(width)
    row = con.execute(
        f"SELECT count(*), {', '.join(f'avg({c})' for c in columns)} FROM {source}"
    ).fetchone()
    assert row is not None
    n, means = int(row[0]), [float(v) for v in row[1:]]
    centred = ", ".join(
        f"({c} - '{m!r}'::DOUBLE) AS c{k}"
        for k, (c, m) in enumerate(zip(columns, means, strict=True))
    )
    con.execute(
        "CREATE OR REPLACE TEMP TABLE centred AS SELECT row_number() OVER () AS r, "
        f"{centred} FROM {source}"
    )
    picks = ", ".join(f"c{k}" for k in range(width))
    size = max(1, batch_bytes // (8 * width))
    gram = np.zeros((width, width))
    try:
        for start in range(0, n, size):
            batch = con.execute(
                f"SELECT {picks} FROM centred WHERE r > {start} "
                f"AND r <= {start + size} ORDER BY r"
            ).fetchnumpy()
            b = np.column_stack([batch[f"c{k}"] for k in range(width)])
            gram += b.T @ b
    finally:
        con.execute("DROP TABLE IF EXISTS centred")
    return validate_gram.Answer(n=n, mean=means, xtx=gram.tolist())


_METHODS: dict[str, Callable[..., validate_gram.Answer]] = {
    GRAM: sqlearn_method,
    SQL: sql_method,
    NUMPY: numpy_method,
}


# The agreement.


STEPS = 16
"""The data are multiples of 1/STEPS below 128 (`generator`)."""


def exact(columns: np.ndarray) -> validate_gram.Exact:
    """Return the exact moments of `columns` (rows by q), the data's kind.

    ``validate_gram.exact`` takes any doubles but holds their 53 bits in
    limbs; these need none. Times 16 each value is an integer u below 2,048,
    so a product is below 2²², and the sums of u and of uᵢuⱼ, below 2⁵³ for
    fewer than 2³¹ rows, are exact in doubles in any order: one matrix
    product. The entry is then ``(n Σ uᵢuⱼ - Σ uᵢ Σ uⱼ) / (256 n)``, as the
    runner's; its (0, 0) and (0, 1) are checked against Python's integers.
    """
    n, q = columns.shape
    u = columns * STEPS
    if not (np.array_equal(u, np.round(u)) and u.min() >= 0 and u.max() < 2_048):
        msg = "the columns are not multiples of 1/16 in [0, 128)"
        raise ValueError(msg)
    if n >= 1 << 31:
        msg = f"{n:,} rows: the sums of products would pass 2^53"
        raise ValueError(msg)
    sums = [int(v) for v in u.sum(axis=0)]
    cross = (u.T @ u).astype(np.int64).tolist()
    first = [int(v) for v in u[:, 0]]
    assert cross[0][0] == sum(v * v for v in first)
    assert sums[0] == sum(first)
    if q > 1:
        second = [int(v) for v in u[:, 1]]
        assert cross[0][1] == sum(a * b for a, b in zip(first, second, strict=True))
    return validate_gram.Exact(
        n=n,
        mean_num=sums,
        mean_den=[STEPS * n] * q,
        xtx_num=[
            [n * cross[i][j] - sums[i] * sums[j] for j in range(q)] for i in range(q)
        ],
        xtx_den=[[STEPS * STEPS * n] * q for _ in range(q)],
    )


@dataclass(frozen=True)
class Agreement:
    """What the check found: answers refused, and the references' anomalies."""

    refused: list[str]
    anomalies: list[str]


def plain_sum_line(rows: int) -> float:
    """Return the most ULPs of its scale a reference may be off: a plain sum's.

    A sum of n terms added one by one is off by at most (n - 1) u times the
    sum of their sizes (u half an ULP; Higham, *Accuracy and Stability of
    Numerical Algorithms*, §4.2), and the sizes of the products of two
    centred columns sum to at most their plain scale: n - 1 ULPs, and 2 more
    for the rounding of each product and of each centred value. A mean of
    positive values is held to it in its own ULPs. Any order of summing is
    within it; a wrong answer (a pair left out, another mean) is off by about
    the entry's own size, billions of ULPs.
    """
    return float(rows + 1)


def agreement(
    answers: dict[str, validate_gram.Answer],
    exact: validate_gram.Exact,
    width: int,
    *,
    held_to: float = 0.0,
) -> Agreement:
    """Return how far each of `answers` is from `exact`, judged.

    Each kind of entry (``KINDS``) is measured as the validation runner
    measures it (``validate_gram.measures``: a mean in its own ULPs, an entry
    of XᵀX in ULPs of its plain scale). sqlearn_gram is refused past the
    runner's bounds (``validate_gram.BOUNDS``), as a case of it fails. Any
    other method is a reference: past the runner's anomaly line
    (``_cases.ANOMALY_FACTOR`` times the bound) it is an anomaly, as the
    runner records one, and the run goes on (DuckDB's ``covar_pop`` and
    numpy's batches are tens of ULPs off by design); past a plain sum's worst
    case (`plain_sum_line`) it is refused. The count is exact for all.

    Parameters
    ----------
    answers : dict of str to Answer
        Each method's answer, by its name.
    exact : Exact
        The values they are held to.
    width : int
        The columns.
    held_to : float, optional
        Added to every line: where `exact` is sqlearn_gram's answer
        (`stand_in`), its own bound in the same ULPs, 1 when it is not.

    Returns
    -------
    Agreement
        One line for each method and kind refused or anomalous, naming the
        worst entry.
    """
    refused: list[str] = []
    anomalies: list[str] = []
    for method, answer in answers.items():
        for kind in KINDS:
            found = validate_gram.measures(kind, answer, exact, width)
            if not found:  # one column has no off-diagonal entry
                continue
            worst = max(found, key=lambda m: m.ulps)
            bound = validate_gram.BOUNDS[kind]
            line = f"{method}: {kind} {worst.entry} is {worst.ulps:.3g} ULPs off"
            if method == GRAM or kind == "n":
                allowed = bound + held_to * (kind != "n")
                if worst.ulps > allowed:
                    refused.append(f"{line} (sqlearn's bound {allowed:g})")
                continue
            worst_case = plain_sum_line(exact.n) + held_to
            anomaly = _cases.ANOMALY_FACTOR * bound + held_to
            if worst.ulps > worst_case:
                refused.append(f"{line} (a plain sum's worst {worst_case:,.0f})")
            elif worst.ulps > anomaly:
                anomalies.append(f"{line} (anomaly line {anomaly:g})")
    return Agreement(refused, anomalies)


def stand_in(answer: validate_gram.Answer) -> validate_gram.Exact:
    """Return `answer` as exact values: what the others are held to without any.

    Through it a method within its line of the exact value is within that
    line and sqlearn_gram's bound of sqlearn_gram's answer: `agreement` with
    `held_to` set to that bound (``validate_gram.BOUNDS``, the largest of the
    kinds).
    """
    width = len(answer.mean)
    means = [Fraction(m) for m in answer.mean]
    xtx = [[Fraction(v) for v in row] for row in answer.xtx]
    return validate_gram.Exact(
        n=answer.n,
        mean_num=[m.numerator for m in means],
        mean_den=[m.denominator for m in means],
        xtx_num=[[xtx[i][j].numerator for j in range(width)] for i in range(width)],
        xtx_den=[[xtx[i][j].denominator for j in range(width)] for i in range(width)],
    )


# The children and the cap.


class ChildDiedError(Exception):
    """A child stopped before it answered; the message names what it was asked."""


@dataclass(frozen=True)
class Reply:
    """A child's reply: the seconds its method took, and its answer if asked.

    `out_of_memory` holds DuckDB's error when the method ran out of memory
    (``duckdb.OutOfMemoryException``), `seconds` then the time until it did.
    """

    seconds: float
    answer: validate_gram.Answer | None
    out_of_memory: str | None = None


OUT_OF_MEMORY = "out of memory"
NOT_FINISHED = "not finished"
DONE = "done"


class OwnOutOfMemoryError(Exception):
    """sqlearn_gram ran out of memory: a failure, never a result."""


def _own_failure(method: str, reply: Reply) -> None:
    """Raise `OwnOutOfMemoryError` when sqlearn_gram's reply is out of memory."""
    if method == GRAM and reply.out_of_memory is not None:
        raise OwnOutOfMemoryError(reply.out_of_memory)


class Child:
    """One child interpreter, asked one request at a time, killed at a cap."""

    def __init__(self, argv: Sequence[str], cwd: Path | None = None) -> None:
        self._process = subprocess.Popen(
            list(argv),
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self._peak_mb: float | None = None

    def ask(self, request: dict[str, Any], cap: float | None) -> Reply | None:
        """Return the child's reply to `request`, or None past `cap` seconds.

        Past the cap the child is killed: a statement DuckDB is still binding
        cannot be interrupted from within, a process can.

        Raises
        ------
        ChildDiedError
            The child stopped before it answered.
        """
        process = self._process
        assert process.stdin is not None and process.stdout is not None
        try:
            process.stdin.write(json.dumps(request) + "\n")
            process.stdin.flush()
        except BrokenPipeError as error:
            raise ChildDiedError(json.dumps(request)) from error
        ready, _, _ = select.select([process.stdout], [], [], cap)
        if not ready:
            self.close(kill=True)
            return None
        line = process.stdout.readline()
        if not line:
            raise ChildDiedError(json.dumps(request))
        got = json.loads(line)
        answer = got.get("answer")
        return Reply(
            seconds=float(got["seconds"]),
            answer=None if answer is None else validate_gram.Answer(**answer),
            out_of_memory=got.get("out_of_memory"),
        )

    def close(self, *, kill: bool = False) -> float:
        """End the child; return its peak memory in MB (``ru_maxrss``)."""
        if self._peak_mb is not None:
            return self._peak_mb
        process = self._process
        if kill:
            process.kill()
        elif process.stdin is not None:
            process.stdin.close()
        _, status, usage = os.wait4(process.pid, 0)
        process.returncode = os.waitstatus_to_exitcode(status)
        for stream in (process.stdin, process.stdout):
            if stream is not None and not stream.closed:
                stream.close()
        unit = 1024 * 1024 if sys.platform == "darwin" else 1024
        self._peak_mb = usage.ru_maxrss / unit
        return self._peak_mb


def _child_argv(settings: dict[str, Any]) -> list[str]:
    return [
        sys.executable,
        "-m",
        "validation.benchmarks.gram",
        "child",
        json.dumps(settings),
    ]


def _literal(value: object) -> str:
    """Return `value` as an SQL literal: a number as it is, text quoted."""
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def child(argv: Sequence[str]) -> int:
    """Answer requests on standard input, one JSON line each: the child's side.

    `argv` holds one JSON object: ``database`` (a file attached read-only as
    ``bench``) or ``parquet`` (a file read with ``read_parquet``), and
    optionally ``threads``, ``memory_limit`` and ``temp_directory``. A request
    names the ``method``, the ``source`` (``sample``, ``data`` or ``parquet``),
    the ``width`` and whether the ``answer`` is sent back.
    """
    settings = json.loads(argv[0])
    con = duckdb.connect()
    con.execute("SET enable_progress_bar = false")
    for name in ("threads", "memory_limit", "temp_directory"):
        if name in settings:
            con.execute(f"SET {name} = {_literal(settings[name])}")
    sources = {}
    if "database" in settings:
        con.execute(f"ATTACH {_literal(settings['database'])} AS bench (READ_ONLY)")
        sources = {"sample": "bench.sample", "data": "bench.data"}
    if "parquet" in settings:
        sources["parquet"] = f"read_parquet({_literal(settings['parquet'])})"
    for line in sys.stdin:
        request = json.loads(line)
        method = _METHODS[request["method"]]
        start = time.perf_counter()
        try:
            answer = method(con, int(request["width"]), sources[request["source"]])
        except duckdb.OutOfMemoryException as error:
            seconds = time.perf_counter() - start
            reply = {"seconds": seconds, "answer": None, "out_of_memory": str(error)}
            print(json.dumps(reply), flush=True)  # noqa: T201
            continue
        seconds = time.perf_counter() - start
        reply: dict[str, Any] = {"seconds": seconds, "answer": None}
        if request.get("answer"):
            reply["answer"] = {"n": answer.n, "mean": answer.mean, "xtx": answer.xtx}
        print(json.dumps(reply), flush=True)  # noqa: T201
    return 0


# The runs.


@dataclass(frozen=True)
class Timed:
    """One method's times: the median, or None when it did not finish.

    `status` says how it ended: `DONE`, `NOT_FINISHED` (a run past its cap)
    or `OUT_OF_MEMORY` (DuckDB's error, a reference only).
    """

    method: str
    median: float | None
    runs: list[float]
    peak_mb: float
    status: str = DONE


def time_method(
    argv: Sequence[str],
    request: dict[str, Any],
    cap: float | None,
    runs: int = RUNS,
    cwd: Path | None = None,
) -> Timed:
    """Run `request` once as a warm-up and `runs` times more in one child.

    A run past `cap` ends it: the method is recorded as not finished (median
    None), and no later run is tried. A run out of memory ends it too,
    recorded so, for a reference; for sqlearn_gram it is a failure.

    Raises
    ------
    OwnOutOfMemoryError
        sqlearn_gram ran out of memory.
    """
    worker = Child(argv, cwd)
    times: list[float] = []
    status = DONE
    try:
        for _ in range(1 + runs):
            reply = worker.ask(request, cap)
            if reply is None:
                status = NOT_FINISHED
                break
            _own_failure(request["method"], reply)
            if reply.out_of_memory is not None:
                status = OUT_OF_MEMORY
                break
            times.append(reply.seconds)
    finally:
        peak = worker.close()
    kept = times[1:]
    return Timed(
        request["method"],
        statistics.median(kept) if status == DONE else None,
        kept,
        peak,
        status,
    )


def _cap_of(method: str, own: float | None) -> float | None:
    if method == SQL:
        return None if own is None else max(CAP_FACTOR * own, CAP_FLOOR)
    if method == NUMPY:
        return NUMPY_CAP
    return None


def _make_database(path: Path, width: int) -> None:
    con = duckdb.connect(str(path))
    con.execute("SET enable_progress_bar = false")
    con.execute(f"CREATE TABLE sample AS {generator(width, SAMPLE_ROWS)}")
    con.execute(f"CREATE TABLE data AS {generator(width, ROWS)}")
    con.close()


def _exact_sample(path: Path, width: int) -> validate_gram.Exact:
    con = duckdb.connect(str(path), read_only=True)
    columns = con.execute("SELECT * FROM sample").fetchnumpy()
    con.close()
    return exact(np.column_stack([columns[c] for c in names(width)]))


class DisagreeError(Exception):
    """A method's answer is past its bound; the message says which and why."""


def _width(folder: Path, width: int, anomalies: list[str]) -> dict[str, Timed]:
    """Check each method on the sample, then time it; sqlearn_gram first.

    The references' anomalies are added to `anomalies`.
    """
    path = folder / f"gram-{width}.duckdb"
    _make_database(path, width)
    exact = _exact_sample(path, width)
    argv = _child_argv({"database": str(path)})
    found: dict[str, Timed] = {}
    for method in METHODS:
        cap = _cap_of(method, found[GRAM].median if GRAM in found else None)
        checker = Child(argv)
        try:
            reply = checker.ask(
                {"method": method, "source": "sample", "width": width, "answer": True},
                cap,
            )
        finally:
            checker.close()
        if reply is None:
            # The sample is a part of the data: past the cap on it, past it on all.
            found[method] = Timed(method, None, [], 0.0, NOT_FINISHED)
            continue
        _own_failure(method, reply)
        if reply.out_of_memory is not None:
            found[method] = Timed(method, None, [], 0.0, OUT_OF_MEMORY)
            continue
        assert reply.answer is not None
        judged = agreement({method: reply.answer}, exact, width)
        if judged.refused:
            raise DisagreeError(f"at {width} columns: " + "; ".join(judged.refused))
        anomalies += [f"at {width} columns, {a}" for a in judged.anomalies]
        found[method] = time_method(
            argv, {"method": method, "source": "data", "width": width}, cap
        )
    path.unlink()
    return found


def _larger(folder: Path, anomalies: list[str]) -> tuple[dict[str, Timed], int]:
    """Time each method once over the Parquet file, with its peak memory.

    Then hold the others' answers to sqlearn_gram's (`stand_in`); the
    references' anomalies are added to `anomalies`.
    """
    parquet = folder / "larger.parquet"
    con = duckdb.connect()
    con.execute("SET enable_progress_bar = false")
    con.execute(
        f"COPY ({generator(LARGER_WIDTH, LARGER_ROWS)}) TO '{parquet}' "
        f"(FORMAT parquet, COMPRESSION 'uncompressed', "
        f"ROW_GROUP_SIZE {LARGER_ROW_GROUP})"
    )
    con.close()
    size = parquet.stat().st_size
    argv = _child_argv(
        {
            "parquet": str(parquet),
            "memory_limit": LARGER_LIMIT,
            "temp_directory": str(folder / "spill"),
        }
    )
    found: dict[str, Timed] = {}
    answers: dict[str, validate_gram.Answer] = {}
    for method in METHODS:
        cap = _cap_of(method, found[GRAM].median if GRAM in found else None)
        worker = Child(argv)
        request = {
            "method": method,
            "source": "parquet",
            "width": LARGER_WIDTH,
            "answer": True,
        }
        times = []
        status = DONE
        try:
            for _ in range(2):
                reply = worker.ask(request, cap)
                if reply is None:
                    status = NOT_FINISHED
                    break
                _own_failure(method, reply)
                if reply.out_of_memory is not None:
                    status = OUT_OF_MEMORY
                    break
                times.append(reply.seconds)
                assert reply.answer is not None
                answers[method] = reply.answer
        finally:
            peak = worker.close()
        median = times[1] if status == DONE else None
        found[method] = Timed(method, median, times[1:], peak, status)
    wrong = [
        f"{method}: counted {a.n:,} rows of {LARGER_ROWS:,}"
        for method, a in answers.items()
        if a.n != LARGER_ROWS
    ]
    if GRAM in answers:
        others = {m: a for m, a in answers.items() if m != GRAM}
        held = max(validate_gram.BOUNDS.values())
        judged = agreement(others, stand_in(answers[GRAM]), LARGER_WIDTH, held_to=held)
        wrong += judged.refused
        anomalies += [f"over the Parquet file, {a}" for a in judged.anomalies]
    if wrong:
        raise DisagreeError("over the Parquet file: " + "; ".join(wrong))
    parquet.unlink()
    return found, size


def _shown(timed: Timed) -> str:
    return timed.status if timed.median is None else f"{timed.median:.3f}"


def _ratio(timed: Timed, own: Timed) -> str:
    """Return `timed`'s time over sqlearn_gram's. DuckDB's SQL past its cap or
    out of memory is beaten (the bar); numpy, outside the bar, says how it
    ended."""
    assert own.median is not None  # sqlearn_gram has no cap
    if timed.median is None:
        return "beaten" if timed.method == SQL else timed.status
    return f"{timed.median / own.median:.1f}"


HEADER = [
    "| Columns | sqlearn_gram (s) | DuckDB's SQL (s) | numpy (s) "
    "| SQL / sqlearn_gram | numpy / sqlearn_gram |",
    "|---|---|---|---|---|---|",
]
"""The width table's head."""


def row(width: int, found: dict[str, Timed]) -> str:
    """Return the width table's line for one width."""
    own = found[GRAM]
    return (
        f"| {width} | {_shown(own)} | {_shown(found[SQL])} "
        f"| {_shown(found[NUMPY])} | {_ratio(found[SQL], own)} "
        f"| {_ratio(found[NUMPY], own)} |"
    )


def table(results: dict[int, dict[str, Timed]]) -> list[str]:
    """Return the page's table of the widths, a line each."""
    return [*HEADER, *(row(width, found) for width, found in results.items())]


def main() -> int:
    """Check, then time, each method at each width and over the Parquet file.

    Returns
    -------
    int
        0; 1 when sqlearn_gram is not built here or runs out of memory, a
        child stops before it answers, or an answer is past its bound. Each
        width's line is printed as soon as the width is done.
    """
    if not validate_gram.built():
        print(  # noqa: T201
            f"Not measured: {validate_gram.NOT_BUILT}.\n"
            "Fix: run it on macOS or Linux, where BLAS is built."
        )
        return 1
    anomalies: list[str] = []
    results: dict[int, dict[str, Timed]] = {}
    try:
        with tempfile.TemporaryDirectory(prefix="sqlearn-gram-") as own:
            folder = Path(own)
            _say(*HEADER)
            for width in WIDTHS:
                known = len(anomalies)
                results[width] = _width(folder, width, anomalies)
                # Out at once: a later failure loses none of the times taken.
                _say(row(width, results[width]))
                _say(*(f"  anomaly: {a}" for a in anomalies[known:]))
            larger, size = _larger(folder, anomalies)
    except OwnOutOfMemoryError as error:
        print(  # noqa: T201
            f"sqlearn_gram ran out of memory: {error}\n"
            "Fix: find why; it holds only its states, which must fit."
        )
        return 1
    except DisagreeError as error:
        print(f"The methods disagree {error}.\nFix: find why before any time is taken.")  # noqa: T201
        return 1
    except ChildDiedError as error:
        print(  # noqa: T201
            f"A child stopped before it answered {error}.\n"
            "Fix: run that method by hand on the same data and mend what it says "
            "(a crash, or a machine out of memory)."
        )
        return 1
    _say("", "Every width again, together:", *table(results))
    print(  # noqa: T201
        f"\nOver Parquet, {LARGER_WIDTH} columns of {LARGER_ROWS:,} rows, "
        f"{size / 1e9:.2f} GB, memory_limit {LARGER_LIMIT}:\n"
        "| Method | Seconds | Peak memory (MB) |\n|---|---|---|"
    )
    for method in METHODS:
        timed = larger[method]
        print(f"| {method} | {_shown(timed)} | {timed.peak_mb:.0f} |")  # noqa: T201
    print("\nAnomalies, as the validation runner records them:")  # noqa: T201
    for line in anomalies or ["none"]:
        print(f"- {line}")  # noqa: T201
    return 0


def _say(*lines: str) -> None:
    """Print `lines` and flush them, so they are out whatever follows."""
    for line in lines:
        print(line)  # noqa: T201
    sys.stdout.flush()


if __name__ == "__main__":
    if sys.argv[1:2] == ["child"]:
        sys.exit(child(sys.argv[2:]))
    sys.exit(main())
