/// @file
/// Reading what a string names: the choice of its key, and the key.
#include "core/error.hpp"
#include "session/session.hpp"
#include "session/signs.hpp"
#include "session/sources.hpp"

#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/transaction/transaction_context.hpp"

#include <format>
#include <functional>
// std::default_delete, the deleter of a query result: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace sq::session {

namespace {

/// Run a query that must work, for a string's reading.
/// @param con The connection.
/// @param sql The query.
/// @param what What it reads, for the message.
/// @param fix The fix.
/// @return Its result.
/// @throws core::UserError When DuckDB refuses it, with its reason.
duckdb::unique_ptr<duckdb::QueryResult> must_read(duckdb::Connection &con, const std::string &sql,
                                                  const std::string &what, const std::string &fix) {
    auto result = con.Query(sql);
    if (result->HasError()) {
        throw core::UserError(std::format("DuckDB cannot read {}.", what), result->GetError(), fix);
    }
    return result;
}

/// The tests' hook, run after the sign is read and before the hash.
thread_local std::function<void()>
    before_hash_hook; // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)

/// The tests' hook, run after the hash and before the settings are read again.
thread_local std::function<void()>
    after_hash_hook; // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)

/// The name a read is filed under, or none when it is in doubt.
/// @param context The connection.
/// @param from The query, a table's qualified.
/// @param resolved What `resolve` gave for it.
/// @param table Whether it reads one table by its name.
/// @param sign Its sign; reset when the read is not filed.
/// @return The filing; empty when `sign` was reset.
std::string filing(duckdb::ClientContext &context, const std::string &from,
                   const Resolved &resolved, bool table, std::optional<Sign> &sign) {
    if (table && resolved.bare && sign) {
        // Filed by its connection's settings too, so two connections with
        // different settings do not replace each other's entry.
        return bare_source_of(resolved.named, *sign);
    }
    if ((table || resolved.kind == Kind::view) && sign) {
        // A view, or a table with a generated column: its sign counts every
        // database, the connection's temporary one among them.
        return rebound_source_of(context, from, resolved, *sign);
    }
    sign.reset();
    return {};
}

/// A key and the query that reads its data from now on.
struct Keyed {
    /// The content's key.
    ContentKey key;
    /// The query: a table's resolved, qualified name (ruling 9), else the
    /// query given.
    std::string from;
};

/// Key a table or view by its sign when nobody wrote to it since its last
/// key, else by its content, remembering the content's key under the sign
/// read before it, unless the sign is in doubt (spec 4.1, 4.2).
///
/// The sign is read before the data, and DuckDB runs the commit hook after
/// `transaction->Commit()` has made a commit visible
/// (`TransactionContext::Commit`), so a key is never remembered under a count
/// older than its data. One window remains, recorded here as a property:
/// between another connection's commit becoming visible and its hook adding
/// one, a read may recall the key from before that commit. That writer's
/// `COMMIT` has not returned yet, so the read is ordered before a write still
/// in progress; once the `COMMIT` has returned, the count has moved and no
/// read recalls the old key.
/// @param con The connection.
/// @param from The query reading it.
/// @return Its content's key, and the query for the reads after.
Keyed key_by_sign(duckdb::Connection &con, std::string from) {
    if (!con.context->transaction.IsAutoCommit()) {
        // A transaction the user left open: in doubt, and nothing of sqlearn's
        // own runs in it beyond the hash today's read makes.
        auto key = content_key(con, from);
        return {.key = std::move(key), .from = std::move(from)};
    }
    const auto resolved = resolve(*con.context, from);
    auto sign = sign_of(*con.context, resolved);
    // A table is hashed by its resolved, qualified name, which `from` becomes
    // for the reads after (ruling 9); a bare scan of it is filed by its
    // identity, a table with a generated column or a view by its query, the
    // connection and its settings and variables; any other name is in doubt.
    const bool table = resolved.kind == Kind::table && resolved.tables.size() == 1 &&
                       resolved.tables.front() == resolved.named;
    if (table) {
        from = qualified_sql(resolved);
    }
    const auto source = filing(*con.context, from, resolved, table, sign);
    if (sign) {
        if (auto key = signs().recall(source, *sign)) {
            return {.key = *std::move(key), .from = std::move(from)};
        }
    }
    if (before_hash_hook) {
        before_hash_hook();
    }
    auto key = content_key(con, from);
    if (after_hash_hook) {
        after_hash_hook();
    }
    // The counts are read once, before the data: they only go up, so a write
    // during the hash leaves a count the next read sees moved. A setting or a
    // variable can go back to an earlier value (another connection's SET
    // GLOBAL, then again), so a key hashed under a value changed meanwhile
    // could be filed under a sign that comes back: they are read again after
    // the hash, with the settings generation and version, and the key is
    // remembered only when none changed. A table's database must still be
    // attached under the name the hash read it by.
    if (sign && settings_unchanged(*con.context, *sign) &&
        variables_unchanged(*con.context, *sign) &&
        (!table || still_attached(*con.context, resolved))) {
        signs().remember(source, *std::move(sign), key);
    }
    return {.key = std::move(key), .from = std::move(from)};
}

/// Key a base table of a database file by its content, as every table (its
/// block list is no key: DuckDB reuses block ids), and say when it changed in
/// place since sqlearn last learned from it.
/// @param con The connection.
/// @param table The table.
/// @param named Where its key goes.
/// @param learning Whether the read is for learning.
void key_file_table(duckdb::Connection &con, const FileTable &table, NamedData &named,
                    bool learning) {
    (void)must_read(con, named.from + " LIMIT 0", std::format("the table {}", table.qualified),
                    "Check that the table still exists.");
    auto keyed = key_by_sign(con, named.from);
    named.content = std::move(keyed.key);
    named.from = std::move(keyed.from);
    if (learning) {
        named.warning = notice_edit(table, named.content->rows, named.content->schema,
                                    storage(con, table.sql_name));
    }
}

} // namespace

