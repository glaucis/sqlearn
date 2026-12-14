"""The 64 distribution functions against scipy's.

Run by ``just bench local distributions deep``, only on Tomas's go-ahead
(ADR 0072, 0081). Spec §4.5 of ``docs/specs/native-engine-phase-3b.md``:
each of the 64 (the normal, t, chi² and F; ``pdf``, ``logpdf``, ``cdf``,
``logcdf``, ``sf``, ``logsf``, ``ppf``, ``isf``; DOUBLE and FLOAT) over a
column of `ROWS` values against scipy's same function (``scipy.stats``) on the
same values, FLOAT against scipy on float32 input, in three timings:

- **scipy**, which runs on one thread;
- **sqlearn on one thread** (``SET threads = 1``), the like-for-like bar:
  at least scipy's speed, a ratio sqlearn / scipy of at most 1;
- **sqlearn on every thread**, DuckDB's default, for what a user sees.

sqlearn's time is the whole query ``SELECT sum(sqlearn_norm_cdf(x, ...)) FROM
t`` over an in-memory table; scipy's is the call over the numpy array of the
same column, its answer left in numpy. The values are generated here
(ADR 0053: never shipped), the same for every function of a family: values
in the family's range (`RANGES`) for the forward kinds, probabilities in
(0, 1) for ``ppf`` and ``isf``, each from DuckDB's ``hash`` and exact in a
float (`generator`).

Each (family, precision, method) runs in a child interpreter of its own
(`child`), timing its eight kinds: one warm-up, then `RUNS` runs, the median
kept, with the child's peak memory. Before a family's precision is timed, the
answers are checked: sqlearn's against scipy's on the first `CHECK_ROWS`
values (`check_family`). That check is a sanity check, not a precision one:
scipy is less accurate than sqlearn's 4-ULP bar in places (its tails, its
``t`` and ``F`` inverses), so a bound in ULPs would refuse right answers; the
bound is `TOLERANCE`, loose enough to take scipy's own errors and tight
enough that a wrong answer, off by about its own size, is refused. The 4-ULP
gate against mpmath is ``just validate local dist``
(``validation/sqlearn/dist/validate_dist.py``). A refusal stops the run.

The float32 kernels against the float64 function rounded to float, which decide
the kernels' fate (spec §4.1), are a C++ program, ``engine/bench/bench_dist.cpp``
(``just bench local bench_dist deep``): the kernels are not reachable from SQL.

``python -m validation.benchmarks.distributions --forecast`` times one pass of
the 64 functions over 1,000 and 11,000 values, runs nothing else, and prints
what the real run would take: the estimate the page states.
"""

import json
import os
import resource
import statistics
import subprocess
import sys
import time
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import duckdb
import numpy as np

PAGE = "docs/benchmarks/distributions.md"
GROUPS = ("dist",)

ROWS = 10_000_000
"""The values of the timed column (spec §4.5)."""

RUNS = 3
"""The timed runs of each function, after one warm-up; the median is kept."""

CHECK_ROWS = 10_000
"""The values the answers are checked on, the first of the column."""

CHILD_CAP = 7_200.0
"""The most seconds one child may take (warm-up and runs of eight kinds): a
guard against a hung call, not part of the bar."""

KINDS = ("pdf", "logpdf", "cdf", "logcdf", "sf", "logsf", "ppf", "isf")
INVERSE = ("ppf", "isf")

FAMILIES = ("norm", "t", "chi2", "f")
PRECISIONS = ("double", "float")

PARAMETERS: dict[str, tuple[float, ...]] = {
    "norm": (0.5, 2.0),
    "t": (7.5,),
    "chi2": (4.5,),
    "f": (5.5, 12.0),
}
"""Each family's parameters (the normal's mean and standard deviation, the
degrees of freedom), the same for every value: a column of x, scalar
parameters, as the selectors call them."""

RANGES: dict[str, tuple[float, float]] = {
    "norm": (-8.0, 12.0),
    "t": (-8.0, 8.0),
    "chi2": (0.0, 30.0),
    "f": (0.0, 30.0),
}
"""The range of each family's values: the bulk and both tails, none beyond
what a float holds. ``engine/bench/bench_dist.cpp`` uses the same."""

TOLERANCE = {"double": (1e-6, 1e-9), "float": (1e-4, 1e-6)}
"""The sanity bound of the check, per precision: relative, then absolute (for
answers near 0). Not the 4-ULP bar (see the module's docstring)."""

ONE, ALL, SCIPY = "sqlearn_one_thread", "sqlearn", "scipy"
METHODS = (SCIPY, ONE, ALL)

PROBABILITY_SALT = 2**40
"""Added to a row's number before its probability's ``hash``, so the
probabilities do not repeat the values' and a smaller table's rows are the
larger one's first."""

