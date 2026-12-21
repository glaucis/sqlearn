/// @file
/// The hand-over's reader: the query wrapped in one that casts the features
/// of a matrix to DOUBLE, read as a stream; each chunk's rows are written into
/// the batch, or copied beside a count of the rows. A chunk that crosses a
/// batch's end is given in parts.
#include "feed/feed.hpp"

#include "core/expects.hpp"
#include "memory/memory.hpp"
#include "query/query.hpp"
#include "select/select.hpp"

#include "duckdb/common/allocator.hpp"
#include "duckdb/common/error_data.hpp"
#include "duckdb/common/exception.hpp"
#include "duckdb/common/helper.hpp"
#include "duckdb/common/identifier.hpp"     // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp" // IWYU pragma: keep
#include "duckdb/common/string_util.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/column/column_data_collection.hpp"
#include "duckdb/common/types/column/column_data_collection_iterators.hpp" // IWYU pragma: keep
#include "duckdb/common/types/column/column_data_scan_states.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/selection_vector.hpp"
#include "duckdb/common/types/vector.hpp" // IWYU pragma: keep
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/common/vector/vector_iterator.hpp"
#include "duckdb/execution/executor.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/main/query_result_stream.hpp"

#include <algorithm>
#include <atomic> // IWYU pragma: keep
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
#include <utility>
#include <vector>

