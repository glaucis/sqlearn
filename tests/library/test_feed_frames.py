"""The private hand-over (#82, G4) as pandas, Polars and Arrow: the features
as DuckDB's own converters make them, text as categories, and the target from
the same run (spec §4.3, §4.6 and §4.7 of
docs/specs/native-engine-g4-hand-overs.md; ADR 0041)."""

import gc
import importlib.util
import sys
import threading

import duckdb
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import sqlearn as sq
from sqlearn.errors import InternalError, SqlearnError
from tests.library._contract import (
    engine,
    finishes_within,
    fresh_session,  # noqa: F401 - autouse fixture
)

# DuckDB makes Polars' and Arrow's forms through pyarrow, which has no Windows
# arm64 wheel: only there are their cases left out, rather than skipped. On
# any other place a missing pyarrow fails them.
FORMS = (
    ("pandas",)
    if sys.platform == "win32" and importlib.util.find_spec("pyarrow") is None
    else ("pandas", "polars", "arrow")
)

each_form = pytest.mark.parametrize("form", FORMS)


def hand_over(form, sql, columns, target=None, **named):
    """Hand the rows of a query on the session's connection over."""
    rows = engine._connection().sql(sql)
    return engine._hand_over(rows, form, columns, target, **named)


def plain(form, values):
    """Return a Series' or a ChunkedArray's values as a list, a missing one as
    None (pandas tells no NaN from it)."""
    if form == "pandas":
        pairs = zip(values, values.isna(), strict=True)
        return [None if missing else value for value, missing in pairs]
    return values.to_list() if form == "polars" else values.to_pylist()


def column(form, x, name):
    """Return a frame's column."""
    return x.column(name) if form == "arrow" else x[name]


def categories(form, x, name):
    """Return the list a text feature's codes point into, having checked that
    it is the form's own type of category."""
    values = column(form, x, name)
    if form == "pandas":
        assert values.dtype == "category", values.dtype
        assert not values.cat.ordered
        return values.cat.categories.tolist()
    if form == "polars":
        import polars as pl

        assert isinstance(values.dtype, pl.Enum), values.dtype
        return values.dtype.categories.to_list()
    import pyarrow as pa

    assert values.type == pa.dictionary(pa.int32(), pa.string()), values.type
    lists = [chunk.dictionary.to_pylist() for chunk in values.chunks]
    assert all(one == lists[0] for one in lists)
    return lists[0] if lists else []


def codes(form, x, name):
    """Return a text feature's codes, None where it is missing."""
    values = column(form, x, name)
    if form == "pandas":
        return [None if code == -1 else code for code in values.cat.codes.tolist()]
    if form == "polars":
        return values.to_physical().to_list()
    return [code for chunk in values.chunks for code in chunk.indices.to_pylist()]


def names_of(form, x):
    """Return a frame's column names."""
    return list(x.column_names if form == "arrow" else x.columns)


def as_forms_type(form, x):
    """Say whether a frame is the form's own."""
    if form == "pandas":
        import pandas as pd

        return type(x) is pd.DataFrame
    if form == "polars":
        import polars as pl

        return type(x) is pl.DataFrame
    import pyarrow as pa

    return type(x) is pa.Table


@each_form
def test_text_arrives_as_the_forms_categories(form):
    """Text is the form's category, its list sorted by code point, whatever
    the locale or UTF-16 would say; a NULL is missing, never a category; the
    columns are those asked for, in the order asked."""
    x, y, lists = hand_over(
        form,
        "SELECT * FROM (VALUES ('é', 1), ('a', 2), (NULL, 3), ('Z', 4), ('😀', 5), "
        "(chr(65535), 6), ('a', 7)) v(c, n)",
        ["n", "c"],
    )
    expected = ["Z", "a", "é", "\uffff", "😀"]
    assert as_forms_type(form, x)
    assert y is None
    assert names_of(form, x) == ["n", "c"]
    assert plain(form, column(form, x, "n")) == [1, 2, 3, 4, 5, 6, 7]
    assert categories(form, x, "c") == expected
    assert codes(form, x, "c") == [2, 1, None, 0, 4, 3, 1]
    assert plain(form, column(form, x, "c")) == [
        "é",
        "a",
        None,
        "Z",
        "😀",
        "\uffff",
        "a",
    ]
    assert lists == {"c": expected}


