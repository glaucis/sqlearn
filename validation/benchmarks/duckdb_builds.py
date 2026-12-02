"""sqlearn's DuckDB build against the official one, on the SQL sqlearn sends.

Run by ``just bench local duckdb_builds deep``, only on Tomas's go-ahead (ADR
0072). The first run fetches the official wheel from PyPI (a download).

Each build runs in an interpreter of its own, sqlearn's under ``uv run
--locked python -I`` and the official ``duckdb`` under ``uv run --isolated
--no-project --with duckdb==2.0.1 python -I``, so nothing of sqlearn's is on
its path. Each interpreter holds one connection and answers one query at a
time, on a line of its input. Before any timing the two builds must give the
same rows for every query (floats within 1e-9 of the larger), on one thread so that the
order of a sum cannot differ; a difference stops the run. Then each query runs
once as a warm-up, and five times more, the builds alternating, on DuckDB's
default threads; the median of the five is kept.
"""

import json
import math
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PAGE = "docs/benchmarks/duckdb-builds.md"
GROUPS = None

EXPECTED = "2.0.1"
"""The DuckDB release both builds must be."""

SQLEARN = ["uv", "run", "--locked", "python", "-I"]
"""sqlearn's build: the project's environment."""

OFFICIAL = [
    "uv",
    "run",
    "--isolated",
    "--no-project",
    "--python",
    f"{sys.version_info.major}.{sys.version_info.minor}",
    "--with",
    f"duckdb=={EXPECTED}",
    "python",
    "-I",
]
"""The official build: an environment of uv's own, with no sqlearn in it, on
the Python sqlearn's build runs on, so only the DuckDB build differs."""

ROWS = 10_000_000
RUNS = 5
RELATIVE = 1e-9
"""The most two builds' floats may differ by, as a part of the larger."""

ABSOLUTE = 1e-12
"""The most they may differ by near zero."""

_COLUMNS = [f"x{k}" for k in range(8)]
_STATS = ", ".join(
    f"avg({c}) AS m{k}, stddev_samp({c}) AS s{k}" for k, c in enumerate(_COLUMNS)
)

QUERIES: dict[str, str] = {
    "learn a scaler": "SELECT "
    + ", ".join(f"avg({c}), stddev_samp({c}), min({c}), max({c})" for c in _COLUMNS)
    + ", count(*) FROM data",
    "learn a robust scaler": "SELECT "
    + ", ".join(f"quantile_cont({c}, [0.25, 0.5, 0.75])" for c in _COLUMNS)
    + " FROM data",
    "learn the categories": (
        "SELECT cat, count(*) FROM data GROUP BY cat ORDER BY cat"
    ),
    "apply": (
        "CREATE OR REPLACE TABLE applied AS SELECT "
        + ", ".join(f"(data.{c} - m{k}) / s{k} AS z{k}" for k, c in enumerate(_COLUMNS))
        + ", CASE WHEN cat < 'c5' THEN 1 ELSE 0 END AS flag"
        + f" FROM data CROSS JOIN (SELECT {_STATS} FROM data) AS stats;"
        " SELECT count(*), sum(flag) FROM applied"
    ),
    "save and read": (
        "COPY applied TO '{parquet}' (FORMAT parquet);"
        " SELECT count(*), fsum(abs(z0)) FROM read_parquet('{parquet}')"
    ),
}
"""Each query's name and its SQL, in the order they run (the last two use the
table the fourth makes). ``{parquet}`` is a file in a temporary folder."""

_SETUP = (
    "CREATE TABLE data AS SELECT "
    + ", ".join(f"(hash(i, {k}) % 1000003)::DOUBLE / 1000.0 AS x{k}" for k in range(8))
    + ", 'c' || (hash(i, 'cat') % 1000) AS cat FROM range({rows}) AS r(i)"
)

_CHILD = """
import duckdb, json, sys, time
rows, threads = int(sys.argv[1]), int(sys.argv[2])
con = duckdb.connect()
con.execute("SET enable_progress_bar = false")
if threads:
    con.execute(f"SET threads = {threads}")
con.execute(sys.argv[3].replace("{rows}", str(rows)))
parquet = sys.argv[4]
for line in sys.stdin:
    sql = json.loads(line).replace("{parquet}", parquet)
    start = time.perf_counter()
    got = con.execute(sql).fetchall()
    seconds = time.perf_counter() - start
    print(json.dumps({"seconds": seconds, "rows": got}), flush=True)
"""


