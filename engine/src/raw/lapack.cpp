/// @file
/// LAPACK over Accelerate's on macOS (ACCELERATE_NEW_LAPACK) and OpenBLAS's
/// on Linux (reference LAPACK from C, OpenBLAS's own routines where it has
/// them; engine/cmake/blas.cmake), 32-bit integers in both: the spans' sizes
/// checked, then their pointers handed to the library, the one place they
/// are. The same code for both: only the declarations, the library's integer
/// and the threading calls differ.
#include "raw/lapack.hpp"

#include "core/expects.hpp"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <span>
#include <type_traits>

#if defined(__APPLE__)
#define ACCELERATE_NEW_LAPACK
#include <Accelerate/Accelerate.h> // IWYU pragma: keep (the framework, its parts in vecLib)
#else
#include <openblas_config.h> // IWYU pragma: keep (blasint)

// OpenBLAS installs no lapack.h without LAPACKE, which is not built
// (engine/cmake/blas.cmake): the routines called here, declared as its C
// LAPACK defines them (lapack-netlib/SRC/*.c, OpenBLAS's interface/lapack),
// with no hidden lengths for the character arguments. They return nothing
// the code reads: info carries the outcome (dlange_ its norm).
extern "C" {
void dsyevd_(const char *jobz, const char *uplo, const blasint *n, double *a, const blasint *lda,
             double *w, double *work, const blasint *lwork, blasint *iwork, const blasint *liwork,
             blasint *info);
void dpotrf_(const char *uplo, const blasint *n, double *a, const blasint *lda, blasint *info);
void dgesvx_(const char *fact, const char *trans, const blasint *n, const blasint *nrhs, double *a,
             const blasint *lda, double *af, const blasint *ldaf, blasint *ipiv, char *equed,
             double *r, double *c, double *b, const blasint *ldb, double *x, const blasint *ldx,
             double *rcond, double *ferr, double *berr, double *work, blasint *iwork,
             blasint *info);
void dgetrf_(const blasint *m, const blasint *n, double *a, const blasint *lda, blasint *ipiv,
             blasint *info);
void dgetri_(const blasint *n, double *a, const blasint *lda, const blasint *ipiv, double *work,
             const blasint *lwork, blasint *info);
void dgecon_(const char *norm, const blasint *n, const double *a, const blasint *lda,
             const double *anorm, double *rcond, double *work, blasint *iwork, blasint *info);
double dlange_(const char *norm, const blasint *m, const blasint *n, const double *a,
               const blasint *lda, double *work);
void dsyevr_(const char *jobz, const char *range, const char *uplo, const blasint *n, double *a,
             const blasint *lda, const double *vl, const double *vu, const blasint *il,
             const blasint *iu, const double *abstol, blasint *m, double *w, double *z,
             const blasint *ldz, blasint *isuppz, double *work, const blasint *lwork,
             blasint *iwork, const blasint *liwork, blasint *info);
void dgetrs_(const char *trans, const blasint *n, const blasint *nrhs, const double *a,
             const blasint *lda, const blasint *ipiv, double *b, const blasint *ldb, blasint *info);
}
#endif

