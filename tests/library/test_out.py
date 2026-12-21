"""The output kinds of ``apply(data, out=None)`` and the files of ``sq.out``
(spec §4.5 of docs/specs/archived/native-engine-g3-steps.md, ADR 0023, ADR 0100).

None hands back DuckDB's lazy relation; a name converts it by DuckDB's own
conversions; ``sq.out.parquet(path)`` and its kin have DuckDB write a file
with ``COPY ... TO``, built in C++ as DuckDB's statement tree, and hand back
the path.
"""

import gc
import importlib.util
import json
import pathlib
import sys

import _duckdb
import duckdb
import numpy as np
import pandas as pd
import pytest

import sqlearn as sq
from sqlearn import _native
from sqlearn.errors import SqlearnError, StepError

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


@pytest.fixture(autouse=True)
def _fresh_session():
    """Each test starts and leaves the session at its defaults."""
    engine._reset_session()
    yield
    engine._reset_session()


def plus_one() -> sq.Step:
    """Return a step that adds one to each column, learning nothing."""
    return sq.Step(to_apply=lambda x: x + 1)


def data() -> dict[str, np.ndarray]:
    """Return two rows, a number and a text, held in memory."""
    return {"a": np.array([1, 2]), "b": np.array(["x", "it's"])}


def numbers() -> dict[str, np.ndarray]:
    """Return two rows of one number column, held in memory."""
    return {"a": np.array([1, 2])}


def installed(*modules: str) -> bool:
    """Return whether every module named is installed."""
    return all(importlib.util.find_spec(module) is not None for module in modules)


def read_back(path: str, reader: str) -> list[tuple[object, ...]]:
    """Return the rows a DuckDB reader reads from a file, on a new connection."""
    con = duckdb.connect()
    try:
        rows = con.execute(f"SELECT * FROM {reader}($path)", {"path": path}).fetchall()
        return [tuple(row) for row in rows]
    finally:
        con.close()


def test_none_hands_back_the_lazy_relation():
    """No output kind is DuckDB's lazy relation, not yet run."""
    result = plus_one().apply(numbers())
    assert isinstance(result, duckdb.DuckDBPyRelation)
    assert result.fetchall() == [(2,), (3,)]


def test_pandas_is_a_frame():
    """``"pandas"`` is DuckDB's own conversion to a pandas DataFrame."""
    frame = plus_one().apply(numbers(), out="pandas")
    assert isinstance(frame, pd.DataFrame)
    assert frame["a"].tolist() == [2, 3]


def test_numpy_is_a_dict_of_arrays():
    """``"numpy"`` is a dict of column name to array."""
    arrays = plus_one().apply(numbers(), out="numpy")
    assert isinstance(arrays, dict)
    assert list(arrays) == ["a"]
    assert arrays["a"].tolist() == [2, 3]


def test_arrow_is_a_table_or_refused_without_pyarrow():
    """``"arrow"`` is a pyarrow Table where pyarrow is installed; elsewhere
    (Windows on arm64 has no wheel) it says what to install."""
    if not installed("pyarrow"):
        with pytest.raises(SqlearnError, match=r"uv add pyarrow"):
            plus_one().apply(numbers(), out="arrow")
        return
    import pyarrow as pa

    table = plus_one().apply(numbers(), out="arrow")
    assert isinstance(table, pa.Table)
    assert table.column("a").to_pylist() == [2, 3]


def test_polars_is_a_frame_or_refused_without_its_libraries():
    """``"polars"`` is a Polars DataFrame, which DuckDB makes through pyarrow;
    without either it says what to install."""
    if not installed("polars", "pyarrow"):
        with pytest.raises(SqlearnError, match=r"uv add (polars|pyarrow)"):
            plus_one().apply(numbers(), out="polars")
        return
    import polars as pl

    frame = plus_one().apply(numbers(), out="polars")
    assert isinstance(frame, pl.DataFrame)
    assert frame["a"].to_list() == [2, 3]


