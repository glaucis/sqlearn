"""Validate the 32 distribution functions against mpmath: the 4-ULP gate.

The canonical values (ADR 0016) are mpmath's, exact at exactly the inputs
given, computed once into ``dist.references.json.gz`` by `references`
(``just build local results``), whose docstring holds their expressions;
this runner needs no mpmath. Every point of the file goes through real SQL
in sqlearn's DuckDB, a VALUES table of one function's points at a time,
and each answer's distance is measured in ULPs of its precision: the count
of doubles (floats, for a FLOAT answer) between the answer and the exact
value rounded to that precision, for ``ppf`` and ``isf`` in x. The bar
(spec §2, §4.4 of ``docs/specs/native-engine-phase-3b.md``): every answer
within `BAR` ULPs, on every place.

A point past the bar, or one the function refuses (Boost's known limits:
sqlearn reports them as its own bug, never NaN), fails unless it is listed:

- `RULED`, the grid's points inside a corner Tomas has ruled on, by name:
  none. His two ruled corners (the normal's ppf and isf where the mean
  cancels sd · q, 2026-12-13; each log density right at its zeros, F's
  tangent double zeros included, 2026-12-14; ADR 0096) hold no point of
  this grid; the C++ tests hold them by named points.
- `OPEN`, the points still past the bar while part 2 brought each family to
  it: empty since part 2's Task 8, as part 2's Task 12 requires. It only
  shrinks: a listed point now
  within the bar fails until it is taken off ("remove it from the open
  list"), and one measured past its listed ULPs fails until its number is
  raised with a reason. An entry of `platforms` holds there alone.
  ``tests/validation/test_validate_dist.py`` pins the list's length and
  each function's entries, refusals and summed ULPs, numbers that only move
  down.

Before measuring, the file is checked against the writer: its grid version,
the digest of the computing code (`references.method_digest`), the digest
of its points and that method against the grid `references.grid` makes
now, and the digest of its values; a file that drifted fails, naming the digests,
and nothing is measured. ``tests/engine/test_dist_references.py`` runs the
same points through the same functions on every place, Windows included,
where no validation runner runs (part 8a's rulings 9 and 10).

Each family's points run in one query a function; a refusal Boost's
known limits give invalidates DuckDB's database (sqlearn reports it as its
own bug), so a failing query is split in halves on a fresh connection until
each refusal is one point's. The whole run takes about 5 s on the Mac.
The float points go through the FLOAT overloads (the value argument cast
to FLOAT), their distance counted in floats: `FLOAT_GATED`. Development
data (ADR 0053): the grid is made by `references`, never shipped.
"""

import math
import platform
import struct
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import duckdb

from validation.sqlearn.dist import references

BAR = 4
"""The bar, in ULPs of the answer's precision (Tomas, 2026-12-13)."""

FLOAT_GATED = True
"""Whether the float points are measured: True since the FLOAT overloads
exist (part 2's Task 9); False measured the double points alone."""


@dataclass(frozen=True)
class Listed:
    """One point allowed past the bar: its function and arguments, and its
    worst measured ULPs, or ``"error"`` where the function refuses it."""

    function: str
    args: tuple[float, ...]
    ulps: int | str
    platforms: tuple[str, ...] = ()
    """The places it holds on (`place`'s names); empty: every place."""
    precision: str = "double"
    cause: str = field(default="", compare=False)


RULED: tuple[Listed, ...] = ()
"""The grid's points inside a corner Tomas has ruled on, each named: none
(his two ruled corners hold no point of this grid; ADR 0096)."""

# OPEN, the open list, is at the end of the module.


def place() -> str:
    """Return this place's name: ``macos-arm64``, ``linux-x64``, ..."""
    system = {"Darwin": "macos", "Linux": "linux", "Windows": "windows"}.get(
        platform.system(), platform.system().lower()
    )
    machine = platform.machine().lower()
    machine = {"aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(
        machine, machine
    )
    return f"{system}-{machine}"


