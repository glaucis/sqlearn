"""`sq.Model` (#82, G4): a model from another library with the form its data
is handed over in, and what the later groups ask of a model (spec §4.1 of
docs/specs/native-engine-g4-hand-overs.md)."""

import copy
import inspect
import pickle

import numpy as np
import pytest
from sklearn import config_context
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import BaggingClassifier
from sklearn.frozen import FrozenEstimator
from sklearn.linear_model import LogisticRegression, SGDClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

import sqlearn as sq
from sqlearn.errors import SqlearnError
from tests.library._contract import engine

X = np.array([[0.0], [1.0], [2.0], [3.0]])
Y = np.array([0, 0, 1, 1])


class Plain:
    """A model without `get_params`, whose `fit` and `predict` must not be
    called here."""

    def __init__(self, weights=(1.0, 2.0)):
        self.weights = list(weights)

    def fit(self, x, y):
        """Fail the test: nothing trains a model here."""
        raise AssertionError("fit was called")

    def predict(self, x):
        """Fail the test: nothing asks a model here."""
        raise AssertionError("predict was called")


class Nest(Plain):
    """A model whose `get_params` takes no argument, holding anything."""

    def __init__(self, inner=None, kind=None):
        super().__init__()
        self.inner = inner
        self.kind = kind

    def get_params(self):
        """Return the settings."""
        return {"inner": self.inner, "kind": self.kind}


def refusal(*args, **settings):
    """Return the message `sq.Model` refuses with."""
    with pytest.raises(SqlearnError) as caught:
        sq.Model(*args, **settings)
    return str(caught.value)


def test_a_model_keeps_the_estimator_and_the_settings_given():
    """The very estimator, untouched, and each setting under its name."""
    estimator = Plain()
    held = dict(vars(estimator))
    model = sq.Model(estimator, "stream", rows=500, epochs=3, shuffle=False, seed=7)
    assert model.estimator is estimator
    assert vars(estimator) == held
    assert (model.feed, model.rows, model.megabytes) == ("stream", 500, None)
    assert (model.epochs, model.shuffle, model.seed) == (3, False, 7)


def test_the_defaults_are_numpy_and_one_shuffled_epoch():
    """A plain model is handed numpy; the stream's settings are positional
    to nobody."""
    model = sq.Model(Plain())
    assert (model.feed, model.rows, model.megabytes) == ("numpy", None, None)
    assert (model.epochs, model.shuffle, model.seed) == (1, True, 0)
    kinds = [p.kind for p in inspect.signature(sq.Model).parameters.values()]
    assert kinds == [inspect.Parameter.POSITIONAL_OR_KEYWORD] * 2 + (
        [inspect.Parameter.KEYWORD_ONLY] * 5
    )


@pytest.mark.parametrize(
    "name", ["estimator", "feed", "rows", "megabytes", "epochs", "shuffle", "seed"]
)
def test_the_settings_are_read_only(name):
    """A setting changed after the check would never be checked."""
    model = sq.Model(Plain())
    before = getattr(model, name)
    with pytest.raises(AttributeError, match=name):
        setattr(model, name, "changed")
    assert getattr(model, name) is before


def _object(*methods):
    """Return a `Thing` with these methods."""
    return type("Thing", (), {name: lambda self, *_: self for name in methods})()


@pytest.mark.parametrize(
    ("given", "says"),
    [
        (_object("predict"), "a Thing is not a model: it has no fit."),
        (_object("fit"), "a Thing is not a model: it has no predict."),
        (_object(), "a Thing is not a model: it has no fit and no predict."),
        (3, "an int is not a model: it has no fit and no predict."),
        (
            type("Thing", (), {"fit": 1, "predict": None})(),
            "a Thing is not a model: it has no fit and no predict.",
        ),
    ],
    ids=["no fit", "no predict", "neither", "an int", "not callable"],
)
def test_an_object_without_fit_and_predict_is_refused(given, says):
    """Named by its type, with what it lacks and an example of a model."""
    assert refusal(given) == (
        f"{says} Why: A model needs fit(X, y) and predict(X), as scikit-learn's do. "
        "Fix: pass a model, such as sklearn.linear_model.LogisticRegression()."
    )


def test_a_class_without_fit_and_predict_is_named_itself():
    """Not by its metaclass, `type`."""
    assert refusal(type(_object("fit"))).startswith(
        "the class Thing is not a model: it has no predict. Why: "
    )


