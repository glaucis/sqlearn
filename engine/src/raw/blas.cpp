/// @file
/// BLAS over a CBLAS: Accelerate's on macOS, OpenBLAS's on Linux
/// (engine/cmake/blas.cmake). The spans' sizes checked, then their pointers
/// handed to the library, the one place they are. The same code for both:
/// only the header, the library's integer and the threading call differ.
#include "raw/blas.hpp"

#include "core/expects.hpp"

#include <algorithm>
#include <cstddef>
#include <limits>
#include <span>
#include <type_traits>

#if defined(__APPLE__)
#define ACCELERATE_NEW_LAPACK
#include <Accelerate/Accelerate.h> // IWYU pragma: keep (the framework, its parts in vecLib)
#else
#include <cblas.h>           // IWYU pragma: keep (OpenBLAS's)
#include <openblas_config.h> // its blasint
#endif

namespace sq::raw {

namespace {

/// The library's integer: 32 bits in both, Accelerate's __LAPACK_int and
/// OpenBLAS's blasint (built without INTERFACE64).
using BlasInt = int;
#if defined(__APPLE__)
static_assert(std::is_same_v<__LAPACK_int, BlasInt>);
#else
static_assert(std::is_same_v<blasint, BlasInt>);
#endif

/// Return `n` as the library's integer, which is 32 bits.
/// @param n A count or a dimension.
/// @return The same number.
/// @throws sq::core::PreconditionError when it does not fit.
BlasInt blas_int(std::size_t n) {
    SQ_EXPECTS(n <= static_cast<std::size_t>(std::numeric_limits<BlasInt>::max()));
    return static_cast<BlasInt>(n);
}

/// Return BLAS's beta for `output`.
/// @param output Whether a product adds to its output or overwrites it.
/// @return 1 or 0.
double beta_of(Output output) {
    return output == Output::add ? 1.0 : 0.0;
}

} // namespace

void syrk_upper(std::span<const double> block, std::size_t rows, std::size_t columns,
                std::span<double> c, Output output) {
    // The library's limit first, so a count past it is refused as that
    // whatever the spans hold; then the sizes, each product checked by
    // division before it is compared.
    const auto n = blas_int(columns);
    const auto k = blas_int(rows);
    SQ_EXPECTS(columns == 0 || rows <= block.size() / columns);
    SQ_EXPECTS(block.size() == rows * columns);
    SQ_EXPECTS(columns == 0 || columns <= c.size() / columns);
    SQ_EXPECTS(c.size() == columns * columns);
    if (columns == 0) {
        return;
    }
    if (rows == 0) {
        // No product: the upper triangle overwritten is zero. Not BLAS's
        // call: a leading dimension of 0 rows is one it refuses.
        if (output == Output::overwrite) {
            for (std::size_t j = 0; j < columns; ++j) {
                std::ranges::fill(c.subspan(j * columns, j + 1), 0.0);
            }
        }
        return;
    }
    // C (n × n) = Aᵀ A + beta C, A being k × n with leading dimension k; C
    // is not read when beta is 0.
    cblas_dsyrk(CblasColMajor, CblasUpper, CblasTrans, n, k, 1.0, block.data(), k, beta_of(output),
                c.data(), n);
}

void rank_one_upper(double alpha, std::span<const double> x, std::span<double> c) {
    const auto columns = x.size();
    const auto n = blas_int(columns);
    SQ_EXPECTS(columns == 0 || columns <= c.size() / columns);
    SQ_EXPECTS(c.size() == columns * columns);
    if (columns == 0) {
        return;
    }
    cblas_dsyr(CblasColMajor, CblasUpper, n, alpha, x.data(), 1, c.data(), n);
}

void gemv_transposed(std::span<const double> block, std::size_t rows, std::size_t columns,
                     std::span<const double> y, std::span<double> out, Output output) {
    const auto m = blas_int(rows);
    const auto n = blas_int(columns);
    SQ_EXPECTS(columns == 0 || rows <= block.size() / columns);
    SQ_EXPECTS(block.size() == rows * columns);
    SQ_EXPECTS(y.size() == rows);
    SQ_EXPECTS(out.size() == columns);
    if (columns == 0) {
        return;
    }
    if (rows == 0) {
        if (output == Output::overwrite) {
            std::ranges::fill(out, 0.0);
        }
        return;
    }
    // out = Aᵀ y + beta out; out is not read when beta is 0.
    cblas_dgemv(CblasColMajor, CblasTrans, m, n, 1.0, block.data(), m, y.data(), 1, beta_of(output),
                out.data(), 1);
}

void single_threaded_blas() noexcept {
#if defined(__APPLE__)
    // -1 when the platform does not offer the choice: then there is
    // nothing to turn off.
    static_cast<void>(BLASSetThreading(BLAS_THREADING_SINGLE_THREADED));
#else
    // OpenBLAS is built without threads of its own (USE_THREAD=0): there is
    // nothing to turn off.
#endif
}

#ifdef SQ_LINALG_VARIANTS
void multiply(std::span<const double> a, std::span<const double> b, std::size_t n,
              std::span<double> c) {
    const auto order = blas_int(n);
    SQ_EXPECTS(n == 0 || n <= a.size() / n);
    SQ_EXPECTS(a.size() == n * n);
    SQ_EXPECTS(b.size() == n * n);
    SQ_EXPECTS(c.size() == n * n);
    if (n == 0) {
        return;
    }
    cblas_dgemm(CblasColMajor, CblasNoTrans, CblasNoTrans, order, order, order, 1.0, a.data(),
                order, b.data(), order, 0.0, c.data(), order);
}
#endif

} // namespace sq::raw
