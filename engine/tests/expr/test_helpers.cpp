/// @file
/// The expression helpers and the markers' names, each tree printed back as
/// SQL.
#include "expr/helpers.hpp"

#include "expr/tree.hpp"

#include <catch2/catch_test_macros.hpp>

// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>

TEST_CASE("is_missing is NULL or NaN of the column as DOUBLE", "[expr]") {
    using sq::expr::column;
    using sq::expr::is_missing;
    using sq::expr::to_sql;
    CHECK(to_sql(*is_missing(column("a"))) == "((a IS NULL) OR isnan(CAST(a AS DOUBLE)))");
    CHECK(to_sql(*is_missing(column("my \"col\""))) ==
          R"((("my ""col""" IS NULL) OR isnan(CAST("my ""col""" AS DOUBLE))))");
}

TEST_CASE("target_stats is the grouped marker of x, y and the fold", "[expr]") {
    using sq::expr::column;
    using sq::expr::target_stats;
    using sq::expr::to_sql;
    CHECK(to_sql(*target_stats(column("x"), column("y"), column("f"))) ==
          "__sqlearn_target_stats(x, y, f)");
}

TEST_CASE("the markers keep the old names", "[expr]") {
    CHECK(std::string(sq::expr::quantile_marker) == "__sqlearn_quantile");
    CHECK(std::string(sq::expr::mode_marker) == "__sqlearn_mode");
    CHECK(std::string(sq::expr::std_marker) == "__sqlearn_std");
    CHECK(std::string(sq::expr::var_marker) == "__sqlearn_var");
    CHECK(std::string(sq::expr::target_stats_marker) == "__sqlearn_target_stats");
}

TEST_CASE("quote always double-quotes and doubles inner quotes", "[expr]") {
    using sq::expr::quote;
    CHECK(quote("a") == R"("a")");
    CHECK(quote("order") == R"("order")");
    CHECK(quote(R"(a"b)") == R"("a""b")");
    CHECK(quote("") == R"("")");
    CHECK(quote("é x.y") == "\"é x.y\"");
}

TEST_CASE("is_missing and target_stats keep a hostile name's exact bytes", "[expr]") {
    using sq::expr::column;
    using sq::expr::is_missing;
    using sq::expr::target_stats;
    using sq::expr::to_sql;
    CHECK(to_sql(*is_missing(column("select"))) ==
          R"((("select" IS NULL) OR isnan(CAST("select" AS DOUBLE))))");
    CHECK(to_sql(*is_missing(column("a.b"))) ==
          R"((("a.b" IS NULL) OR isnan(CAST("a.b" AS DOUBLE))))");
    CHECK(to_sql(*is_missing(column("a b"))) ==
          R"((("a b" IS NULL) OR isnan(CAST("a b" AS DOUBLE))))");
    CHECK(to_sql(*is_missing(column("a\"b"))) ==
          R"((("a""b" IS NULL) OR isnan(CAST("a""b" AS DOUBLE))))");
    CHECK(to_sql(*is_missing(column("é"))) == R"((("é" IS NULL) OR isnan(CAST("é" AS DOUBLE))))");
    CHECK(to_sql(*is_missing(column("A"))) == "((A IS NULL) OR isnan(CAST(A AS DOUBLE)))");
    CHECK(to_sql(*target_stats(column("select"), column("a.b"), column("a b"))) ==
          R"(__sqlearn_target_stats("select", "a.b", "a b"))");
    CHECK(to_sql(*target_stats(column("a\"b"), column("é"), column("A"))) ==
          R"(__sqlearn_target_stats("a""b", "é", A))");
}
