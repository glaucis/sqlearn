/// @file
/// The expression library's trees: built from a column, a constant, a call
/// or SQL text, each printed back as SQL.
#include "expr/tree.hpp"

#include "core/error.hpp"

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
