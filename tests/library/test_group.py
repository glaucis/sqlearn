"""What the step groups share, through `sqlearn._group`: reading the columns a
method was given, refusing a setting given by position, printing its call."""

import typing

import pytest

import sqlearn as sq
from sqlearn._group import (
    Group,
    Unset,
    call_repr,
    column_names,
    columns_arg,
    refuse_positionals,
    refuse_setting_beside_dict,
)
from sqlearn.errors import InternalError, SqlearnError


def test_columns_arg_forms():
    """Names, a list, a tuple or nothing each give the documented value."""
    assert columns_arg((), None, allow_dict=False) is None
    assert columns_arg(("a",), None, allow_dict=False) == "a"
    assert columns_arg(("a", "b"), None, allow_dict=False) == ["a", "b"]
    assert columns_arg((["a", "b"],), None, allow_dict=False) == ["a", "b"]
    assert columns_arg((("a", "b"),), None, allow_dict=False) == ["a", "b"]


def test_columns_arg_gives_a_new_list_for_a_list():
    """A list given is copied, so the step cannot change the user's list."""
    names = ["a", "b"]
    assert columns_arg((names,), None, allow_dict=False) is not names


def test_columns_arg_takes_the_cols_keyword_as_it_is():
    """`cols=` alone is passed through, a selector included."""
    assert columns_arg((), ["b"], allow_dict=False) == ["b"]
    assert columns_arg((), None, allow_dict=True) is None
    numeric = sq.cols.numeric()
    assert columns_arg((), numeric, allow_dict=False) is numeric
    assert columns_arg((numeric,), None, allow_dict=False) is numeric


def test_columns_arg_refuses_names_and_cols_together():
    """Names and `cols=` together are refused, in the old words."""
    with pytest.raises(SqlearnError) as raised:
        columns_arg(("a",), ["b"], allow_dict=False)
    assert str(raised.value) == (
        "got the columns ('a',) and also cols=['b']. "
        "Why: they say the same thing twice. "
        "Fix: give the columns one way, either by name or as cols=."
    )
    assert not isinstance(raised.value, InternalError)


def test_columns_arg_dict():
    """A dict is returned when allowed and refused otherwise, in the old words."""
    chosen = {"a": 1}
    assert columns_arg((chosen,), None, allow_dict=True) is chosen
    with pytest.raises(SqlearnError) as raised:
        columns_arg((chosen,), None, allow_dict=False)
    assert str(raised.value) == (
        "got a dict {'a': 1}, which this method does not take. "
        "Why: only methods with a setting per column read a dict. "
        "Fix: give column names, a list of names or cols=."
    )


def test_columns_arg_is_keyword_only_in_allow_dict():
    """`allow_dict` is given by name, as before."""
    with pytest.raises(TypeError):
        typing.cast("typing.Any", columns_arg)((), None, False)


def test_refuse_positionals_lets_names_selectors_and_dicts_pass():
    """A name, a list of names, a selector and a dict are not settings."""
    refuse_positionals(("a", ["b", "c"], ("d",)), "sq.decompose.pca", "n_components")
    refuse_positionals((sq.cols.numeric(),), "sq.decompose.pca", "n_components")
    refuse_positionals(({"a": 1},), "sq.decompose.pca", "n_components")
    refuse_positionals((), "sq.decompose.pca", "n_components")


def test_refuse_positionals_names_a_number_as_a_keyword():
    """A number given by position is refused, its keyword shown with it."""
    with pytest.raises(SqlearnError) as raised:
        refuse_positionals(("a", 20), "sq.select.percentile", "percentile")
    assert str(raised.value) == (
        "sq.select.percentile got 20 as a positional. "
        "Why: a positional is a column name, one list of names or a column "
        "selector, so a setting there is not a setting. "
        "Fix: give a setting by name, as percentile=20, and each column by its name."
    )
    with pytest.raises(SqlearnError, match=r"as n_components=0\.5,"):
        refuse_positionals((0.5,), "sq.decompose.pca", "n_components")


