"""The 4-ULP gate's own rules (validation/sqlearn/dist/validate_dist.py), with
no DuckDB: synthetic points fed to `findings`, the ULP measure, the writer's
rounding to double and float, and the open list's bound, which only falls.
"""

import math
import sys
from typing import Any

import mpmath
import pytest

from validation.sqlearn.dist import references, validate_dist
from validation.sqlearn.dist.validate_dist import Listed, Point

MOST = sys.float_info.max
LEAST = 5e-324
NORM_CDF = "sqlearn_norm_cdf"
WHERE = "macos-arm64"

OPEN_TOTAL = 0
"""The open list's length: 6133 when the gate began (2026-12-13), all F's
since chi²'s task; F's task (part 2's Task 8) emptied it. It only moves
down, and Task 12 requires it 0."""

OPEN_RECORDED: dict[str, tuple[int, int, int]] = {}
"""Each function's (entries, of them refusals, sum of the listed ULPs) still
listed: none. Each number only moves down; a raise needs its reason written
here."""


def point(
    args: tuple[float, ...],
    exact: float,
    answer: float | None,
    error: str | None = None,
) -> Point:
    """A double point of sqlearn_norm_cdf."""
    return Point("double", NORM_CDF, args, exact, answer, error)


def found(
    points: list[Point], listed: tuple[Listed, ...], monkeypatch, where: str = WHERE
) -> list[tuple[str, tuple[float, ...]]]:
    """Return the findings' kinds and points' arguments, `listed` the open list."""
    monkeypatch.setattr(validate_dist, "OPEN", listed)
    monkeypatch.setattr(validate_dist, "RULED", ())
    out = []
    for f in validate_dist.findings(points, where):
        named = f.point or f.listed
        assert named is not None
        args = named.args
        out.append((f.what, args))
    return out


def test_a_point_within_the_bar_and_unlisted_passes(monkeypatch):
    """1 ULP off, unlisted: nothing to report."""
    assert found([point((0.0,), 0.5, math.nextafter(0.5, 1.0))], (), monkeypatch) == []


def test_an_unlisted_point_past_the_bar_is_a_miss(monkeypatch):
    """5 ULPs off, unlisted: a miss."""
    exact = 0.25
    answer = exact
    for _ in range(5):
        answer = math.nextafter(answer, 1.0)
    assert found([point((1.0,), exact, answer)], (), monkeypatch) == [("miss", (1.0,))]


def test_an_unlisted_refusal_is_a_miss(monkeypatch):
    """A refusal, unlisted: a miss."""
    assert found([point((2.0,), 0.5, None, "error")], (), monkeypatch) == [
        ("miss", (2.0,))
    ]


def test_a_listed_point_now_within_the_bar_must_be_removed(monkeypatch):
    """A listed point answered exactly: "remove it from the open list"."""
    listed = (Listed(NORM_CDF, (3.0,), 9),)
    assert found([point((3.0,), 0.5, 0.5)], listed, monkeypatch) == [("remove", (3.0,))]


def test_a_listed_point_past_its_listed_ulps_is_worse(monkeypatch):
    """12 ULPs passes when 12 are listed, and is worse when 11 are."""
    exact, answer = 0.5, 0.5
    for _ in range(12):
        answer = math.nextafter(answer, 1.0)
    held = (Listed(NORM_CDF, (4.0,), 12),)
    assert found([point((4.0,), exact, answer)], held, monkeypatch) == []
    fewer = (Listed(NORM_CDF, (4.0,), 11),)
    assert found([point((4.0,), exact, answer)], fewer, monkeypatch) == [
        ("worse", (4.0,))
    ]


def test_a_refusal_where_a_number_is_listed_is_worse_and_the_reverse(monkeypatch):
    """A refusal listed as ULPs is worse, an answer listed as "error" too;
    a refusal listed as one passes."""
    listed = (Listed(NORM_CDF, (5.0,), 30),)
    assert found([point((5.0,), 0.5, None, "boom")], listed, monkeypatch) == [
        ("worse", (5.0,))
    ]
    answer = 0.5
    for _ in range(10):
        answer = math.nextafter(answer, 1.0)
    refused = (Listed(NORM_CDF, (5.0,), "error"),)
    assert found([point((5.0,), 0.5, answer)], refused, monkeypatch) == [
        ("worse", (5.0,))
    ]
    assert found([point((5.0,), 0.5, None, "boom")], refused, monkeypatch) == []


def test_a_listed_point_off_the_grid_is_stale(monkeypatch):
    """A listed point no point of the grid names: stale."""
    listed = (Listed(NORM_CDF, (6.0,), 7),)
    assert found([], listed, monkeypatch) == [("stale", (6.0,))]


