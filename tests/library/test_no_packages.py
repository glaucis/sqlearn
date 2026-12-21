"""sqlearn requires no package: DuckDB is inside it, and numpy, pandas,
Polars and pyarrow are the user's, for the forms made with them (ADR 0104)."""

from tests.library._contract import (
    finishes_within,
    fresh_session,  # noqa: F401 - autouse fixture
)

# Run before sqlearn is imported: each of the four fails to import, as where
# it is not installed.
BLOCK = """
import sys
OTHERS = ("numpy", "pandas", "polars", "pyarrow")
for other in OTHERS:
    sys.modules[other] = None
for other in OTHERS:
    try:
        __import__(other)
    except ImportError:
        pass
    else:
        raise AssertionError(f"{other} is not blocked")
"""


def test_sqlearn_needs_no_other_package(tmp_path):
    """With numpy, pandas, Polars and pyarrow blocked, sqlearn is imported,
    each built step learns and applies, and a Parquet file is written; none
    of the four was imported on the way."""
    path = (tmp_path / "out.parquet").as_posix()
    finishes_within(
        f"PATH = {path!r}\n"
        """
con.execute(
    "CREATE TABLE t AS SELECT * FROM (VALUES "
    "(0, 1.0::DOUBLE, 'b'), (1, NULL, 'a'), (2, 3.0, 'b')) v(i, x, city)"
)
filled = sq.impute(cols=["x"]).learn("t").apply("t").order("i")
assert filled.fetchall() == [(0, 1.0, "b"), (1, 2.0, "a"), (2, 3.0, "b")]
con.execute("CREATE TABLE two AS SELECT i, x FROM t WHERE x IS NOT NULL")
scaled = sq.scale.standard(cols=["x"]).learn("two").apply("two").order("i")
assert scaled.fetchall() == [(0, -1.0), (2, 1.0)]
encoder = sq.encode.onehot(cols=["city"]).learn("t")
encoded = encoder.apply("t").order("i")
assert encoded.columns == ["i", "x", "city_a", "city_b"], encoded.columns
assert encoded.fetchall() == [(0, 1.0, 0, 1), (1, None, 1, 0), (2, 3.0, 0, 1)]
encoder.apply("t", out=sq.out.parquet(PATH))
written = con.sql(f"SELECT city_a, city_b FROM read_parquet('{PATH}') ORDER BY i")
assert written.fetchall() == [(0, 1), (1, 0), (0, 1)]
used = [
    name
    for name, module in sys.modules.items()
    if name.partition(".")[0] in OTHERS and module is not None
]
assert used == [], used
""",
        60,
        before=BLOCK,
    )