def test_a_model_wrapped_again_by_hand_is_refused_as_one_already():
    """Its settings are changed by wrapping its estimator again."""
    assert refusal(sq.Model(Plain()), feed="pandas") == (
        "a Model is a model already. Why: A model is wrapped once, and its settings "
        "are read-only. Fix: wrap its estimator again to change them: "
        "sq.Model(m.estimator, feed=...)."
    )


def test_a_class_in_place_of_a_model_is_refused_saying_to_call_it():
    """The forgotten parentheses."""
    assert refusal(LogisticRegression) == (
        "LogisticRegression is a class, not a model. Why: A model is an object made "
        "from its class, which holds its settings. Fix: call it: LogisticRegression()."
    )


@pytest.mark.parametrize(
    ("feed", "shown"),
    [("torch", "'torch'"), (None, "None"), ("a'b", '"a\'b"'), ("\ud800", "'\\ud800'")],
)
def test_an_unknown_form_is_refused_listing_the_five(feed, shown):
    """Whatever was passed, a str or not, is shown as Python writes it."""
    assert refusal(Plain(), feed=feed) == (
        f"feed={shown} is not a form sqlearn hands data to a model in. Why: The forms "
        "are numpy, pandas, polars, arrow, stream. Fix: pass feed= one of them, or "
        "leave it out for numpy."
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [("rows", 500), ("megabytes", 8), ("epochs", 2), ("shuffle", False), ("seed", 1)],
)
def test_a_setting_of_the_stream_needs_the_stream(name, value):
    """Refused with numpy, taken with the stream."""
    assert refusal(Plain(), **{name: value}) == (
        f"{name}={value} is a setting of the stream. Why: feed='numpy' hands the rows "
        f"over at once, not in batches. Fix: pass feed='stream' with {name}=, or leave "
        f"{name}= out."
    )
    assert getattr(sq.Model(Plain(), feed="stream", **{name: value}), name) == value


@pytest.mark.parametrize(
    "value", ["no", 1, 0, 1.0, None], ids=["a str", "1", "0", "1.0", "None"]
)
def test_a_shuffle_that_is_no_bool_is_refused(value):
    """Never read by its truth: "no" is true."""
    assert refusal(Plain(), feed="stream", shuffle=value) == (
        f"shuffle={value!r} is not True or False. Why: The stream needs to know "
        "whether each epoch is in a new order. Fix: pass shuffle=True or shuffle="
        "False, or leave it out."
    )


@pytest.mark.parametrize("value", [True, False, np.True_, np.False_])
def test_a_shuffle_is_pythons_bool_or_numpys(value):
    """As `keep` and `indicator` of a step."""
    assert sq.Model(Plain(), feed="stream", shuffle=value).shuffle is value


@pytest.mark.parametrize("feed", ["stream", "numpy"])
@pytest.mark.parametrize(
    "value", [0.0, False, np.False_], ids=["0.0", "False", "numpy's False"]
)
def test_a_seed_that_is_no_int_is_refused(value, feed):
    """With any form, though it equals the default, as `epochs=True` is."""
    assert refusal(Plain(), feed=feed, seed=value) == (
        f"seed={value!r} is not an int. Why: The stream needs a whole number for seed. "
        "Fix: pass seed= an int, or leave it out."
    )


@pytest.mark.parametrize("value", ["x", None, np.int64(7)], ids=["str", "None", "np"])
def test_a_seed_of_another_type_is_refused(value):
    """numpy's whole numbers too, as for `rows`."""
    assert refusal(Plain(), feed="stream", seed=value).startswith(
        f"seed={value!r} is not an int."
    )


@pytest.mark.parametrize(
    "value",
    [2**63, -(2**63) - 1, 10**400, -(10**400)],
    ids=["above", "below", "far above", "far below"],
)
def test_a_seed_past_64_bits_is_refused(value):
    """One past each end, and far past."""
    assert refusal(Plain(), feed="stream", seed=value) == (
        f"seed={value} does not fit in 64 bits. Why: DuckDB hashes the seed as a "
        "64-bit signed integer. Fix: pass seed= an int from -9223372036854775808 to "
        "9223372036854775807, or leave it out."
    )


@pytest.mark.parametrize("value", [2**63 - 1, -(2**63), -1])
def test_a_seed_may_be_any_64_bit_int(value):
    """Both ends, and a negative one."""
    assert sq.Model(Plain(), feed="stream", seed=value).seed == value


