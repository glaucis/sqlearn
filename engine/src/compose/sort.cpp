/// @file
/// The exact quantiles' one sort (ADR 0078, the old `_quantile_ctes`). Every
/// quantile marker `__sqlearn_quantile(x, q, method)` of one learn stage is
/// learned by one sort: the present values of each distinct `x`, tagged by
/// its number, numbered in order of tag then value by one window with no
/// partition (a sort, which spills to disk). A tag's values follow those of
/// the tags before it, so the ranks a quantile needs are found from the
/// counts per tag:
///
///     lNN_<name>_quantile_values AS (
///         SELECT t, x FROM (SELECT 0 AS t, CAST(<x0> AS DOUBLE) AS x FROM <frame>
///                           UNION ALL SELECT 1 AS t, … FROM <frame>) v
///         WHERE x IS NOT NULL AND NOT isnan(x)),
///     lNN_<name>_quantile_tally AS MATERIALIZED (
///         SELECT t, count_star() AS n FROM lNN_<name>_quantile_values GROUP BY t),
///     lNN_<name>_quantile_counts AS (
///         SELECT c.t, CAST(coalesce(sum(b.n), 0) AS BIGINT) AS start,
///                list_transform(<asked>[c.t + 1], lambda s: {i, lo, hi, w}) AS g
///         FROM tally c LEFT JOIN tally b ON b.t < c.t GROUP BY c.t, c.n),
///     lNN_<name>_quantile AS MATERIALIZED (
///         SELECT list_transform(range(<quantiles>), lambda j: <value of j>) AS qs
///         FROM (SELECT list({i, a, b, w, x}) AS f FROM (
///               SELECT k, x, unnest(list_filter(g, lambda s: s.lo = k OR s.hi = k)) AS u
///               FROM (SELECT x, r - start AS k, g
///                     FROM (SELECT t, x, row_number() OVER (ORDER BY t, x) AS r
///                           FROM lNN_<name>_quantile_values) o
///                     JOIN lNN_<name>_quantile_counts USING (t)) …)))
///
/// `<asked>` is one list a tag of the quantiles asked of it, `{i, q, m}`
/// (`i` its place in `qs`, `m` 0 for linear, 1 for averaged_inverted_cdf),
/// so the trees grow with the number of quantiles as data, not as columns
/// and filters (which made DuckDB's planning grow faster than the number of
/// quantiles). Each tag's start is the sum of the counts of the tags before
/// it, a join of the small tally to itself, so the values are read by one
/// window alone. The marker becomes `qs[i + 1]`, read per row inside an
/// aggregate and once, by `any_value`, outside one. Every tree is DuckDB's
/// own, built here, never text.
#include "compose/compose.hpp"
#include "compose/stages.hpp"

#include "core/error.hpp"
#include "expr/functions.hpp"
#include "expr/tree.hpp"

#include "duckdb/common/enums/cte_materialize.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/enums/join_type.hpp"
#include "duckdb/common/enums/joinref_type.hpp"
#include "duckdb/common/enums/order_type.hpp"
#include "duckdb/common/enums/set_operation_type.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/projection_index.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/parser/common_table_expression_info.hpp"
#include "duckdb/parser/expression/case_expression.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/expression/comparison_expression.hpp"
#include "duckdb/parser/expression/conjunction_expression.hpp"
#include "duckdb/parser/expression/function_expression.hpp"
#include "duckdb/parser/expression/lambda_expression.hpp"
#include "duckdb/parser/expression/operator_expression.hpp"
#include "duckdb/parser/expression/window_expression.hpp"
#include "duckdb/parser/group_by_node.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/query_node/set_operation_node.hpp"
#include "duckdb/parser/result_modifier.hpp" // IWYU pragma: keep
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp"
#include "duckdb/parser/tableref/joinref.hpp"
#include "duckdb/parser/tableref/subqueryref.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <string>
#include <string_view>
#include <unordered_map> // IWYU pragma: keep
#include <utility>
#include <vector>

