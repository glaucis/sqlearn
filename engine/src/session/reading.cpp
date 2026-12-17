/// @file
/// Reading what a string names: the choice of its key, and the key.
#include "core/error.hpp"
#include "session/facts.hpp"
#include "session/session.hpp"
#include "session/signs.hpp"
#include "session/sources.hpp"

#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/shared_ptr_ipp.hpp"
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"
#include "duckdb/transaction/transaction_context.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <format>
#include <functional>
#include <iterator>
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
    if (!sign) {
        return {};
    }
    if (table && resolved.bare) {
        // Filed by its connection's settings too, so two connections with
        // different settings do not replace each other's entry.
        return bare_source_of(resolved.named, *sign);
    }
    // A view, a table with a generated column, or any other query (a
    // relation's, E1): its sign counts every database, the connection's
    // temporary one among them, and it is filed by its text.
    return rebound_source_of(context, from, resolved, *sign);
}

/// A local file's part of a sign: every fact, its bytes' hash when its key
/// holds one, and a Parquet footer's rows and digest, the path
/// length-prefixed so no two files give one text.
/// @param stat The file's key.
/// @return The part.
std::string file_part(const FileStat &stat) {
    const auto &facts = stat.facts;
    const auto birth = facts.birth_ns ? std::to_string(*facts.birth_ns) : std::string("-");
    const auto footer = stat.footer ? std::format("{}:{}", stat.footer->rows, stat.footer->digest)
                                    : std::string("-");
    return std::format("file:{}:{}:{}:{}:{}:{}:{}:{}:{}:{}:{}", facts.path.size(), facts.path,
                       facts.size, facts.mtime_ns, facts.ctime_ns, birth, facts.identity,
                       facts.identity_high, facts.device, stat.bytes.value_or("-"), footer);
}

/// The parts the files a query reads add to its sign, read now (spec 4.5,
/// E1, by B1's rule): each file's key (`file_stat`), sorted.
/// @param con The connection.
/// @param files The files, as the bound plan names them.
/// @return The parts; `std::nullopt` in doubt: a file too fresh, or one
///         whose facts, bytes or footer cannot be read.
std::optional<std::vector<std::string>> file_parts(duckdb::Connection &con,
                                                   const std::vector<std::string> &files) {
    std::vector<std::string> parts;
    // Part 4's rule for a glob: a list over the memory's bound remembers none
    // of its files not fresh.
    const bool remember_old = files.size() <= FileMemory::kBound;
    try {
        for (const auto &file : files) {
            // DuckDB's text is UTF-8: a path made from a plain string would
            // read it in Windows' code page.
            auto stat = file_stat(
                con, std::filesystem::path(std::u8string(file.begin(), file.end())), remember_old);
            if (!stat) {
                return std::nullopt;
            }
            parts.push_back(file_part(*stat));
        }
    } catch (const core::UserError &) {
        return std::nullopt;
    }
    std::ranges::sort(parts);
    return parts;
}

/// Say whether the files a query reads are those its sign holds: the query
/// bound again, so a glob is expanded again, and each file's facts read
/// again. Read after the hash, as the settings are: a file added, removed or
/// written during the hash leaves the key unremembered.
/// @param con The connection.
/// @param from The query.
/// @param sign Its sign.
/// @return True when they are.
bool files_unchanged(duckdb::Connection &con, const std::string &from, const Sign &sign) {
    const auto again = resolve(*con.context, from);
    if (!again.doubts.empty()) {
        return false;
    }
    const auto now = file_parts(con, again.files);
    std::vector<std::string> held;
    std::ranges::copy_if(sign.parts, std::back_inserter(held),
                         [](const std::string &part) { return part.starts_with("file:"); });
    return now && *now == held;
}

/// A read's sign and filing, read before its data.
struct Signed {
    /// The query reading it: a table's resolved, qualified name (ruling 9),
    /// else the query given.
    std::string from;
    /// What `resolve` gave for it.
    Resolved resolved;
    /// Whether it reads one table by its name.
    bool table = false;
    /// Its sign; `std::nullopt` in doubt.
    std::optional<Sign> sign;
    /// Its filing; empty in doubt.
    std::string source;
};

