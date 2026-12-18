"""The step contract's `to_learn` under every input (#126, group B): what it
returns, its keys, its values, how it behaves and what it raises. Each case
ends in the step-by-step answer, a refusal naming the step and its position,
or the user's own interrupt (the rule at the top of #126).
"""

import sqlearn as sq
from tests.library._contract import (
    assert_step_by_step,
    engine,
    fresh_session,  # noqa: F401 - autouse fixture
    make,
    relation,
)


def numbers() -> str:
    """Write a table of two numeric columns and return its name."""
    return make(
        "d", "SELECT * FROM (VALUES (1.0::DOUBLE, 10.0::DOUBLE), (3.0, 30.0)) v(a, b)"
    )


class Top(sq.Step):
    """Learn each column's largest value and subtract it."""

    def to_learn(self, x):
        """The largest value."""
        return {"top": sq.agg.max(x)}

    def to_apply(self, x, learned):
        """The column less its top."""
        return x - learned.top


class Empty(sq.Step):
    """`to_learn` returns `{}` on every column: a step that learns nothing,
    though it has the method."""

    def to_learn(self, x):
        """Nothing."""
        return {}

    def to_apply(self, x, learned):
        """Add 1000."""
        return x + 1000


def test_to_learn_returning_an_empty_dict_applies_what_it_says():
    """A step whose `to_learn` returns `{}` learns nothing and applies its
    `to_apply` to every column it read, alone and before a step that learns
    on its output. Break: the columns it applies to taken from its values,
    which are none: every column passes through unchanged."""
    source = numbers()
    alone = Empty().learn(source)
    assert relation(alone.apply(source)).fetchall() == [
        (1001.0, 1010.0),
        (1003.0, 1030.0),
    ]
    chain = assert_step_by_step(lambda: [Empty(), Top()], source)
    assert relation(engine.chain_apply(chain, source)).fetchall() == [
        (-2.0, -20.0),
        (0.0, 0.0),
    ]