@each_form
def test_an_enum_keeps_its_declared_values(form):
    """An ENUM's list is its declared values in their order, an unused one
    too; a NULL is missing."""
    engine._connection().execute(
        "CREATE TYPE size AS ENUM ('small', 'large', 'huge', 'empty')"
    )
    x, _, lists = hand_over(
        form,
        "SELECT unnest(['huge', NULL, 'small', 'large', 'huge'])::size AS c",
        ["c"],
    )
    assert categories(form, x, "c") == ["small", "large", "huge", "empty"]
    assert codes(form, x, "c") == [2, None, 0, 1, 2]
    assert lists == {"c": ["small", "large", "huge", "empty"]}


@each_form
def test_known_categories_keep_their_codes(form):
    """The lists passed come first, in their order, and new values follow,
    sorted: a known value keeps its code. The lists passed are not changed,
    and a text feature without one learns its own."""
    known = {"c": ["b", "a"]}
    x, _, lists = hand_over(
        form,
        "SELECT * FROM (VALUES ('a', 'q'), ('b', 'p'), ('d', 'q'), ('c', 'p')) v(c, e)",
        ["c", "e"],
        categories=known,
    )
    assert codes(form, x, "c") == [1, 0, 3, 2]
    assert categories(form, x, "c") == ["b", "a", "c", "d"]
    assert codes(form, x, "e") == [1, 0, 1, 0]
    assert lists == {"c": ["b", "a", "c", "d"], "e": ["p", "q"]}
    assert known == {"c": ["b", "a"]}


@each_form
def test_known_values_the_data_lacks_keep_their_place(form):
    """A list holding values no row has is kept whole, so the few rows of a
    batch, or none, carry the codes of the training rows."""
    known = {"c": ["x", "b", "y", "a"]}
    for rows, expected in (("('a'), (NULL), ('b')", [3, None, 1]), ("('y')", [2])):
        x, _, lists = hand_over(
            form, f"SELECT * FROM (VALUES {rows}) v(c)", ["c"], categories=known
        )
        assert codes(form, x, "c") == expected
        assert categories(form, x, "c") == known["c"]
        assert lists == known
    x, _, lists = hand_over(
        form, "SELECT 'a' AS c FROM range(0)", ["c"], categories=known
    )
    assert codes(form, x, "c") == []
    assert categories(form, x, "c") == known["c"]
    assert lists == known


@each_form
def test_an_enums_values_follow_the_known_list(form):
    """An ENUM met with a list from training keeps the list's codes, whatever
    its own order; of its declared values the list lacks, only those the rows
    hold are added, sorted."""
    engine._connection().execute(
        "CREATE TYPE size AS ENUM ('small', 'large', 'huge', 'tiny', 'empty')"
    )
    x, _, lists = hand_over(
        form,
        "SELECT unnest(['tiny', 'small', NULL, 'large', 'huge'])::size AS c",
        ["c"],
        categories={"c": ["large", "gone", "small"]},
    )
    assert categories(form, x, "c") == ["large", "gone", "small", "huge", "tiny"]
    assert codes(form, x, "c") == [4, 2, None, 0, 3]
    assert lists == {"c": ["large", "gone", "small", "huge", "tiny"]}


@each_form
@pytest.mark.parametrize(
    ("known", "says"),
    [
        (["a", "b", "a"], "'a' twice"),
        (["a", None], "NoneType"),
        ([1], "int"),
        ("ab", "str"),
    ],
    ids=["a repeat", "a NULL", "a number", "no list"],
)
def test_a_known_list_no_hand_over_gave_is_refused_before_it_is_read(form, known, says):
    """A list with a repeat, or with anything but text, would shift codes: it
    is the caller's bug, raised before a row is computed."""
    calls: list[int] = []

    def probe(x: int) -> int:
        calls.append(x)
        return x

    engine._connection().create_function("probe", probe, ["BIGINT"], "BIGINT")
    with pytest.raises(InternalError, match=says):
        hand_over(
            form,
            "SELECT probe(i)::VARCHAR AS c FROM range(3) r(i)",
            ["c"],
            categories={"c": known},
        )
    assert calls == []


