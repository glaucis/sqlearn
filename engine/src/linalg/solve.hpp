/// @file
/// A x = b and A⁻¹ of a square matrix, any, not only symmetric, each
/// answered with LAPACK's estimate of its reciprocal condition number in
/// the 1-norm (rcond: 1 is perfect, near ε means about no digit is right).
/// solve is LAPACK's expert driver (dgesvx: equilibration, LU with partial
/// pivoting, one step of refinement); inv is dgetrf, dgecon, then dgetri.
/// The two rconds are of different matrices: solve's is that of the
/// equilibrated matrix, the one that bounds solve's own error; inv's is
/// that of A itself. For a matrix of unlike row or column scales they
/// differ: [[1, 1e20], [1, 1]] gives 0.25 from solve and about 1e-20 from
/// inv. An ill-conditioned matrix is answered, with its rcond. Refused: an
/// exactly singular matrix (a zero pivot), naming its column; an rcond of 0
/// or NaN, which for solve is singular to working precision and for inv a
/// condition that cannot be estimated in doubles; an rcond that is
/// infinite or past 1, for both a condition that cannot be estimated in
/// doubles; an answer that is not finite in a double; and for inv an
/// inverse with a subnormal entry (diag(max, max) among them, refused so on
/// every platform) (docs/specs/native-engine-phase-3a.md §4.1,
/// §4.2). The pure core of sqlearn_solve and sqlearn_inv: it knows nothing of DuckDB, whose buffer
/// manager holds the memory.
#pragma once

#include "linalg/matrix.hpp"

#include <cstddef>
#include <span>
#ifdef SQ_LINALG_VARIANTS
#include <cstdint>
#endif

namespace sq::linalg {

/// Return the working memory solve needs for a matrix of `order` and `rhs`
/// right-hand sides: the copies LAPACK overwrites (order² and order · rhs
/// doubles), then LAPACK's own workspace.
/// @param order The matrix's order, at most max_columns.
/// @param rhs How many right-hand sides.
/// @return The doubles and integers.
/// @throws sq::core::PreconditionError when the order is past max_columns.
[[nodiscard]] ScratchSize solve_scratch(std::size_t order, std::size_t rhs);

/// Solve A x = b for each right-hand side. Refusing a matrix that is not
/// one (require_order, require_finite) is the caller's, first, as is
/// checking b.
/// @param a The matrix, of order 1 to max_columns, finite.
/// @param b The right-hand sides, column-major p × rhs: right-hand side k
///        at [k · p, k · p + p), finite.
/// @param rhs How many right-hand sides, at least 1.
/// @param x The solutions, laid out as b: exactly p · rhs values,
///        overwritten.
/// @param scratch At least solve_scratch(a.order, rhs), overwritten.
/// @return The rcond of the equilibrated matrix (not of A: see the file's
///         comment), above 0.
/// @throws sq::core::Error when the matrix is singular or an answer is not
///         finite.
/// @throws sq::core::PreconditionError when a size disagrees, or the order
///         is not 1 to max_columns.
double solve(Square a, std::span<const double> b, std::size_t rhs, std::span<double> x,
             Scratch scratch);

#ifdef SQ_LINALG_VARIANTS
/// The LAPACK drivers the benchmark compares (a preset's build alone, never
/// the module users get): dgesvx, which solve uses, and numpy's dgesv with
/// dgecon for the rcond.
enum class SolveDriver : std::uint8_t {
    /// dgesvx, the expert driver: solve's.
    expert,
    /// dgetrf, dgecon and dgetrs: dgesv and the rcond, no equilibration
    /// nor refinement. Its rcond is A's own, as inv's.
    plain,
};

/// Return the working memory solve needs by `driver`: solve_scratch for
/// expert; for plain, the LU's copy (order² doubles) then dgecon's work,
/// and the pivots then dgecon's integers.
/// @param order The matrix's order, at most max_columns.
/// @param rhs How many right-hand sides.
/// @param driver Which driver.
/// @return The doubles and integers.
/// @throws sq::core::PreconditionError when the order is past max_columns.
[[nodiscard]] ScratchSize solve_scratch(std::size_t order, std::size_t rhs, SolveDriver driver);

/// solve by `driver`, with its refusals.
/// @param a As solve's.
/// @param b As solve's.
/// @param rhs As solve's.
/// @param x As solve's.
/// @param scratch At least solve_scratch(a.order, rhs, driver).
/// @param driver Which driver.
/// @return The rcond: the equilibrated matrix's for expert, A's for plain.
/// @throws sq::core::Error as solve does.
/// @throws sq::core::PreconditionError as solve does.
double solve(Square a, std::span<const double> b, std::size_t rhs, std::span<double> x,
             Scratch scratch, SolveDriver driver);
#endif

/// Return the working memory inv needs for a matrix of `order`: LAPACK's
/// workspace for dgetri and dgecon, and the pivots; the LU is made in the
/// answer itself.
/// @param order The matrix's order, at most max_columns.
/// @return The doubles and integers.
/// @throws sq::core::PreconditionError when the order is past max_columns.
[[nodiscard]] ScratchSize inv_scratch(std::size_t order);

/// Compute A⁻¹. Refusing a matrix that is not one (require_order,
/// require_finite) is the caller's, first.
/// @param a The matrix, of order 1 to max_columns, finite.
/// @param out A⁻¹, column-major: exactly a.order² values, overwritten.
/// @param scratch At least inv_scratch(a.order), overwritten.
/// @return The rcond of A itself, in (0, 1].
/// @throws sq::core::Error when the matrix is singular, its condition cannot
///         be estimated in doubles, or its inverse is not finite or has a
///         subnormal entry.
/// @throws sq::core::PreconditionError when a size disagrees, or the order
///         is not 1 to max_columns.
double inv(Square a, std::span<double> out, Scratch scratch);

} // namespace sq::linalg
