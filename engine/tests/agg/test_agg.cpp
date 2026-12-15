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
#include <cstddef>
#include <functional> // IWYU pragma: keep
#include <limits>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): the quantiles and
// pairs below are the tests' data, each read where it stands.

namespace {

using sq::agg::Aggregate;
using sq::agg::Given;
using sq::agg::Kind;
using sq::agg::Param;
using sq::agg::Takes;
using sq::agg::Value;

/// A user's value as a binding holds it, standing in for a Python object:
/// it prints as its text and equals another of the same text.
class Held final : public sq::agg::Object {
public:
    /// Hold `text`.
    /// @param text What it prints as.
    explicit Held(std::string text) : text_(std::move(text)) {}

    [[nodiscard]] std::string repr() const override { return text_; }

    [[nodiscard]] std::size_t hash() const override { return std::hash<std::string>{}(text_); }

    [[nodiscard]] bool equals(const Value &other) const override {
        const auto *object = std::get_if<std::shared_ptr<const sq::agg::Object>>(&other);
        const auto *same = object != nullptr ? dynamic_cast<const Held *>(object->get()) : nullptr;
        return same != nullptr && same->text_ == text_;
    }

private:
    std::string text_;
};

/// Return a user's value printing as `text`.
/// @param text Its repr.
/// @return The value.
Value held(std::string text) {
    return std::make_shared<const Held>(std::move(text));
}

/// Return a param given by keyword with a user's value, of no kind a check
/// takes.
/// @param name The keyword.
/// @param text The value's repr.
/// @return The param.
Given given_held(std::string name, std::string text) {
    Given out = sq::agg::given(std::move(name), held(text));
    out.value.repr = [text = std::move(text)] { return text; };
    return out;
}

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

TEST_CASE("a user's aggregate is a name, the params it takes and those set", "[agg][user]") {
    const auto trim = Aggregate::user("trim", true, {{"p", held("0.1")}}, {});
    CHECK(trim.kind() == Kind::user);
    CHECK(std::string(trim.name()) == "trim");
    CHECK(trim.numeric_only());
    CHECK(trim.repr() == "sq.agg.trim");
    CHECK(trim.params().empty());
    CHECK(trim.full() == std::vector<Param>{{"p", held("0.1")}});
    CHECK_FALSE(Aggregate::user("any", false, {}, {}).numeric_only());
}

TEST_CASE("a user's aggregate keeps a value no check takes as given", "[agg][user]") {
    const auto trim = Aggregate::user("trim", true, {{"p", held("0.1")}}, {});
    const auto set = trim.with(std::vector<Given>{given_held("p", "1")});
    CHECK(set.repr() == "sq.agg.trim(p=1)");
    CHECK(set.params() == std::vector<Param>{{"p", held("1")}});
    // Its default given is left out.
    CHECK(set.with(std::vector<Given>{given_held("p", "0.1")}) == trim);
}

TEST_CASE("a user's aggregate keeps the params it was made with, as given, sorted", "[agg][user]") {
    const auto made = Aggregate::user("trim", true, {{"p", held("0.1")}},
                                      {{"z", held("[1]")}, {"p", held("0.1")}});
    // Neither checked nor dropped for being the default, as the old kept them.
    CHECK(made.repr() == "sq.agg.trim(p=0.1, z=[1])");
    CHECK(made.full() == std::vector<Param>{{"p", held("0.1")}, {"z", held("[1]")}});
}

TEST_CASE("a user's aggregate refuses a param it does not take in the old words", "[agg][user]") {
    const auto trim = Aggregate::user("trim", true, {{"p", held("0.1")}, {"b", held("2")}}, {});
    CHECK(refusal([&] { (void)trim.with(std::vector<Given>{given_held("z", "1")}); }) ==
          "sq.agg.trim got the param 'z', which it does not take. Why: the params it takes "
          "are: 'b', 'p'. Fix: remove 'z'.");
    const auto bare = Aggregate::user("bare", true, {}, {});
    CHECK(refusal([&] { (void)bare.with(std::vector<Given>{given_held("z", "1")}); }) ==
          "sq.agg.bare got the param 'z', which it does not take. Why: the params it takes "
          "are: none. Fix: remove 'z'.");
}

TEST_CASE("a user's param named q, method or approx is checked as the built-ins' are",
          "[agg][user]") {
    const auto mine = Aggregate::user(
        "mine", true, {{"q", held("None")}, {"method", held("None")}, {"approx", held("None")}},
        {});
    CHECK(refusal([&] { (void)mine.with(std::vector<Given>{kw("q", 2.0)}); }) ==
          "sq.agg.mine got q=2.0, which is not a number between 0 and 1. Why: q is the share "
          "of the values at or below the quantile. Fix: give q as a number such as "
          "sq.agg.mine(q=0.9).");
    CHECK(refusal([&] {
              (void)mine.with(std::vector<Given>{kw("method", std::string("nearest"))});
          }).starts_with("sq.agg.mine got method='nearest', which is not built."));
    CHECK(refusal([&] {
              (void)mine.with(std::vector<Given>{kw("approx", 1.0)});
          }).starts_with("sq.agg.mine got approx=1.0, which is not True or False."));
    CHECK(mine.with(std::vector<Given>{kw("q", 0.5)}).params() == std::vector<Param>{{"q", 0.5}});
}

TEST_CASE("a user's own check runs in the order given, its value kept", "[agg][user]") {
    const auto mine =
        Aggregate::user("mine", true, {{"a", held("0")}, {"q", held("None"), true}}, {});
    std::vector<std::string> asked;
    const Aggregate::OwnCheck own = [&asked](const Given &each) -> Value {
        asked.push_back(each.name);
        return held("checked " + each.value.repr());
    };
    // The user's check of q stands in for the built-in one: 2.0 passes it.
    const auto set = mine.with(std::vector<Given>{kw("q", 2.0), given_held("a", "1")}, own);
    CHECK(asked == std::vector<std::string>{"q"});
    CHECK(set.repr() == "sq.agg.mine(a=1, q=checked 2.0)");
}

TEST_CASE("a user's own check missing is sqlearn's bug", "[agg][user]") {
    const auto mine = Aggregate::user("mine", true, {{"q", held("None"), true}}, {});
    CHECK_THROWS_AS(mine.with(std::vector<Given>{kw("q", 0.5)}), sq::core::Error);
}

TEST_CASE("a build returning no expression is refused, naming what it returned", "[agg][user]") {
    const auto mine = Aggregate::user("double_mean", true, {}, {});
    CHECK(refusal([&] { mine.refuse_built([] { return std::string("'a'"); }); }) ==
          "sq.agg.double_mean's build returned 'a', which is not a column expression. Why: an "
          "aggregate's build returns the expression a step learns, a duckdb.Expression. Fix: "
          "return one from build, such as duckdb.FunctionExpression(\"avg\", x).");
}

TEST_CASE("aggregates of one name and equal params are equal, user's or built-in", "[agg][user]") {
    const auto mine = Aggregate::user("trim", true, {{"p", held("0.1")}}, {});
    const auto again = Aggregate::user("trim", false, {{"p", held("0.5")}}, {});
    CHECK(mine == again);
    CHECK(mine.hash() == again.hash());
    const auto one = mine.with(std::vector<Given>{given_held("p", "1")});
    const auto other_one = again.with(std::vector<Given>{given_held("p", "1")});
    CHECK(one == other_one);
    CHECK(one.hash() == other_one.hash());
    CHECK_FALSE(one == mine.with(std::vector<Given>{given_held("p", "2")}));
    // A user's quantile with q set equals the built-in one with the same q.
    const auto quantile = Aggregate::user("quantile", true, {{"q", held("None")}}, {});
    const auto ninety = quantile.with(std::vector<Given>{kw("q", 0.9)});
    CHECK(ninety == with(builtin("quantile"), {kw("q", 0.9)}));
    CHECK(ninety.hash() == with(builtin("quantile"), {kw("q", 0.9)}).hash());
}

TEST_CASE("a bool hashes as its number, as Python's True hashes as 1.0", "[agg]") {
    CHECK(sq::agg::hash_of(Value{true}) == sq::agg::hash_of(Value{1.0}));
    CHECK(sq::agg::hash_of(Value{false}) == sq::agg::hash_of(Value{0.0}));
    CHECK(sq::agg::hash_of(held("x")) == Held("x").hash());
}

TEST_CASE("a user's value prints, equals and hashes by itself", "[agg][user]") {
    CHECK(sq::agg::python_repr(held("np.float64(0.5)")) == "np.float64(0.5)");
    CHECK(sq::agg::same(held("a"), held("a")));
    CHECK_FALSE(sq::agg::same(held("a"), held("b")));
    CHECK_FALSE(sq::agg::same(held("a"), Value{1.0}));
    CHECK_FALSE(sq::agg::same(Value{1.0}, held("a")));
    CHECK(sq::agg::same(Value{1.0}, Value{1.0}));
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