LEVEL = 2**23
"""A probability or a unit value is (2 k + 1) / 2^24 for a k below this:
exact in a float, so the FLOAT column holds the DOUBLE column's values."""


# The data.


def generator(family: str, rows: int) -> str:
    """Return the SQL of a family's table: ``x`` and ``p`` as DOUBLE, ``xf``
    and ``pf`` the same values as FLOAT.

    ``p`` is a probability in (0, 1); ``x`` a value in the family's range,
    both from ``hash`` (`LEVEL`'s steps). The rows are the same every run.
    """
    low, high = RANGES[family]
    unit = f"((hash(i + {{salt}}) % {LEVEL})::DOUBLE * 2 + 1) / {2 * LEVEL}"
    x = f"{low} + {high - low} * {unit.format(salt=0)}"
    p = unit.format(salt=PROBABILITY_SALT)
    return (
        "SELECT x::DOUBLE AS x, p::DOUBLE AS p, x::FLOAT AS xf, p::FLOAT AS pf "
        f"FROM (SELECT {x} AS x, {p} AS p FROM range({rows}) AS r(i))"
    )


def call(family: str, kind: str, precision: str) -> str:
    """Return the SQL call of a function over the table's column.

    ``sqlearn_norm_cdf(x, 0.5::DOUBLE, 2.0::DOUBLE)``; the FLOAT column
    (``xf``, ``pf``) for FLOAT, which chooses the FLOAT overload.
    """
    column = column_of(kind, precision)
    parameters = "".join(f", {v!r}::DOUBLE" for v in PARAMETERS[family])
    return f"sqlearn_{family}_{kind}({column}{parameters})"


def column_of(kind: str, precision: str) -> str:
    """Return the table's column a kind reads."""
    return ("p" if kind in INVERSE else "x") + ("f" if precision == "float" else "")


def scipy_function(family: str, kind: str) -> Callable[[np.ndarray], np.ndarray]:
    """Return scipy's function of the family's kind, its parameters set."""
    from scipy import stats

    frozen = {
        "norm": lambda: stats.norm(*PARAMETERS["norm"]),
        "t": lambda: stats.t(*PARAMETERS["t"]),
        "chi2": lambda: stats.chi2(*PARAMETERS["chi2"]),
        "f": lambda: stats.f(*PARAMETERS["f"]),
    }[family]()
    return getattr(frozen, kind)


def built(con: duckdb.DuckDBPyConnection | None = None) -> bool:
    """Tell whether the distribution functions are registered here."""
    own = con or duckdb.connect()
    try:
        own.execute("SELECT sqlearn_norm_cdf(0.0::DOUBLE, 0.0::DOUBLE, 1.0::DOUBLE)")
    except duckdb.Error:
        return False
    return True


NOT_BUILT = "the distribution functions are not registered in this DuckDB"


# The check.


class DisagreeError(Exception):
    """An answer is past its bound; the message says which."""


class ChildFailedError(Exception):
    """A child stopped without a reply, or past its cap."""


def off_by(found: np.ndarray, reference: np.ndarray, precision: str) -> float:
    """Return how far `found` is from `reference`, over `TOLERANCE`'s bound.

    Above 1 is refused. NaN against a number, or an infinity against another
    value, is infinitely far; equal infinities and two NaNs agree.
    """
    relative, absolute = TOLERANCE[precision]
    a = np.asarray(found, dtype=np.float64)
    b = np.asarray(reference, dtype=np.float64)
    if a.shape != b.shape:
        return float("inf")
    nan_a, nan_b = np.isnan(a), np.isnan(b)
    if np.any(nan_a != nan_b):
        return float("inf")
    live = ~nan_a
    a, b = a[live], b[live]
    same = a == b
    if np.any(np.isinf(a) & ~same) or np.any(np.isinf(b) & ~same):
        return float("inf")
    a, b = a[~same], b[~same]
    if a.size == 0:
        return 0.0
    bound = relative * np.maximum(np.abs(a), np.abs(b)) + absolute
    return float(np.max(np.abs(a - b) / bound))


def check_family(
    con: duckdb.DuckDBPyConnection, family: str, precision: str, rows: int
) -> dict[str, float]:
    """Hold sqlearn's answers to scipy's on the first `rows` values.

    Returns each kind's worst distance over its bound (`off_by`); the caller
    refuses one above 1.
    """
    worst: dict[str, float] = {}
    for kind in KINDS:
        column = column_of(kind, precision)
        sql = f"SELECT {column}, {call(family, kind, precision)} FROM t LIMIT {rows}"
        got = con.execute(sql).fetchnumpy()
        values, answers = (np.asarray(v) for v in got.values())
        with warnings.catch_warnings(), np.errstate(all="ignore"):
            warnings.simplefilter("ignore")
            reference = scipy_function(family, kind)(values)
        worst[kind] = off_by(answers, reference, precision)
    return worst


