"""The memory budget in the engine's session: the allowance of a hand-over, the
estimate of a fetch and the check before it."""

import warnings

import _duckdb
import duckdb
import pytest

import sqlearn as sq
from sqlearn import _native
from sqlearn.errors import SqlearnError, SqlearnWarning

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


@pytest.fixture(autouse=True)
def _fresh_session():
    """Each test starts and leaves the session at its defaults."""
    engine._reset_session()
    yield
    engine._reset_session()


def relation(sql):
    """Return a relation of the session's connection."""
    return engine._connection().sql(sql)


def estimate(sql, columns, feed, aside=()):
    """Return the estimate of a fetch of `columns` of the query `sql`.

    Only the check is public: it refuses over the allowance, which is half the
    budget on a connection whose limit is above half (Ruling R11). So the
    estimate is the smallest allowance it passes at, found by halving, with a
    passed connection of 1GB that the budget never changes.
    """
    con = duckdb.connect()
    con.execute("SET memory_limit = '1GB'")
    rel = con.sql(sql)
    low, high = 0, 2**40
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # the limit is over half of small budgets
        while low < high:
            middle = (low + high) // 2
            sq.set_config(connection=con, memory=max(middle * 2, 1))
            try:
                engine._memory_check(rel, columns, feed, list(aside))
            except SqlearnError:
                low = middle + 1
            else:
                high = middle
    return low


def test_the_shared_connections_allowance_is_half_the_budget():
    """On sqlearn's own connection DuckDB takes half; the hand-over the rest."""
    sq.set_config(memory="4GB")
    assert engine._memory_allowance() == pytest.approx(2 * 10**9, rel=0.01)


def test_a_passed_connections_allowance_is_the_budget_minus_its_limit():
    """A smaller limit than half the budget leaves the hand-over the rest."""
    con = duckdb.connect()
    con.execute("SET memory_limit = '32MB'")
    sq.set_config(connection=con, memory="64MB")
    assert engine._memory_allowance() == pytest.approx(32 * 10**6, rel=0.05)


def test_a_passed_default_connection_counts_as_half_the_budget():
    """DuckDB's own default limit (80%) counts as half the budget (Ruling R11)."""
    sq.set_config(connection=duckdb.connect(), memory="4GB")
    with pytest.warns(SqlearnWarning, match="memory_limit of about"):
        assert engine._memory_allowance() == 2 * 10**9


def test_a_connection_with_no_limit_counts_as_half():
    """An unlimited `memory_limit` counts as half the budget (Ruling R11)."""
    con = duckdb.connect()
    con.execute("SET memory_limit = '-1'")
    sq.set_config(connection=con, memory="4GB")
    with pytest.warns(SqlearnWarning, match="no memory_limit"):
        assert engine._memory_allowance() == 2 * 10**9


def test_a_passed_connection_above_half_the_budget_warns_once():
    """DuckDB's limit over half the budget: one warning per process, with a fix."""
    con = duckdb.connect()
    con.execute("SET memory_limit = '3GB'")
    sq.set_config(connection=con, memory="4GB")
    with pytest.warns(SqlearnWarning, match=r"memory_limit.*SET memory_limit"):
        engine._memory_allowance()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        engine._memory_allowance()  # once per process: no second warning


def test_the_over_half_warning_is_given_once():
    """A reset lets the warning be given again; until then it is given once."""
    con = duckdb.connect()
    con.execute("SET memory_limit = '3GB'")
    sq.set_config(connection=con, memory="4GB")
    with pytest.warns(SqlearnWarning):
        engine._memory_allowance()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        engine._memory_check(relation("SELECT 1.0 AS a"), ["a"], "numpy")
    engine._reset_session()
    sq.set_config(connection=con, memory="4GB")
    with pytest.warns(SqlearnWarning):
        engine._memory_allowance()


def test_a_passed_connection_within_half_the_budget_does_not_warn():
    """A limit of half the budget or less is DuckDB's share as counted."""
    con = duckdb.connect()
    con.execute("SET memory_limit = '1GB'")
    sq.set_config(connection=con, memory="4GB")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        engine._memory_allowance()


def test_sqlearns_own_connection_never_warns():
    """Its limit is half the budget exactly: nothing to warn about."""
    sq.set_config(memory="4GB")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        engine._memory_allowance()


def test_the_estimate_counts_a_number_twice_over():
    """A number is 8 bytes, counted twice: the fetch's peak holds two copies."""
    sql = "SELECT i::DOUBLE AS a, i AS b FROM range(1000) t(i)"
    assert estimate(sql, ["a", "b"], "pandas") == 1000 * 2 * 16