def test_an_entry_holds_on_its_platforms_alone(monkeypatch):
    """An entry of linux-arm64 holds there and is absent elsewhere."""
    answer = 0.5
    for _ in range(7):
        answer = math.nextafter(answer, 1.0)
    past = point((7.0,), 0.5, answer)
    within = point((7.0,), 0.5, 0.5)
    linux = (Listed(NORM_CDF, (7.0,), 7, platforms=("linux-arm64",)),)
    assert found([past], linux, monkeypatch, "linux-arm64") == []
    # Elsewhere the entry is not there: a point past the bar is a miss, one
    # within it nothing to remove, and no point is no stale entry.
    assert found([past], linux, monkeypatch, WHERE) == [("miss", (7.0,))]
    assert found([within], linux, monkeypatch, WHERE) == []
    assert found([], linux, monkeypatch, WHERE) == []


@pytest.mark.parametrize(
    ("a", "b", "precision", "distance"),
    [
        (0.0, -0.0, "double", 0),
        (LEAST, -LEAST, "double", 2),
        (0.0, LEAST, "double", 1),
        (-0.0, LEAST, "double", 1),
        (math.inf, MOST, "double", 1),
        (-math.inf, -MOST, "double", 1),
        (math.nan, 1.0, "double", math.inf),
        (1.0, math.nan, "double", math.inf),
        (math.nan, math.nan, "double", 0),
        (1.0, math.nextafter(1.0, 2.0), "double", 1),
        (2**-149, -(2**-149), "float", 2),
        (0.0, 2**-149, "float", 1),
        (math.inf, 3.4028234663852886e38, "float", 1),
        (1.0, 1.0 + 2**-23, "float", 1),
    ],
)
def test_ulps_counts_the_values_between(a, b, precision, distance):
    """The count of values of the precision between the two, -0 as 0, NaN
    against a number infinitely far."""
    assert validate_dist.ulps(a, b, precision) == distance


def test_ordered_maps_minus_zero_to_zero_and_counts_through_it():
    """-0 is 0, and the smallest negative subnormal is -1."""
    assert validate_dist._ordered(-0.0, "double") == 0
    assert validate_dist._ordered(-LEAST, "double") == -1
    assert validate_dist._ordered(-0.0, "float") == 0
    assert validate_dist._ordered(-(2**-149), "float") == -1


def two(e: int, times: int = 1) -> Any:  # mpmath has no types
    """Return times * 2**e exactly."""
    with mpmath.workprec(4096):
        return mpmath.ldexp(times, e)


@pytest.mark.parametrize(
    ("exact", "double"),
    [
        (mpmath.mpf(0), 0.0),
        (two(-1074), LEAST),
        (two(-1075), 0.0),  # a tie: to the even, 0
        (two(-1075, 3), 1e-323),  # a tie: to the even, 2 * 2**-1074
        (-two(-1075, 3), -1e-323),
        (two(1024), math.inf),
        (-two(1024), -math.inf),
        (two(971, 2**53 - 1) + two(970), math.inf),  # MOST + half an ULP: a tie
        (two(971, 2**53 - 1) + two(969), MOST),
        (mpmath.mpf(1) + two(-53), 1.0),  # a tie: to the even, 1
        (mpmath.mpf(1) + two(-53, 3), 1.0 + 2**-51),
        (mpmath.inf, math.inf),
    ],
)
def test_rounded_to_double_is_round_half_to_even_with_subnormals(exact, double):
    """The writer's double: half to even, subnormals, infinity past the
    largest double's half ULP."""
    assert references.to_double(exact) == double


@pytest.mark.parametrize(
    ("exact", "single"),
    [
        (two(-149), 2**-149),
        (two(-150), 0.0),  # a tie: to the even, 0
        (two(-150, 3), 2**-148),
        (two(128), math.inf),
        (two(104, 2**24 - 1) + two(103), math.inf),  # float's MOST + half an ULP
        (two(104, 2**24 - 1), 3.4028234663852886e38),
        (mpmath.mpf(1) + two(-24), 1.0),
        (mpmath.mpf("0.1"), 0.10000000149011612),
    ],
)
def test_rounded_to_float_is_round_half_to_even_with_subnormals(exact, single):
    """The writer's float: the same rules at 24 bits and float's range."""
    assert references.to_float(exact) == single


def test_the_open_list_only_shrinks():
    """No more entries than when the gate began, and no function with more
    entries, more refusals or more listed ULPs than recorded."""
    assert len(validate_dist.OPEN) <= OPEN_TOTAL
    now: dict[str, list[int]] = {}
    for e in validate_dist.OPEN:
        entries = now.setdefault(e.function, [0, 0, 0])
        entries[0] += 1
        if e.ulps == "error":
            entries[1] += 1
        else:
            entries[2] += int(e.ulps)
    for function, (count, errors, total) in now.items():
        assert function in OPEN_RECORDED, function
        recorded = OPEN_RECORDED[function]
        assert count <= recorded[0], (function, count, recorded)
        assert errors <= recorded[1], (function, errors, recorded)
        assert total <= recorded[2], (function, total, recorded)


