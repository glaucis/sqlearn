/// @file
/// A model's settings: the forms, what is refused of the stream's settings,
/// each refusal's message, and how the settings are shown.
#include "core/error.hpp"
#include "feed/model.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <format>
// std::function, the type of a setting's repr: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <functional> // IWYU pragma: keep
#include <limits>
#include <string>
#include <string_view>
#include <vector>

namespace {

using sq::core::UserError;
using sq::feed::check_settings;
using sq::feed::model_repr;
using sq::feed::Setting;
using sq::feed::Stream;

/// Return a setting given, shown as `text`.
Setting given(Setting::Is is, double number, std::string_view text) {
    return {.is = is, .number = number, .wide = false, .repr = [shown = std::string(text)] {
                return shown;
            }};
}

/// Return a whole number given.
Setting whole(int number) {
    return given(Setting::Is::whole, static_cast<double>(number), std::to_string(number));
}

/// Return the message the settings are refused with.
std::string refusal(std::string_view feed, const Stream &stream) {
    try {
        check_settings(feed, stream);
    } catch (const UserError &error) {
        return error.message();
    }
    return "not refused";
}

/// A setting of the stream: its name and where it is held.
struct Named {
    std::string name;
    Setting Stream::*held;
};

} // namespace

TEST_CASE("the five forms are taken, with the stream's settings at their defaults", "[feed]") {
    for (const std::string feed : {"numpy", "pandas", "polars", "arrow", "stream"}) {
        CAPTURE(feed);
        CHECK(sq::feed::is_form(feed));
        CHECK(refusal(feed, {}) == "not refused");
    }
}

TEST_CASE("a form sqlearn does not know is refused, listing the five", "[feed]") {
    for (const std::string feed : {"torch", "", "Numpy", "numpy ", "numpy, pandas"}) {
        CAPTURE(feed);
        CHECK(!sq::feed::is_form(feed));
    }
    CHECK(refusal("torch", {}) ==
          "feed='torch' is not a form sqlearn hands data to a model in. Why: The forms are numpy, "
          "pandas, polars, arrow, stream. Fix: pass feed= one of them, or leave it out for numpy.");
}

TEST_CASE("a setting of the stream is refused with another form", "[feed]") {
    const std::vector<Named> settings{{"rows", &Stream::rows},
                                      {"megabytes", &Stream::megabytes},
                                      {"epochs", &Stream::epochs},
                                      {"shuffle", &Stream::shuffle},
                                      {"seed", &Stream::seed}};
    for (const auto &[name, held] : settings) {
        CAPTURE(name);
        Stream stream;
        stream.*held = whole(3);
        CHECK(refusal("pandas", stream) ==
              std::format("{0}=3 is a setting of the stream. Why: feed='pandas' hands the rows "
                          "over at once, not in batches. Fix: pass feed='stream' with {0}=, or "
                          "leave {0}= out.",
                          name));
    }
}

TEST_CASE("a setting given at its default is no setting of the stream's", "[feed]") {
    using Is = Setting::Is;
    Stream stream;
    stream.rows = given(Is::none, 0.0, "None");
    stream.epochs = whole(1);
    stream.shuffle = given(Is::boolean, 1.0, "True");
    stream.seed = whole(0);
    CHECK(refusal("numpy", stream) == "not refused");
    CHECK(model_repr("M()", "numpy", stream) == "Model(M())");

    // Nothing is no number: `None != 0`.
    stream.seed = given(Is::none, 0.0, "None");
    CHECK(refusal("numpy", stream).starts_with("seed=None is a setting of the stream."));
    stream.seed = given(Is::other, 0.0, "'0'");
    CHECK(refusal("numpy", stream).starts_with("seed='0' is a setting of the stream."));
}

TEST_CASE("rows and megabytes together are refused", "[feed]") {
    Stream stream;
    stream.rows = whole(4);
    stream.megabytes = whole(2);
    CHECK(refusal("stream", stream) ==
          "rows=4 and megabytes=2 both size the stream's batches. Why: A batch has one size. "
          "Fix: pass rows= or megabytes=, not both.");
}

TEST_CASE("a count below 1, or no whole number, is refused", "[feed]") {
    using Is = Setting::Is;
    const std::vector<Named> counts{
        {"rows", &Stream::rows}, {"megabytes", &Stream::megabytes}, {"epochs", &Stream::epochs}};
    const std::vector<Setting> refused{
        whole(0),
        whole(-1),
        given(Is::whole, -std::numeric_limits<double>::infinity(), "-10**400"),
        given(Is::number, 1.5, "1.5"),
        given(Is::number, 2.0, "2.0"),
        given(Is::boolean, 1.0, "True"),
        given(Is::other, 0.0, "'5'"),
    };
    for (const auto &[name, held] : counts) {
        CAPTURE(name);
        for (const Setting &setting : refused) {
            Stream stream;
            stream.*held = setting;
            CHECK(refusal("stream", stream) ==
                  std::format("{0}={1} is not a count. Why: The stream needs a whole number of at "
                              "least 1 for {0}. Fix: pass {0}= a positive int, or leave it out.",
                              name, setting.repr()));
        }
        for (const Setting &setting :
             {whole(1), whole(2), given(Is::whole, 0x1p63, "9223372036854775807")}) {
            Stream stream;
            stream.*held = setting;
            CHECK(refusal("stream", stream) == "not refused");
        }
    }
}

