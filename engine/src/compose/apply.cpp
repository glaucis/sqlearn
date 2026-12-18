/// @file
/// The apply query: a chain's data stages with each step's learned values
/// written in as constants (`Learned::constants`, DuckDB's own
/// `ConstantExpression::FromValue`, which writes a value so it binds back to
/// its exact type), and no learn stage. Its text is printed once, by DuckDB's
/// `ToString`, for duckdb-python's `sql`, and checked to read back: bound on
/// the connection, it gives the names and types the tree gives. Written to
/// a file, the tree itself runs inside DuckDB's `COPY ... TO`, with no text.
#include "compose/compose.hpp"
#include "compose/diagnose.hpp"
#include "compose/stages.hpp"

#include "core/error.hpp"
#include "step/step.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"       // IWYU pragma: keep
#include "duckdb/common/types/value.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/prepared_statement.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/expression/columnref_expression.hpp"
#include "duckdb/parser/parsed_data/copy_info.hpp"
#include "duckdb/parser/parsed_expression.hpp" // IWYU pragma: keep
#include "duckdb/parser/query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/statement/copy_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp"
#include "duckdb/parser/tableref.hpp" // IWYU pragma: keep

#include <algorithm>
#include <cstddef>
#include <format>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::compose {

namespace {

/// Return where a step's answers to its real values are kept: a user's
/// step's entry, none for a built-in step or when none are kept.
/// @param answers Each step's answers, or none.
/// @param step The step.
/// @param index Its index in the chain.
/// @return The entry, or none.
Answers *kept_of(std::vector<Answers> *answers, const step::Step &step, std::size_t index) {
    return answers != nullptr && !step.built_in() ? &answers->at(index) : nullptr;
}

} // namespace

namespace detail {

void check_created(const Placed &placed,
                   const std::vector<std::pair<std::string, std::string>> &made, Created *created,
                   std::size_t index) {
    if (created == nullptr) {
        return;
    }
    if (created->given != nullptr) {
        created->given->resize(std::max(created->given->size(), index + 1));
        auto &given = created->given->at(index);
        given.clear();
        for (const auto &[base, name] : made) {
            given.push_back(name);
        }
    }
    if (index >= created->learned.size()) {
        return;
    }
    const auto &learned = created->learned.subspan(index, 1).front();
    if (learned.size() != made.size()) {
        return; // other outputs than at learn: nothing to compare them with
    }
    for (std::size_t at = 0; at < made.size(); ++at) {
        // Named otherwise here than at learn, the same output: a column of
        // the data took the name it had.
        const std::string &was = learned.at(at);
        const std::string &name = made.at(at).second;
        if (duckdb::Identifier(was) == duckdb::Identifier(name)) {
            continue;
        }
        throw core::StepError(
            std::format("the data to apply holds '{}', a column {} (step {}) creates.", was,
                        placed.name, placed.position),
            std::format("{} named its output '{}' when it learned; the data's own column would "
                        "take that name and its output would become '{}', so a later step, or "
                        "your code, would read the data's column in its place.",
                        placed.name, was, name),
            std::format("rename or drop the column '{}' of the data before apply.", was),
            placed.name, placed.position);
    }
}

} // namespace detail

duckdb::unique_ptr<duckdb::SelectStatement>
apply_chain(duckdb::Connection &con, const Input &input, std::span<const step::Step *const> steps,
            std::span<const step::Values> values, bool bind_every, Inspections *memory,
            std::span<const std::optional<step::Kind>> kinds, std::vector<Answers> *answers,
            Created *created) {
    if (values.size() != steps.size()) {
        throw core::Error(std::format("an apply query was given values of {} steps for a chain "
                                      "of {}",
                                      values.size(), steps.size()),
                          "learn gives one entry a step, empty for a step that learns nothing",
                          core::report_line());
    }
    // Every step's settings are refused first, in learn's order, so a chain
    // learn refuses at one step apply refuses at that step too.
    for (std::size_t index = 0; const step::Step *const one : steps) {
        detail::refuse_settings({.step = one,
                                 .position = static_cast<int>(++index),
                                 .name = one->name(),
                                 .columns = {},
                                 .schema = {}});
    }
    // The context looks up whether a call `to_apply` gave is an aggregate;
    // nothing here learns.
    detail::Stages stages(input, con.context.get());
    step::Schema schema = input.schema;
    auto own = values.begin();
    auto kind = kinds.begin();
    for (std::size_t index = 0; const step::Step *const one : steps) {
        const step::Step &step = *one;
        Placed placed{.step = &step,
                      .position = static_cast<int>(index + 1),
                      .name = step.name(),
                      .columns = {},
                      .schema = schema};
        placed.columns =
            detail::as_step(placed, [&] { return detail::inputs_in(step, placed.schema, true); });
        detail::refuse_missing(placed);
        const detail::Frame before = stages.frame();
        const std::size_t mark = stages.mark();
        const step::Values &learned = *own++;
        // As it learned, where known; else as declared or inspected.
        std::optional<step::Kind> learned_as;
        if (kind != kinds.end()) {
            learned_as = *kind++;
        }
        const auto declared = learned_as ? learned_as : step.declared();
        const bool dynamic =
            declared ? *declared == step::Kind::dynamic
                     : memory != nullptr &&
                           detail::as_step(placed, [&] {
                               return kind_of(step, placed.schema, *memory, *con.context);
                           }) == step::Kind::dynamic;
        stages.apply(
            placed,
            [&](std::size_t column) {
                return detail::constants_of(learned, placed.columns.at(column), dynamic);
            },
            std::nullopt, kept_of(answers, step, index));
        detail::check_created(placed, stages.created(), created, index);
        if (++index < steps.size() || bind_every) {
            schema = stages.bind(con, before, placed.schema, mark, placed);
        }
    }
    // The last stage's columns under their own names: a stage holds a column
    // equal to an earlier one but for case under a name of its own.
    const detail::Frame &frame = stages.frame();
    auto select = duckdb::make_uniq<duckdb::SelectNode>();
    for (std::size_t at = 0; at < frame.names.size(); ++at) {
        auto column = duckdb::make_uniq<duckdb::ColumnRefExpression>(
            duckdb::Identifier(frame.held.at(at)), duckdb::Identifier(frame.stage));
        column->SetAlias(duckdb::Identifier(frame.names.at(at)));
        select->select_list.push_back(std::move(column));
    }
    select->from_table = detail::stage_ref(frame.stage);
    return stages.statement(std::move(select));
}

