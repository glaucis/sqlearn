"""The 32 distribution functions through sqlearn's own duckdb module, the real
SQL path, on every platform, Windows included: each answers one known value
within 1e-12 relative, and a refusal reaches Python as DuckDB's
InvalidInputException with its Why: and Fix: lines
(docs/specs/native-engine-phase-3b.md §4.1, §4.2, §4.4).

The known values are mpmath's at 50 digits on the same doubles, those of the
dist group's C++ tests where they hold the same call (engine/tests/dist/):
the normal at x = 7 with mean 5 and sd 2 (z = 1), t at 2 with 3 degrees of
freedom, chi² at 4 with 3, F at 4.2 with 2 and 97; ppf at p = 0.975, isf at
p = 0.01.
"""

import duckdb
import pytest

KNOWN = [
    ("norm", "pdf", (7.0, 5.0, 2.0), 0.12098536225957167),
    ("norm", "logpdf", (7.0, 5.0, 2.0), -2.112085713764618),
    ("norm", "cdf", (7.0, 5.0, 2.0), 0.8413447460685429),
    ("norm", "logcdf", (7.0, 5.0, 2.0), -0.17275377902344988),
    ("norm", "sf", (7.0, 5.0, 2.0), 0.15865525393145705),
    ("norm", "logsf", (7.0, 5.0, 2.0), -1.8410216450092636),
    ("norm", "ppf", (0.975, 5.0, 2.0), 8.919927969080108),
    ("norm", "isf", (0.01, 5.0, 2.0), 9.652695748081682),
    ("t", "pdf", (2.0, 3.0), 0.0675096606638929),
    ("t", "logpdf", (2.0, 3.0), -2.695484570397917),
    ("t", "cdf", (2.0, 3.0), 0.9303370157205784),
    ("t", "logcdf", (2.0, 3.0), -0.07220837598426774),
    ("t", "sf", (2.0, 3.0), 0.0696629842794216),
    ("t", "logsf", (2.0, 3.0), -2.6640861743156115),
    ("t", "ppf", (0.975, 3.0), 3.1824463052837086),
    ("t", "isf", (0.01, 3.0), 4.5407028585681335),
    ("chi2", "pdf", (4.0, 3.0), 0.1079819330263761),
    ("chi2", "logpdf", (4.0, 3.0), -2.2257913526447273),
    ("chi2", "cdf", (4.0, 3.0), 0.7385358700508894),
    ("chi2", "logcdf", (4.0, 3.0), -0.303085606692779),
    ("chi2", "sf", (4.0, 3.0), 0.2614641299491106),
    ("chi2", "logsf", (4.0, 3.0), -1.3414581752525645),
    ("chi2", "ppf", (0.975, 3.0), 9.348403604496147),
    ("chi2", "isf", (0.01, 3.0), 11.344866730144371),
    ("f", "pdf", (4.2, 2.0, 97.0), 0.016390439828836856),
    ("f", "logpdf", (4.2, 2.0, 97.0), -4.1110570513920175),
    ("f", "cdf", (4.2, 2.0, 97.0), 0.9821901818767071),
    ("f", "logcdf", (4.2, 2.0, 97.0), -0.01797032147999059),
    ("f", "sf", (4.2, 2.0, 97.0), 0.017809818123292832),
    ("f", "logsf", (4.2, 2.0, 97.0), -4.028005393788138),
    ("f", "ppf", (0.975, 2.0, 97.0), 3.8327917620793728),
    ("f", "isf", (0.01, 2.0, 97.0), 4.830892534541942),
]
"""(family, kind, arguments, mpmath's answer at 50 digits)."""


def test_known_covers_the_32() -> None:
    """Four families, eight kinds each, once."""
    assert {(family, kind) for family, kind, _, _ in KNOWN} == {
        (family, kind)
        for family in ("norm", "t", "chi2", "f")
        for kind in ("pdf", "logpdf", "cdf", "logcdf", "sf", "logsf", "ppf", "isf")
    }
    assert len(KNOWN) == 32


