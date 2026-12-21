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
#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/value.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp" // IWYU pragma: keep
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/parser/parsed_data/create_info.hpp" // IWYU pragma: keep
#include "duckdb/parser/parsed_data/create_table_info.hpp"
#include "duckdb/parser/parser.hpp"
#include "duckdb/parser/query_node.hpp" // IWYU pragma: keep
#include "duckdb/parser/query_node/insert_query_node.hpp"
#include "duckdb/parser/query_node/select_node.hpp"
#include "duckdb/parser/sql_statement.hpp"
#include "duckdb/parser/statement/create_statement.hpp"
#include "duckdb/parser/statement/insert_statement.hpp"
#include "duckdb/parser/statement/select_statement.hpp" // IWYU pragma: keep
#include "duckdb/parser/tableref.hpp"                   // IWYU pragma: keep
#include "duckdb/parser/tableref/column_data_ref.hpp"
#include "duckdb/parser/tableref/joinref.hpp"
#include "duckdb/parser/tableref/subqueryref.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <format>
#include <memory>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::feed {

namespace {

/// What the user may do when the predictions do not fit.
constexpr std::array<std::string_view, 2> room_fixes{
    "give DuckDB more memory with sq.set_config(memory=...)", "predict fewer rows at a time"};

/// What the user may do about answers DuckDB cannot read or convert.
constexpr std::string_view answers_fix =
    "make the model return one kind of value, one DuckDB can hold.";

/// Say whether a type is text.
bool is_text(const duckdb::LogicalType &type) {
    return type.id() == duckdb::LogicalTypeId::VARCHAR;
}

/// Say whether a type is a time with a zone.
bool has_zone(const duckdb::LogicalType &type) {
    using enum duckdb::LogicalTypeId;
    return type.id() == TIMESTAMP_TZ || type.id() == TIMESTAMP_TZ_NS || type.id() == TIME_TZ;
}

/// Say whether a DECIMAL holds every value of another type. A whole number
/// that does not fit is refused by DuckDB itself, so only the digits of
/// another DECIMAL, which it would round, are counted.
bool holds(const duckdb::LogicalType &decimal, const duckdb::LogicalType &other) {
    using duckdb::DecimalType;
    if (other.id() != duckdb::LogicalTypeId::DECIMAL) {
        return true;
    }
    const int scale = DecimalType::GetScale(decimal);
    const int other_scale = DecimalType::GetScale(other);
    return scale >= other_scale &&
           DecimalType::GetWidth(decimal) - scale >= DecimalType::GetWidth(other) - other_scale;
}

/// Return the type that holds the values of both, as DuckDB's UNION ALL would
/// give it but where that rounds what a narrower type holds exactly: a whole
/// number (a BIGNUM among them) or a DECIMAL beside a FLOAT, and two DECIMALs
/// of more digits together than one has, are DOUBLE. A whole number beside a
/// DOUBLE is DOUBLE as in DuckDB, the nearest one beyond 2^53.
/// @param context A connection, for its casts.
/// @param earlier A column's type.
/// @param later Another type.
/// @return The type; none when they share none but text, or when one is a time
///         with a zone and the other is not: a zone given to a time moves it.
std::optional<duckdb::LogicalType> common_type(duckdb::ClientContext &context,
                                               const duckdb::LogicalType &earlier,
                                               const duckdb::LogicalType &later) {
    using duckdb::LogicalType;
    using duckdb::LogicalTypeId;
    if (is_text(earlier) != is_text(later) || has_zone(earlier) != has_zone(later)) {
        return std::nullopt;
    }
    if (is_text(earlier)) {
        return earlier;
    }
    if (earlier.id() == LogicalTypeId::BOOLEAN && later.IsNumeric()) {
        return later;
    }
    if (later.id() == LogicalTypeId::BOOLEAN && earlier.IsNumeric()) {
        return earlier;
    }
    // Unchecked: not by the user's `old_implicit_casting`, which finds text for
    // any two types.
    LogicalType common;
    if (!LogicalType::TryGetMaxLogicalTypeUnchecked(context, earlier, later, common) ||
        is_text(common)) {
        return std::nullopt;
    }
    const bool rounds =
        common.id() == LogicalTypeId::DECIMAL
            ? !holds(common, earlier) || !holds(common, later)
            : earlier.id() == LogicalTypeId::FLOAT || later.id() == LogicalTypeId::FLOAT;
    return rounds ? LogicalType::DOUBLE : common;
}

/// Return the count in a column of a result's one row.
std::uint64_t count_in(duckdb::QueryResult &result, std::size_t column) {
    return result.Collection().GetRows().GetValue(column, 0).GetValue<std::uint64_t>();
}

/// Name a column kept beside a row by its place.
std::string beside(std::size_t place) {
    return std::format("__sqlearn_front_{}", place);
}

/// The kind of statement a batch is written by.
enum class Writes : std::uint8_t {
    table, ///< makes the table, of no rows
    rows,  ///< inserts the batch
};

/// Write the statement that makes the table a batch needs, or inserts the
/// batch: the rows in the order of their count, each beside the answer at its
/// place.
///
/// The pairing rests on DuckDB's positional join, which is neither a parallel
/// sink nor a parallel operator: one thread reads each side, in that side's
/// own order, whatever `threads`, `preserve_insertion_order` and the optimizer
/// are set to. Every row then carries its number, so how the rows are inserted
/// does not matter.
/// @param con The connection, for its parser's settings.
/// @param writes Which.
/// @param table The table.
/// @param items The answers, as the query selects them, named.
/// @param from The answers' source.
/// @param rows The rows: the caller's number, what is kept beside it, their
///        count.
/// @return The statement; it reads `rows`, which must outlive it.
duckdb::unique_ptr<duckdb::SQLStatement> batch_statement(duckdb::Connection &con, Writes writes,
                                                         const std::string &table,
                                                         const std::string &items,
                                                         const std::string &from,
                                                         duckdb::ColumnDataCollection &rows) {
    duckdb::vector<duckdb::Identifier> names{duckdb::Identifier(row_column)};
    for (std::size_t at = 0; at + 2 < rows.ColumnCount(); ++at) {
        names.emplace_back(beside(at));
    }
    std::string kept;
    for (const auto &name : names) {
        kept += std::format("__sqlearn_rows.{}, ", quoted_name(name.GetIdentifierName()));
    }
    names.emplace_back("number");
    const std::string query =
        std::format("SELECT {}{} FROM (SELECT * FROM held ORDER BY number ASC) AS __sqlearn_rows "
                    "POSITIONAL JOIN {}",
                    kept, items, from);
    const bool makes = writes == Writes::table;
    duckdb::Parser parser(*con.context);
    // The table takes the types of the query's own columns: no type is written
    // as text, which another schema's ENUM or an extension's type may not be
    // read back from.
    parser.ParseQuery(makes ? std::format("CREATE TABLE {} AS {} WITH NO DATA", table, query)
                            : std::format("INSERT INTO {} {}", table, query));
    auto statement = std::move(parser.statements.at(0));
    auto &select = makes ? *statement->Cast<duckdb::CreateStatement>()
                                .info->Cast<duckdb::CreateTableInfo>()
                                .query
                         : *statement->Cast<duckdb::InsertStatement>().node->select_statement;
    // `held` is no name: the collection takes its place in the tree.
    auto &join = select.node->Cast<duckdb::SelectNode>().from_table->Cast<duckdb::JoinRef>();
    auto &ordered =
        join.left->Cast<duckdb::SubqueryRef>().subquery->node->Cast<duckdb::SelectNode>();
    auto held = duckdb::make_uniq<duckdb::ColumnDataRef>(rows, std::move(names));
    held->alias = duckdb::Identifier("held");
    ordered.from_table = std::move(held);
    return statement;
}

} // namespace

