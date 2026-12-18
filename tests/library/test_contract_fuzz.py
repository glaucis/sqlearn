"""A grammar fuzzer of users' steps (#126, "Generated tests"): chains of 1
to 8 steps, users' steps drawn from #126's knobs mixed with sqlearn's own,
over data holding group D's edge values; every example held to #126's
rule by `judge` (the step-by-step answer, or a refusal naming the step and
its position), each bounded, a failing chain shrunk to its smallest.

By change the examples are derandomized: every place runs the same ones,
and a failure replays as it is. The full tier draws new ones; Hypothesis
prints the failing chain and a `@reproduce_failure` blob to replay it
(`print_blob`), and `--hypothesis-seed` replays a whole run.
"""

import pytest
from hypothesis import event, example, given

from tests.library._contract import fresh_session  # noqa: F401 - autouse fixture
from tests.library._contract_strategies import (
    Row,
    Spec,
    bounded,
    chains,
    data,
    examples,
    judge,
    write,
)

# Sized for GitHub's slowest runner by change (about 0.02 s an example on
# the Mac, 200 in about 5 s); many more in the full tier (1,500 in about
# 40 s on the Mac).
BY_CHANGE = examples(200, derandomize=True)
FULL = examples(1500)


def run(specs: list[Spec], table: list[Row]) -> None:
    """Hold one example to the rule, bounded, and count how it ended."""
    event(bounded(lambda: judge(specs, write(table))))


@BY_CHANGE
@given(chains(), data())
# Each user's step's declaration once, and the cases the rulings part.
@example([Spec(declared="static", applies="named")], [(1.0, 2.0, "x")])
@example([Spec(declared="none", applies="ticking")], [(1.0, 2.0, "x")])
@example(
    [Spec(declared="dynamic", applies="ticking"), Spec(builtin="scale")],
    [(1.0, 2.0, "x")],
)
@example(
    [Spec(declared="creates lie", applies="named", cols="a"), Spec(builtin="scale")],
    [(1.0, 2.0, "x"), (3.0, 4.0, "y")],
)
@example([Spec(changes_after_learn=True), Spec(builtin="onehot")], [(1.0, 2.0, "x")])
@example([Spec(builtin="onehot"), Spec(applies="named")], [])
def test_generated_chains_of_users_steps_end_by_the_rule(specs, table):
    """Every generated chain ends in the step-by-step answer or a refusal
    naming the step and its position."""
    run(specs, table)


@pytest.mark.slow
@FULL
@given(chains(), data())
def test_many_generated_chains_of_users_steps_end_by_the_rule(specs, table):
    """The same, many more chains, in the full tier."""
    run(specs, table)