@each_form
def test_a_known_name_that_is_no_text_is_refused_as_the_name(form):
    """The name is at fault, not its list, which is one."""
    with pytest.raises(InternalError, match="the name 1 is an int, not a str"):
        hand_over(form, "SELECT 'a' AS c", ["c"], categories={1: ["a"]})


@each_form
def test_the_target_is_the_forms_series(form):
    """The target is the form's own series, under the name the caller gives it
    or its own, and is no feature; a NaN is a value."""
    sql = "SELECT * FROM (VALUES (1, 0.5::DOUBLE), (2, 'nan')) v(a, y)"
    x, y, _ = hand_over(form, sql, ["a"], "y", named="Price")
    assert names_of(form, x) == ["a"]
    if form == "pandas":
        import pandas as pd

        assert type(y) is pd.Series
        assert y.name == "Price"
        assert y.index.equals(x.index)
        assert hand_over(form, sql, ["a"], "y")[1].name == "y"
    elif form == "polars":
        import polars as pl

        assert type(y) is pl.Series
        assert y.name == "Price"
        assert hand_over(form, sql, ["a"], "y")[1].name == "y"
    else:
        import pyarrow as pa

        assert type(y) is pa.ChunkedArray
    first, second = y.to_pylist() if form == "arrow" else y.to_list()
    assert first == 0.5
    assert second != second


@each_form
def test_a_missing_target_is_refused_naming_it(form):
    """A NULL in the target is refused, counted, in numpy's words."""
    with pytest.raises(SqlearnError) as caught:
        hand_over(
            form,
            "SELECT * FROM (VALUES (1, 'nan'::DOUBLE), (2, NULL), (3, NULL)) v(a, y)",
            ["a"],
            "y",
            named="Churned?",
        )
    assert str(caught.value) == (
        "the target 'Churned?' is missing in 2 row(s). Why: a model learns only from "
        "rows whose answer is known. Fix: leave those rows out of the data passed to "
        "train."
    )


@pytest.mark.parametrize(
    ("form", "target"),
    [
        (form, target)
        for form in FORMS
        for target in ("UNION", "STRUCT", "LIST")
        if (form, target) != ("polars", "UNION")  # Polars has no union
    ],
)
def test_a_missing_nested_target_is_refused(form, target):
    """A SQL NULL is counted by SQL, so in a type whose own library knows no
    missing value, as Arrow's union, it is refused all the same."""
    value = {
        "UNION": "union_value(n := i)",
        "STRUCT": "{'n': i}",
        "LIST": "[i]",
    }[target]
    with pytest.raises(SqlearnError, match=r"the target 'y' is missing in 2 row\(s\)"):
        hand_over(
            form,
            f"SELECT i AS a, CASE WHEN i > 1 THEN {value} END AS y FROM range(4) r(i)",
            ["a"],
            "y",
        )


@each_form
def test_columns_of_any_name_are_handed_over(form):
    """Names that need quoting or that a helper column might have, and one
    column as both a feature and the target, asked for in another case."""
    names = [
        'a "b',
        "é",
        "__sqlearn_target",
        "__sqlearn_target_null",
        "__sqlearn_row",
        "__sqlearn_data",
        "x0",
        "x1",
        "target",
        "missing",
        "n\0ul",
        "Y",
    ]
    items = ", ".join(
        f"""'{at}' AS "{name.replace('"', '""')}" """ for at, name in enumerate(names)
    )
    x, y, lists = hand_over(form, f"SELECT {items}", names, "y")
    assert names_of(form, x) == names
    for at, name in enumerate(names):
        assert plain(form, column(form, x, name)) == [str(at)]
        assert lists[name] == [str(at)]
    assert plain(form, y) == [str(len(names) - 1)]


