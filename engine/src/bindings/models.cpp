/// @file
/// Models from other libraries in Python: the rules of `sq.Model`'s settings
/// are the engine's (`feed/model.hpp`); what only the user's object can say
/// (whether it has `fit`, whether it is trained, what an untrained copy of it
/// is built from) is asked here. No lock is held while it is: its methods and
/// its `repr` are the user's code, and what they raise passes through.
#include "bindings/models.hpp"

#include "bindings/guard.hpp"
#include "bindings/settings.hpp"
#include "core/error.hpp"
#include "feed/model.hpp"

#include <Python.h>
#include <nanobind/nanobind.h>

#include <cstddef>
#include <format>
// std::function, the type of a setting's repr: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <functional> // IWYU pragma: keep
#include <limits>
#include <optional>
#include <string>
// std::string_view, what article() gives: include-what-you-use counts it used,
// misc-include-cleaner does not.
#include <string_view> // IWYU pragma: keep
#include <unordered_set>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// Return `sq.Model`, which `_model.py` defines.
/// @return The class.
nb::object model_type() {
    return nb::module_::import_("sqlearn._model").attr("Model");
}

/// Say whether an object is a `sq.Model`.
/// @param object The object.
/// @return True for one, or one of a subclass.
bool is_wrapped(nb::handle object) {
    const int answer = PyObject_IsInstance(object.ptr(), model_type().ptr());
    if (answer < 0) {
        throw nb::python_error();
    }
    return answer == 1;
}

/// Say whether an object has a method, read and not called.
/// @param object The object.
/// @param method The method's name.
/// @return True when it has a callable attribute of that name.
bool has_method(nb::handle object, const char *method) {
    return nb::isinstance<nb::callable>(attribute_or_none(object, method));
}

/// Return a class's own name, for a message.
/// @param type The class.
/// @return `LogisticRegression`.
std::string class_name(nb::handle type) {
    return printable(nb::getattr(type, "__name__"));
}

/// Refuse an estimator that is no model: a `sq.Model`, which wraps one; an
/// object without `fit` or `predict`; or a model's class in place of a model.
/// @param estimator The estimator.
/// @throws core::UserError Naming its type, or the class itself, and what it
///         lacks; or saying to call the class.
void check_estimator(nb::handle estimator) {
    if (is_wrapped(estimator)) {
        const std::string kind = type_kind(estimator);
        throw core::UserError(
            std::format("a{} {} is a model already.", article(kind), kind),
            "A model is wrapped once, and its settings are read-only.",
            "wrap its estimator again to change them: sq.Model(m.estimator, feed=...).");
    }
    const bool is_class = PyType_Check(estimator.ptr()) != 0;
    std::string lacks;
    for (const char *const method : {"fit", "predict"}) {
        if (!has_method(estimator, method)) {
            lacks += lacks.empty() ? "no " : " and no ";
            lacks += method;
        }
    }
    if (!lacks.empty()) {
        const std::string kind = is_class ? class_name(estimator) : type_kind(estimator);
        const std::string shown = is_class ? std::format("the class {}", kind)
                                           : std::format("a{} {}", article(kind), kind);
        throw core::UserError(std::format("{} is not a model: it has {}.", shown, lacks),
                              "A model needs fit(X, y) and predict(X), as scikit-learn's do.",
                              "pass a model, such as sklearn.linear_model.LogisticRegression().");
    }
    if (is_class) {
        const std::string name = class_name(estimator);
        throw core::UserError(std::format("{} is a class, not a model.", name),
                              "A model is an object made from its class, which holds its settings.",
                              std::format("call it: {}().", name));
    }
}

