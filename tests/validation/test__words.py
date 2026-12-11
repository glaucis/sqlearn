"""Tests of how a command's words are read (``validation._words``)."""

import contextlib

import pytest
from hypothesis import given
from hypothesis import strategies as st

from validation import _words

TYPES = ("python", "engine", "sql", "mutate")


def read(*words, task="test"):
    """Read `words` as the task ``test``'s."""
    return _words.read(task, words, TYPES)


@pytest.mark.parametrize(
    ("typed", "places", "types", "depth"),
    [
        ("local python engine", ["local"], ["python", "engine"], "fast"),
        ("local mutate deep", ["local"], ["mutate"], "deep"),
        ("local all sweep", ["local"], list(TYPES), "sweep"),
        ("local python fast", ["local"], ["python"], "fast"),
        ("linux arm64 all", ["linux-arm64"], list(TYPES), "fast"),
        ("linux sql", ["linux-x64", "linux-arm64"], ["sql"], "fast"),
        ("macos sql", ["macos-arm64"], ["sql"], "fast"),
        (
            "everywhere sql deep",
            [
                "macos-arm64",
                "linux-x64",
                "linux-arm64",
                "windows-x64",
                "windows-arm64",
            ],
            ["sql"],
            "deep",
        ),
    ],
)
def test_a_command_is_its_place_its_types_and_its_depth(typed, places, types, depth):
    """The words of a command read as the grammar says."""
    words = read(*typed.split())
    assert list(words.places) == places
    assert list(words.types) == types
    assert words.depth == depth


@pytest.mark.parametrize("typed", ["local engine engine", "local all engine"])
def test_a_type_named_twice_is_run_once(typed):
    """Each piece runs once, in the task's own order."""
    types = read(*typed.split()).types
    assert len(types) == len(set(types))


def test_types_run_in_the_tasks_order_whatever_was_typed():
    """The order typed changes nothing."""
    assert read("local", "engine", "python").types == ("python", "engine")


@pytest.mark.parametrize(
    ("typed", "said"),
    [
        ("", "where"),
        ("python", "python is not a place"),
        ("local", "the types of test"),
        ("local deep", "the types of test"),
        ("local rust", "rust is not a type of test"),
        ("local deep python", "deep is the depth"),
        ("macos x64 all", "macOS has arm64 alone"),
        ("local arm64 all", "arm64 follows a system"),
        ("local python linux", "linux is a place"),
        ("local python flavor=tsan", "Fix: write it before the task"),
    ],
)
def test_a_slip_is_refused_and_says_what_to_type(typed, said):
    """Nothing runs, and the refusal names the slip."""
    with pytest.raises(_words.Refused, match=said):
        read(*typed.split())


@pytest.mark.parametrize("typed", ["local", "local rust"])
def test_a_refusal_over_types_lists_them(typed):
    """What could have been typed is in the message."""
    with pytest.raises(_words.Refused) as refused:
        read(*typed.split())
    assert "python, engine, sql, mutate" in str(refused.value)


def test_an_option_after_the_task_is_shown_where_it_goes():
    """The fix is the command as it should have been typed."""
    with pytest.raises(_words.Refused) as refused:
        read("local", "python", "flavor=tsan")
    assert "just flavor=tsan test local python" in str(refused.value)


PLACES = [["local"], ["macos"], ["macos", "arm64"], ["linux"], ["linux", "x64"]]
PLACES += [["linux", "arm64"], ["windows"], ["windows", "x64"], ["everywhere"]]
PLACES += [["linux-vm"], ["windows-vm"]]


@given(
    st.sampled_from(PLACES),
    st.lists(st.sampled_from([*TYPES, "all"]), min_size=1),
    st.sampled_from([*_words.DEPTHS, None]),
)
def test_every_command_the_grammar_allows_reads_back(place, chosen, depth):
    """Any place, any types in any order, any depth or none."""
    words = read(*place, *chosen, *([depth] if depth else []))
    wanted = set(TYPES) if "all" in chosen else set(chosen)
    assert set(words.types) == wanted
    assert words.depth == (depth or "fast")
    assert all(p.startswith(place[0]) for p in words.places) or place == ["everywhere"]


SLIPS = st.sampled_from(
    [*TYPES, *_words.DEPTHS, *_words.RESERVED, "rust", "", "--all", "a=b", "é"]
)


@given(st.lists(SLIPS, max_size=6))
def test_any_words_are_read_or_refused(words):
    """No list of words does anything else."""
    with contextlib.suppress(_words.Refused):
        found = read(*words)
        assert found.types
        assert set(found.types) <= set(TYPES)
        assert found.depth in _words.DEPTHS


@given(st.lists(SLIPS, max_size=4))
def test_the_words_of_verify_are_read_or_refused(words):
    """``verify`` takes a place and a depth, and no type."""
    with contextlib.suppress(_words.Refused):
        assert _words.read("verify", words, None).types == ()


def test_verify_takes_no_type():
    """``verify`` always means everything."""
    assert _words.read("verify", ["local", "deep"], None).depth == "deep"
    assert _words.read("verify", ["local"], None).depth == "fast"
    with pytest.raises(_words.Refused, match="verify takes no type"):
        _words.read("verify", ["local", "python"], None)


def test_a_reserved_word_is_no_type():
    """A type named as a place or a depth would make a command mean two things."""
    for word in ("fast", "deep", "sweep", "all", "linux", "x64", "local", "everywhere"):
        with pytest.raises(ValueError, match=word):
            _words.read("test", ["local", "all"], ("python", word))


DEFAULTS = {"dry": "no", "flavor": "dev", "python": "3.12"}


def test_an_option_is_read_from_its_variable():
    """``just flavor=tsan ...`` sets SQ_FLAVOR, read back as the option."""
    found = _words.options({"SQ_FLAVOR": "tsan"}, DEFAULTS)
    assert found == {"dry": "no", "flavor": "tsan", "python": "3.12"}


def test_an_option_not_given_is_its_default():
    """And an old name left empty, as the justfile exports it, is none."""
    assert _words.options({"SQ_PRESET": ""}, DEFAULTS)["flavor"] == "dev"


def test_preset_is_refused_with_its_new_name():
    """``preset=`` became ``flavor=`` (Bazel's configs): typed, it says so."""
    with pytest.raises(_words.Refused) as refused:
        _words.options({"SQ_PRESET": "tsan"}, DEFAULTS)
    assert "Fix: just flavor=tsan" in str(refused.value)


@pytest.mark.parametrize(
    ("depth", "tier"), [("fast", "change"), ("deep", "full"), ("sweep", "full")]
)
def test_a_depth_on_github_is_a_tier_of_bazel(depth, tier):
    """fast takes the by-change tier; deep and sweep the full tier, every
    row afresh (part 7b's ruling 15)."""
    assert _words.TIERS[depth] == tier


def test_every_depth_has_its_tier():
    """No depth reaches GitHub without one."""
    assert set(_words.TIERS) == set(_words.DEPTHS)