def _ordered(x: float, precision: str) -> int:
    """Map a double (a float's value) to an integer counting its precision's
    values in order, -0 as 0."""
    if precision == "float":
        bits = struct.unpack("<i", struct.pack("<f", x))[0]
        return bits if bits >= 0 else -(2**31) - bits
    bits = struct.unpack("<q", struct.pack("<d", x))[0]
    return bits if bits >= 0 else -(2**63) - bits


def ulps(answer: float, exact: float, precision: str) -> int | float:
    """Return how many values of `precision` lie between `answer` and the
    rounded `exact`; inf when one is NaN and the other is not."""
    if math.isnan(answer) or math.isnan(exact):
        return 0 if math.isnan(answer) and math.isnan(exact) else math.inf
    return abs(_ordered(answer, precision) - _ordered(exact, precision))


@dataclass(frozen=True)
class Point:
    """One function at one point: its reference and what sqlearn answered."""

    precision: str
    function: str
    args: tuple[float, ...]
    exact: float
    answer: float | None
    error: str | None

    @property
    def distance(self) -> int | float | str:
        """Return the ULPs, or ``"error"``."""
        if self.error is not None or self.answer is None:
            return "error"
        return ulps(self.answer, self.exact, self.precision)

    @property
    def past(self) -> bool:
        """Tell whether the point is past the bar."""
        d = self.distance
        return d == "error" or d > BAR  # type: ignore[operator]

    def key(self) -> tuple[str, str, tuple[float, ...]]:
        """Return what names the point."""
        return (self.precision, self.function, self.args)


def drift(data: dict[str, Any]) -> list[str]:
    """Return how the file differs from the writer's grid, each with its
    ``Fix:``; empty when it is the writer's."""
    out = []
    fix = "Fix: just build local results, then commit dist.references.json.gz"
    if data.get("grid_version") != references.GRID_VERSION:
        out.append(
            f"dist.references.json.gz holds grid version {data.get('grid_version')}, "
            f"the writer's is {references.GRID_VERSION}.\n{fix}"
        )
    method = references.method_digest()
    if data.get("method_digest") != method:
        out.append(
            f"dist.references.json.gz's method digest {data.get('method_digest')} "
            f"is not the writer's, {method}: how a value is computed changed "
            f"without the references.\n{fix}"
        )
    digest = references.grid_digest(references.grid())
    if data.get("grid_digest") != digest:
        out.append(
            f"dist.references.json.gz's grid digest {data.get('grid_digest')} is not "
            f"the writer's grid's, {digest}: a point or the method changed "
            f"without the references.\n{fix}"
        )
    values = references.values_digest(data.get("rows", {}))
    if data.get("values_digest") != values:
        out.append(
            f"dist.references.json.gz's values digest {data.get('values_digest')} is "
            f"not its values', {values}: the file was edited by hand.\n{fix}"
        )
    return out


def _literal(v: float) -> str:
    """Return v as a DOUBLE literal DuckDB reads back exactly."""
    if math.isinf(v):
        return f"'{'-' if v < 0 else ''}inf'::DOUBLE"
    return f"{v:.17e}"


class _Session:
    """A connection, made again after a query that fails: a refusal Boost's
    known limits give is sqlearn's own bug (a precondition error), which
    DuckDB treats as fatal, invalidating the database."""

    def __init__(self) -> None:
        self.con = duckdb.connect()

    def fresh(self) -> None:
        """Replace the connection with a new database's."""
        self.con.close()
        self.con = duckdb.connect()


def _run(
    session: _Session,
    precision: str,
    function: str,
    rows: list[tuple[float, ...]],
) -> list[tuple[float | None, str | None]]:
    """Return each row's answer (or error) of `function`, in one query, or
    halves of it until each error is one row's (the connection made again
    after each failure)."""
    if not rows:
        return []
    width = len(rows[0])
    names = [f"a{j}" for j in range(width)]
    values = ", ".join(
        "(" + ", ".join([str(i), *(_literal(v) for v in row)]) + ")"
        for i, row in enumerate(rows)
    )
    first = "CAST(a0 AS FLOAT)" if precision == "float" else "a0"
    call = f"{function}({', '.join([first, *names[1:]])})"
    sql = (
        f"SELECT i, {', '.join(names)}, {call} "
        f"FROM (VALUES {values}) AS t(i, {', '.join(names)}) ORDER BY i"
    )
    try:
        got = session.con.execute(sql).fetchall()
    except duckdb.Error as exc:
        session.fresh()
        if len(rows) == 1:
            text = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            return [(None, text)]
        half = len(rows) // 2
        return _run(session, precision, function, rows[:half]) + _run(
            session, precision, function, rows[half:]
        )
    out: list[tuple[float | None, str | None]] = []
    for (_, *read_back, answer), row in zip(got, rows, strict=True):
        if tuple(read_back) != row:
            raise AssertionError(
                f"{function}: DuckDB read {read_back} for the literals of {row}"
            )
        out.append((None, "NULL") if answer is None else (float(answer), None))
    return out


