/// @file
/// The private database's tables: attached, named and dropped in one place.
#include "feed/tables.hpp"

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/identifier.hpp"     // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp" // IWYU pragma: keep
#include "duckdb/common/sql_identifier.hpp"
#include "duckdb/common/unique_ptr.hpp" // IWYU pragma: keep
#include "duckdb/common/weak_ptr_ipp.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/query_result.hpp" // IWYU pragma: keep

#include <atomic>
#include <cstdint>
#include <format>
// std::default_delete, the deleter of a query's result: include-what-you-use
// counts it used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <mutex>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::feed {

namespace {

/// How many tables were named, which names each.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::uint64_t> tables_named{0};

/// A table whose drop failed.
struct PendingDrop {
    /// The instance it is in; expired once it is closed, with the table.
    duckdb::weak_ptr<duckdb::DatabaseInstance> database;
    /// The table's qualified name, each part quoted.
    std::string table;
};

/// The tables still to drop, under their own lock.
struct PendingDrops {
    std::mutex lock;
    std::vector<PendingDrop> drops;
};

/// @return The process's one queue of tables to drop.
PendingDrops &pending_drops() {
    static PendingDrops instance;
    return instance;
}

/// Drop a table on a connection of its own to its instance.
/// @param database The instance.
/// @param table The table's qualified name.
/// @return Whether it is gone.
bool drop_table(duckdb::DatabaseInstance &database, const std::string &table) noexcept {
    try {
        duckdb::Connection con(database);
        // Without IF EXISTS: a table this connection cannot see is not gone.
        return !con.Query("DROP TABLE " + table)->HasError();
    } catch (...) {
        return false;
    }
}

} // namespace

std::string quoted_name(std::string_view name) {
    return duckdb::SQLIdentifier::ToString(std::string(name));
}

duckdb::ErrorData attach_feed(duckdb::Connection &con) {
    // READ_WRITE: a database opened read-only would attach it read-only.
    const std::string sql = std::format("ATTACH IF NOT EXISTS ':memory:' AS {} (READ_WRITE)",
                                        quoted_name(feed_database));
    auto result = con.Query(sql);
    if (result->HasError()) {
        // Another connection may have attached it between DuckDB's look and
        // its own attaching: asked again, DuckDB finds it.
        result = con.Query(sql);
    }
    return result->HasError() ? result->GetErrorObject() : duckdb::ErrorData();
}

std::string new_feed_table(std::string_view kind) {
    return std::format("{}.main.{}", quoted_name(feed_database),
                       quoted_name(std::format("{}_{}", kind, ++tables_named)));
}

FeedTable::FeedTable(duckdb::weak_ptr<duckdb::DatabaseInstance> database, std::string name)
    : database_(std::move(database)), name_(std::move(name)) {}

FeedTable::~FeedTable() {
    const auto database = database_.lock();
    if (!database || drop_table(*database, name_)) {
        return;
    }
    try {
        auto &queue = pending_drops();
        const std::lock_guard lock(queue.lock);
        queue.drops.push_back({.database = database_, .table = name_});
    } catch (...) { // NOLINT(bugprone-empty-catch): a destructor throws nothing
    }
}

void drop_pending() {
    std::vector<PendingDrop> drops;
    {
        auto &queue = pending_drops();
        const std::lock_guard lock(queue.lock);
        drops.swap(queue.drops);
    }
    for (const auto &drop : drops) {
        if (const auto database = drop.database.lock()) {
            (void)drop_table(*database, drop.table);
        }
    }
}

} // namespace sq::feed
