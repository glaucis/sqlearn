"""A grammar fuzzer of users' steps (#126, "Generated tests"): chains of 1
to 8 steps, users' steps drawn from #126's knobs mixed with sqlearn's own,
over data holding group D's edge values; every example held to #126's
rule by `judge` (the step-by-step answer, or a refusal naming the step and
its position), each bounded, a failing chain shrunk to its smallest.

By change the examples are derandomized: every place runs the same ones,
and a failure replays as it is. The full tier draws new ones from a seed
it writes to the real stderr first (`seeded`), so a run the hang bound
ends replays with `SQ_HYPOTHESIS_SEED` (under Bazel, which passes a test
no variable of the shell's, only with `--test_env=SQ_HYPOTHESIS_SEED=<n>`);
a failing example prints its chain and a `@reproduce_failure` blob
(`print_blob`).

Half the examples are clean (valid users' steps and built-in ones over
finite data: about 98% reach the comparison of every value), half
adversarial (every knob over group D's data); each example's outcome is
counted by mode and, for a refusal, by what it says
(`--hypothesis-show-statistics`).
"""

import pytest
from hypothesis import event, example, given

from tests.library._contract import fresh_session  # noqa: F401 - autouse fixture
from tests.library._contract_strategies import (
    Row,
    Spec,
    bounded,
    cases,
    chained,
    examples,
    judge,
    seeded,
    write,
)

# Sized for GitHub's slowest runner by change (about 0.02 s an example on
# the Mac, 200 in about 5 s); many more in the full tier (1,500 in about
# 40 s on the Mac).
BY_CHANGE = examples(200, derandomize=True)
FULL = examples(1500)

ONE_ROW: list[Row] = [(1.0, 2.0, 4.0, "x")]


def run(case: tuple[list[Spec], list[Row]]) -> None:
    """Hold one example to the rule, bounded, and count how it ended, by
    the mode it was drawn in."""
    specs, table = case
    mode = getattr(specs, "mode", "example")
    event(f"{mode}: {bounded(lambda: judge(specs, write(table)))}")


@BY_CHANGE
@given(cases())
# Each user's step's declaration once, and the cases the rulings part.
@example(([Spec(declared="static", applies="named")], ONE_ROW))
@example(([Spec(declared="none", applies="ticking")], ONE_ROW))
@example(
    (
        [
            Spec(declared="creates lie", applies="named", cols="a"),
            Spec(builtin="scale"),
        ],
        [(1.0, 2.0, 4.0, "x"), (3.0, 4.0, 5.0, "y")],
    )
)
@example(([Spec(changes_after_learn=True), Spec(builtin="onehot", cols="c")], ONE_ROW))
@example(([Spec(builtin="onehot", cols="c"), Spec(applies="named")], []))
@example(([Spec(cols="a", applies="clash")], ONE_ROW))
@example(([Spec(learns="an expression")], ONE_ROW))
@example(([Spec(learns="nothing", applies="{}")], ONE_ROW))
def test_generated_chains_of_users_steps_end_by_the_rule(case):
    """Every generated chain ends in the step-by-step answer or a refusal
    naming the step and its position."""
    run(case)


def test_a_ticking_step_declared_dynamic_is_refused_at_its_position():
    """A step declared dynamic answering its stand-ins differently on each
    call, after a built-in step: refused as nondeterministic, naming it at
    its position (#126, the repeat of a declared dynamic step). Break:
    trust `dynamic = True` unasked: it answers, frozen at its first call."""

    def work() -> str:
        refused = chained(
            [Spec(declared="dynamic", applies="ticking"), Spec(builtin="scale")],
            write(ONE_ROW),
        )
        assert refused.position == 1, refused.refusal
        assert "gave two different answers" in str(refused.refusal)
        return "refused"

    bounded(work)


@pytest.mark.slow
def test_many_generated_chains_of_users_steps_end_by_the_rule():
    """The same, many more chains, from a seed written first, in the full
    tier."""

    @FULL
    @given(cases())
    def each(case):
        run(case)

    seeded(each)