def measure(data: dict[str, Any]) -> list[Point]:
    """Run every point of the file (the float points only when
    `FLOAT_GATED`) through sqlearn's duckdb and return each with its
    answer."""
    session = _Session()
    out = []
    precisions = references.PRECISIONS if FLOAT_GATED else ("double",)
    by = references.points(data)
    for precision in precisions:
        for function, rows in sorted(by[precision].items()):
            args = [a for a, _ in rows]
            exact = [e for _, e in rows]
            for a, e, (answer, error) in zip(
                args, exact, _run(session, precision, function, args), strict=True
            ):
                out.append(Point(precision, function, a, e, answer, error))
    return out


@dataclass(frozen=True)
class Finding:
    """A point that fails the gate, and what to do."""

    what: str
    point: Point | None
    listed: Listed | None
    text: str


def _here(entry: Listed, where: str) -> bool:
    return not entry.platforms or where in entry.platforms


def findings(points: Iterable[Point], where: str) -> list[Finding]:
    """Return every failure of the gate at the place `where`."""
    allowed: dict[tuple[str, str, tuple[float, ...]], Listed] = {}
    for entry in (*RULED, *OPEN):
        if _here(entry, where):
            allowed[(entry.precision, entry.function, entry.args)] = entry
    seen = set()
    out = []
    for p in points:
        seen.add(p.key())
        entry = allowed.get(p.key())
        d = p.distance
        if entry is None:
            if p.past:
                out.append(Finding("miss", p, None, f"{p.function}{p.args}: {d} ULPs"))
            continue
        if not p.past:
            out.append(
                Finding(
                    "remove",
                    p,
                    entry,
                    f"{p.function}{p.args} is within the bar ({d} ULPs): "
                    "remove it from the open list",
                )
            )
        elif (d == "error") != (entry.ulps == "error") or (
            d != "error" and d > entry.ulps  # type: ignore[operator]
        ):
            out.append(
                Finding(
                    "worse",
                    p,
                    entry,
                    f"{p.function}{p.args}: {d}, listed as {entry.ulps}: "
                    "list what it measures now, with its reason",
                )
            )
    for key, entry in allowed.items():
        if key not in seen and (entry.precision == "double" or FLOAT_GATED):
            out.append(
                Finding(
                    "stale",
                    None,
                    entry,
                    f"{entry.function}{entry.args}: listed, but no point of the grid",
                )
            )
    return out


def as_entry(p: Point) -> str:
    """Return the point as a line of `OPEN`."""
    args = ", ".join(repr(a) for a in p.args) + ("," if len(p.args) == 1 else "")
    d = p.distance
    ulps_text = '"error"' if d == "error" else str(d)
    extra = ', precision="float"' if p.precision == "float" else ""
    return f'    Listed("{p.function}", ({args}), {ulps_text}{extra}),'


def report(found: list[Finding], where: str) -> str:
    """Return the failures, then the open list's lines for the misses and
    the worse, in its own form."""
    lines = [f"{len(found)} failures of the 4-ULP gate on {where}:"]
    lines += [f"  {f.what}: {f.text}" for f in found]
    new = [f.point for f in found if f.what in ("miss", "worse") and f.point]
    if new:
        lines.append("As open-list entries (OPEN in validate_dist.py):")
        lines += [as_entry(p) for p in new]
    return "\n".join(lines)


