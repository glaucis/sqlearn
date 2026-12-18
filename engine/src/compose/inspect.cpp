/// @file
/// Static or dynamic (spec §4.2 of docs/specs/native-engine-g3-steps.md, ADR
/// 0075, ADR 0028, #126 G5 and G7): a declared dynamic step and a built-in
/// step's declaration are trusted; an undeclared step is inspected, its
/// `to_apply` asked with two sets of stand-ins for its learned values
/// (references to learn-stage slots, then typed constants), static only when
/// both give one output; a user's declared static step is checked the same
/// way. Each answer is remembered by the step's identity until the session
/// forgets it.
#include "compose/compose.hpp"
#include "compose/stages.hpp"

#include "core/error.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/enums/expression_type.hpp"
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/parser/expression/cast_expression.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/expression/star_expression.hpp"
#include "duckdb/parser/parsed_expression.hpp"
#include "duckdb/parser/parsed_expression_iterator.hpp"
// QueryNode, the input query a select node becomes: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include "duckdb/parser/query_node.hpp" // IWYU pragma: keep
#include "duckdb/parser/tableref/emptytableref.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <format>
// std::default_delete, the deleter of a Tree: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <mutex>
#include <new>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <variant>
#include <vector>

namespace sq::compose {

namespace detail {

namespace {

/// The stage the stand-in references read, as `Learned::references` names it.
constexpr std::string_view inspection_stage = "learn";

/// Return the slot a reference reads: `"learn"."v<k>"` for a slot `k` of
/// the inspection's stage.
/// @param node The node.
/// @param slots The slots' count.
/// @return `k`, or nothing for any other node.
std::optional<std::size_t> slot_of(const duckdb::ParsedExpression &node, std::size_t slots) {
    if (node.GetExpressionClass() != duckdb::ExpressionClass::COLUMN_REF) {
        return std::nullopt;
    }
    const auto &names = node.Cast<duckdb::ColumnRefExpression>().ColumnNames();
    if (names.size() != 2 || names.front().GetIdentifierName() != inspection_stage) {
        return std::nullopt;
    }
    for (std::size_t k = 0; k < slots; ++k) {
        if (names.back().GetIdentifierName() == value_slot(k)) {
            return k;
        }
    }
    return std::nullopt;
}

/// Return a copy of a tree, each reference to a slot its own set gives as a
/// reference and the other set as a constant read as that constant, its
/// alias kept; walked with an explicit stack (ADR 0098).
/// @param tree The tree.
/// @param own The stand-ins it was built from.
/// @param other The other set.
/// @return The copy.
expr::Tree read_as(const duckdb::ParsedExpression &tree, const StandIns &own,
                   const StandIns &other) {
    expr::Tree root = tree.Copy();
    std::vector<expr::Tree *> stack{&root};
    while (!stack.empty()) {
        expr::Tree *slot = stack.back();
        stack.pop_back();
        if (const auto k = slot_of(**slot, own.size())) {
            const std::optional<duckdb::Value> &value =
                *k < other.size() ? other.at(*k) : std::optional<duckdb::Value>{};
            if (!own.at(*k) && value) {
                auto constant = expr::constant(*value);
                constant->SetAlias((*slot)->GetAlias());
                *slot = std::move(constant);
            }
            continue;
        }
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            **slot, [&stack](duckdb::unique_ptr<duckdb::ParsedExpression> &child) {
                stack.push_back(&child);
            });
    }
    return root;
}

/// Return whether two trees are the same: walked side by side with an
/// explicit stack, every node of one class, type and alias with as many
/// children, then DuckDB's own equality for each node's own parts.
/// @param left One tree.
/// @param right The other.
/// @return Whether they are the same.
/// @throws std::bad_alloc When memory ran out.
bool same_tree(const duckdb::ParsedExpression &left, const duckdb::ParsedExpression &right) {
    std::vector<std::pair<const duckdb::ParsedExpression *, const duckdb::ParsedExpression *>>
        stack{{&left, &right}};
    std::vector<const duckdb::ParsedExpression *> lefts;
    std::vector<const duckdb::ParsedExpression *> rights;
    while (!stack.empty()) {
        const auto [one, two] = stack.back();
        stack.pop_back();
        if (one->GetExpressionClass() != two->GetExpressionClass() ||
            one->GetExpressionType() != two->GetExpressionType() ||
            one->GetAlias() != two->GetAlias()) {
            return false;
        }
        lefts.clear();
        rights.clear();
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            *one, [&lefts](const duckdb::ParsedExpression &child) { lefts.push_back(&child); });
        duckdb::ParsedExpressionIterator::EnumerateChildren(
            *two, [&rights](const duckdb::ParsedExpression &child) { rights.push_back(&child); });
        if (lefts.size() != rights.size()) {
            return false;
        }
        for (std::size_t at = 0; at < lefts.size(); ++at) {
            stack.emplace_back(lefts.at(at), rights.at(at));
        }
    }
    // The nodes' own parts (a function's name, a cast's type, a literal):
    // the shapes match, so DuckDB's equality walks no deeper than the walk
    // above did.
    try {
        return left.Equals(right);
    } catch (const std::bad_alloc &) {
        throw;
    } catch (const std::exception &) {
        return false;
    }
}

/// Return a stand-in of one type: a small integer cast to it, else a text
/// cast to it, an empty list for a LIST, else its NULL.
/// @param type The type.
/// @param k The slot, so slots of one type differ.
/// @return The constant.
duckdb::Value stand_in(const duckdb::LogicalType &type, std::size_t k) {
    if (type.id() == duckdb::LogicalTypeId::LIST) {
        return duckdb::Value::LIST(duckdb::ListType::GetChildType(type), {});
    }
    const auto day = static_cast<int>(k % 28) + 1;
    const std::array<duckdb::Value, 6> tries{
        duckdb::Value::BIGINT(static_cast<std::int64_t>(k) + 1),
        duckdb::Value(std::format("2001-02-{:02d}", day)),
        duckdb::Value(std::format("2001-02-{:02d} 03:04:05", day)),
        duckdb::Value(std::format("03:04:{:02d}", day)),
        duckdb::Value(std::format("{} days", day)),
        duckdb::Value(std::format("00000000-0000-4000-8000-{:012d}", k + 1)),
    };
    for (const duckdb::Value &from : tries) {
        try {
            if (auto cast = from.DefaultTryCastAs(type, nullptr, true)) {
                return std::move(*cast);
            }
        } catch (const std::bad_alloc &) {
            throw;
        } catch (const std::exception &) {
            continue; // no cast of this text to the type: the next is tried
        }
    }
    return duckdb::Value(type);
}

/// Return every column reaching a step, `x` among them, so an aggregate over
/// another column binds as it does when the chain learns.
/// @param x The column inspected.
/// @param reaching The columns reaching the step.
/// @return The columns.
step::Schema stand_in_schema(const step::Field &x, const step::Schema &reaching) {
    step::Schema schema = reaching;
    if (std::ranges::find(schema, x.name, &step::Field::name) == schema.end()) {
        schema.push_back(x);
    }
    return schema;
}

/// Return an input of no data: each column a typed NULL.
/// @param schema The columns.
/// @return The input.
Input stand_in_input(const step::Schema &schema) {
    std::vector<expr::Tree> columns;
    columns.reserve(schema.size());
    for (const step::Field &field : schema) {
        columns.push_back(named(
            duckdb::make_uniq<duckdb::CastExpression>(field.type, expr::constant(duckdb::Value())),
            field.name));
    }
    return {.query = select(std::move(columns), duckdb::make_uniq<duckdb::EmptyTableRef>()),
            .schema = schema};
}

/// Run a step's method whose failure is the step's answer, never shown,
/// letting through what stops the work and sqlearn's own bugs.
/// @param call The call.
/// @return What it returns, or nothing when it threw anything else.
template <class Call> auto unless_failed(const Call &call) -> std::optional<decltype(call())> {
    try {
        return call();
    } catch (const duckdb::InterruptException &) {
        throw; // an interrupt stops the inspection; it says nothing of the step
    } catch (const core::Stop &) {
        throw; // the user's interrupt, raised inside a Python step
    } catch (const std::bad_alloc &) {
        throw; // memory ran out: nothing to learn of the step
    } catch (const core::Error &) {
        throw; // sqlearn's own bug, never read as the step's answer
    } catch (...) {
        return std::nullopt;
    }
}

} // namespace

