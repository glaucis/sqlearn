/// @file
/// The levels of a learn stage (ADR 0078). An aggregate's level is 1 when
/// its argument holds none, else one more than the highest inside it: an
/// inner value must be complete before the outer argument is computed on any
/// row, so each level beyond the first is another pass over the data. The
/// learned values are walked once, children before their parent, with an
/// explicit stack (ADR 0098); each marker (G1's `__sqlearn_quantile`,
/// `__sqlearn_mode`, `__sqlearn_std`, `__sqlearn_var`) anywhere, and each
/// aggregate inside another, is placed in its level and replaced by a
/// reference to that level's one-row stage:
///
///     <base>_quantile, _mode, _mean, _var    the sort, the modes, the passes
///     <base>_plain AS MATERIALIZED (SELECT <aggregate> AS p0, …
///                                   FROM <frame>[, <below>…])
///
/// `<base>` the learn stage's name for level 1, `<stage>_l<k>` for level
/// `k`, and `<below>` the one-row stages of lower levels its values read. An
/// aggregate not inside another stays in the learn stage, which reads every
/// level's one-row stages. A missing inner value is fed to the outer
/// aggregate as NULL, each aggregate doing with it what its SQL does; a
/// user's own DuckDB aggregate is learned as written, and nothing is
/// rewritten (`std(x - mean(x))` is learned as written). An aggregate is
/// known by DuckDB's own catalogue, never by a list of sqlearn's.
#include "compose/compose.hpp"
#include "compose/stages.hpp"

#include "core/error.hpp"
#include "expr/helpers.hpp"
#include "expr/tree.hpp"

#include "duckdb/catalog/catalog.hpp"
#include "duckdb/catalog/catalog_entry.hpp"
#include "duckdb/catalog/entry_lookup_info.hpp"
#include "duckdb/common/enums/catalog_type.hpp"
#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/enums/on_entry_not_found.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/insertion_order_preserving_map.hpp" // IWYU pragma: keep
#include "duckdb/common/optional_ptr.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/parser/common_table_expression_info.hpp" // IWYU pragma: keep
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/expression/function_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/parsed_expression_iterator.hpp"
#include "duckdb/parser/qualified_name.hpp"
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/result_modifier.hpp"

#include <algorithm>
#include <cstddef>
#include <deque>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map> // IWYU pragma: keep
#include <unordered_set> // IWYU pragma: keep
#include <utility>
#include <vector>