void refuse_front(std::span<const std::string> front, bool probabilities) {
    using duckdb::StringUtil;
    std::vector<std::string> seen;
    for (const std::string &column : front) {
        const bool taken = probabilities ? StringUtil::StartsWith(StringUtil::Lower(column),
                                                                  std::string(proba_prefix))
                                         : StringUtil::CIEquals(column, std::string(prediction));
        if (taken) {
            throw core::UserError(
                std::format("the column '{}' cannot be handed back with the predictions.", column),
                "sqlearn gives the predictions a column of that name.", "rename it in the data.");
        }
        if (std::ranges::any_of(seen, [&column](const std::string &other) {
                return StringUtil::CIEquals(column, other);
            })) {
            throw core::Error(
                std::format("sqlearn was asked to hand the column '{}' back twice", column),
                "a relation holds each name once", core::report_line());
        }
        seen.push_back(column);
    }
}

std::string predictions_query(std::string_view table, std::span<const std::string> outputs,
                              std::span<const std::string> front) {
    // Each by the table's own name: a column handed back may be called as one of
    // the table's, and SQL would order by that one.
    std::string items;
    std::size_t place = 0;
    for (const std::string &column : front) {
        items += std::format("__sqlearn_kept.{} AS {}, ", beside(place++), quoted_name(column));
    }
    for (const std::string &output : outputs) {
        items += std::format("__sqlearn_kept.{}, ", quoted_name(output));
    }
    items.resize(items.size() - 2); // the last comma
    return std::format("SELECT {} FROM {} AS __sqlearn_kept ORDER BY __sqlearn_kept.{} ASC", items,
                       table, quoted_name(row_column));
}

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
    SQ_EXPECTS(rows.ColumnCount() >= 2 && rows.Types().back() == duckdb::LogicalType::BIGINT);
    SQ_EXPECTS(!outputs.empty());
    SQ_EXPECTS(!made_ || std::ranges::equal(outputs, outputs_));

    // One transaction: the answers counted are those inserted, and a failure
    // leaves nothing.
    run("BEGIN TRANSACTION");
    const query::Columns data(con_, std::format("SELECT * FROM {}", source),
                              std::format("DuckDB could not read what {} returned.", method_),
                              query::memory_fixes, answers_fix);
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
        make(rows, data.from(), outputs, batch);
    }
    std::string items;
    for (std::size_t at = 0; at < batch.size(); ++at) {
        const Answers &answers = batch.at(at);
        widen(outputs_.at(at), kept_.at(at), answers);
        // Missing values alone may be of a type no cast takes to the column's.
        items += std::format("{}{}", at == 0 ? "" : ", ", answers.missing ? "NULL" : answers.item);
    }
    const auto inserted = run(batch_statement(con_, Writes::rows, name_, items, data.from(), rows));
    SQ_EXPECTS(count_in(*inserted, 0) == rows.Count());
    run("COMMIT");
    made_ = true;
}