def test_rows_with_megabytes_is_refused():
    """A batch has one size."""
    assert refusal(Plain(), feed="stream", rows=500, megabytes=8) == (
        "rows=500 and megabytes=8 both size the stream's batches. Why: A batch has one "
        "size. Fix: pass rows= or megabytes=, not both."
    )


@pytest.mark.parametrize("name", ["rows", "megabytes", "epochs"])
@pytest.mark.parametrize(
    "value",
    [0, -1, 1.5, True, "5", np.int64(5), -(10**400)],
    ids=["0", "-1", "1.5", "True", "a str", "numpy's", "past a double"],
)
def test_a_count_that_is_no_positive_int_is_refused(name, value):
    """Named with the value given."""
    assert refusal(Plain(), feed="stream", **{name: value}) == (
        f"{name}={value!r} is not a count. Why: The stream needs a whole number of at "
        f"least 1 for {name}. Fix: pass {name}= a positive int, or leave it out."
    )


@pytest.mark.parametrize("name", ["rows", "megabytes", "epochs"])
@pytest.mark.parametrize("value", [1, 2**63 - 1])
def test_a_count_may_be_any_positive_64_bit_int(name, value):
    """Both ends are taken, and kept as given."""
    assert getattr(sq.Model(Plain(), feed="stream", **{name: value}), name) == value


@pytest.mark.parametrize("name", ["rows", "megabytes", "epochs"])
@pytest.mark.parametrize("value", [2**63, 10**400], ids=["2**63", "past a double"])
def test_a_count_past_64_bits_is_refused(name, value):
    """Refused when the model is made, not when the rows are streamed."""
    assert refusal(Plain(), feed="stream", **{name: value}) == (
        f"{name}={value} does not fit in 64 bits. Why: The stream holds {name} as a "
        f"64-bit signed integer. Fix: pass {name}= an int from 1 to "
        "9223372036854775807, or leave it out."
    )


def test_the_repr_shows_what_differs_from_the_defaults():
    """The estimator's own repr, then the settings in the signature's order."""
    assert repr(sq.Model(LogisticRegression(C=0.1))) == (
        "Model(LogisticRegression(C=0.1))"
    )
    assert repr(sq.Model(SGDClassifier(), feed="stream", rows=500)) == (
        "Model(SGDClassifier(), feed='stream', rows=500)"
    )
    assert repr(sq.Model(LogisticRegression(), feed="pandas")) == (
        "Model(LogisticRegression(), feed='pandas')"
    )
    assert repr(
        sq.Model(SGDClassifier(), "stream", megabytes=8, epochs=3, shuffle=False)
    ) == ("Model(SGDClassifier(), feed='stream', megabytes=8, epochs=3, shuffle=False)")


@pytest.mark.parametrize("copied", [copy.copy, lambda m: pickle.loads(pickle.dumps(m))])
def test_a_model_is_copied_and_pickled_as_any_object(copied):
    """joblib and multiprocessing pickle what they are given."""
    model = sq.Model(LogisticRegression(C=0.1), feed="stream", rows=500)
    again = copied(model)
    assert type(again) is sq.Model
    assert again is not model
    assert again.rows == 500
    assert repr(again) == repr(model)


def test_a_deep_copied_model_stays_trained():
    """`copy.deepcopy` copies what it is given, as with any object; it is
    `_copy_model` that unlearns."""
    fitted = LogisticRegression(C=0.1).fit(X, Y)
    again = copy.deepcopy(sq.Model(fitted, feed="polars"))
    assert repr(again) == "Model(LogisticRegression(C=0.1), feed='polars')"
    assert again.estimator is not fitted
    np.testing.assert_array_equal(again.estimator.predict(X), fitted.predict(X))


# --- what the later groups ask of a model


def test_a_model_wrapped_twice_is_itself():
    """A plain model is wrapped with the defaults, a `Model` handed back."""
    estimator = LogisticRegression()
    model = engine._as_model(estimator)
    assert type(model) is sq.Model
    assert model.estimator is estimator
    assert model.feed == "numpy"
    assert engine._as_model(model) is model


def test_wrapping_what_is_no_model_is_refused_as_sq_model_refuses_it():
    """The same message."""
    with pytest.raises(SqlearnError) as caught:
        engine._as_model(3)
    assert str(caught.value) == refusal(3)


