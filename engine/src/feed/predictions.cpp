/// @file
/// The predictions' table: each batch counted, its columns widened and its
/// answers inserted in one transaction, paired with their rows by a positional
/// join.
#include "feed/predictions.hpp"

#include "core/expects.hpp"
#include "feed/feed.hpp"
#include "feed/tables.hpp"
#include "query/query.hpp"

#include "duckdb/common/enum_util.hpp" // IWYU pragma: keep
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp" // IWYU pragma: keep
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/value.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp" // IWYU pragma: keep
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/parser.hpp"
#include "duckdb/parser/query_node.hpp" // IWYU pragma: keep
#include "duckdb/parser/query_node/insert_query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/sql_statement.hpp"
#include "duckdb/parser/statement/insert_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp" // IWYU pragma: keep
#include "duckdb/parser/tableref.hpp"                   // IWYU pragma: keep
#include "duckdb/parser/tableref/column_data_ref.hpp"
#include "duckdb/parser/tableref/joinref.hpp"
#include "duckdb/parser/tableref/subqueryref.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <format>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::feed {

namespace {

/// Quote a name for SQL.
std::string quoted(std::string_view name) {
    return duckdb::SQLIdentifier::ToString(std::string(name));
}

/// Return the first line of DuckDB's error, without its advice or stack trace.
std::string first_line(const duckdb::ErrorData &error) {
    const std::string &message = error.Message();
    return message.substr(0, message.find('\n'));
}

/// Return the count in a column of a result's one row.
std::uint64_t count_in(duckdb::QueryResult &result, std::size_t column) {
    return result.Collection().GetRows().GetValue(column, 0).GetValue<std::uint64_t>();
}

/// Write the statement that inserts a batch: the rows in the order of their
/// count, each beside the answer at its place.
///
/// The pairing rests on DuckDB's positional join, which is neither a parallel
/// sink nor a parallel operator: one thread reads each side, in that side's
/// own order, whatever `threads`, `preserve_insertion_order` and the optimizer
/// are set to. Every row then carries its number, so how the rows are inserted
/// does not matter.
/// @param con The connection, for its parser's settings.
/// @param table The table.
/// @param items The answers, as the query selects them.
/// @param from The answers' source.
/// @param rows The rows: the caller's number, then their count.
/// @return The statement; it reads `rows`, which must outlive it.
duckdb::unique_ptr<duckdb::SQLStatement>
insert_of(duckdb::Connection &con, const std::string &table, const std::string &items,
          const std::string &from, duckdb::ColumnDataCollection &rows) {
    duckdb::Parser parser(*con.context);
    parser.ParseQuery(std::format("INSERT INTO {} SELECT __sqlearn_rows.given{} FROM (SELECT given "
                                  "FROM held ORDER BY number ASC) AS __sqlearn_rows "
                                  "POSITIONAL JOIN {}",
                                  table, items, from));
    auto statement = std::move(parser.statements.at(0));
    // `held` is no name: the collection takes its place in the tree.
    auto &insert = statement->Cast<duckdb::InsertStatement>();
    auto &join = insert.node->select_statement->node->Cast<duckdb::SelectNode>()
                     .from_table->Cast<duckdb::JoinRef>();
    auto &ordered =
        join.left->Cast<duckdb::SubqueryRef>().subquery->node->Cast<duckdb::SelectNode>();
    auto held = duckdb::make_uniq<duckdb::ColumnDataRef>(
        rows, duckdb::vector<duckdb::Identifier>{duckdb::Identifier("given"),
                                                 duckdb::Identifier("number")});
    held->alias = duckdb::Identifier("held");
    ordered.from_table = std::move(held);
    return statement;
}

} // namespace

Predictions::Predictions(duckdb::DatabaseInstance &database, std::string method)
    : method_(std::move(method)), con_(database), name_(new_feed_table("predictions")) {
    const auto error = attach_feed(con_);
    if (error.HasError()) {
        fail(error);
    }
    table_ = std::make_unique<FeedTable>(con_.context->db, name_);
}

