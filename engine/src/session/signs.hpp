/// @file
/// The memory of signs (#115, spec 4.2): a bounded, process-wide map from a
/// source to the sign it had and the data key computed for it, so a later read
/// whose sign is equal gives the remembered key without hashing the data. It
/// holds signs and keys only: no data and no reference to a user's object.
/// Two such memories, of `kBound` entries each: one of tables and views,
/// whose sign is a `Sign` and whose key a `ContentKey`; one of local files
/// (spec 4.3), whose sign is the file's facts and whose key its bytes' hash
/// when it was learned too fresh, and its Parquet footer.
#pragma once

#include "session/facts.hpp"
#include "session/session.hpp"

#include <cstddef>
#include <list>
#include <map>
#include <mutex>
#include <optional>
#include <string>
#include <vector>

namespace sq::session {

/// What a source showed before its data was read, as comparable text parts,
/// each one fact (`"db:<instance>:<oid>:<count>"`, `"setting:<name>=<value>"`,
/// ...), sorted. Two signs are equal when every part is.
struct Sign {
    std::vector<std::string> parts;
    auto operator<=>(const Sign &) const = default;
};

/// What the memory of files keeps of a file, under its facts: its bytes'
/// hash when it was learned too fresh (none for a file not fresh when first
/// read, which its facts alone key), whether the facts were still too fresh
/// when it was remembered (then the bytes are hashed once more before the
/// entry is trusted), and its Parquet footer.
struct FileMemo {
    /// The lowercase hex SHA-256 of its bytes, or nothing for a file never
    /// learned fresh, which its facts alone key.
    std::optional<std::string> bytes;
    /// Whether its facts were too fresh when remembered. True by default,
    /// the safe side: a fresh entry is hashed again before it is trusted.
    bool fresh{true};
    /// Its Parquet footer's row count and digest, when DuckDB reads it as
    /// Parquet.
    std::optional<Footer> footer{};
    auto operator<=>(const FileMemo &) const = default;
};

/// A memory: at most `kBound` sources, the least recently used forgotten
/// first. Every member is safe to call from any thread.
/// @tparam S What a source shows before its data is read.
/// @tparam K What was computed for it under that sign.
template <class S, class K> class Memory {
public:
    /// The most sources it holds.
    static constexpr std::size_t kBound = 4096;

    /// Look a source up.
    /// @param source The source's name (its filing).
    /// @param sign The sign it shows now.
    /// @return The remembered key when the remembered sign equals `sign`, and
    ///         the entry counts as used; `std::nullopt` otherwise, and always
    ///         under a `SignBypass` on this thread.
    [[nodiscard]] std::optional<K> recall(const std::string &source, const S &sign);

    /// Remember the key computed for a source under its sign, replacing the
    /// source's earlier entry; the least recently used source is forgotten
    /// when the bound is passed. Does nothing under a `SignBypass` on this
    /// thread.
    void remember(const std::string &source, S sign, K key);

    /// Forget every entry.
    void forget_all();

    /// @return The number of sources remembered.
    [[nodiscard]] std::size_t size() const;

private:
    struct Entry {
        S sign;
        K key;
        std::list<std::string>::iterator used;
    };
    mutable std::mutex mutex_;
    std::map<std::string, Entry> entries_;
    /// Most recently used first.
    std::list<std::string> order_;
};

/// The memory of tables and views.
using SignMemory = Memory<Sign, ContentKey>;
/// The memory of local files, filed by `"file:"` and the file's real path.
using FileMemory = Memory<FileFacts, FileMemo>;

// Both are compiled once, in signs.cpp.
extern template class Memory<Sign, ContentKey>;
extern template class Memory<FileFacts, FileMemo>;

/// The process's one memory of tables and views.
[[nodiscard]] SignMemory &signs();

/// The process's one memory of files.
[[nodiscard]] FileMemory &file_signs();

/// Forget every entry of both memories.
void forget_all_signs();

/// While one is alive on a thread, neither memory recalls nor remembers
/// there, and keeps its entries as they were: the oracle's way to a full read.
class SignBypass {
public:
    SignBypass() noexcept;
    ~SignBypass();
    SignBypass(const SignBypass &) = delete;
    SignBypass &operator=(const SignBypass &) = delete;
    SignBypass(SignBypass &&) = delete;
    SignBypass &operator=(SignBypass &&) = delete;
};

} // namespace sq::session
