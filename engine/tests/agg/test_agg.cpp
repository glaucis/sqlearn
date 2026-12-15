/// @file
/// The aggregates' catalogue: each by its name with its defaults, its params
/// merged and checked with the old `sq.agg`'s messages to the letter, printed
/// as the old `repr`, equal and hashed alike for the same name and params.
#include "agg/agg.hpp"

#include "core/error.hpp"

#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <array>
#include <limits>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): the quantiles and
// pairs below are the tests' data, each read where it stands.

namespace {

using sq::agg::Aggregate;
using sq::agg::Given;
using sq::agg::Kind;
using sq::agg::Param;
using sq::agg::Value;

/// Return the built-in aggregate of a name.
/// @param name A name the catalogue has.
/// @return The aggregate.
const Aggregate &builtin(std::string_view name) {
    const Aggregate *found = sq::agg::lookup(name);
    REQUIRE(found != nullptr);
    return *found;
}

/// Return a param given by keyword with a value of the old checks' kinds.
/// @param name The keyword.
/// @param value The value.
/// @return The param as the bindings classify it, its `repr` Python's.
Given kw(std::string name, const Value &value) {
    return sq::agg::given(std::move(name), value);
}

/// Return a param given by keyword with a value of no kind a check takes.
/// @param name The keyword.
/// @param repr The value as `repr` writes it.
/// @return The param.
Given other(std::string name, std::string repr) {
    Given out = sq::agg::given(std::move(name), Value{});
    out.value.repr = [repr = std::move(repr)] { return repr; };
    return out;
}

/// Return `aggregate` with the params given.
/// @param aggregate The aggregate.
/// @param given The params, in the order given.
/// @return The new aggregate.
Aggregate with(const Aggregate &aggregate, const std::vector<Given> &given) {
    return aggregate.with(given);
}

/// Return the message of the user's error `body` throws.
/// @tparam Body The callable.
/// @param body What to run.
/// @return The one-line message.
template <typename Body> std::string refusal(const Body &body) {
    try {
        body();
    } catch (const sq::core::UserError &error) {
        return error.message();
    }
    FAIL("no user's error was thrown");
    return {};
}

} // namespace

TEST_CASE("the catalogue names each aggregate, with whether it needs numbers", "[agg]") {
    const std::vector<std::string_view> any_type{"count", "distinct", "max", "min", "mode"};
    const std::vector<std::string_view> numbers{
        "approx_quantile", "iqr", "maxabs", "mean", "median", "quantile", "range", "std", "var"};
    for (const auto name : any_type) {
        CHECK(std::string(builtin(name).name()) == std::string(name));
        CHECK_FALSE(builtin(name).numeric_only());
    }
    for (const auto name : numbers) {
        CHECK(std::string(builtin(name).name()) == std::string(name));
        CHECK(builtin(name).numeric_only());
    }
    CHECK(sq::agg::lookup("Median") == nullptr);
    CHECK(sq::agg::lookup("present") == nullptr);
    CHECK(sq::agg::lookup("") == nullptr);
    CHECK(builtin("std").kind() == Kind::std);
}

TEST_CASE("the quantile methods are numpy's two names", "[agg]") {
    CHECK(sq::agg::methods.size() == 2);
    CHECK(std::string(sq::agg::methods.at(0)) == "linear");
    CHECK(std::string(sq::agg::methods.at(1)) == "averaged_inverted_cdf");
}

