/// @file
/// The Cholesky factor of a symmetric positive definite matrix, A = L Lᵀ,
/// by LAPACK's dpotrf: L lower triangular, its upper triangle zeros; a
/// matrix that is not positive definite refused, naming the first leading
/// minor that is not positive (docs/specs/native-engine-phase-3a.md §4.1).
/// The pure core of sqlearn_cholesky: it knows nothing of DuckDB, whose
/// buffer manager holds the memory.
#pragma once

#include "linalg/matrix.hpp"

#include <cstddef>
#include <span>

namespace sq::linalg {

/// Return the working memory cholesky needs for a matrix of `order`: none,
/// since LAPACK factors the copy in the answer itself; the same form as the
/// other decompositions', so a caller sizes each one alike.
/// @param order The matrix's order, at most max_columns.
/// @return The doubles and integers: none of either.
/// @throws sq::core::PreconditionError when the order is past max_columns.
[[nodiscard]] ScratchSize cholesky_scratch(std::size_t order);

/// Compute the Cholesky factor of `a`, reading its lower triangle. Refusing
/// a matrix that is not one (require_order, require_finite,
/// require_symmetric) is the caller's, first.
/// @param a The matrix, of order 1 to max_columns, finite and symmetric.
/// @param lower L, column-major, its upper triangle zeros: exactly a.order²
///        values, overwritten.
/// @param scratch At least cholesky_scratch(a.order), overwritten.
/// @throws sq::core::Error when the matrix is not positive definite, its
///         fix naming a ridge and sqlearn_eigh; or when LAPACK's factor is
///         not finite (require_factor), its fix naming a scale.
/// @throws sq::core::PreconditionError when a size disagrees, or the order
///         is not 1 to max_columns.
void cholesky(Square a, std::span<double> lower, Scratch scratch);

/// Refuse a factor LAPACK answered (info 0) that is not one: an entry NaN
/// or infinite, or a diagonal entry not positive. OpenBLAS's own dpotrf
/// tests a pivot with `ajj <= 0`, which a NaN passes, so a finite matrix
/// whose factor overflows comes back with NaN and info 0; cholesky calls
/// this on every answer, so both platforms refuse it.
/// @param lower L, column-major, order² values.
/// @param order Its order, at least 1.
/// @throws sq::core::Error when an entry is not finite or a diagonal entry
///         is not positive, its fix naming a scale.
/// @throws sq::core::PreconditionError when lower is not order² long.
void require_factor(std::span<const double> lower, std::size_t order);

} // namespace sq::linalg
