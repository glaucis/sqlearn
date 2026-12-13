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
