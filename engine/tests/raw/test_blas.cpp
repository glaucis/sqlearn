/// @file
/// The raw layer's BLAS calls: each adds to its output what its contract
/// says, on numbers small enough that every product and sum is exact, and
/// leaves the lower triangle it does not own as it was.
#include "core/error.hpp"
#include "raw/blas.hpp"

#define ACCELERATE_NEW_LAPACK
#include <Accelerate/Accelerate.h> // IWYU pragma: keep (the framework, its parts in vecLib)

#include <catch2/catch_test_macros.hpp>

#include <array>
#include <span>
#include <thread>

namespace {

/// Return the matrix every case adds to, column-major: c(0, 0) = 1,
/// c(1, 0) = −9 in the lower triangle, which must be left as it is,
/// c(0, 1) = 2 and c(1, 1) = 3. A function, not a global: TypeSanitizer
/// takes a read of a global std::array's element for an aliasing violation.
/// @return The matrix.
constexpr std::array<double, 4> start() {
    constexpr std::array<double, 4> matrix{1, -9, 2, 3};
    return matrix;
}

/// Return the vector gemv_transposed adds to.
/// @return The vector.
constexpr std::array<double, 2> start_out() {
    constexpr std::array<double, 2> vector{10, 20};
    return vector;
}

/// Rows {1, 4}, {2, 5}, {3, 6}, column-major: the columns {1, 2, 3} and
/// {4, 5, 6}, whose cross-products are 14, 32 and 77.
constexpr std::array<double, 6> block{1, 2, 3, 4, 5, 6};

} // namespace

TEST_CASE("syrk_upper adds a block's cross-products to the upper triangle", "[raw]") {
    constexpr std::array<double, 4> want{1 + 14, -9, 2 + 32, 3 + 77};
    auto c = start();
    sq::raw::syrk_upper(block, 3, 2, c);
    CHECK(c == want);
}

TEST_CASE("rank_one_upper adds alpha x x^T to the upper triangle", "[raw]") {
    // 2 x xᵀ of x = {1, 3}: 2, 6 and 18.
    constexpr std::array<double, 2> x{1, 3};
    constexpr std::array<double, 4> want{1 + 2, -9, 2 + 6, 3 + 18};
    auto c = start();
    sq::raw::rank_one_upper(2, x, c);
    CHECK(c == want);
}

TEST_CASE("gemv_transposed adds block^T y to its output", "[raw]") {
    // blockᵀ y of y = {1, 0, −1}: 1 − 3 and 4 − 6.
    constexpr std::array<double, 3> y{1, 0, -1};
    constexpr std::array<double, 2> want{10 - 2, 20 - 2};
    auto out = start_out();
    sq::raw::gemv_transposed(block, 3, 2, y, out);
    CHECK(out == want);
}

TEST_CASE("a block of no rows adds nothing", "[raw]") {
    constexpr std::array<double, 0> none{};
    auto c = start();
    sq::raw::syrk_upper(none, 0, 2, c);
    CHECK(c == start());
    auto out = start_out();
    sq::raw::gemv_transposed(none, 0, 2, none, out);
    CHECK(out == start_out());
}

TEST_CASE("a size that disagrees is refused", "[raw]") {
    auto c = start();
    CHECK_THROWS_AS(sq::raw::syrk_upper(block, 2, 2, c), sq::core::PreconditionError);
    CHECK_THROWS_AS(sq::raw::syrk_upper(block, 3, 2, std::span(c).first(3)),
                    sq::core::PreconditionError);
    constexpr std::array<double, 3> three{1, 2, 3};
    CHECK_THROWS_AS(sq::raw::rank_one_upper(1, three, c), sq::core::PreconditionError);
    auto out = start_out();
    CHECK_THROWS_AS(sq::raw::gemv_transposed(block, 3, 2, std::span(three).first(2), out),
                    sq::core::PreconditionError);
}

TEST_CASE("single_threaded_blas makes the calling thread's BLAS single-threaded", "[raw]") {
    // Accelerate keeps the setting per thread: a new thread checks its own.
    bool single = false;
    std::thread([&single] {
        sq::raw::single_threaded_blas();
        single = BLASGetThreading() == BLAS_THREADING_SINGLE_THREADED;
    }).join();
    CHECK(single);
}