_STALLED_WRITER = '''
import os
import sys
import time
from pathlib import Path

from validation.sqlearn.dist import references

FOLDER = Path(sys.argv[1])


def stalled(g):
    """A group that never finishes, saying which worker holds it."""
    (FOLDER / f"worker-{os.getpid()}").write_text("", encoding="utf-8")
    time.sleep(600)


# At the top level, so a spawned worker (which runs this module first) has
# them too.
references.compute = stalled
references.grid = lambda: [
    references.Group("double", "norm", False, float(i), (0.0, 1.0)) for i in range(8)
]

if __name__ == "__main__":
    references.write(FOLDER / "references.json.gz", force=True)
'''


def _children(parent: int) -> set[int]:
    """Return the processes whose parent is `parent`, by ps."""
    import subprocess

    listed = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, check=True
    ).stdout
    return {
        int(pid)
        for pid, ppid in (line.split() for line in listed.splitlines() if line.strip())
        if int(ppid) == parent
    }


def _alive(pid: int) -> bool:
    """Tell whether `pid` still runs: a zombie, waiting to be reaped, does not."""
    import os
    import subprocess

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
    ).stdout.strip()
    return bool(state) and not state.startswith("Z")


@pytest.mark.skipif(sys.platform == "win32", reason="the writer is Unix's (SIGALRM)")
@pytest.mark.parametrize("default", [None, "forkserver"])
@pytest.mark.parametrize("stop", ["SIGINT", "SIGKILL"])
def test_the_writer_stopped_leaves_no_worker_running(tmp_path, stop, default):
    """Ctrl-C or a kill of the writer ends every worker within seconds: none
    goes on computing the queued groups, whatever the platform's default way
    of starting processes (forkserver is Python 3.14's on Linux, where a
    worker's parent is the forkserver, not the writer)."""
    import os
    import signal
    import subprocess
    import time

    script = tmp_path / "stalled_writer.py"
    script.write_text(_STALLED_WRITER, encoding="utf-8")
    paths = [p for p in sys.path if p]
    if default is not None:
        site = tmp_path / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(
            "import multiprocessing\n"
            f"multiprocessing.set_start_method({default!r}, force=True)\n",
            encoding="utf-8",
        )
        paths.insert(0, str(site))
    env = os.environ | {"PYTHONPATH": os.pathsep.join(paths)}
    writer = subprocess.Popen(
        [sys.executable, str(script), str(tmp_path)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 60
        while not list(tmp_path.glob("worker-*")):
            assert writer.poll() is None, "the writer ended before any group began"
            assert time.monotonic() < deadline, "no worker began a group in 60 s"
            time.sleep(0.1)
        workers = _children(writer.pid)
        busy = {int(p.name.removeprefix("worker-")) for p in tmp_path.glob("worker-*")}
        assert busy <= workers
        writer.send_signal(getattr(signal, stop))
        writer.wait(timeout=30)
        deadline = time.monotonic() + 10
        while (
            left := {p for p in workers if _alive(p)}
        ) and time.monotonic() < deadline:
            time.sleep(0.2)
        assert not left, f"workers {sorted(left)} still run after the writer's {stop}"
    finally:
        if writer.poll() is None:
            writer.kill()
            writer.wait()


def test_the_committed_results_record_nothing_while_nothing_is_listed():
    """dist.results.json is the gate's run of today: with the open list and
    the ruled corners empty, no case is "recorded" (a listed point's), and
    every one of the 32 functions has its case in both precisions."""
    import json
    from pathlib import Path

    results = Path(validate_dist.__file__).with_name("dist.results.json")
    cases = json.loads(results.read_text(encoding="utf-8"))["cases"]
    if not validate_dist.OPEN and not validate_dist.RULED:
        recorded = [c["step"] for c in cases if c["result"] == "recorded"]
        assert recorded == [], (
            f"{len(recorded)} cases recorded, but nothing is listed.\n"
            "Fix: just build local module, then uv run --locked python -m "
            "validation --write validation.sqlearn.dist.validate_dist"
        )
    gated = {(c["step"], c["type"]) for c in cases if c["result"] == "pass"}
    functions = {
        f"sqlearn_{family}_{kind}"
        for family in references.FAMILIES
        for kind in (*references.FORWARD, *references.INVERSE)
    }
    assert gated == {(f, t) for f in functions for t in ("DOUBLE", "FLOAT")}
