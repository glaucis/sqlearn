/// @file
/// The leak check's canary (tests/msvc/leak_check.cpp): one test that drops
/// a heap block's last pointer. Its CTest test passes only when the check
/// failed the program with its report (canary/expect_finding.cmake).
#include <catch2/catch_test_macros.hpp>

#include <cstdlib>

namespace {
/// The block's one pointer, volatile so the allocation is not optimised away.
void *volatile kept = nullptr;
} // namespace

TEST_CASE("a block whose last pointer is dropped", "[canary]") {
    // NOLINTNEXTLINE(cppcoreguidelines-no-malloc,cppcoreguidelines-owning-memory): the leak under
    // test
    kept = std::malloc(64);
    kept = nullptr;
    CHECK(kept == nullptr);
}
