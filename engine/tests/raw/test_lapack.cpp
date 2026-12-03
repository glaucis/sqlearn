/// @file
/// The raw layer's LAPACK calls: the decompositions of matrices whose
/// answers are exact, the info each returns for a matrix it cannot take,
/// the workspace LAPACK asks for, and that BLAS's threading is a setting of
/// the calling thread alone.
#include "raw/lapack.hpp"

#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cmath>
#include <cstddef>
#include <latch>
#include <span>
#include <thread>
#include <vector>

TEST_CASE("syevd_upper gives the eigenvalues of [[2, 1], [1, 2]] exactly", "[raw]") {
    std::array<double, 4> a{2, 1, 1, 2};
    std::array<double, 2> w{};
    const auto size = sq::raw::syevd_workspace(2);
    std::vector<double> work(size.doubles);
    std::vector<int> iwork(size.ints);
    CHECK(sq::raw::syevd_upper(a, 2, w, work, iwork) == 0);
    constexpr std::array<double, 2> want{1, 3};
    CHECK(w == want);
}

TEST_CASE("syevd_workspace is what LAPACK reports", "[raw]") {
    // dsyevd's documented sizes with eigenvectors: 1 and 1 for an order of 0
    // or 1; from 2 on, at least 1 + 6n + 2n² doubles and 3 + 5n integers.
    for (const std::size_t n : {0U, 1U}) {
        const auto size = sq::raw::syevd_workspace(n);
        CHECK(size.doubles == 1);
        CHECK(size.ints == 1);
    }
    const auto size = sq::raw::syevd_workspace(2);
    CHECK(size.doubles >= 1 + (6 * 2) + (2 * 4));
    CHECK(size.ints >= 3 + (5 * 2));
}

TEST_CASE("potrf_lower gives the Cholesky factor of [[4, 2], [2, 3]]", "[raw]") {
    std::array<double, 4> a{4, 2, 2, 3};
    CHECK(sq::raw::potrf_lower(a, 2) == 0);
    // L = [[2, 0], [1, √2]] in the lower triangle; the upper is untouched.
    CHECK(a.at(0) == 2);
    CHECK(a.at(1) == 1);
    CHECK(a.at(2) == 2);
    const double root_two = std::sqrt(2.0);
    CHECK(a.at(3) == root_two);
}

TEST_CASE("potrf_lower returns the leading minor that is not positive", "[raw]") {
    std::array<double, 4> a{1, 2, 2, 1};
    CHECK(sq::raw::potrf_lower(a, 2) == 2);
}

TEST_CASE("gesvx solves diag(2, 4) x = {2, 4} with rcond 0.5", "[raw]") {
    constexpr std::size_t n = 2;
    constexpr std::size_t rhs = 1;
    std::array<double, 4> a{2, 0, 0, 4};
    std::array<double, 2> b{2, 4};
    std::array<double, 2> x{};
    const auto size = sq::raw::gesvx_workspace(n, rhs);
    std::vector<double> work(size.doubles);
    std::vector<int> iwork(size.ints);
    const auto got = sq::raw::gesvx(a, n, b, rhs, x, work, iwork);
    CHECK(got.info == 0);
    // ‖A‖₁ ‖A⁻¹‖₁ = 4 · 0.5.
    constexpr double rcond = 0.5;
    CHECK(got.rcond == rcond);
    constexpr std::array<double, 2> want{1, 1};
    CHECK(x == want);
}

TEST_CASE("gesvx returns the column of an exactly zero pivot", "[raw]") {
    constexpr std::size_t n = 2;
    constexpr std::size_t rhs = 1;
    std::array<double, 4> a{1, 2, 2, 4};
    std::array<double, 2> b{1, 1};
    std::array<double, 2> x{};
    const auto size = sq::raw::gesvx_workspace(n, rhs);
    std::vector<double> work(size.doubles);
    std::vector<int> iwork(size.ints);
    const auto got = sq::raw::gesvx(a, n, b, rhs, x, work, iwork);
    CHECK(got.info == 2);
    CHECK(got.rcond == 0);
}

TEST_CASE("getrf, gecon_one and getri invert diag(2, 4)", "[raw]") {
    constexpr std::size_t n = 2;
    std::array<double, 4> a{2, 0, 0, 4};
    const double anorm = sq::raw::lange_one(a, n);
    CHECK(anorm == 4);
    std::array<int, 2> ipiv{};
    CHECK(sq::raw::getrf(a, n, ipiv) == 0);
    const auto con = sq::raw::gecon_workspace(n);
    std::vector<double> con_work(con.doubles);
    std::vector<int> con_iwork(con.ints);
    constexpr double rcond = 0.5;
    CHECK(sq::raw::gecon_one(a, n, anorm, con_work, con_iwork) == rcond);
    std::vector<double> work(sq::raw::getri_workspace(n));
    CHECK(sq::raw::getri(a, n, ipiv, work) == 0);
    constexpr std::array<double, 4> want{0.5, 0, 0, 0.25};
    CHECK(a == want);
}

TEST_CASE("getrf returns the column of an exactly zero pivot", "[raw]") {
    std::array<double, 4> a{1, 2, 2, 4};
    std::array<int, 2> ipiv{};
    CHECK(sq::raw::getrf(a, 2, ipiv) == 2);
}

TEST_CASE("lange_one is the largest absolute column sum", "[raw]") {
    // [[1, −3], [2, 4]]: the columns sum to 3 and 7.
    constexpr std::array<double, 4> a{1, 2, -3, 4};
    CHECK(sq::raw::lange_one(a, 2) == 7);
}

TEST_CASE("the workspaces are at least LAPACK's documented minimums", "[raw]") {
    // dgetri: n doubles, at least 1; dgecon: 4n doubles and n integers.
    CHECK(sq::raw::getri_workspace(0) >= 1);
    CHECK(sq::raw::getri_workspace(5) >= 5);
    const auto con = sq::raw::gecon_workspace(5);
    CHECK(con.doubles >= 4 * 5);
    CHECK(con.ints >= 5);
}

TEST_CASE("BLAS threading is set per thread", "[raw]") {
    // Thread B asks for one thread, then thread A for many: if the setting
    // were the process's, B would read many afterwards.
    bool b_set = false;
    bool a_set = false;
    bool b_many = true;
    bool a_many = false;
    std::latch b_single{1};
    std::latch a_multi{1};
    std::latch b_read{1};
    std::thread b([&] {
        b_set = sq::raw::set_blas_threads(false);
        b_single.count_down();
        a_multi.wait();
        b_many = sq::raw::blas_threads_many();
        b_read.count_down();
    });
    std::thread a([&] {
        b_single.wait();
        a_set = sq::raw::set_blas_threads(true);
        a_multi.count_down();
        b_read.wait();
        a_many = sq::raw::blas_threads_many();
    });
    a.join();
    b.join();
    CHECK(b_set);
    CHECK(a_set);
    CHECK_FALSE(b_many);
    CHECK(a_many);
}
