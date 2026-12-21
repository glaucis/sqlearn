/// @file
/// Static or dynamic (spec §4.2 of docs/specs/archived/native-engine-g3-steps.md, ADR
/// 0075, ADR 0028, #126 G5 and G7): a declared dynamic step and a built-in
/// step's declaration are trusted; an undeclared step is inspected, its
/// `to_apply` asked with two sets of stand-ins for its learned values
/// (references to learn-stage slots, then typed constants), static only when
/// both give one output, and on doubt by the stronger test (the references
/// again, then extreme constants; #126); a user's declared static step is
/// checked the same way. Each answer is remembered by the step's identity
/// until the session forgets it.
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
#include <limits>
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
/// @param failure Where to keep what it threw, when given.
template <class Call>
auto unless_failed(const Call &call, std::exception_ptr *failure = nullptr)
    -> std::optional<decltype(call())> {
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
        if (failure != nullptr) {
            *failure = std::current_exception();
        }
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
                    std::span<const std::pair<std::string, std::string>> slots, const StandIns &set,
                    bool *read) {
    const auto learned = step::Learned::stand_ins(inspection_stage, slots, set);
    auto applied = step.to_apply(x, learned);
    if (read != nullptr) {
        *read = learned.was_read();
    }
    return applied;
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
                        const StandIns &constants, bool one_expression, bool name,
                        const step::Applied *given) {
    const StandIns references(slots.size());
    std::exception_ptr failure;
    auto first = given != nullptr
                     ? std::optional<step::Applied>(step::copied(*given))
                     : unless_failed([&] { return asked(step, x, slots, references); }, &failure);
    if (!first) {
        return {.is = Compared::failed, .changed = {}, .answer = std::nullopt, .failure = failure};
    }
    if (one_expression && !std::holds_alternative<expr::Tree>(*first)) {
        return {.is = Compared::different, .changed = {}, .answer = std::nullopt, .failure = {}};
    }
    if (slots.empty()) {
        // Nothing learned: no value can change its answer.
        return {.is = Compared::same, .changed = {}, .answer = std::move(first), .failure = {}};
    }
    auto second = unless_failed([&] { return asked(step, x, slots, constants); }, &failure);
    if (!second) {
        return {.is = Compared::failed, .changed = {}, .answer = std::nullopt, .failure = failure};
    }
    if (same_output(*first, references, *second, constants)) {
        return {.is = Compared::same, .changed = {}, .answer = std::move(second), .failure = {}};
    }
    Comparison out{
        .is = Compared::different, .changed = {}, .answer = std::move(second), .failure = {}};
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

namespace {

/// Return a copy of a tree, each reference to one of a learn stage's slots
/// read as the inspection's (`"learn"."v<k>"`, k its place among the slots),
/// its alias kept; walked with an explicit stack (ADR 0098).
/// @param tree The tree.
/// @param stage The learn stage.
/// @param slots The slots, in order.
/// @return The copy.
expr::Tree rebased(const duckdb::ParsedExpression &tree, std::string_view stage,
                   std::span<const std::string> slots) {
    expr::Tree root = tree.Copy();
    std::vector<expr::Tree *> stack{&root};
    while (!stack.empty()) {
        expr::Tree *node = stack.back();
        stack.pop_back();
        if ((*node)->GetExpressionClass() != duckdb::ExpressionClass::COLUMN_REF) {
            duckdb::ParsedExpressionIterator::EnumerateChildren(
                **node, [&stack](duckdb::unique_ptr<duckdb::ParsedExpression> &child) {
                    stack.push_back(&child);
                });
            continue;
        }
        const auto &names = (*node)->Cast<duckdb::ColumnRefExpression>().ColumnNames();
        if (names.size() != 2 || names.front().GetIdentifierName() != stage) {
            continue;
        }
        const auto found = std::ranges::find(slots, names.back().GetIdentifierName());
        if (found == slots.end()) {
            continue;
        }
        auto reference = duckdb::make_uniq<duckdb::ColumnRefExpression>(
            duckdb::Identifier(value_slot(static_cast<std::size_t>(found - slots.begin()))),
            duckdb::Identifier(inspection_stage));
        reference->SetAlias((*node)->GetAlias());
        *node = std::move(reference);
    }
    return root;
}

} // namespace

step::Applied as_inspected(const step::Applied &applied, std::string_view stage,
                           std::span<const std::string> slots) {
    if (const auto *one = std::get_if<expr::Tree>(&applied)) {
        return rebased(**one, stage, slots);
    }
    std::vector<step::Output> out;
    for (const step::Output &output : std::get<std::vector<step::Output>>(applied)) {
        out.push_back({.label = output.label,
                       .expression = rebased(*output.expression, stage, slots),
                       .category = output.category});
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

/// Return whether two answers to one set of values are the same: the same
/// outputs, each the same tree, constants compared as they are (no
/// stand-in read as a reference, so a constant of the step's own equal to a
/// stand-in is never taken for it).
/// @param one One answer.
/// @param two The other.
/// @return Whether they are the same.
bool same_answer(const step::Applied &one, const step::Applied &two) {
    if (one.index() != two.index()) {
        return false;
    }
    if (const auto *tree = std::get_if<expr::Tree>(&one)) {
        return detail::same_tree(**tree, *std::get<expr::Tree>(two));
    }
    const auto &ones = std::get<std::vector<step::Output>>(one);
    const auto &twos = std::get<std::vector<step::Output>>(two);
    if (ones.size() != twos.size()) {
        return false;
    }
    for (std::size_t at = 0; at < ones.size(); ++at) {
        const step::Output &left = ones.at(at);
        const step::Output &right = twos.at(at);
        if (left.label != right.label || left.category != right.category ||
            !detail::same_tree(*left.expression, *right.expression)) {
            return false;
        }
    }
    return true;
}

/// A step's learned types on its column and its typed constants of them.
struct Typed {
    std::vector<duckdb::LogicalType> types;
    detail::StandIns constants;
};

/// Return a step's typed constants on its column: nothing when DuckDB does
/// not bind what it learns.
/// @param step The step.
/// @param asking Its column and what it learns there.
/// @param reaching The columns reaching it.
/// @param context The connection's context.
/// @return The types and the constants.
std::optional<Typed> constants_on(const step::Step &step, const Asking &asking,
                                  const step::Schema &reaching, duckdb::ClientContext &context) {
    if (asking.slots.empty()) {
        return Typed{};
    }
    auto types = detail::learned_types(step, asking.x, reaching, asking.learns, context);
    if (!types) {
        return std::nullopt;
    }
    auto constants = detail::typed_stand_ins(*types);
    return Typed{.types = std::move(*types), .constants = std::move(constants)};
}

/// One answer of `to_apply` to a set of stand-ins.
struct Answer {
    /// What it gave; nothing when it threw (never shown).
    std::optional<step::Applied> applied;
    /// Whether it read a learned value; true when it threw, so a failure is
    /// a doubt whatever it read.
    bool read = true;
};

/// Ask a step's `to_apply` with a set, its failure the answer.
/// @param step The step.
/// @param asking Its column and slots.
/// @param set The stand-ins.
/// @return The answer.
/// @throws duckdb::InterruptException, core::Stop, std::bad_alloc,
///     core::Error As `unless_failed` lets them through.
Answer answer(const step::Step &step, const Asking &asking, const detail::StandIns &set) {
    bool read = true;
    auto applied = detail::unless_failed(
        [&] { return detail::asked(step, asking.x, asking.slots, set, &read); });
    const bool failed = !applied.has_value();
    return {.applied = std::move(applied), .read = read || failed};
}

/// Return whether two answers to the same set agree: both failed, or both
/// the same output.
/// @param one One answer.
/// @param two The other.
/// @param set The set both were given.
/// @return Whether they agree.
bool agree(const Answer &one, const Answer &two, const detail::StandIns &set) {
    if (!one.applied || !two.applied) {
        return !one.applied && !two.applied;
    }
    return detail::same_output(*one.applied, set, *two.applied, set);
}

/// The extreme constants of the stronger test (#126), in the order asked.
enum class Extreme : std::uint8_t { null, zero, nan, infinity, minus_infinity, largest, empty };

/// Every extreme, in order.
constexpr std::array<Extreme, 7> extremes{
    Extreme::null,           Extreme::zero,    Extreme::nan,  Extreme::infinity,
    Extreme::minus_infinity, Extreme::largest, Extreme::empty};

/// Return a number's extreme of a FLOAT or DOUBLE type: NaN or an infinity.
/// @param extreme The extreme.
/// @param type The type.
/// @return The constant, or nothing for another extreme or type.
std::optional<duckdb::Value> floating_extreme(Extreme extreme, const duckdb::LogicalType &type) {
    const auto id = type.id();
    if (id != duckdb::LogicalTypeId::FLOAT && id != duckdb::LogicalTypeId::DOUBLE) {
        return std::nullopt;
    }
    double value = 0.0;
    switch (extreme) {
    case Extreme::nan:
        value = std::numeric_limits<double>::quiet_NaN();
        break;
    case Extreme::infinity:
        value = std::numeric_limits<double>::infinity();
        break;
    case Extreme::minus_infinity:
        value = -std::numeric_limits<double>::infinity();
        break;
    case Extreme::null:
    case Extreme::zero:
    case Extreme::largest:
    case Extreme::empty:
        return std::nullopt;
    }
    return id == duckdb::LogicalTypeId::FLOAT ? duckdb::Value::FLOAT(static_cast<float>(value))
                                              : duckdb::Value::DOUBLE(value);
}

/// Return the empty text of a VARCHAR or a BLOB.
/// @param type The type.
/// @return It, or nothing for another type.
std::optional<duckdb::Value> empty_text(const duckdb::LogicalType &type) {
    if (type.id() == duckdb::LogicalTypeId::VARCHAR) {
        return duckdb::Value("");
    }
    if (type.id() == duckdb::LogicalTypeId::BLOB) {
        return duckdb::Value::BLOB(std::string());
    }
    return std::nullopt;
}

/// Return a number's largest finite value: DuckDB's maximum of an integer
/// or a DECIMAL, `std::numeric_limits`' of a FLOAT or a DOUBLE (DuckDB's is
/// infinity there, which has a set of its own).
/// @param type The type.
/// @return It, or nothing for a type that is no number.
std::optional<duckdb::Value> largest(const duckdb::LogicalType &type) {
    if (type.id() == duckdb::LogicalTypeId::FLOAT) {
        return duckdb::Value::FLOAT(std::numeric_limits<float>::max());
    }
    if (type.id() == duckdb::LogicalTypeId::DOUBLE) {
        return duckdb::Value::DOUBLE(std::numeric_limits<double>::max());
    }
    return type.IsNumeric() ? std::optional(duckdb::Value::MaximumValue(type)) : std::nullopt;
}

/// Return an extreme constant of a type, where the type allows it: NULL for
/// every type; 0 and the largest finite value for a number (an integer, a
/// DECIMAL, a FLOAT or a DOUBLE); NaN and both infinities for a FLOAT or a
/// DOUBLE;
/// the empty text for a VARCHAR or a BLOB.
/// @param extreme The extreme.
/// @param type The type.
/// @return The constant, or nothing where the type does not allow it.
std::optional<duckdb::Value> extreme_of(Extreme extreme, const duckdb::LogicalType &type) {
    try {
        switch (extreme) {
        case Extreme::null:
            return duckdb::Value(type);
        case Extreme::zero:
            return type.IsNumeric() ? std::optional(duckdb::Value::BIGINT(0).DefaultCastAs(type))
                                    : std::nullopt;
        case Extreme::largest:
            return largest(type);
        case Extreme::empty:
            return empty_text(type);
        case Extreme::nan:
        case Extreme::infinity:
        case Extreme::minus_infinity:
            return floating_extreme(extreme, type);
        }
    } catch (const std::bad_alloc &) {
        throw;
    } catch (const std::exception &) {
        return std::nullopt; // DuckDB has no such value of the type
    }
    return std::nullopt;
}

/// Return the set of one extreme: each slot's extreme where its type allows
/// it, else its typed constant.
/// @param extreme The extreme.
/// @param typed The types and their constants.
/// @return The set, or nothing when no slot's type allows the extreme.
std::optional<detail::StandIns> extreme_set(Extreme extreme, const Typed &typed) {
    detail::StandIns set = typed.constants;
    bool any = false;
    for (std::size_t k = 0; k < typed.types.size(); ++k) {
        if (auto value = extreme_of(extreme, typed.types.at(k))) {
            set.at(k) = std::move(*value);
            any = true;
        }
    }
    return any ? std::optional(std::move(set)) : std::nullopt;
}

/// Return the first learned value whose stand-in alone, from a set, changes
/// a step's answer to references, else the first value: the name a refusal
/// gives. Asked only after a difference, one call a value.
/// @param step The step.
/// @param asking Its column and slots.
/// @param first Its answer to references.
/// @param set The set that changed it.
/// @return The name.
std::string changed_by(const step::Step &step, const Asking &asking, const step::Applied &first,
                       const detail::StandIns &set) {
    const detail::StandIns references(asking.slots.size());
    for (std::size_t k = 0; k < asking.slots.size(); ++k) {
        detail::StandIns mixed(asking.slots.size());
        mixed.at(k) = set.at(k);
        const Answer one = answer(step, asking, mixed);
        if (!one.applied || !detail::same_output(first, references, *one.applied, mixed)) {
            return asking.slots.at(k).first;
        }
    }
    return asking.slots.front().first;
}

/// What the levels found of a step.
enum class Found : std::uint8_t {
    stable,    ///< One output under every set asked.
    dynamic,   ///< Not one output, or a failure under a set.
    unchecked, ///< Nothing could be asked (it learns nothing it can bind).
};

/// A step's levels after its declaration and the memory: the two sets of
/// stand-ins (references, then typed constants), then, on doubt, the
/// stronger test (#126). Doubt: `to_apply` failed, read a learned value, or
/// answered the two sets otherwise. The stronger test asks the references
/// again, a different answer (or a failure once only) being no
/// deterministic code; then, when the two sets agreed, each extreme
/// constant the learned types take (`extreme_of`), a different answer or a
/// failure making the step dynamic.
class Levels {
public:
    /// Begin a step's levels.
    /// @param step The step.
    /// @param reaching The columns reaching it.
    /// @param context The connection's context.
    Levels(const step::Step &step, const step::Schema &reaching, duckdb::ClientContext &context)
        : step_(&step), reaching_(&reaching), context_(&context), asking_(asking(step, reaching)) {}

    /// Run them.
    /// @param declared Whether the step declares itself static: outputs
    ///     back (a mapping, pairs) are then compared, not dynamic at once;
    ///     a step learning nothing has nothing to check; and the value that
    ///     changed the answer is named (`changed`).
    /// @return What they found.
    /// @throws step::Nondeterministic When the same references gave two
    ///     answers.
    Found run(bool declared) {
        if (!detail::unless_failed([&] {
                learn_on(*step_, asking_);
                return true;
            })) {
            // A failure on a reference means the step needs a value only
            // learning knows (ADR 0075): never shown, it makes it dynamic.
            return Found::dynamic;
        }
        if (declared && asking_.slots.empty()) {
            return Found::stable; // nothing learned can make it lie
        }
        const auto typed = constants_on(*step_, asking_, *reaching_, *context_);
        if (!typed) {
            return Found::unchecked;
        }
        const detail::StandIns references(asking_.slots.size());
        const Answer first = answer(*step_, asking_, references);
        if (first.read) {
            repeat(first, references);
        }
        if (!first.applied || (!declared && !std::holds_alternative<expr::Tree>(*first.applied))) {
            return Found::dynamic;
        }
        if (asking_.slots.empty()) {
            // Nothing learned: no value can change its answer.
            return Found::stable;
        }
        const Answer second = answer(*step_, asking_, typed->constants);
        if (!holds(*first.applied, second, typed->constants, declared)) {
            repeat(first, references);
            return Found::dynamic;
        }
        if (!first.read && !second.read) {
            return Found::stable; // in no doubt
        }
        return extremes_hold(*first.applied, *typed, declared) ? Found::stable : Found::dynamic;
    }

    /// Ask a step declared dynamic its typed stand-ins twice, as values (a
    /// dynamic step takes Python values, spec §4.2): two answers to one
    /// set are no deterministic code (#126). Nothing else of it is checked:
    /// a dynamic step may answer any values as it likes. Asked only when a
    /// column of the data reaches it (an `x` of no type tells nothing).
    /// @return Whether it asked: false when nothing could be (no column,
    ///     `to_learn` failed, or its aggregates do not bind).
    /// @throws step::Nondeterministic When the same stand-ins gave two
    ///     answers.
    bool repeat_only() {
        if (detail::inputs_in(*step_, *reaching_).empty()) {
            return false;
        }
        if (!detail::unless_failed([&] {
                learn_on(*step_, asking_);
                return true;
            })) {
            return false; // learning raises it
        }
        const auto typed = constants_on(*step_, asking_, *reaching_, *context_);
        if (!typed) {
            return false; // no learned type to ask with: learning raises it
        }
        step::ColumnValues values{.column = asking_.x.name, .values = {}};
        for (std::size_t k = 0; k < asking_.slots.size(); ++k) {
            const auto &constant = typed->constants.at(k);
            values.values.emplace_back(asking_.slots.at(k).first,
                                       constant ? *constant : duckdb::Value());
        }
        const auto ask = [&] {
            return detail::unless_failed(
                [&] { return step_->to_apply(asking_.x, step::Learned::constants(values, true)); });
        };
        const auto first = ask();
        const auto second = ask();
        const bool same = first && second ? same_answer(*first, *second) : !first && !second;
        if (!same) {
            throw step::Nondeterministic();
        }
        return true;
    }

    /// Return the value whose stand-in changed a declared step's answer.
    /// @return Its name; empty when none did (or the step failed).
    [[nodiscard]] const std::string &changed() const { return changed_; }

private:
    /// Return whether an answer to a set is the answer to references, the
    /// references read as the set's constants; for a declared step, name
    /// the value that changed it when it is not (`changed_by`).
    /// @param first The answer to references.
    /// @param at The answer to the set.
    /// @param set The set.
    /// @param declared Whether to name the value.
    /// @return Whether it holds; false for a failure.
    bool holds(const step::Applied &first, const Answer &at, const detail::StandIns &set,
               bool declared) {
        if (!at.applied) {
            return false;
        }
        const detail::StandIns references(asking_.slots.size());
        if (detail::same_output(first, references, *at.applied, set)) {
            return true;
        }
        if (declared) {
            changed_ = changed_by(*step_, asking_, first, set);
        }
        return false;
    }

    /// Return whether the answer to references holds under every extreme
    /// set the learned types allow (`extreme_set`), asked in order until
    /// one does not.
    /// @param first The answer to references.
    /// @param typed The learned types and their constants.
    /// @param declared Whether to name the value that changed it.
    /// @return Whether it holds under every one.
    bool extremes_hold(const step::Applied &first, const Typed &typed, bool declared) {
        for (const Extreme extreme : extremes) {
            const auto set = extreme_set(extreme, typed);
            if (set && !holds(first, answer(*step_, asking_, *set), *set, declared)) {
                return false;
            }
        }
        return true;
    }

    /// Ask the references again, once: a different answer is no
    /// deterministic code.
    /// @param first The answer to them.
    /// @param references Them.
    /// @throws step::Nondeterministic When the answers differ.
    void repeat(const Answer &first, const detail::StandIns &references) {
        if (repeated_) {
            return;
        }
        repeated_ = true;
        if (!agree(first, answer(*step_, asking_, references), references)) {
            throw step::Nondeterministic();
        }
    }

    const step::Step *step_;
    const step::Schema *reaching_;
    duckdb::ClientContext *context_;
    Asking asking_;
    bool repeated_ = false;
    std::string changed_;
};

/// Inspect an undeclared step by its levels.
/// @return Stable for one expression back under every set asked; dynamic
///     otherwise, or for anything thrown.
/// @throws step::Nondeterministic When the same references gave two
///     answers.
step::Kind inspect(const step::Step &step, const step::Schema &reaching,
                   duckdb::ClientContext &context) {
    Levels levels(step, reaching, context);
    return levels.run(false) == Found::stable ? step::Kind::stable : step::Kind::dynamic;
}

/// Check a user's step declared static (#126 G5) by the same levels.
/// @return Whether the declaration held, or there was nothing to check (it
///     learns nothing); false when it could not be checked (a failure, which
///     learning raises).
/// @throws step::NeedsLearned When a set changed the answer.
/// @throws step::Nondeterministic When the same references gave two
///     answers.
bool check_declared(const step::Step &step, const step::Schema &reaching,
                    duckdb::ClientContext &context) {
    Levels levels(step, reaching, context);
    const Found found = levels.run(true);
    if (found == Found::dynamic && !levels.changed().empty()) {
        throw step::NeedsLearned(levels.changed(), false);
    }
    return found == Found::stable;
}

/// The key a declared static step's check is remembered under, apart from
/// an inspection's answer for the same identity.
/// @param identity The step's identity.
/// @return The key.
std::string declared_key(const std::string &identity) {
    return "declared static\n" + identity;
}

/// The key a declared dynamic step's repeat is remembered under.
/// @param identity The step's identity.
/// @return The key.
std::string dynamic_key(const std::string &identity) {
    return "declared dynamic\n" + identity;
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

void check_dynamic(const step::Step &step, const step::Schema &reaching, Inspections &memory,
                   duckdb::ClientContext &context) {
    const auto identity = step.identity();
    const auto key = identity ? std::optional(dynamic_key(*identity)) : std::nullopt;
    if (key && memory.recall(*key)) {
        return;
    }
    const std::size_t generation = memory.generation();
    Levels levels(step, reaching, context);
    // Remembered only when it asked, as a declared static step's check.
    if (levels.repeat_only() && key) {
        memory.remember(*key, step::Kind::dynamic, generation);
    }
}

} // namespace sq::compose