namespace sq::raw {

namespace {

/// The library's integer: 32 bits in both, Accelerate's __LAPACK_int
/// without ACCELERATE_LAPACK_ILP64 and OpenBLAS's blasint (built without
/// INTERFACE64).
using LapackInt = int;
#if defined(__APPLE__)
static_assert(std::is_same_v<__LAPACK_int, LapackInt>);
#else
static_assert(std::is_same_v<blasint, LapackInt>);
#endif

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

/// Which triangle dpotrf reads and writes: the lower.
constexpr char lower = 'L';

/// How dgesvx factors: equilibrate when the scales differ enough, then LU.
constexpr char equilibrate = 'E';

/// Which system dgesvx solves: A X = B, not transposed.
constexpr char not_transposed = 'N';

/// Which norm dgecon and dlange take: the 1-norm.
constexpr char one_norm = '1';

/// Check that `a` holds exactly n · n values, the product checked by
/// division.
/// @param a The matrix.
/// @param n Its order.
/// @throws sq::core::PreconditionError when it does not.
void expect_square(std::span<const double> a, std::size_t n) {
    SQ_EXPECTS(n == 0 || n <= a.size() / n);
    SQ_EXPECTS(a.size() == n * n);
}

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
    // dsyevd's documented minimum with eigenvectors, checked here: below it
    // LAPACK's xerbla prints to stderr (Accelerate's) or stops the process
    // (the reference one's). 1 + 6n + 2n² doubles and 3 + 5n integers
    // from n = 2, 1 and 1 below; n fits 32 bits, so neither overflows.
    const bool small = n <= 1;
    SQ_EXPECTS(work.size() >= (small ? 1 : 1 + (6 * n) + (2 * n * n)));
    SQ_EXPECTS(iwork.size() >= (small ? 1 : 3 + (5 * n)));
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

int potrf_lower(std::span<double> a, std::size_t n) {
    const auto order = lapack_int(n);
    expect_square(a, n);
    if (n == 0) {
        return 0;
    }
    LapackInt info = 0;
    dpotrf_(&lower, &order, a.data(), &order, &info);
    return info;
}

Workspace gesvx_workspace(std::size_t n, std::size_t rhs) {
    SQ_EXPECTS(n <= most && rhs <= most);
    // The factor (n²), the row and column scales (n each), the forward and
    // backward error bounds (rhs each), LAPACK's own work (4n); the pivots
    // and LAPACK's integers (n each).
    const auto doubles = (n * n) + (2 * n) + (2 * rhs) + (4 * n);
    return {.doubles = std::max<std::size_t>(doubles, 1), .ints = std::max<std::size_t>(2 * n, 1)};
}

GesvxResult gesvx(std::span<double> a, std::size_t n, std::span<double> b, std::size_t rhs,
                  std::span<double> x, std::span<double> work, std::span<int> iwork) {
    const auto order = lapack_int(n);
    const auto nrhs = lapack_int(rhs);
    expect_square(a, n);
    SQ_EXPECTS(rhs >= 1);
    SQ_EXPECTS(n == 0 || rhs <= b.size() / n);
    SQ_EXPECTS(b.size() == n * rhs);
    SQ_EXPECTS(x.size() == n * rhs);
    const auto size = gesvx_workspace(n, rhs);
    SQ_EXPECTS(work.size() >= size.doubles);
    SQ_EXPECTS(iwork.size() >= size.ints);
    if (n == 0) {
        return {.info = 0, .rcond = 1};
    }
    auto rest = work;
    const auto take = [&rest](std::size_t count) {
        const auto part = rest.first(count);
        rest = rest.subspan(count);
        return part;
    };
    const auto af = take(n * n);
    const auto r = take(n);
    const auto c = take(n);
    const auto ferr = take(rhs);
    const auto berr = take(rhs);
    const auto lapack_work = take(4 * n);
    const auto ipiv = iwork.first(n);
    const auto lapack_iwork = iwork.subspan(n, n);
    char equed = 'N';
    double rcond = 0;
    LapackInt info = 0;
    dgesvx_(&equilibrate, &not_transposed, &order, &nrhs, a.data(), &order, af.data(), &order,
            ipiv.data(), &equed, r.data(), c.data(), b.data(), &order, x.data(), &order, &rcond,
            ferr.data(), berr.data(), lapack_work.data(), lapack_iwork.data(), &info);
    return {.info = info, .rcond = rcond};
}

int getrf(std::span<double> a, std::size_t n, std::span<int> ipiv) {
    const auto order = lapack_int(n);
    expect_square(a, n);
    SQ_EXPECTS(ipiv.size() == n);
    if (n == 0) {
        return 0;
    }
    LapackInt info = 0;
    dgetrf_(&order, &order, a.data(), &order, ipiv.data(), &info);
    return info;
}

std::size_t getri_workspace(std::size_t n) {
    const auto order = lapack_int(n);
    const LapackInt lda = std::max(order, 1);
    const LapackInt query = -1;
    double lwork = 0;
    LapackInt info = 0;
    dgetri_(&order, nullptr, &lda, nullptr, &lwork, &query, &info);
    SQ_EXPECTS(info == 0);
    // LAPACK reports the doubles as a double: an integer, exact below 2^53.
    // Reference LAPACK's dgetri reports n · nb, 0 at n = 0, below its own
    // documented minimum of max(1, n), which is taken where it is larger.
    SQ_EXPECTS(std::isfinite(lwork) && lwork >= 0 && lwork <= exact_below);
    return std::max({static_cast<std::size_t>(lwork), n, std::size_t{1}});
}

int getri(std::span<double> a, std::size_t n, std::span<const int> ipiv, std::span<double> work) {
    const auto order = lapack_int(n);
    expect_square(a, n);
    SQ_EXPECTS(ipiv.size() == n);
    SQ_EXPECTS(work.size() >= std::max<std::size_t>(n, 1));
    if (n == 0) {
        return 0;
    }
    const LapackInt lwork = workspace_int(work.size());
    LapackInt info = 0;
    dgetri_(&order, a.data(), &order, ipiv.data(), work.data(), &lwork, &info);
    return info;
}

Workspace gecon_workspace(std::size_t n) {
    SQ_EXPECTS(n <= most);
    return {.doubles = std::max<std::size_t>(4 * n, 1), .ints = std::max<std::size_t>(n, 1)};
}

double gecon_one(std::span<const double> lu, std::size_t n, double anorm, std::span<double> work,
                 std::span<int> iwork) {
    const auto order = lapack_int(n);
    expect_square(lu, n);
    const auto size = gecon_workspace(n);
    SQ_EXPECTS(work.size() >= size.doubles);
    SQ_EXPECTS(iwork.size() >= size.ints);
    // Accelerate refuses a NaN or infinite anorm as a bad argument (info −5).
    SQ_EXPECTS(std::isfinite(anorm) && anorm >= 0);
    if (n == 0) {
        return 1;
    }
    double rcond = 0;
    LapackInt info = 0;
    dgecon_(&one_norm, &order, lu.data(), &order, &anorm, &rcond, work.data(), iwork.data(), &info);
    SQ_EXPECTS(info >= 0);
    // Reference LAPACK's Fortran dgecon (3.11 on) reports an rcond it
    // computed NaN or infinite as info 1; the C translation OpenBLAS builds
    // on Linux (lapack-netlib/SRC/dgecon.c, LAPACK 3.7.0's) has no such test
    // and returns it with info 0. Either way it is NaN here, on every
    // platform.
    return std::isfinite(rcond) ? rcond : std::numeric_limits<double>::quiet_NaN();
}

double lange_one(std::span<const double> a, std::size_t n) {
    const auto order = lapack_int(n);
    expect_square(a, n);
    if (n == 0) {
        return 0;
    }
    // The 1-norm reads no work array.
    return dlange_(&one_norm, &order, &order, a.data(), &order, nullptr);
}

#ifdef SQ_LINALG_VARIANTS
namespace {

/// Which eigenvalues dsyevr computes: all.
constexpr char all_values = 'A';
/// dsyevr's minimum workspace per unit of the order: doubles and integers.
constexpr std::size_t syevr_doubles = 26;
constexpr std::size_t syevr_ints = 10;

} // namespace

Workspace syevr_workspace(std::size_t n) {
    const auto order = lapack_int(n);
    const LapackInt lda = std::max(order, 1);
    const LapackInt query = -1;
    const double unused = 0;
    const LapackInt none = 0;
    LapackInt found = 0;
    double lwork = 0;
    LapackInt liwork = 0;
    LapackInt info = 0;
    dsyevr_(&vectors_too, &all_values, &upper, &order, nullptr, &lda, &unused, &unused, &none,
            &none, &unused, &found, nullptr, nullptr, &lda, nullptr, &lwork, &query, &liwork,
            &query, &info);
    SQ_EXPECTS(info == 0);
    SQ_EXPECTS(std::isfinite(lwork) && lwork >= 1 && lwork <= exact_below);
    SQ_EXPECTS(liwork >= 1);
    // At least syevr_upper's minimum, which Accelerate's query at n = 1 is below.
    return {.doubles = std::max(static_cast<std::size_t>(lwork), syevr_doubles * n),
            .ints = std::max(static_cast<std::size_t>(liwork), syevr_ints * n)};
}

int syevr_upper(std::span<double> a, std::size_t n, std::span<double> w, std::span<double> z,
                std::span<int> support, std::span<double> work, std::span<int> iwork) {
    const auto order = lapack_int(n);
    expect_square(a, n);
    SQ_EXPECTS(z.size() == a.size());
    SQ_EXPECTS(w.size() == n);
    SQ_EXPECTS(support.size() == 2 * n);
    // dsyevr's minimum: 26n doubles and 10n integers, n = 1 included (the C
    // translation OpenBLAS builds on Linux, LAPACK 3.7.1's, refuses fewer;
    // the Fortran of 3.12.0 takes 1 and 1 below n = 2), and 1 and 1 at 0.
    SQ_EXPECTS(work.size() >= std::max<std::size_t>(syevr_doubles * n, 1));
    SQ_EXPECTS(iwork.size() >= std::max<std::size_t>(syevr_ints * n, 1));
    if (n == 0) {
        return 0;
    }
    const double unused = 0;
    const LapackInt none = 0;
    // 0: LAPACK's default tolerance, which MRRR takes as its own.
    const double abstol = 0;
    LapackInt found = 0;
    const LapackInt lwork = workspace_int(work.size());
    const LapackInt liwork = workspace_int(iwork.size());
    LapackInt info = 0;
    dsyevr_(&vectors_too, &all_values, &upper, &order, a.data(), &order, &unused, &unused, &none,
            &none, &abstol, &found, w.data(), z.data(), &order, support.data(), work.data(), &lwork,
            iwork.data(), &liwork, &info);
    SQ_EXPECTS(info != 0 || found == order);
    return info;
}

int getrs(std::span<const double> lu, std::size_t n, std::span<const int> ipiv, std::span<double> b,
          std::size_t rhs) {
    const auto order = lapack_int(n);
    const auto nrhs = lapack_int(rhs);
    expect_square(lu, n);
    SQ_EXPECTS(ipiv.size() == n);
    SQ_EXPECTS(rhs >= 1);
    SQ_EXPECTS(n == 0 || rhs <= b.size() / n);
    SQ_EXPECTS(b.size() == n * rhs);
    if (n == 0) {
        return 0;
    }
    LapackInt info = 0;
    dgetrs_(&not_transposed, &order, &nrhs, lu.data(), &order, ipiv.data(), b.data(), &order,
            &info);
    return info;
}
#endif

#if defined(__APPLE__)
bool set_blas_threads(bool many) noexcept {
    return BLASSetThreading(many ? BLAS_THREADING_MULTI_THREADED
                                 : BLAS_THREADING_SINGLE_THREADED) == 0;
}

bool blas_threads_many() noexcept {
    return BLASGetThreading() == BLAS_THREADING_MULTI_THREADED;
}
#else
// OpenBLAS is built without threads of its own (USE_THREAD=0): one thread
// is all it has, so one is taken and many refused, and nothing is set.
bool set_blas_threads(bool many) noexcept {
    return !many;
}

bool blas_threads_many() noexcept {
    return false;
}
#endif

} // namespace sq::raw
