/// @file
/// The memory budget (the old `_memory.py`): what a hand-over may hold, so a
/// fold never swaps. One budget for the process is shared by DuckDB and the
/// data handed to a model; DuckDB's share is its connection's `memory_limit`,
/// counted as at most half the budget, and the hand-over may use the rest. A
/// fetch whose estimated size is over that is refused before it is made. It
/// knows no DuckDB: every size is a number of bytes.
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <optional>
#include <span>
#include <string>
#include <string_view>

namespace sq::memory {

/// A `memory_limit` this large is DuckDB's "no limit" (it prints about 16
/// EiB).
inline constexpr std::uint64_t unlimited = 1ULL << 60U;

/// Return the machine's physical memory.
/// @return Bytes: `sysctl` `hw.memsize` on macOS, `GlobalMemoryStatusEx` on
///         Windows, on Linux the smaller of `sysconf`'s and cgroup v2's
///         `memory.max`.
[[nodiscard]] std::uint64_t physical();

/// Return the stack left to the calling thread: from here down to its
/// stack's lowest address (`pthread_get_stackaddr_np` on macOS,
/// `pthread_getattr_np` on Linux, `GetCurrentThreadStackLimits` on Windows).
/// What sqlearn hands DuckDB to bind is bound by recursion on this thread,
/// so a statement deeper than this stack can take is refused before it is
/// bound (`compose`'s depth check), never a crash.
/// @return Bytes left, or nothing when the place does not say.
[[nodiscard]] std::optional<std::size_t> stack_left();

/// Return the stack the calling thread has committed so far: on Windows its
/// stack's top less the base of its lowest committed pages, found by walking
/// its regions up from the stack's lowest address (`VirtualQuery`); the
/// pages are committed a guard page at a time as the thread first reaches
/// them, so this is the deepest the thread has reached; a measurement of a
/// level's cost (`tests/library/test_contract_chains.py`).
/// @return Bytes, or nothing on any other place.
[[nodiscard]] std::optional<std::size_t> stack_used();

/// Run `work` on a thread of a stack of `size` bytes, really that size on
/// every place, and return the deepest its stack went: on macOS and Linux a
/// stack of its own, painted before and read after; on Windows reserved, not
/// committed (`STACK_SIZE_PARAM_IS_A_RESERVATION`), and what it committed
/// (`stack_used`). A measurement for the tests (#132), and a thread whose
/// stack is the size asked. What `work` throws is thrown here.
/// @param size The stack's size, in bytes.
/// @param work The work.
/// @return Bytes, or nothing when no such thread could be made.
[[nodiscard]] std::optional<std::size_t> deepest_on_a_stack(std::size_t size,
                                                            const std::function<void()> &work);

/// Return a Linux machine's memory, less a container's limit.
/// @param machine Physical memory as `sysconf` gives it, in bytes.
/// @param cgroup_max The text of cgroup v2's `memory.max`, if it was read.
/// @return The smaller of the two; `"max"`, `"0"`, text that is not digits
///         and an unread file are no limit.
[[nodiscard]] std::uint64_t physical_linux(std::uint64_t machine,
                                           std::optional<std::string_view> cgroup_max);

/// Return the process's memory budget.
/// @param configured What `sq.set_config(memory=...)` holds, if anything.
/// @param physical Physical memory, in bytes.
/// @return `configured`, else 80% of `physical`.
[[nodiscard]] std::uint64_t budget(std::optional<std::uint64_t> configured, std::uint64_t physical);

/// Return what a hand-over may hold: the budget less DuckDB's share, which
/// counts as at most half the budget.
/// @param budget The memory budget, in bytes.
/// @param limit DuckDB's `memory_limit` on the connection, in bytes.
/// @return `budget - min(limit, budget / 2)`.
[[nodiscard]] std::uint64_t allowance(std::uint64_t budget, std::uint64_t limit);

/// Say whether a limit is over DuckDB's share of the budget, with 1% of
/// slack because a limit read back is rounded up a little.
/// @param limit DuckDB's `memory_limit`, in bytes.
/// @param budget The memory budget, in bytes.
/// @return True when `limit` is over half the budget by more than 1%.
[[nodiscard]] bool over_half(std::uint64_t limit, std::uint64_t budget);

/// Write the warning given once per process when a connection the user
/// passed has a limit over its share.
/// @param limit DuckDB's `memory_limit`, in bytes (`unlimited` or more for
///        none).
/// @param budget The memory budget, in bytes.
/// @return The old message, ending "This warning is given once per process."
[[nodiscard]] std::string over_half_warning(std::uint64_t limit, std::uint64_t budget);

/// Estimate the bytes a fetch holds at its peak, erring towards refusing:
/// each value counts twice (DuckDB's result and the form built from it); a
/// number is 8 bytes, a text value 64 plus its column's average length; a
/// masked form (numpy, the stream) adds a byte a value, NULL or not. A column
/// held `once` is the exception: the numpy matrix is written straight from
/// DuckDB's chunks, so its values are 8 bytes each, one copy, no mask.
/// @param rows The number of rows.
/// @param numbers The number of columns held as numbers, counted twice.
/// @param text_averages The average length of each column held as text.
/// @param masked Whether the form holds a mask.
/// @param once The number of columns held as numbers, counted once, no mask;
///        none unless said.
/// @return The estimate, rounded as the old Python rounded it (`rows * per_row +
///         0.999999`, truncated), the most a uint64_t holds when it is more; 0
///         for no column.
[[nodiscard]] std::uint64_t estimate(std::uint64_t rows, std::size_t numbers,
                                     std::span<const double> text_averages, bool masked,
                                     std::size_t once = 0);

/// Refuse a fetch that would not fit in memory: swapping is never the
/// fallback.
/// @param size The estimate, in bytes.
/// @param room The allowance, in bytes (0 when it is below zero).
/// @param budget The memory budget, in bytes, for the message.
/// @param user_connection Whether the user passed the connection, which
///        adds the fix of lowering its `memory_limit`.
/// @throws core::UserError When `size` is over `room`.
void check(std::uint64_t size, std::uint64_t room, std::uint64_t budget, bool user_connection);

/// Write a size in MB (powers of 1000), as the messages give it.
/// @param size Bytes.
/// @return For example `"1,234 MB"`.
[[nodiscard]] std::string megabytes(std::uint64_t size);

} // namespace sq::memory