def _version(python: list[str]) -> str:
    """Return the DuckDB release the interpreter `python` starts."""
    try:
        done = subprocess.run(
            [*python, "-c", "import duckdb; print(duckdb.__version__)"],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as error:
        raise _NoStartError(
            f"{' '.join(python)} did not start: {error.stderr.strip()}\n"
            "Fix: run that command by hand, and mend what it says."
        ) from error
    return done.stdout.strip().removeprefix("v")


class _NoStartError(Exception):
    """An interpreter did not start; the message says why and the fix."""


class ChildDiedError(Exception):
    """An interpreter stopped before it answered; the message names the query."""


class _Child:
    """One interpreter holding a connection over the workload's data."""

    def __init__(
        self, python: list[str], rows: int, threads: int, parquet: Path
    ) -> None:
        self._process = subprocess.Popen(
            [*python, "-c", _CHILD, str(rows), str(threads), _SETUP, str(parquet)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )

    def ask(self, sql: str) -> dict[str, Any]:
        assert self._process.stdin is not None and self._process.stdout is not None
        try:
            self._process.stdin.write(json.dumps(sql) + "\n")
            self._process.stdin.flush()
            line = self._process.stdout.readline()
        except BrokenPipeError:
            line = ""
        if not line:
            raise ChildDiedError(sql[:80])
        return json.loads(line)  # type: ignore[no-any-return]

    def close(self) -> None:
        if self._process.stdin is not None:
            self._process.stdin.close()
        self._process.wait()
        if self._process.stdout is not None:
            self._process.stdout.close()


def answers(
    python: list[str], rows: int = ROWS, folder: Path | None = None
) -> dict[str, list[tuple[Any, ...]]]:
    """Return each query's rows from the interpreter that `python` starts.

    Parameters
    ----------
    python : list of str
        The command that starts the interpreter, as ``SQLEARN`` or ``OFFICIAL``.
    rows : int, optional
        The rows of the data; one thread runs them, so a sum's order is fixed.
    folder : Path, optional
        Where the Parquet file of the last query goes; a temporary folder,
        removed afterwards, when omitted.

    Returns
    -------
    dict of str to list of tuple
        The rows of each query of ``QUERIES``, in its order.
    """
    with tempfile.TemporaryDirectory() as own:
        where = folder or Path(own)
        child = _Child(python, rows, 1, where / "applied.parquet")
        try:
            return {
                name: [tuple(row) for row in child.ask(sql)["rows"]]
                for name, sql in QUERIES.items()
            }
        finally:
            child.close()


def _close(a: float, b: float) -> bool:
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return a == b or abs(a - b) <= max(RELATIVE * max(abs(a), abs(b)), ABSOLUTE)


def _equal(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return _close(a, b)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_equal(x, y) for x, y in zip(a, b, strict=True))
    return bool(a == b)


def differences(
    a: dict[str, list[tuple[Any, ...]]], b: dict[str, list[tuple[Any, ...]]]
) -> list[str]:
    """Return the names of the queries whose rows differ between `a` and `b`.

    Integers and strings must be equal. Floats may differ by 1e-9 of the
    larger (1e-12 apart, near zero): the builds are not promised the same last
    bits. The official wheel's compiler may fuse a multiply and an add where
    sqlearn's never does (ADR 0071), so ``avg`` and ``stddev_samp`` can end
    some bits apart with neither wrong.
    """
    return [
        name
        for name in sorted(a.keys() | b.keys())
        if name not in a or name not in b or not _equal(a[name], b[name])
    ]


def _ulps(a: Any, b: Any) -> float:
    """Return the largest distance in ULPs between floats of `a` and `b`."""
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) or math.isnan(b) or a == b:
            return 0.0
        return abs(a - b) / math.ulp(max(abs(a), abs(b)))
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return max((_ulps(x, y) for x, y in zip(a, b, strict=False)), default=0.0)
    return 0.0


def widest(
    a: dict[str, list[tuple[Any, ...]]], b: dict[str, list[tuple[Any, ...]]]
) -> float:
    """Return the largest distance, in ULPs, between two float answers."""
    return max((_ulps(a[name], b[name]) for name in a.keys() & b.keys()), default=0.0)


def main() -> int:
    """Check both builds, then time the queries and print the page's table.

    Returns
    -------
    int
        0; 1 when a build is not DuckDB 2.0.1, an interpreter stops before it
        answers, or the builds give different rows for a query.
    """
    try:
        versions = {"sqlearn's": _version(SQLEARN), "the official": _version(OFFICIAL)}
    except _NoStartError as error:
        print(error)  # noqa: T201
        return 1
    wrong = {who: v for who, v in versions.items() if v != EXPECTED}
    if wrong:
        shown = ", ".join(f"{who} is {v}" for who, v in wrong.items())
        print(  # noqa: T201
            f"The builds must both be DuckDB {EXPECTED}: {shown}.\n"
            f"Fix: pin {EXPECTED} in the official command and move sqlearn's "
            "submodule to that release, or the other way round."
        )
        return 1
    try:
        with tempfile.TemporaryDirectory() as folder:
            return _compare(Path(folder))
    except ChildDiedError as error:
        print(  # noqa: T201
            f"An interpreter stopped before it answered the query {error}.\n"
            "Fix: run that query by hand in each build and mend what it says "
            "(a crash, or a machine out of memory at 10,000,000 rows)."
        )
        return 1


def _compare(folder: Path) -> int:
    ours, official = answers(SQLEARN, folder=folder), answers(OFFICIAL, folder=folder)
    different = differences(ours, official)
    if different:
        print(  # noqa: T201
            "The builds give different rows for: "
            + ", ".join(different)
            + ".\nFix: find why before any time is taken."
        )
        return 1
    print(  # noqa: T201
        f"Widest distance between the builds' floats: {widest(ours, official):.1f} ULPs"
    )
    mine = _Child(SQLEARN, ROWS, 0, folder / "sqlearn.parquet")
    theirs = _Child(OFFICIAL, ROWS, 0, folder / "official.parquet")
    print("| Query | sqlearn's build (s) | The official build (s) | Ratio |")  # noqa: T201
    print("|---|---|---|---|")  # noqa: T201
    try:
        for name, sql in QUERIES.items():
            mine.ask(sql)
            theirs.ask(sql)
            times: tuple[list[float], list[float]] = ([], [])
            for turn in range(RUNS):
                order = (0, 1) if turn % 2 == 0 else (1, 0)
                for which in order:
                    child = (mine, theirs)[which]
                    times[which].append(child.ask(sql)["seconds"])
            a, b = (statistics.median(t) for t in times)
            print(f"| {name} | {a:.3f} | {b:.3f} | {a / b:.2f} |")  # noqa: T201
    finally:
        mine.close()
        theirs.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