def _formula(function: str) -> str:
    if function.endswith(("_ppf", "_isf")):
        return "|x̂ - x| in ULPs of x, x mpmath's root (references.py)"
    return "|answer - exact| in ULPs of the answer's precision (references.py)"


def cases() -> list[dict]:
    """Return the gate's cases: per function and precision, the worst point
    not listed, and the listed points' count and worst, recorded; each
    failure of a listed point."""
    data = references.read()
    problems = drift(data)
    if problems:
        print("\n".join(problems), file=sys.stderr)  # noqa: T201
        return [
            {
                "step": "dist.references.json.gz",
                "formula": "the file is the writer's grid, at its version",
                "dataset": "grid",
                "rows": 0,
                "type": "DOUBLE",
                "reference": "sqlearn",
                "bound_ulps": 0,
                "note": text,
                "value": None,
                "canonical": None,
                "abs_error": None,
                "rel_error": None,
                "ulps": None,
                "result": "fail",
            }
            for text in problems
        ]
    points = measure(data)
    where = place()
    found = findings(points, where)
    if found:
        print(report(found, where), file=sys.stderr)  # noqa: T201
    listed = {
        (e.precision, e.function, e.args) for e in (*RULED, *OPEN) if _here(e, where)
    }

    def head(function: str, precision: str, rows: int) -> dict:
        """Return a case's first fields, as `_cases.case` lays them."""
        return {
            "step": function,
            "formula": _formula(function),
            "dataset": f"grid version {references.GRID_VERSION}",
            "rows": rows,
            "type": precision.upper(),
            "reference": "sqlearn",
        }

    out = []
    by: dict[tuple[str, str], list[Point]] = {}
    for p in points:
        by.setdefault((p.precision, p.function), []).append(p)
    for (precision, function), group in sorted(by.items()):
        measured = [p for p in group if p.key() not in listed]
        worst = max(
            measured,
            key=lambda p: math.inf if p.distance == "error" else p.distance,  # type: ignore[arg-type,return-value]
            default=None,
        )
        d = None if worst is None else worst.distance
        out.append(
            head(function, precision, len(group))
            | {
                "bound_ulps": BAR,
                "note": f"the worst of {len(measured)} points not listed"
                + ("" if worst is None else f", at {worst.args}"),
                "value": None if worst is None else worst.answer,
                "canonical": None if worst is None else worst.exact,
                "abs_error": None,
                "rel_error": None,
                "ulps": None if d == "error" else d,
                "result": "pass" if worst is None or not worst.past else "fail",
            }
        )
    for (precision, function), group in sorted(by.items()):
        held = [p for p in group if p.key() in listed]
        if not held:
            continue
        errors = [p for p in held if p.distance == "error"]
        answered = [p for p in held if p.distance != "error"]
        worst = max(answered, key=lambda p: p.distance, default=None)  # type: ignore[arg-type,return-value]
        out.append(
            head(function, precision, len(held))
            | {
                "bound_ulps": None,
                "note": f"{len(held)} points listed (open list or ruled), "
                f"{len(errors)} of them refused"
                + ("" if worst is None else f"; the worst answered at {worst.args}"),
                "value": None if worst is None else worst.answer,
                "canonical": None if worst is None else worst.exact,
                "abs_error": None,
                "rel_error": None,
                "ulps": None if worst is None else worst.distance,
                "result": "recorded",
            }
        )
    for f in found:
        if f.what != "miss" and f.listed is not None:
            out.append(
                head(f.listed.function, f.listed.precision, 1)
                | {
                    "bound_ulps": BAR,
                    "note": f.text,
                    "value": None,
                    "canonical": None,
                    "abs_error": None,
                    "rel_error": None,
                    "ulps": None,
                    "result": "fail",
                }
            )
    return out


# Emptied by part 2's Tasks 5 to 8 (the normal, t, chi², then F, each
# family's entries taken off as its own code brought it to the bar); part 2's
# Task 12 requires it empty.
OPEN: tuple[Listed, ...] = ()
"""The points still past the bar (the open list)."""

if __name__ == "__main__":
    found = findings(measure(references.read()), place())
    print(report(found, place()) if found else "within the bar")  # noqa: T201
    sys.exit(1 if found else 0)
