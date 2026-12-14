"""The column selectors, ``sq.cols``, on real DuckDB relations."""

import copy
import gc

import _duckdb
import duckdb
import pytest
from duckdb.sqltypes import BIGINT, DOUBLE, INTEGER, VARCHAR, DuckDBPyType

import sqlearn as sq
from sqlearn import _native
from sqlearn._selectors import Selector, to_selector
from sqlearn.errors import InternalError, SqlearnError

SCHEMA = [("id", INTEGER), ("age", DOUBLE), ("city", VARCHAR), ("income", BIGINT)]

# load binds no private name into sqlearn._native: ask the module.
engine = _native.load(_duckdb.__file__)


def relation(
    sql: str, con: duckdb.DuckDBPyConnection | None = None
) -> duckdb.DuckDBPyRelation:
    """Return the relation a query gives."""
    rel = (con or duckdb.connect()).sql(sql)
    assert rel is not None
    return rel


def schema_of(rel: duckdb.DuckDBPyRelation) -> list[tuple[str, DuckDBPyType]]:
    """Return a relation's (name, type) pairs, as a step reads them."""
    return list(zip(rel.columns, rel.types, strict=True))


def test_numeric_except_id():
    """Selectors combine as in Polars; the result keeps schema order."""
    assert (sq.cols.numeric() - sq.cols("id")).resolve(SCHEMA) == ["age", "income"]


def test_operators():
    """|, & and ~ behave as or, and, not."""
    assert (sq.cols.string() | sq.cols("id")).resolve(SCHEMA) == ["id", "city"]
    assert (~sq.cols.numeric()).resolve(SCHEMA) == ["city"]
    assert (sq.cols.numeric() & sq.cols("age", "city")).resolve(SCHEMA) == ["age"]


def test_may_match_by_type():
    """Planning asks whether a selector could match a not-yet-named column."""
    assert sq.cols.numeric().may_match(INTEGER)
    assert not sq.cols.string().may_match(INTEGER)
    assert sq.cols.string().may_match(VARCHAR)
    assert (~sq.cols.numeric()).may_match(VARCHAR)
    assert not (~sq.cols.numeric()).may_match(DOUBLE)
    assert sq.cols("a").may_match(INTEGER)
    assert (sq.cols.numeric() - sq.cols("id")).may_match(INTEGER)
    assert not (sq.cols.numeric() & sq.cols.string()).may_match(INTEGER)


def test_missing_name_resolves_to_nothing():
    """A name absent from the schema is not an error here."""
    assert sq.cols("nope", "age").resolve(SCHEMA) == ["age"]
    assert sq.cols("nope").resolve(SCHEMA) == []


def test_numeric_kinds():
    """Every integer width, unsigned, float and decimal counts as numeric."""
    rel = relation(
        "SELECT 1::TINYINT a, 1::SMALLINT b, 1::HUGEINT c, 1::UTINYINT d,"
        " 1::UBIGINT e, 1::UHUGEINT f, 1::FLOAT g, 1::DECIMAL(2,1) h,"
        " 1::DECIMAL(38,10) i, 'x' j, true k, [1]::INTEGER[] l,"
        " [1.5]::DECIMAL(2,1)[] m"
    )
    schema = list(zip("abcdefghijklm", rel.types, strict=True))
    assert sq.cols.numeric().resolve(schema) == list("abcdefghi")
    assert sq.cols.string().resolve(schema) == ["j"]


def test_to_selector():
    """Names, one name or a selector all become a selector."""
    assert to_selector(["a"]) == sq.cols("a")
    assert to_selector(("a", "b")) == sq.cols("a", "b")
    assert to_selector("a") == sq.cols("a")
    s = sq.cols.numeric()
    assert to_selector(s) is s


def test_value_equality_and_repr():
    """Selectors compare by value and print deterministically."""
    assert sq.cols.numeric() == sq.cols.numeric()
    assert sq.cols.numeric() != sq.cols.string()
    assert sq.cols.numeric() != "numeric()"
    assert sq.cols.numeric() - sq.cols("id") == sq.cols.numeric() - sq.cols("id")
    assert hash(sq.cols("a")) == hash(sq.cols("a"))
    assert len({sq.cols("a"), sq.cols("a"), sq.cols.numeric()}) == 2
    assert repr(sq.cols("a", "b")) == "cols('a', 'b')"
    assert repr(sq.cols.numeric() - sq.cols("id")) == "(numeric() - cols('id'))"
    assert repr(~sq.cols.string() | sq.cols.numeric()) == "((~string()) | numeric())"