/// Read a query's sign before its data: what it reads, as bound now, the
/// counts, settings and variables (`sign_of`), and each local file it reads
/// by its facts. Called outside any transaction of the user's.
/// @param con The connection.
/// @param from The query.
/// @return Its sign and filing.
Signed signed_read(duckdb::Connection &con, std::string from) {
    auto resolved = resolve(*con.context, from);
    auto sign = sign_of(*con.context, resolved);
    Signed read{.from = std::move(from),
                .resolved = std::move(resolved),
                .table = false,
                .sign = std::move(sign),
                .source = {}};
    if (read.sign && !read.resolved.files.empty()) {
        auto files = file_parts(con, read.resolved.files);
        if (files) {
            std::ranges::move(*files, std::back_inserter(read.sign->parts));
            std::ranges::sort(read.sign->parts);
        } else {
            read.sign.reset();
        }
    }
    // A table is hashed by its resolved, qualified name, which `from` becomes
    // for the reads after (ruling 9); a bare scan of it is filed by its
    // identity, a table with a generated column, a view or any other query
    // by its text, the connection and its settings and variables.
    read.table = read.resolved.kind == Kind::table && read.resolved.tables.size() == 1 &&
                 read.resolved.tables.front() == read.resolved.named;
    if (read.table) {
        read.from = qualified_sql(read.resolved);
    }
    read.source = filing(*con.context, read.from, read.resolved, read.table, read.sign);
    return read;
}

/// The key of a signed read: the remembered one when its sign is equal, else
/// its content's, remembered under the sign read before it when nothing in
/// doubt (spec 4.1, 4.2).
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
/// @param read Its sign, read before.
/// @return Its content's key.
ContentKey key_signed(duckdb::Connection &con, Signed &read) {
    if (read.sign) {
        if (auto key = signs().recall(read.source, *read.sign)) {
            return *std::move(key);
        }
    }
    if (before_hash_hook) {
        before_hash_hook();
    }
    auto key = content_key(con, read.from);
    if (after_hash_hook) {
        after_hash_hook();
    }
    // The counts are read once, before the data: they only go up, so a write
    // during the hash leaves a count the next read sees moved. A setting or a
    // variable can go back to an earlier value (another connection's SET
    // GLOBAL, then again), so a key hashed under a value changed meanwhile
    // could be filed under a sign that comes back: they are read again after
    // the hash, with the settings generation and version, and the key is
    // remembered only when none changed; so are the files a query reads, as a
    // file is (spec 4.3). A table's database must still be attached under the
    // name the hash read it by.
    if (read.sign && settings_unchanged(*con.context, *read.sign) &&
        variables_unchanged(*con.context, *read.sign) &&
        (!read.table || still_attached(*con.context, read.resolved)) &&
        (read.resolved.files.empty() || files_unchanged(con, read.from, *read.sign))) {
        signs().remember(read.source, *std::move(read.sign), key);
    }
    return key;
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
/// read before it, unless the sign is in doubt (`key_signed`).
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
    auto read = signed_read(con, std::move(from));
    auto key = key_signed(con, read);
    return {.key = std::move(key), .from = std::move(read.from)};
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

NamedData check_named(duckdb::Connection &con, Named kind, std::string_view text, bool is_path,
                      bool learning) {
    NamedData named;
    named.from = "SELECT * FROM " + from_sql(con, kind, text);
    if (kind == Named::table) {
        if (auto table = file_table(con, text)) {
            named.from = "SELECT * FROM " + table->sql_name;
            const auto read = must_read(con, named.from + " LIMIT 0",
                                        std::format("the table {}", table->qualified),
                                        "Check that the table still exists.");
            if (learning) {
                Schema schema;
                const auto &names = read->GetNames();
                const auto &types = read->GetTypes();
                for (std::size_t i = 0; i < names.size(); ++i) {
                    schema.emplace_back(names.at(i).GetIdentifierName(), types.at(i).ToString());
                }
                const auto counted = must_read(con, "SELECT count(*) FROM " + table->sql_name,
                                               std::format("the table {}", table->qualified),
                                               "Check that the table still exists.");
                const auto chunk = counted->Fetch();
                named.warning = notice_edit(*table, chunk->GetValue(0, 0).GetValue<std::int64_t>(),
                                            schema, storage(con, table->sql_name));
            }
            named.table = std::move(table);
        }
        return named;
    }
    if (kind == Named::remote_file) {
        return named;
    }
    try {
        check_files(con, text);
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
    return named;
}

NamedData key_named(duckdb::Connection &con, Named kind, std::string_view text, bool is_path,
                    bool learning) {
    NamedData named = check_named(con, kind, text, is_path, false);
    if (kind == Named::table) {
        if (named.table) {
            key_file_table(con, *named.table, named, learning);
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
    named.files = file_key(con, text);
    if (named.files.empty()) {
        // A regular file it matches has no facts (a name the system
        // refuses): keyed by its content, as a remote file.
        named.content = content_key(con, named.from);
    }
    return named;
}

std::optional<ContentKey> key_relation(duckdb::Connection &con, std::string_view sql) {
    if (!con.context->transaction.IsAutoCommit()) {
        return std::nullopt; // a transaction the user left open: in doubt
    }
    auto read = signed_read(con, std::string(sql));
    if (!read.sign) {
        // In doubt: nothing is read here, and the caller hashes the relation
        // as it always has.
        return std::nullopt;
    }
    return key_signed(con, read);
}

} // namespace sq::session