/// Return a setting of the stream as the engine reads it.
/// @param value The value given; it must outlive the result.
/// @return Its classification: a bool for Python's and numpy's, as a step's
///         `keep`; a whole number for Python's int alone, so numpy's are
///         refused.
feed::Setting setting_of(nb::handle value) {
    using Is = feed::Setting::Is;
    feed::Setting out{.is = Is::other, .number = 0.0, .wide = false, .repr = [value] {
                          return repr_text(value);
                      }};
    if (value.is_none()) {
        out.is = Is::none;
    } else if (is_bool(value)) {
        out.is = Is::boolean;
        out.number = nb::cast<bool>(nb::bool_(value)) ? 1.0 : 0.0;
    } else if (nb::isinstance<nb::int_>(value)) {
        out.is = Is::whole;
        int past = 0; // which way it is past 64 bits, if it is
        const long long whole = PyLong_AsLongLongAndOverflow(value.ptr(), &past);
        if (PyErr_Occurred() != nullptr) {
            throw nb::python_error();
        }
        out.wide = past != 0;
        out.number =
            out.wide ? past * std::numeric_limits<double>::infinity() : static_cast<double>(whole);
    } else if (nb::isinstance<nb::float_>(value)) {
        out.is = Is::number;
        out.number = PyFloat_AsDouble(value.ptr());
    }
    return out;
}

/// Refuse an estimator that is no model, a form sqlearn does not know, and
/// settings the form does not take: what `sq.Model` checks when it is made.
/// @param estimator The estimator.
/// @param form The form.
/// @param rows The rows in each batch, or None.
/// @param megabytes About how large each batch is, or None.
/// @param epochs How many times the rows are streamed.
/// @param shuffle Whether each epoch is in a new order.
/// @param seed The seed of that order.
void model_check(nb::handle estimator, nb::handle form, nb::handle rows, nb::handle megabytes,
                 nb::handle epochs, nb::handle shuffle, nb::handle seed) {
    guarded([&] {
        check_estimator(estimator);
        const std::string name = nb::isinstance<nb::str>(form) ? printable(form) : std::string();
        if (!feed::is_form(name)) {
            throw feed::unknown_form(repr_text(form)); // no str, or one Python quotes its way
        }
        feed::check_settings(name, {.rows = setting_of(rows),
                                    .megabytes = setting_of(megabytes),
                                    .epochs = setting_of(epochs),
                                    .shuffle = setting_of(shuffle),
                                    .seed = setting_of(seed)});
    });
}

/// Return a `sq.Model`'s `repr`.
/// @param model The model.
/// @return The estimator's own `repr` and what differs from the defaults.
nb::str model_repr(nb::handle model) {
    return guarded([&] {
        // Kept while the settings below read them.
        const nb::object rows = model.attr("rows");
        const nb::object megabytes = model.attr("megabytes");
        const nb::object epochs = model.attr("epochs");
        const nb::object shuffle = model.attr("shuffle");
        const nb::object seed = model.attr("seed");
        const std::string shown =
            feed::model_repr(repr_text(model.attr("estimator")), printable(model.attr("feed")),
                             {.rows = setting_of(rows),
                              .megabytes = setting_of(megabytes),
                              .epochs = setting_of(epochs),
                              .shuffle = setting_of(shuffle),
                              .seed = setting_of(seed)});
        return nb::str(shown.c_str(), shown.size());
    });
}

/// Return a model wrapped in `sq.Model`; a `sq.Model` as it is.
/// @param object A `sq.Model`, or an object with `fit` and `predict`.
/// @return The model.
nb::object as_model(nb::handle object) {
    return guarded([&] { return is_wrapped(object) ? nb::borrow(object) : model_type()(object); });
}

/// Say whether an object is a model: a `sq.Model`, or one with `fit` and
/// `predict`, neither called. A model's class is one too, so that `sq.Model`
/// refuses it saying to call it.
/// @param object The object.
/// @return True for a model.
bool is_model(nb::handle object) {
    return guarded([&] {
        return is_wrapped(object) || (has_method(object, "fit") && has_method(object, "predict"));
    });
}

/// Say whether a name is one a trained model holds what it learned under, by
/// scikit-learn's rule: public, and ending in an underscore.
/// @param name An attribute's name.
/// @return True for `coef_`.
bool is_learned_name(nb::handle name) {
    if (!nb::isinstance<nb::str>(name)) {
        return false;
    }
    const std::string text = printable(name);
    return text.ends_with('_') && !text.starts_with('_');
}

