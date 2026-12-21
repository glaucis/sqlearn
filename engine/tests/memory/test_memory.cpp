/// @file
/// The memory budget's rules (the old `_memory.py`): the budget, DuckDB's
/// share, the estimate of a fetch and the check before it.
#include "memory/memory.hpp"

#include "core/error.hpp"

#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <span>
#include <string>
#include <string_view> // IWYU pragma: keep

namespace {

using sq::memory::allowance;
using sq::memory::budget;
using sq::memory::check;
using sq::memory::estimate;
using sq::memory::megabytes;
using sq::memory::over_half;
using sq::memory::over_half_warning;
using sq::memory::physical;
using sq::memory::physical_linux;
using sq::memory::stack_left;
using sq::memory::unlimited;

constexpr std::uint64_t mega = 1'000'000;
constexpr std::uint64_t giga = 1'000 * mega;
constexpr double four = 4.0;

} // namespace

TEST_CASE("the budget is 80% of physical memory unless one is set", "[memory]") {
    CHECK(budget(std::nullopt, 10'000) == 8'000);
    CHECK(budget(4'000, 10'000) == 4'000);
}

TEST_CASE("a container's limit is the smaller", "[memory]") {
    CHECK(physical_linux(16 * giga, "8000000000") == 8 * giga);
    CHECK(physical_linux(16 * giga, "32000000000") == 16 * giga);
    CHECK(physical_linux(16 * giga, "max") == 16 * giga);
    CHECK(physical_linux(16 * giga, "0") == 16 * giga);
    CHECK(physical_linux(16 * giga, "lots") == 16 * giga);
    CHECK(physical_linux(16 * giga, std::nullopt) == 16 * giga);
    CHECK(physical_linux(16 * giga, "8000000000\n") == 8 * giga);
    // More digits than a uint64_t holds is more than any machine has: no limit.
    CHECK(physical_linux(16 * giga, "99999999999999999999") == 16 * giga);
    CHECK(physical_linux(16 * giga, "18446744073709551616") == 16 * giga);
    CHECK(physical_linux(16 * giga, "-1") == 16 * giga);
}

TEST_CASE("DuckDB's share counts as at most half", "[memory]") {
    CHECK(allowance(4 * giga, giga) == 3 * giga);
    CHECK(allowance(4 * giga, unlimited) == 2 * giga);
}

TEST_CASE("a limit over half the budget, with 1% of slack, is over half", "[memory]") {
    CHECK_FALSE(over_half(2 * giga, 4 * giga));
    CHECK_FALSE(over_half(2 * giga + 10'000'000, 4 * giga));
    CHECK(over_half(2 * giga + 30'000'000, 4 * giga));
    CHECK(over_half(unlimited, 4 * giga));
    // A budget of 0 has no share: any limit above 0 is over it.
    CHECK(over_half(1, 0));
    CHECK_FALSE(over_half(0, 0));
}

TEST_CASE("the warning names the limit, or none, and the fix", "[memory]") {
    const auto with = over_half_warning(3 * giga, 4 * giga);
    CHECK(with.starts_with("the DuckDB connection passed to sqlearn has a memory_limit of about "
                           "3,000 MB, while sqlearn counts DuckDB's share as half the memory "
                           "budget (2,000 MB of 4,000 MB)."));
    CHECK(with.find("SET memory_limit = '2000 MB' (or less)") != std::string::npos);
    CHECK(with.ends_with("This warning is given once per process."));
    CHECK(over_half_warning(unlimited, 4 * giga).find("has no memory_limit, while") !=
          std::string::npos);
}

TEST_CASE("a text value counts 64 bytes and its length", "[memory]") {
    CHECK(estimate(1, 1, {{four}}, false) == 152);
    CHECK(estimate(10, 2, {}, false) == 320);
    CHECK(estimate(1, 1, {{four}}, true) == 154);
    CHECK(estimate(5, 0, {}, true) == 0);
    CHECK(estimate(0, 3, {}, false) == 0);
}

TEST_CASE("a column held once is 8 bytes a value, with no copy and no mask", "[memory]") {
    CHECK(estimate(1000, 0, {}, true, 2) == 1000 * 2 * 8);
    CHECK(estimate(1000, 0, {}, false, 2) == 1000 * 2 * 8);
    // Beside a column counted twice with its mask: 8 + (16 + 1) a row.
    CHECK(estimate(1000, 1, {}, true, 1) == 1000 * (8 + 17));
    // Beside text: 8 once, and the text's 64 + 4 twice with its mask byte.
    CHECK(estimate(1, 0, {{four}}, true, 1) == 8 + 2 * (64 + 4) + 1);
    CHECK(estimate(0, 0, {}, true, 3) == 0);
    CHECK(estimate(5, 0, {}, true, 0) == 0);
}

TEST_CASE("an estimate past what a uint64_t holds is the most it holds", "[memory]") {
    constexpr auto most = std::numeric_limits<std::uint64_t>::max();
    CHECK(estimate(most, 3, {}, false) == most);
    CHECK(estimate(most, 0, {{four}}, true) == most);
    CHECK(estimate(1ULL << 62U, 1, {}, false) == most);
    // Just under the limit is not saturated.
    CHECK(estimate(1ULL << 59U, 1, {}, false) == (1ULL << 59U) * 16);
    CHECK(estimate(most, 0, {}, true, 1) == most);
}

TEST_CASE("sizes are written in megabytes of powers of 1000", "[memory]") {
    CHECK(megabytes(1'234'000'000) == "1,234 MB");
    CHECK(megabytes(999) == "0 MB");
    CHECK(megabytes(2 * mega) == "2 MB");
    CHECK(megabytes(1'500'000) == "2 MB");
    CHECK(megabytes(12'345'678'000'000) == "12,345,678 MB");
}

TEST_CASE("a fetch over the allowance is refused", "[memory]") {
    CHECK_NOTHROW(check(mega, mega, 4 * giga, false));
    try {
        check(2 * mega, mega, 4 * giga, false);
        FAIL("a fetch over the allowance must be refused");
    } catch (const sq::core::UserError &error) {
        const auto text = error.message();
        CHECK(text.starts_with("the data to hand to the model is about 2 MB and the memory it may "
                               "use is 1 MB"));
        CHECK(text.find("a larger budget (sq.set_config(memory=...), now 4,000 MB)") !=
              std::string::npos);
        CHECK(text.find("fewer columns") != std::string::npos);
        CHECK(text.find("smaller SET memory_limit") == std::string::npos);
    }
    try {
        check(2 * mega, mega, 4 * giga, true);
        FAIL("a fetch over the allowance must be refused");
    } catch (const sq::core::UserError &error) {
        CHECK(error.fix().find("a smaller SET memory_limit on the connection you passed") !=
              std::string::npos);
    }
}

TEST_CASE("physical memory is above zero on this place", "[memory]") {
    CHECK(physical() > 0);
}

namespace {

/// The bytes a large frame holds.
constexpr std::size_t large_frame = 65'536;

/// Return the stack left below a frame holding `large_frame` of its own.
#if defined(_MSC_VER) && !defined(__clang__)
__declspec(noinline)
#else
[[gnu::noinline]]
#endif
std::optional<std::size_t> left_below_a_large_frame() {
    std::array<volatile char, large_frame> held{};
    held.at(0) = 1;
    held.at(held.size() - 1) = held.at(0);
    return stack_left();
}

} // namespace

TEST_CASE("the stack left is known on a thread of a known stack, and less in a deeper frame",
          "[memory]") {
    // A thread of a stack of its own, as the measurements use.
    std::size_t here = 0;
    std::size_t deeper = 0;
    const auto reached = sq::memory::deepest_on_a_stack(std::size_t{1} << 20U, [&] {
        here = stack_left().value_or(0);
        deeper = left_below_a_large_frame().value_or(here);
    });
    REQUIRE(reached.has_value());
    CHECK(here > std::size_t{16} * 1024U);
    CHECK(here <= std::size_t{1} << 20U);
    // Less, by the frame's held bytes where the frame holds them (under
    // AddressSanitizer a local may live on a stack of its own).
    CHECK(deeper < here);
    CHECK(reached.value_or(0) > 0);
}
