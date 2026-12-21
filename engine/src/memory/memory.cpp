#include "memory/memory.hpp"

#include "core/error.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <format>
#include <limits>
#include <numeric>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>

namespace sq::memory {

namespace {

// Bytes a number holds in every form; a text value holds kText plus its length.
constexpr double kNumber = 8.0;
constexpr double kText = 64.0;
// A fetch's peak holds two copies (DuckDB's result and the form built from it).
constexpr double kCopies = 2.0;
// The default budget is 8/10 of physical memory.
constexpr std::uint64_t kTenths = 10;
constexpr std::uint64_t kEightTenths = 8;
// A limit read back is rounded up a little: 1% of slack.
constexpr double kSlack = 1.01;
// A fetch's estimate is rounded up.
constexpr double kRoundUp = 0.999999;
constexpr std::size_t kGroup = 3;
// 2^64, the first double no uint64_t holds.
constexpr double kPastUint64 = 0x1p64;

} // namespace

std::uint64_t physical_linux(std::uint64_t machine, std::optional<std::string_view> cgroup_max) {
    if (!cgroup_max) {
        return machine;
    }
    std::string_view text = *cgroup_max;
    const auto blank = [](char c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r'; };
    while (!text.empty() && blank(text.front())) {
        text.remove_prefix(1);
    }
    while (!text.empty() && blank(text.back())) {
        text.remove_suffix(1);
    }
    if (text.empty() || !std::ranges::all_of(text, [](char c) { return c >= '0' && c <= '9'; })) {
        return machine;
    }
    std::uint64_t limit = 0;
    for (const char digit : text) {
        const auto value = static_cast<std::uint64_t>(digit - '0');
        if (limit > (std::numeric_limits<std::uint64_t>::max() - value) / kTenths) {
            return machine; // more than any machine has: no limit
        }
        limit = limit * kTenths + value;
    }
    return limit > 0 ? std::min(machine, limit) : machine;
}

std::uint64_t budget(std::optional<std::uint64_t> configured, std::uint64_t physical) {
    return configured
               ? *configured
               : physical / kTenths * kEightTenths + physical % kTenths * kEightTenths / kTenths;
}

std::uint64_t allowance(std::uint64_t budget, std::uint64_t limit) {
    return budget - std::min(limit, budget / 2);
}

bool over_half(std::uint64_t limit, std::uint64_t budget) {
    const std::uint64_t half = budget / 2;
    return static_cast<double>(limit) > static_cast<double>(half) * kSlack;
}

std::string megabytes(std::uint64_t size) {
    const auto digits = std::format("{:.0f}", static_cast<double>(size) / 1e6);
    std::string grouped;
    for (std::size_t i = 0; i < digits.size(); ++i) {
        if (i > 0 && (digits.size() - i) % kGroup == 0) {
            grouped += ',';
        }
        grouped += digits.at(i);
    }
    return grouped + " MB";
}

std::string over_half_warning(std::uint64_t limit, std::uint64_t budget) {
    const auto stated = limit >= unlimited
                            ? std::string("no memory_limit")
                            : std::format("a memory_limit of about {}", megabytes(limit));
    const auto half = megabytes(budget / 2);
    auto plain = half;
    std::erase(plain, ',');
    return std::format(
        "the DuckDB connection passed to sqlearn has {}, while sqlearn counts DuckDB's share as "
        "half the memory budget ({} of {}). DuckDB and the data handed to a model together may "
        "then use more memory than the budget, and swap. Fix: SET memory_limit = '{}' (or less) "
        "on that connection, or give a larger budget with sq.set_config(memory=...). This warning "
        "is given once per process.",
        stated, half, megabytes(budget), plain);
}

std::uint64_t estimate(std::uint64_t rows, std::size_t numbers,
                       std::span<const double> text_averages, bool masked, std::size_t once) {
    if (numbers == 0 && text_averages.empty() && once == 0) {
        return 0;
    }
    double per_row = kNumber * static_cast<double>(numbers);
    per_row += std::accumulate(text_averages.begin(), text_averages.end(), 0.0,
                               [](double sum, double average) { return sum + kText + average; });
    per_row *= kCopies;
    if (masked) {
        per_row += static_cast<double>(numbers + text_averages.size());
    }
    per_row += kNumber * static_cast<double>(once);
    // The old Python's `int(rows * per_row + 0.999999)`, kept as it rounded, but
    // saturated: a double at or past 2^64 (or NaN) is no uint64_t.
    const double size = static_cast<double>(rows) * per_row + kRoundUp;
    if (!(size < kPastUint64)) {
        return std::numeric_limits<std::uint64_t>::max();
    }
    return static_cast<std::uint64_t>(size);
}

void check(std::uint64_t size, std::uint64_t room, std::uint64_t budget, bool user_connection) {
    if (size <= room) {
        return;
    }
    std::string fix =
        "feed=\"stream\" on a model with partial_fit, which holds one batch at a time; or a larger "
        "budget (sq.set_config(memory=...), now " +
        megabytes(budget) + "); or fewer columns";
    if (user_connection) {
        fix += "; or a smaller SET memory_limit on the connection you passed, which DuckDB's share "
               "is read from";
    }
    fix += '.';
    throw core::UserError(std::format("the data to hand to the model is about {} and the memory it "
                                      "may use is {}.",
                                      megabytes(size), megabytes(room)),
                          "loading it would swap, which sqlearn never does.", std::move(fix));
}

} // namespace sq::memory
