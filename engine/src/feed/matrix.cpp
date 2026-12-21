/// @file
/// The hand-over's matrix: the query wrapped in one that casts the features
/// to DOUBLE, read as a stream, each chunk written into the rows appended,
/// and the columns set aside copied beside a count of the rows.
#include "feed/feed.hpp"

#include "core/error.hpp"
#include "memory/memory.hpp"
#include "select/select.hpp"

#include "duckdb/common/allocator.hpp"
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp" // IWYU pragma: keep
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/column/column_data_scan_states.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/vector.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/common/vector/vector_iterator.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/prepared_statement.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/main/query_result_stream.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <format>
#include <limits>
// std::default_delete, the deleter of DuckDB's unique_ptr: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <new>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::feed {

namespace {

/// Return the first line of DuckDB's error: an internal one carries a stack
/// trace after it, and one of memory pages of advice.
/// @param error DuckDB's error.
/// @return Its first line.
std::string first_line(const duckdb::ErrorData &error) {
    const std::string &message = error.Message();
    return message.substr(0, message.find('\n'));
}

/// Raise what DuckDB failed with as whose it is: the user's interrupt, too
/// little memory, a bug, or the data's.
/// @param con The connection it ran on. The task that finds an error stops
///        the others by the connection's interrupt flag, which a stream does
///        not clear, so it is cleared here, or the next lookup would read it
///        as the user's interrupt.
/// @param error DuckDB's error.
/// @param what What failed, for the data's error.
/// @throws duckdb::InterruptException When it is an interrupt.
/// @throws core::Error When it is DuckDB's internal error.
/// @throws core::UserError Otherwise, always.
[[noreturn]] void refuse(duckdb::Connection &con, const duckdb::ErrorData &error,
                         std::string what) {
    if (error.Type() == duckdb::ExceptionType::INTERRUPT) {
        throw duckdb::InterruptException();
    }
    con.context->ClearInterrupt();
    if (error.Type() == duckdb::ExceptionType::OUT_OF_MEMORY) {
        throw core::UserError(
            "DuckDB ran out of memory while reading the data for the model.",
            "DuckDB's memory_limit is too small for the data and the query that makes it.",
            std::format("give DuckDB more memory with sq.set_config(memory=...), or with SET "
                        "memory_limit = '...' on the connection passed to "
                        "sq.set_config(connection=...), hand over fewer rows or columns, or use "
                        "feed=\"stream\" on a model with partial_fit. DuckDB says: {}",
                        first_line(error)));
    }
    if (error.Type() == duckdb::ExceptionType::INTERNAL) {
        throw core::Error(
            "DuckDB failed with an internal error while reading the data for the model",
            std::format("a bug in DuckDB or in sqlearn, not a mistake in your code. DuckDB says: "
                        "{}",
                        first_line(error)),
            core::report_line() + " with this message");
    }
    throw core::UserError(
        std::move(what), error.Message(),
        "check the columns asked for, the data, and the query, view or file it comes from.");
}

/// Write the query selecting items of another.
/// @param items The SELECT list.
/// @param sql The other query.
/// @return The query.
std::string select_from(const std::string &items, std::string_view sql) {
    return std::format("SELECT {} FROM ({}) AS t", items, sql);
}

/// A query's columns: their names and types, in order.
struct Columns {
    duckdb::vector<duckdb::Identifier> names;
    duckdb::vector<duckdb::LogicalType> types;