def test_names_print_as_python_repr_prints_them():
    """A name in a repr is quoted as Python's repr quotes it, non-ASCII included."""
    names = ["it's", 'a"b', "a\"b'c", "\\", "\n\t", "Ö", "\xa0", "​", "😀"]
    assert repr(sq.cols(*names)) == f"cols({', '.join(repr(n) for n in names)})"


def test_may_match_through_every_combinator():
    """Planning stays sound through nested |, &, - and ~."""
    num, text, name = sq.cols.numeric(), sq.cols.string(), sq.cols("id")
    assert (num | text).may_match(VARCHAR)
    assert not (~(num | text)).may_match(VARCHAR)
    assert not (~(num & ~text)).may_match(INTEGER)
    assert (~(num & text)).may_match(INTEGER)
    assert not (num - ~text).may_match(INTEGER)
    assert not (~(num - text)).may_match(INTEGER)
    assert (~(num - name)).may_match(INTEGER)
    assert not (num - num).may_match(INTEGER)
    assert (~~num).may_match(INTEGER)
    assert (~(name & num)).may_match(INTEGER)
    assert repr(num & text) == "(numeric() & string())"


def test_non_selector_operands_are_refused():
    """Combining a selector with anything else is a TypeError."""
    for op in (
        lambda a: a | 1,
        lambda a: a & 1,
        lambda a: a - 1,
    ):
        with pytest.raises(TypeError):
            op(sq.cols.numeric())


def test_cols_is_a_callable_group():
    """``sq.cols`` is called with names and has the kinds as methods."""
    assert sq.cols("a").resolve([("a", INTEGER), ("b", INTEGER)]) == ["a"]
    assert sq.cols.numeric().resolve([("a", INTEGER), ("b", VARCHAR)]) == ["a"]
    assert sq.cols.string().resolve([("a", INTEGER), ("b", VARCHAR)]) == ["b"]
    sel = sq.cols.numeric() - sq.cols("id")
    assert sel.resolve([("id", INTEGER), ("x", DOUBLE)]) == ["x"]
    assert repr(sq.cols) == "sq.cols"
    assert isinstance(sq.cols(), Selector)
    assert sq.cols().resolve(SCHEMA) == []


def test_string_selects_enum_columns():
    """An ENUM column is text: string() chooses it beside VARCHAR, not INTEGER."""
    rel = relation("SELECT 'a'::ENUM('a', 'b', 'c') AS e, 'x' AS v, 1 AS n")
    schema = schema_of(rel)
    assert sq.cols.string().resolve(schema) == ["e", "v"]
    assert not sq.cols.string().may_match(INTEGER)
    assert sq.cols.string().may_match(rel.types[0])


def test_string_selects_collated_and_named_text_columns():
    """A collated VARCHAR and a named ENUM type are text; a named INTEGER is numeric."""
    con = duckdb.connect()
    con.sql("CREATE TYPE mood AS ENUM ('a', 'b'); CREATE TYPE num AS INTEGER")
    rel = relation("SELECT 'x' COLLATE NOCASE AS c, 'a'::mood AS m, 1::num AS n", con)
    assert sq.cols.string().resolve(schema_of(rel)) == ["c", "m"]
    assert sq.cols.numeric().resolve(schema_of(rel)) == ["n"]


def test_string_selects_json_and_aliased_text_columns():
    """Text is told by the type's id, as before: JSON (VARCHAR with an alias,
    printed `JSON`) and a user's alias of VARCHAR are text."""
    con = duckdb.connect()
    con.sql("CREATE TYPE label AS VARCHAR")
    rel = relation("SELECT '{}'::JSON AS j, 'x'::label AS l, 1 AS n", con)
    assert str(rel.types[0]) == "JSON"
    assert sq.cols.string().resolve(schema_of(rel)) == ["j", "l"]
    assert sq.cols.string().may_match(rel.types[0])
    assert not (~sq.cols.string()).may_match(rel.types[0])
    assert not sq.cols.numeric().may_match(rel.types[0])