std::string apply_sql(const duckdb::SelectStatement &statement, duckdb::Connection &con) {
    const auto tree = con.Prepare(statement.Copy());
    if (tree->HasError()) {
        const duckdb::ErrorData &error = tree->GetErrorObject();
        if (error.Type() == duckdb::ExceptionType::INTERRUPT) {
            throw duckdb::InterruptException();
        }
        throw Refused("DuckDB refused the query that applies the steps.", error,
                      "check the step its stage names (sNN_, NN its position).");
    }
    std::string text = statement.ToString();
    const auto back = con.Prepare(text);
    if (back->HasError()) {
        throw core::Error("the apply query's text does not read back", back->GetError(),
                          core::report_line());
    }
    const auto &names = tree->GetNames();
    const auto &types = tree->GetTypes();
    const auto &read_names = back->GetNames();
    const auto &read_types = back->GetTypes();
    if (read_names.size() != names.size()) {
        throw core::Error(std::format("the apply query's text reads back {} columns, not {}",
                                      read_names.size(), names.size()),
                          "its text must read back as its tree", core::report_line());
    }
    for (std::size_t at = 0; at < names.size(); ++at) {
        const std::string name = names.at(at).GetIdentifierName();
        if (read_names.at(at).GetIdentifierName() != name || read_types.at(at) != types.at(at)) {
            throw core::Error(
                std::format("the apply query's column '{}' of type {} reads back as '{}' of "
                            "type {}",
                            name, types.at(at).ToString(), read_names.at(at).GetIdentifierName(),
                            read_types.at(at).ToString()),
                "its text must read back as its tree", core::report_line());
        }
    }
    return text;
}

std::string_view format_name(FileFormat format) {
    switch (format) {
    case FileFormat::parquet:
        return "parquet";
    case FileFormat::csv:
        return "csv";
    case FileFormat::json:
        return "json";
    }
    throw core::Error("a file format sqlearn does not name", "FileFormat holds three",
                      core::report_line());
}

duckdb::unique_ptr<duckdb::CopyStatement> copy_statement(const duckdb::SelectStatement &statement,
                                                         std::string path, FileFormat format) {
    auto info = duckdb::make_uniq<duckdb::CopyInfo>();
    info->is_from = false;
    info->file_path = std::move(path);
    info->format = std::string(format_name(format));
    info->is_format_auto_detected = false;
    if (format == FileFormat::csv) {
        info->options[duckdb::Identifier("header")] = {duckdb::Value::BOOLEAN(true)};
    } else if (format == FileFormat::json) {
        info->options[duckdb::Identifier("array")] = {duckdb::Value::BOOLEAN(false)};
    }
    info->select_statement = statement.node->Copy();
    auto copy = duckdb::make_uniq<duckdb::CopyStatement>();
    copy->info = std::move(info);
    return copy;
}

void write(duckdb::Connection &con, const duckdb::SelectStatement &statement,
           const std::string &path, FileFormat format) {
    const auto result = con.Query(copy_statement(statement, path, format));
    if (result->HasError()) {
        const duckdb::ErrorData &error = result->GetErrorObject();
        if (error.Type() == duckdb::ExceptionType::INTERRUPT) {
            throw duckdb::InterruptException();
        }
        // As a learn statement's: the flag the failing task left, cleared.
        con.context->ClearInterrupt();
        if (error.Type() == duckdb::ExceptionType::OUT_OF_MEMORY) {
            throw OutOfMemory({}, false, true, first_line(error));
        }
        std::string what = std::format("DuckDB could not write the file '{}'.", path);
        if (!diagnosable(error)) {
            // The file's own failure (a missing folder): no step's, so the
            // chain is not run again.
            throw core::UserError(
                std::move(what), error.Message(),
                "check that its folder exists and can be written, or choose another path.");
        }
        // A step may be at fault; if the diagnosis finds none, this is what
        // the user reads. A value DuckDB could not convert while the COPY
        // ran, or a COPY DuckDB refused before running it.
        if (of_the_data(error)) {
            throw Refused(
                std::move(what), error,
                "the write failed while running: check that the values the steps give can "
                "be written in the file's format, or choose another format.");
        }
        throw Refused(
            std::move(what), error,
            "the write was refused before it ran: check that the columns' names and types "
            "suit the file's format, or choose another format.");
    }
}

} // namespace sq::compose
