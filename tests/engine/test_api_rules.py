"""The API's rules (docs/architecture/api.md) that a check can decide.

Each test builds a fake list of public names, as ``tests/public_api.names``
gives the real one, and reads what ``broken`` says of it (ADR 0102).
"""

from tests import public_api


class FakeStep:
    """Stands in for ``sq.Step``, which the check takes as an argument."""

    learned = None

    def learn(self, data):
        """Learn from `data`."""
        return self

    def apply(self, data):
        """Apply to `data`."""
        return data


def test_a_public_name_ending_in_an_underscore_breaks_a_rule():
    """The scikit-learn trailing underscore is not sqlearn's (ADR 0102)."""
    lines = public_api.broken([("sqlearn.scale.center_", 1.0)], FakeStep)
    assert len(lines) == 1
    assert lines[0].startswith("sqlearn.scale.center_: ")


def test_a_public_name_starting_with_an_underscore_breaks_a_rule():
    """A name a user sees does not start with `_`; dunders such as
    __version__ are Python's own."""
    lines = public_api.broken(
        [("sqlearn._hidden", 1), ("sqlearn.__version__", "1")], FakeStep
    )
    assert [line.split(":")[0] for line in lines] == ["sqlearn._hidden"]


def test_a_step_method_named_as_a_verb_outside_the_four_breaks_a_rule():
    """`fit` on a step: the verbs are learn, apply, train and predict."""

    class Clip(FakeStep):
        def fit(self, data):
            return self

    lines = public_api.broken([("sqlearn.scale.Clip", Clip)], FakeStep)
    assert len(lines) == 1
    assert lines[0].startswith("sqlearn.scale.Clip: ")
    assert "fit" in lines[0]


def test_a_step_without_learned_breaks_a_rule():
    """Every step has `.learned`, empty when it learns nothing."""

    class Base:
        pass

    class Bare(Base):
        pass

    lines = public_api.broken([("sqlearn.scale.Bare", Bare)], Base)
    assert len(lines) == 1
    assert "learned" in lines[0]


def test_a_step_that_keeps_the_rules_breaks_none():
    """to_apply and learned are what a step has."""

    class Fine(FakeStep):
        def to_apply(self, x, learned):
            return x

    assert public_api.broken([("sqlearn.scale.Fine", Fine)], FakeStep) == []


def test_without_a_step_type_the_step_rules_are_skipped(monkeypatch):
    """No `sq.Step` yet: nothing to check them against."""
    import sqlearn

    monkeypatch.delattr(sqlearn, "Step", raising=False)

    class Clip:
        def fit(self):
            return self

    assert public_api.broken([("sqlearn.scale.Clip", Clip)]) == []


def test_the_public_methods_of_a_groups_instances_are_named():
    """A group's methods are public names, `sq.<group>.<method>`."""
    from sqlearn._group import Group

    class Scalers(Group):
        def standard(self):
            return 1

    group = Scalers("scale")
    pairs = dict(public_api._members("sqlearn.scale", group))
    assert "sqlearn.scale.standard" in pairs


def test_the_public_api_keeps_the_rules():
    """The real package, as tests/public_api.txt records it."""
    assert public_api.broken(public_api.names()) == []