@each_form
def test_a_name_two_columns_fit_is_refused(form):
    """Two columns whose names differ only in case: neither is read for the
    other."""
    with pytest.raises(SqlearnError, match="the name 'A' fits more than one column"):
        hand_over(form, 'SELECT 1 AS a, 2 AS "A" FROM range(2)', ["A"])


@each_form
def test_a_text_column_all_missing(form):
    """No value is no category, and never an error; a list from training is
    kept."""
    sql = "SELECT NULL::VARCHAR AS c, i AS a FROM range(3) r(i)"
    x, _, lists = hand_over(form, sql, ["c", "a"])
    assert categories(form, x, "c") == []
    assert codes(form, x, "c") == [None] * 3
    assert lists == {"c": []}
    x, _, lists = hand_over(form, sql, ["c"], categories={"c": ["k"]})
    assert categories(form, x, "c") == ["k"]
    assert codes(form, x, "c") == [None] * 3
    assert lists == {"c": ["k"]}


@each_form
def test_an_empty_string_is_a_category(form):
    """An empty string is a value beside a NULL, which is none; text holding a
    NUL is told from what stands before it."""
    x, _, lists = hand_over(
        form,
        "SELECT unnest(['', NULL, 'a' || chr(0) || 'c', 'a', 'a' || chr(0) || 'b']) "
        "AS c",
        ["c"],
    )
    assert lists == {"c": ["", "a", "a\0b", "a\0c"]}
    assert codes(form, x, "c") == [0, None, 3, 1, 2]
    assert categories(form, x, "c") == ["", "a", "a\0b", "a\0c"]


@each_form
def test_collated_text_is_text(form):
    """A collated column, JSON, an alias of VARCHAR and an ENUM are text, told
    apart byte for byte, whatever the user's Arrow settings make of them."""
    con = engine._connection()
    con.execute("CREATE TYPE word AS VARCHAR")
    con.execute("CREATE TYPE size AS ENUM ('small', 'large', 'huge')")
    sql = (
        "SELECT unnest(['b', 'B', 'a']) COLLATE NOCASE AS c, "
        "unnest(['[1]', '2', '[1]'])::JSON AS j, unnest(['v', NULL, 'u'])::word AS w, "
        "unnest(['huge', NULL, 'small'])::size AS e, "
        "unnest([7, 8, 9]) AS y, unnest([true, NULL, false]) AS hole"
    )
    for setting in (
        "threads = 1",
        "arrow_lossless_conversion = true",
        "arrow_large_buffer_size = true",
        "arrow_output_version = '1.4'",
        "produce_arrow_string_view = true",
    ):
        con.execute(f"SET {setting}").fetchall()
        x, y, lists = hand_over(
            form, sql, ["c", "j", "w", "e"], "y", categories={"e": ["large", "small"]}
        )
        assert plain(form, y) == [7, 8, 9]
        with pytest.raises(SqlearnError, match="'hole'") as caught:
            hand_over(form, sql, ["c"], "hole")
        assert not isinstance(caught.value, InternalError)
        assert lists == {
            "c": ["B", "a", "b"],
            "j": ["2", "[1]"],
            "w": ["u", "v"],
            "e": ["large", "small", "huge"],
        }
        assert codes(form, x, "e") == [2, None, 1]
        assert categories(form, x, "e") == lists["e"]
        assert codes(form, x, "c") == [2, 0, 1]
        assert codes(form, x, "j") == [1, 0, 1]
        assert codes(form, x, "w") == [1, None, 0]


@pytest.mark.parametrize("form", ["numpy", *FORMS])
def test_a_locked_configuration_hands_over(form):
    """No hand-over changes a setting: with the configuration locked the
    features and the target arrive all the same."""
    engine._connection().execute("SET lock_configuration = true")
    x, y, _ = hand_over(
        form, "SELECT i AS a, 2 * i AS y FROM range(3) r(i)", ["a"], "y"
    )
    if form == "numpy":
        assert x.tolist() == [[0.0], [1.0], [2.0]]
        assert y.tolist() == [0, 2, 4]
    else:
        assert plain(form, column(form, x, "a")) == [0, 1, 2]
        assert plain(form, y) == [0, 2, 4]