    /// Return the type of a column. It is looked up here, not by asking DuckDB
    /// for the name: a name the data lacks, DuckDB may find elsewhere (`t`,
    /// the query's alias, is the whole row; `t.user` a field of a STRUCT
    /// column `t`; `user` SQL's own).
    /// @param name Its name, matched ignoring case, as DuckDB does.
    /// @return Its type.
    /// @throws core::UserError When the query has no such column.
    [[nodiscard]] const duckdb::LogicalType &type_of(const std::string &name) const {
        for (std::size_t at = 0; at < names.size(); ++at) {
            if (duckdb::StringUtil::CIEquals(names.at(at).GetIdentifierName(), name)) {
                return types.at(at);
            }
        }
        throw core::UserError(std::format("the column '{}' is not in the data.", name),
                              "a column handed to the model must be one the data holds.",
                              "name a column the data has, or check how it is spelt.");
    }
};

/// Bind a query, without running it.
/// @param con The connection.
/// @param sql The query.
/// @return Its columns.
/// @throws core::UserError When DuckDB refuses the query.
Columns columns_of(duckdb::Connection &con, std::string_view sql) {
    const auto prepared = con.Prepare(select_from("*", sql));
    if (prepared->HasError()) {
        refuse(con, prepared->GetErrorObject(), "DuckDB refused the query that reads the data.");
    }
    return {.names = prepared->GetNames(), .types = prepared->GetTypes()};
}

/// Refuse the columns a matrix of numbers cannot hold.
/// @param data The query's columns.
/// @param columns The features' names.
/// @throws core::UserError For the first that is missing or no number.
void refuse_not_numbers(const Columns &data, std::span<const std::string> columns) {
    for (const std::string &column : columns) {
        const std::string type = data.type_of(column).ToString();
        if (!select::is_numeric(type) && type != "BOOLEAN") {
            throw core::UserError(
                std::format("column '{}' reaches the model as {}, not as a number.", column, type),
                "a numpy matrix holds numbers only.",
                "encode it with a step (sq.encode.onehot()), hand the model text as categories "
                "(feed=\"pandas\"), or leave it out of the data.");
        }
    }
}

/// Make room for the rows counted. Only a hint: at most as many as the
/// machine's memory holds, and none when they cannot be had.
/// @param values The matrix's values.
/// @param rows The rows counted.
/// @param columns The matrix's columns.
void make_room(std::vector<double> &values, std::uint64_t rows, std::size_t columns) {
    if (columns == 0) {
        return;
    }
    const std::uint64_t most = memory::physical() / sizeof(double) / columns;
    try {
        values.reserve(static_cast<std::size_t>(std::min(rows, most)) * columns);
        // NOLINTNEXTLINE(bugprone-empty-catch)
    } catch (const std::bad_alloc &) {
        // The rows that come make their own room.
    }
}

/// Say whether a name is among others, ignoring case as DuckDB does.
/// @param names The others.
/// @param name The name.
/// @return True when one of them is equal.
bool holds(std::span<const std::string> names, const std::string &name) {
    return std::ranges::any_of(names, [&name](const std::string &other) {
        return duckdb::StringUtil::CIEquals(name, other);
    });
}

/// Name the column of row numbers.
/// @param columns The features' names.
/// @param aside The names of the columns set aside.
/// @return `row_column`, lengthened while one of them has it, ignoring case.
std::string row_name(std::span<const std::string> columns, std::span<const std::string> aside) {
    std::string name(row_column);
    while (holds(columns, name) || holds(aside, name)) {
        name += '_';
    }
    return name;
}

/// Append a chunk's first columns to the matrix, as its next rows.
/// @param matrix The matrix; its columns are the chunk's first, DOUBLE.
/// @param chunk The chunk.
void append_rows(Matrix &matrix, const duckdb::DataChunk &chunk) {
    const std::size_t first = matrix.values.size();
    matrix.values.resize(first + (chunk.size() * matrix.columns));
    for (std::size_t column = 0; column < matrix.columns; ++column) {
        const auto source = chunk.data.at(column).Values<double>();
        const duckdb::VectorValidityIterator validity(chunk.data.at(column));
        std::size_t at = first + column;
        for (std::size_t row = 0; row < chunk.size(); ++row) {
            matrix.values.at(at) = validity.IsValid(row) ? source.GetValueUnsafe(row)
                                                         : std::numeric_limits<double>::quiet_NaN();
            at += matrix.columns;
        }
    }
    matrix.rows += chunk.size();
}

/// The columns set aside, filled chunk by chunk in memory of their own.
class Aside {
public:
    /// Make room for the columns after the features, and the rows' numbers.
    /// @param types The query's types.
    /// @param features How many of them are features, before the others.
    Aside(const duckdb::vector<duckdb::LogicalType> &types, std::size_t features)
        : features_(features) {
        for (std::size_t at = features; at < types.size(); ++at) {
            types_.push_back(types.at(at));
        }
        types_.push_back(duckdb::LogicalType::BIGINT);
        rows_ = duckdb::make_uniq<duckdb::ColumnDataCollection>(
            duckdb::Allocator::DefaultAllocator(), types_);
        rows_->InitializeAppend(state_);
    }

