/// @file
/// The diagnosis after a failure (diagnose.hpp): the chain cut short and run
/// again, one step longer at a time, and the step found blamed; and the
/// apply's own diagnosis, for a file written or a frame handed over.
#include "compose/diagnose.hpp"

#include "compose/compose.hpp"
#include "compose/stages.hpp"

#include "core/error.hpp"
#include "expr/tree.hpp"
#include "memory/memory.hpp"
#include "step/step.hpp"

#include "duckdb/common/enum_util.hpp" // IWYU pragma: keep
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/type_visitor.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_config.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/main/settings.hpp"
#include "duckdb/main/user_settings.hpp"
#include "duckdb/parser/parsed_expression.hpp" // IWYU pragma: keep
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/sql_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <exception>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <mutex>
#include <new>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

namespace sq::compose {

std::string first_line(const duckdb::ErrorData &error) {
    const std::string &message = error.Message();
    return message.substr(0, message.find('\n'));
}

namespace {

/// Bind a statement, then run it: the error of the first that fails, and
/// whether it failed while running.
/// @param con The connection.
/// @param statement The statement.
/// @return The failure, index 0; none when it runs.
/// @throws duckdb::InterruptException When the connection is interrupted.
std::optional<Failure> attempt(duckdb::Connection &con,
                               duckdb::unique_ptr<duckdb::SelectStatement> statement) {
    // A Ctrl-C between two statements: DuckDB forgets an interrupt when a
    // statement begins, so it is asked here, as `run_statement` does.
    if (interrupt_requested()) {
        throw duckdb::InterruptException();
    }
    // Bound, never prepared, as `Stages::bind` binds a step's stages.
    try {
        (void)con.context->BindStatement(statement->Copy());
    } catch (const duckdb::InterruptException &) {
        throw;
    } catch (const std::bad_alloc &) {
        throw;
    } catch (const std::exception &refused) {
        return Failure{.index = 0,
                       .error = duckdb::ErrorData(refused),
                       .running = false,
                       .schema = {},
                       .statement = {}};
    }
    const auto result = con.Query(std::move(statement));
    if (result->HasError()) {
        if (result->GetErrorObject().Type() != duckdb::ExceptionType::INTERRUPT) {
            // The flag the failing task left, cleared as `run_statement` does.
            con.context->ClearInterrupt();
        }
        return Failure{.index = 0,
                       .error = result->GetErrorObject(),
                       .running = true,
                       .schema = {},
                       .statement = {}};
    }
    return std::nullopt;
}

/// Return the columns a statement gives, bound: nothing when DuckDB refuses
/// it, so a report of sqlearn's bug lists the columns by name alone.
/// @param con The connection.
/// @param statement The statement.
/// @return Its columns.
/// @throws duckdb::InterruptException When the connection is interrupted.
step::Schema bound_schema(duckdb::Connection &con,
                          duckdb::unique_ptr<duckdb::SelectStatement> statement) {
    duckdb::StatementSignature bound;
    try {
        bound = con.context->BindStatement(std::move(statement));
    } catch (const duckdb::InterruptException &) {
        throw;
    } catch (const std::bad_alloc &) {
        throw;
    } catch (const std::exception &) {
        return {};
    }
    step::Schema schema;
    schema.reserve(bound.names.size());
    for (std::size_t column = 0; column < bound.names.size(); ++column) {
        schema.push_back(
            {.name = bound.names.at(column).GetIdentifierName(), .type = bound.types.at(column)});
    }
    return schema;
}

/// Return a column's type as a report of sqlearn's bug names it: as DuckDB
/// prints it, but a type holding an ENUM by its kind alone (`ENUM`,
/// `STRUCT`), since an ENUM prints its values, the data's.
/// @param type The type.
/// @return Its text.
std::string type_text(const duckdb::LogicalType &type) {
    if (duckdb::TypeVisitor::Contains(type, duckdb::LogicalTypeId::ENUM)) {
        return duckdb::LogicalTypeIdToString(type.id());
    }
    return type.ToString();
}

/// Return the columns a step reads, each with its type, as a report of
/// sqlearn's bug lists them: `age DOUBLE, city VARCHAR`; a column the
/// columns reaching it lack by its name alone; "none" for none.
/// @param placed The step; the columns it reads are asked of it when none
///     are given.
/// @return The list.
std::string typed_columns(const Placed &placed) {
    std::vector<std::string> names = placed.columns;
    if (names.empty()) {
        try {
            names = detail::inputs_in(*placed.step, placed.schema);
        } catch (const core::UserError &) {
            names.clear(); // its own refusal: the report lists none
        }
    }
    std::string out;
    for (const std::string &name : names) {
        if (!out.empty()) {
            out += ", ";
        }
        out += name;
        const auto field = std::ranges::find(placed.schema, name, &step::Field::name);
        if (field != placed.schema.end()) {
            out += " " + type_text(field->type);
        }
    }
    return out.empty() ? "none" : out;
}

/// Raise a built-in step's failure as sqlearn's bug: the step, its call and
/// DuckDB's first line; the fix a report with the call, the columns it
/// reads and the versions, never the data nor anything learned from it.
/// @param placed The step.
/// @param error DuckDB's error.
/// @throws core::Error Always.
[[noreturn]] void refuse_built_in(const Placed &placed, const duckdb::ErrorData &error) {
    const std::string call = placed.step->call();
    const Versions known = versions();
    throw core::Error(
        std::format("{} (step {}) is a built-in step ({}) and it failed: {}", placed.name,
                    placed.position, call, first_line(error)),
        "this is sqlearn's bug, not a mistake in your pipeline.",
        std::format("{} with the call, the columns and the versions: {}; columns {}; sqlearn {}, "
                    "duckdb {}, Python {}.",
                    core::report_line(), call, typed_columns(placed), known.sqlearn, known.duckdb,
                    known.python));
}

/// The versions `set_versions` keeps, and their lock.
struct Kept {
    std::mutex lock;
    Versions versions{
        .sqlearn = "unknown", .duckdb = duckdb::DuckDB::LibraryVersion(), .python = "unknown"};
};

/// Return the versions kept for the process.
/// @return Them.
Kept &kept() {
    static Kept one;
    return one;
}

} // namespace

void set_versions(Versions versions) {
    Kept &held = kept();
    const std::lock_guard guard(held.lock);
    held.versions = std::move(versions);
}

Versions versions() {
    Kept &held = kept();
    const std::lock_guard guard(held.lock);
    return held.versions;
}

bool of_the_data(const duckdb::ErrorData &error) {
    using duckdb::ExceptionType;
    static constexpr std::array data{
        ExceptionType::CONVERSION,     ExceptionType::INVALID_INPUT, ExceptionType::OUT_OF_RANGE,
        ExceptionType::DIVIDE_BY_ZERO, ExceptionType::DECIMAL,       ExceptionType::OBJECT_SIZE,
    };
    return std::ranges::find(data, error.Type()) != data.end();
}

bool diagnosable(const duckdb::ErrorData &error) {
    using duckdb::ExceptionType;
    static constexpr std::array no_step{
        // The user's interrupt, never a step's.
        ExceptionType::INTERRUPT,
        // Left to its own diagnosis, which names the steps learning and the
        // memory's fixes (`OutOfMemory`), never a step's code.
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
        Probe probe = probes(index);
        for (auto &statement : probe.statements) {
            // Kept for the refusal, which may bind it again (a failure's
            // path alone: the reruns are the diagnosis).
            auto kept = statement->Copy();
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
            failed->schema = std::move(probe.schema);
            failed->statement =
                duckdb::unique_ptr_cast<duckdb::SQLStatement, duckdb::SelectStatement>(
                    std::move(kept));
            return failed;
        }
    }
    return std::nullopt;
}

bool input_reads(duckdb::Connection &con, const Input &input,
                 const std::optional<std::vector<std::string>> &columns) {
    std::vector<expr::Tree> items;
    items.reserve(input.schema.size());
    for (const step::Field &field : input.schema) {
        if (!columns || std::ranges::contains(*columns, field.name)) {
            items.push_back(detail::col("source", field.name));
        }
    }
    auto statement = duckdb::make_uniq<duckdb::SelectStatement>();
    statement->node =
        detail::select(std::move(items), detail::subquery(input.query->Copy(), "source"));
    const auto failed = attempt(con, every_value(std::move(statement)));
    if (!failed) {
        return true;
    }
    if (failed->error.Type() == duckdb::ExceptionType::INTERRUPT) {
        throw duckdb::InterruptException();
    }
    if (!diagnosable(failed->error)) {
        return false;
    }
    // Refused while binding only when the input stops binding between the
    // failed statement, which bound it a moment before, and this rerun
    // (another connection dropping or altering what it reads): no test
    // places another connection's change in that window.
    throw core::UserError(
        failed->running ? "the data fails while it is read, before any step."
                        : "the data cannot be read: DuckDB refuses its query, before any step.",
        std::format("DuckDB says: {}", first_line(failed->error)),
        "check the data and where it comes from: a value it holds, or the query, view or file "
        "that makes it, fails as DuckDB reads it whole.");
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

namespace {

/// The stack of the thread a refused statement is bound again on, at
/// DuckDB's default `max_expression_depth`.
constexpr std::size_t rebind_stack = std::size_t{64} << 20U;

/// The connection's `max_expression_depth` at DuckDB's default while it
/// lives, put back as it was on every way out (set on the connection, or
/// not, so read from the instance's). Set on the connection's own settings,
/// never by a statement: no statement runs, so neither #115's settings
/// generation nor DuckDB's global settings version moves, and the setting
/// is back before anything reads it again.
class AtDefaultDepth {
public:
    /// Set the default.
    /// @param context The connection.
    explicit AtDefaultDepth(duckdb::ClientContext &context)
        : settings_(context.config.user_settings),
          held_(settings_.IsSet(duckdb::MaxExpressionDepthSetting::SettingIndex)) {
        if (held_) {
            (void)context.TryGetCurrentSetting(
                duckdb::Identifier(duckdb::MaxExpressionDepthSetting::Name), was_);
        }
        settings_.SetUserSetting(
            duckdb::MaxExpressionDepthSetting::SettingIndex,
            duckdb::Value::UBIGINT(std::stoull(duckdb::MaxExpressionDepthSetting::DefaultValue)));
    }
    AtDefaultDepth(const AtDefaultDepth &) = delete;
    AtDefaultDepth &operator=(const AtDefaultDepth &) = delete;
    AtDefaultDepth(AtDefaultDepth &&) = delete;
    AtDefaultDepth &operator=(AtDefaultDepth &&) = delete;
    /// Put the setting back: its slot exists since the constructor, so
    /// nothing is allocated.
    ~AtDefaultDepth() {
        if (held_) {
            settings_.SetUserSetting(duckdb::MaxExpressionDepthSetting::SettingIndex,
                                     std::move(was_));
        } else {
            settings_.ClearSetting(duckdb::MaxExpressionDepthSetting::SettingIndex);
        }
    }

private:
    duckdb::LocalUserSettings &settings_;
    bool held_;
    duckdb::Value was_;
};

/// Bind a refused statement again at DuckDB's default `max_expression_depth`,
/// on a thread of a large stack of its own: at the default the bind may go
/// far deeper than the caller's stack holds (a macro's expansion, which no
/// count of sqlearn's sees), and the caller's may be 1 MiB.
/// @param context The connection.
/// @param statement The statement.
/// @param ran Set when the thread was made and the bind ran.
/// @return DuckDB's refusal at the default; none when it binds.
/// @throws duckdb::InterruptException When the connection is interrupted.
/// @throws std::bad_alloc When memory ran out.
std::optional<duckdb::ErrorData> bound_at_default(duckdb::ClientContext &context,
                                                  const duckdb::SelectStatement &statement,
                                                  bool &ran) {
    std::optional<duckdb::ErrorData> again;
    (void)memory::deepest_on_a_stack(rebind_stack, [&] {
        ran = true;
        try {
            const AtDefaultDepth deeper(context);
            (void)context.BindStatement(statement.Copy());
        } catch (const duckdb::InterruptException &) {
            throw;
        } catch (const std::bad_alloc &) {
            throw;
        } catch (const std::exception &refused) {
            again.emplace(refused);
        }
    });
    return again;
}

/// Refuse a statement DuckDB refused while binding it (a binder's error, or
/// a parser's: `BindStatement` makes the logical plan too, whose planner
/// refuses a tree too deep as a parser's error) on a connection whose
/// `max_expression_depth` is lowered from DuckDB's default, when the same
/// statement binds at the default: the refusal is then the setting's (a
/// depth DuckDB counts in ways sqlearn's own count may not follow), never a
/// step's SQL nor sqlearn's bug. Only after a failure, never on the normal
/// path: the statement is bound again, never run. Reads the setting and the
/// error's type alone, never its text.
/// @param error DuckDB's error.
/// @param context The connection, if known.
/// @param statement The statement refused, if known.
/// @return The error to blame the step for: DuckDB's at the default when the
///     statement fails there too, else `error` (also when no thread of the
///     rebind's stack can be made).
/// @throws core::UserError When the statement binds at DuckDB's default.
/// @throws duckdb::InterruptException When the connection is interrupted.
/// @throws std::bad_alloc When memory ran out.
/// @throws duckdb::Exception DuckDB's own failure at the default (an
///     internal error, or one no step's SQL causes, `diagnosable`), as
///     DuckDB gave it.
duckdb::ErrorData refuse_lowered_depth(const duckdb::ErrorData &error,
                                       duckdb::ClientContext *context,
                                       const duckdb::SelectStatement *statement) {
    if (context == nullptr || statement == nullptr ||
        (error.Type() != duckdb::ExceptionType::BINDER &&
         error.Type() != duckdb::ExceptionType::PARSER)) {
        return error;
    }
    const auto limit = duckdb::Settings::Get<duckdb::MaxExpressionDepthSetting>(*context);
    const auto standard = std::stoull(duckdb::MaxExpressionDepthSetting::DefaultValue);
    if (limit >= standard) {
        return error;
    }
    bool ran = false;
    auto again = bound_at_default(*context, *statement, ran);
    if (!ran) {
        return error; // no such thread: not bound again, blamed as refused
    }
    if (again) {
        if (again->Type() == duckdb::ExceptionType::INTERRUPT) {
            throw duckdb::InterruptException();
        }
        // DuckDB's own failure (its bug, its state, its memory) is no
        // step's: raised as DuckDB gave it.
        if (!diagnosable(*again) || again->Type() == duckdb::ExceptionType::INTERNAL) {
            again->Throw();
        }
        return *again;
    }
    throw core::UserError(
        "DuckDB refused the statement the steps build while binding or planning it.",
        std::format("max_expression_depth is {}, lowered from DuckDB's default {}, and the chain "
                    "needs more levels: it binds at the default. DuckDB says: {}",
                    limit, standard, first_line(error)),
        std::format("SET max_expression_depth higher (DuckDB's default is {}) on the connection "
                    "passed to sq.set_config(connection=...), or learn a shorter chain.",
                    standard));
}

} // namespace

void refuse_failed(const Placed &placed, const duckdb::ErrorData &error, bool running,
                   duckdb::ClientContext *context, const duckdb::SelectStatement *statement) {
    // A statement that bound and then failed while running passed every
    // depth DuckDB checks at the connection's setting: never the setting's.
    const duckdb::ErrorData blamed =
        running ? error : refuse_lowered_depth(error, context, statement);
    const bool built_in = placed.step != nullptr && placed.step->built_in();
    // A built-in step failing on the data's values is the user's data not
    // suiting it; any other failure of its SQL is sqlearn's bug.
    if (built_in && !(running && of_the_data(blamed))) {
        refuse_built_in(placed, blamed);
    }
    const std::string says = std::format("DuckDB says: {}", first_line(blamed));
    if (running) {
        throw core::StepError(
            std::format("{} (step {}) fails while running.", placed.name, placed.position), says,
            built_in ? "check that the data suits the step: give it columns whose values it can "
                       "compute with, of the types it learned from when it applies."
                     : "check that the step's to_learn and to_apply suit the values in the data.",
            placed.name, placed.position);
    }
    // DuckDB names a column it cannot find in the error's own facts, not
    // only in its text (BinderException::ColumnNotFound).
    const auto &facts = blamed.ExtraInfo();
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
    // The chain's first `length` steps, as the apply builds them.
    // The input alone first: a failure of the data itself is the data's.
    if (!input_reads(con, input)) {
        return;
    }
    const auto prefix = [&](std::size_t length) {
        return apply_chain(con, input, steps.first(length), values.first(length), false, memory,
                           kinds.size() >= length ? kinds.first(length) : kinds);
    };
    const auto failure = first_failing(con, steps.size(), [&](std::size_t index) {
        Probe probe;
        probe.statements.push_back(every_value(prefix(index + 1)));
        return probe;
    });
    if (failure) {
        const step::Step &step = *steps.subspan(failure->index, 1).front();
        // A built-in step's report lists the columns it reads with their
        // types: those reaching it, the chain before it bound once more.
        step::Schema schema;
        if (step.built_in()) {
            schema = failure->index == 0 ? input.schema : bound_schema(con, prefix(failure->index));
        }
        refuse_failed({.step = &step,
                       .position = static_cast<int>(failure->index + 1),
                       .name = step.name(),
                       .columns = {},
                       .schema = std::move(schema)},
                      failure->error, failure->running, con.context.get(),
                      failure->statement.get());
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
