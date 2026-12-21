"""The step contract's metamorphic properties (#126, "Generated tests"):
five changes to a chain or its data that must change no answer, each over
chains drawn from the grammar of users' steps (`_contract_strategies`),
honest and deterministic ones, mixed with sqlearn's own steps:

1. declaring a step's true kind changes no answer;
2. splitting a chain anywhere and writing the middle to a table changes no
   learned value;
3. renaming the columns consistently renames the answer and changes
   nothing else;
4. inserting a step that returns its column unchanged changes no value;
5. swapping two independent steps changes no value.

A chain the base case refuses is held to a refusal after the change (which
of two faults is named first may move). By change the examples are
derandomized; the full tier draws many new ones from a seed written to the
real stderr first (`seeded`): replay with `SQ_HYPOTHESIS_SEED=<n>`, under
Bazel only through `--test_env=SQ_HYPOTHESIS_SEED=<n>`.
"""

from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import event, given
from hypothesis import strategies as st

from tests.library._contract import (
    engine,
    fresh_session,  # noqa: F401 - autouse fixture
    relation,
)
from tests.library._contract_strategies import (
    COLUMNS,
    NUMBERS,
    ORDINARY,
    Outcome,
    Row,
    Spec,
    alone,
    assert_same_values,
    bounded,
    builtin_specs,
    chained,
    examples,
    make_step,
    rows,
    seeded,
    user_specs,
    write,
)

BY_CHANGE = examples(50, derandomize=True)
FULL = examples(400)

# Honest, deterministic users' steps that never raise: the properties are
# about answers, so the chains are drawn to give one.
# The shape an honest step may not have, and the one it gets instead: not
# deterministic.
HONEST_SHAPE = {"ticking": "shift"}
# The shape mapped before the declaration is made true, so a static
# declaration drawn with `ticking` stays (as `shift`).
_honest = user_specs(lying=False, clean=True, shapes=HONEST_SHAPE).map(
    # Learned names that follow a column's name are not renamed with it.
    lambda spec: replace(
        spec, learns="max" if spec.learns == "per column" else spec.learns
    )
)
_chains = st.lists(st.one_of(_honest, _honest, builtin_specs()), min_size=1, max_size=6)
_data = rows(ORDINARY, min_size=2)


def learned(
    step: Any, rename: Callable[[str], str] = lambda column: column
) -> dict[str, str]:
    """Return what a step learned: each learned name's values by column,
    the columns named by `rename`, as text (NaN equal to NaN)."""
    values = step.learned
    return {
        name: repr(
            {rename(column): value for column, value in getattr(values, name).items()}
        )
        for name in dir(values)
        if not name.startswith("_")
    }


def assert_same_answer(one: Outcome, other: Outcome) -> str:
    """Assert two outcomes the same answer, or the same refusal; return
    which, for the statistics."""
    if one.refusal is not None or other.refusal is not None:
        assert (one.position, str(one.refusal)) == (other.position, str(other.refusal))
        return "refused alike"
    for mine, theirs in zip(one.steps, other.steps, strict=True):
        assert learned(mine) == learned(theirs)
    assert one.columns == other.columns
    assert one.types == other.types
    assert_same_values(one.rows or [], other.rows or [])
    return "answered alike"


# 1. Declaring a step's true kind.


def declared_true_kinds(specs: Sequence[Spec], source: str) -> list[Spec]:
    """Return `specs`, each undeclared user's step declared the kind the
    planner finds for it over the columns reaching it, step by step."""
    hand = alone(specs, source)
    declared = []
    for spec, reaching in zip(specs, hand.reaching, strict=False):
        if spec.builtin or spec.declared != "none":
            declared.append(spec)
            continue
        found = engine._step_kind(make_step(spec), reaching)
        declared.append(replace(spec, declared=found))
    return declared + list(specs[len(declared) :])


def check_declared_kind(specs: list[Spec], table: list[Row]) -> str:
    """Property 1 on one example."""
    source = write(table)
    base = chained(specs, source)
    declared = chained(declared_true_kinds(specs, source), source)
    if base.refusal is not None:
        # Which of two faults a chain names first is not kept (Part 2's
        # ruling, `refused_by_the_rule`): refused, at any step.
        assert declared.refusal is not None, base.refusal
        return "refused alike"
    return assert_same_answer(base, declared)