/// Say whether a model is trained, by its own rule and without its library:
/// its `__sklearn_is_fitted__()` when it has one (scikit-learn, LightGBM),
/// else its `is_fitted()` (CatBoost), else whether it has a public attribute
/// ending in `_`.
/// @param object The model, or the `sq.Model` around it.
/// @return True when it is trained.
bool is_trained(nb::handle object) {
    return guarded([&] {
        const nb::object estimator =
            is_wrapped(object) ? nb::object(object.attr("estimator")) : nb::borrow(object);
        for (const char *const method : {"__sklearn_is_fitted__", "is_fitted"}) {
            const nb::object check = attribute_or_none(estimator, method);
            if (nb::isinstance<nb::callable>(check)) {
                return nb::cast<bool>(nb::bool_(check()));
            }
        }
        const nb::object attributes = attribute_or_none(estimator, "__dict__");
        if (attributes.is_none()) {
            return false;
        }
        for (const nb::handle name : nb::list(attributes)) {
            if (is_learned_name(name)) {
                return true;
            }
        }
        return false;
    });
}

/// Return a model's settings, its nested models' left inside them.
/// @param get_params Its `get_params`.
/// @return What it gives, asked with `deep=False` when it takes it.
nb::object settings_from(const nb::object &get_params) {
    try {
        return get_params(nb::arg("deep") = false);
    } catch (const nb::python_error &error) {
        if (!error.matches(PyExc_TypeError)) {
            throw;
        }
    }
    return get_params(); // one that takes no `deep`
}

/// The names a model's settings or a dict's values are held under.
using Names = std::vector<nb::object>;

/// A model, or a container of a model's settings, half copied: what it holds,
/// and the copies made so far.
class HalfCopied {
public:
    /// Start copying one.
    /// @param original The model or the container.
    /// @param names The names of what it holds: a model's settings, a dict's
    ///        keys; nothing for a sequence or a set.
    /// @param held What it holds, in order.
    HalfCopied(nb::object original, std::optional<Names> names, std::vector<nb::object> held)
        : original_(std::move(original)), names_(std::move(names)), held_(std::move(held)) {}

    /// Return the model or the container.
    /// @return It, kept alive by this.
    [[nodiscard]] nb::handle original() const noexcept { return original_; }

    /// Say whether everything it holds is copied.
    /// @return True once `build` may be called.
    [[nodiscard]] bool is_done() const noexcept { return copies_.size() == held_.size(); }

    /// Return the next thing to copy, when there is one.
    /// @return It.
    [[nodiscard]] const nb::object &next() const { return held_.at(copies_.size()); }

    /// Take the copy of `next()`.
    /// @param copy The copy.
    void take(nb::object copy) { copies_.push_back(std::move(copy)); }

    /// Build the copy from the copies of what it holds.
    /// @return A new model of the same class, untrained, or a new container
    ///         of the same type.
    [[nodiscard]] nb::object build() const {
        const nb::handle type = original_.type();
        if (!names_) {
            nb::list copies;
            for (const nb::object &copy : copies_) {
                copies.append(copy);
            }
            return type(copies);
        }
        nb::dict by_name;
        for (std::size_t i = 0; i < copies_.size(); ++i) {
            by_name[names_->at(i)] = copies_.at(i);
        }
        if (type.is(&PyDict_Type)) {
            return by_name;
        }
        // Called through Python's own, which refuses a name that is no str.
        const nb::tuple nothing = nb::make_tuple();
        nb::object built = nb::steal(PyObject_Call(type.ptr(), nothing.ptr(), by_name.ptr()));
        if (!built.is_valid()) {
            throw nb::python_error();
        }
        check_kept(built, *names_);
        return built;
    }

private:
    /// Refuse a new model that does not hold the very settings it was built
    /// from, as scikit-learn's `clone`: it would differ from the original.
    /// @param built The new model.
    /// @param names The names of the settings it was built from.
    /// @throws core::UserError Naming the class and the setting.
    void check_kept(const nb::object &built, const Names &names) const {
        nb::dict kept;
        for (const auto &[name, value] :
             pairs_of(settings_from(built.attr("get_params")).attr("items")())) {
            kept[name] = value;
        }
        for (std::size_t i = 0; i < copies_.size(); ++i) {
            const nb::object &name = names.at(i);
            if (kept.contains(name) && nb::object(kept[name]).is(copies_.at(i))) {
                continue;
            }
            const std::string kind = type_kind(built);
            throw core::UserError(
                std::format("a{} {} cannot be copied: its constructor does not keep the setting "
                            "{} as given.",
                            article(kind), kind, repr_text(name)),
                "A copy is built from a model's settings, so it would differ from the model.",
                std::format("store {} unchanged in {}.__init__.", printable(nb::str(name)), kind));
        }
    }

