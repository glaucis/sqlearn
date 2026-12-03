/// @file
/// The raw layer's LAPACK calls: the eigen-decomposition of a matrix whose
/// answer is exact, the workspace LAPACK asks for, and that BLAS's threading
/// is a setting of the calling thread alone.
#include "raw/lapack.hpp"

#include <catch2/catch_test_macros.hpp>

#include <array>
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