@BY_CHANGE
@given(_chains, _data)
def test_declaring_a_steps_true_kind_changes_no_answer(specs, table):
    """Each undeclared user's step declared static or dynamic as the
    planner finds it: the same learned values and output."""
    event(bounded(lambda: check_declared_kind(specs, table)))


@pytest.mark.slow
def test_declaring_a_steps_true_kind_changes_no_answer_in_many_chains():
    """The same, in the full tier, from a seed written first."""

    @FULL
    @given(_chains, _data)
    def each(specs, table):
        event(bounded(lambda: check_declared_kind(specs, table)))

    seeded(each)


# 2. Splitting a chain.


def check_split(specs: list[Spec], at: int, table: list[Row]) -> str:
    """Property 2 on one example: the chain split before step `at`, the
    first part's output written to a table and the rest learned on it."""
    source = write(table)
    whole = chained(specs, source)
    if whole.refusal is not None:
        return "whole refused"
    first = chained(specs[:at], source)
    assert first.refusal is None, first.refusal
    middle = f"middle_{source}"
    relation(engine.chain_apply(first.steps, source)).create(middle)
    rest = chained(specs[at:], middle)
    assert rest.refusal is None, rest.refusal
    split = Outcome(first.steps + rest.steps, rest.columns, rest.rows, rest.types)
    return assert_same_answer(whole, split)


_splittable = _chains.filter(lambda specs: len(specs) >= 2).flatmap(
    lambda specs: st.tuples(st.just(specs), st.integers(1, len(specs) - 1))
)


@BY_CHANGE
@given(_splittable, _data)
def test_splitting_a_chain_and_writing_the_middle_changes_no_learned_value(
    split, table
):
    """A chain learned whole and split anywhere, its middle written to a
    table: the same learned values and output."""
    specs, at = split
    event(bounded(lambda: check_split(specs, at, table)))


@pytest.mark.slow
def test_splitting_many_chains_changes_no_learned_value():
    """The same, in the full tier, from a seed written first."""

    @FULL
    @given(_splittable, _data)
    def each(split, table):
        specs, at = split
        event(bounded(lambda: check_split(specs, at, table)))

    seeded(each)


# 3. Renaming the columns.

# Each data column's new name: a space, a quote, a dot and letters beyond
# ASCII; none the start of another followed by "_".
RENAMED = {"a": "Größe x", "b": 'q"u.o', "c": "Ünï"}


def renamed(name: str) -> str:
    """Return an output column's name under the new names: the column it
    comes from renamed, its own part kept."""
    for old, new in RENAMED.items():
        if name == old or name.startswith(old + "_"):
            return new + name[len(old) :]
    return name


def check_renamed(specs: list[Spec], table: list[Row]) -> str:
    """Property 3 on one example."""
    base = chained(specs, write(table))
    other_specs = [
        replace(spec, cols=None if spec.cols is None else RENAMED[spec.cols])
        for spec in specs
    ]
    names = [renamed(name) for name in COLUMNS]
    other = chained(other_specs, write(table, names))
    if base.refusal is not None:
        # Which of two faults a chain names first is not kept (Part 2's
        # ruling, `refused_by_the_rule`): refused, at any step.
        assert other.refusal is not None, base.refusal
        return "refused alike"
    assert other.refusal is None, other.refusal
    for mine, theirs in zip(base.steps, other.steps, strict=True):
        assert learned(mine, renamed) == learned(theirs)
    assert [renamed(name) for name in base.columns or []] == other.columns
    assert base.types == other.types
    assert_same_values(base.rows or [], other.rows or [])
    return "answered alike"


@BY_CHANGE
@given(_chains, _data)
def test_renaming_the_columns_consistently_renames_the_answer(specs, table):
    """The data's columns renamed, and every step's `cols` with them: the
    output's columns renamed alike, every value the same."""
    event(bounded(lambda: check_renamed(specs, table)))


@pytest.mark.slow
def test_renaming_the_columns_of_many_chains_renames_the_answer():
    """The same, in the full tier, from a seed written first."""

    @FULL
    @given(_chains, _data)
    def each(specs, table):
        event(bounded(lambda: check_renamed(specs, table)))

    seeded(each)