std::optional<std::vector<duckdb::LogicalType>>
learned_types(const step::Step &step, const step::Field &x, const step::Schema &reaching,
              const step::Learns &learns, duckdb::ClientContext &context) {
    try {
        step::Schema schema = stand_in_schema(x, reaching);
        const Input in = stand_in_input(schema);
        const Placed placed{.step = &step,
                            .position = 1,
                            .name = step.name(),
                            .columns = {x.name},
                            .schema = std::move(schema)};
        ToLearn learning(1);
        for (const step::Learn &learn : learns) {
            learning.front().push_back(
                {.name = learn.name, .aggregate = learn.aggregate->Copy(), .hidden = learn.hidden});
        }
        Stages stages(in, &context);
        if (!stages.learn(placed, learning)) {
            return std::vector<duckdb::LogicalType>{};
        }
        std::vector<expr::Tree> star;
        star.push_back(duckdb::make_uniq<duckdb::StarExpression>());
        auto statement = stages.statement(
            select(std::move(star), stage_ref(stage_name(placed.position, placed.name, true))));
        const auto bound = context.BindStatement(std::move(statement));
        std::vector<duckdb::LogicalType> types;
        types.reserve(learns.size());
        for (std::size_t k = 0; k < learns.size(); ++k) {
            const auto name = value_slot(k);
            std::size_t at = 0;
            while (at < bound.names.size() && bound.names.at(at).GetIdentifierName() != name) {
                ++at;
            }
            if (at == bound.names.size()) {
                return std::nullopt;
            }
            types.push_back(bound.types.at(at));
        }
        return types;
    } catch (const duckdb::InterruptException &) {
        throw;
    } catch (const std::bad_alloc &) {
        throw;
    } catch (const core::Stop &) {
        throw;
    } catch (const core::Error &) {
        throw; // sqlearn's own bug, never read as the step's answer
    } catch (const std::exception &refused) {
        if (duckdb::ErrorData(refused).Type() == duckdb::ExceptionType::INTERRUPT) {
            throw duckdb::InterruptException();
        }
        return std::nullopt; // DuckDB does not bind them, or the step refused
    }
}