def test_an_object_is_a_model_by_its_fit_and_predict():
    """Neither is called; a `Model` is one, and so is a model's class, which
    `sq.Model` then refuses saying to call it."""
    assert engine._is_model(Plain()) is True
    assert engine._is_model(sq.Model(Plain())) is True
    assert engine._is_model(Plain) is True
    assert engine._is_model(_object("fit")) is False
    assert engine._is_model(sq.scale.standard()) is False
    assert engine._is_model(None) is False


def _holding(**attributes):
    """Return a model with these attributes."""
    model = Plain()
    vars(model).update(attributes)
    return model


class Slotted:
    """A model without a `__dict__`."""

    __slots__ = ()


@pytest.mark.parametrize(
    ("model", "trained"),
    [
        (LogisticRegression(), False),
        (LogisticRegression().fit(X, Y), True),
        (_holding(is_fitted=lambda: True), True),
        (_holding(is_fitted=lambda: False, coef_=1), False),
        (_holding(is_fitted=lambda: 1), True),
        (_holding(__sklearn_is_fitted__=lambda: False, is_fitted=lambda: True), False),
        (_holding(is_fitted=True), False),
        (_holding(coef_=None), True),
        (_holding(_private_=1), False),
        (_holding(__dunder__=1, coef=1), False),
        (Slotted(), False),
        (sq.Model(LogisticRegression()), False),
        (sq.Model(LogisticRegression().fit(X, Y)), True),
    ],
    ids=[
        "scikit-learn before fit",
        "scikit-learn after fit",
        "is_fitted",
        "is_fitted before the attributes",
        "is_fitted read by its truth",
        "scikit-learn's own word before is_fitted",
        "is_fitted that is no method",
        "coef_",
        "_private_",
        "no name ending in one underscore",
        "no __dict__",
        "a Model before fit",
        "a Model after fit",
    ],
)
def test_a_model_is_trained_by_its_own_rule(model, trained):
    """Its own word first, then a public attribute ending in `_`; `fit` and
    `predict`, which fail here, are never called."""
    assert engine._is_trained(model) is trained


def test_a_copy_is_untrained_with_the_same_settings():
    """A new estimator with the settings of the one trained, which stays
    trained, and the same form."""
    fitted = LogisticRegression(C=0.1).fit(X, Y)
    model = sq.Model(fitted, feed="polars")
    copied = engine._copy_model(model)
    assert type(copied) is sq.Model
    assert copied.estimator is not fitted
    assert repr(copied) == "Model(LogisticRegression(C=0.1), feed='polars')"
    assert not engine._is_trained(copied.estimator)
    assert engine._is_trained(fitted)


def test_a_copy_keeps_every_setting_of_the_stream():
    """Each of the five."""
    model = sq.Model(Plain(), "stream", megabytes=8, epochs=3, shuffle=False, seed=7)
    copied = engine._copy_model(model)
    assert copied is not model
    for name in ("feed", "rows", "megabytes", "epochs", "shuffle", "seed"):
        assert getattr(copied, name) == getattr(model, name)
    by_rows = engine._copy_model(sq.Model(Plain(), "stream", rows=5))
    assert by_rows.rows == 5


def test_a_model_inside_a_model_is_copied_untrained():
    """scikit-learn's meta-estimator, and one whose `get_params` takes no
    `deep`: the inner model is another object, its settings kept."""
    inner = LogisticRegression(C=0.1).fit(X, Y)
    for outer, held in [
        (BaggingClassifier(inner), "estimator"),
        (Nest(inner), "inner"),
    ]:
        copied = getattr(engine._copy_model(sq.Model(outer)).estimator, held)
        assert copied is not inner
        assert copied.C == 0.1
        assert not engine._is_trained(copied)
    assert engine._is_trained(inner)


def test_models_in_a_list_are_copied_untrained():
    """scikit-learn's own `Pipeline` trains the last model of its list in
    place, so a copy that kept the list's models would be trained."""
    steps = Pipeline([("scale", StandardScaler()), ("model", LogisticRegression())])
    steps.fit(X, Y)
    assert engine._is_trained(steps)
    copied = engine._copy_model(sq.Model(steps)).estimator
    assert not engine._is_trained(copied)
    assert [type(step) for _, step in copied.steps] == [
        StandardScaler,
        LogisticRegression,
    ]


