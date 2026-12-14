"""The distributions' benchmark: its data, its check, its children's replies.

The tests use 1,000 values and a few small trials, never the benchmark's
10,000,000 and never its timings as a result (ADR 0072): they prove the
script works, not how fast the functions are.
"""

import json
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pytest

from validation import _bench
from validation.benchmarks import distributions as dist

REPO = Path(__file__).resolve().parents[2]

VALUES = 1_000

needs_dist = pytest.mark.skipif(
    not dist.built(), reason="the distribution functions are not registered here"
)


def test_the_script_names_its_page_and_the_dist_group():
    """The queue reads them from the file without running it."""
    assert dist.PAGE == "docs/benchmarks/distributions.md"
    assert dist.GROUPS == ("dist",)
    script = REPO / "validation" / "benchmarks" / "distributions.py"
    assert _bench._constants(script) == (dist.PAGE, dist.GROUPS)
    assert (REPO / dist.PAGE).is_file()


def test_the_dist_group_is_in_bazels_manifest():
    """On every platform: a typo in GROUPS is refused, not left out."""
    groups = _bench.read_manifest(REPO / _bench.MANIFEST_FILE)
    assert set(dist.GROUPS) <= set(groups)


def test_the_script_measures_the_64_functions_over_ten_million_values():
    """Spec §4.5: four families, eight kinds, two precisions, 10 million."""
    assert dist.ROWS == 10_000_000
    assert len(dist.FAMILIES) * len(dist.KINDS) * len(dist.PRECISIONS) == 64
    assert set(dist.PARAMETERS) == set(dist.RANGES) == set(dist.FAMILIES)


def test_the_cpp_program_has_the_scripts_parameters_and_ranges():
    """bench_dist.cpp's kernels are timed on the values the script's SQL is."""
    text = (REPO / "engine" / "bench" / "bench_dist.cpp").read_text(encoding="utf-8")
    constants = {
        "norm_mean": dist.PARAMETERS["norm"][0],
        "norm_sd": dist.PARAMETERS["norm"][1],
        "t_df": dist.PARAMETERS["t"][0],
        "chi2_df": dist.PARAMETERS["chi2"][0],
        "f_dfn": dist.PARAMETERS["f"][0],
        "f_dfd": dist.PARAMETERS["f"][1],
    }
    for name, value in constants.items():
        assert f"constexpr double {name} = {value!r};" in text
    for family in dist.FAMILIES:
        low, high = dist.RANGES[family]
        assert f'{{"{family}"' in text
        assert f"{low!r}F, {high!r}F" in text


def test_the_tables_hold_probabilities_and_values_exact_in_a_float():
    """p in (0, 1) and x in the range, the FLOAT columns the same numbers."""
    con = duckdb.connect()
    for family in dist.FAMILIES:
        low, high = dist.RANGES[family]
        con.execute(f"CREATE OR REPLACE TABLE t AS {dist.generator(family, VALUES)}")
        got = con.execute("SELECT x, p, xf, pf FROM t").fetchnumpy()
        assert got["x"].min() > low
        assert got["x"].max() < high
        assert got["p"].min() > 0
        assert got["p"].max() < 1
        assert np.array_equal(got["p"], got["pf"].astype(np.float64))
        assert len(np.unique(got["p"])) > 900


def test_a_smaller_table_is_the_first_rows_of_a_larger_one():
    """The check's rows are the timed column's first."""
    con = duckdb.connect()
    small = con.execute(dist.generator("norm", 100)).fetchall()
    large = con.execute(dist.generator("norm", VALUES)).fetchall()
    assert set(small) <= set(large)


def test_the_sql_names_the_function_its_column_and_its_parameters():
    """The inverses read p, FLOAT reads the FLOAT columns."""
    assert dist.call("norm", "cdf", "double") == (
        "sqlearn_norm_cdf(x, 0.5::DOUBLE, 2.0::DOUBLE)"
    )
    assert dist.call("t", "ppf", "float") == "sqlearn_t_ppf(pf, 7.5::DOUBLE)"
    assert dist.call("f", "logsf", "double") == (
        "sqlearn_f_logsf(x, 5.5::DOUBLE, 12.0::DOUBLE)"
    )


def test_equal_answers_agree_and_a_thousandth_off_is_refused():
    """The sanity check takes scipy's own errors and no wrong answer."""
    a = np.array([0.5, 1e-300, -3.0, np.inf, np.nan])
    assert dist.off_by(a, a, "double") == 0
    off = a.copy()
    off[2] *= 1 + 1e-3
    assert dist.off_by(off, a, "double") > 1
    assert dist.off_by(a * (1 + 1e-9), a, "double") <= 1


