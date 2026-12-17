/// @file
/// The write count (#115, spec 4.2): a commit hook that counts each attached
/// database's writing commits, so a table whose database's count has not moved
/// is known unwritten without reading it. The count only goes up; a
/// database's identity is never used again in the process.
#pragma once

#include "session/session.hpp"

// std::strong_ordering, the result of the defaulted <=>: include-what-you-use
// takes it from another header in some translation units.
#include <compare> // IWYU pragma: keep
#include <cstdint>
#include <optional>

// IWYU pragma: begin_keep
namespace duckdb {
class AttachedDatabase;
class ClientContext;
class DatabaseInstance;
} // namespace duckdb
// IWYU pragma: end_keep

namespace sq::session {

/// An attached database's identity, never used again in the process: sqlearn's
/// own id of the database instance (from a process-wide counter, given when the
/// hook is installed) and the attachment's `oid` (DuckDB's counter of one
/// instance, only incremented). No address and no name is part of it.
struct DatabaseId {
    std::uint64_t instance;
    std::uint64_t oid;
    auto operator<=>(const DatabaseId &) const = default;
};

/// A database's count of writing commits, read at one moment.
struct WriteCount {
    DatabaseId id;
    std::uint64_t count;
};

/// Install the write count on a database instance: an `ExtensionCallback`
/// puts the hook on each new connection, and it is put on each connection
/// already open. Each commit that wrote to an attached database adds one to
/// that database's count; a setting, a variable, a rollback or a failed
/// write adds nothing, nor does a read, but for one that calls `nextval`,
/// which writes its sequence and so moves the count (a needless hash, never
/// a stale key). A second call adds nothing.
/// @param db The database instance.
void install_write_count(duckdb::DatabaseInstance &db);

/// Read a database's write count; reads the count only, never the data.
/// @param context A connection of the instance `db` is attached to.
/// @param db The attached database.
/// @return Its identity and count (0 for a database never written since the
///         install); `std::nullopt` when the hook is not installed on the
///         context's instance.
[[nodiscard]] std::optional<WriteCount> write_count(duckdb::ClientContext &context,
                                                    const duckdb::AttachedDatabase &db);

/// The instance's settings generation (ruling 8): it only goes up, moved
/// by every statement that may set or reset a setting or a variable, in any
/// scope, on any connection of the instance, so a setting changed and
/// changed back during one read is seen. What it does not see: a setting or
/// variable changed without a statement (`DBConfig::SetOption`,
/// `ClientConfig::SetUserVariable` from C++) and changed back within one
/// hash; for an option set so, DuckDB's own settings version, also in each
/// sign, moves (ruling 12). A prepared statement's `Execute` runs a statement
/// again, its written copy or an `EXECUTE` (`PreparedStatement::Execute`),
/// prepared anew, so it moves the generation as one run through `Query`
/// does.
/// @param context A connection of the instance.
/// @return The generation; `std::nullopt` when the hook is not installed.
[[nodiscard]] std::optional<std::uint64_t> settings_generation(duckdb::ClientContext &context);

} // namespace sq::session
