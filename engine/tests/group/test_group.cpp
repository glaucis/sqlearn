/// @file
/// How a group method reads its columns, refuses a setting given by position
/// and prints its call: the old `_group.py`'s rules, each refusal with its
/// old message to the letter.
#include "group/group.hpp"

#include "core/error.hpp"

#include <catch2/catch_test_macros.hpp>

#include <cstddef>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::group::ColumnsGiven;
using sq::group::Kind;
using sq::group::NamesGiven;
using sq::group::Positional;
using sq::group::Reading;
using sq::group::Shape;

/// Return a repr made of a fixed text.
/// @param text The text, a literal (so the repr holds no allocation).
/// @return A repr giving it.
sq::group::Repr shows(std::string_view text) {
    return [text] { return std::string(text); };
}

/// Return what a call with positionals of one shape gave.
/// @param count The number of positionals.
/// @param only The shape of the one.
/// @return The columns given, with `names` the tuple `('a', 'b')`.
ColumnsGiven positionals(std::size_t count, Shape only = Shape::other) {
    ColumnsGiven given;
    given.count = count;
    given.only = only;
    given.names = shows("('a', 'b')");
    given.only_repr = shows("{'a': 1}");
    given.cols = shows("['b']");
    return given;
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

TEST_CASE("a group method given nothing by position reads the cols keyword", "[group]") {
    CHECK(sq::group::columns_arg(positionals(0), false) == Reading::cols_keyword);
    auto given = positionals(0);
    given.has_cols = true;
    CHECK(sq::group::columns_arg(given, true) == Reading::cols_keyword);
}

TEST_CASE("names given by position are the columns, whatever their form", "[group]") {
    CHECK(sq::group::columns_arg(positionals(2), false) == Reading::positionals);
    CHECK(sq::group::columns_arg(positionals(1), false) == Reading::the_positional);
    CHECK(sq::group::columns_arg(positionals(1, Shape::sequence), false) == Reading::its_items);
    CHECK(sq::group::columns_arg(positionals(1, Shape::dict), true) == Reading::the_positional);
}

TEST_CASE("names and cols= together are refused, naming both, in the old words", "[group]") {
    auto given = positionals(2);
    given.has_cols = true;
    CHECK(refusal([&] { (void)sq::group::columns_arg(given, false); }) ==
          "got the columns ('a', 'b') and also cols=['b']. Why: they say the same thing "
          "twice. Fix: give the columns one way, either by name or as cols=.");
    // Even a lone dict where a dict is taken: the names are the same thing twice.
    auto dict = positionals(1, Shape::dict);
    dict.has_cols = true;
    CHECK_THROWS_AS(sq::group::columns_arg(dict, true), sq::core::UserError);
}

TEST_CASE("a dict where none is taken is refused in the old words", "[group]") {
    CHECK(refusal([] { (void)sq::group::columns_arg(positionals(1, Shape::dict), false); }) ==
          "got a dict {'a': 1}, which this method does not take. Why: only methods with a "
          "setting per column read a dict. Fix: give column names, a list of names or "
          "cols=.");
}

TEST_CASE("a setting given by position is refused, naming it as a keyword", "[group]") {
    const std::vector<Positional> number{{Kind::accepted, shows("'a'")},
                                         {Kind::number, shows("20")}};
    CHECK(refusal([&] {
              sq::group::refuse_positionals(number, "sq.select.percentile", "percentile");
          }) == "sq.select.percentile got 20 as a positional. Why: a positional is a column name, "
                "one list of names or a column selector, so a setting there is not a setting. "
                "Fix: give a setting by name, as percentile=20, and each column by its name.");
    const std::vector<Positional> other{{Kind::other, shows("None")}};
    CHECK(refusal([&] {
              sq::group::refuse_positionals(other, "sq.decompose.pca", "n_components");
          }) == "sq.decompose.pca got None as a positional. Why: a positional is a column name, "
                "one list of names or a column selector, so a setting there is not a setting. "
                "Fix: give a setting by name, as n_components=..., and each column by its name.");
}

TEST_CASE("names, selectors and dicts pass the positionals' check", "[group]") {
    const std::vector<Positional> fine{{Kind::accepted, shows("'a'")},
                                       {Kind::accepted, shows("['b', 'c']")},
                                       {Kind::accepted, shows("numeric()")},
                                       {Kind::accepted, shows("{'a': 1}")}};
    CHECK_NOTHROW(sq::group::refuse_positionals(fine, "sq.decompose.pca", "n_components"));
    CHECK_NOTHROW(sq::group::refuse_positionals({}, "sq.decompose.pca", "n_components"));
}

TEST_CASE("a repr is made only when a message needs it", "[group]") {
    int made = 0;
    const sq::group::Repr counted = [&made] {
        ++made;
        return std::string("x");
    };
    sq::group::refuse_positionals({{Kind::accepted, counted}}, "sq.scale", "method");
    sq::group::refuse_setting_beside_dict("sq.scale", "method", counted, counted, false);
    CHECK(made == 0);
}

TEST_CASE("a setting given beside a dict that gives it per column is refused", "[group]") {
    CHECK(refusal([] {
              sq::group::refuse_setting_beside_dict("sq.scale", "method", shows("{'a': 'minmax'}"),
                                                    shows("'robust'"), true);
          }) == "sq.scale got the dict {'a': 'minmax'} and method='robust'. Why: the dict gives "
                "each column its method. Fix: leave method= out, or put the method in the dict.");
    CHECK(refusal([] {
              sq::group::refuse_setting_beside_dict("sq.impute", "value", shows("{'a': 0}"),
                                                    shows("3"), true);
          }) == "sq.impute got the dict {'a': 0} and value=3. Why: the dict gives each column its "
                "value. Fix: leave value= out, or put the value in the dict.");
    CHECK_NOTHROW(sq::group::refuse_setting_beside_dict("sq.scale", "method", shows("{}"),
                                                        shows("'standard'"), false));
}

TEST_CASE("column names read from a name or a sequence of names, not from anything else",
          "[group]") {
    using Is = NamesGiven::Is;
    CHECK(sq::group::column_names({Is::text, {"a"}}) == std::vector<std::string>{"a"});
    CHECK(sq::group::column_names({Is::sequence, {"a", "b"}}) ==
          std::vector<std::string>{"a", "b"});
    CHECK(sq::group::column_names({Is::sequence, {}}) == std::vector<std::string>{});
    CHECK_FALSE(sq::group::column_names({Is::sequence, {"a", std::nullopt}}).has_value());
    CHECK_FALSE(sq::group::column_names({Is::other, {}}).has_value());
}

TEST_CASE("a call prints as the shortest call that rebuilds the step", "[group]") {
    CHECK(sq::group::call_repr("sq.impute.constant", {"0"}, {{"cols", "['a']"}}) ==
          "sq.impute.constant(0, cols=['a'])");
    CHECK(sq::group::call_repr("sq.impute.median", {}, {{"cols", "'age'"}}) ==
          "sq.impute.median(cols='age')");
    CHECK(sq::group::call_repr("sq.scale.minmax", {}, {}) == "sq.scale.minmax()");
    const std::vector<std::pair<std::string, std::string>> keywords{{"a", "None"}, {"b", "2"}};
    CHECK(sq::group::call_repr("sq.f", {"1", "'x'"}, keywords) == "sq.f(1, 'x', a=None, b=2)");
}
