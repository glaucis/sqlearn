/// @file
/// Each aggregate's expression: the old `sq.agg`'s, its missing values (NULL,
/// and NaN in a float column) left out, the exact quantiles, the mode, the
/// standard deviation and the variance as markers; printed back as SQL.
#include "expr/aggregates.hpp"

#include "agg/agg.hpp"
#include "core/error.hpp"
#include "expr/tree.hpp"

#include "duckdb/parser/parsed_expression.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <cstddef>
#include <memory> // IWYU pragma: keep
#include <span>
#include <string>
#include <string_view>
#include <vector>

// NOLINTBEGIN(cppcoreguidelines-avoid-magic-numbers): the quantiles and
// pairs below are the tests' data, each read where it stands.

namespace {

/// `present("a")`, as the old Python printed it: `a` as DOUBLE, NULL where
/// missing.
constexpr std::string_view present_a =
    R"((CASE WHEN (("a" IS NULL) OR isnan(CAST("a" AS DOUBLE))) )"
    R"(THEN NULL ELSE CAST("a" AS DOUBLE) END))";

/// `_present_value("a")`, as the old Python printed it: `a` in its own type,
/// NULL where it is NaN.
constexpr std::string_view present_value_a =
    R"((CASE WHEN ((typeof("a") IN ('FLOAT', 'DOUBLE')) AND isnan(TRY_CAST("a" AS DOUBLE))) )"
    R"(THEN NULL ELSE "a" END))";

/// Return the text with each `{p}` replaced by `present("a")` and `{v}` by
/// `_present_value("a")`.
/// @param text The text.
/// @return It filled in.
std::string fill(std::string_view text) {
    std::string out;
    for (std::size_t i = 0; i < text.size(); ++i) {
        if (text.substr(i).starts_with("{p}")) {
            out += present_a;
            i += 2;
        } else if (text.substr(i).starts_with("{v}")) {
            out += present_value_a;
            i += 2;
        } else {
            out += text.at(i);
        }
    }
    return out;
}

/// Say whether a tree is the one DuckDB reads from the old Python's text,
/// as the bridge reads a Python expression.
/// @param tree The tree.
/// @param old The old expression's text, `{p}` and `{v}` filled in.
/// @return True when they are the same tree.
bool is_old(const sq::expr::Tree &tree, std::string_view old) {
    const auto expected = sq::expr::parse(fill(old));
    UNSCOPED_INFO(sq::expr::to_sql(*tree) << "\n  is not\n" << sq::expr::to_sql(*expected));
    return tree->Equals(*expected);
}

/// Return an aggregate over column `a`, with params given.
/// @param name The aggregate's name.
/// @param given The params.
/// @return The expression.
sq::expr::Tree over_a(std::string_view name, const std::vector<sq::agg::Given> &given = {}) {
    const sq::agg::Aggregate *found = sq::agg::lookup(name);
    REQUIRE(found != nullptr);
    return sq::expr::build(found->with(given), sq::expr::column("a"));
}

} // namespace

TEST_CASE("present is the column as DOUBLE, NULL where NULL or NaN", "[expr][agg]") {
    CHECK(is_old(sq::expr::present(sq::expr::column("a")), "{p}"));
}

TEST_CASE("present_value keeps the column's type, NULL where NaN", "[expr][agg]") {
    CHECK(is_old(sq::expr::present_value(sq::expr::column("a")), "{v}"));
}

TEST_CASE("the aggregates over numbers take the present values as DOUBLE", "[expr][agg]") {
    using sq::agg::given;
    CHECK(is_old(over_a("mean"), "favg({p})"));
    CHECK(is_old(over_a("range"), "(max({p}) - min({p}))"));
    CHECK(is_old(over_a("maxabs"), "max(abs({p}))"));
    CHECK(is_old(over_a("approx_quantile", {given("q", 0.5)}),
                 "approx_quantile({p}, CAST(0.5::DOUBLE AS FLOAT))"));
    CHECK(is_old(over_a("approx_quantile", {given("q", 1e-5)}),
                 "approx_quantile({p}, CAST(1e-05::DOUBLE AS FLOAT))"));
    CHECK(is_old(over_a("median", {given("approx", true)}),
                 "approx_quantile({p}, CAST(0.5::DOUBLE AS FLOAT))"));
}

