/// @file
/// The tables sqlearn keeps in its private database, `__sqlearn_feed` (ADR
/// 0100): a stream's copy, a model's predictions. How one is named, and how it
/// is dropped, whatever connection or thread it is dropped from.
#pragma once

#include "duckdb/common/error_data.hpp"
#include "duckdb/common/shared_ptr_ipp.hpp" // IWYU pragma: keep
#include "duckdb/common/weak_ptr_ipp.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/database.hpp"

#include <string>
#include <string_view>

namespace sq::feed {

/// The private in-memory database, attached to a user's instance on first
/// need.
inline constexpr std::string_view feed_database = "__sqlearn_feed";

/// Quote a name for SQL where it must be. Not `quoted`: for a std::string the
/// compiler may find the standard library's own.
/// @param name The name.
/// @return It, as SQL reads it.
[[nodiscard]] std::string quoted_name(std::string_view name);

/// Attach the private database to a connection's instance, unless it is.
/// @param con Any connection to the instance, in no transaction of the user's.
/// @return DuckDB's error; none when the database is attached.
[[nodiscard]] duckdb::ErrorData attach_feed(duckdb::Connection &con);

/// Name a new table of the private database, as no other of the process is.
/// @param kind What it holds, the name's start: `stream`.
/// @return Its qualified name, each part quoted.
[[nodiscard]] std::string new_feed_table(std::string_view kind);

/// The hold on a table of the private database, which is dropped with it. It
/// keeps the instance open no longer than the drop: a closed one took the
/// table with it. It may be dropped on any thread, with no lock held and, as
/// DuckDB works, without the GIL.
class FeedTable {
public:
    /// Hold a table made, and committed.
    /// @param database The instance it is in.
    /// @param name Its qualified name, as `new_feed_table` gave it.
    FeedTable(duckdb::weak_ptr<duckdb::DatabaseInstance> database, std::string name);
    FeedTable(const FeedTable &) = delete;
    FeedTable(FeedTable &&) = delete;
    FeedTable &operator=(const FeedTable &) = delete;
    FeedTable &operator=(FeedTable &&) = delete;
    /// Drop the table, on a connection of its own, so whatever another is in
    /// the middle of is left alone; a drop that fails is tried again by
    /// `drop_pending`.
    ~FeedTable();

    /// @return Its qualified name, each part quoted.
    [[nodiscard]] const std::string &name() const noexcept { return name_; }

    /// Leave the table where it is, or was never made: nothing is dropped.
    void forget() noexcept { database_.reset(); }

private:
    duckdb::weak_ptr<duckdb::DatabaseInstance> database_; ///< empty once forgotten
    std::string name_;
};

/// Drop the tables whose drop failed, each tried once more. Called without the
/// GIL and with no lock held.
void drop_pending();

} // namespace sq::feed