StandIns typed_stand_ins(std::span<const duckdb::LogicalType> types) {
    StandIns set;
    set.reserve(types.size());
    for (const duckdb::LogicalType &type : types) {
        set.emplace_back(stand_in(type, set.size()));
    }
    return set;
}

step::Applied asked(const step::Step &step, const step::Field &x,
                    std::span<const std::pair<std::string, std::string>> slots,
                    const StandIns &set) {
    return step.to_apply(x, step::Learned::stand_ins(inspection_stage, slots, set));
}

bool same_output(const step::Applied &first, const StandIns &first_set, const step::Applied &second,
                 const StandIns &second_set) {
    const auto same = [&](const duckdb::ParsedExpression &one,
                          const duckdb::ParsedExpression &two) {
        const auto left = read_as(one, first_set, second_set);
        const auto right = read_as(two, second_set, first_set);
        return same_tree(*left, *right);
    };
    if (first.index() != second.index()) {
        return false;
    }
    if (const auto *one = std::get_if<expr::Tree>(&first)) {
        return same(**one, *std::get<expr::Tree>(second));
    }
    const auto &ones = std::get<std::vector<step::Output>>(first);
    const auto &twos = std::get<std::vector<step::Output>>(second);
    if (ones.size() != twos.size()) {
        return false;
    }
    for (std::size_t at = 0; at < ones.size(); ++at) {
        const step::Output &one = ones.at(at);
        const step::Output &two = twos.at(at);
        if (one.label != two.label || one.category != two.category ||
            !same(*one.expression, *two.expression)) {
            return false;
        }
    }
    return true;
}

