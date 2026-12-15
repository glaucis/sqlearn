/// @file
/// Memory sizes as DuckDB reads them, and a connection's memory limit.
#include "session/session.hpp"

#include "core/expects.hpp"
#include "memory/memory.hpp"

#include "duckdb/common/optional_idx.hpp"
#include "duckdb/common/unique_ptr.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/config.hpp"
#include "duckdb/main/connection.hpp"
#include "duckdb/main/query_result.hpp"

#include <algorithm>
#include <cstdint>
#include <exception>
// std::default_delete, the deleter of a query result: include-what-you-use counts it
// used, misc-include-cleaner does not.
#include <memory> // IWYU pragma: keep
#include <string>

namespace sq::session {

namespace {

/// The refusal of a text that is not a size, in the old words.
core::UserError not_a_size(std::string_view text) {
    return {"'" + std::string(text) + "' is not a size.",
            "A memory size is a number of bytes or a number with a unit DuckDB reads.",
            "Pass bytes (8_000_000_000) or a string such as '8GB' or '512MiB' (KB, MB, GB, TB in "
            "powers of 1000; KiB, MiB, GiB, TiB in powers of 1024)."};
}

} // namespace

std::uint64_t parse_size(std::string_view text) {
    duckdb::optional_idx parsed;
    try {
        parsed = duckdb::DBConfig::ParseMemoryLimit(std::string(text));
    } catch (const std::exception &) {
        throw not_a_size(text);
    }
    // DuckDB reads a negative size, "none" and "null" as no limit; a size is
    // a number of bytes, so those are refused with 0.
    if (!parsed.IsValid() || parsed.GetIndex() == 0) {
        throw not_a_size(text);
    }
    return parsed.GetIndex();
}

std::uint64_t memory_limit(duckdb::ClientContext &context) {
    const auto held = duckdb::DBConfig::GetConfig(context).options.maximum_memory;
    return std::min<std::uint64_t>(held, memory::unlimited) == memory::unlimited ? memory::unlimited
                                                                                 : held;
}

void set_memory_limit(duckdb::Connection &con, std::uint64_t bytes) {
    SQ_EXPECTS(bytes > 0);
    const auto result = con.Query("SET memory_limit = '" + std::to_string(bytes) + "B'");
    if (result->HasError()) {
        throw core::UserError("DuckDB refused the memory limit.", result->GetError(),
                              "Pass a size DuckDB reads, such as '8GB'.");
    }
}

} // namespace sq::session