@pytest.mark.parametrize(
    ("out", "module"),
    [
        ("pandas", "pandas"),
        ("polars", "polars"),
        ("polars", "pyarrow"),
        ("numpy", "numpy"),
        ("arrow", "pyarrow"),
    ],
)
def test_a_missing_library_is_refused_with_its_fix(monkeypatch, out, module):
    """A library not installed (here, its import made to fail) is refused
    with the old message: what it needs, and how to install it."""
    monkeypatch.setitem(sys.modules, module, None)
    with pytest.raises(SqlearnError) as caught:
        plus_one().apply(numbers(), out=out)
    message = str(caught.value)
    assert f"out={out!r} needs {module}, which is not installed." in message
    assert f"Fix: install it (uv add {module}), or choose another output." in message


@pytest.mark.parametrize(
    ("make", "reader"),
    [
        (sq.out.parquet, "read_parquet"),
        (sq.out.csv, "read_csv"),
        (sq.out.json, "read_json"),
    ],
)
def test_a_file_is_written_by_duckdb_and_its_path_returned(tmp_path, make, reader):
    """Each file output has DuckDB write the rows and hands back the path;
    the file reads back as the rows applied."""
    path = str(tmp_path / "prepared.out")
    assert plus_one().apply(numbers(), out=make(path)) == path
    assert read_back(path, reader) == [(2,), (3,)]


def test_a_csv_file_has_a_header(tmp_path):
    """A CSV file starts with a header row of the column names."""
    path = tmp_path / "prepared.csv"
    sq.Step().apply(data(), out=sq.out.csv(path))
    assert path.read_text(encoding="utf-8").splitlines() == ["a,b", "1,x", "2,it's"]


def test_a_json_file_holds_one_object_a_line(tmp_path):
    """A JSON file holds one object a line, not one array."""
    path = tmp_path / "prepared.json"
    sq.Step().apply(data(), out=sq.out.json(path))
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [
        {"a": 1, "b": "x"},
        {"a": 2, "b": "it's"},
    ]


def test_a_path_with_a_quote_and_a_space(tmp_path):
    """A path holding a quote and a space is written where it names: the
    path is DuckDB's tree's string, never joined into SQL text."""
    path = tmp_path / "it's here.parquet"
    assert sq.Step().apply(data(), out=sq.out.parquet(path)) == str(path)
    assert path.is_file()
    assert read_back(str(path), "read_parquet") == [(1, "x"), (2, "it's")]


def test_the_sessions_default_out_is_used(tmp_path):
    """``out=None`` takes the session's default, ``sq.set_config(out=...)``:
    a name, or a file."""
    sq.set_config(out="numpy")
    assert sq.get_config().out == "numpy"
    arrays = plus_one().apply(numbers())
    assert isinstance(arrays, dict)
    assert arrays["a"].tolist() == [2, 3]
    path = str(tmp_path / "default.parquet")
    sq.set_config(out=sq.out.parquet(path))
    assert plus_one().apply(numbers()) == path
    assert read_back(path, "read_parquet") == [(2,), (3,)]
    sq.set_config(out=None)
    assert isinstance(plus_one().apply(numbers()), duckdb.DuckDBPyRelation)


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


def test_a_file_output_binds_its_query_once(tmp_path):
    """Writing a file runs the apply query once, as the tree of its
    ``COPY ... TO`` (logged with no text), never printed or prepared first.
    Break: check the query as a relation's is before writing: a tree and
    its text are logged beside the write."""
    path = str(tmp_path / "once.parquet")
    messages = logged(lambda: plus_one().apply(numbers(), out=sq.out.parquet(path)))
    applies = [m for m in messages if m == "" or m.startswith("WITH ")]
    assert applies == [""], messages
    assert read_back(path, "read_parquet") == [(2,), (3,)]