TEST_CASE("a count that 64 bits do not hold is refused", "[feed]") {
    const std::vector<Named> counts{
        {"rows", &Stream::rows}, {"megabytes", &Stream::megabytes}, {"epochs", &Stream::epochs}};
    Setting setting =
        given(Setting::Is::whole, std::numeric_limits<double>::infinity(), "9223372036854775808");
    setting.wide = true;
    for (const auto &[name, held] : counts) {
        CAPTURE(name);
        Stream stream;
        stream.*held = setting;
        CHECK(refusal("stream", stream) ==
              std::format("{0}=9223372036854775808 does not fit in 64 bits. Why: The stream holds "
                          "{0} as a 64-bit signed integer. Fix: pass {0}= an int from 1 to "
                          "9223372036854775807, or leave it out.",
                          name));
    }
    // One below the least is no count, however wide.
    setting = given(Setting::Is::whole, -std::numeric_limits<double>::infinity(), "-10**400");
    setting.wide = true;
    Stream stream;
    stream.rows = setting;
    CHECK(refusal("stream", stream).starts_with("rows=-10**400 is not a count."));
}

TEST_CASE("rows and megabytes may be none, epochs may not", "[feed]") {
    const Setting none = given(Setting::Is::none, 0.0, "None");
    Stream stream;
    stream.rows = none;
    stream.megabytes = none;
    CHECK(refusal("stream", stream) == "not refused");
    stream.epochs = none;
    CHECK(refusal("stream", stream).starts_with("epochs=None is not a count."));
}

TEST_CASE("a setting's repr is asked only when it is shown", "[feed]") {
    int asked = 0;
    Stream stream;
    stream.rows = {.is = Setting::Is::whole, .number = 1.0, .wide = false, .repr = [&asked] {
                       ++asked;
                       return std::string("1");
                   }};
    check_settings("stream", stream);
    CHECK(asked == 0);
    CHECK(model_repr("M()", "stream", stream) == "Model(M(), feed='stream', rows=1)");
    CHECK(asked == 1);
}

TEST_CASE("a model shows what differs from the defaults, in the signature's order", "[feed]") {
    CHECK(model_repr("M(C=0.1)", "numpy", {}) == "Model(M(C=0.1))");
    CHECK(model_repr("M()", "pandas", {}) == "Model(M(), feed='pandas')");
    Stream stream;
    stream.megabytes = whole(4);
    stream.epochs = whole(3);
    stream.shuffle = given(Setting::Is::boolean, 0.0, "False");
    stream.seed = whole(2);
    CHECK(model_repr("M()", "stream", stream) ==
          "Model(M(), feed='stream', megabytes=4, epochs=3, shuffle=False, seed=2)");
}

TEST_CASE("shuffle must be a bool, whatever the form", "[feed]") {
    using Is = Setting::Is;
    for (const Setting &setting : {whole(1), whole(0), given(Is::number, 1.0, "1.0"),
                                   given(Is::none, 0.0, "None"), given(Is::other, 0.0, "'no'")}) {
        Stream stream;
        stream.shuffle = setting;
        CHECK(refusal("stream", stream) ==
              std::format("shuffle={} is not True or False. Why: The stream needs to know "
                          "whether each epoch is in a new order. Fix: pass shuffle=True or "
                          "shuffle=False, or leave it out.",
                          setting.repr()));
    }
    Stream stream;
    stream.shuffle = whole(1); // equal to the default, as Python's `1 == True`
    CHECK(refusal("numpy", stream).starts_with("shuffle=1 is not True or False."));
    stream.shuffle = given(Is::boolean, 0.0, "False");
    CHECK(refusal("stream", stream) == "not refused");
}

TEST_CASE("seed must be a whole number of 64 bits, whatever the form", "[feed]") {
    using Is = Setting::Is;
    for (const Setting &setting : {given(Is::boolean, 0.0, "False"), given(Is::number, 0.0, "0.0"),
                                   given(Is::none, 0.0, "None"), given(Is::other, 0.0, "'x'")}) {
        Stream stream;
        stream.seed = setting;
        CHECK(refusal("stream", stream) ==
              std::format("seed={} is not an int. Why: The stream needs a whole number for "
                          "seed. Fix: pass seed= an int, or leave it out.",
                          setting.repr()));
    }
    Stream stream;
    stream.seed = given(Is::boolean, 0.0, "False"); // equal to the default
    CHECK(refusal("numpy", stream).starts_with("seed=False is not an int."));
    stream.seed = whole(-1);
    CHECK(refusal("stream", stream) == "not refused");
    stream.seed.wide = true;
    CHECK(refusal("stream", stream) ==
          "seed=-1 does not fit in 64 bits. Why: DuckDB hashes the seed as a 64-bit signed "
          "integer. Fix: pass seed= an int from -9223372036854775808 to 9223372036854775807, or "
          "leave it out.");
}
