/// @file
/// LAPACK, the decompositions sqlearn's linear algebra calls, over spans: the
/// one place their pointers and integers meet the library (ADR 0065), as
/// raw/blas.hpp is for BLAS. Accelerate's LAPACK on macOS; Linux's OpenBLAS
/// gains its LAPACK in Phase 3a's Task 5. Every matrix is column-major,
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
/// @param work At least syevd_workspace(n).doubles doubles, overwritten.
/// @param iwork At least syevd_workspace(n).ints integers, overwritten.
/// @return LAPACK's info: 0, or i > 0 when the algorithm failed to converge.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
int syevd_upper(std::span<double> a, std::size_t n, std::span<double> w, std::span<double> work,
                std::span<int> iwork);

/// Set the calling thread's BLAS and LAPACK threading: Accelerate's own
/// threads, or one. The setting is the thread's own (BLASSetThreading).
/// @param many Whether the library may use threads of its own.
/// @return Whether the library took the setting.
bool set_blas_threads(bool many) noexcept;

/// Return whether the calling thread's BLAS and LAPACK may use threads of
/// their own (BLASGetThreading).
/// @return True when the library's threading is multi-threaded.
[[nodiscard]] bool blas_threads_many() noexcept;

} // namespace sq::raw