def test_hostile_names_choose_their_exact_column():
    """A keyword, quotes, a dot, non-ASCII and names equal without case each
    choose their own column, and only it."""
    rel = relation(
        'SELECT 1 AS "select", 2 AS """q""", 3 AS "a.b", 4 AS "Ö", 5 AS "ö",'
        ' 6 AS a, 7 AS "A", 8 AS "x y"'
    )
    schema = schema_of(rel)
    assert rel.columns == ["select", '"q"', "a.b", "Ö", "ö", "a", "A", "x y"]
    for name in rel.columns:
        assert sq.cols(name).resolve(schema) == [name]
    assert (sq.cols.numeric() - sq.cols("Ö", "A")).resolve(schema) == [
        "select",
        '"q"',
        "a.b",
        "ö",
        "a",
        "x y",
    ]


def test_selectors_are_values_copied_as_themselves():
    """A selector is immutable: copy and deepcopy give it back, equal."""
    s = sq.cols.numeric() - sq.cols("id")
    assert copy.copy(s) is s
    assert copy.deepcopy(s) == s


def test_a_selector_of_any_depth_works():
    """No limit on depth: a chain of 100,000 combinations resolves, plans,
    compares, hashes, prints and is freed without exhausting the stack."""

    def chain() -> Selector:
        s = sq.cols.numeric()
        for _ in range(100_000):
            s = s | sq.cols("city")
        return s

    deep = chain()
    assert deep.resolve(SCHEMA) == ["id", "age", "city", "income"]
    assert deep.may_match(VARCHAR)
    assert deep == chain()
    assert hash(deep) == hash(chain())
    assert repr(deep).endswith(" | cols('city'))")
    negated = sq.cols.numeric()
    for _ in range(100_001):
        negated = ~negated
    assert negated.resolve(SCHEMA) == ["city"]
    del deep, negated


def test_a_selector_doubled_30_times_shares_its_nodes():
    """`s | s` doubled 30 times resolves, plans, compares and hashes in time
    linear in its distinct nodes, not in its 2**30 leaves."""

    def doubled() -> Selector:
        s = sq.cols.numeric() - sq.cols("id")
        for _ in range(30):
            s = s | s
        return s

    s = doubled()
    assert s.resolve(SCHEMA) == ["age", "income"]
    assert not s.may_match(VARCHAR)
    assert s == doubled()
    assert hash(s) == hash(doubled())
    assert s != (s & s)


def test_a_name_must_be_text():
    """cols, resolve and to_selector refuse a name that is not a str."""
    with pytest.raises(TypeError):
        sq.cols(1)  # ty: ignore[invalid-argument-type]
    with pytest.raises(TypeError):
        sq.cols("a").resolve([(1, INTEGER)])  # ty: ignore[invalid-argument-type]
    with pytest.raises(TypeError):
        to_selector([1])  # ty: ignore[invalid-argument-type]


def test_a_lone_surrogate_in_a_name_is_the_users_mistake():
    """A name Python holds but UTF-8 cannot: the user's error, not the engine's."""
    for make in (
        lambda: sq.cols("\ud800"),
        lambda: to_selector(["a", "\ud800"]),
        lambda: sq.cols("a").resolve([("\ud800", INTEGER)]),
    ):
        with pytest.raises(SqlearnError) as raised:
            make()
        assert not isinstance(raised.value, InternalError)
        assert str(raised.value).startswith(
            "The column name '\\ud800' is not valid text. Why: "
        )


def test_no_selector_outlives_its_last_reference():
    """Every bound selector is freed when Python drops it: nanobind's leak
    report has none of sqlearn's types to report."""
    gc.collect()
    before = engine._live_selectors()
    made = [sq.cols("a") | ~sq.cols.numeric() for _ in range(100)]
    assert engine._live_selectors() >= before + 100
    del made
    gc.collect()
    assert engine._live_selectors() == before