TEST_CASE("an aggregate prints as sq.agg.<name>, params sorted, defaults left out", "[agg]") {
    CHECK(builtin("median").repr() == "sq.agg.median");
    CHECK(with(builtin("quantile"), {kw("q", 0.9)}).repr() == "sq.agg.quantile(q=0.9)");
    CHECK(with(builtin("quantile"), {kw("q", 0.9), kw("method", std::string("linear"))}).repr() ==
          "sq.agg.quantile(q=0.9)");
    CHECK(with(builtin("quantile"), {kw("q", 0.5), kw("method", std::string("averaged_inverted_"
                                                                            "cdf"))})
              .repr() == "sq.agg.quantile(method='averaged_inverted_cdf', q=0.5)");
    CHECK(with(builtin("iqr"), {kw("q", sq::agg::Pair{0.25, 0.75})}).repr() == "sq.agg.iqr");
    CHECK(with(builtin("iqr"), {kw("q", sq::agg::Pair{0.1, 0.9})}).repr() ==
          "sq.agg.iqr(q=(0.1, 0.9))");
    CHECK(with(builtin("median"), {kw("approx", false)}).repr() == "sq.agg.median");
    CHECK(with(builtin("median"), {kw("approx", true)}).repr() == "sq.agg.median(approx=True)");
}

TEST_CASE("a number prints as Python's repr of the float", "[agg]") {
    const std::vector<std::pair<double, std::string_view>> cases{
        {0.0, "0.0"},
        {-0.0, "-0.0"},
        {1.0, "1.0"},
        {0.5, "0.5"},
        {1e-4, "0.0001"},
        {1e-5, "1e-05"},
        {0.1 + 0.2, "0.30000000000000004"},
        {5e-324, "5e-324"},
        {1e15, "1000000000000000.0"},
        {1e16, "1e+16"},
        {1.5e16, "1.5e+16"},
        {123.25, "123.25"},
        {std::numeric_limits<double>::max(), "1.7976931348623157e+308"},
        {std::numeric_limits<double>::infinity(), "inf"},
        {-std::numeric_limits<double>::infinity(), "-inf"},
        {std::numeric_limits<double>::quiet_NaN(), "nan"},
    };
    for (const auto &[number, text] : cases) {
        CHECK(sq::agg::python_repr(Value{number}) == std::string(text));
    }
    CHECK(sq::agg::python_repr(Value{true}) == "True");
    CHECK(sq::agg::python_repr(Value{std::string("linear")}) == "'linear'");
    CHECK(sq::agg::python_repr(Value{sq::agg::Pair{0.25, 1.0}}) == "(0.25, 1.0)");
    CHECK(sq::agg::python_repr(Value{}) == "None");
}

TEST_CASE("an aggregate keeps the params set, defaults left out, sorted by name", "[agg]") {
    const auto a = with(builtin("quantile"), {kw("q", 0.9), kw("method", std::string("linear"))});
    CHECK(a.params() == std::vector<Param>{{"q", 0.9}});
    const auto b = with(a, {kw("method", std::string("averaged_inverted_cdf"))});
    CHECK(b.params() ==
          std::vector<Param>{{"method", std::string("averaged_inverted_cdf")}, {"q", 0.9}});
    // A param set back to its default is left out again.
    CHECK(with(b, {kw("method", std::string("linear"))}) == a);
    CHECK(builtin("mean").params().empty());
}

TEST_CASE("full params hold every default and the params set", "[agg]") {
    const auto a = with(builtin("quantile"), {kw("q", 0.25)});
    CHECK(a.full() == std::vector<Param>{{"method", std::string("linear")}, {"q", 0.25}});
    CHECK(builtin("iqr").full() == std::vector<Param>{{"q", sq::agg::Pair{0.25, 0.75}}});
    CHECK(builtin("median").full() == std::vector<Param>{{"approx", false}});
}

TEST_CASE("a required param missing is refused in the old words", "[agg]") {
    CHECK(refusal([] { (void)builtin("quantile").full(); }) ==
          "sq.agg.quantile needs the param 'q', which was not given. Why: it has no default. "
          "Fix: give it by keyword, such as sq.agg.quantile(x, q=0.9).");
    CHECK(refusal([] { (void)builtin("approx_quantile").full(); }) ==
          "sq.agg.approx_quantile needs the param 'q', which was not given. Why: it has no "
          "default. Fix: give it by keyword, such as sq.agg.approx_quantile(x, q=0.9).");
}

