/// @file
/// LAPACK, the decompositions sqlearn's linear algebra calls, over spans: the
/// one place their pointers and integers meet the library (ADR 0065), as
/// raw/blas.hpp is for BLAS. Accelerate's LAPACK on macOS; OpenBLAS's on
/// Linux (reference LAPACK from C, with OpenBLAS's own routines where it has
/// them). Every matrix is column-major,
/// double, and stored whole; each call returns LAPACK's `info`: 0 for
/// success, negative for an argument it refused (a bug of ours), positive
/// for what the routine's own documentation says. The header names no
/// library, so the same callers build against another one.
#pragma once

#include <cstddef>
#include <span>

namespace sq::raw {

/// The working memory a LAPACK routine asks for.
struct Workspace {
    /// How many doubles: LAPACK's `lwork`.
    std::size_t doubles;
    /// How many integers: LAPACK's `liwork`.
    std::size_t ints;
};

/// Return the workspace dsyevd asks for to compute the eigenvalues and
/// eigenvectors of a symmetric matrix of order `n`: LAPACK's own query
/// (lwork and liwork of −1).
/// @param n The matrix's order; 0 is allowed.
/// @return The doubles and integers, each at least 1.
/// @throws sq::core::PreconditionError when `n` is past what the library
///         takes (2^31 − 1), or the query fails.
[[nodiscard]] Workspace syevd_workspace(std::size_t n);

/// Compute the eigenvalues and eigenvectors of the symmetric n × n matrix
/// `a`, reading its upper triangle alone, by divide and conquer (dsyevd,
/// jobz 'V', uplo 'U').
/// @param a The matrix, column-major, exactly n · n values; overwritten
///        with the orthonormal eigenvectors, vector k in column k.
/// @param n The order; 0 computes nothing.
/// @param w The eigenvalues, ascending: exactly n values, overwritten.
/// @param work At least syevd_workspace(n).doubles doubles, overwritten;
///        dsyevd's documented minimum, 1 + 6n + 2n² (1 for n ≤ 1), is
///        refused below.
/// @param iwork At least syevd_workspace(n).ints integers, overwritten;
///        the documented minimum, 3 + 5n (1 for n ≤ 1), is refused below.
/// @return LAPACK's info: 0, or i > 0 when the algorithm failed to converge.
/// @throws sq::core::PreconditionError when a size disagrees, a workspace
///         is below dsyevd's documented minimum, or a count is past what
///         the library takes.
int syevd_upper(std::span<double> a, std::size_t n, std::span<double> w, std::span<double> work,
                std::span<int> iwork);

/// Compute the Cholesky factor L of the symmetric positive definite n × n
/// matrix `a`, A = L Lᵀ, reading its lower triangle alone (dpotrf, uplo
/// 'L').
/// @param a The matrix, column-major, exactly n · n values; its lower
///        triangle overwritten with L, its upper left as it was.
/// @param n The order; 0 computes nothing.
/// @return LAPACK's info: 0, or k > 0 when the leading minor of order k is
///         not positive (a NaN among them), the factor then incomplete.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
int potrf_lower(std::span<double> a, std::size_t n);

/// Return the workspace gesvx needs for a matrix of order `n` and `rhs`
/// right-hand sides: its factor, its scale factors, its error bounds and
/// LAPACK's own work, as gesvx lays them out (dgesvx has no query: its
/// sizes are documented).
/// @param n The matrix's order; 0 is allowed.
/// @param rhs How many right-hand sides.
/// @return The doubles and integers, each at least 1.
/// @throws sq::core::PreconditionError when a count is past what the
///         library takes.
[[nodiscard]] Workspace gesvx_workspace(std::size_t n, std::size_t rhs);

/// What gesvx answers besides x.
struct GesvxResult {
    /// LAPACK's info: 0; k in 1..n when U(k, k) is exactly zero, x then not
    /// computed; n + 1 when rcond is below the machine epsilon, x computed.
    int info;
    /// The estimate of the reciprocal condition number of the equilibrated
    /// matrix, in the 1-norm: 0 when info is in 1..n.
    double rcond;
};

/// Solve A X = B by the expert driver (dgesvx, fact 'E', trans 'N'): the
/// matrix equilibrated when its scales differ enough, LU with partial
/// pivoting, rcond, then one step of refinement in working precision.
/// @param a The matrix, column-major, exactly n · n values; overwritten
///        with its equilibrated form.
/// @param n The order; 0 computes nothing.
/// @param b The right-hand sides, column-major n × rhs; overwritten with
///        their equilibrated form.
/// @param rhs How many right-hand sides, at least 1.
/// @param x The solutions, column-major n × rhs, overwritten.
/// @param work At least gesvx_workspace(n, rhs).doubles doubles.
/// @param iwork At least gesvx_workspace(n, rhs).ints integers.
/// @return LAPACK's info and the rcond.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
GesvxResult gesvx(std::span<double> a, std::size_t n, std::span<double> b, std::size_t rhs,
                  std::span<double> x, std::span<double> work, std::span<int> iwork);

/// Compute the LU factorisation with partial pivoting of the n × n matrix
/// `a`, P A = L U (dgetrf).
/// @param a The matrix, column-major, exactly n · n values; overwritten
///        with L (unit diagonal, not stored) and U.
/// @param n The order; 0 computes nothing.
/// @param ipiv The pivots, exactly n of them, 1-based, overwritten.
/// @return LAPACK's info: 0, or k > 0 when U(k, k) is exactly zero, the
///         factorisation complete.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
int getrf(std::span<double> a, std::size_t n, std::span<int> ipiv);

/// Return the doubles dgetri asks for to invert a matrix of order `n` from
/// its LU: LAPACK's own query (lwork of −1).
/// @param n The matrix's order; 0 is allowed.
/// @return The doubles, at least 1.
/// @throws sq::core::PreconditionError when `n` is past what the library
///         takes, or the query fails.
[[nodiscard]] std::size_t getri_workspace(std::size_t n);

/// Compute A⁻¹ from getrf's LU of A (dgetri).
/// @param a getrf's LU, column-major, exactly n · n values; overwritten
///        with A⁻¹.
/// @param n The order; 0 computes nothing.
/// @param ipiv getrf's pivots, exactly n of them.
/// @param work At least getri_workspace(n) doubles, overwritten.
/// @return LAPACK's info: 0, or k > 0 when U(k, k) is exactly zero.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
int getri(std::span<double> a, std::size_t n, std::span<const int> ipiv, std::span<double> work);

/// Return the workspace dgecon needs for a matrix of order `n`: 4n doubles
/// and n integers, as documented (it has no query).
/// @param n The matrix's order; 0 is allowed.
/// @return The doubles and integers, each at least 1.
/// @throws sq::core::PreconditionError when a count is past what the
///         library takes.
[[nodiscard]] Workspace gecon_workspace(std::size_t n);

/// Return the estimate of the reciprocal condition number of A in the
/// 1-norm, 1 / (‖A‖₁ ‖A⁻¹‖₁), from getrf's LU of A (dgecon, norm '1').
/// @param lu getrf's LU, column-major, exactly n · n values.
/// @param n The order; 0 returns 1, as LAPACK does.
/// @param anorm ‖A‖₁ of the matrix before it was factored (lange_one),
///        finite.
/// @param work At least gecon_workspace(n).doubles doubles, overwritten.
/// @param iwork At least gecon_workspace(n).ints integers, overwritten.
/// @return The rcond; NaN when the rcond LAPACK computed is NaN or
///         infinite, whether it reports so (info > 0, the Fortran of LAPACK
///         3.11 on) or not (the C translation OpenBLAS builds on Linux).
/// @throws sq::core::PreconditionError when a size disagrees, anorm is not
///         finite, or a count is past what the library takes.
[[nodiscard]] double gecon_one(std::span<const double> lu, std::size_t n, double anorm,
                               std::span<double> work, std::span<int> iwork);

/// Return the 1-norm of the n × n matrix `a`, its largest absolute column
/// sum (dlange, norm '1').
/// @param a The matrix, column-major, exactly n · n values.
/// @param n The order; 0 returns 0.
/// @return ‖A‖₁.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
[[nodiscard]] double lange_one(std::span<const double> a, std::size_t n);

#ifdef SQ_LINALG_VARIANTS
// The benchmark's variants: in a preset's build alone (SQ_ENGINE_ONLY), never
// in the module users get, where no caller could reach them
// (docs/benchmarks/linalg.md).

/// Return the workspace dsyevr asks for, eigenvalues and eigenvectors of a
/// symmetric matrix of order `n`: LAPACK's own query, raised to
/// syevr_upper's minimum (26n doubles and 10n integers) where it is below.
/// @param n The matrix's order; 0 is allowed.
/// @return The doubles and integers, each at least 1.
/// @throws sq::core::PreconditionError when `n` is past what the library
///         takes, or the query fails.
[[nodiscard]] Workspace syevr_workspace(std::size_t n);

/// Compute every eigenvalue and eigenvector of the symmetric n × n matrix
/// `a`, reading its upper triangle, by MRRR (dsyevr, jobz 'V', range 'A',
/// uplo 'U', abstol 0, LAPACK's default tolerance).
/// @param a The matrix, column-major, exactly n · n values; overwritten.
/// @param n The order; 0 computes nothing.
/// @param w The eigenvalues, ascending: exactly n values, overwritten.
/// @param z The eigenvectors, vector k in column k: exactly n · n values.
/// @param support dsyevr's support of each vector: exactly 2n integers.
/// @param work At least syevr_workspace(n).doubles doubles.
/// @param iwork At least syevr_workspace(n).ints integers.
/// @return LAPACK's info: 0, or i > 0 for an internal failure.
/// @throws sq::core::PreconditionError when a size disagrees, a workspace
///         is below dsyevr's minimum (26n doubles and 10n integers, n = 1
///         included, as Linux's dsyevr asks), or a count is past what the
///         library takes.
int syevr_upper(std::span<double> a, std::size_t n, std::span<double> w, std::span<double> z,
                std::span<int> support, std::span<double> work, std::span<int> iwork);

/// Solve A X = B from getrf's LU of A (dgetrs, trans 'N').
/// @param lu getrf's LU, column-major, exactly n · n values.
/// @param n The order; 0 computes nothing.
/// @param ipiv getrf's pivots, exactly n of them.
/// @param b The right-hand sides, column-major n × rhs; overwritten with X.
/// @param rhs How many right-hand sides, at least 1.
/// @return LAPACK's info: 0.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
int getrs(std::span<const double> lu, std::size_t n, std::span<const int> ipiv, std::span<double> b,
          std::size_t rhs);
#endif

/// Set the calling thread's BLAS and LAPACK threading: Accelerate's own
/// threads, or one. The setting is the thread's own (BLASSetThreading).
/// Linux's OpenBLAS has no threads of its own: one is taken, many refused,
/// and nothing changes.
/// @param many Whether the library may use threads of its own.
/// @return Whether the library took the setting.
bool set_blas_threads(bool many) noexcept;

/// Return whether the calling thread's BLAS and LAPACK may use threads of
/// their own (BLASGetThreading); always false on Linux.
/// @return True when the library's threading is multi-threaded.
[[nodiscard]] bool blas_threads_many() noexcept;

} // namespace sq::raw