namespace sq::compose::detail {

namespace {

/// Return the marker a node is, if it is one: an unqualified call of a
/// marker's name.
/// @param node Any node.
/// @return The marker's name, or none.
std::optional<std::string_view> marker_of(const duckdb::ParsedExpression &node) {
    if (node.GetExpressionClass() != duckdb::ExpressionClass::FUNCTION) {
        return std::nullopt;
    }
    const auto &function = node.Cast<duckdb::FunctionExpression>();
    const auto &qualified = function.GetQualifiedName();
    if (!qualified.Catalog().empty() || !qualified.Schema().empty()) {
        return std::nullopt;
    }
    const std::string &name = function.FunctionName().GetIdentifierName();
    for (const std::string_view marker : {expr::std_marker, expr::var_marker, expr::quantile_marker,
                                          expr::mode_marker, expr::target_stats_marker}) {
        if (name == marker) {
            return marker;
        }
    }
    return std::nullopt;
}

/// Refuse a marker sqlearn does not learn yet (the target's statistics), or
/// one not as sq.agg builds it: one value a row for a standard deviation, a
/// variance or a mode; the value sorted, `q` and the method for a quantile;
/// never DISTINCT, a FILTER or an ORDER BY.
/// @param node The marker's call.
/// @param marker Its name.
/// @param placed The step learning it.
/// @throws core::StepError For either.
void refuse_shape(const duckdb::ParsedExpression &node, std::string_view marker,
                  const Placed &placed) {
    const bool quantile = marker == expr::quantile_marker;
    const bool mode = marker == expr::mode_marker;
    if (!quantile && !mode && marker != expr::std_marker && marker != expr::var_marker) {
        throw core::StepError(
            std::format("{} (step {}) learns {}, which sqlearn does not learn yet.", placed.name,
                        placed.position, marker),
            std::format("{} is learned from the target, by stages of its own, which this build "
                        "does not have yet.",
                        marker),
            "learn the column's statistics with sq.agg's aggregates for now.", placed.name,
            placed.position);
    }
    const auto &function = node.Cast<duckdb::FunctionExpression>();
    const std::size_t arity = quantile ? 3 : 1;
    if (function.GetArguments().size() != arity || function.Distinct() || function.Filter() ||
        !function.OrderBy()->orders.empty()) {
        throw core::StepError(
            std::format("{} (step {}) learns {} of {} arguments.", placed.name, placed.position,
                        marker, function.GetArguments().size()),
            std::format("{} takes {} as sq.agg builds it, and nothing else.", marker,
                        quantile ? "a value a row, q and the method" : "one value a row"),
            quantile ? "build it with sq.agg.quantile, sq.agg.median or sq.agg.iqr."
            : mode   ? "build it with sq.agg.mode."
                     : "build it with sq.agg.std or sq.agg.var.",
            placed.name, placed.position);
    }
}

/// Return the children of a node the walk visits: a quantile marker's value
/// sorted alone (its q and method are constants, refused otherwise), every
/// child of any other node.
/// @param node The node.
/// @param marker The marker it is, if it is one.
/// @return Their slots, in DuckDB's order.
std::vector<duckdb::unique_ptr<duckdb::ParsedExpression> *>
children_of(duckdb::ParsedExpression &node, std::optional<std::string_view> marker) {
    std::vector<duckdb::unique_ptr<duckdb::ParsedExpression> *> children;
    if (marker == expr::quantile_marker) {
        children.push_back(&node.Cast<duckdb::FunctionExpression>()
                                .GetArgumentsMutable()
                                .front()
                                .GetExpressionMutable());
        return children;
    }
    duckdb::ParsedExpressionIterator::EnumerateChildren(
        node, [&children](duckdb::unique_ptr<duckdb::ParsedExpression> &child) {
            children.push_back(&child);
        });
    return children;
}

} // namespace

Levels::Levels(duckdb::ClientContext &context, const Placed &placed, std::string stage)
    : context_(&context), placed_(&placed), stage_(std::move(stage)) {}

Levels::Level &Levels::level(std::size_t k) {
    while (levels_.size() < k) {
        const std::size_t number = levels_.size() + 1;
        std::string base = number == 1 ? stage_ : std::format("{}_l{}", stage_, number);
        Level made{.base = base,
                   .sort = Sort(*placed_, base),
                   .mode = Mode(base),
                   .passes = Passes(base),
                   .plain = {},
                   .reads = {}};
        rows_.insert(made.sort.stage());
        rows_.insert(made.mode.stage());
        rows_.insert(made.passes.var_stage());
        rows_.insert(made.base + "_plain");
        levels_.push_back(std::move(made));
    }
    return levels_.at(k - 1);
}

bool Levels::aggregate(const duckdb::ParsedExpression &function) {
    if (function.GetExpressionClass() != duckdb::ExpressionClass::FUNCTION) {
        return false;
    }
    const auto &qualified = function.Cast<duckdb::FunctionExpression>().GetQualifiedName();
    const std::string key = qualified.ToString();
    if (const auto known = aggregates_.find(key); known != aggregates_.end()) {
        return known->second;
    }
    // The lookup's own transaction clears an interrupt pending on the
    // connection when it begins, as DuckDB's queries do; one pending is the
    // user's (a Ctrl-C while the statement is built), so it is taken here,
    // as a query takes it, and reaches the caller, never read as an answer.
    // ClearInterrupt resets this connection's own flag alone
    // (ClientContext::interrupt_state); another connection's interrupt, or a
    // base connection's that IsInterrupted also reads, is left as it is.
    if (context_->IsInterrupted()) {
        context_->ClearInterrupt();
        throw duckdb::InterruptException();
    }
    bool found = false;
    context_->RunFunctionInTransaction([&] {
        // Scalar, aggregate and window functions share one set of the
        // catalogue: a lookup of one kind finds any of them, as DuckDB's
        // binder looks a call up. A name in no catalogue is found as none
        // (RETURN_NULL, a catalogue not attached too), and DuckDB refuses
        // it when the statement binds; anything else DuckDB throws here
        // reaches the caller.
        const auto entry = duckdb::Catalog::GetEntry(
            *context_,
            duckdb::EntryLookupInfo(duckdb::CatalogType::SCALAR_FUNCTION_ENTRY, qualified),
            duckdb::OnEntryNotFound::RETURN_NULL);
        found = entry && entry->type == duckdb::CatalogType::AGGREGATE_FUNCTION_ENTRY;
    });
    aggregates_.emplace(key, found);
    return found;
}

bool Levels::holds_aggregate(const duckdb::ParsedExpression &tree) {
    std::vector<const duckdb::ParsedExpression *> stack{&tree};
    while (!stack.empty()) {
        const duckdb::ParsedExpression &node = *stack.back();
        stack.pop_back();
        if (node.GetExpressionClass() == duckdb::ExpressionClass::WINDOW || marker_of(node) ||
            aggregate(node)) {
            return true;
        }
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            node, [&stack](const duckdb::ParsedExpression &child) { stack.push_back(&child); });
    }
    return false;
}

