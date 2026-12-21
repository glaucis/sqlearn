"""The step contract's columns and schema under every input (#126, group
D): what `cols` selects, the input's types, names and edge values, dynamic
steps making no column or very many, and the data to apply drifting from
the data learned on. Each case ends in the step-by-step answer, a refusal
naming the step and its position, or the user's own interrupt (#126's
rule).
"""

import math
import subprocess

import duckdb
import pytest

import sqlearn as sq
from tests.library._contract import (
    Row,
    assert_refused,
    assert_same_rows,
    assert_step_by_step,
    by_hand,
    engine,
    finishes_within,
    fresh_session,  # noqa: F401 - autouse fixture
    make,
    relation,
)

SQL = duckdb.SQLExpression


def table() -> str:
    """Write a table of two numbers and a city, and return its name."""
    return make(
        "d",
        "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE, 'oslo'), "
        "(3.0, 30.0, 'rome')) v(a, b, city)",
    )


class Top(sq.Step):
    """Learn each column's largest value and subtract it."""

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top."""
        return x - learned.top


class Seen(sq.Step):
    """Learns how many values each column holds and passes it through: a
    reader of any column of any type."""

    def to_learn(self, x):
        """The count."""
        return {"n": sq.agg.count(x)}

    def to_apply(self, x, learned):
        """The column unchanged."""
        return x


@pytest.mark.parametrize(
    "cols",
    [[], sq.cols.string()],
    ids=["an empty list", "a selector matching no column"],
)
def test_cols_selecting_nothing_passes_every_column_through(cols):
    """`cols` selecting no column: the step reads nothing, every column
    passes through, a later step learns on them. ASSUMPTION: no column
    selected is no refusal. Break: read an empty list as every column."""
    source = make("n", "SELECT 1.0::DOUBLE AS a, 2.0::DOUBLE AS b")
    chain = assert_step_by_step(lambda: [Top(cols=cols), Seen()], source)
    assert relation(engine.chain_apply(chain, source)).fetchall() == [(1.0, 2.0)]


def test_cols_naming_one_column_twice_reads_it_once():
    """`cols=["a", "a"]`: `a` is read and applied once. ASSUMPTION: a name
    given twice is one column. Break: apply the step twice: `a` less its
    top twice."""
    source = table()
    chain = assert_step_by_step(lambda: [Top(cols=["a", "a"]), Seen()], source)
    assert chain[0].learned.top == {"a": 3.0}
    assert relation(engine.chain_apply(chain, source)).fetchall() == [
        (-2.0, 10.0, "oslo"),
        (0.0, 30.0, "rome"),
    ]


def test_cols_naming_a_column_in_another_case_reads_it():
    """`cols=["A"]` over a column `a`: found as DuckDB finds a column,
    whatever its case, the step-by-step answer. Break: compare names
    exactly: `A` is refused as missing."""
    source = table()
    chain = assert_step_by_step(lambda: [Top(cols=["A"]), Seen()], source)
    assert chain[0].learned.top == {"a": 3.0}


def test_cols_naming_a_column_a_dynamic_step_makes_reads_it():
    """`cols=["city_oslo"]` after a one-hot encoder that makes it: the step
    waits for the encoder's run and reads its output, the step-by-step
    answer. Break: resolve `cols` before the encoder runs: the column is
    refused as missing."""
    source = table()
    assert_step_by_step(
        lambda: [sq.encode.onehot("city"), Top(cols=["city_oslo"]), Seen()], source
    )


def test_cols_naming_a_column_a_dynamic_step_never_makes_is_refused():
    """`cols=["city_paris"]` after an encoder that learned no Paris: refused,
    naming the step, its position and the column. Break: skip a name that
    is not there."""
    assert_refused(
        lambda: engine.chain_learn(
            [sq.encode.onehot("city"), Top(cols=["city_paris"])], table()
        ),
        step="step",
        position=2,
        says="city_paris",
    )


class Drop(sq.Step):
    """Drops each column it reads (`to_apply` gives no output)."""

    def to_apply(self, x, learned):
        """No output."""
        return {}


def test_cols_naming_a_column_an_earlier_step_dropped_is_refused():
    """`cols=["a"]` after a step that dropped `a`: refused, naming the step,
    its position and the column. Break: read `a` from the input."""
    assert_refused(
        lambda: engine.chain_learn([Drop(cols=["a"]), Top(cols=["a"])], table()),
        step="step",
        position=2,
        says="'a'",
    )


# DuckDB's types, one column each, read by a step that learns a count and
# passes the column through: the step-by-step answer for every type.
TYPES = {
    "BOOLEAN": "true",
    "TINYINT": "1::TINYINT",
    "SMALLINT": "1::SMALLINT",
    "INTEGER": "1::INTEGER",
    "BIGINT": "1::BIGINT",
    "HUGEINT": "1::HUGEINT",
    "UTINYINT": "1::UTINYINT",
    "USMALLINT": "1::USMALLINT",
    "UINTEGER": "1::UINTEGER",
    "UBIGINT": "1::UBIGINT",
    "UHUGEINT": "1::UHUGEINT",
    "BIGNUM (VARINT)": "123::BIGNUM",
    "FLOAT": "1.5::FLOAT",
    "DOUBLE": "1.5::DOUBLE",
    "DECIMAL(38,10)": "1.5::DECIMAL(38,10)",
    "VARCHAR": "'x'",
    "BLOB": "'\\x00'::BLOB",
    "DATE": "DATE '2020-01-02'",
    "TIME": "TIME '12:00:00'",
    "TIMETZ": "TIMETZ '12:00:00+01'",
    "TIMESTAMP": "TIMESTAMP '2020-01-02 03:04:05'",
    "TIMESTAMP_S": "'2020-01-02 03:04:05'::TIMESTAMP_S",
    "TIMESTAMP_MS": "'2020-01-02 03:04:05.123'::TIMESTAMP_MS",
    "TIMESTAMP_NS": "'2020-01-02 03:04:05.123456789'::TIMESTAMP_NS",
    "TIMESTAMPTZ": "TIMESTAMPTZ '2020-01-02 03:04:05+00'",
    "INTERVAL": "INTERVAL 3 DAY",
    "UUID": "'12345678-1234-5678-1234-567812345678'::UUID",
    "ENUM": "'b'::ENUM('a', 'b')",
    "BIT": "'101'::BIT",
    "LIST": "[1, 2]",
    "ARRAY": "[1, 2]::INTEGER[2]",
    "nested LIST": "[[1], [2, 3]]",
    "STRUCT": "{'a': 1, 'b': [2]}",
    "MAP": "MAP {'k': [1]}",
    "UNION": "union_value(n := 1)::UNION(n INTEGER, s VARCHAR)",
}


def test_every_duckdb_type_passes_step_by_step():
    """A column of each of DuckDB's types, nested ones included, read by a
    user's step that learns on it and by a later one: the step-by-step
    answer, every type kept. Break: cast every column to its text."""
    source = make(
        "typed",
        "SELECT "
        + ", ".join(f'{sql} AS "{name}"' for name, sql in TYPES.items())
        + " FROM range(2)",
    )
    chain = assert_step_by_step(lambda: [Seen(), Seen()], source)
    out = relation(engine.chain_apply(chain, source))
    assert out.types == engine._connection().sql(f"SELECT * FROM {source}").types


@pytest.mark.parametrize(
    "name",
    ["it's", "a b", "é\U0001f600", 'say "x"', "select", "a.b"],
    ids=["quote", "space", "unicode", "double quote", "reserved word", "dot"],
)
def test_a_column_of_any_name_learns_step_by_step(name):
    """A column named with a quote, a space, unicode, a double quote, a
    reserved word or a dot: learned and applied under its own name, the
    step-by-step answer. Break: write names into SQL text unquoted."""
    quoted = name.replace('"', '""')
    source = make("named", f'SELECT 1.0::DOUBLE AS "{quoted}", 3.0::DOUBLE AS other')
    chain = assert_step_by_step(lambda: [Top(), Seen()], source)
    assert relation(engine.chain_apply(chain, source)).columns == [name, "other"]


# Each edge, its data, and what `Top` (x less its largest present value,
# NaN read as missing by `sq.agg`) learns and gives.
EDGES: dict[str, tuple[str, float | None, list[Row]]] = {
    "one row": ("SELECT 1.0::DOUBLE AS a", 1.0, [(0.0,)]),
    "all NULL": ("SELECT NULL::DOUBLE AS a FROM range(3)", None, [(None,)] * 3),
    "all NaN": ("SELECT 'nan'::DOUBLE AS a FROM range(3)", None, [(None,)] * 3),
    "the infinities": (
        "SELECT * FROM (VALUES ('inf'::DOUBLE), ('-inf'), (1.0)) v(a)",
        math.inf,
        [(math.nan,), (-math.inf,), (-math.inf,)],
    ),
    "-0.0": (
        "SELECT * FROM (VALUES ('-0.0'::DOUBLE), (-1.0)) v(a)",
        -0.0,
        [(0.0,), (-1.0,)],
    ),
}


@pytest.mark.parametrize("name", list(EDGES))
def test_edge_values_learn_step_by_step(name):
    """One row, every value NULL or NaN, the infinities, -0.0: a user's
    step learns its top and applies the step-by-step answer, each learned
    value and row as written here (NaN read as missing by `sq.agg`: an all
    NaN column learns no top). Break: let NaN through `max`: the all-NaN
    top is NaN and its rows NaN, not None."""
    sql, top, rows = EDGES[name]
    source = make("edge", sql)
    chain = assert_step_by_step(lambda: [Top(), Seen()], source)
    learned = chain[0].learned.top["a"]
    if top is None:
        assert learned is None
    else:
        assert learned == top
        assert math.copysign(1.0, learned) == math.copysign(1.0, top)
    assert_same_rows(relation(engine.chain_apply(chain, source)).fetchall(), rows)


def test_zero_rows_are_refused_naming_the_step():
    """No rows: nothing to learn; refused, naming the first step that
    learns and its position. Break: learn NULLs from no rows."""
    source = make("none", "SELECT 1.0::DOUBLE AS a WHERE false")
    assert_refused(
        lambda: engine.chain_learn([Top()], source),
        step="step",
        position=1,
        says="no rows",
    )


class Flags(sq.Step):
    """Dynamic: one 0/1 column a non-missing value of the column, named by
    it; none for a column every value of which is missing."""

    dynamic = True
    creates = "INTEGER"

    def to_learn(self, x):
        """The present values, in order."""
        return {
            "present": SQL(
                f"list(DISTINCT {x} ORDER BY {x}) FILTER (WHERE {x} IS NOT NULL)"
            )
        }

    def to_apply(self, x, learned):
        """`<column>_<value>`, 1 where the column holds it."""
        return {
            str(value): (x == sq.fn.const(value)).cast("INTEGER")
            for value in learned.present or []
        }


def test_a_dynamic_step_making_no_column_lets_later_selectors_find_none():
    """A dynamic step over an all-NULL column makes no column; a later step
    whose selector waits for its group (`sq.cols.numeric()`) finds only the
    columns that are there, the step-by-step answer. ASSUMPTION: an empty
    group is no refusal. Break: refuse a selector that finds nothing it
    waited for."""
    source = make(
        "blank", "SELECT 1.0::DOUBLE AS a, NULL::VARCHAR AS city FROM range(2)"
    )
    chain = assert_step_by_step(
        lambda: [Flags(cols=["city"]), Top(cols=sq.cols.numeric()), Seen()], source
    )
    assert relation(engine.chain_apply(chain, source)).columns == ["a"]


def test_a_dynamic_step_making_500_columns_learns_step_by_step():
    """An encoder over 500 categories makes 500 columns, all read by a
    later scaler: the step-by-step answer (about 3 s here; 10,000 waits on
    #127, below). Break: resolve the scaler's columns before the encoder
    runs: it scales none of them."""
    source = make(
        "many",
        "SELECT 'c' || (i % 500)::VARCHAR AS c, i::DOUBLE AS x FROM range(1000) t(i)",
    )
    chain = assert_step_by_step(
        lambda: [sq.encode.onehot("c"), sq.scale.standard()], source
    )
    assert len(relation(engine.chain_apply(chain, source)).columns) == 501


def test_500_input_columns_learn_step_by_step():
    """500 input columns, each learned by a user's step and a scaler: the
    step-by-step answer (about 4 s here; 10,000 waits on #127, below).
    Break: learn each column in its own statement: 500 reads of the
    data."""
    source = make(
        "wide",
        "SELECT "
        + ", ".join(f"{i}.0 + r AS c{i}" for i in range(500))
        + " FROM (SELECT range::DOUBLE AS r FROM range(3))",
    )
    assert_step_by_step(lambda: [Top(), sq.scale.standard()], source)


WIDE = {
    "10,000 input columns": """
con.execute(
    "CREATE TABLE w AS SELECT "
    + ", ".join(f"{i}.0 + r AS c{i}" for i in range(10_000))
    + " FROM (SELECT range::DOUBLE AS r FROM range(3))"
)
sq.scale.standard().learn("w")
""",
    "a dynamic step making 10,000 columns": """
con.execute(
    "CREATE TABLE m AS SELECT 'c' || i::VARCHAR AS c, i::DOUBLE AS x "
    "FROM range(10000) t(i)"
)
chain = [sq.encode.onehot("c"), sq.scale.standard()]
engine.chain_learn(chain, "m")
assert len(engine.chain_apply(chain, "m").columns) == 10_001
""",
}


@pytest.mark.slow
@pytest.mark.xfail(
    strict=True,
    raises=subprocess.TimeoutExpired,
    reason="#127: learning over many columns is quadratic in DuckDB's binder",
)
@pytest.mark.parametrize("name", list(WIDE))
def test_ten_thousand_columns_learn_within_two_minutes(name):
    """10,000 input columns, or a dynamic step making 10,000 columns read
    by a later scaler, learn within 120 s, in a child process. Waits on
    #127 (about 4 minutes on the Mac today)."""
    finishes_within(WIDE[name], 120)


def drifted(sql: str) -> str:
    """Write the data to apply, drifted from `table()`, and return its
    name."""
    return make("e", sql)


def test_data_to_apply_with_an_extra_column_passes_it_through():
    """An extra column at apply passes through unchanged, after the others,
    as each step alone does. Break: refuse a column not learned on."""
    source = table()
    target = drifted(
        "SELECT 1.0::DOUBLE AS a, 2.0::DOUBLE AS b, 'oslo' AS city, 9 AS extra"
    )
    chain = [Top(cols=["a"]), Seen()]
    engine.chain_learn(chain, source)
    out = relation(engine.chain_apply(chain, target))
    assert out.columns == ["a", "b", "city", "extra"]
    assert out.fetchall() == [(-2.0, 2.0, "oslo", 9)]


def test_data_to_apply_missing_a_column_learned_on_is_refused():
    """A column learned on missing at apply: refused, naming the step, its
    position and the column. Break: pass the other columns through."""
    source = table()
    target = drifted("SELECT 1.0::DOUBLE AS a, 'oslo' AS city")
    chain = [Top(cols=["a", "b"]), Seen()]
    engine.chain_learn(chain, source)
    assert_refused(
        lambda: engine.chain_apply(chain, target), step="step", position=1, says="'b'"
    )


def test_data_to_apply_with_columns_reordered_applies_by_name():
    """Columns in another order at apply: each applied by its name, in the
    data's order, as each step alone does. Break: apply by position."""
    source = table()
    target = drifted("SELECT 'oslo' AS city, 20.0::DOUBLE AS b, 1.0::DOUBLE AS a")
    chain = [Top(cols=["a", "b"]), Seen()]
    engine.chain_learn(chain, source)
    out = relation(engine.chain_apply(chain, target))
    assert out.columns == ["city", "b", "a"]
    assert out.fetchall() == [("oslo", -10.0, -2.0)]


def test_data_to_apply_with_a_column_retyped_to_text_is_refused():
    """`a` as text at apply, learned as DOUBLE: refused, naming the step and
    its position. Break: let DuckDB's binder error through."""
    source = table()
    target = drifted("SELECT 'one' AS a, 2.0::DOUBLE AS b, 'oslo' AS city")
    chain = [Top(cols=["a"]), Seen()]
    engine.chain_learn(chain, source)
    assert_refused(lambda: engine.chain_apply(chain, target), step="step", position=1)


def test_data_to_apply_with_a_new_category_gives_it_no_column():
    """A category the encoder never learned, at apply: no column of its
    own, every learned category's column 0, as the encoder alone gives.
    Break: add a column for it: the columns differ from those learned."""
    source = table()
    target = drifted("SELECT 1.0::DOUBLE AS a, 2.0::DOUBLE AS b, 'paris' AS city")
    chain = [sq.encode.onehot("city"), Seen()]
    engine.chain_learn(chain, source)
    out = relation(engine.chain_apply(chain, target))
    assert out.columns == ["a", "b", "city_oslo", "city_rome"]
    assert out.fetchall() == [(1.0, 2.0, 0, 0)]


def test_data_to_apply_holding_a_column_named_as_a_steps_output_is_refused():
    """The data to apply already holds `city_oslo`, the name of a column the
    encoder made when it learned: refused at apply, naming the encoder, its
    position and the column (#128, the controller's ruling, Tomas's to
    overrule). Break: let the naming rule number the encoder's output
    `city_oslo_2`: the later step reads the data's column (4, not 0),
    silently."""
    source = table()
    target = drifted(
        "SELECT 1.0::DOUBLE AS a, 2.0::DOUBLE AS b, 'oslo' AS city, "
        "5.0::DOUBLE AS city_oslo"
    )
    chain = [sq.encode.onehot("city"), Top(cols=["city_oslo"])]
    engine.chain_learn(chain, source)
    error = assert_refused(
        lambda: engine.chain_apply(chain, target), step="onehot", position=1
    )
    assert str(error) == (
        "the data to apply holds 'city_oslo', a column onehot (step 1) creates. "
        "Why: onehot named its output 'city_oslo' when it learned and keeps that "
        "name, so the data's own column of that name would stand where the output "
        "should, and a later step, or your code, would read one for the other. "
        "Fix: rename or drop the column 'city_oslo' of the data before apply."
    )
    # The encoder alone, and a user's step, are refused alike.
    alone = sq.encode.onehot("city").learn(source)
    assert_refused(lambda: alone.apply(target), step="onehot", position=1)
    labelled = type(
        "Labelled",
        (sq.Step,),
        {"to_apply": lambda self, x: {"t": x * 2.0}},
    )(cols=["a"])
    labelled.learn(source)
    assert_refused(
        lambda: labelled.apply(drifted_again("SELECT 1.0::DOUBLE AS a, 7 AS a_t")),
        step="step",
        position=1,
        says="'a_t'",
    )


def drifted_again(sql: str) -> str:
    """Write a second table to apply to, and return its name."""
    return make("e2", sql)


def test_a_clash_met_at_learn_too_is_no_refusal():
    """Data holding `city_oslo` at learn and at apply: the encoder's output
    was `city_oslo_2` both times, so nothing changed between them and the
    step-by-step answer stands. Break: refuse any numbered output."""
    source = make(
        "both",
        "SELECT * FROM (VALUES ('oslo', 5.0::DOUBLE), ('rome', 6.0)) "
        "v(city, city_oslo)",
    )
    chain = assert_step_by_step(lambda: [sq.encode.onehot("city"), Seen()], source)
    assert "city_oslo_2" in relation(engine.chain_apply(chain, source)).columns


def test_data_to_apply_with_a_column_widened_applies_its_tree():
    """`a` as INTEGER at apply, learned as DOUBLE: the learned tree binds
    and applies, as the step alone does (Task 5's ruling, kept). Break:
    refuse any type but the one learned on."""
    source = table()
    target = drifted("SELECT 1::INTEGER AS a, 2.0::DOUBLE AS b, 'oslo' AS city")
    chain = [Top(cols=["a"]), Seen()]
    engine.chain_learn(chain, source)
    alone, _ = by_hand([Top(cols=["a"])], source)
    expected = relation(alone[0].apply(target)).fetchall()
    assert relation(engine.chain_apply(chain, target)).fetchall() == expected


class Doubled(sq.Step):
    """Learns nothing; adds `<column>_c`, the column doubled, beside each
    column it reads."""

    def to_apply(self, x, learned):
        """`<column>_c`."""
        return {"": x, "c": x * 2.0}


def test_a_step_applied_to_its_columns_reordered_keeps_its_names():
    """A user's step learned on `(a, b)`, applied on `(b, a)`: each output
    keeps the name it learned, matched by what it stands for, not by
    place; no refusal. Break: compare learn's and apply's names by
    position: "holds 'a_c'"."""
    source = make("ab", "SELECT 1.0::DOUBLE AS a, 2.0::DOUBLE AS b")
    target = make("reordered", "SELECT 20.0::DOUBLE AS b, 10.0::DOUBLE AS a")
    step = Doubled().learn(source)
    out = relation(step.apply(target))
    assert out.columns == ["b", "b_c", "a", "a_c"]
    assert out.fetchall() == [(20.0, 40.0, 10.0, 20.0)]


def test_an_encoder_applied_to_its_columns_reordered_keeps_its_names():
    """`onehot(["c1", "c2"])` learned on `(c1, c2)`, applied on `(c2, c1)`:
    each category column keeps its learned name. Break: compare by
    position: "holds 'c1_x'"."""
    source = make("cc", "SELECT 'x' AS c1, 'y' AS c2")
    target = make("cr", "SELECT 'y' AS c2, 'x' AS c1")
    encoder = sq.encode.onehot(["c1", "c2"]).learn(source)
    out = relation(encoder.apply(target))
    assert sorted(out.columns) == ["c1_x", "c2_y"]
    row = dict(zip(out.columns, out.fetchall()[0], strict=True))
    assert row == {"c1_x": 1, "c2_y": 1}


def test_an_output_numbered_at_learn_keeps_its_learned_name_at_apply():
    """Learned on data holding `city_oslo`, the encoder's output took
    `city_oslo_2`; applied to data without `city_oslo`, it keeps
    `city_oslo_2` (the name the steps after it learned on). Break: number
    again against the data to apply: `city_oslo`, or a false refusal."""
    source = make(
        "held",
        "SELECT * FROM (VALUES ('oslo', 5.0::DOUBLE), ('rome', 6.0)) "
        "v(city, city_oslo)",
    )
    target = make("plain", "SELECT 'oslo' AS city")
    encoder = sq.encode.onehot("city").learn(source)
    out = relation(encoder.apply(target))
    assert out.columns == ["city_oslo_2", "city_rome"]
    assert out.fetchall() == [(1, 0)]


def test_a_step_named_inside_a_chain_keeps_its_name_applied_alone():
    """A step whose output was numbered by an earlier step's output in the
    chain (`a_c_2`) keeps that name applied alone. Break: number again
    against the data to apply: `a_c`."""
    source = make("one", "SELECT 1.0::DOUBLE AS a")
    first = Doubled(cols=["a"])
    second = Doubled(cols=["a"])
    engine.chain_learn([first, second], source)
    out = relation(second.apply(source))
    assert out.columns == ["a", "a_c_2"]
    assert out.fetchall() == [(1.0, 2.0)]


def test_a_step_applied_to_its_own_created_output_is_refused():
    """`scale.standard(keep=True)` applied to its own output, `(a,
    a_standard)`: the data holds `a_standard`, a column the step creates;
    refused, naming it (#128). Break: number the output `a_standard_2`."""
    source = make("sa", "SELECT * FROM (VALUES (1.0::DOUBLE), (3.0)) v(a)")
    scaler = sq.scale.standard(keep=True).learn(source)
    once = relation(scaler.apply(source))
    once.create("once")
    error = assert_refused(
        lambda: scaler.apply("once"), step="standard", position=1, says="'a_standard'"
    )
    assert str(error).startswith(
        "the data to apply holds 'a_standard', a column standard (step 1) creates."
    )


@pytest.mark.parametrize(
    ("make_step", "rows"),
    [
        # Learned centre 2 and spread 1, applied to its own -1 and 1.
        (lambda: sq.scale.standard("x"), [(-3.0,), (-1.0,)]),
        (lambda: sq.impute.median("x"), [(1.0,), (3.0,), (2.0,)]),
    ],
    ids=["scaler", "imputer"],
)
def test_a_step_replacing_its_column_applies_again_to_its_own_output(make_step, rows):
    """A step whose output is the column itself, under its own name (a
    scaler or an imputer without `keep`), applied to its own output: it
    applies again, as the user asked (the controller's ruling: #128 covers
    created columns only). Break: refuse data holding a column the step
    writes back."""
    if rows[0] == (-3.0,):
        source = make("x2", "SELECT * FROM (VALUES (1.0::DOUBLE), (3.0)) v(x)")
    else:
        source = make("x3", "SELECT * FROM (VALUES (1.0::DOUBLE), (3.0), (NULL)) v(x)")
    step = make_step().learn(source)
    relation(step.apply(source)).create("applied")
    assert relation(step.apply("applied")).fetchall() == rows


class CaseLabels(sq.Step):
    """Learns nothing; two outputs whose names clash but for case."""

    def to_apply(self, x, learned):
        """`<column>_z` and `<column>_Z`."""
        return {"z": x + 1.0, "Z": x + 2.0}


def test_a_step_never_learned_names_its_outputs_as_a_learned_one():
    """Outputs clashing but for case are numbered by the naming rule's
    order (place, then label: `Z` keeps its name, `z` takes `_2`), in the
    order `to_apply` gave them, whether the step applies
    never learned, learned, or in a chain. Break: number them in the order
    `to_apply` gave them when the step was never learned: `a_z`, `a_Z_2`."""
    source = make("one", "SELECT 1.0::DOUBLE AS a")
    never = relation(CaseLabels().apply(source))
    learned = relation(CaseLabels().learn(source).apply(source))
    assert never.columns == learned.columns == ["a_z_2", "a_Z"]
    assert never.fetchall() == learned.fetchall() == [(2.0, 3.0)]


def test_a_held_column_in_another_case_is_named_as_the_data_spells_it():
    """Data to apply holding `CITY_OSLO`, the encoder's learned `city_oslo`
    but for case: refused naming the data's own column, and the learned
    name beside it. Break: name the learned spelling alone, a column the
    data does not hold."""
    source = table()
    target = drifted("SELECT 'oslo' AS city, 5.0::DOUBLE AS \"CITY_OSLO\"")
    encoder = sq.encode.onehot("city").learn(source)
    error = assert_refused(lambda: encoder.apply(target), step="onehot", position=1)
    assert str(error).startswith(
        "the data to apply holds 'CITY_OSLO', named as 'city_oslo', a column onehot "
        "(step 1) creates."
    )
    assert "rename or drop the column 'CITY_OSLO'" in str(error)