    nb::object original_;
    std::optional<Names> names_;
    std::vector<nb::object> held_;
    std::vector<nb::object> copies_;
};

/// Return a mapping's names and values, half copied.
/// @param original What they are of.
/// @param mapping The mapping, read by its `items()`.
/// @return It, with nothing copied yet.
HalfCopied half_copied(nb::handle original, const nb::object &mapping) {
    Names names;
    std::vector<nb::object> values;
    for (auto &[name, value] : pairs_of(mapping.attr("items")())) {
        names.push_back(std::move(name));
        values.push_back(std::move(value));
    }
    return {nb::borrow(original), std::move(names), std::move(values)};
}

/// Say whether a value is a list, tuple, set or frozenset itself, not of a
/// subclass, which may be built another way.
/// @param value The value.
/// @return True for one.
bool is_plain_container(nb::handle value) {
    const nb::handle type = value.type();
    return type.is(&PyList_Type) || type.is(&PyTuple_Type) || type.is(&PySet_Type) ||
           type.is(&PyFrozenSet_Type);
}

/// Start copying a value among a model's settings, when it is copied piece by
/// piece: a model by its settings, and a list, tuple, set, frozenset or dict
/// by what it holds, as scikit-learn's `clone`.
/// @param value The value.
/// @return It, with nothing copied yet; nothing for any other value.
std::optional<HalfCopied> opened(nb::handle value) {
    if (value.type().is(&PyDict_Type)) {
        return half_copied(value, nb::borrow(value));
    }
    if (is_plain_container(value)) {
        std::vector<nb::object> held;
        for (const nb::handle item : value) {
            held.push_back(nb::borrow(item));
        }
        return HalfCopied(nb::borrow(value), std::nullopt, std::move(held));
    }
    if (PyType_Check(value.ptr()) != 0) {
        return std::nullopt; // a class given as a setting is a setting, not a model
    }
    const nb::object get_params = attribute_or_none(value, "get_params");
    if (!nb::isinstance<nb::callable>(get_params)) {
        return std::nullopt;
    }
    return half_copied(value, settings_from(get_params));
}

/// What is being copied: each holds the next, the model itself first.
class Open {
public:
    /// Start copying what one of those open holds.
    /// @param half It, with nothing copied yet.
    void push(HalfCopied half) {
        inside_.insert(half.original().ptr());
        stack_.push_back(std::move(half));
    }

    /// Say whether a value is being copied: found again, it is nested in
    /// itself.
    /// @param value The value.
    /// @return True when it is.
    [[nodiscard]] bool holds(nb::handle value) const { return inside_.contains(value.ptr()); }

    /// Return the next thing to copy. Something must be open.
    /// @return It.
    [[nodiscard]] const nb::object &next() const { return stack_.back().next(); }

    /// Hand a copy to what holds it, and build each that has all its copies.
    /// @param copy The copy; not valid when none is made yet.
    /// @return The copy of the model itself once it is built; not valid
    ///         before.
    [[nodiscard]] nb::object hand_on(nb::object copy) {
        while (!stack_.empty()) {
            if (copy.is_valid()) {
                stack_.back().take(std::move(copy));
            }
            if (!stack_.back().is_done()) {
                return {};
            }
            copy = stack_.back().build();
            inside_.erase(stack_.back().original().ptr());
            stack_.pop_back();
        }
        return copy;
    }

private:
    std::vector<HalfCopied> stack_;
    /// The ids of those open, which the stack keeps alive.
    std::unordered_set<const void *> inside_;
};

