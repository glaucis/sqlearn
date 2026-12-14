/// @file
/// The expression library's trees: built from a column, a constant, a call
/// or SQL text, each printed back as SQL.
#include "expr/tree.hpp"

#include "core/error.hpp"

#include "duckdb/common/types/value.hpp"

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

TEST_CASE("a column's tree prints its name", "[expr]") {
    using sq::expr::call;
    using sq::expr::column;
    using sq::expr::to_sql;
    CHECK(to_sql(*column("a")) == "a");
    CHECK(to_sql(*call("ln", vec(column("my col")))) == R"(ln("my col"))");
}

TEST_CASE("parse refuses two expressions", "[expr]") {
    CHECK_THROWS_AS(sq::expr::parse("a, b"), sq::core::Error);
}

TEST_CASE("parse refuses text that is no expression, saying why in plain words", "[expr]") {
    try {
        (void)sq::expr::parse("a +");
        FAIL("parse(\"a +\") did not throw");
    } catch (const sq::core::Error &error) {
        const std::string &why = error.why();
        CHECK_FALSE(why.empty());
        CHECK(why.find('{') == std::string::npos);
        CHECK_FALSE(why.starts_with("Parser Error"));
    }
}

TEST_CASE("a parsed call prints as the call built from its parts", "[expr]") {
    using sq::expr::to_sql;
    CHECK(to_sql(*sq::expr::parse(R"(ln("my col"))")) ==
          to_sql(*sq::expr::call("ln", vec(sq::expr::column("my col")))));
}

TEST_CASE("a constant's tree prints its literal", "[expr]") {
    using sq::expr::to_sql;
    CHECK(to_sql(*sq::expr::constant(duckdb::Value::INTEGER(3))) == "3");
    CHECK(to_sql(*sq::expr::constant(duckdb::Value("it's"))) == "'it''s'");
}
