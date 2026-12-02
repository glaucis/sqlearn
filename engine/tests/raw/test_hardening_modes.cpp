/// @file
/// The hardening benchmark's operations (engine/bench/hardening_ops.hpp),
/// compiled under libc++'s none, fast and extensive modes: each mode gives
/// the same answers, and a hardened one stops an index past the end. Built
/// only where the standard library is libc++ (engine/bench/CMakeLists.txt).
#include "hardening_ops.hpp"

#include <catch2/catch_test_macros.hpp>

#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#include <csignal>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <vector>

namespace {

namespace none = sq::bench::none;
namespace fast = sq::bench::fast;
namespace extensive = sq::bench::extensive;

/// The elements of each input: small, as the answers, not the time, are
/// under test.
constexpr std::size_t elements = 1'000;

/// What each value adds to its position: the values are halves, so every
/// sum of them is exact.
constexpr double half = 0.5;

/// The letters the text repeats.
constexpr std::size_t letters = 26;

/// The width of each slice of the text.
constexpr std::size_t slice_width = 7;

/// How long a child may run before SIGALRM ends it, in seconds.
constexpr unsigned child_seconds = 10;

/// What a child exits with when the call under test returned.
constexpr int returned = 3;

/// The inputs every mode reads alike.
struct Inputs {
    std::vector<double> values;               ///< 0.5, 1.5, ...
    std::vector<std::uint64_t> counts;        ///< 0, 1, 2, ...
    std::vector<std::size_t> positions;       ///< Every value's position, reversed.
    std::string text;                         ///< Letters, a to z, repeated.
    std::vector<std::optional<double>> holes; ///< Every third value missing.
};

/// Build the inputs.
/// @return Inputs of `elements` each.
Inputs inputs() {
    Inputs in;
    for (std::size_t i = 0; i < elements; ++i) {
        in.values.push_back(static_cast<double>(i) + half);
        in.counts.push_back(i);
        in.positions.push_back(elements - 1 - i);
        in.text.push_back(static_cast<char>('a' + (i % letters)));
        in.holes.push_back(i % 3 == 0 ? std::nullopt : std::optional<double>(in.values.back()));
    }
    return in;
}

/// Set `signo`'s action to the default, so Catch2's handler, inherited from
/// the parent, does not report the child's end as the parent's failure.
/// @param signo The signal.
void default_action(int signo) {
    struct sigaction action{};
    action.sa_handler = SIG_DFL;
    sigemptyset(&action.sa_mask);
    ::sigaction(signo, &action, nullptr);
}

/// Whether `body`, run in a forked child, ends it by a trap or an abort
/// before it returns: what libc++ does when a hardened check fails (a trap
/// in fast and extensive, an abort in debug). A child that hangs dies by
/// SIGALRM, which is not counted.
/// @param body What the child calls.
/// @return True when the child was ended by SIGTRAP, SIGILL or SIGABRT.
/// A fork or a wait that fails fails the test: neither answer would be one.
template <typename Body> bool stopped_in_child(Body body) {
    const pid_t pid = ::fork();
    REQUIRE(pid >= 0);
    if (pid == 0) {
        ::alarm(child_seconds);
        for (const int signo : {SIGTRAP, SIGILL, SIGABRT}) {
            default_action(signo);
        }
        body();
        ::_exit(returned);
    }
    int status = 0;
    REQUIRE(::waitpid(pid, &status, 0) == pid);
    if (!WIFSIGNALED(status)) {
        return false;
    }
    const int signo = WTERMSIG(status);
    return signo == SIGTRAP || signo == SIGILL || signo == SIGABRT;
}

} // namespace

