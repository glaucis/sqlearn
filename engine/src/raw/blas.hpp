/// @file
/// BLAS, the matrix products sqlearn's kernels call, over spans: the one
/// place their pointers meet the library (ADR 0065). Accelerate's CBLAS on
/// macOS, OpenBLAS's on Linux; every matrix is column-major, double, and
/// stored whole (p × p for a symmetric one, of which these calls read and
/// write the upper triangle alone). The header names no library, so the same
/// callers build against another one.
#pragma once

#include <cstddef>
#include <span>

namespace sq::raw {

/// The most threads that may call BLAS at once (spec §4.3 of
/// docs/specs/archived/native-engine-phase-2.md, "The libraries' own scratch"):
/// OpenBLAS keeps a work buffer per calling thread, 512 of them before it
/// writes to stderr and 1,024 before it hands back none and the call crashes.
/// Accelerate's scratch is its own and undocumented; the same bound holds on
/// every platform, so a query that runs on one runs on all.
inline constexpr std::size_t max_calling_threads = 512;

/// What a product does with its output: adds to what it holds, or
/// overwrites it, reading nothing of it (BLAS's beta 1 or 0), so a block's
/// own sums start from its own products alone, whatever the memory held.
enum class Output : unsigned char {
    /// Add the product to the output: beta 1.
    add,
    /// Overwrite the output with the product: beta 0.
    overwrite,
};

/// Add block^T block to `c`'s upper triangle, or overwrite it with that:
/// c(i, j) (+)= Σ_r block(r, i) block(r, j) for i ≤ j. The lower triangle is
/// left as it was.
/// @param block The block, column-major, `rows` × `columns`, leading
///        dimension `rows`: exactly rows · columns values.
/// @param rows The block's rows; 0 adds nothing, or overwrites with zeros.
/// @param columns The block's columns, and c's order.
/// @param c A columns × columns matrix, column-major.
/// @param output Whether the product is added to `c` or overwrites it.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes (2^31 − 1).
void syrk_upper(std::span<const double> block, std::size_t rows, std::size_t columns,
                std::span<double> c, Output output);

/// Add alpha x x^T to `c`'s upper triangle: c(i, j) += alpha x(i) x(j) for
/// i ≤ j. The lower triangle is left as it was.
/// @param alpha The factor.
/// @param x A vector of c's order.
/// @param c An x.size() × x.size() matrix, column-major.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
void rank_one_upper(double alpha, std::span<const double> x, std::span<double> c);

/// Add block^T y to `out`, or overwrite it with that: out(j) (+)= Σ_r
/// block(r, j) y(r).
/// @param block The block, column-major, `rows` × `columns`, leading
///        dimension `rows`: exactly rows · columns values.
/// @param rows The block's rows, and y's length; 0 adds nothing, or
///        overwrites with zeros.
/// @param columns The block's columns, and out's length.
/// @param y A vector of `rows` values.
/// @param out A vector of `columns` values.
/// @param output Whether the product is added to `out` or overwrites it.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
void gemv_transposed(std::span<const double> block, std::size_t rows, std::size_t columns,
                     std::span<const double> y, std::span<double> out, Output output);

/// Make the calling thread's BLAS calls single-threaded, so that DuckDB's
/// threads are the only parallelism (ADR 0063). Accelerate keeps the setting
/// per thread (BLASSetThreading), so each thread that calls BLAS calls this
/// first; it is cheap enough to call before every block. A no-op where the
/// library is built without threads: OpenBLAS on Linux.
void single_threaded_blas() noexcept;

#ifdef SQ_LINALG_VARIANTS
/// Overwrite `c` with the product a b of two n × n matrices (dgemm), for the
/// benchmark's checks of its answers alone: the development copy, never the
/// module users get.
/// @param a The left matrix, column-major, exactly n · n values.
/// @param b The right matrix, column-major, exactly n · n values.
/// @param n The order.
/// @param c The product, column-major, exactly n · n values, overwritten.
/// @throws sq::core::PreconditionError when a size disagrees, or a count is
///         past what the library takes.
void multiply(std::span<const double> a, std::span<const double> b, std::size_t n,
              std::span<double> c);
#endif

} // namespace sq::raw
