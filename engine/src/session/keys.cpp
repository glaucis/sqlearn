/// @file
/// The data keys: the content hash, the keys of local files (by their facts,
/// and their bytes when too fresh), and the tables
/// of a database file with the memory that notices an edit in place.
#include "core/error.hpp"
#include "session/facts.hpp"
#include "session/internal.hpp"
#include "session/session.hpp"
#include "session/signs.hpp"

#include "duckdb/common/identifier.hpp" // IWYU pragma: keep
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"
#include "mbedtls/include/mbedtls_wrapper.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <format>
#include <fstream>
#include <functional>
// std::ios and std::streamsize: misc-include-cleaner counts it used,
// include-what-you-use takes them from <fstream>.
#include <ios> // IWYU pragma: keep
#include <map>
#include <mutex>
// std::default_delete, the deleter of a query result: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <optional>
// std::ratio, a duration's period: include-what-you-use counts it used,
// misc-include-cleaner does not.
#include <ratio> // IWYU pragma: keep
#include <stdexcept>
#include <string>
#include <string_view>
#include <system_error>
#include <tuple>
#include <utility>
#include <vector>

namespace sq::session {

using detail::Candidate;
using detail::candidates_of;
using detail::identifier;
using detail::literal;
using detail::run;
using detail::same_name;
using detail::shadowed;
using detail::split_name;

namespace {

/// The content hashes computed so far.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::uint64_t> full_read_count{0};

/// The files whose bytes were hashed so far.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::uint64_t> byte_read_count{0};

/// The Parquet footers read so far.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::uint64_t> footer_read_count{0};

/// The default margin of the "too fresh" rule, in nanoseconds.
constexpr std::int64_t kFreshMarginNs = std::chrono::nanoseconds(kFreshMargin).count();

/// The margin of the "too fresh" rule, which the tests alone change.
// NOLINTNEXTLINE(cppcoreguidelines-avoid-non-const-global-variables)
std::atomic<std::int64_t> fresh_margin_ns{kFreshMarginNs};

/// The sort of the memory of the last reads: a database file and a table.
using Place = std::pair<std::string, std::string>;
/// What a table had when it was last read.
using Seen = std::tuple<std::int64_t, Schema, Storage>;

/// The last read of each table, for `notice_edit`.
struct Memory {
    std::mutex lock;
    std::map<Place, Seen> last;
};

/// @return The process-wide memory of the last reads.
Memory &memory() {
    static Memory instance;
    return instance;
}

/// Say whether a storage holds edits or data not yet written.
/// @param s The storage.
/// @return True when a row group is edited or a segment unwritten.
bool pending(const Storage &s) {
    return !s.edited_groups.empty() || s.unwritten != 0;
}

/// What a column adds to its row's hash beside DuckDB's own.
enum class Hashing : std::uint8_t {
    plain, ///< Nothing: DuckDB's hash tells its values apart.
    sign,  ///< A float: the sign of a zero, which DuckDB's hash drops.
    bytes, ///< A VARCHAR: its bytes, which a collation's hash folds.
    text,  ///< Its text's bytes: DuckDB's hash folds some of its values.
};

/// Say what a column of this type adds to its row's hash, where DuckDB's
/// hash (duckdb/src/common/types/hash.cpp, vector_hash.cpp) gives two
/// different values one hash:
/// - an INTERVAL is the XOR of its three parts' hashes, and a 128-bit value
///   (HUGEINT, UHUGEINT, UUID, a DECIMAL past 18 digits) the XOR of its
///   halves': a permutation of the parts, or two equal halves, collide;
/// - a nested value: an empty and a NULL list (or map) hash alike, past the
///   first column both add nothing, and a struct of NULLs hashes as a NULL
///   struct; so every LIST, MAP, STRUCT, UNION and ARRAY adds its text, which
///   also writes the sign of a zero and every value inside as above;
/// - a VARCHAR hashes by its collation (under NOCASE 'A' as 'a'): it adds its
///   bytes, as every text here is added, by `encode`.
/// A float adds the sign of a zero, which its hash drops; every NaN stays one
/// value. Read by storage too, so a type of the user's own over one of these
/// is seen.
/// @param type The column's type.
/// @return What the column adds.
Hashing hashing_of(const duckdb::LogicalType &type) {
    const auto stored = type.InternalType();
    if (type.IsNested() || stored == duckdb::PhysicalType::INT128 ||
        stored == duckdb::PhysicalType::UINT128 || stored == duckdb::PhysicalType::INTERVAL) {
        return Hashing::text;
    }
    if (type.id() == duckdb::LogicalTypeId::VARCHAR) {
        return Hashing::bytes;
    }
    if (stored == duckdb::PhysicalType::FLOAT || stored == duckdb::PhysicalType::DOUBLE) {
        return Hashing::sign;
    }
    return Hashing::plain;
}

} // namespace

std::uint64_t full_reads() noexcept {
    return full_read_count.load();
}

ContentKey content_key(duckdb::Connection &con, std::string_view from_sql) {
    const std::string source(from_sql);
    ContentKey key{0, 0, {}};
    const auto described = run(con, "SELECT * FROM (" + source + ") AS t LIMIT 0", "the data");
    const auto &names = described->GetNames();
    const auto &types = described->GetTypes();
    for (std::size_t i = 0; i < names.size(); ++i) {
        key.schema.emplace_back(names.at(i).GetIdentifierName(), types.at(i).ToString());
    }
    // The columns are renamed by position, so a source with two columns of one
    // name still has names to refer to. Where DuckDB's `hash` gives different
    // values one hash (see `hashing_of`), a column adds the sign of its zeros,
    // its bytes or its text's bytes to the row's hash.
    std::string aliases;
    std::string extras;
    for (std::size_t i = 0; i < names.size(); ++i) {
        const auto column = "c" + std::to_string(i);
        if (i != 0) {
            aliases += ", ";
        }
        aliases += column;
        switch (hashing_of(types.at(i))) {
        case Hashing::sign:
            extras += std::format(", (t.{0} = 0 AND signbit(t.{0}))", column);
            break;
        case Hashing::bytes:
            extras += std::format(", encode(t.{})", column);
            break;
        case Hashing::text:
            extras += std::format(", encode(CAST(t.{} AS VARCHAR))", column);
            break;
        case Hashing::plain:
            break;
        }
    }
    const auto hashed = run(con,
                            std::format("SELECT count(*), coalesce(bit_xor(hash(t, rn{})), 0) FROM "
                                        "(SELECT *, row_number() OVER () AS rn FROM ({}) AS s({})) "
                                        "AS t",
                                        extras, source, aliases),
                            "the data");
    // One row, as an aggregate without a group by gives.
    const auto chunk = hashed->Fetch();
    key.rows = chunk->GetValue(0, 0).GetValue<std::int64_t>();
    key.hash = chunk->GetValue(1, 0).GetValue<std::uint64_t>();
    ++full_read_count;
    return key;
}

namespace {

/// The tests' hook, run after a file's bytes are hashed and before its facts
/// are read again.
thread_local std::function<void()>
    after_bytes_hook; // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)

/// How many bytes a file is hashed by at a time: the file is never held in
/// memory whole.
constexpr std::size_t kChunk = std::size_t{1} << 20U;

/// The error for a file whose bytes cannot be hashed.
/// @param facts Its facts, whose path is UTF-8 already: a name the system's
///        code page cannot spell (Windows) is shown as it is.
/// @param why What failed.
/// @return The error, which `file_key` turns into the whole input's content
///         hash.
core::UserError unhashable(const FileFacts &facts, std::string_view why) {
    return {std::format("The file '{}' cannot be read.", facts.path), std::string(why),
            "Check that the path names an existing file sqlearn may read."};
}

/// Hash a file's bytes, streamed in chunks through DuckDB's own SHA-256.
/// @param file The file.
/// @param facts Its facts, read just before.
/// @return The lowercase hex SHA-256 of its bytes.
/// @throws core::UserError When it cannot be opened or read whole (a read
///         ending before its size, as a lock or an error mid-stream leaves
///         it); no other exception leaves it.
std::string hash_bytes(const std::filesystem::path &file, const FileFacts &facts) {
    try {
        std::ifstream in(file, std::ios::binary);
        if (!in) {
            throw unhashable(facts, "It could not be opened.");
        }
        duckdb_mbedtls::MbedTlsWrapper::SHA256State state;
        std::string chunk(kChunk, '\0');
        std::uint64_t hashed = 0;
        while (in) {
            in.read(chunk.data(), static_cast<std::streamsize>(chunk.size()));
            const auto got = static_cast<std::size_t>(in.gcount());
            if (got == 0) {
                break;
            }
            if (got < chunk.size()) {
                chunk.resize(got);
            }
            state.AddString(chunk);
            hashed += got;
        }
        if (in.bad() || hashed != facts.size) {
            throw unhashable(facts, "Its bytes could not be read whole.");
        }
        ++byte_read_count;
        std::string hex(duckdb_mbedtls::MbedTlsWrapper::SHA256_HASH_LENGTH_TEXT, '\0');
        state.FinishHex(hex.data());
        return hex;
    } catch (const std::runtime_error &error) {
        // A stream's or the hash's own error (std::ios_base::failure and
        // std::system_error are runtime errors): unreadable, never a crash.
        throw unhashable(facts, error.what());
    }
}

/// Say whether a file's facts are too fresh to know it by alone.
/// @param facts Its facts.
/// @param now The moment sqlearn looks.
/// @return True when its modification or change time is within the margin of
///         `now`, or after it.
bool too_fresh(const FileFacts &facts, std::chrono::sys_time<std::chrono::nanoseconds> now) {
    const auto since =
        (now - std::chrono::nanoseconds(fresh_margin_ns.load())).time_since_epoch().count();
    return facts.mtime_ns > since || facts.ctime_ns > since;
}

/// Say whether DuckDB reads a path as Parquet: its suffix, as it decides for
/// `FROM '<path>'` (a `.gz` or `.zst` after it ignored, case ignored). The
/// path is a real path, so no `?` option follows it.
/// @param path The file's path.
/// @return True for `.parquet`.
bool is_parquet(const std::string &path) {
    std::string lower(path);
    // ASCII alone: DuckDB compares the suffix so, whatever the locale.
    std::ranges::transform(lower, lower.begin(), [](char c) {
        return c >= 'A' && c <= 'Z' ? static_cast<char>(c - 'A' + 'a') : c;
    });
    for (const std::string_view compression : {".gz", ".zst"}) {
        if (lower.ends_with(compression)) {
            lower.resize(lower.size() - compression.size());
            break;
        }
    }
    return lower.ends_with(".parquet");
}

/// Escape a path so DuckDB's glob takes it literally: each of `*`, `?` and
/// `[` is put in a bracket (`[*]`), which matches itself, and on POSIX a
/// backslash too (the glob's escape; on Windows it separates folders).
/// @param path A real path.
/// @return A pattern matching that path alone.
std::string escaped(const std::string &path) {
#ifdef _WIN32
    constexpr std::string_view special = "*?[";
#else
    constexpr std::string_view special = "*?[\\";
#endif
    std::string out;
    for (const char c : path) {
        if (special.contains(c)) {
            out += '[';
            out += c;
            out += ']';
        } else {
            out += c;
        }
    }
    return out;
}

/// The footer's text of one value: its length and text, or a mark for NULL.
/// @param value A footer column's value.
/// @param out The text so far.
void add_part(const duckdb::Value &value, std::string &out) {
    if (value.IsNull()) {
        out += "n;";
        return;
    }
    const auto text = value.ToString();
    out += std::to_string(text.size()) + ":" + text + ";";
}

/// Read a Parquet file's footer in one query, which DuckDB answers from the
/// file's end alone: for each row group its rows and bytes, and per column
/// the offset, path, minimum, maximum and null count. Never the data pages,
/// and not a byte read. The footer's text is hashed a chunk of rows at a
/// time, never held whole.
/// @param con The connection.
/// @param path The file's real path.
/// @return Its row count and its text's digest, equal for equal footers.
/// @throws core::UserError When DuckDB cannot read it as Parquet.
Footer parquet_footer(duckdb::Connection &con, const std::string &path) {
    // The query's columns: a row group's three, then a column's six.
    constexpr std::size_t kFirstColumnPart = 3;
    constexpr std::size_t kFooterColumns = 9;
    const auto stats = run(con,
                           "SELECT row_group_id, row_group_num_rows, row_group_bytes, column_id, "
                           "file_offset, path_in_schema, stats_min, stats_max, stats_null_count "
                           "FROM parquet_metadata(" +
                               literal(escaped(path)) + ") ORDER BY row_group_id, column_id",
                           "the footer");
    ++footer_read_count;
    duckdb_mbedtls::MbedTlsWrapper::SHA256State state;
    std::int64_t rows = 0;
    bool first = true;
    duckdb::Value group;
    while (const auto chunk = stats->Fetch()) {
        std::string body;
        for (std::size_t row = 0; row < chunk->size(); ++row) {
            if (const auto id = chunk->GetValue(0, row); first || id != group) {
                first = false;
                group = id;
                rows += chunk->GetValue(1, row).GetValue<std::int64_t>();
                body += 'G';
                add_part(id, body);
                add_part(chunk->GetValue(1, row), body);
                add_part(chunk->GetValue(2, row), body);
            }
            body += 'C';
            for (std::size_t col = kFirstColumnPart; col < kFooterColumns; ++col) {
                add_part(chunk->GetValue(col, row), body);
            }
        }
        state.AddString(body);
    }
    std::string hex(duckdb_mbedtls::MbedTlsWrapper::SHA256_HASH_LENGTH_TEXT, '\0');
    state.FinishHex(hex.data());
    return {.rows = rows, .digest = std::move(hex)};
}

/// Read a file's footer when DuckDB reads it as Parquet.
/// @param con The connection.
/// @param facts The file's facts.
/// @return Its footer, or nothing for any other file.
std::optional<Footer> footer_of(duckdb::Connection &con, const FileFacts &facts) {
    if (!is_parquet(facts.path)) {
        return std::nullopt;
    }
    return parquet_footer(con, facts.path);
}

/// Key one match whose facts were just read: by its facts, and its bytes'
/// hash when too fresh or learned so (the rule at `file_key`).
/// @param file The match.
/// @param facts Its facts, read just before.
/// @param fresh Whether they are too fresh.
/// @param remember_old Whether a match never learned fresh is remembered:
///        not for a glob of more matches than the memory holds, which would
///        only push every entry out, its own included, on every read.
/// @return Its key.
/// @throws core::UserError When its facts or bytes cannot be read.
FileStat key_known(duckdb::Connection &con, const std::filesystem::path &file, FileFacts facts,
                   bool fresh, bool remember_old) {
    const auto source = "file:" + facts.path;
    const auto memo = file_signs().recall(source, facts);
    if (!fresh && memo && !memo->fresh) {
        // Confirmed when no longer fresh, its facts unchanged since: no write
        // came after that hash without moving a fact.
        return {.facts = std::move(facts), .bytes = memo->bytes, .footer = memo->footer};
    }
    if (!fresh && !memo) {
        // Never learned fresh: its facts alone are its key, and its footer.
        // Both are remembered, so a later read recalls them with no footer
        // read, when its facts did not move during this one; a file nothing
        // was read of (not Parquet) needs no second look at its facts.
        auto footer = footer_of(con, facts);
        if (remember_old && (!footer || file_facts(file) == facts)) {
            file_signs().remember(
                source, facts, FileMemo{.bytes = std::nullopt, .fresh = false, .footer = footer});
        }
        return {.facts = std::move(facts), .bytes = std::nullopt, .footer = std::move(footer)};
    }
    // Too fresh now, or learned fresh and to be confirmed: hash its bytes,
    // and remember them only when its facts did not move during the read.
    // The footer is read after the facts, only when the key is computed.
    auto footer = footer_of(con, facts);
    auto bytes = hash_bytes(file, facts);
    if (after_bytes_hook) {
        after_bytes_hook();
    }
    if (file_facts(file) == facts) {
        file_signs().remember(source, facts,
                              FileMemo{.bytes = bytes, .fresh = fresh, .footer = footer});
    }
    return {.facts = std::move(facts), .bytes = std::move(bytes), .footer = std::move(footer)};
}

/// Key one match: by its facts, and its bytes' hash when too fresh or learned
/// so (the rule at `file_key`).
/// @param file The match.
/// @param now The moment sqlearn looks.
/// @param remember_old As `key_known`.
/// @return Its key.
/// @throws core::UserError When its facts or bytes cannot be read.
FileStat key_one(duckdb::Connection &con, const std::filesystem::path &file,
                 std::chrono::sys_time<std::chrono::nanoseconds> now, bool remember_old) {
    auto facts = file_facts(file);
    const bool fresh = too_fresh(facts, now);
    return key_known(con, file, std::move(facts), fresh, remember_old);
}

} // namespace

std::uint64_t footer_reads() noexcept {
    return footer_read_count.load();
}

std::uint64_t byte_reads() noexcept {
    return byte_read_count.load();
}

void set_fresh_margin(std::chrono::nanoseconds margin) noexcept {
    fresh_margin_ns.store(margin.count());
}

void set_after_bytes_hook(std::function<void()> hook) {
    after_bytes_hook = std::move(hook);
}

namespace {

/// Return the paths a glob matches, sorted, as DuckDB's glob gives them.
/// @param con The connection.
/// @param pattern The path or glob.
/// @return The matches.
std::vector<std::filesystem::path> matches_of(duckdb::Connection &con, std::string_view pattern) {
    const auto found =
        run(con, "SELECT file FROM glob(" + literal(pattern) + ") ORDER BY file", "the files");
    std::vector<std::filesystem::path> matches;
    while (const auto chunk = found->Fetch()) {
        for (std::size_t row = 0; row < chunk->size(); ++row) {
            // DuckDB's text is UTF-8: a path made from a plain string would
            // read it in Windows' code page.
            const auto text = chunk->GetValue(0, row).ToString();
            matches.emplace_back(std::u8string(text.begin(), text.end()));
        }
    }
    return matches;
}

/// Return the refusal of a path or glob that matches no file.
/// @param pattern The path or glob.
/// @return The error.
core::UserError no_file(std::string_view pattern) {
    return {std::format("No file matches '{}'.", pattern),
            "The path or glob names no file that exists.",
            "Check the path or glob; it must point at existing .parquet, .csv or .json files."};
}

} // namespace

void check_files(duckdb::Connection &con, std::string_view pattern) {
    for (const auto &match : matches_of(con, pattern)) {
        std::error_code ec;
        const auto status = std::filesystem::status(match, ec);
        // A folder, FIFO, device or socket matches nothing; anything else,
        // one whose status cannot be read included, is a file to read.
        if (ec || !std::filesystem::exists(status) || std::filesystem::is_regular_file(status)) {
            return;
        }
    }
    throw no_file(pattern);
}

std::vector<FileStat> file_key(duckdb::Connection &con, std::string_view pattern,
                               std::chrono::sys_time<std::chrono::nanoseconds> now) {
    const auto matches = matches_of(con, pattern);
    const bool remember_old = matches.size() <= FileMemory::kBound;
    std::vector<FileStat> stats;
    bool unknown = false;
    for (const auto &match : matches) {
        try {
            stats.push_back(key_one(con, match, now, remember_old));
        } catch (const core::UserError &) {
            std::error_code ec;
            const auto status = std::filesystem::status(match, ec);
            if (!ec && std::filesystem::exists(status) &&
                !std::filesystem::is_regular_file(status)) {
                // A folder, FIFO, device or socket is no file: it matches
                // nothing, so DuckDB never opens it (a FIFO with no writer
                // would block the read).
                continue;
            }
            // A regular file whose facts or bytes cannot be read (a name the
            // system refuses, no permission), or one gone since the glob: no
            // key follows this match's data. The whole input is then hashed,
            // so its key is one kind, never some matches by their facts and
            // others by their content.
            unknown = true;
        }
    }
    if (stats.empty() && !unknown) {
        throw no_file(pattern);
    }
    if (unknown) {
        return {};
    }
    return stats;
}

std::optional<FileStat> file_stat(duckdb::Connection &con, const std::filesystem::path &file,
                                  bool remember_old,
                                  std::chrono::sys_time<std::chrono::nanoseconds> now) {
    auto facts = file_facts(file);
    if (too_fresh(facts, now)) {
        // Its bytes' hash would key it, but the query reading it is hashed
        // whole instead: nothing of it is remembered.
        return std::nullopt;
    }
    return key_known(con, file, std::move(facts), false, remember_old);
}

namespace {

/// The outcome of looking in one place.
enum class Lookup : std::uint8_t { absent, in_memory, found };

/// Look for a base table in one place.
/// @param con The connection.
/// @param where The place.
/// @param table Set when found.
/// @return Whether it is absent, in an in-memory database or found.
Lookup look_in(duckdb::Connection &con, const Candidate &where, FileTable &table) {
    const auto &[d, s, t] = where;
    std::string sql = "SELECT d.path, t.database_name, t.schema_name, t.table_name FROM ";
    sql += "duckdb_tables() AS t JOIN duckdb_databases() AS d ON t.database_name = ";
    sql += "d.database_name WHERE " + same_name("t.database_name", d) + " AND ";
    sql += same_name("t.schema_name", s) + " AND " + same_name("t.table_name", t);
    sql += " AND NOT t.temporary";
    const auto found = run(con, sql, "the tables");
    const auto chunk = found->Fetch();
    if (!chunk || chunk->size() == 0) {
        return Lookup::absent;
    }
    const auto path = chunk->GetValue(0, 0);
    if (path.IsNull()) {
        return Lookup::in_memory;
    }
    const std::string schema_name = chunk->GetValue(2, 0).ToString();
    const std::string table_name = chunk->GetValue(3, 0).ToString();
    std::error_code ec;
    auto real = std::filesystem::canonical(path.ToString(), ec);
    if (ec) {
        real = path.ToString();
    }
    table.file = real.string();
    table.qualified = schema_name + "." + table_name;
    table.sql_name = identifier(chunk->GetValue(1, 0).ToString());
    table.sql_name += "." + identifier(schema_name);
    table.sql_name += "." + identifier(table_name);
    return Lookup::found;
}

} // namespace

std::optional<FileTable> file_table(duckdb::Connection &con, std::string_view name) {
    const auto parts = split_name(name);
    if (!parts) {
        return std::nullopt;
    }
    if (parts->size() == 1 && shadowed(con, parts->at(0))) {
        return std::nullopt; // a temporary table shadows the database's
    }
    FileTable table;
    for (const auto &candidate : candidates_of(con, *parts)) {
        switch (look_in(con, candidate, table)) {
        case Lookup::found:
            return table;
        case Lookup::in_memory:
            return std::nullopt;
        case Lookup::absent:
            break;
        }
    }
    return std::nullopt;
}

Storage storage(duckdb::Connection &con, std::string_view sql_name) {
    const auto result =
        run(con,
            "SELECT coalesce(list(DISTINCT block_id ORDER BY block_id) FILTER (WHERE persistent), "
            "[]::BIGINT[]), coalesce(list(DISTINCT row_group_id ORDER BY row_group_id) FILTER "
            "(WHERE has_updates), []::BIGINT[]), count(*) FILTER (WHERE NOT persistent) FROM "
            "pragma_storage_info(" +
                literal(sql_name) + ")",
            "the table's storage");
    const auto chunk = result->Fetch();
    Storage out{{}, {}, 0};
    for (const auto &child : duckdb::ListValue::GetChildren(chunk->GetValue(0, 0))) {
        out.blocks.push_back(child.GetValue<std::int64_t>());
    }
    for (const auto &child : duckdb::ListValue::GetChildren(chunk->GetValue(1, 0))) {
        out.edited_groups.push_back(child.GetValue<std::int64_t>());
    }
    out.unwritten = chunk->GetValue(2, 0).GetValue<std::int64_t>();
    return out;
}

std::optional<std::string> notice_edit(const FileTable &table, std::int64_t rows,
                                       const Schema &schema, const Storage &storage) {
    auto &mem = memory();
    std::optional<Seen> before;
    {
        const std::scoped_lock guard(mem.lock);
        const Place place{table.file, table.qualified};
        if (const auto it = mem.last.find(place); it != mem.last.end()) {
            before = it->second;
        }
        mem.last.insert_or_assign(place, Seen{rows, schema, storage});
    }
    if (!before || std::get<0>(*before) != rows || std::get<1>(*before) != schema ||
        std::get<2>(*before) == storage) {
        return std::nullopt;
    }
    if (pending(std::get<2>(*before)) && !pending(storage)) {
        return std::nullopt;
    }
    return std::format(
        "the table {} in {} changed since sqlearn last learned from it; what was learned or "
        "prepared from it before is not reused. Why: its storage differs from what was read "
        "then, so its values may differ though its rows and columns do not. Fix: nothing to do; "
        "to have every edit seen, run CHECKPOINT after editing the table.",
        table.qualified, std::filesystem::path(table.file).filename().string());
}

} // namespace sq::session
