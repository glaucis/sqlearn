/// @file
/// The settings of a model from another library (spec §4.1 of
/// docs/specs/native-engine-g4-hand-overs.md): the forms its data can be
/// handed over in, the stream's settings, what is refused of them, and how
/// they are shown. No DuckDB and no Python: the bindings say what a user's
/// values are.
#pragma once

#include "core/error.hpp"

#include <cstdint>
#include <functional>
#include <string>
#include <string_view>

namespace sq::feed {

/// One setting as the user gave it.
struct Setting {
    /// What it is.
    enum class Is : std::uint8_t {
        none,    ///< Nothing: Python's None.
        whole,   ///< A whole number of a type for them: an int, no bool.
        boolean, ///< A bool, as 0 or 1.
        number,  ///< Any other number: a float.
        other,   ///< Anything else.
    };

    Is is = Is::none;
    /// Its value, for a number of any kind; one too large is an infinity.
    double number = 0.0;
    /// Whether it is a whole number that 64 bits, signed, do not hold.
    bool wide = false;
    /// Return it as `repr` writes it; asked only when it is shown, so it is
    /// set for every setting given.
    std::function<std::string()> repr;
};

/// The settings of the stream, at their defaults until given.
struct Stream {
    /// The rows in each batch.
    Setting rows;
    /// About how large each batch is.
    Setting megabytes;
    /// How many times the rows are streamed.
    Setting epochs{.is = Setting::Is::whole, .number = 1.0, .wide = false, .repr = {}};
    /// Whether each epoch is in a new order: a bool, true as 1.
    Setting shuffle{.is = Setting::Is::boolean, .number = 1.0, .wide = false, .repr = {}};
    /// The seed of that order.
    Setting seed{.is = Setting::Is::whole, .number = 0.0, .wide = false, .repr = {}};
};

/// Say whether a name is a form data is handed to a model in.
/// @param feed The name.
/// @return True for "numpy", "pandas", "polars", "arrow" and "stream".
[[nodiscard]] bool is_form(std::string_view feed);

/// Return the refusal of a form sqlearn does not know, listing those it does.
/// @param shown What was asked for, as `repr` writes it.
/// @return The error, to throw.
[[nodiscard]] core::UserError unknown_form(std::string_view shown);

/// Refuse settings a model cannot be handed its data with.
/// @param feed The form.
/// @param stream The stream's settings.
/// @throws core::UserError When `feed` is no form; when a setting is not at
///         its default and the form is not "stream"; when both `rows` and
///         `megabytes` are given; when one of them given, or `epochs`, is not
///         a whole number of at least 1 that 64 bits, signed, hold; when
///         `shuffle` is no bool; or when `seed` is not a whole number that 64
///         bits, signed, hold.
void check_settings(std::string_view feed, const Stream &stream);

/// Return a model's `repr`: the estimator's own, then each setting that is
/// not at its default, in the signature's order.
/// @param estimator The estimator's `repr`.
/// @param feed The form.
/// @param stream The stream's settings.
/// @return `Model(<estimator>, feed='stream', rows=500)`.
[[nodiscard]] std::string model_repr(std::string_view estimator, std::string_view feed,
                                     const Stream &stream);

} // namespace sq::feed