@pytest.mark.parametrize(
    ("found", "reference"),
    [
        (np.array([np.nan]), np.array([1.0])),
        (np.array([np.inf]), np.array([1.0])),
        (np.array([1.0]), np.array([-np.inf])),
        (np.array([1.0, 2.0]), np.array([1.0])),
    ],
)
def test_a_nan_or_infinity_against_a_number_or_a_wrong_shape_is_infinitely_far(
    found, reference
):
    """NaN, infinity or a shape that differs: no bound takes it."""
    assert dist.off_by(found, reference, "double") == float("inf")


@needs_dist
@pytest.mark.parametrize("precision", dist.PRECISIONS)
@pytest.mark.parametrize("family", dist.FAMILIES)
def test_sqlearns_answers_pass_the_check_against_scipys(family, precision):
    """Every one of the eight kinds, on the table's first 1,000 values."""
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t AS {dist.generator(family, VALUES)}")
    worst = dist.check_family(con, family, precision, VALUES)
    assert set(worst) == set(dist.KINDS)
    assert all(far <= 1 for far in worst.values()), worst


@needs_dist
def test_a_wrong_function_would_be_refused():
    """The check is not vacuous: the normal's cdf against the sf is far off."""
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t AS {dist.generator('norm', VALUES)}")
    got = con.execute(
        "SELECT x, sqlearn_norm_sf(x, 0.5::DOUBLE, 2.0::DOUBLE) AS wrong FROM t"
    ).fetchnumpy()
    wrong = np.asarray(got["wrong"])
    reference = dist.scipy_function("norm", "cdf")(np.asarray(got["x"]))
    assert dist.off_by(wrong, reference, "double") > 1


def _reply(capsys, **request: object) -> dict[str, Any]:
    assert dist.child([json.dumps(request)]) == 0
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


@needs_dist
@pytest.mark.parametrize("method", dist.METHODS)
def test_a_child_times_the_eight_kinds_over_a_warm_up_and_its_runs(method, capsys):
    """Seconds for each kind, 1 + runs of them, and the child's peak memory."""
    got = _reply(
        capsys,
        mode="time",
        method=method,
        family="chi2",
        precision="float",
        rows=VALUES,
        runs=2,
    )
    assert list(got["seconds"]) == list(dist.KINDS)
    assert all(len(v) == 3 and min(v) > 0 for v in got["seconds"].values())
    assert got["peak_mb"] > 0


@needs_dist
def test_a_child_asked_to_check_replies_each_kinds_distance(capsys):
    """Each kind's distance from scipy's, over its bound, at most 1."""
    got = _reply(
        capsys,
        mode="check",
        method=dist.ALL,
        family="f",
        precision="double",
        rows=VALUES,
        runs=0,
    )
    assert list(got["worst"]) == list(dist.KINDS)
    assert max(got["worst"].values()) <= 1


def test_the_bar_is_met_where_one_thread_is_at_most_scipys_time():
    """A ratio of 1 or below is met; above is short."""
    medians = dict.fromkeys(dist.KINDS, 1.0)
    found = {
        dist.SCIPY: dist.Timed(dist.SCIPY, medians, 10.0),
        dist.ONE: dist.Timed(dist.ONE, {**medians, "ppf": 2.0, "cdf": 0.5}, 10.0),
        dist.ALL: dist.Timed(dist.ALL, medians, 10.0),
    }
    lines = dist.rows_of("norm", "double", found)
    assert len(lines) == 8
    by_kind = dict(zip(dist.KINDS, lines, strict=True))
    assert by_kind["ppf"].endswith("| 2.00 | 1.00 | short |")
    assert by_kind["cdf"].endswith("| 0.50 | 1.00 | met |")
    assert by_kind["pdf"].endswith("| 1.00 | 1.00 | met |")


@needs_dist
def test_the_forecast_separates_a_fixed_cost_from_a_cost_a_value(monkeypatch):
    """A trial of two tiny sizes gives each method's two costs and a total."""
    monkeypatch.setattr(dist, "FORECAST_ROWS", (100, 300))
    got = dist.forecast()
    for method in dist.METHODS:
        assert got[f"{method}_per_value"] >= 0
        assert got[f"{method}_fixed"] >= 0
    assert got["total"] > 0


def test_an_unregistered_module_is_said_not_measured(monkeypatch, capsys):
    """Where the functions are not registered the script measures nothing."""
    monkeypatch.setattr(dist, "built", lambda con=None: False)
    assert dist.main() == 1
    out = capsys.readouterr().out
    assert out.startswith("Not measured:")
    assert "Fix:" in out