void set_before_hash_hook(std::function<void()> hook) {
    before_hash_hook = std::move(hook);
}

void set_after_hash_hook(std::function<void()> hook) {
    after_hash_hook = std::move(hook);
}

NamedData key_named(duckdb::Connection &con, Named kind, std::string_view text, bool is_path,
                    bool learning) {
    NamedData named;
    named.from = "SELECT * FROM " + from_sql(con, kind, text);
    if (kind == Named::table) {
        if (auto table = file_table(con, text)) {
            named.from = "SELECT * FROM " + table->sql_name;
            key_file_table(con, *table, named, learning);
            named.table = std::move(table);
            return named;
        }
        auto keyed = key_by_sign(con, named.from);
        named.content = std::move(keyed.key);
        named.from = std::move(keyed.from);
        return named;
    }
    if (kind == Named::remote_file) {
        // No size and time without a request a file: the content is the key.
        named.content = content_key(con, named.from);
        return named;
    }
    try {
        named.files = file_key(con, text);
    } catch (const core::UserError &error) {
        // A string matching no file may have meant a table: the old message.
        if (is_path || !std::string_view(error.what()).starts_with("No file matches")) {
            throw;
        }
        throw core::UserError(
            std::format("'{}' is not a file or a table on the connection.", text),
            "No table or view of the connection has that name, and no file matches it as a path "
            "or glob.",
            "Check the name, path or glob; or pass a DuckDB relation or a data frame.");
    }
    (void)must_read(con, named.from + " LIMIT 0", std::format("'{}'", text),
                    "Pass a file in a format DuckDB reads (Parquet, CSV or JSON, or one an "
                    "extension you installed reads), named with its suffix.");
    if (named.files.empty()) {
        // A match has no facts that follow its data (not a regular file, a
        // name the system refuses): keyed by its content, as a remote file.
        named.content = content_key(con, named.from);
    }
    return named;
}

} // namespace sq::session