    /// Append a chunk's columns after the features, numbering its rows on.
    /// @param chunk The chunk.
    void append(const duckdb::DataChunk &chunk) {
        duckdb::DataChunk part;
        part.InitializeEmpty(types_);
        for (std::size_t at = features_; at < chunk.ColumnCount(); ++at) {
            part.data.at(at - features_).Reference(chunk.data.at(at));
        }
        part.data.back().Sequence(static_cast<std::int64_t>(rows_->Count()), 1, chunk.size());
        part.CheckCardinality(chunk.size());
        rows_->Append(state_, part);
    }

    /// Give the rows up.
    /// @return The collection.
    duckdb::unique_ptr<duckdb::ColumnDataCollection> release() { return std::move(rows_); }

private:
    std::size_t features_;
    duckdb::vector<duckdb::LogicalType> types_;
    duckdb::unique_ptr<duckdb::ColumnDataCollection> rows_;
    duckdb::ColumnDataAppendState state_;
};

/// Write the SELECT list of the query `take` runs.
/// @param columns The features' names, each cast to DOUBLE.
/// @param aside The names of the columns set aside.
/// @param data The query's columns: an ENUM set aside is cast to VARCHAR.
/// @return The list; a constant when nothing is asked, so the rows count.
/// @throws core::UserError When a column set aside is not in the data.
std::string items_of(std::span<const std::string> columns, std::span<const std::string> aside,
                     const Columns &data) {
    std::string items;
    const auto add = [&items](const std::string &item) {
        items += items.empty() ? "" : ", ";
        items += item;
    };
    for (const std::string &column : columns) {
        add(std::format("CAST(t.{} AS DOUBLE)", duckdb::SQLQuotedIdentifier::ToString(column)));
    }
    for (const std::string &column : aside) {
        const std::string name = "t." + duckdb::SQLQuotedIdentifier::ToString(column);
        const bool is_enum = data.type_of(column).id() == duckdb::LogicalTypeId::ENUM;
        add(is_enum ? std::format("CAST({} AS VARCHAR)", name) : name);
    }
    return items.empty() ? "0" : items;
}

} // namespace

void refuse_not_numbers(duckdb::Connection &con, std::string_view sql,
                        std::span<const std::string> columns) {
    if (columns.empty()) {
        return;
    }
    refuse_not_numbers(columns_of(con, sql), columns);
}

Taken take(duckdb::Connection &con, std::string_view sql, std::span<const std::string> columns,
           std::span<const std::string> aside, std::uint64_t expected_rows) {
    constexpr std::string_view failed = "DuckDB failed while it read the data for the model.";
    const Columns data = columns_of(con, sql);
    refuse_not_numbers(data, columns);

    Taken taken;
    taken.row = row_name(columns, aside);
    taken.features.columns = columns.size();
    make_room(taken.features.values, expected_rows, columns.size());

    auto submitted = con.Submit(select_from(items_of(columns, aside, data), sql));
    if (submitted->HasError()) {
        refuse(con, submitted->GetErrorObject(), std::string(failed));
    }
    duckdb::QueryResultStream<> stream(std::move(submitted));
    std::optional<Aside> held;
    if (!aside.empty()) {
        held.emplace(stream.GetTypes(), columns.size());
    }
    while (const auto chunk = stream.Fetch()) {
        append_rows(taken.features, *chunk);
        if (held) {
            held->append(*chunk);
        }
    }
    if (stream.HasError()) {
        refuse(con, stream.GetErrorObject(), std::string(failed));
    }
    if (held) {
        taken.aside = held->release();
    }
    return taken;
}

} // namespace sq::feed