TEST_CASE("the exact quantiles, std and var are markers over the present values", "[expr][agg]") {
    using sq::agg::given;
    CHECK(is_old(over_a("quantile", {given("q", 0.9)}),
                 "__sqlearn_quantile({p}, 0.9::DOUBLE, 'linear')"));
    CHECK(
        is_old(over_a("quantile", {given("q", 0.1), given("method", std::string("averaged_"
                                                                                "inverted_cdf"))}),
               "__sqlearn_quantile({p}, 0.1::DOUBLE, 'averaged_inverted_cdf')"));
    CHECK(is_old(over_a("quantile", {given("q", 1.0)}),
                 "__sqlearn_quantile({p}, 1.0::DOUBLE, 'linear')"));
    CHECK(is_old(over_a("median"), "__sqlearn_quantile({p}, 0.5::DOUBLE, 'linear')"));
    CHECK(is_old(over_a("iqr"), "(__sqlearn_quantile({p}, 0.75::DOUBLE, 'linear') - "
                                "__sqlearn_quantile({p}, 0.25::DOUBLE, 'linear'))"));
    CHECK(is_old(over_a("iqr", {given("q", sq::agg::Pair{0.1, 0.9})}),
                 "(__sqlearn_quantile({p}, 0.9::DOUBLE, 'linear') - "
                 "__sqlearn_quantile({p}, 0.1::DOUBLE, 'linear'))"));
    CHECK(is_old(over_a("std"), "__sqlearn_std({p})"));
    CHECK(is_old(over_a("var"), "__sqlearn_var({p})"));
}

TEST_CASE("the aggregates of any type keep the column's type, NaN left out", "[expr][agg]") {
    CHECK(is_old(over_a("min"), "min({v})"));
    CHECK(is_old(over_a("max"), "max({v})"));
    CHECK(is_old(over_a("count"), "count({v})"));
    CHECK(is_old(over_a("mode"), "__sqlearn_mode({v})"));
    CHECK(is_old(over_a("distinct"), "COALESCE(list_sort(map_keys(histogram({v}))), [])"));
}

TEST_CASE("an aggregate with a required param missing is refused", "[expr][agg]") {
    const sq::agg::Aggregate *quantile = sq::agg::lookup("quantile");
    REQUIRE(quantile != nullptr);
    CHECK_THROWS_AS(sq::expr::build(*quantile, sq::expr::column("a")), sq::core::UserError);
}

TEST_CASE("an aggregate keeps the column's hostile name", "[expr][agg]") {
    const sq::agg::Aggregate *count = sq::agg::lookup("count");
    REQUIRE(count != nullptr);
    CHECK(is_old(sq::expr::build(*count, sq::expr::column("a\"b")),
                 R"(count((CASE WHEN ((typeof("a""b") IN ('FLOAT', 'DOUBLE')) AND )"
                 R"(isnan(TRY_CAST("a""b" AS DOUBLE))) THEN NULL ELSE "a""b" END)))"));
}

TEST_CASE("a user's aggregate is no build of sqlearn's: asking for one is a bug", "[expr][agg]") {
    const auto mine = sq::agg::Aggregate::user("double_mean", true, {}, {});
    try {
        (void)sq::expr::build(mine, sq::expr::column("a"));
        FAIL("a user's aggregate was built by sqlearn");
    } catch (const sq::core::UserError &) {
        FAIL("a bug was reported as the user's mistake");
    } catch (const sq::core::Error &error) {
        CHECK(std::string(error.what()) == "sq.agg.double_mean was asked of sqlearn's own builds");
    }
}

// NOLINTEND(cppcoreguidelines-avoid-magic-numbers)