@each_form
def test_other_types_arrive_as_duckdb_converts_them(form):
    """What is no text is the relation's own conversion: a date, a time with a
    zone, a list, a DECIMAL, whole numbers with a NULL, a BOOLEAN."""
    rows = engine._connection().sql(
        "SELECT DATE '2020-01-02' + i::INTEGER AS d, "
        "TIMESTAMPTZ '2020-01-02 03:04:05+00' AS z, [i, 2] AS l, "
        "(i / 8)::DECIMAL(9, 3) AS m, "
        "CASE WHEN i > 0 THEN i END AS n, i = 1 AS b FROM range(3) r(i)"
    )
    x, y, lists = engine._hand_over(rows, form, rows.columns, None)
    assert y is None
    assert lists == {}
    if form == "pandas":
        import pandas as pd

        pd.testing.assert_frame_equal(x, rows.df())
    elif form == "polars":
        from polars.testing import assert_frame_equal

        assert_frame_equal(x, rows.pl())
    else:
        assert x.equals(rows.to_arrow_table())


@each_form
@pytest.mark.parametrize("target", [None, "y"])
def test_no_rows_and_no_features(form, target):
    """No rows give an empty frame with its columns and categories; no
    features, a frame without a column, the target whole."""
    x, y, lists = hand_over(
        form, "SELECT 'a' AS c, i AS a, i AS y FROM range(0) r(i)", ["c", "a"], target
    )
    assert names_of(form, x) == ["c", "a"]
    assert codes(form, x, "c") == []
    assert categories(form, x, "c") == []
    assert lists == {"c": []}
    assert (y is None) == (target is None)
    x, y, lists = hand_over(form, "SELECT i AS y FROM range(3) r(i)", [], target)
    assert names_of(form, x) == []
    assert lists == {}
    if target is not None:
        assert plain(form, y) == [0, 1, 2]


@each_form
def test_a_feature_asked_for_twice_is_the_engines_error(form):
    """A frame holds a name once: no caller of ours asks for one twice."""
    with pytest.raises(InternalError, match="asked for the feature 'a' twice"):
        hand_over(form, "SELECT 1 AS a", ["a", "a"])


@each_form
def test_duckdbs_internal_error_while_a_frame_is_made_is_a_bug(form, monkeypatch):
    """DuckDB's internal error while it runs or converts the rows is raised as
    the engine's, in numpy's words; the connection hands over after. No query
    makes DuckDB fail so there: its conversion is made to."""
    import _duckdb

    def fail(self, **_):
        raise duckdb.InternalException("INTERNAL Error: broken\nStack Trace: ...")

    name = "df" if form == "pandas" else "arrow_table"
    with monkeypatch.context() as patched:
        patched.setattr(_duckdb.RelationResult, name, fail)
        with pytest.raises(InternalError) as caught:
            hand_over(form, "SELECT 1 AS a", ["a"])
    message = str(caught.value)
    assert message.startswith(
        "DuckDB failed with an internal error while reading the data for the model"
    )
    assert "DuckDB says: INTERNAL Error: broken\n" in message
    x, _, _ = hand_over(form, "SELECT 1 AS a", ["a"])
    assert plain(form, column(form, x, "a")) == [1]


@each_form
def test_an_error_of_the_library_passes_unchanged(form, monkeypatch):
    """What the user's library raises while it makes categories is raised as
    it is, no lock of sqlearn's held: sqlearn runs inside it, on a thread it
    joins."""
    learned: list[object] = []

    def learn() -> None:
        rows = engine._connection().sql("SELECT 1.0 AS v UNION ALL SELECT 3.0")
        learned.append(sq.scale.standard(["v"]).learn(rows))

    def fail(*_, **__):
        thread = threading.Thread(target=learn, daemon=True)
        thread.start()
        thread.join(timeout=30)
        raise ZeroDivisionError("the library's")

    if form == "pandas":
        import pandas as module

        name = "Categorical"
    elif form == "polars":
        import polars as module

        name = "Enum"
    else:
        import pyarrow as module

        name = "chunked_array"
    with monkeypatch.context() as patched:
        patched.setattr(module, name, fail)
        with pytest.raises(ZeroDivisionError, match="the library's"):
            hand_over(form, "SELECT 'a' AS c", ["c"])
    assert len(learned) == 1