namespace sq::compose::detail {

namespace {

/// A method's code in the list of quantiles asked: numpy's `linear`, then
/// `averaged_inverted_cdf`.
constexpr std::int32_t linear_code = 0;
constexpr std::int32_t inverted_code = 1;

/// A half: the weight between two ranks a whole `n * q` averages, and where
/// numpy's interpolation turns to count from the high rank.
constexpr double half = 0.5;

/// Return a call of a function over its arguments, in order.
template <class... Args> expr::Tree fn(std::string_view function, Args... args) {
    std::vector<expr::Tree> list;
    (list.push_back(std::move(args)), ...);
    return expr::call(function, std::move(list));
}

/// Return an unqualified column (or a lambda's parameter).
expr::Tree col(std::string_view name) {
    return expr::column(name);
}

/// Return a column qualified by its table.
expr::Tree col(std::string_view table, std::string_view name) {
    return duckdb::make_uniq<duckdb::ColumnRefExpression>(duckdb::Identifier(name),
                                                          duckdb::Identifier(table));
}

/// Return a struct's field: `struct_extract(of, 'name')`.
expr::Tree field(expr::Tree of, std::string_view name) {
    return fn("struct_extract", std::move(of), expr::constant(duckdb::Value(std::string(name))));
}

/// Return a constant BIGINT.
expr::Tree big(std::int64_t value) {
    return expr::constant(duckdb::Value::BIGINT(value));
}

/// Return a constant DOUBLE.
expr::Tree real(double value) {
    return expr::constant(duckdb::Value::DOUBLE(value));
}

/// Return a value cast to a type.
expr::Tree cast(const duckdb::LogicalType &type, expr::Tree value) {
    return duckdb::make_uniq<duckdb::CastExpression>(type, std::move(value));
}

/// Return a comparison.
expr::Tree compare(duckdb::ExpressionType type, expr::Tree left, expr::Tree right) {
    return duckdb::make_uniq<duckdb::ComparisonExpression>(type, std::move(left), std::move(right));
}

/// Return `left = right`.
expr::Tree equal(expr::Tree left, expr::Tree right) {
    return compare(duckdb::ExpressionType::COMPARE_EQUAL, std::move(left), std::move(right));
}

/// Return a conjunction (AND or OR) of two conditions.
expr::Tree both(duckdb::ExpressionType type, expr::Tree left, expr::Tree right) {
    return duckdb::make_uniq<duckdb::ConjunctionExpression>(type, std::move(left),
                                                            std::move(right));
}

/// Return `CASE WHEN when THEN then ELSE otherwise END`.
expr::Tree choose(expr::Tree when, expr::Tree then, expr::Tree otherwise) {
    auto choice = duckdb::make_uniq<duckdb::CaseExpression>();
    duckdb::CaseCheck check;
    check.when_expr = std::move(when);
    check.then_expr = std::move(then);
    choice->CaseChecksMutable().push_back(std::move(check));
    choice->ElseMutable() = std::move(otherwise);
    return choice;
}

/// Return `lambda parameter: body`.
expr::Tree lambda(std::string_view parameter, expr::Tree body) {
    return duckdb::make_uniq<duckdb::LambdaExpression>(
        duckdb::vector<std::string>{std::string(parameter)}, std::move(body));
}

/// Return a struct of named fields: `struct_pack(name := value, …)`.
/// @param names The fields' names, in order.
/// @param values Their values, in the same order.
template <class... Trees>
expr::Tree pack(const std::array<std::string_view, sizeof...(Trees)> &names, Trees... values) {
    std::vector<expr::Tree> args;
    args.reserve(sizeof...(Trees));
    (args.push_back(std::move(values)), ...);
    for (std::size_t at = 0; at < args.size(); ++at) {
        args.at(at)->SetAlias(duckdb::Identifier(names.at(at)));
    }
    return expr::call("struct_pack", std::move(args));
}

/// Return a grouping set of the first `count` group expressions.
duckdb::GroupingSet first_groups(std::size_t count) {
    duckdb::GroupingSet set;
    for (std::size_t at = 0; at < count; ++at) {
        set.insert(duckdb::ProjectionIndex(at));
    }
    return set;
}

/// Return an expression aliased.
expr::Tree named(expr::Tree value, std::string_view alias) {
    value->SetAlias(duckdb::Identifier(alias));
    return value;
}

/// Return a stage's reference under an alias.
duckdb::unique_ptr<duckdb::TableRef> aliased(std::string_view stage, std::string_view alias) {
    auto ref = stage_ref(stage);
    ref->alias = duckdb::Identifier(alias);
    return ref;
}

/// Return a select node as a table in a FROM, under an alias.
duckdb::unique_ptr<duckdb::TableRef> subquery(duckdb::unique_ptr<duckdb::QueryNode> node,
                                              std::string_view alias) {
    auto statement = duckdb::make_uniq<duckdb::SelectStatement>();
    statement->node = std::move(node);
    return duckdb::make_uniq<duckdb::SubqueryRef>(std::move(statement), duckdb::Identifier(alias));
}

/// Return a select of items from a table.
duckdb::unique_ptr<duckdb::SelectNode> select(std::vector<expr::Tree> items,
                                              duckdb::unique_ptr<duckdb::TableRef> from) {
    auto node = duckdb::make_uniq<duckdb::SelectNode>();
    for (auto &item : items) {
        node->select_list.push_back(std::move(item));
    }
    node->from_table = std::move(from);
    return node;
}

/// Return a stage of a query node, `MATERIALIZED` when asked.
duckdb::unique_ptr<duckdb::CommonTableExpressionInfo>
stage_of(duckdb::unique_ptr<duckdb::QueryNode> node, bool materialized) {
    auto info = duckdb::make_uniq<duckdb::CommonTableExpressionInfo>();
    info->query_node = std::move(node);
    if (materialized) {
        info->materialized = duckdb::CTEMaterialize::CTE_MATERIALIZE_ALWAYS;
    }
    return info;
}

/// The ranks of a quantile among `n` present values ranked from 1 in
/// ascending order, and the weight between them, as numpy computes them
/// (the old `_ranks`), in DOUBLE, so a position numpy finds whole is whole
/// here too.
struct Ranks {
    expr::Tree low;
    expr::Tree high;
    expr::Tree weight;
};

/// Return a quantile's ranks.
/// @param n Builds the number of present values.
/// @param q Builds the quantile.
/// @param m Builds the method's code.
Ranks ranks(const auto &n, const auto &q, const auto &m) {
    // linear: numpy's virtual index (n - 1) * q, counted from 0; ranks from 1.
    const auto index = [&] { return fn("*", fn("-", n(), big(1)), q()); };
    const auto linear_low = [&] { return fn("+", fn("floor", index()), big(1)); };
    // averaged_inverted_cdf: g = n * q; a whole g averages ranks g and g + 1,
    // else rank ceil(g); each rank held within [1, n].
    const auto g = [&] { return fn("*", n(), q()); };
    const auto whole = [&] { return equal(g(), fn("floor", g())); };
    const auto inverted_low = [&] {
        return fn("greatest", fn("least", fn("ceil", g()), n()), big(1));
    };
    const auto linear = [&] {
        return equal(m(), expr::constant(duckdb::Value::INTEGER(linear_code)));
    };
    return {
        .low = choose(linear(), linear_low(), inverted_low()),
        .high =
            choose(linear(), fn("least", fn("+", linear_low(), big(1)), n()),
                   choose(whole(), fn("greatest", fn("least", fn("+", g(), big(1)), n()), big(1)),
                          inverted_low())),
        .weight = choose(linear(), fn("-", index(), fn("floor", index())),
                         choose(whole(), real(half), real(0.0))),
    };
}

} // namespace

Sort::Sort(const Placed &placed, std::string stage)
    : placed_(&placed), stage_(std::move(stage) + "_quantile") {}

expr::Tree Sort::read(const duckdb::ParsedExpression &node, bool in_aggregate) {
    const auto &function = node.Cast<duckdb::FunctionExpression>();
    const auto &args = function.GetArguments();
    const duckdb::ParsedExpression &values = args.at(0).GetExpression();
    const duckdb::ParsedExpression &q = args.at(1).GetExpression();
    const duckdb::ParsedExpression &method = args.at(2).GetExpression();
    std::int32_t code = linear_code;
    if (method.Equals(*expr::constant(duckdb::Value("averaged_inverted_cdf")))) {
        code = inverted_code;
    } else if (!method.Equals(*expr::constant(duckdb::Value("linear")))) {
        throw core::StepError(
            std::format("{} (step {}) learns a quantile by the method {}.", placed_->name,
                        placed_->position, method.ToString()),
            "sqlearn learns a quantile by numpy's 'linear' or 'averaged_inverted_cdf', given as "
            "text.",
            "build it with sq.agg.quantile, sq.agg.median or sq.agg.iqr.", placed_->name,
            placed_->position);
    }
    // One tag a distinct sorted value, so the quantiles of one value (an IQR
    // and a median) share its rows.
    std::size_t tag = 0;
    while (tag < sorted_.size() && !sorted_.at(tag)->Equals(values)) {
        ++tag;
    }
    if (tag == sorted_.size()) {
        sorted_.push_back(values.Copy());
    }
    std::size_t index = 0;
    while (index < asked_.size() &&
           !(asked_.at(index).tag == tag && asked_.at(index).code == code &&
             asked_.at(index).q->Equals(q))) {
        ++index;
    }
    if (index == asked_.size()) {
        asked_.push_back({.tag = tag, .q = q.Copy(), .code = code});
    }
    expr::Tree list = col(stage_, "qs");
    if (!in_aggregate) {
        list = fn("any_value", std::move(list));
    }
    expr::Tree value =
        fn("list_extract", std::move(list), big(static_cast<std::int64_t>(index) + 1));
    value->SetAlias(node.GetAlias());
    return value;
}

void Sort::add(duckdb::CommonTableExpressionMap &ctes, const Frame &frame) const {
    const std::string values_stage = stage_ + "_values";
    const std::string tally_stage = stage_ + "_tally";
    const std::string counts_stage = stage_ + "_counts";

    // The present values of every sorted value, tagged, in one UNION ALL of
    // one branch a tag.
    std::vector<duckdb::unique_ptr<duckdb::SelectNode>> branches;
    for (std::size_t tag = 0; tag < sorted_.size(); ++tag) {
        expr::Tree value = sorted_.at(tag)->Copy();
        point(value, frame);
        std::vector<expr::Tree> items;
        items.push_back(named(big(static_cast<std::int64_t>(tag)), "t"));
        items.push_back(named(cast(duckdb::LogicalType::DOUBLE, std::move(value)), "x"));
        branches.push_back(select(std::move(items), stage_ref(frame.stage)));
    }
    duckdb::unique_ptr<duckdb::QueryNode> tagged;
    if (branches.size() == 1) {
        tagged = std::move(branches.front());
    } else {
        auto all = duckdb::make_uniq<duckdb::SetOperationNode>();
        all->setop_type = duckdb::SetOperationType::UNION;
        all->setop_all = true;
        for (auto &branch : branches) {
            all->children.push_back(std::move(branch));
        }
        tagged = std::move(all);
    }
    std::vector<expr::Tree> kept;
    kept.push_back(col("t"));
    kept.push_back(col("x"));
    auto present = select(std::move(kept), subquery(std::move(tagged), "tagged"));
    present->where_clause = both(duckdb::ExpressionType::CONJUNCTION_AND,
                                 duckdb::make_uniq<duckdb::OperatorExpression>(
                                     duckdb::ExpressionType::OPERATOR_IS_NOT_NULL, col("x")),
                                 duckdb::make_uniq<duckdb::OperatorExpression>(
                                     duckdb::ExpressionType::OPERATOR_NOT, fn("isnan", col("x"))));
    ctes.map.insert(duckdb::Identifier(values_stage), stage_of(std::move(present), false));

    // The count of each tag's present values.
    std::vector<expr::Tree> tally_items;
    tally_items.push_back(col("t"));
    tally_items.push_back(named(fn("count_star"), "n"));
    auto tally = select(std::move(tally_items), stage_ref(values_stage));
    tally->groups.group_expressions.push_back(col("t"));
    tally->groups.grouping_sets.push_back(first_groups(1));
    ctes.map.insert(duckdb::Identifier(tally_stage), stage_of(std::move(tally), true));

    // The quantiles asked, one list a tag of {i, q, m}.
    std::vector<std::vector<expr::Tree>> per_tag(sorted_.size());
    for (std::size_t index = 0; index < asked_.size(); ++index) {
        const Asked &asked = asked_.at(index);
        per_tag.at(asked.tag).push_back(pack({"i", "q", "m"}, big(static_cast<std::int64_t>(index)),
                                             cast(duckdb::LogicalType::DOUBLE, asked.q->Copy()),
                                             expr::constant(duckdb::Value::INTEGER(asked.code))));
    }
    std::vector<expr::Tree> lists;
    lists.reserve(per_tag.size());
    for (auto &one : per_tag) {
        lists.push_back(expr::call("list_value", std::move(one)));
    }
    expr::Tree asked_list = expr::call("list_value", std::move(lists));

    // Each tag's start, the counts of the tags before it, and its quantiles'
    // ranks and weights.
    const auto n = [] { return col("c", "n"); };
    const auto q = [] { return field(col("s"), "q"); };
    const auto m = [] { return field(col("s"), "m"); };
    Ranks rank = ranks(n, q, m);
    expr::Tree ranked = fn(
        "list_transform", fn("list_extract", std::move(asked_list), fn("+", col("c", "t"), big(1))),
        lambda("s", pack({"i", "lo", "hi", "w"}, field(col("s"), "i"),
                         cast(duckdb::LogicalType::BIGINT, std::move(rank.low)),
                         cast(duckdb::LogicalType::BIGINT, std::move(rank.high)),
                         std::move(rank.weight))));
    std::vector<expr::Tree> counts_items;
    counts_items.push_back(named(col("c", "t"), "t"));
    std::vector<expr::Tree> sum_or_zero;
    sum_or_zero.push_back(fn("sum", col("b", "n")));
    sum_or_zero.push_back(big(0));
    counts_items.push_back(
        named(cast(duckdb::LogicalType::BIGINT, expr::coalesce(std::move(sum_or_zero))), "start"));
    counts_items.push_back(named(std::move(ranked), "g"));
    auto before = duckdb::make_uniq<duckdb::JoinRef>(duckdb::JoinRefType::REGULAR);
    before->type = duckdb::JoinType::LEFT;
    before->left = aliased(tally_stage, "c");
    before->right = aliased(tally_stage, "b");
    before->condition =
        compare(duckdb::ExpressionType::COMPARE_LESSTHAN, col("b", "t"), col("c", "t"));
    auto counts = select(std::move(counts_items), std::move(before));
    counts->groups.group_expressions.push_back(col("c", "t"));
    counts->groups.group_expressions.push_back(col("c", "n"));
    counts->groups.grouping_sets.push_back(first_groups(2));
    ctes.map.insert(duckdb::Identifier(counts_stage), stage_of(std::move(counts), false));

    // The one sort: every tag's values numbered by one window, no partition.
    // The frame DuckDB's parser gives a window with none written.
    auto number = duckdb::make_uniq<duckdb::WindowExpression>("", "", "row_number");
    number->WindowStartMutable() = duckdb::WindowBoundary::UNBOUNDED_PRECEDING;
    number->WindowEndMutable() = duckdb::WindowBoundary::CURRENT_ROW_RANGE;
    number->OrderByMutable().emplace_back(duckdb::OrderType::ASCENDING,
                                          duckdb::OrderByNullType::NULLS_LAST, col("t"));
    number->OrderByMutable().emplace_back(duckdb::OrderType::ASCENDING,
                                          duckdb::OrderByNullType::NULLS_LAST, col("x"));
    std::vector<expr::Tree> sorted_items;
    sorted_items.push_back(col("t"));
    sorted_items.push_back(col("x"));
    sorted_items.push_back(named(std::move(number), "r"));
    auto sorted = select(std::move(sorted_items), stage_ref(values_stage));

    // Each sorted row joined to its tag's counts, its rank within its tag `k`.
    auto joined = duckdb::make_uniq<duckdb::JoinRef>(duckdb::JoinRefType::REGULAR);
    joined->left = subquery(std::move(sorted), "ordered");
    joined->right = stage_ref(counts_stage);
    joined->using_columns.emplace_back("t");
    std::vector<expr::Tree> rank_items;
    rank_items.push_back(col("x"));
    rank_items.push_back(named(fn("-", col("r"), col("start")), "k"));
    rank_items.push_back(col("g"));
    auto within = select(std::move(rank_items), std::move(joined));

    // The rows a quantile needs, each with the quantiles it is a rank of.
    std::vector<expr::Tree> needed_items;
    needed_items.push_back(col("k"));
    needed_items.push_back(col("x"));
    needed_items.push_back(
        named(fn("unnest", fn("list_filter", col("g"),
                              lambda("s", both(duckdb::ExpressionType::CONJUNCTION_OR,
                                               equal(field(col("s"), "lo"), col("k")),
                                               equal(field(col("s"), "hi"), col("k")))))),
              "u"));
    auto needed = select(std::move(needed_items), subquery(std::move(within), "within"));

    // The rows kept, streamed into one list.
    std::vector<expr::Tree> gathered_items;
    gathered_items.push_back(named(
        fn("list", pack({"i", "a", "b", "w", "x"}, field(col("u"), "i"),
                        equal(col("k"), field(col("u"), "lo")),
                        equal(col("k"), field(col("u"), "hi")), field(col("u"), "w"), col("x"))),
        "f"));
    auto gathered = select(std::move(gathered_items), subquery(std::move(needed), "needed"));

    // Each quantile from its low and high entries, as numpy interpolates.
    const auto entry = [](std::string_view side) {
        return fn(
            "list_extract",
            fn("list_filter", col("f"),
               lambda("e", both(duckdb::ExpressionType::CONJUNCTION_AND,
                                equal(field(col("e"), "i"), col("j")), field(col("e"), side)))),
            big(1));
    };
    const auto low = [&] { return field(entry("a"), "x"); };
    const auto high = [&] { return field(entry("b"), "x"); };
    const auto weight = [&] {
        std::vector<expr::Tree> either;
        either.push_back(field(entry("a"), "w"));
        either.push_back(field(entry("b"), "w"));
        return expr::coalesce(std::move(either));
    };
    const auto spread = [&] { return fn("-", high(), low()); };
    expr::Tree value = choose(
        equal(weight(), real(0.0)), low(),
        choose(compare(duckdb::ExpressionType::COMPARE_GREATERTHANOREQUALTO, weight(), real(half)),
               fn("-", high(), fn("*", spread(), fn("-", real(1.0), weight()))),
               fn("+", low(), fn("*", spread(), weight()))));
    std::vector<expr::Tree> quantile_items;
    quantile_items.push_back(
        named(fn("list_transform", fn("range", big(static_cast<std::int64_t>(asked_.size()))),
                 lambda("j", std::move(value))),
              "qs"));
    auto quantiles = select(std::move(quantile_items), subquery(std::move(gathered), "gathered"));
    ctes.map.insert(duckdb::Identifier(stage_), stage_of(std::move(quantiles), true));
}

} // namespace sq::compose::detail
