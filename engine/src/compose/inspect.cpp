/// @file
/// Static or dynamic (spec §4.2 of docs/specs/native-engine-g3-steps.md, ADR
/// 0075, ADR 0028): a step's declaration is trusted; an undeclared step is
/// inspected, its `to_apply` called with references to learn-stage slots in
/// place of its learned values, and the answer remembered by the step's
/// identity until the session forgets it.
#include "compose/compose.hpp"
#include "compose/stages.hpp"

#include "core/error.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/types.hpp"

#include <cstddef>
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

namespace {

/// Inspect a step: `to_learn` on the first column it reads, then `to_apply`
/// with references in place of what it learns.
/// @param step The step.
/// @param reaching The columns reaching it.
/// @return Stable for one expression back; dynamic for outputs back, or for
///     anything thrown.
/// @throws core::StepError From the step's `inputs`.
/// @throws duckdb::InterruptException When the connection is interrupted.
/// @throws core::Stop When the step's method was stopped (the user's
///     interrupt in Python).
/// @throws std::bad_alloc When memory ran out.
step::Kind inspect(const step::Step &step, const step::Schema &reaching) {
    const auto columns = detail::inputs_in(step, reaching);
    step::Field x{.name = "x", .type = duckdb::LogicalType::SQLNULL};
    if (!columns.empty()) {
        for (const step::Field &field : reaching) {
            if (field.name == columns.front()) {
                x = field;
                break;
            }
        }
        x.name = columns.front();
    }
    try {
        std::vector<std::pair<std::string, std::string>> slots;
        if (step.learns()) {
            for (std::size_t index = 0; auto &learn : step.to_learn(x)) {
                slots.emplace_back(std::move(learn.name), detail::value_slot(index));
                ++index;
            }
        }
        const auto applied = step.to_apply(x, step::Learned::references("learn", slots));
        return std::holds_alternative<expr::Tree>(applied) ? step::Kind::stable
                                                           : step::Kind::dynamic;
    } catch (const duckdb::InterruptException &) {
        throw; // an interrupt stops the inspection; it says nothing of the step
    } catch (const core::Stop &) {
        throw; // the user's interrupt, raised inside a Python step
    } catch (const std::bad_alloc &) {
        throw; // memory ran out: nothing to learn of the step
    } catch (const core::Error &) {
        throw; // sqlearn's own bug, never read as the step's answer
    } catch (...) {
        // A failure on a reference means the step needs a value only learning
        // knows (ADR 0075): never shown, it makes the step dynamic.
        return step::Kind::dynamic;
    }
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

step::Kind kind_of(const step::Step &step, const step::Schema &reaching, Inspections &memory) {
    if (const auto declared = step.declared()) {
        return *declared;
    }
    const auto identity = step.identity();
    if (identity) {
        if (const auto known = memory.recall(*identity)) {
            return *known;
        }
    }
    // Taken before the inspection: a session reset while a step's own code
    // runs makes its answer one of a session that has ended.
    const std::size_t generation = memory.generation();
    const step::Kind kind = inspect(step, reaching);
    if (identity) {
        memory.remember(*identity, kind, generation);
    }
    return kind;
}

} // namespace sq::compose
