/// @file
/// How the extension's functions speak to the user: a refusal's message in
/// sqlearn's form, what failed then its Why: and Fix: lines (ADR 0046), and
/// the guard that turns a bug of sqlearn's own C++ into DuckDB's error, never
/// a crash (ADR 0065).
#pragma once

#include "core/error.hpp"
#include "raw/blas.hpp"

#include "duckdb/common/exception.hpp"
#include "duckdb/common/exception/binder_exception.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/config.hpp"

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

/// Refuse at bind a call that more threads would run than the library takes
/// at once (raw::max_calling_threads): DuckDB's `threads`, each of which may
/// call it. OpenBLAS keeps a work buffer per calling thread and stops the
/// process past 1,024 (ADR 0065: no crash reaches the user). It changes
/// nothing itself (ADR 0046): the user sets the threads.
/// @param function The function's name, which the message begins with.
/// @param library What each thread calls, "BLAS" or "LAPACK", for the Why:.
/// @param context The client's context: its threads.
/// @throws duckdb::BinderException when threads passes the bound.
inline void require_threads(std::string_view function, std::string_view library,
                            duckdb::ClientContext &context) {
    const std::uint64_t threads = duckdb::DBConfig::GetConfig(context).options.maximum_threads;
    if (threads <= raw::max_calling_threads) {
        return;
    }
    throw duckdb::BinderException(message(
        function, std::format("threads is {}, more than {}", threads, raw::max_calling_threads),
        std::format("each thread that runs it calls {}, whose library keeps a work buffer per "
                    "calling thread and takes at most {} at once",
                    library, raw::max_calling_threads),
        std::format("SET threads to {} or fewer", raw::max_calling_threads)));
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