@pytest.mark.parametrize(
    ("family", "kind", "arguments", "expected"),
    KNOWN,
    ids=[f"{family}_{kind}" for family, kind, _, _ in KNOWN],
)
def test_each_function_answers_its_known_value(
    family: str, kind: str, arguments: tuple[float, ...], expected: float
) -> None:
    """sqlearn_<family>_<kind> answers mpmath's value within 1e-12 relative."""
    placeholders = ", ".join("?" for _ in arguments)
    row = (
        duckdb.connect()
        .execute(f"SELECT sqlearn_{family}_{kind}({placeholders})", list(arguments))
        .fetchone()
    )
    assert row is not None
    assert row[0] == pytest.approx(expected, rel=1e-12, abs=0)


@pytest.mark.parametrize(
    ("family", "kind", "arguments", "expected"),
    KNOWN,
    ids=[f"{family}_{kind}" for family, kind, _, _ in KNOWN],
)
def test_each_function_answers_a_float_with_the_float64_answer_rounded(
    family: str, kind: str, arguments: tuple[float, ...], expected: float
) -> None:
    """sqlearn_<family>_<kind> with a FLOAT value gives a FLOAT: the float64
    function's answer at the same value, rounded to float (ADR 0087, until a
    float32 kernel is measured faster); the parameters stay DOUBLE."""
    function = f"sqlearn_{family}_{kind}"
    rest = ", ".join("?" for _ in arguments[1:])
    row = (
        duckdb.connect()
        .execute(
            f"SELECT typeof({function}(?::FLOAT, {rest})), "
            f"{function}(?::FLOAT, {rest}), "
            f"{function}(?::FLOAT::DOUBLE, {rest})::FLOAT",
            [arguments[0], *arguments[1:]] * 3,
        )
        .fetchone()
    )
    assert row is not None
    assert row[0] == "FLOAT"
    assert row[1] == row[2]
    assert row[1] == pytest.approx(expected, rel=1e-5, abs=0)


@pytest.mark.parametrize(
    ("value", "typed"),
    [
        ("7::DOUBLE", "DOUBLE"),
        ("7::FLOAT", "FLOAT"),
        ("7::INTEGER", "DOUBLE"),
        ("7::BIGINT", "DOUBLE"),
        ("7::DECIMAL(4, 1)", "DOUBLE"),
    ],
)
def test_the_value_argument_chooses_the_precision(value: str, typed: str) -> None:
    """A FLOAT value binds to the FLOAT overload; an integer or a DECIMAL to
    the DOUBLE one, as a DOUBLE does."""
    row = (
        duckdb.connect()
        .execute(f"SELECT typeof(sqlearn_norm_cdf({value}, 5, 2))")
        .fetchone()
    )
    assert row == (typed,)


def test_a_refusal_raises_invalid_input_with_why_and_fix() -> None:
    """t with no degrees of freedom is refused: DuckDB's InvalidInputException,
    the function's name first, then Why: and a Fix: naming the normal."""
    with pytest.raises(duckdb.InvalidInputException) as refused:
        duckdb.connect().execute("SELECT sqlearn_t_cdf(2, 0)").fetchone()
    text = str(refused.value)
    assert "sqlearn_t_cdf: df is 0" in text
    assert "\nWhy: " in text
    assert "\nFix: " in text
    assert "sqlearn_norm_*" in text


def test_a_refusal_leaves_the_database_usable() -> None:
    """A refusal is the user's error, not DuckDB's internal one: the same
    connection answers the next query."""
    con = duckdb.connect()
    with pytest.raises(duckdb.InvalidInputException):
        con.execute("SELECT sqlearn_norm_ppf(1.5, 0, 1)").fetchone()
    row = con.execute("SELECT sqlearn_norm_cdf(0, 0, 1)").fetchone()
    assert row == (0.5,)