# 4. Inserting a step that returns its column unchanged.

# A user's step learning how many values each column holds and returning
# the column unchanged.
UNCHANGED = Spec(learns="count", applies="identity")


def check_inserted(specs: list[Spec], at: int, table: list[Row]) -> str:
    """Property 4 on one example: `UNCHANGED` inserted before step `at`."""
    source = write(table)
    base = chained(specs, source)
    longer = chained([*specs[:at], UNCHANGED, *specs[at:]], source)
    if base.refusal is not None:
        # Refused, at any step, as in `check_renamed`.
        assert longer.refusal is not None, base.refusal
        return "refused alike"
    assert longer.refusal is None, longer.refusal
    without = Outcome(
        longer.steps[:at] + longer.steps[at + 1 :],
        longer.columns,
        longer.rows,
        longer.types,
    )
    return assert_same_answer(base, without)


_insertable = _chains.flatmap(
    lambda specs: st.tuples(st.just(specs), st.integers(0, len(specs)))
)


@BY_CHANGE
@given(_insertable, _data)
def test_inserting_a_step_returning_its_column_unchanged_changes_no_value(
    insert, table
):
    """A step returning its column unchanged inserted anywhere in a chain:
    every other step learns the same values, and the output is the same."""
    specs, at = insert
    event(bounded(lambda: check_inserted(specs, at, table)))


@pytest.mark.slow
def test_inserting_an_unchanging_step_in_many_chains_changes_no_value():
    """The same, in the full tier, from a seed written first."""

    @FULL
    @given(_insertable, _data)
    def each(insert, table):
        specs, at = insert
        event(bounded(lambda: check_inserted(specs, at, table)))

    seeded(each)


# 5. Swapping two independent steps.

# Steps reading one column and writing it back under its own name: two of
# them on different columns are independent.
IN_PLACE = ("shift", "python", "branch", "identity", "doubled")
_in_place_user = _honest.map(
    lambda spec: spec if spec.applies in IN_PLACE else replace(spec, applies="shift")
)
_in_place_builtin = builtin_specs().filter(lambda spec: spec.builtin != "onehot")
_one_column = st.one_of(_in_place_user, _in_place_user, _in_place_builtin)


@st.composite
def _swappable(draw: st.DrawFn) -> tuple[list[Spec], int]:
    """A chain of steps each on one number, and a place where two
    neighbours read different numbers."""
    specs = draw(st.lists(_one_column, min_size=2, max_size=6))
    at = draw(st.integers(0, len(specs) - 2))
    columns = [draw(st.sampled_from(NUMBERS)) for _ in specs]
    columns[at + 1] = NUMBERS[1 - NUMBERS.index(columns[at])]
    return [
        replace(spec, cols=col) for spec, col in zip(specs, columns, strict=True)
    ], at


def check_swapped(specs: list[Spec], at: int, table: list[Row]) -> str:
    """Property 5 on one example: steps `at` and `at + 1`, on different
    columns, swapped."""
    source = write(table)
    base = chained(specs, source)
    order = [*range(len(specs))]
    order[at], order[at + 1] = order[at + 1], order[at]
    swapped = chained([specs[k] for k in order], source)
    if base.refusal is not None:
        assert swapped.refusal is not None, base.refusal
        return "refused alike"
    assert swapped.refusal is None, swapped.refusal
    back = Outcome([swapped.steps[order.index(k)] for k in range(len(specs))])
    back.columns, back.rows, back.types = swapped.columns, swapped.rows, swapped.types
    return assert_same_answer(base, back)


@BY_CHANGE
@given(_swappable(), _data)
def test_swapping_two_independent_steps_changes_no_value(swap, table):
    """Two neighbouring steps on different columns swapped: each learns the
    same values, and the output is the same."""
    specs, at = swap
    event(bounded(lambda: check_swapped(specs, at, table)))


@pytest.mark.slow
def test_swapping_independent_steps_in_many_chains_changes_no_value():
    """The same, in the full tier, from a seed written first."""

    @FULL
    @given(_swappable(), _data)
    def each(swap, table):
        specs, at = swap
        event(bounded(lambda: check_swapped(specs, at, table)))

    seeded(each)