@pytest.mark.parametrize("value", [True, None, [1, 2], ("a", 1), b"a", 3j])
def test_refuse_positionals_hides_what_is_no_number(value):
    """A bool or any other value is refused, its keyword shown as `...`."""
    with pytest.raises(SqlearnError) as raised:
        refuse_positionals((value,), "sq.scale.minmax", "feature_range")
    message = str(raised.value)
    assert message.startswith(f"sq.scale.minmax got {value!r} as a positional.")
    assert "as feature_range=..., and" in message


def test_refuse_positionals_never_prints_a_selector_it_accepts():
    """A selector doubled thirty times prints in no time or memory: accepted
    means never printed."""
    chosen = sq.cols("a")
    for _ in range(30):
        chosen = chosen | chosen
    refuse_positionals((chosen,), "sq.decompose.pca", "n_components")
    columns_arg((chosen,), None, allow_dict=False)


def test_column_names():
    """Names and sequences of names read as a list; anything else as None."""
    assert column_names("a") == ["a"]
    assert column_names(["a", "b"]) == ["a", "b"]
    assert column_names(("a",)) == ["a"]
    assert column_names([]) == []
    assert column_names(sq.cols.numeric()) is None
    assert column_names([1, 2]) is None
    assert column_names(["a", 1]) is None
    assert column_names(None) is None
    assert column_names({"a": 1}) is None


def test_call_repr():
    """A call prints as the shortest call that rebuilds the step."""
    assert call_repr("sq.impute.constant", 0, cols=["a"]) == (
        "sq.impute.constant(0, cols=['a'])"
    )
    assert call_repr("sq.impute.median", cols="age") == "sq.impute.median(cols='age')"
    assert call_repr("sq.scale.minmax") == "sq.scale.minmax()"
    assert call_repr("sq.f", 1, "x", a=None, b=2) == "sq.f(1, 'x', a=None, b=2)"


class _LoneSurrogate:
    """A value whose repr holds a lone surrogate, which UTF-8 cannot hold."""

    def __repr__(self) -> str:
        return "\ud800"


def test_call_repr_shows_a_lone_surrogate_escaped():
    """A step's repr never raises: a value whose repr holds a lone surrogate
    prints as Python does (backslashreplace), a keyword's name too."""
    odd = _LoneSurrogate()
    assert call_repr("sq.f", odd, k=odd, **{"\ud801": 1}) == (
        "sq.f(\\ud800, k=\\ud800, \\ud801=1)"
    )


def test_refuse_positionals_shows_a_lone_surrogate_escaped():
    """The refusal names the value as Python prints it, not a second error
    about its text."""
    with pytest.raises(SqlearnError) as raised:
        refuse_positionals((_LoneSurrogate(),), "sq.scale.minmax", "feature_range")
    assert str(raised.value).startswith("sq.scale.minmax got \\ud800 as a positional.")


def test_unset_is_the_text_but_not_the_same_object():
    """An `Unset` reads as the text it holds; only `is` tells it from that text."""
    median = Unset("median")
    assert isinstance(median, str)
    assert median == "median"
    assert median is not "median"  # noqa: F632  (identity is the point)


def test_a_setting_beside_a_dict_is_refused_unless_it_is_the_default():
    """The default left alone passes; the same text given is refused."""
    default = Unset("median")
    refuse_setting_beside_dict("sq.impute", "value", {"a": 0}, default, default)
    with pytest.raises(SqlearnError) as raised:
        refuse_setting_beside_dict("sq.impute", "value", {"a": 0}, "median", default)
    assert str(raised.value) == (
        "sq.impute got the dict {'a': 0} and value='median'. "
        "Why: the dict gives each column its value. "
        "Fix: leave value= out, or put the value in the dict."
    )


def test_group_repr_and_dir():
    """A group prints as `sq.<name>` and lists its shortcuts."""

    class Scale(Group):
        def standard(self):
            """A shortcut."""

    group = Scale("scale")
    assert repr(group) == "sq.scale"
    assert "standard" in dir(group)
    assert not any(n.startswith("_") for n in dir(group))