@each_form
def test_a_failed_conversion_keeps_its_reason_while_the_connection_is_busy(
    form, monkeypatch
):
    """The rows' conversion runs out of memory while another thread's query
    has the connection: the refusal is the memory's with its fixes, not that
    the connection is busy, and the other query ends as it would."""
    import _duckdb

    con = engine._connection()
    started, ended = threading.Event(), threading.Event()
    given: list[object] = []

    def hold(x: int) -> int:
        started.set()
        ended.wait(timeout=30)
        return x

    con.create_function("hold", hold, ["BIGINT"], "BIGINT")
    other = threading.Thread(
        target=lambda: given.extend(con.execute("SELECT hold(7)").fetchall()),
        daemon=True,
    )

    def fail(self, **_):
        other.start()
        assert started.wait(timeout=30)
        raise duckdb.OutOfMemoryException("Out of Memory Error: no room")

    name = "df" if form == "pandas" else "arrow_table"
    try:
        with monkeypatch.context() as patched:
            patched.setattr(_duckdb.RelationResult, name, fail)
            with pytest.raises(SqlearnError) as caught:
                hand_over(form, "SELECT 1 AS a", ["a"])
    finally:
        ended.set()
        other.join(timeout=30)
    message = str(caught.value)
    assert message.startswith("DuckDB ran out of memory while reading the data")
    assert "sq.set_config(memory=...)" in message
    assert "DuckDB says: Out of Memory Error: no room" in message
    assert given == [(7,)]


MISSING = """
import sys
calls = []
def probe(x):
    calls.append(x)
    return x
con.create_function("probe", probe, ["BIGINT"], "BIGINT")
rows = con.sql("SELECT probe(i) AS a FROM range(3) r(i)")
sys.modules[MODULE] = None
try:
    __import__(MODULE)
except ModuleNotFoundError:
    pass
else:
    raise AssertionError("not blocked")
try:
    engine._hand_over(rows, FORM, ["a"], None)
except sq.errors.SqlearnError as error:
    said = str(error)
else:
    raise AssertionError("not refused")
assert said.startswith(
    f"feed='{FORM}' needs {MODULE}, which is not installed. Why: "
), said
assert f"Fix: install it (uv add {MODULE}), or choose another feed." in said, said
assert calls == []
"""


@pytest.mark.parametrize(
    ("form", "module"),
    [
        (form, module)
        for form, module in (
            ("pandas", "pandas"),
            ("polars", "polars"),
            ("polars", "pyarrow"),
            ("arrow", "pyarrow"),
        )
        if form in FORMS
    ],
)
def test_a_missing_library_is_named(form, module):
    """A form's library blocked in a child process is refused by name with the
    command that installs it, before a row is computed; Polars needs pyarrow
    too, since DuckDB makes its frames through it."""
    finishes_within(f"FORM = {form!r}\nMODULE = {module!r}\n" + MISSING, 60)


def test_pandas_needs_no_pyarrow():
    """With pyarrow blocked, pandas is handed its frame, text, an ENUM and the
    target in it, the block proven."""
    finishes_within(
        """
import sys
sys.modules["pyarrow"] = None
try:
    import pyarrow
except ModuleNotFoundError:
    pass
else:
    raise AssertionError("not blocked")
con.execute("CREATE TYPE size AS ENUM ('small', 'large')")
rows = con.sql(
    "SELECT c, e::size AS e, y FROM (VALUES ('b', 'large', 1), (NULL, NULL, 2), "
    "('a' || chr(0) || 'c', 'small', 3), ('a' || chr(0) || 'b', 'small', 4)) v(c, e, y)"
)
known = {"c": ["z"]}
x, y, lists = engine._hand_over(rows, "pandas", ["c", "e"], "y", categories=known)
assert lists == {
    "c": ["z", "a\\0b", "a\\0c", "b"], "e": ["small", "large"]
}, lists
assert x["c"].cat.codes.tolist() == [3, -1, 2, 1], x
assert x["e"].cat.codes.tolist() == [1, -1, 0, 0], x
assert y.tolist() == [1, 2, 3, 4], y
""",
        60,
    )