TEST_CASE("a hardened mode stops an index past the end", "[hardening]") {
    const Inputs in = inputs();
    // The values are a span of all but the last element, and the last
    // position is the span's size: one past its end, still inside the
    // vector's memory. AddressSanitizer, in the dev flavour, sees no fault
    // there, so only the mode's own check can stop the read. The mode none
    // is not run on it, as its read breaks the span's precondition.
    const std::span<const double> values = std::span<const double>(in.values).first(elements - 1);
    // The positions without their first, elements - 1, so every one but the
    // last is inside the span.
    std::vector<std::size_t> past(in.positions.begin() + 1, in.positions.end());
    past.back() = values.size();
    const std::span<const std::size_t> positions(past);

    CHECK(stopped_in_child([&] { (void)fast::at_positions(values, positions); }));
    CHECK(stopped_in_child([&] { (void)extensive::at_positions(values, positions); }));

    const std::span<const std::uint64_t> counts =
        std::span<const std::uint64_t>(in.counts).first(elements - 1);
    CHECK(stopped_in_child([&] { (void)fast::gather_integers(counts, positions); }));
    CHECK(stopped_in_child([&] { (void)extensive::gather_integers(counts, positions); }));
}

TEST_CASE("a hardened mode lets every index inside the end pass", "[hardening]") {
    const Inputs in = inputs();
    const std::span<const double> values = std::span<const double>(in.values).first(elements - 1);
    // The positions without their first, elements - 1: every one inside.
    const std::span<const std::size_t> positions =
        std::span<const std::size_t>(in.positions).subspan(1);

    CHECK_FALSE(stopped_in_child([&] { (void)fast::at_positions(values, positions); }));
    CHECK_FALSE(stopped_in_child([&] { (void)extensive::at_positions(values, positions); }));

    const std::span<const std::uint64_t> counts =
        std::span<const std::uint64_t>(in.counts).first(elements - 1);
    CHECK_FALSE(stopped_in_child([&] { (void)fast::gather_integers(counts, positions); }));
    CHECK_FALSE(stopped_in_child([&] { (void)extensive::gather_integers(counts, positions); }));
}

TEST_CASE("every mode gives the same sums", "[hardening]") {
    const Inputs in = inputs();
    const std::span<const double> values(in.values);
    const std::span<const std::size_t> positions(in.positions);
    const std::span<const std::optional<double>> holes(in.holes);

    // The values are halves, so every sum is exact and the expected ones
    // are known: 0.5 + 1.5 + ... + 999.5 = 500,000.
    const double total = 500'000.0;
    CHECK(none::sum_indexed(in.values) == total);
    CHECK(fast::sum_indexed(in.values) == total);
    CHECK(extensive::sum_indexed(in.values) == total);

    CHECK(none::sum_span(values) == total);
    CHECK(fast::sum_span(values) == total);
    CHECK(extensive::sum_span(values) == total);

    CHECK(none::at_positions(values, positions) == total);
    CHECK(fast::at_positions(values, positions) == total);
    CHECK(extensive::at_positions(values, positions) == total);

    // 0 + 1 + ... + 999, in the positions' order.
    const std::span<const std::uint64_t> counts(in.counts);
    const std::uint64_t counted = 499'500;
    CHECK(none::gather_integers(counts, positions) == counted);
    CHECK(fast::gather_integers(counts, positions) == counted);
    CHECK(extensive::gather_integers(counts, positions) == counted);

    // 143 slices of 7 letters (the last of 6), each one's first and last
    // letter as bytes, summed: worked out apart from the code, in Python.
    const std::size_t sliced = 31'303;
    CHECK(none::view_slices(in.text, slice_width) == sliced);
    CHECK(fast::view_slices(in.text, slice_width) == sliced);
    CHECK(extensive::view_slices(in.text, slice_width) == sliced);

    // The total less the values at 0, 3, ..., 999: 334 of them, summing to
    // 3 * (0 + ... + 333) + 334 * 0.5 = 167,000.
    const double present = 333'000.0;
    CHECK(none::optional_values(holes) == present);
    CHECK(fast::optional_values(holes) == present);
    CHECK(extensive::optional_values(holes) == present);
}

TEST_CASE("a slice of no width counts nothing", "[hardening]") {
    const std::string text = "abc";
    CHECK(none::view_slices(text, 0) == 0);
    CHECK(fast::view_slices(text, 0) == 0);
    CHECK(extensive::view_slices(text, 0) == 0);
}