Predictions::~Predictions() {
    abandon();
}

void Predictions::append(duckdb::ColumnDataCollection &rows, std::string_view source,
                         std::span<const std::string> outputs) {
    SQ_EXPECTS(table_ != nullptr);
    try {
        write(rows, source, outputs);
    } catch (...) {
        abandon();
        throw;
    }
}

std::unique_ptr<FeedTable> Predictions::release() {
    SQ_EXPECTS(table_ != nullptr && made_);
    return std::move(table_);
}

void Predictions::write(duckdb::ColumnDataCollection &rows, std::string_view source,
                        std::span<const std::string> outputs) {
    SQ_EXPECTS(rows.ColumnCount() == 2 && rows.Types().back() == duckdb::LogicalType::BIGINT);
    SQ_EXPECTS(!outputs.empty());
    SQ_EXPECTS(!made_ || std::ranges::equal(outputs, outputs_));

    // One transaction: the answers counted are those inserted, and a failure
    // leaves nothing.
    run("BEGIN TRANSACTION");
    const query::Columns data(con_, std::format("SELECT * FROM {}", source),
                              std::format("DuckDB could not read what {} returned.", method_),
                              query::memory_fixes);
    std::vector<Answers> batch;
    std::string counts = "count(*)";
    for (const std::string &output : outputs) {
        Answers answers{.item = data.item(output), .type = data.type_of(output), .missing = false};
        if (answers.type.id() == duckdb::LogicalTypeId::ENUM) {
            // A batch's own list of values, which the next batch's differs from.
            answers.item = std::format("CAST({} AS VARCHAR)", answers.item);
            answers.type = duckdb::LogicalType::VARCHAR;
        }
        counts += std::format(", count({})", answers.item);
        batch.push_back(std::move(answers));
    }
    const auto counted = run(std::format("SELECT {} FROM {}", counts, data.from()));
    const std::uint64_t given = count_in(*counted, 0);
    if (given != rows.Count()) {
        throw core::Error(
            std::format("sqlearn was to keep {} predictions of {} for {} rows", given, method_,
                        rows.Count()),
            "each prediction is kept beside the row at its place, so there is one a row",
            core::report_line());
    }
    for (std::size_t at = 0; at < batch.size(); ++at) {
        batch.at(at).missing = count_in(*counted, at + 1) == 0;
    }

    if (!made_) {
        outputs_.assign(outputs.begin(), outputs.end());
        std::string columns = std::format("CAST(NULL AS {}) AS {}", rows.Types().front().ToString(),
                                          quoted(row_column));
        for (std::size_t at = 0; at < batch.size(); ++at) {
            const Answers &answers = batch.at(at);
            columns += std::format(", {} AS {}", answers.item, quoted(outputs_.at(at)));
            kept_.push_back({.type = answers.type, .missing = answers.missing});
        }
        run(std::format("CREATE TABLE {} AS SELECT {} FROM {} WITH NO DATA", name_, columns,
                        data.from()));
    }
    std::string items;
    for (std::size_t at = 0; at < batch.size(); ++at) {
        const Answers &answers = batch.at(at);
        widen(outputs_.at(at), kept_.at(at), answers);
        // Missing values alone may be of a type no cast takes to the column's.
        items += std::format(", {}", answers.missing ? "NULL" : answers.item);
    }
    const auto inserted = run(insert_of(con_, name_, items, data.from(), rows));
    SQ_EXPECTS(count_in(*inserted, 0) == rows.Count());
    run("COMMIT");
    made_ = true;
}