TEST_CASE("a value where the column goes is refused in the old words", "[agg]") {
    CHECK(refusal([] { builtin("quantile").refuse_column([] { return std::string("0.9"); }); }) ==
          "sq.agg.quantile got 0.9 where a column expression goes. Why: the column comes first "
          "and every param by keyword. Fix: give params by keyword, such as "
          "sq.agg.quantile(q=0.9), or a column, such as sq.agg.quantile(x).");
}

TEST_CASE("an unknown param is refused, naming the first by name and those taken", "[agg]") {
    CHECK(refusal([] { (void)with(builtin("median"), {kw("q", 0.5)}); }) ==
          "sq.agg.median got the param 'q', which it does not take. Why: the params it takes "
          "are: 'approx'. Fix: remove 'q'.");
    CHECK(refusal([] { (void)with(builtin("mean"), {kw("z", 1.0), kw("b", 1.0)}); }) ==
          "sq.agg.mean got the param 'b', which it does not take. Why: the params it takes "
          "are: none. Fix: remove 'b'.");
    CHECK(refusal([] { (void)with(builtin("quantile"), {kw("q", 2.0), kw("x", 1.0)}); }) ==
          "sq.agg.quantile got the param 'x', which it does not take. Why: the params it takes "
          "are: 'method', 'q'. Fix: remove 'x'.");
}

TEST_CASE("q outside 0 to 1, or no number, is refused in the old words", "[agg]") {
    const std::string expected =
        "sq.agg.quantile got q=2.0, which is not a number between 0 and 1. Why: q is the share "
        "of the values at or below the quantile. Fix: give q as a number such as "
        "sq.agg.quantile(q=0.9).";
    CHECK(refusal([] { (void)with(builtin("quantile"), {kw("q", 2.0)}); }) == expected);
    CHECK(refusal([] {
              (void)with(builtin("quantile"), {kw("q", true)});
          }).starts_with("sq.agg.quantile got q=True, which is not a number between 0 and 1."));
    CHECK(refusal([] {
              (void)with(builtin("quantile"), {other("q", "'a'")});
          }).starts_with("sq.agg.quantile got q='a', which is not a number"));
    CHECK(refusal([] {
              (void)with(builtin("approx_quantile"),
                         {kw("q", std::numeric_limits<double>::quiet_NaN())});
          }).starts_with("sq.agg.approx_quantile got q=nan, which is not a number"));
    CHECK(refusal([] {
              (void)with(builtin("quantile"), {kw("q", -0.5)});
          }).starts_with("sq.agg.quantile got q=-0.5,"));
    CHECK(with(builtin("quantile"), {kw("q", 0.0)}).repr() == "sq.agg.quantile(q=0.0)");
    CHECK(with(builtin("quantile"), {kw("q", 1.0)}).repr() == "sq.agg.quantile(q=1.0)");
}

TEST_CASE("a method not built is refused in the old words", "[agg]") {
    CHECK(refusal([] {
              (void)with(builtin("quantile"), {kw("q", 0.5), kw("method", std::string("nearest"))});
          }) == "sq.agg.quantile got method='nearest', which is not built. Why: the methods "
                "built are 'linear' and 'averaged_inverted_cdf', by numpy's names. Fix: use one "
                "of them.");
    CHECK(refusal([] {
              (void)with(builtin("quantile"), {kw("method", 1.0)});
          }).starts_with("sq.agg.quantile got method=1.0, which is not built."));
}