void Predictions::make(duckdb::ColumnDataCollection &rows, const std::string &from,
                       std::span<const std::string> outputs, const std::vector<Answers> &batch) {
    outputs_.assign(outputs.begin(), outputs.end());
    std::string columns;
    for (std::size_t at = 0; at < batch.size(); ++at) {
        const Answers &answers = batch.at(at);
        columns += std::format("{}{} AS {}", at == 0 ? "" : ", ", answers.item,
                               quoted_name(outputs_.at(at)));
        kept_.push_back({.type = answers.type, .missing = answers.missing});
    }
    run(batch_statement(con_, Writes::table, name_, columns, from, rows));
}

void Predictions::widen(const std::string &output, Kept &kept, const Answers &answers) {
    if (answers.missing) {
        return;
    }
    const bool only_missing = std::exchange(kept.missing, false);
    if (answers.type == kept.type) {
        return;
    }
    const auto found = only_missing ? std::optional(answers.type)
                                    : common_type(*con_.context, kept.type, answers.type);
    if (!found) {
        throw core::UserError(
            std::format("{} returned {} for earlier rows and {} for later ones, which share no "
                        "type but text.",
                        method_, kept.type.ToString(), answers.type.ToString()),
            "the predictions of every batch are kept in one column, which has one type.",
            "make the model return one kind of value.");
    }
    const duckdb::LogicalType &type = *found;
    if (type == kept.type) {
        return;
    }
    std::string sql = std::format("ALTER TABLE {} ALTER COLUMN {} TYPE {}", name_,
                                  quoted_name(output), type.ToString());
    if (only_missing) {
        sql += std::format(" USING CAST(NULL AS {})", type.ToString());
    }
    run(sql);
    kept.type = type;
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
    const std::string doing = std::format("keeping what {} returned", method_);
    query::refuse_apart_from_data(error, room_fixes,
                                  {.doing = doing,
                                   .too_small =
                                       "DuckDB's memory_limit, or the disk space it may spill to, "
                                       "is too small for the predictions."});
    using enum duckdb::ExceptionType;
    const bool converting = error.Type() == CONVERSION || error.Type() == OUT_OF_RANGE;
    throw core::UserError(
        std::format("DuckDB could not keep what {} returned.", method_), query::first_line(error),
        converting ? std::string(answers_fix) : "mend what DuckDB names, then predict again.");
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
