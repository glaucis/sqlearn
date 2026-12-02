/// @file
/// BLAS, the matrix products sqlearn's kernels call, over spans: the one
/// place their pointers meet the library (ADR 0065). Accelerate's CBLAS on
/// macOS; every matrix is column-major, double, and stored whole (p × p for
/// a symmetric one, of which these calls read and write the upper triangle
/// alone). The header names no library, so the same callers build against
/// another one.
#pragma once

#include <cstddef>
#include <span>

namespace sq::raw {

/// Add block^T block to `c`'s upper triangle: c(i, j) += Σ_r block(r, i)
/// block(r, j) for i ≤ j. The lower triangle is left as it was.
/// @param block The block, column-major, `rows` × `columns`, leading
///        dimension `rows`: exactly rows · columns values.
/// @param rows The block's rows; 0 adds nothing.
/// @param columns The block's columns, and c's order.
/// @param c A columns × columns matrix, column-major.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes (2^31 − 1).
void syrk_upper(std::span<const double> block, std::size_t rows, std::size_t columns,
                std::span<double> c);

/// Add alpha x x^T to `c`'s upper triangle: c(i, j) += alpha x(i) x(j) for
/// i ≤ j. The lower triangle is left as it was.
/// @param alpha The factor.
/// @param x A vector of c's order.
/// @param c An x.size() × x.size() matrix, column-major.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
void rank_one_upper(double alpha, std::span<const double> x, std::span<double> c);

/// Add block^T y to `out`: out(j) += Σ_r block(r, j) y(r).
/// @param block The block, column-major, `rows` × `columns`, leading
///        dimension `rows`: exactly rows · columns values.
/// @param rows The block's rows, and y's length; 0 adds nothing.
/// @param columns The block's columns, and out's length.
/// @param y A vector of `rows` values.
/// @param out A vector of `columns` values.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
void gemv_transposed(std::span<const double> block, std::size_t rows, std::size_t columns,
                     std::span<const double> y, std::span<double> out);

/// Make the calling thread's BLAS calls single-threaded, so that DuckDB's
/// threads are the only parallelism (ADR 0063). Accelerate keeps the setting
/// per thread (BLASSetThreading), so each thread that calls BLAS calls this
/// first; it is cheap enough to call before every block. A no-op where the
/// library is built without threads.
void single_threaded_blas() noexcept;

} // namespace sq::raw
