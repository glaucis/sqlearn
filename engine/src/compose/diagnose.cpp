/// @file
/// The diagnosis after a failure (diagnose.hpp): the chain cut short and run
/// again, one step longer at a time, and the step found blamed; and the
/// apply's own diagnosis, for a file written or a frame handed over.
#include "compose/diagnose.hpp"

#include "compose/compose.hpp"
#include "compose/stages.hpp"

#include "core/error.hpp"
#include "expr/tree.hpp"
#include "step/step.hpp"

#include "duckdb/common/enum_util.hpp" // IWYU pragma: keep
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/parsed_expression.hpp" // IWYU pragma: keep
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <exception>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <new>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

namespace sq::compose {

namespace {

/// Return the first line of DuckDB's message.
/// @param error DuckDB's error.
/// @return Its first line.
std::string first_line(const duckdb::ErrorData &error) {
    const std::string &message = error.Message();
    return message.substr(0, message.find('\n'));
}

/// Bind a statement, then run it: the error of the first that fails, and
/// whether it failed while running.
/// @param con The connection.
/// @param statement The statement.
/// @return The failure, index 0; none when it runs.
/// @throws duckdb::InterruptException When the connection is interrupted.
std::optional<Failure> attempt(duckdb::Connection &con,
                               duckdb::unique_ptr<duckdb::SelectStatement> statement) {
    // Bound, never prepared, as `Stages::bind` binds a step's stages.
    try {
        (void)con.context->BindStatement(statement->Copy());
    } catch (const duckdb::InterruptException &) {
        throw;
    } catch (const std::bad_alloc &) {
        throw;
    } catch (const std::exception &refused) {
        return Failure{.index = 0, .error = duckdb::ErrorData(refused), .running = false};
    }
    const auto result = con.Query(std::move(statement));
    if (result->HasError()) {
        if (result->GetErrorObject().Type() != duckdb::ExceptionType::INTERRUPT) {
            // The flag the failing task left, cleared as `run_statement` does.
            con.context->ClearInterrupt();
        }
        return Failure{.index = 0, .error = result->GetErrorObject(), .running = true};
    }
    return std::nullopt;
}

} // namespace

bool diagnosable(const duckdb::ErrorData &error) {
    using duckdb::ExceptionType;
    static constexpr std::array no_step{
        // The user's interrupt, never a step's.
        ExceptionType::INTERRUPT,
        // Left to its own diagnosis, which names the steps learning and the
        // memory's fixes (Part 4's Task 3), never a step's code.
        ExceptionType::OUT_OF_MEMORY,
        // The file or the place it is written to (a missing folder, a write
        // denied, a remote store), the connection, the database's own state:
        // nothing a step's SQL causes, and a rerun would read the data once
        // a step for nothing.
        ExceptionType::IO,
        ExceptionType::PERMISSION,
        ExceptionType::NETWORK,
        ExceptionType::HTTP,
        ExceptionType::CONNECTION,
        ExceptionType::TRANSACTION,
        ExceptionType::RESOURCE_IN_USE,
        ExceptionType::DATA_CORRUPTION,
        // The database is no longer usable: nothing more is run on it.
        ExceptionType::FATAL,
    };
    return std::ranges::find(no_step, error.Type()) == no_step.end();
}

std::optional<Failure> first_failing(duckdb::Connection &con, std::size_t count,
                                     const Probes &probes) {
    for (std::size_t index = 0; index < count; ++index) {
        for (auto &statement : probes(index)) {
            auto failed = attempt(con, std::move(statement));
            if (!failed) {
                continue;
            }
            if (failed->error.Type() == duckdb::ExceptionType::INTERRUPT) {
                throw duckdb::InterruptException();
            }
            if (!diagnosable(failed->error)) {
                return std::nullopt;
            }
            failed->index = index;
            return failed;
        }
    }
    return std::nullopt;
}

duckdb::unique_ptr<duckdb::SelectStatement>
every_value(duckdb::unique_ptr<duckdb::SelectStatement> statement) {
    auto &node = statement->node->Cast<duckdb::SelectNode>();
    std::vector<expr::Tree> items;
    items.reserve(node.select_list.size());
    for (auto &item : node.select_list) {
        item->ClearAlias();
        items.push_back(std::move(item));
    }
    node.select_list.clear();
    if (items.empty()) {
        node.select_list.push_back(expr::call("count_star", {}));
    } else {
        std::vector<expr::Tree> hashed;
        hashed.push_back(expr::call("hash", std::move(items)));
        node.select_list.push_back(expr::call("max", std::move(hashed)));
    }
    return statement;
}

void refuse_failed(const Placed &placed, const duckdb::ErrorData &error, bool running) {
    const std::string says = std::format("DuckDB says: {}", first_line(error));
    if (running) {
        throw core::StepError(
            std::format("{} (step {}) fails while running.", placed.name, placed.position), says,
            "check that the step's to_learn and to_apply suit the values in the data.", placed.name,
            placed.position);
    }
    // DuckDB names a column it cannot find in the error's own facts, not
    // only in its text (BinderException::ColumnNotFound).
    const auto &facts = error.ExtraInfo();
    const auto subtype = facts.find("error_subtype");
    const auto column = facts.find("name");
    if (subtype != facts.end() && subtype->second == "COLUMN_NOT_FOUND" && column != facts.end()) {
        throw core::StepError(
            std::format("{} (step {}) reads column '{}', which is not in the data reaching it.",
                        placed.name, placed.position, column->second),
            says,
            "read only columns that reach the step, or add an earlier step that makes the column.",
            placed.name, placed.position);
    }
    throw core::StepError(
        std::format("{} (step {}) builds SQL that DuckDB refuses.", placed.name, placed.position),
        says, "check that the step's to_learn and to_apply suit the columns it is given.",
        placed.name, placed.position);
}

void diagnose_apply(duckdb::Connection &con, const Input &input,
                    std::span<const step::Step *const> steps, std::span<const step::Values> values,
                    Inspections *memory, std::span<const std::optional<step::Kind>> kinds,
                    bool run) {
    // Each step's stage bound alone, the last's too: a step DuckDB refuses
    // is named, a column it lacks among them.
    (void)apply_chain(con, input, steps, values, true, memory, kinds);
    if (!run) {
        return;
    }
    const auto failure = first_failing(con, steps.size(), [&](std::size_t index) {
        const std::size_t length = index + 1;
        std::vector<duckdb::unique_ptr<duckdb::SelectStatement>> out;
        out.push_back(
            every_value(apply_chain(con, input, steps.first(length), values.first(length), false,
                                    memory, kinds.size() > index ? kinds.first(length) : kinds)));
        return out;
    });
    if (failure) {
        const step::Step &step = *steps.subspan(failure->index, 1).front();
        refuse_failed({.step = &step,
                       .position = static_cast<int>(failure->index + 1),
                       .name = step.name(),
                       .columns = {},
                       .schema = {}},
                      failure->error, failure->running);
    }
}

namespace detail {

void replace_step(const core::StepError &error, const Placed &placed) {
    core::StepError again(error.what(), error.why(), error.fix(), placed.name, placed.position);
    const auto *nested = dynamic_cast<const std::nested_exception *>(&error);
    if (nested == nullptr || nested->nested_ptr() == nullptr) {
        throw again;
    }
    try {
        std::rethrow_exception(nested->nested_ptr());
    } catch (...) {
        std::throw_with_nested(std::move(again));
    }
}

} // namespace detail

} // namespace sq::compose
