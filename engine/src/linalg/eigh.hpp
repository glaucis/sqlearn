/// @file
/// The eigen-decomposition of a symmetric matrix, A = V Λ Vᵀ, by LAPACK's
/// divide and conquer (dsyevd), numpy's own driver: the values ascending, as
/// computed (a rank-deficient Gram matrix's tiny negatives kept), and each
/// vector's sign fixed so its entry of largest absolute value is positive,
/// the first such entry on a tie, scikit-learn's PCA rule
/// (docs/specs/native-engine-phase-3a.md §4.1). The pure core of
/// sqlearn_eigh: it knows nothing of DuckDB, whose buffer manager holds the
/// memory.
#pragma once

#include "linalg/matrix.hpp"

#include <cstddef>
#include <span>
#ifdef SQ_LINALG_VARIANTS
#include <cstdint>
#endif

namespace sq::linalg {

/// Return the working memory eigh needs for a matrix of `order`: the copy
/// LAPACK overwrites (order² doubles), then LAPACK's own workspace, as it
/// reports it.
/// @param order The matrix's order, at most max_columns.
/// @return The doubles and integers.
/// @throws sq::core::PreconditionError when the order is past max_columns.
[[nodiscard]] ScratchSize eigh_scratch(std::size_t order);

/// Compute the eigenvalues and eigenvectors of `a`, reading its upper
/// triangle. Refusing a matrix that is not one (require_order,
/// require_finite, require_symmetric) is the caller's, first.
/// @param a The matrix, of order 1 to max_columns, finite and symmetric.
/// @param values The eigenvalues, ascending: exactly a.order values,
///        overwritten.
/// @param vectors The eigenvectors, orthonormal, vector k at
///        [k · p, k · p + p), its sign fixed by the rule: exactly a.order²
///        values, overwritten.
/// @param scratch At least eigh_scratch(a.order), overwritten.
/// @throws sq::core::Error when LAPACK does not converge, or an eigenvalue
///         or a vector's entry is not finite in a double (an eigenvalue of
///         a finite matrix can be past ±1.8e308); its fix names scaling.
/// @throws sq::core::PreconditionError when a size disagrees, or the order
///         is not 1 to max_columns.
void eigh(Square a, std::span<double> values, std::span<double> vectors, Scratch scratch);

#ifdef SQ_LINALG_VARIANTS
/// The LAPACK drivers the benchmark compares (a preset's build alone, never
/// the module users get): dsyevd, which eigh uses, and MRRR.
enum class EighDriver : std::uint8_t {
    /// dsyevd, the divide and conquer: numpy's driver, and eigh's.
    divide_and_conquer,
    /// dsyevr, MRRR.
    mrrr,
};

/// Return the working memory eigh needs by `driver`: eigh_scratch(order)
/// for divide_and_conquer; for mrrr, two copies of order² doubles, then
/// dsyevr's workspace, and its 2 · order support integers before its own.
/// @param order The matrix's order, at most max_columns.
/// @param driver Which driver.
/// @return The doubles and integers.
/// @throws sq::core::PreconditionError when the order is past max_columns.
[[nodiscard]] ScratchSize eigh_scratch(std::size_t order, EighDriver driver);

/// eigh by `driver`, with its checks, refusals and sign rule.
/// @param a As eigh's.
/// @param values As eigh's.
/// @param vectors As eigh's.
/// @param scratch At least eigh_scratch(a.order, driver), overwritten.
/// @param driver Which driver.
/// @throws sq::core::Error as eigh does.
/// @throws sq::core::PreconditionError as eigh does.
void eigh(Square a, std::span<double> values, std::span<double> vectors, Scratch scratch,
          EighDriver driver);
#endif

} // namespace sq::linalg