NAN_FUNCTIONS = [
    ("sqlearn_norm_cdf", "x", "'NaN'::DOUBLE, 5, 2"),
    ("sqlearn_norm_cdf", "mean", "7, 'NaN'::DOUBLE, 2"),
    ("sqlearn_norm_ppf", "sd", "0.5, 5, 'NaN'::DOUBLE"),
    ("sqlearn_t_sf", "x", "'NaN'::DOUBLE, 3"),
    ("sqlearn_t_logpdf", "df", "2, 'NaN'::DOUBLE"),
    ("sqlearn_chi2_isf", "p", "'NaN'::DOUBLE, 3"),
    ("sqlearn_f_cdf", "dfd", "4.2, 2, 'NaN'::DOUBLE"),
]
"""(function, the NaN argument's name, the call's arguments)."""


@pytest.mark.parametrize(("function", "argument", "arguments"), NAN_FUNCTIONS)
def test_a_nan_is_refused_by_default_and_answered_under_propagate(
    function: str, argument: str, arguments: str
) -> None:
    """A NaN argument is refused with its Why: and Fix:, and SET sqlearn_nan =
    'propagate' gives NaN back; RESET refuses again."""
    con = duckdb.connect()
    call = f"SELECT {function}({arguments})"
    with pytest.raises(duckdb.InvalidInputException) as refused:
        con.execute(call).fetchone()
    text = str(refused.value)
    assert f"{function}: {argument} is NaN" in text
    assert "\nWhy: a NaN has no probability" in text
    fix = f"\nFix: filter it with WHERE NOT isnan({argument}), or SET sqlearn_nan = "
    assert fix + "'propagate'" in text
    con.execute("SET sqlearn_nan = 'propagate'")
    row = con.execute(call).fetchone()
    assert row is not None
    assert row[0] != row[0]
    con.execute("RESET sqlearn_nan")
    with pytest.raises(duckdb.InvalidInputException):
        con.execute(call).fetchone()


def test_each_connection_answers_by_its_own_setting() -> None:
    """Two connections, one set to propagate and one not."""
    propagating = duckdb.connect()
    propagating.execute("SET sqlearn_nan = 'propagate'")
    refusing = duckdb.connect()
    call = "SELECT sqlearn_norm_cdf('NaN'::DOUBLE, 0, 1)"
    row = propagating.execute(call).fetchone()
    assert row is not None
    assert row[0] != row[0]
    with pytest.raises(duckdb.InvalidInputException):
        refusing.execute(call).fetchone()


def test_a_column_with_one_nan_is_refused_or_answered_row_by_row() -> None:
    """1,000 rows, one NaN: refused by default, NaN for that row alone under
    propagate."""
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE xs AS "
        "SELECT ((i - 499) / 25.0)::DOUBLE AS x FROM range(999) t(i) "
        "UNION ALL SELECT 'NaN'::DOUBLE"
    )
    query = (
        "SELECT count(*), count(*) FILTER (WHERE isnan(r)) "
        "FROM (SELECT sqlearn_norm_cdf(x, 0, 1) AS r FROM xs)"
    )
    with pytest.raises(duckdb.InvalidInputException):
        con.execute(query).fetchone()
    con.execute("SET sqlearn_nan = 'propagate'")
    assert con.execute(query).fetchone() == (1000, 1)


def test_a_setting_other_than_refuse_or_propagate_is_refused() -> None:
    """SET sqlearn_nan = 'maybe' stops at the SET, with Why: and Fix:."""
    con = duckdb.connect()
    with pytest.raises(duckdb.InvalidInputException) as refused:
        con.execute("SET sqlearn_nan = 'maybe'")
    text = str(refused.value)
    assert "sqlearn_nan: 'maybe' is neither 'refuse' nor 'propagate'" in text
    assert "\nWhy: " in text
    assert "\nFix: " in text
