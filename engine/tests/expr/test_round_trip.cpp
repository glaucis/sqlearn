/// @file
/// The round trip the bridge to Python rests on: a tree printed as SQL and
/// parsed again is the same tree, whatever its columns are called and
/// whichever constants and functions it holds.
#include "expr/tree.hpp"

#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/hugeint.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/hugeint.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/parser/expression/operator_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"

#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <cstddef>
#include <cstdint>
#include <limits>
// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <ostream>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

namespace {

using sq::expr::Tree;

/// A tree described by copyable values, so RapidCheck can keep, shrink and
/// show it; build() makes the tree.
struct Node {
    /// What the node is.
    enum class Kind : std::uint8_t {
        column,   ///< a column, `text` its name
        constant, ///< a constant, `value` its value
        call,     ///< a call of the function `text`
        coalesce, ///< COALESCE, which DuckDB parses as an operator
    };
    Kind kind = Kind::constant;
    std::string text;
    duckdb::Value value;
    std::vector<Node> children;
};

/// Return the tree a node describes.
/// @param node The node.
/// @return Its tree.
Tree build(const Node &node) {
    switch (node.kind) {
    case Node::Kind::column:
        return sq::expr::column(node.text);
    case Node::Kind::constant:
        return sq::expr::constant(node.value);
    case Node::Kind::call: {
        std::vector<Tree> args;
        args.reserve(node.children.size());
        for (const auto &child : node.children) {
            args.push_back(build(child));
        }
        return sq::expr::call(node.text, std::move(args));
    }
    case Node::Kind::coalesce: {
        duckdb::vector<Tree> args;
        for (const auto &child : node.children) {
            args.push_back(build(child));
        }
        return duckdb::make_uniq<duckdb::OperatorExpression>(
            duckdb::ExpressionType::OPERATOR_COALESCE, std::move(args));
    }
    }
    return nullptr;
}

/// Generate a column's name: pieces that SQL must quote or that DuckDB
/// compares without case, a quote, a space, a dot, a keyword, non-ASCII.
/// @return The generator.
rc::Gen<std::string> name() {
    static const std::vector<std::string> pieces{"a",  "B", "_",      "1",      " ",      ".",
                                                 "\"", "'", "select", "SELECT", "Select", "from",
                                                 "ä",  "Ä", "É",      "ß",      "日本",   "\t"};
    return rc::gen::map(
        rc::gen::nonEmpty(rc::gen::container<std::vector<std::string>>(rc::gen::elementOf(pieces))),
        [](const std::vector<std::string> &parts) {
            std::string out;
            for (const auto &part : parts) {
                out += part;
            }
            return out;
        });
}

/// Generate text for a string constant: quotes, backslashes, non-ASCII.
/// @return The generator.
rc::Gen<std::string> text() {
    static const std::vector<std::string> pieces{"a", "it's", "''", "\\", "\"",
                                                 " ", "ä",    "日", "\n"};
    return rc::gen::map(rc::gen::container<std::vector<std::string>>(rc::gen::elementOf(pieces)),
                        [](const std::vector<std::string> &parts) {
                            std::string out;
                            for (const auto &part : parts) {
                                out += part;
                            }
                            return out;
                        });
}

/// A double DuckDB prints with a cast.
constexpr double a_fraction = 0.9;
/// The largest power of ten a double holds, near its top.
constexpr double a_huge_double = 1e300;
/// The smallest subnormal double.
constexpr double the_smallest_double = 5e-324;
/// What multiplies a BIGINT into a HUGEINT past BIGINT's range.
constexpr std::int64_t a_trillion = 1'000'000'000'000LL;
/// DATE's years, months and days, the last kept to those every month has.
constexpr int last_year = 9999;
constexpr int months = 12;
constexpr int days_every_month_has = 28;
/// The DECIMAL(5, 2) the generator makes, and its range of unscaled values.
constexpr std::uint8_t decimal_width = 5;
constexpr std::uint8_t decimal_scale = 2;
constexpr std::int64_t decimal_limit = 99999;

/// Generate a double: any, and the special ones.
/// @return The generator.
rc::Gen<double> any_double() {
    return rc::gen::oneOf(rc::gen::arbitrary<double>(),
                          rc::gen::element(std::numeric_limits<double>::quiet_NaN(),
                                           std::numeric_limits<double>::infinity(),
                                           -std::numeric_limits<double>::infinity(), -0.0,
                                           a_fraction, a_huge_double, the_smallest_double));
}

/// Generate a constant's value, of each type a step's SQL holds.
/// @return The generator.
rc::Gen<duckdb::Value> value() {
    using duckdb::Value;
    return rc::gen::oneOf(
        rc::gen::just(Value()),
        rc::gen::map(rc::gen::arbitrary<bool>(), [](bool b) { return Value::BOOLEAN(b); }),
        rc::gen::map(rc::gen::arbitrary<std::int32_t>(),
                     [](std::int32_t i) { return Value::INTEGER(i); }),
        rc::gen::map(rc::gen::arbitrary<std::int64_t>(),
                     [](std::int64_t i) { return Value::BIGINT(i); }),
        rc::gen::map(rc::gen::arbitrary<std::int64_t>(),
                     [](std::int64_t i) {
                         return Value::HUGEINT(duckdb::Hugeint::Convert(i) *
                                               duckdb::Hugeint::Convert(a_trillion));
                     }),
        rc::gen::map(any_double(), [](double d) { return Value::DOUBLE(d); }),
        rc::gen::map(text(), [](const std::string &s) { return Value(s); }),
        rc::gen::map(rc::gen::tuple(rc::gen::inRange(1, last_year + 1),
                                    rc::gen::inRange(1, months + 1),
                                    rc::gen::inRange(1, days_every_month_has + 1)),
                     [](const std::tuple<int, int, int> &ymd) {
                         return Value::DATE(std::get<0>(ymd), std::get<1>(ymd), std::get<2>(ymd));
                     }),
        rc::gen::map(
            rc::gen::inRange<std::int64_t>(-decimal_limit, decimal_limit + 1),
            [](std::int64_t v) { return Value::DECIMAL(v, decimal_width, decimal_scale); }),
        rc::gen::map(rc::gen::container<std::string>(rc::gen::arbitrary<char>()),
                     [](const std::string &bytes) { return Value::BLOB_RAW(bytes); }),
        rc::gen::map(
            rc::gen::container<std::vector<std::int32_t>>(rc::gen::arbitrary<std::int32_t>()),
            [](const std::vector<std::int32_t> &items) {
                duckdb::vector<Value> values;
                for (const auto item : items) {
                    values.push_back(Value::INTEGER(item));
                }
                return Value::LIST(duckdb::LogicalType::INTEGER, std::move(values));
            }));
}

/// A function of sq.fn's or a marker, by its name and how many arguments it
/// takes (from `min_args` to `max_args`).
struct Function {
    std::string name;
    std::size_t min_args;
    std::size_t max_args;
};

/// Generate a leaf: a column or a constant.
/// @return The generator.
rc::Gen<Node> leaf() {
    return rc::gen::oneOf(rc::gen::map(name(),
                                       [](const std::string &n) {
                                           Node node;
                                           node.kind = Node::Kind::column;
                                           node.text = n;
                                           return node;
                                       }),
                          rc::gen::map(value(), [](const duckdb::Value &v) {
                              Node node;
                              node.kind = Node::Kind::constant;
                              node.value = v;
                              return node;
                          }));
}

/// Generate a tree of at most `depth` levels of calls above its leaves.
/// @param depth How many levels of calls it may have.
/// @return The generator.
rc::Gen<Node> tree(int depth) {
    if (depth == 0) {
        return leaf();
    }
    static const std::vector<Function> functions{
        {"ln", 1, 1},
        {"log10", 1, 1},
        {"exp", 1, 1},
        {"sqrt", 1, 1},
        {"abs", 1, 1},
        {"least", 1, 3},
        {"greatest", 1, 3},
        {"lower", 1, 1},
        {"upper", 1, 1},
        {"coalesce", 1, 3},
        {"__sqlearn_quantile", 3, 3},
        {"__sqlearn_mode", 1, 1},
        {"__sqlearn_std", 1, 1},
        {"__sqlearn_var", 1, 1},
        {"__sqlearn_target_stats", 3, 3},
    };
    const auto call =
        rc::gen::mapcat(rc::gen::inRange<std::size_t>(0, functions.size()), [depth](std::size_t i) {
            const auto &f = functions.at(i);
            return rc::gen::mapcat(
                rc::gen::inRange(f.min_args, f.max_args + 1), [depth, i](std::size_t count) {
                    return rc::gen::map(
                        rc::gen::container<std::vector<Node>>(count, tree(depth - 1)),
                        [i](std::vector<Node> children) {
                            const auto &g = functions.at(i);
                            Node node;
                            node.kind =
                                g.name == "coalesce" ? Node::Kind::coalesce : Node::Kind::call;
                            node.text = g.name;
                            node.children = std::move(children);
                            return node;
                        });
                });
        });
    return rc::gen::weightedOneOf<Node>({{1, leaf()}, {2, call}});
}

/// Show a node in RapidCheck's counterexamples, as its tree's SQL.
/// @param node The node to show.
/// @param os The stream RapidCheck writes to.
void showValue(const Node &node, std::ostream &os) {
    os << sq::expr::to_sql(*build(node));
}

} // namespace

TEST_CASE("a tree parsed from its own SQL equals it", "[expr]") {
    rc::prop("parse(to_sql(t)) equals t", [] {
        const auto node = *tree(3);
        const auto built = build(node);
        const auto sql = sq::expr::to_sql(*built);
        RC_LOG() << sql << '\n';
        const auto back = sq::expr::parse(sql);
        RC_ASSERT(back->Equals(*built));
        // DuckDB compares names without case: the text keeps the case too.
        RC_ASSERT(sq::expr::to_sql(*back) == sql);
    });
}