# What the children time.


def _make_table(
    family: str, rows: int, threads: int | None
) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET enable_progress_bar = false")
    con.execute(f"CREATE TABLE t AS {generator(family, rows)}")
    if threads is not None:
        con.execute(f"SET threads = {threads}")
    return con


def time_kinds(
    method: str, family: str, precision: str, rows: int, runs: int
) -> dict[str, list[float]]:
    """Return each kind's seconds: the warm-up's first, then `runs` runs.

    In this process (the child's work; the test runs it directly).
    """
    con = _make_table(family, rows, 1 if method == ONE else None)
    seconds: dict[str, list[float]] = {}
    if method == SCIPY:
        suffix = "f" if precision == "float" else ""
        arrays = {
            name: con.execute(f"SELECT {name}{suffix} FROM t").fetchnumpy()[
                f"{name}{suffix}"
            ]
            for name in ("x", "p")
        }
        for kind in KINDS:
            function = scipy_function(family, kind)
            values = arrays["p" if kind in INVERSE else "x"]
            seconds[kind] = _timed(lambda f=function, v=values: f(v), runs)
        return seconds
    for kind in KINDS:
        sql = f"SELECT sum({call(family, kind, precision)}) FROM t"
        seconds[kind] = _timed(lambda q=sql: con.execute(q).fetchone(), runs)
    return seconds


def _timed(function: Callable[[], object], runs: int) -> list[float]:
    out = []
    with warnings.catch_warnings(), np.errstate(all="ignore"):
        warnings.simplefilter("ignore")
        for _ in range(1 + runs):
            start = time.perf_counter()
            function()
            out.append(time.perf_counter() - start)
    return out


def child(argv: Sequence[str]) -> int:
    """Run one request, print its result as one JSON line: the child's side.

    `argv` holds one JSON object: the ``mode`` (``check`` or ``time``), the
    ``method``, the ``family``, the ``precision``, the ``rows`` and the
    ``runs``. A check replies with each kind's distance over its bound; a
    time with each kind's seconds and the child's peak memory.
    """
    request = json.loads(argv[0])
    family, precision = request["family"], request["precision"]
    rows = int(request["rows"])
    if request["mode"] == "check":
        con = _make_table(family, rows, None)
        reply: dict[str, Any] = {
            "worst": check_family(con, family, precision, min(rows, CHECK_ROWS))
        }
    else:
        seconds = time_kinds(
            request["method"], family, precision, rows, int(request["runs"])
        )
        unit = 1024 * 1024 if sys.platform == "darwin" else 1024
        reply = {
            "seconds": seconds,
            "peak_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / unit,
        }
    print(json.dumps(reply), flush=True)  # noqa: T201
    return 0


@dataclass(frozen=True)
class Timed:
    """One method's times for one family and precision: each kind's median."""

    method: str
    medians: dict[str, float]
    peak_mb: float


