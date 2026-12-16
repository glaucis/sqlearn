/// @file
/// The memory of signs (#115, spec 4.2): a bounded, process-wide map from a
/// source to the sign it had and the data key computed for it, so a later read
/// whose sign is equal gives the remembered key without hashing the data. It
/// holds signs and keys only: no data and no reference to a user's object.
#pragma once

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

/// The memory: at most `kBound` sources, the least recently used forgotten
/// first. Every member is safe to call from any thread.
class SignMemory {
public:
    /// The most sources it holds.
    static constexpr std::size_t kBound = 4096;

    /// Look a source up.
    /// @param source The source's name (its filing).
    /// @param sign The sign it shows now.
    /// @return The remembered key when the remembered sign equals `sign`, and
    ///         the entry counts as used; `std::nullopt` otherwise, and always
    ///         under a `SignBypass` on this thread.
    [[nodiscard]] std::optional<ContentKey> recall(const std::string &source, const Sign &sign);

    /// Remember the key computed for a source under its sign, replacing the
    /// source's earlier entry; the least recently used source is forgotten
    /// when the bound is passed. Does nothing under a `SignBypass` on this
    /// thread.
    void remember(const std::string &source, Sign sign, ContentKey key);

    /// Forget every entry.
    void forget_all();

    /// @return The number of sources remembered.
    [[nodiscard]] std::size_t size() const;

private:
    struct Entry {
        Sign sign;
        ContentKey key;
        std::list<std::string>::iterator used;
    };
    mutable std::mutex mutex_;
    std::map<std::string, Entry> entries_;
    /// Most recently used first.
    std::list<std::string> order_;
};

/// The process's one memory.
[[nodiscard]] SignMemory &signs();

/// While one is alive on a thread, the memory neither recalls nor remembers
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