@pytest.mark.parametrize(
    "hold",
    [
        lambda m: [m],
        lambda m: (1, m),
        lambda m: {m},
        lambda m: frozenset([m]),
        lambda m: {"a": m},
        lambda m: {"a": [(m,)]},
    ],
    ids=["list", "tuple", "set", "frozenset", "dict", "nested"],
)
def test_a_container_of_models_keeps_its_type(hold):
    """As scikit-learn's `clone`: a new container of the same type."""
    inner = LogisticRegression(C=0.1).fit(X, Y)
    held = hold(inner)
    copied = engine._copy_model(sq.Model(Nest(held))).estimator.inner
    assert type(copied) is type(held)
    assert repr(copied) == repr(held)
    while not isinstance(copied, LogisticRegression):
        copied = list(copied.values() if isinstance(copied, dict) else copied)[-1]
    assert copied is not inner
    assert not engine._is_trained(copied)


def test_a_copy_keeps_what_scikit_learn_s_clone_keeps():
    """The output `set_output` chose and the metadata requested are no
    settings, so only scikit-learn's own `__sklearn_clone__` knows them."""
    scaler = StandardScaler().set_output(transform="pandas")
    with config_context(enable_metadata_routing=True):
        model = LogisticRegression().set_fit_request(sample_weight=True)
        steps = Pipeline([("scale", scaler), ("model", model)])
        copied = engine._copy_model(sq.Model(steps)).estimator
        requested = copied.named_steps["model"].get_metadata_routing().fit.requests
    assert requested["sample_weight"] is True
    scaled = copied.named_steps["scale"].fit_transform(X)
    assert type(scaled).__name__ == "DataFrame"


def test_a_frozen_model_stays_trained_in_a_copy():
    """scikit-learn's `FrozenEstimator` is there to stay trained."""
    x, y = np.arange(20.0).reshape(-1, 1), np.arange(20) % 2
    frozen = FrozenEstimator(LogisticRegression().fit(x, y))
    copied = engine._copy_model(sq.Model(CalibratedClassifierCV(frozen))).estimator
    assert copied.fit(x, y).predict(x).shape == (20,)


def test_a_model_s_own_way_to_copy_is_taken():
    """`__sklearn_clone__` on any object, whatever `get_params` says; on a
    class it is a method, not a way to copy the class."""

    class Own(Nest):
        def __sklearn_clone__(self):
            return Own(kind="its own")

    assert engine._copy_model(sq.Model(Own())).estimator.kind == "its own"
    held = engine._copy_model(sq.Model(Nest([Own()], Own))).estimator
    assert held.inner[0].kind == "its own"
    assert held.kind is Own


def test_a_scikit_learn_model_nested_in_itself_ends_in_python_s_error():
    """scikit-learn's own copy, so its own limit; never a crash."""
    knot = BaggingClassifier()
    knot.estimator = knot
    with pytest.raises(RecursionError):
        engine._copy_model(sq.Model(knot))


def test_a_constructor_that_changes_a_setting_is_refused():
    """As scikit-learn's `clone`: the copy would differ from the model."""

    class Changing(Nest):
        def __init__(self, inner=None, kind=None):
            super().__init__(inner, [kind])

    class Dropping(Nest):
        def get_params(self):
            params = super().get_params()
            return params if self.kind else {}

        def __init__(self, inner=None, kind=None):
            super().__init__(inner)

    dropping = Dropping()
    dropping.kind = "set later"
    for model, kind in [(Changing(), "Changing"), (dropping, "Dropping")]:
        with pytest.raises(SqlearnError) as caught:
            engine._copy_model(sq.Model(Nest(model)))
        name = "kind" if kind == "Changing" else "inner"
        assert str(caught.value) == (
            f"a {kind} cannot be copied: its constructor does not keep the setting "
            f"'{name}' as given. Why: A copy is built from a model's settings, so it "
            f"would differ from the model. Fix: store {name} unchanged in "
            f"{kind}.__init__."
        )


def test_a_copy_of_a_subclass_is_of_that_subclass():
    """Whatever its constructor takes, and what else it holds is kept."""

    class Named(sq.Model):
        def __init__(self, name):
            super().__init__(LogisticRegression().fit(X, Y), feed="pandas")
            vars(self)["name"] = name

    model = Named("mine")
    copied = engine._copy_model(model)
    assert type(copied) is Named
    assert (copied.name, copied.feed) == ("mine", "pandas")
    assert copied.estimator is not model.estimator
    assert not engine._is_trained(copied.estimator)
    assert engine._is_trained(model.estimator)