def _reply(request: dict[str, Any]) -> dict[str, Any]:
    """Run `request` in a child; return its reply.

    Raises
    ------
    ChildFailedError
        The child failed, or ran past `CHILD_CAP`.
    """
    argv = [sys.executable, "-m", "validation.benchmarks.distributions", "child"]
    env = {k: v for k, v in os.environ.items() if k != "OMP_NUM_THREADS"}
    try:
        done = subprocess.run(
            [*argv, json.dumps(request)],
            env=env,
            capture_output=True,
            text=True,
            timeout=CHILD_CAP,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ChildFailedError(
            f"{json.dumps(request)}: past {CHILD_CAP:.0f} s"
        ) from error
    if done.returncode != 0 or not done.stdout.strip():
        raise ChildFailedError(f"{json.dumps(request)}: {done.stderr.strip()[-2000:]}")
    return json.loads(done.stdout.strip().splitlines()[-1])


def check_before_timing(family: str, precision: str, rows: int) -> None:
    """Hold sqlearn's answers to scipy's in a child; nothing is timed first.

    Raises
    ------
    DisagreeError
        An answer is past `TOLERANCE`.
    ChildFailedError
        The child failed.
    """
    request = {
        "mode": "check",
        "method": ALL,
        "family": family,
        "precision": precision,
        "rows": rows,
        "runs": 0,
    }
    for kind, far in _reply(request)["worst"].items():
        if far > 1:
            raise DisagreeError(
                f"sqlearn_{family}_{kind} ({precision}) is {far:.3g} times the bound "
                "from scipy's answer"
            )


def ask(method: str, family: str, precision: str, rows: int) -> Timed:
    """Time one method on one family and precision, in a child of its own."""
    got = _reply(
        {
            "mode": "time",
            "method": method,
            "family": family,
            "precision": precision,
            "rows": rows,
            "runs": RUNS,
        }
    )
    medians = {k: statistics.median(v[1:]) for k, v in got["seconds"].items()}
    return Timed(method, medians, got["peak_mb"])


# The tables.

HEADER = [
    "| Function | scipy (s) | sqlearn, one thread (s) | sqlearn, threads (s) "
    "| one thread / scipy | threads / scipy | bar |",
    "|---|---|---|---|---|---|---|",
]


def rows_of(family: str, precision: str, found: dict[str, Timed]) -> list[str]:
    """Return a table's lines for one family and precision.

    The bar is met where sqlearn on one thread is at most scipy's time.
    """
    lines = []
    for kind in KINDS:
        scipy_s = found[SCIPY].medians[kind]
        one = found[ONE].medians[kind]
        every = found[ALL].medians[kind]
        name = f"sqlearn_{family}_{kind} ({precision})"
        lines.append(
            f"| {name} | {scipy_s:.4g} | {one:.4g} | {every:.4g} "
            f"| {one / scipy_s:.2f} | {every / scipy_s:.2f} "
            f"| {'met' if one <= scipy_s else 'short'} |"
        )
    return lines


def _say(*lines: str) -> None:
    for line in lines:
        print(line)  # noqa: T201
    sys.stdout.flush()


def main(rows: int = ROWS) -> int:
    """Check, then time, each family and precision; print each table as done.

    Returns
    -------
    int
        0; 1 when the functions are not registered, a child fails, or an
        answer is past its bound.
    """
    if not built():
        _say(f"Not measured: {NOT_BUILT}.", "Fix: run it where the module is built.")
        return 1
    short = 0
    try:
        for family in FAMILIES:
            for precision in PRECISIONS:
                check_before_timing(family, precision, rows)
                found = {m: ask(m, family, precision, rows) for m in METHODS}
                lines = rows_of(family, precision, found)
                short += sum(line.endswith("| short |") for line in lines)
                peak = max(t.peak_mb for t in found.values())
                _say(
                    "", f"{family}, {precision}, {rows:,} values (peak {peak:.0f} MB):"
                )
                _say(*HEADER, *lines)
    except DisagreeError as error:
        _say(
            f"The methods disagree: {error}.", "Fix: find why before any time is kept."
        )
        return 1
    except ChildFailedError as error:
        _say(
            f"A child failed: {error}.",
            "Fix: run that request by hand (the child's JSON above) and mend what "
            "it says.",
        )
        return 1
    _say(
        "",
        f"{64 - short} of 64 functions meet the bar on one thread; {short} are short.",
    )
    return 0


FORECAST_ROWS = (1_000, 11_000)
"""The trial's two sizes: a function's time is a fixed cost (the query's
set-up) plus a cost a value, which the pair separates."""

CHILD_SECONDS = 5.0
"""A child's start-up and its table's making, an allowance."""


def forecast() -> dict[str, float]:
    """Time one pass of the 64 functions at two small sizes; return the real
    run's estimate.

    The trial is a few seconds, never the benchmark. Per method, the
    seconds of one pass of the 64 functions at each size of `FORECAST_ROWS`
    give the fixed cost and the cost a value (their difference over the
    rows'); the estimate is each pass of the real run (a warm-up and `RUNS`
    runs) at `ROWS` values, the children's start-up, and the checks' children.

    Returns
    -------
    dict of str to float
        ``<method>_per_value``: seconds a value over the 64 functions;
        ``<method>_fixed``: seconds of fixed cost over them; ``total``: the
        run's estimated seconds. An estimate: a table of 10 million values
        misses the cache a small one fits, and threads share memory
        bandwidth.
    """
    low, high = FORECAST_ROWS
    out: dict[str, float] = {}
    total = 0.0
    for method in METHODS:
        passes = []
        for rows in FORECAST_ROWS:
            seconds = 0.0
            for family in FAMILIES:
                for precision in PRECISIONS:
                    got = time_kinds(method, family, precision, rows, 1)
                    seconds += sum(v[1] for v in got.values())
            passes.append(seconds)
        per_value = max(passes[1] - passes[0], 0.0) / (high - low)
        fixed = max(passes[0] - per_value * low, 0.0)
        out[f"{method}_per_value"] = per_value
        out[f"{method}_fixed"] = fixed
        total += (per_value * ROWS + fixed) * (1 + RUNS)
    children = len(FAMILIES) * len(PRECISIONS) * (len(METHODS) + 1)
    out["total"] = total + CHILD_SECONDS * children
    return out


if __name__ == "__main__":
    if sys.argv[1:2] == ["child"]:
        sys.exit(child(sys.argv[2:]))
    if sys.argv[1:2] == ["--forecast"]:
        for key, value in forecast().items():
            print(f"{key}: {value:.4g} s")  # noqa: T201
        sys.exit(0)
    sys.exit(main())