namespace sq::feed {

namespace {

using query::Columns;
using query::refuse;

/// What failed when DuckDB fails while the query runs.
constexpr std::string_view failed = "DuckDB failed while it read the data for the model.";

/// Bind the query that reads the data, without running it.
/// @param con The connection.
/// @param sql The query.
/// @param fixes What the user may do when it runs out of memory.
/// @return Its columns.
/// @throws core::UserError When DuckDB refuses the query.
Columns columns_of(duckdb::Connection &con, std::string_view sql,
                   std::span<const std::string_view> fixes) {
    return {con, sql, "DuckDB refused the query that reads the data.", fixes};
}

/// Refuse the columns a matrix of numbers cannot hold.
/// @param data The query's columns.
/// @param columns The features' names.
/// @throws core::UserError For the first that is missing, whose name fits more
///         than one, or that is no number.
void refuse_not_numbers(const Columns &data, std::span<const std::string> columns) {
    for (const std::string &column : columns) {
        const duckdb::LogicalType &type = data.type_of(column);
        const std::string shown = type.ToString();
        if (!select::is_numeric(shown) && shown != "BOOLEAN") {
            const bool is_text = select::is_text(
                duckdb::StringUtil::Lower(duckdb::LogicalTypeIdToString(type.id())));
            throw core::UserError(
                std::format("column '{}' reaches the model as {}, not as a number.", column, shown),
                "a numpy matrix holds numbers only.",
                is_text ? "encode it with a step (sq.encode.onehot()), hand the model text as "
                          "categories (feed=\"pandas\"), or leave it out of the data."
                        : "cast it to a number, or leave it out of the data.");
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

/// Some rows of a chunk: those a batch takes of it.
struct Part {
    std::size_t first; ///< the first row
    std::size_t count; ///< how many
};

/// Append the first columns of a chunk's part to the matrix, as its next rows.
/// @param matrix The matrix; its columns are the chunk's first, DOUBLE.
/// @param chunk The chunk.
/// @param part Its rows to append.
void append_rows(Matrix &matrix, const duckdb::DataChunk &chunk, Part part) {
    const std::size_t begin = matrix.values.size();
    matrix.values.resize(begin + (part.count * matrix.columns));
    for (std::size_t column = 0; column < matrix.columns; ++column) {
        const auto source = chunk.data.at(column).Values<double>();
        const duckdb::VectorValidityIterator validity(chunk.data.at(column));
        std::size_t at = begin + column;
        for (std::size_t row = part.first; row < part.first + part.count; ++row) {
            matrix.values.at(at) = validity.IsValid(row) ? source.GetValueUnsafe(row)
                                                         : std::numeric_limits<double>::quiet_NaN();
            at += matrix.columns;
        }
    }
    matrix.rows += part.count;
}

/// The columns held of one batch, filled part by part in memory of their own.
class Aside {
public:
    /// Make room for the columns, and the rows' numbers.
    /// @param types The columns' types, a chunk's last, then the numbers'.
    /// @param number The first row's number.
    Aside(const duckdb::vector<duckdb::LogicalType> &types, std::uint64_t number)
        : number_(number), rows_(duckdb::make_uniq<duckdb::ColumnDataCollection>(
                               duckdb::Allocator::DefaultAllocator(), types)) {
        rows_->InitializeAppend(state_);
    }

    /// Append the last columns of a chunk's part, numbering its rows on.
    /// @param chunk The chunk.
    /// @param part Its rows to append.
    void append(const duckdb::DataChunk &chunk, Part part) {
        const auto &types = rows_->Types();
        const std::size_t before = chunk.ColumnCount() - (types.size() - 1);
        const bool whole = part.count == chunk.size();
        const duckdb::SelectionVector chosen(part.first, part.count);
        duckdb::DataChunk rows;
        rows.InitializeEmpty(types);
        for (std::size_t at = before; at < chunk.ColumnCount(); ++at) {
            auto &column = rows.data.at(at - before);
            if (whole) {
                column.Reference(chunk.data.at(at));
            } else {
                column.Slice(chunk.data.at(at), chosen, part.count);
            }
        }
        rows.data.back().Sequence(static_cast<std::int64_t>(number_ + rows_->Count()), 1,
                                  part.count);
        rows.CheckCardinality(part.count);
        rows_->Append(state_, rows);
    }

    /// Give the rows up.
    /// @return The collection.
    duckdb::unique_ptr<duckdb::ColumnDataCollection> release() { return std::move(rows_); }

private:
    std::uint64_t number_;
    duckdb::unique_ptr<duckdb::ColumnDataCollection> rows_;
    duckdb::ColumnDataAppendState state_;
};

/// Write the SELECT list of the query a reader runs.
/// @param columns The features' names, each cast to DOUBLE for a matrix.
/// @param aside The names of the columns set aside.
/// @param features Where the features go.
/// @param data The query's columns: an ENUM set aside is cast to VARCHAR.
/// @return The list; a constant when nothing is asked, so the rows count.
/// @throws core::UserError When a column is not in the data, or its name fits
///         more than one.
std::string items_of(std::span<const std::string> columns, std::span<const std::string> aside,
                     Features features, const Columns &data) {
    std::string items;
    const auto add = [&items](const std::string &item) {
        items += items.empty() ? "" : ", ";
        items += item;
    };
    for (const std::string &column : columns) {
        const std::string item = data.item(column);
        add(features == Features::matrix ? std::format("CAST({} AS DOUBLE)", item) : item);
    }
    for (const std::string &column : aside) {
        const std::string item = data.item(column);
        const bool is_enum = data.type_of(column).id() == duckdb::LogicalTypeId::ENUM;
        add(is_enum ? std::format("CAST({} AS VARCHAR)", item) : item);
    }
    return items.empty() ? "0" : items;
}

/// Bind a reader's query, refuse what it cannot give, and start it.
/// @return The open result.
/// @throws core::UserError When it is refused.
duckdb::unique_ptr<duckdb::QueryResult> start(duckdb::Connection &con, std::string_view sql,
                                              std::span<const std::string> columns,
                                              std::span<const std::string> aside, Features features,
                                              std::span<const std::string_view> fixes) {
    const Columns data = columns_of(con, sql, fixes);
    if (features == Features::matrix) {
        refuse_not_numbers(data, columns);
    }
    auto submitted = con.Submit(
        std::format("SELECT {} FROM {}", items_of(columns, aside, features, data), data.from()));
    if (submitted->HasError()) {
        refuse(con, submitted->GetErrorObject(), std::string(failed), fixes);
    }
    return submitted;
}

} // namespace

void refuse_not_numbers(duckdb::Connection &con, std::string_view sql,
                        std::span<const std::string> columns) {
    if (columns.empty()) {
        return;
    }
    refuse_not_numbers(columns_of(con, sql, query::memory_fixes), columns);
}

Reader::Reader(duckdb::Connection &con, std::string_view sql, std::span<const std::string> columns,
               std::span<const std::string> aside, Features features,
               std::span<const std::string_view> fixes)
    : con_(&con), fixes_(fixes), matrix_columns_(features == Features::matrix ? columns.size() : 0),
      row_(row_name(columns, aside)), stream_(start(con, sql, columns, aside, features, fixes)) {
    // By place, as the query selects them; its last is a constant when nothing
    // was asked for.
    const auto &types = stream_.GetTypes();
    for (const auto names : {columns, aside}) {
        for (const std::string &name : names) {
            types_.emplace_back(duckdb::Identifier(name), types.at(types_.size()));
        }
    }
    if (types_.size() > matrix_columns_) {
        for (std::size_t at = matrix_columns_; at < types_.size(); ++at) {
            aside_types_.push_back(types.at(at));
        }
        aside_types_.push_back(duckdb::LogicalType::BIGINT);
    }
}

Reader::~Reader() {
    if (!stream_.IsOpen()) {
        return;
    }
    // DuckDB computes ahead of the reader: a task that failed meanwhile has set
    // the interrupt flag to stop the others, or may until the result is closed.
    // It records its error before it sets the flag, so the flag is read first,
    // in order (`IsInterrupted` is a relaxed load).
    // Only a look: the stream's own Poll would end the query as failed, and
    // the user's transaction with it, which closing it alone leaves open.
    auto &context = *con_->context;
    bool interrupted = context.interrupt_state.load() == duckdb::ClientInterruptState::INTERRUPTED;
    if (interrupted) {
        auto &executor = duckdb::Executor::Get(context);
        interrupted =
            !executor.HasError() || executor.GetError().Type() == duckdb::ExceptionType::INTERRUPT;
    }
    stream_.Close();
    if (!interrupted) {
        context.ClearInterrupt();
    }
}

void Reader::fail(const duckdb::ErrorData &error) {
    // DuckDB says the same when asked again, unless its result is still open.
    broken_ = stream_.IsOpen();
    refuse(*con_, error, std::string(failed), fixes_);
}

bool Reader::fetch() {
    while (!chunk_ || given_ == chunk_->size()) {
        // Given whole: a fetch that throws must not leave it to be given again.
        chunk_.reset();
        given_ = 0;
        if (!stream_.HasError()) {
            try {
                chunk_ = stream_.Fetch();
            } catch (const duckdb::Exception &error) {
                // The result was closed under the reader: no end of the rows.
                fail(duckdb::ErrorData(error));
            }
        }
        if (stream_.HasError()) {
            fail(stream_.GetErrorObject());
        }
        if (!chunk_) {
            return false;
        }
    }
    return true;
}

std::optional<Taken> Reader::next(std::size_t rows, std::uint64_t expected_rows) {
    SQ_EXPECTS(rows > 0);
    SQ_EXPECTS(!broken_);
    broken_ = true;
    if (!fetch() && started_) {
        broken_ = false;
        return std::nullopt;
    }
    started_ = true;
    Taken taken;
    taken.row = row_;
    taken.features.columns = matrix_columns_;
    make_room(taken.features.values, std::min<std::uint64_t>(rows, expected_rows), matrix_columns_);
    std::optional<Aside> held;
    if (!aside_types_.empty()) {
        held.emplace(aside_types_, rows_);
    }
    while (taken.features.rows < rows && fetch()) {
        const Part part{
            .first = given_,
            .count = std::min<std::size_t>(rows - taken.features.rows, chunk_->size() - given_)};
        append_rows(taken.features, *chunk_, part);
        if (held) {
            held->append(*chunk_, part);
        }
        given_ += part.count;
    }
    rows_ += taken.features.rows;
    if (held) {
        taken.aside = held->release();
    }
    broken_ = false;
    return taken;
}

const duckdb::child_list_t<duckdb::LogicalType> &Reader::types() const {
    return types_;
}

} // namespace sq::feed
