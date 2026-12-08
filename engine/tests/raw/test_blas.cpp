/// @file
/// The raw layer's BLAS calls: each adds to its output, or overwrites it
/// with, what its contract says, on numbers small enough that every product
/// and sum is exact, and leaves the lower triangle it does not own as it was.
#include "core/error.hpp"
#include "raw/blas.hpp"

#if defined(__APPLE__)
#define ACCELERATE_NEW_LAPACK
#include <Accelerate/Accelerate.h> // IWYU pragma: keep (the framework, its parts in vecLib)
#else
#include <cblas.h> // IWYU pragma: keep (OpenBLAS's, with its openblas_config.h)
#endif

#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cstddef>
#include <limits>
#include <span>
#include <string>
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

/// The library's largest count, 2^31 − 1: a dimension BLAS takes.
constexpr std::size_t limit = std::numeric_limits<int>::max();

/// Return the condition of the precondition `call` breaks.
/// @param call The call, refused.
/// @return The condition's source text, or "" when the call is not refused.
template <typename Call> std::string refusal(Call call) {
    try {
        call();
    } catch (const sq::core::PreconditionError &error) {
        return error.condition();
    }
    return "";
}

/// What blas_int checks: a count within the library's 32 bits.
constexpr auto limit_check = "n <= static_cast<std::size_t>(std::numeric_limits<BlasInt>::max())";

/// The check by division that rows · columns is the block's size at most.
constexpr auto block_check = "columns == 0 || rows <= block.size() / columns";

/// The check by division that columns · columns is c's size at most.
constexpr auto square_check = "columns == 0 || columns <= c.size() / columns";

} // namespace

TEST_CASE("syrk_upper adds a block's cross-products to the upper triangle", "[raw]") {
    constexpr std::array<double, 4> want{1 + 14, -9, 2 + 32, 3 + 77};
    auto c = start();
    sq::raw::syrk_upper(block, 3, 2, c, sq::raw::Output::add);
    CHECK(c == want);
}

TEST_CASE("syrk_upper overwriting reads nothing of the upper triangle", "[raw]") {
    // The upper triangle starts as NaN: overwritten, none of it is read.
    const auto nan = std::numeric_limits<double>::quiet_NaN();
    // The lower triangle, left as it is.
    constexpr double lower = -9;
    std::array<double, 4> c{nan, lower, nan, nan};
    sq::raw::syrk_upper(block, 3, 2, c, sq::raw::Output::overwrite);
    constexpr std::array<double, 4> want{14, lower, 32, 77};
    CHECK(c == want);
    std::array<double, 4> none_c{nan, lower, nan, nan};
    constexpr std::array<double, 0> none{};
    sq::raw::syrk_upper(none, 0, 2, none_c, sq::raw::Output::overwrite);
    constexpr std::array<double, 4> zeros{0, lower, 0, 0};
    CHECK(none_c == zeros);
}

TEST_CASE("gemv_transposed overwriting reads nothing of its output", "[raw]") {
    const auto nan = std::numeric_limits<double>::quiet_NaN();
    constexpr std::array<double, 3> y{1, 0, -1};
    std::array<double, 2> out{nan, nan};
    sq::raw::gemv_transposed(block, 3, 2, y, out, sq::raw::Output::overwrite);
    constexpr std::array<double, 2> want{-2, -2};
    CHECK(out == want);
    std::array<double, 2> none_out{nan, nan};
    constexpr std::array<double, 0> none{};
    sq::raw::gemv_transposed(none, 0, 2, none, none_out, sq::raw::Output::overwrite);
    constexpr std::array<double, 2> zeros{0, 0};
    CHECK(none_out == zeros);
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
    sq::raw::gemv_transposed(block, 3, 2, y, out, sq::raw::Output::add);
    CHECK(out == want);
}

TEST_CASE("a block of no rows adds nothing", "[raw]") {
    constexpr std::array<double, 0> none{};
    auto c = start();
    sq::raw::syrk_upper(none, 0, 2, c, sq::raw::Output::add);
    CHECK(c == start());
    auto out = start_out();
    sq::raw::gemv_transposed(none, 0, 2, none, out, sq::raw::Output::add);
    CHECK(out == start_out());
}

TEST_CASE("a size that disagrees is refused", "[raw]") {
    auto c = start();
    CHECK_THROWS_AS(sq::raw::syrk_upper(block, 2, 2, c, sq::raw::Output::add),
                    sq::core::PreconditionError);
    CHECK_THROWS_AS(sq::raw::syrk_upper(block, 3, 2, std::span(c).first(3), sq::raw::Output::add),
                    sq::core::PreconditionError);
    constexpr std::array<double, 3> three{1, 2, 3};
    CHECK_THROWS_AS(sq::raw::rank_one_upper(1, three, c), sq::core::PreconditionError);
    auto out = start_out();
    CHECK_THROWS_AS(
        sq::raw::gemv_transposed(block, 3, 2, std::span(three).first(2), out, sq::raw::Output::add),
        sq::core::PreconditionError);
}