void Levels::refuse(const duckdb::ParsedExpression &node, std::string_view marker) {
    const auto &function = node.Cast<duckdb::FunctionExpression>();
    if (marker == expr::target_stats_marker) {
        for (const auto &argument : function.GetArguments()) {
            if (holds_aggregate(argument.GetExpression())) {
                throw core::StepError(
                    std::format("{} (step {}) learns an aggregate inside {}.", placed_->name,
                                placed_->position, marker),
                    std::format("{} is learned per fold and category from the rows themselves, "
                                "so an aggregate inside it ({}) is not learned there.",
                                marker, argument.GetExpression().ToString()),
                    "learn the inner aggregate in an earlier step.", placed_->name,
                    placed_->position);
            }
        }
    }
    refuse_shape(node, marker, *placed_);
    if (marker != expr::quantile_marker) {
        return;
    }
    // q and the method are constants as sq.agg builds them, read by the
    // sort's list of quantiles asked, never per row.
    for (std::size_t at = 1; at < function.GetArguments().size(); ++at) {
        const duckdb::ParsedExpression &argument = function.GetArguments().at(at).GetExpression();
        if (holds_aggregate(argument)) {
            throw core::StepError(
                std::format("{} (step {}) learns a quantile whose q or method holds an "
                            "aggregate ({}).",
                            placed_->name, placed_->position, argument.ToString()),
                "q and the method are constants, as sq.agg builds them.",
                "build it with sq.agg.quantile, sq.agg.median or sq.agg.iqr.", placed_->name,
                placed_->position);
        }
    }
}

expr::Tree Levels::place(expr::Tree &node, std::optional<std::string_view> marker, std::size_t k,
                         bool in_aggregate) {
    Level &here = level(k);
    // The one-row stages of the levels below that it reads, which its
    // level's stages join.
    std::vector<const duckdb::ParsedExpression *> stack{node.get()};
    while (!stack.empty()) {
        const duckdb::ParsedExpression &inner = *stack.back();
        stack.pop_back();
        if (inner.GetExpressionClass() == duckdb::ExpressionClass::COLUMN_REF) {
            const auto &names = inner.Cast<duckdb::ColumnRefExpression>().ColumnNames();
            if (names.size() == 2 && rows_.contains(names.front().GetIdentifierName()) &&
                std::ranges::find(here.reads, names.front().GetIdentifierName()) ==
                    here.reads.end()) {
                here.reads.push_back(names.front().GetIdentifierName());
            }
            continue;
        }
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            inner, [&stack](const duckdb::ParsedExpression &child) { stack.push_back(&child); });
    }
    if (marker == expr::quantile_marker) {
        return here.sort.read(*node, in_aggregate);
    }
    if (marker == expr::mode_marker) {
        return here.mode.read(*node, in_aggregate);
    }
    if (marker) {
        return here.passes.read(*node, in_aggregate);
    }
    // An aggregate inside another: one column of the level's plain stage a
    // distinct aggregate, read on every row.
    std::size_t index = 0;
    while (index < here.plain.size() && !here.plain.at(index)->Equals(*node)) {
        ++index;
    }
    if (index == here.plain.size()) {
        here.plain.push_back(node->Copy());
    }
    expr::Tree value = col(here.base + "_plain", std::format("p{}", index));
    value->SetAlias(node->GetAlias());
    return value;
}