@each_form
def test_data_that_does_not_fit_is_refused_before_it_is_read(form):
    """1,000,000 numbers count twice, 16 MB, over the 15 MB a budget of 30 MB
    leaves: refused with the stream as a way out, no row computed."""
    sq.set_config(memory="30MB")
    calls: list[int] = []

    def probe(x: int) -> int:
        calls.append(x)
        return x

    engine._connection().create_function("probe", probe, ["BIGINT"], "BIGINT")
    with pytest.raises(SqlearnError, match='feed="stream"'):
        hand_over(form, "SELECT probe(i) AS a FROM range(1000000) r(i)", ["a"])
    assert calls == []


@each_form
@pytest.mark.parametrize(
    "setting", ["preserve_insertion_order = false", "default_order = 'DESC'"]
)
def test_the_users_settings_do_not_move_a_row(form, setting):
    """500,000 rows sorted by the query stay in its order, the target and the
    categories beside their rows, whatever the user has set."""
    engine._connection().execute(f"SET {setting}")
    x, y, lists = hand_over(
        form,
        "SELECT i AS a, i AS y, 'v' || (i % 7) AS c FROM range(500000) r(i) "
        "ORDER BY i * 7919 % 500000 ASC",
        ["a", "c"],
        "y",
    )
    a = column(form, x, "a").to_numpy()
    assert len(a) == 500000
    assert (a * 7919 % 500000 == range(500000)).all()
    assert (a == y.to_numpy()).all()
    assert lists == {"c": [f"v{at}" for at in range(7)]}
    assert codes(form, x, "c") == (a % 7).tolist()


@each_form
def test_the_query_runs_once(form):
    """Features and target come from one run: a random number asked for as
    both is the same in every row."""
    x, y, _ = hand_over(form, "SELECT random() AS r FROM range(10000)", ["r"], "r")
    assert (column(form, x, "r").to_numpy() == y.to_numpy()).all()


@each_form
def test_a_frame_outlives_the_relation_and_the_session(form):
    """The frame owns its rows: read after the relation is dropped and the
    session reset."""
    x, y, _ = hand_over(
        form,
        "SELECT i AS a, 'v' || (i % 3) AS c, i AS y FROM range(100000) r(i)",
        ["a", "c"],
        "y",
    )
    engine._reset_session()
    gc.collect()
    assert codes(form, x, "c") == [i % 3 for i in range(100000)]
    assert (y.to_numpy() == column(form, x, "a").to_numpy()).all()


@each_form
def test_a_query_that_fails_is_refused_with_duckdbs_reason(form):
    """A query failing while it runs is refused in numpy's words, and the
    connection hands over after."""
    with pytest.raises(SqlearnError) as caught:
        hand_over(form, "SELECT ('x' || i)::INTEGER AS a FROM range(3) r(i)", ["a"])
    message = str(caught.value)
    assert message.startswith(
        "DuckDB failed while it read the data for the model. Why: Conversion Error: "
        "Could not convert string 'x0' to INT32"
    )
    assert message.endswith(
        "Fix: check the columns asked for, the data, and the query, view or file it "
        "comes from."
    )
    x, _, _ = hand_over(form, "SELECT 1 AS a", ["a"])
    assert plain(form, column(form, x, "a")) == [1]


@each_form
def test_too_little_memory_is_refused_with_the_fixes(form):
    """DuckDB running out of memory while it holds the rows is refused as
    anywhere in the hand-over."""
    con = duckdb.connect()
    for setting in ("memory_limit = '20MB'", "temp_directory = ''", "threads = 1"):
        con.execute(f"SET {setting}")
    sq.set_config(connection=con)
    with pytest.raises(SqlearnError) as caught:
        hand_over(form, "SELECT i AS a FROM range(6000000) r(i) ORDER BY -i", ["a"])
    message = str(caught.value)
    assert message.startswith(
        "DuckDB ran out of memory while reading the data for the model. Why: "
    )
    assert "DuckDB says: Out of Memory Error: " in message
    assert plain(
        form, column(form, hand_over(form, "SELECT 1 AS a", ["a"])[0], "a")
    ) == [1]


