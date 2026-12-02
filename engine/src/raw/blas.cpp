/// @file
/// BLAS over Accelerate's CBLAS (macOS): the spans' sizes checked, then
/// their pointers handed to the library, the one place they are.
#include "raw/blas.hpp"

#include "core/expects.hpp"

#include <cstddef>
#include <limits>
#include <span>

#define ACCELERATE_NEW_LAPACK
#include <Accelerate/Accelerate.h> // IWYU pragma: keep (the framework, its parts in vecLib)

namespace sq::raw {

namespace {

/// Return `n` as the library's integer, which is 32 bits.
/// @param n A count or a dimension.
/// @return The same number.
/// @throws sq::core::PreconditionError when it does not fit.
__LAPACK_int blas_int(std::size_t n) {
    SQ_EXPECTS(n <= static_cast<std::size_t>(std::numeric_limits<__LAPACK_int>::max()));
    return static_cast<__LAPACK_int>(n);
}

} // namespace

void syrk_upper(std::span<const double> block, std::size_t rows, std::size_t columns,
                std::span<double> c) {
    SQ_EXPECTS(columns == 0 || rows <= block.size() / columns);
    SQ_EXPECTS(block.size() == rows * columns);
    SQ_EXPECTS(columns == 0 || columns <= c.size() / columns);
    SQ_EXPECTS(c.size() == columns * columns);
    if (rows == 0 || columns == 0) {
        return;
    }
    const auto n = blas_int(columns);
    const auto k = blas_int(rows);
    // C (n × n) += Aᵀ A, A being k × n with leading dimension k.
    cblas_dsyrk(CblasColMajor, CblasUpper, CblasTrans, n, k, 1.0, block.data(), k, 1.0, c.data(),
                n);
}

void rank_one_upper(double alpha, std::span<const double> x, std::span<double> c) {
    const auto columns = x.size();
    SQ_EXPECTS(columns == 0 || columns <= c.size() / columns);
    SQ_EXPECTS(c.size() == columns * columns);
    if (columns == 0) {
        return;
    }
    const auto n = blas_int(columns);
    cblas_dsyr(CblasColMajor, CblasUpper, n, alpha, x.data(), 1, c.data(), n);
}

void gemv_transposed(std::span<const double> block, std::size_t rows, std::size_t columns,
                     std::span<const double> y, std::span<double> out) {
    SQ_EXPECTS(columns == 0 || rows <= block.size() / columns);
    SQ_EXPECTS(block.size() == rows * columns);
    SQ_EXPECTS(y.size() == rows);
    SQ_EXPECTS(out.size() == columns);
    if (rows == 0 || columns == 0) {
        return;
    }
    const auto m = blas_int(rows);
    cblas_dgemv(CblasColMajor, CblasTrans, m, blas_int(columns), 1.0, block.data(), m, y.data(), 1,
                1.0, out.data(), 1);
}

void single_threaded_blas() noexcept {
    // -1 when the platform does not offer the choice: then there is
    // nothing to turn off.
    static_cast<void>(BLASSetThreading(BLAS_THREADING_SINGLE_THREADED));
}

} // namespace sq::raw