std::vector<expr::Tree *> Levels::open(duckdb::ParsedExpression &node,
                                       std::optional<std::string_view> marker) {
    if (marker) {
        refuse(node, *marker);
    }
    return children_of(node, marker);
}

void Levels::take(expr::Tree &value) {
    // Each node visited twice: first to check it and push its children,
    // then, its children placed, to place it. A node's height is the highest
    // level inside it, 0 for none; the first visit holds the root's.
    struct Visit {
        expr::Tree *slot;
        std::size_t parent;
        bool inside;
        bool expanded;
        std::size_t height;
    };
    std::vector<Visit> visits{
        {.slot = nullptr, .parent = 0, .inside = false, .expanded = true, .height = 0},
        {.slot = &value, .parent = 0, .inside = false, .expanded = false, .height = 0}};
    std::vector<std::size_t> stack{1};
    while (!stack.empty()) {
        const std::size_t at = stack.back();
        duckdb::ParsedExpression &node = **visits.at(at).slot;
        const auto marker = marker_of(node);
        const bool counted = marker || aggregate(node);
        if (!visits.at(at).expanded) {
            visits.at(at).expanded = true;
            // A window is not an aggregate: one over a top-level aggregate
            // stays in the learn stage, and a marker inside one is read once.
            const bool inside = visits.at(at).inside || counted;
            for (expr::Tree *child : open(node, marker)) {
                visits.push_back({.slot = child,
                                  .parent = at,
                                  .inside = inside,
                                  .expanded = false,
                                  .height = 0});
                stack.push_back(visits.size() - 1);
            }
            continue;
        }
        stack.pop_back();
        const Visit visit = visits.at(at);
        std::size_t height = visit.height;
        if (counted) {
            ++height;
            // An aggregate not inside another stays in the learn stage.
            if (marker || visit.inside) {
                *visit.slot = place(*visit.slot, marker, height, visit.inside);
            }
        }
        visits.at(visit.parent).height = std::max(visits.at(visit.parent).height, height);
    }
    top_ = std::max(top_, visits.front().height);
}

std::string Levels::first_read(const Level &level) {
    return level.passes.empty() ? level.base + "_plain" : level.passes.mean_stage();
}

bool Levels::reads_row(const duckdb::ParsedExpression &node) const {
    if (node.GetExpressionClass() != duckdb::ExpressionClass::COLUMN_REF) {
        return false;
    }
    const auto &names = node.Cast<duckdb::ColumnRefExpression>().ColumnNames();
    return names.size() == 2 && rows_.contains(names.front().GetIdentifierName());
}

std::optional<bool> Levels::reads_frame_alone(const duckdb::ParsedExpression &aggregate,
                                              const Frame &frame) const {
    bool rows = false;
    bool data = false;
    std::vector<const duckdb::ParsedExpression *> stack{&aggregate};
    while (!stack.empty()) {
        const duckdb::ParsedExpression &node = *stack.back();
        stack.pop_back();
        if (node.GetExpressionClass() == duckdb::ExpressionClass::COLUMN_REF) {
            const auto &names = node.Cast<duckdb::ColumnRefExpression>().ColumnNames();
            rows = rows || reads_row(node);
            data = data || (names.size() == 2 && names.front().GetIdentifierName() == frame.stage);
        }
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            node, [&stack](const duckdb::ParsedExpression &child) { stack.push_back(&child); });
    }
    if (rows && data) {
        return std::nullopt;
    }
    return !rows;
}

std::optional<std::vector<expr::Tree *>> Levels::foldable(std::span<expr::Tree> items,
                                                          const Frame &frame) {
    std::vector<expr::Tree *> plain;
    std::vector<expr::Tree *> stack;
    for (expr::Tree &item : items) {
        stack.push_back(&item);
    }
    while (!stack.empty()) {
        expr::Tree *slot = stack.back();
        stack.pop_back();
        duckdb::ParsedExpression &node = **slot;
        const auto kind = node.GetExpressionClass();
        if (kind == duckdb::ExpressionClass::WINDOW || kind == duckdb::ExpressionClass::SUBQUERY ||
            (kind == duckdb::ExpressionClass::COLUMN_REF && !reads_row(node))) {
            return std::nullopt;
        }
        if (!aggregate(node)) {
            duckdb::ParsedExpressionIterator::EnumerateChildren(
                node, [&stack](duckdb::unique_ptr<duckdb::ParsedExpression> &child) {
                    stack.push_back(&child);
                });
            continue;
        }
        const auto alone = reads_frame_alone(node, frame);
        if (!alone) {
            return std::nullopt;
        }
        if (*alone) {
            plain.push_back(slot);
        }
    }
    return plain;
}

