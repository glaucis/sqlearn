/// @file
/// LAPACK over Accelerate's (ACCELERATE_NEW_LAPACK, 32-bit integers): the
/// spans' sizes checked, then their pointers handed to the library, the one
/// place they are. Built on macOS alone until Linux's OpenBLAS is built with
/// its LAPACK (Phase 3a's Task 5).
#include "raw/lapack.hpp"

#include "core/expects.hpp"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <span>
#include <type_traits>

#define ACCELERATE_NEW_LAPACK
#include <Accelerate/Accelerate.h> // IWYU pragma: keep (the framework, its parts in vecLib)

namespace sq::raw {

namespace {

/// The library's integer: 32 bits, Accelerate's __LAPACK_int without
/// ACCELERATE_LAPACK_ILP64.
using LapackInt = int;
static_assert(std::is_same_v<__LAPACK_int, LapackInt>);

/// The largest count the library takes.
constexpr auto most = static_cast<std::size_t>(std::numeric_limits<LapackInt>::max());

/// Return `n` as the library's integer, which is 32 bits.
/// @param n A count or a dimension.
/// @return The same number.
/// @throws sq::core::PreconditionError when it does not fit.
LapackInt lapack_int(std::size_t n) {
    SQ_EXPECTS(n <= most);
    return static_cast<LapackInt>(n);
}

/// Return a workspace's length as the library's integer: the most it takes
/// when the span is longer, since LAPACK needs only at least its minimum.
/// @param n A workspace's length.
/// @return min(n, 2^31 − 1).
LapackInt workspace_int(std::size_t n) {
    return static_cast<LapackInt>(std::min(n, most));
}

/// The largest integer below which every double is exact: 2^53.
constexpr double exact_below = 0x1p53;

/// What dsyevd computes: the eigenvectors too.
constexpr char vectors_too = 'V';

/// Which triangle dsyevd reads: the upper.
constexpr char upper = 'U';

} // namespace

Workspace syevd_workspace(std::size_t n) {
    const auto order = lapack_int(n);
    const LapackInt lda = std::max(order, 1);
    const LapackInt query = -1;
    double lwork = 0;
    LapackInt liwork = 0;
    LapackInt info = 0;
    dsyevd_(&vectors_too, &upper, &order, nullptr, &lda, nullptr, &lwork, &query, &liwork, &query,
            &info);
    SQ_EXPECTS(info == 0);
    // LAPACK reports the doubles as a double: an integer, exact below 2^53.
    SQ_EXPECTS(std::isfinite(lwork) && lwork >= 1 && lwork <= exact_below);
    SQ_EXPECTS(liwork >= 1);
    return {.doubles = static_cast<std::size_t>(lwork), .ints = static_cast<std::size_t>(liwork)};
}

int syevd_upper(std::span<double> a, std::size_t n, std::span<double> w, std::span<double> work,
                std::span<int> iwork) {
    const auto order = lapack_int(n);
    SQ_EXPECTS(n == 0 || n <= a.size() / n);
    SQ_EXPECTS(a.size() == n * n);
    SQ_EXPECTS(w.size() == n);
    SQ_EXPECTS(!work.empty());
    SQ_EXPECTS(!iwork.empty());
    if (n == 0) {
        return 0;
    }
    const LapackInt lwork = workspace_int(work.size());
    const LapackInt liwork = workspace_int(iwork.size());
    LapackInt info = 0;
    dsyevd_(&vectors_too, &upper, &order, a.data(), &order, w.data(), work.data(), &lwork,
            iwork.data(), &liwork, &info);
    return info;
}

bool set_blas_threads(bool many) noexcept {
    return BLASSetThreading(many ? BLAS_THREADING_MULTI_THREADED
                                 : BLAS_THREADING_SINGLE_THREADED) == 0;
}

bool blas_threads_many() noexcept {
    return BLASGetThreading() == BLAS_THREADING_MULTI_THREADED;
}

} // namespace sq::raw
