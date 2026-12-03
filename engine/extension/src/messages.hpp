/// @file
/// How the extension's functions speak to the user: a refusal's message in
/// sqlearn's form, what failed then its Why: and Fix: lines (ADR 0046), and
/// the guard that turns a bug of sqlearn's own C++ into DuckDB's error, never
/// a crash (ADR 0065).
#pragma once

#include "core/error.hpp"

#include "duckdb/common/exception.hpp"

#include <cstdint>
#include <format>
#include <string>
#include <string_view>
#include <utility>

namespace sq::extension {

/// Return a message in sqlearn's form: what failed, then its Why: and Fix:
/// lines (ADR 0046).
/// @param function The function's name, which the message begins with.
/// @param what What failed, one sentence.
/// @param why Why it failed.
/// @param fix What the user can do about it.
/// @return The message.
inline std::string message(std::string_view function, std::string_view what, std::string_view why,
                           std::string_view fix) {
    return std::format("{}: {}\nWhy: {}\nFix: {}", function, what, why, fix);
}

/// Return `bytes` for a message, in decimal megabytes or gigabytes to one
/// place, rounded up or down: a need is never shown smaller than it is, nor
/// a limit larger.
/// @param bytes A size.
/// @param up Whether to round up.
/// @return As "84.0 MB" or "13.4 GB".
inline std::string shown_bytes(std::uint64_t bytes, bool up) {
    constexpr std::uint64_t mega = 1'000'000;
    constexpr std::uint64_t giga = 1'000'000'000;
    constexpr std::uint64_t places = 10;
    const auto unit = bytes >= giga ? giga : mega;
    const auto tenth = unit / places;
    const auto tenths = up ? (bytes / tenth) + (bytes % tenth != 0 ? 1 : 0) : bytes / tenth;
    return std::format("{}.{} {}", tenths / places, tenths % places, unit == giga ? "GB" : "MB");
}

/// Run `body`, turning an error of sqlearn's own C++ (a precondition of its
/// engine false) into DuckDB's InternalException, so that it reaches the user
/// as DuckDB's error and never as a crash. DuckDB's own exceptions pass
/// through. Only a bug in sqlearn reaches it, never the user's input, which
/// is refused before with DuckDB's InvalidInputException or
/// BinderException: DuckDB 2.0.1 invalidates the whole database on any
/// INTERNAL error (client_context_execution.cpp:125), so every later query
/// on it fails until it is opened again.
/// @param function The function's name, which the message begins with.
/// @param body What to run.
template <class Body> void guarded(std::string_view function, Body &&body) {
    try {
        std::forward<Body>(body)();
    } catch (const core::Error &e) {
        throw duckdb::InternalException(message(function, e.what(), e.why(), e.fix()));
    }
}

} // namespace sq::extension
