/// @file
/// The settings of sqlearn's own steps, read from their Python objects
/// (`settings.hpp`): every rule is the engine's (`steps::check_part`,
/// `check_range`, `check_fill`, `check_indicator`); the bindings classify
/// what Python holds and convert it.
#include "bindings/settings.hpp"

#include "agg/agg.hpp"
#include "bindings/expressions.hpp"
#include "bindings/guard.hpp"
#include "bindings/names.hpp"
#include "core/expects.hpp"
#include "expr/tree.hpp"
#include "group/group.hpp"
#include "step/step.hpp"
#include "steps/impute.hpp"
#include "steps/onehot.hpp"
#include "steps/scale.hpp"

// duckdb::Value, the constants the fill values hold: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include "duckdb/common/types/value.hpp" // IWYU pragma: keep

#include <Python.h>
#include <nanobind/nanobind.h>
// nanobind's casters for the arguments and the results, which the calls
// below use through templates, so no symbol of them is named here.
#include <nanobind/stl/string.h> // IWYU pragma: keep

#include <format>
// std::function, the type of Part::build and of a repr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <functional> // IWYU pragma: keep
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace sq::bindings {

namespace {

/// Return a UTF-8 text as a Python str.
/// @param text The text.
/// @return The str.
nb::str py_str(std::string_view text) {
    return nb::str(text.data(), text.size());
}

/// The setting that takes the method's own centre, spread or feature range
/// (the old `DEFAULT`).
constexpr std::string_view default_setting = "default";

/// Say whether a setting is `"default"`.
/// @param value The setting.
/// @return True for a str equal to it.
bool is_default(nb::handle value) {
    return nb::isinstance<nb::str>(value) && value.equal(py_str(default_setting));
}

/// Return a centre or spread as the step stores it, checked by the engine
/// (steps::check_part): None, `"default"`, or the aggregate, the one of
/// `sq.agg` for a name. The GIL must be held.
/// @param setting `center` or `spread`.
/// @param value The value given.
/// @return The setting.
nb::object part_setting(std::string_view setting, nb::handle value) {
    const steps::GivenPart given{
        .none = value.is_none(), .item = classify(value), .aggregate = aggregate_of(value)};
    const steps::CheckedPart checked = steps::check_part(setting, given);
    switch (checked.is) {
    case steps::CheckedPart::Is::none:
        return nb::none();
    case steps::CheckedPart::Is::method:
        return py_str(default_setting);
    case steps::CheckedPart::Is::aggregate:
        break;
    }
    if (checked.named && checked.aggregate) {
        return nb::module_::import_("sqlearn.agg").attr(py_str(checked.aggregate->name()));
    }
    return nb::borrow(value);
}

/// Return a feature range as the step stores it, checked by the engine
/// (steps::check_range): `"default"`, or a tuple of the two numbers given.
/// The GIL must be held.
/// @param value The value given.
/// @return The setting.
nb::object range_setting(nb::handle value) {
    steps::GivenRange given{.none = value.is_none(), .item = classify(value), .items = {}};
    std::vector<nb::object> items;
    if (given.item.is == agg::Given::Is::sequence) {
        for (const nb::handle item : value) {
            items.push_back(nb::borrow(item));
            given.items.push_back(classify(item));
        }
    }
    if (!steps::check_range(given)) {
        return py_str(default_setting);
    }
    return nb::make_tuple(items.front(), items.back());
}

/// A scaler's centre, spread and feature range as the step stores them.
struct ScaleSettings {
    nb::object center;
    nb::object spread;
    nb::object feature_range;
};

/// Check a scaler's centre, spread and feature range, in that order, and
/// return each as the step stores it (`part_setting`, `range_setting`). The
/// GIL must be held.
/// @param center The centre given.
/// @param spread The spread given.
/// @param feature_range The feature range given.
/// @return The three.
ScaleSettings checked_settings(nb::handle center, nb::handle spread, nb::handle feature_range) {
    ScaleSettings out;
    out.center = part_setting("center", center);
    out.spread = part_setting("spread", spread);
    out.feature_range = range_setting(feature_range);
    return out;
}

/// Check a scaler's centre, spread and feature range (`checked_settings`).
/// @param center The centre given.
/// @param spread The spread given.
/// @param feature_range The feature range given.
/// @return The three, as the step stores them.
nb::tuple scale_settings(nb::handle center, nb::handle spread, nb::handle feature_range) {
    return guarded([&] {
        const ScaleSettings checked = checked_settings(center, spread, feature_range);
        return nb::make_tuple(checked.center, checked.spread, checked.feature_range);
    });
}

/// Return a centre or spread as the engine's scaler takes it, from a
/// setting `part_setting` stored. The GIL must be held.
/// @param setting The setting: None, `"default"` or an aggregate.
/// @param own The method's own.
/// @return Nothing for None, `own` for `"default"`, the aggregate
///     otherwise, built by the user's own build for one of the user's own.
std::optional<steps::Part> part_of(nb::handle setting, std::optional<steps::Part> own) {
    if (setting.is_none()) {
        return std::nullopt;
    }
    if (is_default(setting)) {
        return own;
    }
    auto aggregate = aggregate_of(setting);
    SQ_EXPECTS(aggregate.has_value());
    steps::Part part{.aggregate = *std::move(aggregate), .build = {}};
    if (part.aggregate.kind() == agg::Kind::user) {
        // The user's own build, called with the GIL taken back (the
        // compositor runs with it released), its expression bridged as G1's.
        part.build = [called = nb::borrow(setting)](expr::Tree x) {
            const nb::gil_scoped_acquire acquire;
            return from_python(called(to_python(*x)));
        };
    }
    return part;
}

/// Return a scaler's centre, spread and feature range, read from its
/// settings, checked again (a setting changed after it was made is refused
/// as when given). The GIL must be held.
/// @param object The step.
/// @return Its parts.
steps::Parts parts_of(nb::handle object) {
    const nb::object fallback = py_str(default_setting);
    const ScaleSettings checked = checked_settings(nb::getattr(object, "center", fallback),
                                                   nb::getattr(object, "spread", fallback),
                                                   nb::getattr(object, "feature_range", fallback));
    steps::Parts standard = steps::Parts::standard();
    steps::Parts parts{.center = part_of(checked.center, std::move(standard.center)),
                       .spread = part_of(checked.spread, std::move(standard.spread)),
                       .feature_range = std::nullopt};
    if (!is_default(checked.feature_range)) {
        std::vector<double> ends;
        for (const nb::handle end : checked.feature_range) {
            ends.push_back(nb::cast<double>(nb::float_(end)));
        }
        parts.feature_range = std::pair{ends.at(0), ends.at(1)};
    }
    return parts;
}

/// Return a fill value as the engine's checks read it (steps::GivenFill):
/// None, an aggregate, an expression and the constant it holds, or any other
/// value and the constant DuckDB makes of it. The GIL must be held.
/// @param value The value given.
/// @return Its classification.
steps::GivenFill given_fill(nb::handle value) {
    steps::GivenFill given{.is = steps::GivenFill::Is::value,
                           .item = classify(value),
                           .aggregate = aggregate_of(value),
                           .constant = std::nullopt,
                           .text = {}};
    if (value.is_none()) {
        given.is = steps::GivenFill::Is::none;
    } else if (given.aggregate) {
        given.is = steps::GivenFill::Is::aggregate;
    } else if (is_expression(value, expression_type())) {
        given.is = steps::GivenFill::Is::expression;
        given.constant = constant_of(*from_python(value));
        given.text = printable(nb::str(value));
    } else {
        try {
            given.constant = constant_of(*constant_from_python(value));
        } catch (nb::python_error &e) {
            // A value DuckDB makes no constant of: the engine refuses it.
            if (!e.matches(PyExc_TypeError)) {
                throw;
            }
        }
    }
    return given;
}

/// Return a fill value as the step stores it, checked by the engine
/// (steps::check_fill): None, the aggregate (the one of `sq.agg` for a
/// name), `sq.fn.const(...)` for a text given as a constant that names an
/// aggregate, or the value as given. The GIL must be held.
/// @param value The value given.
/// @param constant Whether it was given to `sq.impute.constant`.
/// @return The setting.
nb::object fill_setting(nb::handle value, bool constant) {
    const steps::Fill fill = steps::check_fill(given_fill(value), constant);
    if (fill.named && fill.aggregate) {
        return nb::module_::import_("sqlearn.agg").attr(py_str(fill.aggregate->aggregate.name()));
    }
    if (fill.literal && !is_expression(value, expression_type())) {
        return to_python(*constant_from_python(value));
    }
    return nb::borrow(value);
}

/// Check an imputer's columns and fill value, and return each as the step
/// stores it: a dict's keys as its columns (refused beside other `cols=`, or
/// beside the indicator) and each of its values checked, or `cols` as given
/// and the value checked.
/// @param cols The columns given.
/// @param value The fill value, or a dict of column to fill value.
/// @param constant Whether the value was given to `sq.impute.constant`.
/// @param indicator The `indicator` setting, refused unless a bool
///     (steps::check_indicator).
/// @return `(cols, value)`.
nb::tuple impute_settings(nb::handle cols, nb::handle value, bool constant, nb::handle indicator) {
    return guarded([&] {
        const bool indicated = steps::check_indicator(classify(indicator));
        if (constant || !is_mapping(value)) {
            return nb::make_tuple(cols, fill_setting(value, constant));
        }
        steps::check_dict_indicator(indicated, [value] { return repr_text(value); });
        std::vector<std::string> keys;
        nb::list names;
        nb::dict stored;
        for (const auto &[key, one] : pairs_of(nb::borrow(value))) {
            const nb::str name = nb::str(key);
            keys.push_back(utf8(name, "column name"));
            names.append(name);
            stored[name] = fill_setting(one, false);
        }
        steps::check_dict_cols(
            keys, cols.is_none() ? std::nullopt : group::column_names(names_given(cols)),
            !cols.is_none(), [value] { return repr_text(value); },
            [cols] { return repr_text(cols); });
        return nb::make_tuple(names, stored);
    });
}

/// Return a fill value as the engine's imputer takes it, from a setting
/// `fill_setting` stored, checked again (a setting changed after it was made
/// is refused as when given). The GIL must be held.
/// @param setting The setting.
/// @return The fill value, built by the user's own build for one of the
///     user's own aggregates.
steps::Fill fill_of(nb::handle setting) {
    steps::Fill fill = steps::check_fill(given_fill(setting), false);
    if (fill.aggregate && fill.aggregate->aggregate.kind() == agg::Kind::user) {
        // The user's own build, called with the GIL taken back (the
        // compositor runs with it released), its expression bridged as G1's.
        fill.aggregate->build = [called = nb::borrow(setting)](expr::Tree x) {
            const nb::gil_scoped_acquire acquire;
            return from_python(called(to_python(*x)));
        };
    }
    return fill;
}

/// Return an imputer as the engine takes it, read from its settings. The
/// GIL must be held.
/// @param object The step.
/// @param settings Its `cols`, `keep` and `suffix`.
/// @return The C++ step: a dict's refuses the indicator.
std::unique_ptr<step::Step> impute_of(nb::handle object, Settings settings) {
    const nb::object value = nb::getattr(object, "value", py_str("median"));
    const bool indicator =
        steps::check_indicator(classify(nb::getattr(object, "indicator", nb::bool_(false))));
    if (!is_mapping(value)) {
        return std::make_unique<steps::Impute>(std::move(settings.cols), fill_of(value),
                                               settings.keep, std::move(settings.suffix),
                                               indicator);
    }
    std::vector<std::pair<std::string, steps::Fill>> by_column;
    for (const auto &[key, one] : pairs_of(value)) {
        by_column.emplace_back(utf8(nb::str(key), "column name"), fill_of(one));
    }
    return std::make_unique<steps::Impute>(std::move(by_column), settings.keep,
                                           std::move(settings.suffix), indicator);
}

} // namespace

bool is_mapping(nb::handle value) {
    const nb::object mapping = nb::module_::import_("collections.abc").attr("Mapping");
    const int answer = PyObject_IsInstance(value.ptr(), mapping.ptr());
    if (answer < 0) {
        throw nb::python_error();
    }
    return answer == 1;
}

std::vector<std::pair<nb::object, nb::object>> pairs_of(const nb::object &given) {
    const nb::object items = is_mapping(given) ? given.attr("items")() : given;
    std::vector<std::pair<nb::object, nb::object>> out;
    for (const nb::handle item : items) {
        std::vector<nb::object> parts;
        if (nb::isinstance<nb::tuple>(item)) {
            for (const nb::handle part : item) {
                parts.push_back(nb::borrow(part));
            }
        }
        if (parts.size() == 2) {
            out.emplace_back(parts.front(), parts.back());
        } else {
            out.emplace_back(nb::none(), nb::none());
        }
    }
    return out;
}

namespace {

/// Read a step's `keep`: True or False (numpy's too), as `indicator` is, never
/// a value read by its truth. The GIL must be held.
/// @param object The step.
/// @return The setting; false when the step has none.
/// @throws core::UserError Naming the step and the value, when it is no bool.
bool keep_of(nb::handle object) {
    const nb::object given = nb::getattr(object, "keep", nb::bool_(false));
    if (is_bool(given)) {
        return nb::cast<bool>(nb::bool_(given));
    }
    const auto kind = native_kind(object);
    const std::string who =
        kind ? "sq." + *kind : printable(nb::getattr(object.type(), "__name__"));
    throw core::UserError(
        std::format("{} got keep={}, which is not True or False.", who, classify(given).repr()),
        "keep says whether to keep each column the step reads and add its output beside it.",
        "give keep=True or keep=False.");
}

} // namespace

Settings settings_of(nb::handle object) {
    Settings out;
    const nb::object cols = nb::getattr(object, "cols", nb::none());
    if (!cols.is_none()) {
        out.cols = selector_of(cols);
    }
    out.keep = keep_of(object);
    const nb::object suffix = nb::getattr(object, "suffix", nb::none());
    if (!suffix.is_none()) {
        out.suffix = utf8(suffix, "suffix");
    }
    return out;
}

std::optional<std::string> native_kind(nb::handle object) {
    const nb::object kind = nb::getattr(object.type(), native_attribute, nb::none());
    if (kind.is_none()) {
        return std::nullopt;
    }
    return utf8(kind, "built-in step's kind");
}

std::unique_ptr<step::Step> native_step(nb::handle object, std::string_view kind) {
    if (kind == "impute") {
        return impute_of(object, settings_of(object));
    }
    auto [cols, keep, suffix] = settings_of(object);
    if (kind == "scale.standard") {
        return std::make_unique<steps::Scale>(std::move(cols), keep, std::move(suffix),
                                              parts_of(object));
    }
    if (kind == "encode.onehot") {
        // An encoder takes no suffix: one set on the step is refused here.
        return std::make_unique<steps::OneHot>(std::move(cols), keep, suffix);
    }
    throw core::Error(std::format("the engine has no built-in step '{}'", kind),
                      "a class of sqlearn's names a step its engine does not build, a bug in "
                      "sqlearn",
                      core::report_line());
}

void add_settings(nb::module_ &m) {
    m.def("scale_settings", &scale_settings, nb::arg("center").none(), nb::arg("spread").none(),
          nb::arg("feature_range").none(),
          nb::sig("def scale_settings(center: object, spread: object, feature_range: object) -> "
                  "tuple[object, object, object]"),
          "Check a scaler's center, spread and feature_range, each as the step stores it.");
    m.def("impute_settings", &impute_settings, nb::arg("cols").none(), nb::arg("value").none(),
          nb::arg("constant"), nb::arg("indicator").none(),
          nb::sig("def impute_settings(cols: object, value: object, constant: bool, "
                  "indicator: object) -> tuple[object, object]"),
          "Check an imputer's indicator (a bool), columns and fill value (a dict of them\n"
          "too, refused with the indicator), each as the step stores it.");
}

} // namespace sq::bindings