def test_the_estimate_counts_text_by_its_average_length():
    """A text value is 64 bytes plus its average length, twice; a NULL too."""
    sql = "SELECT * FROM (VALUES ('ab', 1.0), ('abcd', 2.0), (NULL, 3.0)) v(s, a)"
    assert estimate(sql, ["s", "a"], "pandas") == 3 * 2 * (64 + 3) + 3 * 16


def test_a_nested_column_is_counted_as_its_text():
    """A list, struct or blob is 64 bytes plus its text's length, twice; never 8."""
    sql = "SELECT [1, 2, 3] AS l, {'q': 10} AS st, 'ab'::BLOB AS bl FROM range(10)"
    # [1, 2, 3] is 9 characters, {'q': 10} is 9, the blob 'ab' is 2.
    assert estimate(sql, ["l"], "pandas") == 10 * 2 * (64 + 9)
    assert estimate(sql, ["st"], "pandas") == 10 * 2 * (64 + 9)
    assert estimate(sql, ["bl"], "pandas") == 10 * 2 * (64 + 2)


def test_the_estimate_of_no_columns_or_no_rows_is_zero():
    """Nothing to hand over is nothing to hold."""
    sql = "SELECT 'x' AS s, 1.0 AS a WHERE false"
    assert estimate(sql, ["s", "a"], "numpy") == 0
    assert estimate(sql, [], "numpy") == 0


def test_the_estimate_counts_a_numpy_feature_once_and_a_target_with_a_mask_byte():
    """The matrix holds a feature once, 8 bytes, NULL or not; a column set aside
    is counted twice with a mask byte, and its rows' numbers are 8 bytes each."""
    sql = "SELECT * FROM (VALUES (1.0, 1.0), (NULL, 2.0), (3.0, 3.0)) v(a, b)"
    for feed in ("numpy", "stream"):
        assert estimate(sql, ["a", "b"], feed) == 3 * 8 * 2
        assert estimate(sql, ["a"], feed, aside=["b"]) == 3 * (8 + 16 + 1 + 8)
    assert estimate(sql, ["a", "b"], "arrow") == 3 * 16 * 2
    assert estimate(sql, ["a"], "arrow", aside=["b"]) == 3 * 16 * 2
    thousand = "SELECT i::DOUBLE AS a, i AS b FROM range(1000) t(i)"
    assert estimate(thousand, ["a", "b"], "numpy") == 1000 * 2 * 8


def test_a_column_is_found_ignoring_case():
    """DuckDB reads `A` as `a`, so the check does too."""
    sql = "SELECT 1.0 AS a, 2.0 AS b"
    assert estimate(sql, ["A"], "numpy", aside=["B"]) == 8 + 16 + 1 + 8


def test_a_column_set_aside_the_data_lacks_is_refused():
    """A target the relation does not hold is the user's error."""
    with pytest.raises(SqlearnError, match="'nope' is not in the data"):
        engine._memory_check(relation("SELECT 1.0 AS a"), ["a"], "numpy", ["nope"])


def test_a_fetch_over_the_allowance_is_refused_before_it_is_made():
    """The refusal names both sizes and the fixes: swapping is never the fallback."""
    sq.set_config(memory="30MB")
    rel = relation("SELECT i::DOUBLE AS a FROM range(1000000) t(i)")
    with pytest.raises(
        SqlearnError,
        match=r"about 16 MB.*memory it may use is 15 MB.*"
        r"larger budget.*fewer columns",
    ) as caught:
        engine._memory_check(rel, ["a"], "pandas")
    assert "smaller SET memory_limit" not in str(caught.value)


def test_a_refusal_on_a_passed_connection_names_its_limit_as_a_fix():
    """A connection the user passed can have its `memory_limit` lowered."""
    con = duckdb.connect()
    con.execute("SET memory_limit = '1GB'")
    sq.set_config(connection=con, memory="30MB")
    rel = con.sql("SELECT i::DOUBLE AS a FROM range(1000000) t(i)")
    with (
        pytest.warns(SqlearnWarning, match="memory_limit of about"),
        pytest.raises(SqlearnError, match="smaller SET memory_limit on the connection"),
    ):
        engine._memory_check(rel, ["a"], "pandas")


def test_a_column_the_data_lacks_is_refused():
    """A fetch of a column the relation does not hold is the user's error."""
    with pytest.raises(SqlearnError, match="'nope' is not in the data"):
        engine._memory_check(relation("SELECT 1.0 AS a"), ["nope"], "pandas")