Comparison compare_sets(const step::Step &step, const step::Field &x,
                        std::span<const std::pair<std::string, std::string>> slots,
                        const StandIns &constants, bool one_expression, bool name) {
    const StandIns references(slots.size());
    auto first = unless_failed([&] { return asked(step, x, slots, references); });
    if (!first) {
        return {.is = Compared::failed, .changed = {}};
    }
    if (one_expression && !std::holds_alternative<expr::Tree>(*first)) {
        return {.is = Compared::different, .changed = {}};
    }
    if (slots.empty()) {
        // Nothing learned: no value can change its answer.
        return {.is = Compared::same, .changed = {}};
    }
    const auto second = unless_failed([&] { return asked(step, x, slots, constants); });
    if (!second) {
        return {.is = Compared::failed, .changed = {}};
    }
    if (same_output(*first, references, *second, constants)) {
        return {.is = Compared::same, .changed = {}};
    }
    Comparison out{.is = Compared::different, .changed = {}};
    if (!name) {
        return out;
    }
    // Only after a difference: the first value whose constant alone changes
    // the answer, else the first value.
    out.changed = slots.front().first;
    for (std::size_t k = 0; const auto &[learned, slot] : slots) {
        StandIns mixed(slots.size());
        mixed.at(k) = constants.at(k);
        ++k;
        const auto answer = unless_failed([&] { return asked(step, x, slots, mixed); });
        if (!answer || !same_output(*first, references, *answer, mixed)) {
            out.changed = learned;
            break;
        }
    }
    return out;
}

} // namespace detail