std::optional<std::string> Levels::fold(std::span<expr::Tree> items, const Frame &frame) {
    const auto target = std::ranges::find_if(
        levels_, [](const Level &one) { return !one.passes.empty() || !one.plain.empty(); });
    if (target == levels_.end()) {
        return std::nullopt;
    }
    // Found before anything is changed: a reference or a window outside an
    // aggregate, or an aggregate reading both a one-row stage and the frame
    // (a value nested in the learn stage itself), leaves it as it is.
    const auto plain = foldable(items, frame);
    if (!plain) {
        return std::nullopt;
    }
    std::string stage = first_read(*target);
    for (expr::Tree *slot : *plain) {
        const std::string name = std::format("a{}", folded_.size());
        expr::Tree read = fn("any_value", col(stage, name));
        read->SetAlias((*slot)->GetAlias());
        folded_.push_back(named(std::move(*slot), name));
        *slot = std::move(read);
    }
    fold_level_ = static_cast<std::size_t>(target - levels_.begin());
    return stage;
}

std::string Levels::first_reason(std::size_t k) const {
    const Level &one = levels_.at(k);
    if (fold_level_ == k) {
        return learn_reason();
    }
    return one.plain.empty() ? "the standard deviation's first pass" : nested(k + 1);
}

std::string Levels::nested(std::size_t k) {
    return std::format("level {} of nested aggregates", k);
}

std::string Levels::learn_reason() const {
    return top_ > 1 ? nested(top_) : "the learn stage";
}

std::vector<Read> Levels::passes() const {
    std::vector<Read> reads;
    if (!fold_level_) {
        reads.push_back({.stage = stage_, .reason = learn_reason()});
    }
    for (std::size_t k = 0; k < levels_.size(); ++k) {
        const Level &one = levels_.at(k);
        if (!one.passes.empty() || !one.plain.empty()) {
            reads.push_back({.stage = first_read(one), .reason = first_reason(k)});
        }
        if (!one.passes.empty()) {
            reads.push_back(one.passes.pass());
        }
        if (!one.sort.empty()) {
            reads.push_back(one.sort.tally());
            reads.push_back(one.sort.pass());
        }
        if (!one.mode.empty()) {
            reads.push_back(one.mode.pass());
        }
    }
    return reads;
}

std::vector<expr::Tree> Levels::first_items(std::size_t k, const Frame &frame) const {
    const Level &one = levels_.at(k);
    std::vector<expr::Tree> first;
    for (std::size_t index = 0; index < one.plain.size(); ++index) {
        expr::Tree item = render(*one.plain.at(index));
        point(item, frame);
        first.push_back(named(std::move(item), std::format("p{}", index)));
    }
    if (fold_level_ == k) {
        for (const expr::Tree &item : folded_) {
            first.push_back(item->Copy());
        }
    }
    return first;
}

std::string Levels::add_first(duckdb::CommonTableExpressionMap &ctes, std::size_t k,
                              const Frame &frame) const {
    const Level &one = levels_.at(k);
    std::string plain = one.base + "_plain";
    std::vector<expr::Tree> first = first_items(k, frame);
    if (one.passes.empty()) {
        ctes.map.insert(duckdb::Identifier(plain),
                        stage_of(select(std::move(first), frame_with(frame, one.reads)), true));
        return plain;
    }
    one.passes.add(ctes, frame, one.reads, std::move(first));
    if (one.plain.empty()) {
        return {};
    }
    // Read back from the first pass's one row: no read of its own.
    const std::string mean = one.passes.mean_stage();
    std::vector<expr::Tree> items;
    items.reserve(one.plain.size());
    for (std::size_t index = 0; index < one.plain.size(); ++index) {
        const std::string name = std::format("p{}", index);
        items.push_back(named(col(mean, name), name));
    }
    ctes.map.insert(duckdb::Identifier(plain),
                    stage_of(select(std::move(items), stage_ref(mean)), false));
    return plain;
}

