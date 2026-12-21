/// @file
/// The settings of a model from another library: what is refused of them,
/// each refusal's message, and how they are shown (`model.hpp`).
#include "feed/model.hpp"

#include "core/error.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <format>
#include <string>
#include <string_view>

namespace sq::feed {

namespace {

/// The form whose settings a `Stream` holds.
constexpr std::string_view stream_form = "stream";

/// A setting of the stream by its keyword.
struct Named {
    std::string_view name;
    const Setting *setting;
};

/// How many settings a stream has.
constexpr std::size_t setting_count = 5;

/// Return the stream's settings by their keywords, in the signature's order.
/// @param stream The settings; they must outlive the result.
/// @return The five.
std::array<Named, setting_count> named(const Stream &stream) {
    return {{{.name = "rows", .setting = &stream.rows},
             {.name = "megabytes", .setting = &stream.megabytes},
             {.name = "epochs", .setting = &stream.epochs},
             {.name = "shuffle", .setting = &stream.shuffle},
             {.name = "seed", .setting = &stream.seed}}};
}

/// Say whether a setting is a number.
/// @param setting The setting.
/// @return True for a whole number and any other.
bool is_number(const Setting &setting) {
    return setting.is == Setting::Is::whole || setting.is == Setting::Is::boolean ||
           setting.is == Setting::Is::number;
}

/// Say whether two settings are equal, as Python's `==` has it: numbers by
/// their value, whatever their type, and nothing to nothing.
/// @param a A setting.
/// @param b Another.
/// @return True when they are; anything but a number or nothing never is.
bool same(const Setting &a, const Setting &b) {
    if (is_number(a) && is_number(b)) {
        return a.number == b.number;
    }
    return a.is == Setting::Is::none && b.is == Setting::Is::none;
}

/// Return the settings that are not at their defaults, as they are written in
/// a call.
/// @param stream The settings.
/// @param visit Called with each one's keyword and `<keyword>=<repr>`.
template <class Visit> void each_given(const Stream &stream, const Visit &visit) {
    const Stream defaults;
    const auto usual = named(defaults);
    const auto settings = named(stream);
    for (std::size_t i = 0; i < settings.size(); ++i) {
        const auto &[name, setting] = settings.at(i);
        if (!same(*setting, *usual.at(i).setting)) {
            visit(name, std::format("{}={}", name, setting->repr()));
        }
    }
}

/// Refuse a setting that is not a whole number of at least 1 that 64 bits,
/// signed, hold.
/// @param name Its keyword.
/// @param setting The setting.
/// @throws core::UserError When it is not.
void check_count(std::string_view name, const Setting &setting) {
    if (setting.is != Setting::Is::whole || setting.number < 1.0) {
        throw core::UserError(
            std::format("{}={} is not a count.", name, setting.repr()),
            std::format("The stream needs a whole number of at least 1 for {}.", name),
            std::format("pass {}= a positive int, or leave it out.", name));
    }
    if (setting.wide) {
        throw core::UserError(
            std::format("{}={} does not fit in 64 bits.", name, setting.repr()),
            std::format("The stream holds {} as a 64-bit signed integer.", name),
            std::format("pass {}= an int from 1 to 9223372036854775807, or leave it out.", name));
    }
}

/// Refuse a `shuffle` that is no bool: one read by its truth would take "no"
/// for true.
/// @param shuffle The setting.
/// @throws core::UserError When it is not.
void check_shuffle(const Setting &shuffle) {
    if (shuffle.is != Setting::Is::boolean) {
        throw core::UserError(std::format("shuffle={} is not True or False.", shuffle.repr()),
                              "The stream needs to know whether each epoch is in a new order.",
                              "pass shuffle=True or shuffle=False, or leave it out.");
    }
}

/// Refuse a `seed` that is not a whole number DuckDB's hash takes.
/// @param seed The setting.
/// @throws core::UserError When it is not whole, or 64 bits do not hold it.
void check_seed(const Setting &seed) {
    if (seed.is != Setting::Is::whole) {
        throw core::UserError(std::format("seed={} is not an int.", seed.repr()),
                              "The stream needs a whole number for seed.",
                              "pass seed= an int, or leave it out.");
    }
    if (seed.wide) {
        throw core::UserError(std::format("seed={} does not fit in 64 bits.", seed.repr()),
                              "DuckDB hashes the seed as a 64-bit signed integer.",
                              "pass seed= an int from -9223372036854775808 to "
                              "9223372036854775807, or leave it out.");
    }
}

} // namespace

bool is_form(std::string_view feed) {
    // The forms of `unknown_form`'s list.
    constexpr std::array<std::string_view, 5> forms{"numpy", "pandas", "polars", "arrow",
                                                    stream_form};
    return std::ranges::contains(forms, feed);
}

core::UserError unknown_form(std::string_view shown) {
    return {std::format("feed={} is not a form sqlearn hands data to a model in.", shown),
            "The forms are numpy, pandas, polars, arrow, stream.",
            "pass feed= one of them, or leave it out for numpy."};
}

void check_settings(std::string_view feed, const Stream &stream) {
    if (!is_form(feed)) {
        throw unknown_form(std::format("'{}'", feed));
    }
    if (feed != stream_form) {
        each_given(stream, [feed](std::string_view name, const std::string &shown) {
            throw core::UserError(
                std::format("{} is a setting of the stream.", shown),
                std::format("feed='{}' hands the rows over at once, not in batches.", feed),
                std::format("pass feed='stream' with {0}=, or leave {0}= out.", name));
        });
    }
    const bool by_rows = stream.rows.is != Setting::Is::none;
    const bool by_megabytes = stream.megabytes.is != Setting::Is::none;
    if (by_rows && by_megabytes) {
        throw core::UserError(std::format("rows={} and megabytes={} both size the stream's "
                                          "batches.",
                                          stream.rows.repr(), stream.megabytes.repr()),
                              "A batch has one size.", "pass rows= or megabytes=, not both.");
    }
    if (by_rows) {
        check_count("rows", stream.rows);
    }
    if (by_megabytes) {
        check_count("megabytes", stream.megabytes);
    }
    check_count("epochs", stream.epochs);
    check_shuffle(stream.shuffle);
    check_seed(stream.seed);
}

std::string model_repr(std::string_view estimator, std::string_view feed, const Stream &stream) {
    std::string out = std::format("Model({}", estimator);
    if (feed != "numpy") {
        out += std::format(", feed='{}'", feed);
    }
    each_given(stream, [&out](std::string_view /*name*/, const std::string &shown) {
        out += ", " + shown;
    });
    out += ')';
    return out;
}

} // namespace sq::feed