namespace {

/// The column a step is inspected on, and what it learns there.
struct Asking {
    step::Field x;
    step::Learns learns;
    std::vector<std::pair<std::string, std::string>> slots;
};

/// Return the column a step is inspected on, the first it reads (a column
/// `x` of no type when it reads none), and what `to_learn` gives for it.
/// @param step The step.
/// @param reaching The columns reaching it.
/// @return It.
/// @throws core::StepError From the step's `inputs`.
Asking asking(const step::Step &step, const step::Schema &reaching) {
    const auto columns = detail::inputs_in(step, reaching);
    Asking out{.x = {.name = "x", .type = duckdb::LogicalType::SQLNULL}, .learns = {}, .slots = {}};
    if (!columns.empty()) {
        for (const step::Field &field : reaching) {
            if (field.name == columns.front()) {
                out.x = field;
                break;
            }
        }
        out.x.name = columns.front();
    }
    return out;
}

/// Fill in what a step learns on its column, and the slots of its values.
/// @param step The step.
/// @param asking The column.
void learn_on(const step::Step &step, Asking &asking) {
    if (step.learns()) {
        asking.learns = step.to_learn(asking.x);
    }
    for (std::size_t k = 0; k < asking.learns.size(); ++k) {
        asking.slots.emplace_back(asking.learns.at(k).name, detail::value_slot(k));
    }
}

/// Return a step's typed constants on its column: nothing when DuckDB does
/// not bind what it learns.
/// @param step The step.
/// @param asking Its column and what it learns there.
/// @param reaching The columns reaching it.
/// @param context The connection's context.
/// @return The constants.
std::optional<detail::StandIns> constants_on(const step::Step &step, const Asking &asking,
                                             const step::Schema &reaching,
                                             duckdb::ClientContext &context) {
    if (asking.slots.empty()) {
        return detail::StandIns{};
    }
    const auto types = detail::learned_types(step, asking.x, reaching, asking.learns, context);
    if (!types) {
        return std::nullopt;
    }
    return detail::typed_stand_ins(*types);
}

/// Inspect an undeclared step.
/// @return Stable for one expression back, the same under both sets;
///     dynamic otherwise, or for anything thrown.
step::Kind inspect(const step::Step &step, const step::Schema &reaching,
                   duckdb::ClientContext &context) {
    Asking asking_ = asking(step, reaching);
    if (!detail::unless_failed([&] {
            learn_on(step, asking_);
            return true;
        })) {
        // A failure on a reference means the step needs a value only
        // learning knows (ADR 0075): never shown, it makes the step dynamic.
        return step::Kind::dynamic;
    }
    const auto constants = constants_on(step, asking_, reaching, context);
    if (!constants) {
        return step::Kind::dynamic;
    }
    const auto compared =
        detail::compare_sets(step, asking_.x, asking_.slots, *constants, true, false);
    return compared.is == detail::Compared::same ? step::Kind::stable : step::Kind::dynamic;
}

/// Check a user's step declared static (#126 G5): the same two sets.
/// @return Whether the declaration held, or there was nothing to check (it
///     learns nothing); false when it could not be checked (a failure, which
///     learning raises).
/// @throws step::NeedsLearned When the two answers differ.
bool check_declared(const step::Step &step, const step::Schema &reaching,
                    duckdb::ClientContext &context) {
    Asking asking_ = asking(step, reaching);
    if (!detail::unless_failed([&] {
            learn_on(step, asking_);
            return true;
        })) {
        return false;
    }
    if (asking_.slots.empty()) {
        return true;
    }
    const auto constants = constants_on(step, asking_, reaching, context);
    if (!constants) {
        return false;
    }
    const auto compared =
        detail::compare_sets(step, asking_.x, asking_.slots, *constants, false, true);
    if (compared.is == detail::Compared::different) {
        throw step::NeedsLearned(compared.changed, false);
    }
    return compared.is == detail::Compared::same;
}

/// The key a declared static step's check is remembered under, apart from
/// an inspection's answer for the same identity.
/// @param identity The step's identity.
/// @return The key.
std::string declared_key(const std::string &identity) {
    return "declared static\n" + identity;
}

} // namespace

std::optional<step::Kind> Inspections::recall(const std::string &identity) const {
    const std::lock_guard lock(mutex_);
    if (const auto found = kinds_.find(identity); found != kinds_.end()) {
        return found->second;
    }
    return std::nullopt;
}

std::size_t Inspections::generation() const {
    const std::lock_guard lock(mutex_);
    return generation_;
}

void Inspections::remember(const std::string &identity, step::Kind kind, std::size_t generation) {
    const std::lock_guard lock(mutex_);
    if (generation == generation_) {
        kinds_.insert_or_assign(identity, kind);
    }
}

void Inspections::clear() {
    const std::lock_guard lock(mutex_);
    kinds_.clear();
    ++generation_;
}

std::size_t Inspections::size() const {
    const std::lock_guard lock(mutex_);
    return kinds_.size();
}

step::Kind kind_of(const step::Step &step, const step::Schema &reaching, Inspections &memory,
                   duckdb::ClientContext &context) {
    const auto declared = step.declared();
    if (declared && (*declared == step::Kind::dynamic || step.built_in())) {
        return *declared;
    }
    const auto identity = step.identity();
    const auto key = identity && declared ? std::optional(declared_key(*identity)) : identity;
    if (key) {
        if (const auto known = memory.recall(*key)) {
            return *known;
        }
    }
    // Taken before the inspection: a session reset while a step's own code
    // runs makes its answer one of a session that has ended.
    const std::size_t generation = memory.generation();
    if (declared) {
        if (check_declared(step, reaching, context) && key) {
            memory.remember(*key, step::Kind::stable, generation);
        }
        return step::Kind::stable;
    }
    const step::Kind kind = inspect(step, reaching, context);
    if (key) {
        memory.remember(*key, kind, generation);
    }
    return kind;
}

} // namespace sq::compose
