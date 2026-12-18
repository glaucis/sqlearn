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

Two modes, each its own tests, so each is half the examples: clean (valid
users' steps and built-in ones over finite data), at least 80% of which
must reach the comparison of every value (counted by the test itself:
Hypothesis's events only display), and adversarial (every knob over group
D's data). Each outcome is an event by mode and, for a refusal, by what it
says (`--hypothesis-show-statistics`).
"""

import pytest
from hypothesis import event, example, given, settings

from tests.library._contract import fresh_session  # noqa: F401 - autouse fixture
from tests.library._contract_strategies import (
    Row,
    Spec,
    adversarial_cases,
    bounded,
    chained,
    clean_cases,
    examples,
    judge,
    seeded,
    write,
)

# Sized for GitHub's slowest runner by change (about 0.02 s an example on
# the Mac, 100 a mode in about 3 s); many more in the full tier (750 a mode,
# about 45 s on the Mac).
BY_CHANGE = examples(100, derandomize=True)
FULL = examples(750)

# The share of clean chains that must reach the step-by-step comparison of
# every value (the parent session's ruling): the clean mode is drawn so
# that refusals are rare.
CLEAN_FLOOR = 0.8

ONE_ROW: list[Row] = [(1.0, 2.0, 4.0, "x")]


def run(case: tuple[list[Spec], list[Row]]) -> str:
    """Hold one example to the rule, bounded; count how it ended, by the
    mode it was drawn in, and return it."""
    specs, table = case
    mode = getattr(specs, "mode", "example")
    outcome = bounded(lambda: judge(specs, write(table)))
    event(f"{mode}: {outcome}")
    return outcome


class Shares:
    """How many examples ended, and how many by the step-by-step
    comparison: Hypothesis's events only display, so a test counts itself."""

    def __init__(self) -> None:
        self.examples = 0
        self.compared = 0

    def add(self, outcome: str) -> None:
        """Count one example's outcome."""
        self.examples += 1
        self.compared += outcome == "step by step"

    def assert_clean_floor(self) -> None:
        """Assert the clean mode's share at `CLEAN_FLOOR` or above."""
        assert self.examples, "no example ran"
        share = self.compared / self.examples
        assert share >= CLEAN_FLOOR, f"{self.compared} of {self.examples} compared"


def clean_chains_end_by_the_rule(settings_of: settings, *, seeded_run: bool) -> None:
    """Run the clean mode under `settings_of`, every example held to the
    rule, and assert its share of full comparisons."""
    shares = Shares()

    @settings_of
    @given(clean_cases())
    def each(case):
        shares.add(run(case))

    if seeded_run:
        seeded(each)
    else:
        each()
    shares.assert_clean_floor()


def test_generated_clean_chains_reach_the_step_by_step_answer():
    """Clean chains (valid users' steps and built-in ones over finite data)
    end by the rule, and at least 80% of them in the comparison of every
    value. Break: let the clean mode draw lies: under 80%."""
    clean_chains_end_by_the_rule(BY_CHANGE, seeded_run=False)


@BY_CHANGE
@given(adversarial_cases())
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
def test_generated_adversarial_chains_end_by_the_rule(case):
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
def test_many_clean_chains_reach_the_step_by_step_answer():
    """The clean mode, many more chains, from a seed written first, in the
    full tier."""
    clean_chains_end_by_the_rule(FULL, seeded_run=True)


@pytest.mark.slow
def test_many_adversarial_chains_end_by_the_rule():
    """The adversarial mode, many more chains, from a seed written first,
    in the full tier."""

    @FULL
    @given(adversarial_cases())
    def each(case):
        run(case)

    seeded(each)