def test_a_step_duckdb_refuses_is_named_when_writing_a_file(tmp_path):
    """A step whose SQL DuckDB refuses is named as when no file is written,
    and no file is left. Break: report the write's error as the file's."""
    bad = sq.Step(to_apply=lambda x: duckdb.FunctionExpression("no_such_function", x))
    path = tmp_path / "bad.parquet"
    with pytest.raises(StepError) as raised:
        bad.apply(numbers(), out=sq.out.parquet(path))
    assert (raised.value.step, raised.value.position) == ("step", 1)
    assert str(raised.value).startswith(
        "step (step 1) builds SQL that DuckDB refuses. Why: DuckDB says: Catalog "
        "Error: Scalar Function with name no_such_function does not exist!"
    )
    assert not path.exists()


def test_a_file_in_a_missing_folder_is_refused_naming_the_path(tmp_path):
    """A folder that does not exist fails the write, naming the path.
    Break: run the steps' diagnosis and report nothing when it finds none."""
    path = str(tmp_path / "missing" / "out.parquet")
    with pytest.raises(SqlearnError) as raised:
        plus_one().apply(numbers(), out=sq.out.parquet(path))
    assert not isinstance(raised.value, StepError)
    assert str(raised.value).startswith(
        f"DuckDB could not write the file '{path}'. Why: "
    )
    assert str(raised.value).endswith(
        "Fix: check that its folder exists and can be written, or choose another path."
    )


@pytest.mark.parametrize("out", ["excel", "Pandas", "", 3])
def test_an_unknown_out_is_refused(out):
    """An output kind not listed is refused, naming the ones accepted."""
    with pytest.raises(SqlearnError) as caught:
        plus_one().apply(numbers(), out=out)
    message = str(caught.value)
    assert f"out={out!r} is not an output kind." in message
    assert (
        "Pass one of 'pandas', 'polars', 'numpy', 'arrow', an output such as "
        "sq.out.parquet(path), or None for a lazy relation." in message
    )


def test_an_unknown_default_out_is_refused_when_applied():
    """The session keeps its default as given; an unknown one is refused
    when a step applies."""
    sq.set_config(out="excel")
    with pytest.raises(SqlearnError, match=r"out='excel' is not an output kind"):
        plus_one().apply(numbers())


def test_an_output_names_its_path_and_format():
    """An output prints, compares and hashes by its path and format; a
    path-like is kept as its text."""
    out = sq.out.parquet(pathlib.Path("prepared.parquet"))
    assert repr(out) == "Output(path='prepared.parquet', format='parquet')"
    assert (out.path, out.format) == ("prepared.parquet", "parquet")
    assert out == sq.out.parquet("prepared.parquet")
    assert out != sq.out.csv("prepared.parquet")
    assert hash(out) == hash(sq.out.parquet("prepared.parquet"))
    assert sq.out.csv("a.csv").format == "csv"
    assert sq.out.json("a.json").format == "json"
    with pytest.raises(AttributeError):
        out.path = "other.parquet"  # ty: ignore[invalid-assignment]


def test_a_path_that_is_not_text_is_refused():
    """A path is a str or a path-like; anything else is a TypeError."""
    with pytest.raises(TypeError, match=r"path"):
        sq.out.parquet(3)  # ty: ignore[invalid-argument-type]


def test_out_holds_the_three_files():
    """``sq.out`` holds parquet, csv and json, the one spelling of each
    (no ``sq.out_parquet``, no ``sq.Output``)."""
    assert sq.out.__all__ == ["csv", "json", "parquet"]
    assert not hasattr(sq, "out_parquet")
    assert not hasattr(sq, "Output")


def test_no_output_outlives_its_last_reference(tmp_path):
    """Every `Output` is freed when Python drops it, the session's default
    included once it is set back: nanobind's leak report has none of
    sqlearn's types to report."""
    gc.collect()
    before = engine._live_outputs()
    made = [sq.out.csv(f"{n}.csv") for n in range(100)]
    assert engine._live_outputs() >= before + 100
    sq.set_config(out=sq.out.parquet(tmp_path / "default.parquet"))
    plus_one().apply(numbers())
    del made
    sq.set_config(out=None)
    gc.collect()
    assert engine._live_outputs() == before