CTRL_C = """
import signal
calls = []
def stop(x):
    calls.append(x)
    if len(calls) == 1:
        signal.raise_signal(signal.SIGINT)
    return x
con.create_function("stop", stop, ["BIGINT"], "BIGINT")
con.execute("SET threads = 1")
rows = con.sql(f"SELECT stop(i) AS a, i AS y FROM range({ROWS}) r(i)")
try:
    engine._hand_over(rows, FORM, ["a"], "y")
except KeyboardInterrupt:
    pass
else:
    raise AssertionError("not interrupted")
assert 0 < len(calls) < 1_000_000, len(calls)
x, y, _ = engine._hand_over(con.sql("SELECT 1 AS a, 2 AS y"), FORM, ["a"], "y")
assert y.to_pylist() == [2] if FORM == "arrow" else y.to_list() == [2]
"""


@each_form
@pytest.mark.parametrize("rows", [1, 2_000_000])
def test_a_ctrl_c_leaves_the_connection_usable(form, rows):
    """A Ctrl-C while the rows are read raises KeyboardInterrupt, the query
    stopped early or its last row given, and the connection hands over
    after."""
    finishes_within(f"ROWS = {rows}\nFORM = {form!r}\n" + CTRL_C, 100)


@each_form
def test_two_threads_hand_over_one_after_the_other(form):
    """Two threads on the one connection wait for each other, the conversion
    included: each gets its own rows, its target beside them, every time."""
    con = engine._connection()
    rows = [
        con.sql(
            f"SELECT i AS a, 'v' || (i % 5) AS c, i AS y "
            f"FROM range({start}, {start + 20000}) r(i)"
        )
        for start in (0, 1000000)
    ]
    errors: list[BaseException] = []
    barrier = threading.Barrier(2, timeout=30)

    def work(at: int) -> None:
        try:
            barrier.wait()
            for _ in range(10):
                x, y, _ = engine._hand_over(rows[at], form, ["a", "c"], "y")
                a = column(form, x, "a").to_numpy()
                assert a[0] == at * 1000000
                assert (a == y.to_numpy()).all()
                assert codes(form, x, "c") == (a % 5).tolist()
        except BaseException as error:  # noqa: BLE001 - shown after the join
            errors.append(error)

    # Daemons: one that hangs fails the test and does not keep pytest from ending.
    threads = [threading.Thread(target=work, args=(at,), daemon=True) for at in (0, 1)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads), "a thread hangs"
    assert not errors, errors


# Few letters, so values repeat and meet the known list; astral, NUL and
# characters whose UTF-16 and code point orders differ among them.
WORDS = st.text(alphabet="aB\0é\uffff😀", max_size=3)


@each_form
@settings(deadline=None, database=None, print_blob=True, max_examples=40)
@given(
    values=st.lists(st.none() | WORDS, max_size=12),
    known=st.none() | st.lists(WORDS, unique=True, max_size=6),
)
def test_any_known_value_keeps_its_code(form, values, known):
    """Any values under any known list: each row reads back as DuckDB's value;
    the list is the known one, then the new values sorted by code point."""
    con = engine._connection()
    con.execute("CREATE OR REPLACE TABLE t (place BIGINT, c VARCHAR)")
    if values:
        con.executemany(
            "INSERT INTO t VALUES (?, ?)", [list(row) for row in enumerate(values)]
        )
    x, _, lists = hand_over(
        form,
        "SELECT c FROM t ORDER BY place",
        ["c"],
        categories=None if known is None else {"c": known},
    )
    first = known or []
    new = {value for value in values if value is not None} - set(first)
    expected = first + sorted(new)
    assert lists == {"c": expected}
    assert codes(form, x, "c") == [
        None if value is None else expected.index(value) for value in values
    ]
    assert categories(form, x, "c") == expected