def test_a_class_among_the_settings_stays_that_class():
    """A class is a setting, not a model to rebuild."""
    copied = engine._copy_model(sq.Model(Nest(kind=LogisticRegression)))
    assert copied.estimator.kind is LogisticRegression


def test_a_model_without_get_params_is_copied_whole():
    """By `copy.deepcopy`: its lists are its own."""
    model = sq.Model(Plain([3.0]))
    copied = engine._copy_model(model)
    assert type(copied.estimator) is Plain
    assert copied.estimator.weights == [3.0]
    assert copied.estimator.weights is not model.estimator.weights


def test_a_model_nested_in_itself_is_refused():
    """Never endless, never a crash; the model is as it was."""
    knot = Nest()
    knot.inner = {"back": [knot]}
    with pytest.raises(SqlearnError) as caught:
        engine._copy_model(sq.Model(knot))
    assert str(caught.value) == (
        "a Nest cannot be copied: it is nested in itself. Why: A copy is built from a "
        "model's settings and what they hold, which has no end here. Fix: take it out "
        "of its own settings."
    )
    assert knot.inner["back"][0] is knot


def test_a_list_nested_in_itself_among_the_settings_is_refused():
    """What is named is what has no end, not the model that holds it."""
    endless = []
    endless.append(endless)
    with pytest.raises(SqlearnError, match=r"^a list cannot be copied: it is nested"):
        engine._copy_model(sq.Model(Nest(endless)))


def test_one_model_in_two_settings_is_not_nested_in_itself():
    """Copied once for each."""
    shared = LogisticRegression(C=0.1)
    copied = engine._copy_model(sq.Model(Nest(shared, shared))).estimator
    assert copied.inner.C == copied.kind.C == 0.1


def test_models_nested_deep_are_copied():
    """No limit of sqlearn's own, nor a crash, far past Python's recursion."""
    nest = Nest()
    for _ in range(20_000):
        nest = Nest(nest)
    copied = engine._copy_model(sq.Model(nest)).estimator
    depth = 0
    while copied.inner is not None:
        copied = copied.inner
        depth += 1
    assert depth == 20_000
    # Taken apart from the top, so no deallocation nests as deep.
    for top in (nest, copied):
        while top is not None:
            top.inner, top = None, top.inner


class Raising:
    """A model whose attribute `name` raises `error` when read; one named in
    `calls` raises when called."""

    def __init__(self, name, error, calls=False):
        self._raising = (name, error, calls)

    def __getattribute__(self, name):
        """Raise for the broken name, and read any other."""
        broken, error, calls = object.__getattribute__(self, "_raising")
        if name != broken:
            return object.__getattribute__(self, name)
        if not calls:
            raise error

        def call(*_, **__):
            raise error

        return call

    def fit(self, x, y):
        """Do nothing."""

    def predict(self, x):
        """Do nothing."""


@pytest.mark.parametrize("error", [ValueError("mine"), KeyboardInterrupt()])
@pytest.mark.parametrize(
    ("name", "calls", "ask"),
    [
        ("fit", False, sq.Model),
        ("predict", False, engine._is_model),
        ("fit", False, engine._as_model),
        ("is_fitted", False, engine._is_trained),
        ("is_fitted", True, engine._is_trained),
        ("__sklearn_is_fitted__", True, engine._is_trained),
        ("__sklearn_clone__", False, lambda m: engine._copy_model(sq.Model(m))),
        ("__sklearn_clone__", True, lambda m: engine._copy_model(sq.Model(m))),
        ("get_params", False, lambda m: engine._copy_model(sq.Model(m))),
        ("get_params", True, lambda m: engine._copy_model(sq.Model(m))),
    ],
)
def test_what_a_users_object_raises_passes_through(name, calls, ask, error):
    """The very exception, whatever it is; an AttributeError alone is a
    method missing."""
    with pytest.raises(type(error)) as caught:
        ask(Raising(name, error, calls))
    assert caught.value is error


def test_a_repr_that_raises_passes_through():
    """An estimator's own error, not sqlearn's; the model is still made."""
    error = ValueError("mine")

    class Unprintable(Plain):
        def __repr__(self):
            raise error

    model = sq.Model(Unprintable())
    with pytest.raises(ValueError, match="mine") as caught:
        repr(model)
    assert caught.value is error