TEST_CASE("single_threaded_blas makes the calling thread's BLAS single-threaded", "[raw]") {
    // Accelerate keeps the setting per thread: a new thread checks its own.
    // OpenBLAS is built without threads: sequential, one thread, whatever
    // the thread.
    bool single = false;
    std::thread([&single] {
        sq::raw::single_threaded_blas();
#if defined(__APPLE__)
        single = BLASGetThreading() == BLAS_THREADING_SINGLE_THREADED;
#else
        single = openblas_get_parallel() == 0 && openblas_get_num_threads() == 1;
#endif
    }).join();
    CHECK(single);
}

TEST_CASE("a count at the library's limit passes it, one past is refused", "[raw]") {
    // At the limit the count is taken, and the sizes refuse the call; one
    // past, the limit does, before any size is looked at.
    auto c = start();
    CHECK(refusal([&] { sq::raw::syrk_upper(block, limit, 2, c, sq::raw::Output::add); }) ==
          block_check);
    CHECK(refusal([&] { sq::raw::syrk_upper(block, limit + 1, 2, c, sq::raw::Output::add); }) ==
          limit_check);
    CHECK(refusal([&] { sq::raw::syrk_upper(block, 3, limit, c, sq::raw::Output::add); }) ==
          block_check);
    CHECK(refusal([&] { sq::raw::syrk_upper(block, 3, limit + 1, c, sq::raw::Output::add); }) ==
          limit_check);
    constexpr std::array<double, 3> y{1, 0, -1};
    auto out = start_out();
    CHECK(refusal([&] {
              sq::raw::gemv_transposed(block, limit, 2, y, out, sq::raw::Output::add);
          }) == block_check);
    CHECK(refusal([&] {
              sq::raw::gemv_transposed(block, limit + 1, 2, y, out, sq::raw::Output::add);
          }) == limit_check);
}

TEST_CASE("a size too small is refused by the check that divides", "[raw]") {
    // Each size falls short of the product of its counts: the check by
    // division refuses it, not the comparison with the product after it.
    auto c = start();
    CHECK(refusal([&] { sq::raw::syrk_upper(block, 4, 2, c, sq::raw::Output::add); }) ==
          block_check);
    CHECK(refusal([&] {
              sq::raw::syrk_upper(block, 3, 2, std::span(c).first(3), sq::raw::Output::add);
          }) == square_check);
    constexpr std::array<double, 3> x{1, 2, 3};
    CHECK(refusal([&] { sq::raw::rank_one_upper(1, x, c); }) == square_check);
    constexpr std::array<double, 4> y{1, 0, -1, 2};
    auto out = start_out();
    CHECK(refusal([&] { sq::raw::gemv_transposed(block, 4, 2, y, out, sq::raw::Output::add); }) ==
          block_check);
}

TEST_CASE("a block of rows but no columns adds nothing", "[raw]") {
    constexpr std::array<double, 0> none{};
    std::array<double, 0> no_c{};
    CHECK(refusal([&] { sq::raw::syrk_upper(none, 3, 0, no_c, sq::raw::Output::add); }).empty());
    constexpr std::array<double, 3> y{1, 0, -1};
    std::array<double, 0> no_out{};
    CHECK(refusal([&] {
              sq::raw::gemv_transposed(none, 3, 0, y, no_out, sq::raw::Output::add);
          }).empty());
}

TEST_CASE("a matrix whose order squared wraps around is refused", "[raw]") {
    // (2^64 − 1)^2 is 1 modulo 2^64: c of one value would match the product
    // as it wraps. The order is past the library's limit, refused as that
    // before any product is taken.
    std::array<double, 1> c{0};
    constexpr std::array<double, 0> none{};
    CHECK(refusal([&] {
              sq::raw::syrk_upper(none, 0, std::numeric_limits<std::size_t>::max(), c,
                                  sq::raw::Output::add);
          }) == limit_check);
}

// The benchmark's checks (SQ_LINALG_VARIANTS, the development copy alone).

TEST_CASE("multiply gives the product of two square matrices, column-major", "[raw]") {
    // [[1, 2], [3, 4]] [[5, 6], [7, 8]] = [[19, 22], [43, 50]], column-major.
    const std::array<double, 4> a{1, 3, 2, 4};
    const std::array<double, 4> b{5, 7, 6, 8};
    std::array<double, 4> c{-1, -1, -1, -1};
    sq::raw::multiply(a, b, 2, c);
    CHECK(c == std::array<double, 4>{19, 43, 22, 50});
}

TEST_CASE("multiply refuses sizes that disagree", "[raw]") {
    const std::array<double, 4> a{};
    const std::array<double, 3> short_b{};
    std::array<double, 4> c{};
    CHECK_THROWS_AS(sq::raw::multiply(a, short_b, 2, c), sq::core::PreconditionError);
}

TEST_CASE("multiply refuses a matrix shorter than n · n by the check by division", "[raw]") {
    // Three values for an order of 2: 2 > 3 / 2, refused by the division
    // before the product is compared.
    const std::array<double, 3> short_a{};
    const std::array<double, 4> b{};
    std::array<double, 4> c{};
    CHECK(refusal([&] { sq::raw::multiply(short_a, b, 2, c); }) == "n == 0 || n <= a.size() / n");
}