std::vector<std::string> Levels::add(duckdb::CommonTableExpressionMap &ctes,
                                     const Frame &frame) const {
    std::vector<std::string> rows;
    for (std::size_t k = 0; k < levels_.size(); ++k) {
        const Level &one = levels_.at(k);
        // The level's one read of the data for its aggregates: its first
        // pass with its plain aggregates beside it (and the learn stage's
        // folded into it), or its plain aggregates alone.
        if (!one.passes.empty() || !one.plain.empty()) {
            if (std::string plain = add_first(ctes, k, frame); !plain.empty()) {
                rows.push_back(std::move(plain));
            }
        }
        if (!one.passes.empty()) {
            rows.push_back(one.passes.var_stage());
        }
        if (!one.sort.empty()) {
            one.sort.add(ctes, frame, one.reads);
            rows.push_back(one.sort.stage());
        }
        if (!one.mode.empty()) {
            one.mode.add(ctes, frame, one.reads);
            rows.push_back(one.mode.stage());
        }
    }
    return rows;
}

void refuse_markers(const duckdb::ParsedExpression &tree, const Placed &placed) {
    std::vector<const duckdb::ParsedExpression *> stack{&tree};
    while (!stack.empty()) {
        const duckdb::ParsedExpression &node = *stack.back();
        stack.pop_back();
        if (const auto marker = marker_of(node)) {
            throw core::Error(
                std::format("{} (step {}) applies {}, a marker only a learned value holds",
                            placed.name, placed.position, *marker),
                "a marker stands for a value learned from the whole column; to_apply reads "
                "it through learned, never builds it",
                core::report_line());
        }
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            node, [&stack](const duckdb::ParsedExpression &child) { stack.push_back(&child); });
    }
}

void refuse_aggregates(const duckdb::ParsedExpression &tree, const Placed &placed,
                       duckdb::ClientContext &context,
                       std::unordered_map<std::string, bool> &known) {
    const auto is_aggregate = [&](const duckdb::FunctionExpression &call) {
        const auto &qualified = call.GetQualifiedName();
        const std::string key = qualified.ToString();
        if (const auto found = known.find(key); found != known.end()) {
            return found->second;
        }
        // As Levels::aggregate: an interrupt pending is the user's, taken
        // here, never cleared by the lookup's own transaction.
        if (context.IsInterrupted()) {
            context.ClearInterrupt();
            throw duckdb::InterruptException();
        }
        bool found = false;
        context.RunFunctionInTransaction([&] {
            const auto entry = duckdb::Catalog::GetEntry(
                context,
                duckdb::EntryLookupInfo(duckdb::CatalogType::SCALAR_FUNCTION_ENTRY, qualified),
                duckdb::OnEntryNotFound::RETURN_NULL);
            found = entry && entry->type == duckdb::CatalogType::AGGREGATE_FUNCTION_ENTRY;
        });
        known.emplace(key, found);
        return found;
    };
    std::vector<const duckdb::ParsedExpression *> stack{&tree};
    while (!stack.empty()) {
        const duckdb::ParsedExpression &node = *stack.back();
        stack.pop_back();
        const auto kind = node.GetExpressionClass();
        if (kind == duckdb::ExpressionClass::WINDOW || kind == duckdb::ExpressionClass::SUBQUERY ||
            kind == duckdb::ExpressionClass::LAMBDA) {
            continue;
        }
        if (kind == duckdb::ExpressionClass::FUNCTION) {
            const auto &call = node.Cast<duckdb::FunctionExpression>();
            if (is_aggregate(call)) {
                throw core::StepError(
                    std::format("{} (step {}) returns an aggregate from its to_apply(), {}(), "
                                "which would collapse the rows to one.",
                                placed.name, placed.position, call.GetQualifiedName().ToString()),
                    "to_apply applies the step to each row; a value computed over the whole "
                    "column is a learned value.",
                    "learn it in to_learn and read it from learned, as {'top': "
                    "sq.agg.max(x)} and x - learned.top.",
                    placed.name, placed.position);
            }
        }
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            node, [&stack](const duckdb::ParsedExpression &child) { stack.push_back(&child); });
    }
}

} // namespace sq::compose::detail
