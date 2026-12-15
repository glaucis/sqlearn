/// @file
/// The column functions: each builds the DuckDB call the old `sq.fn` built,
/// printed back as SQL.
#include "expr/functions.hpp"

#include "expr/tree.hpp"

#include "duckdb/common/types/value.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <catch2/catch_test_macros.hpp>

// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::expr::Tree;

/// Return the trees given as one vector of arguments.
/// @param trees The trees, in their order.
/// @return A vector holding them.
template <typename... Trees> std::vector<Tree> vec(Trees... trees) {
    std::vector<Tree> args;
    (args.push_back(std::move(trees)), ...);
    return args;
}

} // namespace

TEST_CASE("the one-argument functions call DuckDB's function of their name", "[expr][fn]") {
    using sq::expr::column;
    using sq::expr::to_sql;
    CHECK(to_sql(*sq::expr::ln(column("a"))) == "ln(a)");
    CHECK(to_sql(*sq::expr::log10(column("a"))) == "log10(a)");
    CHECK(to_sql(*sq::expr::exp(column("a"))) == "exp(a)");
    CHECK(to_sql(*sq::expr::sqrt(column("a"))) == "sqrt(a)");
    CHECK(to_sql(*sq::expr::abs(column("a"))) == "abs(a)");
    CHECK(to_sql(*sq::expr::lower(column("city"))) == "lower(city)");
    CHECK(to_sql(*sq::expr::upper(column("city"))) == "upper(city)");
}

TEST_CASE("least and greatest take any number of arguments as one call", "[expr][fn]") {
    using sq::expr::column;
    using sq::expr::constant;
    using sq::expr::to_sql;
    CHECK(to_sql(*sq::expr::least(vec(column("a"), constant(duckdb::Value::INTEGER(10))))) ==
          "least(a, 10)");
    CHECK(to_sql(*sq::expr::greatest(vec(column("a"), constant(duckdb::Value::INTEGER(0))))) ==
          "greatest(a, 0)");
    CHECK(to_sql(*sq::expr::least(vec(column("a"), column("b"), column("c")))) == "least(a, b, c)");
    CHECK(to_sql(*sq::expr::greatest(vec(column("a")))) == "greatest(a)");
}

TEST_CASE("coalesce is DuckDB's COALESCE operator over any number of arguments", "[expr][fn]") {
    using sq::expr::column;
    using sq::expr::constant;
    using sq::expr::parse;
    using sq::expr::to_sql;
    auto tree = sq::expr::coalesce(vec(column("a"), constant(duckdb::Value::INTEGER(0))));
    CHECK(to_sql(*tree) == "COALESCE(a, 0)");
    // The operator the parser reads COALESCE as, not a call named coalesce.
    CHECK(tree->Equals(*parse("COALESCE(a, 0)")));
    CHECK(to_sql(*sq::expr::coalesce(vec(column("a"), column("b"), column("c")))) ==
          "COALESCE(a, b, c)");
}

TEST_CASE("a function keeps the argument's hostile name", "[expr][fn]") {
    using sq::expr::column;
    using sq::expr::to_sql;
    CHECK(to_sql(*sq::expr::ln(column("a\"b"))) == R"(ln("a""b"))");
    CHECK(to_sql(*sq::expr::upper(column("select"))) == R"(upper("select"))");
}

TEST_CASE("a function over many arguments is one call, not a nest", "[expr][fn]") {
    using sq::expr::column;
    constexpr int count = 5000;
    std::vector<Tree> args;
    args.reserve(count);
    for (int i = 0; i < count; ++i) {
        args.push_back(column("c" + std::to_string(i)));
    }
    const auto tree = sq::expr::coalesce(std::move(args));
    CHECK(sq::expr::to_sql(*tree).starts_with("COALESCE(c0, c1, c2"));
}
