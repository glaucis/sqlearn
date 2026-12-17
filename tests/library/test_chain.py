"""The private chain runner, ``chain_learn`` and ``chain_apply`` (spec §4.4 of
docs/specs/native-engine-g3-steps.md): a list of steps learned in runs, its
runs and passes reported, and applied as one query; `learn` and `apply` of a
step alone are a chain of one.
"""

import _duckdb
import duckdb
import pytest

import sqlearn as sq
from sqlearn import _native

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


@pytest.fixture(autouse=True)
def _fresh_session():
    """Each test starts and leaves the session at its defaults."""
    engine._reset_session()
    yield
    engine._reset_session()


def relation(result: object) -> duckdb.DuckDBPyRelation:
    """Return what `apply` handed back with no `out=`: DuckDB's lazy
    relation, as the session's default is."""
    assert isinstance(result, duckdb.DuckDBPyRelation)
    return result


def table() -> str:
    """Write a table with missing values and return its name."""
    engine._connection().execute(
        "CREATE TABLE t AS SELECT * FROM (VALUES (1.0::DOUBLE, 5.0::DOUBLE), "
        "(NULL, 1.0), (2.0, 2.0), (7.0, NULL), (4.0, 9.0)) v(x, y)"
    )
    return "t"


def logged(run) -> list[str]:
    """Return the messages of DuckDB's query log while `run` runs."""
    con = engine._connection()
    con.execute("CALL truncate_duckdb_logs()")
    con.execute("CALL enable_logging('QueryLog')")
    try:
        run()
        return [
            message
            for (message,) in con.sql(
                "SELECT message FROM duckdb_logs WHERE type = 'QueryLog'"
            ).fetchall()
        ]
    finally:
        con.execute("CALL disable_logging()")


def test_a_chain_learns_and_applies_as_its_steps_one_by_one():
    """Imputing the median then scaling, as a chain, learns and applies what
    each step learns alone on the previous one's applied output, written to
    a table. Break: the scaler learns from the raw column: its centre moves."""
    source = table()
    imputer, scaler = sq.impute.median(), sq.scale.standard()
    engine.chain_learn([imputer, scaler], source)

    alone = sq.impute.median().learn(source)
    relation(alone.apply(source)).create("imputed")
    scaled = sq.scale.standard().learn("imputed")
    assert imputer.learned.value == alone.learned.value == {"x": 3.0, "y": 3.5}
    assert scaler.learned.center == scaled.learned.center
    assert scaler.learned.scale == scaled.learned.scale

    chained = relation(engine.chain_apply([imputer, scaler], source))
    by_hand = relation(scaled.apply("imputed"))
    assert chained.columns == by_hand.columns == ["x", "y"]
    assert chained.fetchall() == by_hand.fetchall()


def test_the_chain_reports_its_runs_and_passes():
    """One run for two static steps, each read of the data named with its
    reason. Break: the sort left out of the passes: three, not four."""
    report = engine.chain_learn([sq.impute.median(), sq.scale.standard()], table())
    assert report == {
        "runs": 1,
        "passes": [
            (0, 1, "median", "l01_median", "the learn stage"),
            (0, 1, "median", "l01_median_quantile", "the exact quantiles' sort"),
            (0, 2, "standard", "l02_standard", "the learn stage"),
            (
                0,
                2,
                "standard",
                "l02_standard_var",
                "the standard deviation's second pass",
            ),
        ],
    }


def test_learning_a_step_alone_still_runs_one_query():
    """A step alone, and a chain of two static steps, each learn in one
    query: the learn statement runs as a tree, which has no text; besides it
    only the busy check and the input's bind run, no copy, no second read.
    Break: a chain bound by preparing its stages: each bind logs a query."""
    data = engine._connection().sql(f"SELECT * FROM {table()}")
    for run in (
        lambda: sq.scale.standard().learn(data),
        lambda: engine.chain_learn([sq.scale.standard()], data),
        lambda: engine.chain_learn([sq.impute.median(), sq.scale.standard()], data),
    ):
        messages = logged(run)
        assert messages.count("") == 1, messages
        others = [m for m in messages if m and m != "SELECT 1"]
        assert all(m.startswith('SELECT * FROM "__duckdb_source_') for m in others), (
            messages
        )
        assert len(others) <= 1, messages