/// Copy a value the way it says itself, by `__sklearn_clone__`, which every
/// estimator of scikit-learn's has: only it knows what else than its settings
/// a copy keeps (what `set_output` chose, the metadata requested), and
/// whether it stays trained (`FrozenEstimator`).
/// @param value The value.
/// @return The copy; not valid when it has no such method, or is a class.
nb::object own_copy(nb::handle value) {
    if (PyType_Check(value.ptr()) != 0) {
        return {};
    }
    const nb::object clone = attribute_or_none(value, "__sklearn_clone__");
    return nb::isinstance<nb::callable>(clone) ? clone() : nb::object();
}

/// Copy a model untrained, as scikit-learn's `clone`: its own way when it has
/// one (`own_copy`), then to whatever depth that way goes; else built again
/// from its settings, any model among them too, when it has `get_params`;
/// else copied by `copy.deepcopy`. Walked with a stack of its own, so models
/// that do not copy themselves may nest to any depth.
/// @param estimator The model.
/// @return The copy.
/// @throws core::UserError When it, or something it holds, is nested in
///         itself.
nb::object untrained(nb::handle estimator) {
    const nb::object deepcopy = nb::module_::import_("copy").attr("deepcopy");
    Open open;
    nb::object value = nb::borrow(estimator);
    while (true) {
        if (open.holds(value)) {
            const std::string kind = type_kind(value);
            throw core::UserError(
                std::format("a{} {} cannot be copied: it is nested in itself.", article(kind),
                            kind),
                "A copy is built from a model's settings and what they hold, which has no end "
                "here.",
                "take it out of its own settings.");
        }
        nb::object copy = own_copy(value);
        if (!copy.is_valid()) {
            if (auto half = opened(value)) {
                open.push(*std::move(half));
            } else {
                copy = deepcopy(value);
            }
        }
        copy = open.hand_on(std::move(copy));
        if (copy.is_valid()) {
            return copy;
        }
        value = open.next();
    }
}

/// Copy a `sq.Model`: its estimator untrained (`untrained`), everything else
/// kept.
/// @param model The model.
/// @return A new one of the same class. No constructor is called, as a
///         subclass's may take anything, so what else a subclass holds is
///         shared with the original, as `copy.copy` shares it.
nb::object copy_model(nb::handle model) {
    return guarded([&] {
        const nb::object estimator = untrained(model.attr("estimator"));
        check_estimator(estimator); // its own way to copy may give anything
        nb::object copied = nb::module_::import_("copy").attr("copy")(model);
        // Past the frozen class's refusal: nobody else holds the copy yet.
        if (PyObject_GenericSetAttr(copied.ptr(), nb::str("estimator").ptr(), estimator.ptr()) !=
            0) {
            throw nb::python_error();
        }
        return copied;
    });
}

} // namespace

void add_models(nb::module_ &m) {
    m.def("model_check", &model_check, nb::arg("estimator").none(), nb::arg("feed").none(),
          nb::arg("rows").none(), nb::arg("megabytes").none(), nb::arg("epochs").none(),
          nb::arg("shuffle").none(), nb::arg("seed").none(),
          nb::sig("def model_check(estimator: object, feed: object, rows: object, "
                  "megabytes: object, epochs: object, shuffle: object, seed: object) -> None"),
          "Refuse an estimator that is no model, and settings it cannot be handed data with.");
    m.def("model_repr", &model_repr, nb::arg("model"),
          nb::sig("def model_repr(model: object) -> str"),
          "Return a Model's repr: the estimator's own and what differs from the defaults.");
    m.def("_as_model", &as_model, nb::arg("object").none(),
          "Return a model wrapped in Model; a Model as it is.");
    m.def("_is_model", &is_model, nb::arg("object").none(),
          "Say whether an object is a Model, or has fit and predict; neither is called.");
    m.def("_is_trained", &is_trained, nb::arg("object").none(),
          "Say whether a model, or the one inside a Model, is trained, by its own rule.");
    m.def("_copy_model", &copy_model, nb::arg("model"),
          "Copy a Model with its settings, its estimator untrained.");
}

} // namespace sq::bindings
