#include "session/signs.hpp"

#include "session/session.hpp"

#include <cstddef>
#include <mutex>
#include <optional>
#include <string>
#include <utility>

namespace sq::session {

namespace {

/// How many `SignBypass` guards are alive on this thread.
int &bypass_depth() noexcept {
    thread_local int depth = 0;
    return depth;
}

} // namespace

std::optional<ContentKey> SignMemory::recall(const std::string &source, const Sign &sign) {
    if (bypass_depth() > 0) {
        return std::nullopt;
    }
    const std::scoped_lock lock(mutex_);
    const auto found = entries_.find(source);
    if (found == entries_.end() || found->second.sign != sign) {
        return std::nullopt;
    }
    order_.splice(order_.begin(), order_, found->second.used);
    return found->second.key;
}

void SignMemory::remember(const std::string &source, Sign sign, ContentKey key) {
    if (bypass_depth() > 0) {
        return;
    }
    const std::scoped_lock lock(mutex_);
    const auto found = entries_.find(source);
    if (found != entries_.end()) {
        order_.splice(order_.begin(), order_, found->second.used);
        found->second.sign = std::move(sign);
        found->second.key = std::move(key);
        return;
    }
    order_.push_front(source);
    entries_.emplace(source, Entry{std::move(sign), std::move(key), order_.begin()});
    while (entries_.size() > kBound) {
        entries_.erase(order_.back());
        order_.pop_back();
    }
}

void SignMemory::forget_all() {
    const std::scoped_lock lock(mutex_);
    entries_.clear();
    order_.clear();
}

std::size_t SignMemory::size() const {
    const std::scoped_lock lock(mutex_);
    return entries_.size();
}

SignMemory &signs() {
    static SignMemory memory;
    return memory;
}

SignBypass::SignBypass() noexcept {
    ++bypass_depth();
}

SignBypass::~SignBypass() {
    --bypass_depth();
}

} // namespace sq::session
