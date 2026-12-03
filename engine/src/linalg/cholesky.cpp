/// @file
/// The Cholesky factor over raw/lapack's dpotrf: the matrix copied into the
/// answer, LAPACK on it, then the upper triangle zeroed.
#include "linalg/cholesky.hpp"

#include "core/expects.hpp"
#include "linalg/matrix.hpp"
#include "raw/lapack.hpp"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <format>
#include <span>
#include <string>

namespace sq::linalg {

ScratchSize cholesky_scratch(std::size_t order) {
    SQ_EXPECTS(order <= max_columns);
    return {.doubles = 0, .ints = 0};
}

void cholesky(Square a, std::span<double> lower, Scratch /*scratch*/) {
    const auto p = a.order;
    SQ_EXPECTS(p >= 1 && p <= max_columns);
    const auto square = p * p;
    SQ_EXPECTS(a.values.size() == square);
    SQ_EXPECTS(lower.size() == square);

    std::ranges::copy(a.values, lower.begin());
    const auto info = raw::potrf_lower(lower, p);
    // A negative info is an argument LAPACK refused: a bug of the caller's.
    SQ_EXPECTS(info >= 0);
    if (info > 0) {
        throw core::Error(
            std::format("sqlearn_cholesky: the {} × {} matrix is not positive definite", p, p),
            std::format("its leading minor {} (the top-left {} × {} block) is not positive, as "
                        "LAPACK's dpotrf found it, so no L with A = L Lᵀ exists",
                        info, info, info),
            "if the matrix is positive semi-definite (a Gram matrix of columns that depend on "
            "each other), add a small ridge (a + αI); to see its eigenvalues, decompose it with "
            "sqlearn_eigh, which takes any symmetric matrix");
    }
    require_factor(lower, p);
    // dpotrf leaves the upper triangle as it was: zeroed, column by column.
    for (std::size_t j = 1; j < p; ++j) {
        std::ranges::fill(lower.subspan(j * p, j), 0.0);
    }
}

void require_factor(std::span<const double> lower, std::size_t order) {
    SQ_EXPECTS(order >= 1 && order <= lower.size() / order);
    SQ_EXPECTS(lower.size() == order * order);
    for (std::size_t j = 0; j < order; ++j) {
        const auto column = lower.subspan((j * order) + j, order - j);
        // !(x > 0) is true of a NaN too.
        const bool pivot = column.front() > 0;
        const bool finite = std::ranges::all_of(column, [](double v) { return std::isfinite(v); });
        if (pivot && finite) {
            continue;
        }
        throw core::Error(
            std::format("sqlearn_cholesky: the factor of the {} × {} matrix is not finite in a "
                        "double",
                        order, order),
            std::format("LAPACK's dpotrf answered, but column {} of L holds a NaN, an infinity "
                        "or a pivot that is not positive: the matrix's values are finite, but a "
                        "step of the factor is past ±1.8e308",
                        j + 1),
            "scale the matrix by a factor s that brings its values nearer 1 (s · a), whose "
            "factor is the true one times √s; or, if it may not be positive definite, decompose "
            "it with sqlearn_eigh");
    }
}

} // namespace sq::linalg