TEST_CASE("iqr's q is a pair of quantiles, low first, in the old words", "[agg]") {
    CHECK(refusal([] { (void)with(builtin("iqr"), {kw("q", 0.5)}); }) ==
          "sq.agg.iqr got q=0.5, which is not a pair. Why: the spread is between a low and a high "
          "quantile. Fix: give sq.agg.iqr(q=(0.25, 0.75)).");
    CHECK(refusal([] { (void)with(builtin("iqr"), {kw("q", sq::agg::Pair{0.75, 0.25})}); }) ==
          "sq.agg.iqr got q=(0.75, 0.25), a pair whose low quantile is above its high one. Why: "
          "the spread is the high one less the low one. Fix: give the low one first, such as "
          "sq.agg.iqr(q=(0.25, 0.75)).");
    // Each of the pair is checked as a q, the message naming that one.
    CHECK(refusal([] { (void)with(builtin("iqr"), {kw("q", sq::agg::Pair{0.1, 1.5})}); }) ==
          "sq.agg.iqr got q=1.5, which is not a number between 0 and 1. Why: q is the share of "
          "the values at or below the quantile. Fix: give q as a number such as "
          "sq.agg.iqr(q=0.9).");
    // Three items, as a list of them, is not a pair.
    Given three = kw("q", sq::agg::Pair{0.1, 0.5});
    three.items.push_back(three.items.front());
    three.value.repr = [] { return std::string("[0.1, 0.5, 0.1]"); };
    CHECK(refusal([&] {
              (void)builtin("iqr").with(std::vector<Given>{three});
          }).starts_with("sq.agg.iqr got q=[0.1, 0.5, 0.1], which is not a pair."));
}

TEST_CASE("approx is True or False, in the old words", "[agg]") {
    CHECK(refusal([] { (void)with(builtin("median"), {kw("approx", std::string("yes"))}); }) ==
          "sq.agg.median got approx='yes', which is not True or False. Why: approx chooses "
          "between the exact median and DuckDB's approximate one. Fix: give approx=True or "
          "approx=False.");
    CHECK(refusal([] {
              (void)with(builtin("median"), {kw("approx", 1.0)});
          }).starts_with("sq.agg.median got approx=1.0,"));
}

TEST_CASE("equal aggregates hash alike, defaults given or left out", "[agg]") {
    const auto a = with(builtin("quantile"), {kw("q", 0.9)});
    const auto b = with(builtin("quantile"), {kw("q", 0.9), kw("method", std::string("linear"))});
    CHECK(a == b);
    CHECK(a.hash() == b.hash());
    CHECK_FALSE(a == with(builtin("quantile"), {kw("q", 0.8)}));
    CHECK_FALSE(builtin("min") == builtin("max"));
    // -0.0 equals 0.0, as in Python, and so hashes alike.
    const auto zero = with(builtin("quantile"), {kw("q", 0.0)});
    const auto negative_zero = with(builtin("quantile"), {kw("q", -0.0)});
    CHECK(zero == negative_zero);
    CHECK(zero.hash() == negative_zero.hash());
}

TEST_CASE("params given in any order give equal aggregates", "[agg][property]") {
    rc::prop("one call or one param at a time, either way round", [] {
        const double q = *rc::gen::inRange(0, 101) / 100.0;
        const bool averaged = *rc::gen::arbitrary<bool>();
        const bool reversed = *rc::gen::arbitrary<bool>();
        std::vector<Given> given{
            kw("q", q),
            kw("method", std::string(averaged ? "averaged_inverted_cdf" : "linear")),
        };
        if (reversed) {
            std::ranges::reverse(given);
        }
        const auto one = builtin("quantile").with(given);
        // The same params one at a time, the other way round.
        std::ranges::reverse(given);
        auto two = builtin("quantile");
        for (const auto &each : given) {
            two = two.with(std::vector<Given>{each});
        }
        RC_ASSERT(one == two);
        RC_ASSERT(one.hash() == two.hash());
        RC_ASSERT(one.repr() == two.repr());
    });
}

TEST_CASE("a repr is made only when a message needs it", "[agg]") {
    int made = 0;
    Given counted = kw("q", 0.5);
    counted.value.repr = [&made] {
        ++made;
        return std::string("0.5");
    };
    counted.name_repr = counted.value.repr;
    (void)builtin("quantile").with(std::vector<Given>{counted});
    CHECK(made == 0);
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