void Predictions::widen(const std::string &output, Kept &kept, const Answers &answers) {
    if (answers.missing) {
        return;
    }
    const bool only_missing = std::exchange(kept.missing, false);
    if (answers.type == kept.type) {
        return;
    }
    const auto type = only_missing ? answers.type : common_type(kept.type, answers.type);
    if (type == kept.type) {
        return;
    }
    std::string sql = std::format("ALTER TABLE {} ALTER COLUMN {} TYPE {}", name_, quoted(output),
                                  type.ToString());
    if (only_missing) {
        sql += std::format(" USING CAST(NULL AS {})", type.ToString());
    }
    run(sql);
    kept.type = type;
}

duckdb::LogicalType Predictions::common_type(const duckdb::LogicalType &earlier,
                                             const duckdb::LogicalType &later) {
    using duckdb::LogicalTypeId;
    const bool was_text = earlier.id() == LogicalTypeId::VARCHAR;
    const bool is_text = later.id() == LogicalTypeId::VARCHAR;
    if (was_text && is_text) {
        return earlier;
    }
    duckdb::LogicalType common = earlier;
    bool found = was_text == is_text;
    if (found) {
        if (earlier.id() == LogicalTypeId::BOOLEAN && later.IsNumeric()) {
            common = later;
        } else if (later.id() != LogicalTypeId::BOOLEAN || !earlier.IsNumeric()) {
            // Unchecked: not by the user's `old_implicit_casting`, which finds
            // text for any two types.
            found = duckdb::LogicalType::TryGetMaxLogicalTypeUnchecked(*con_.context, earlier,
                                                                       later, common) &&
                    common.id() != LogicalTypeId::VARCHAR;
        }
    }
    if (!found) {
        throw core::UserError(
            std::format("{} returned {} for earlier rows and {} for later ones, which share no "
                        "type but text.",
                        method_, earlier.ToString(), later.ToString()),
            "the predictions of every batch are kept in one column, which has one type.",
            "make the model return one kind of value.");
    }
    return common;
}

duckdb::unique_ptr<duckdb::QueryResult> Predictions::run(const std::string &sql) {
    auto result = con_.Query(sql);
    if (result->HasError()) {
        fail(result->GetErrorObject());
    }
    return result;
}

duckdb::unique_ptr<duckdb::QueryResult>
Predictions::run(duckdb::unique_ptr<duckdb::SQLStatement> statement) {
    auto result = con_.Query(std::move(statement));
    if (result->HasError()) {
        fail(result->GetErrorObject());
    }
    return result;
}

void Predictions::fail(const duckdb::ErrorData &error) const {
    if (error.Type() == duckdb::ExceptionType::INTERRUPT) {
        throw duckdb::InterruptException();
    }
    const std::string said = first_line(error);
    if (error.Type() == duckdb::ExceptionType::INTERNAL) {
        throw core::Error(
            std::format("DuckDB failed with an internal error while keeping what {} returned",
                        method_),
            std::format("a bug in DuckDB or in sqlearn, not a mistake in your code. DuckDB says: "
                        "{}",
                        said),
            core::report_line() + " with this message");
    }
    if (error.Type() == duckdb::ExceptionType::OUT_OF_MEMORY) {
        throw core::UserError(
            std::format("DuckDB ran out of memory while keeping what {} returned.", method_),
            "DuckDB's memory_limit, or the disk space it may spill to, is too small for the "
            "predictions.",
            std::format("give DuckDB more memory with sq.set_config(memory=...), or predict fewer "
                        "rows at a time. DuckDB says: {}",
                        said));
    }
    throw core::UserError(std::format("DuckDB could not keep what {} returned.", method_), said,
                          "make the model return one kind of value, one DuckDB can hold.");
}

void Predictions::abandon() noexcept {
    try {
        // A table altered in a transaction still open could not be dropped.
        if (con_.HasActiveTransaction()) {
            con_.Rollback();
        }
        // NOLINTNEXTLINE(bugprone-empty-catch): the drop is tried all the same
    } catch (...) {
    }
    if (table_ && !made_) {
        table_->forget();
    }
    table_.reset();
}

} // namespace sq::feed
