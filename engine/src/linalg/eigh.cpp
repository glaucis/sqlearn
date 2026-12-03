/// @file
/// The eigen-decomposition over raw/lapack's dsyevd: a copy of the matrix
/// into the scratch, LAPACK on the copy, then the sign rule as the vectors
/// are written out.
#include "linalg/eigh.hpp"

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

ScratchSize eigh_scratch(std::size_t order) {
    SQ_EXPECTS(order <= max_columns);
    const auto lapack = raw::syevd_workspace(order);
    return {.doubles = (order * order) + lapack.doubles, .ints = lapack.ints};
}

void eigh(Square a, std::span<double> values, std::span<double> vectors, Scratch scratch) {
    const auto p = a.order;
    SQ_EXPECTS(p >= 1 && p <= max_columns);
    const auto square = p * p;
    SQ_EXPECTS(a.values.size() == square);
    SQ_EXPECTS(values.size() == p);
    SQ_EXPECTS(vectors.size() == square);
    SQ_EXPECTS(scratch.doubles.size() > square);

    // LAPACK overwrites the matrix with the vectors: on the copy, so the
    // caller's matrix stays as it was.
    const auto copy = scratch.doubles.first(square);
    std::ranges::copy(a.values, copy.begin());
    const auto info =
        raw::syevd_upper(copy, p, values, scratch.doubles.subspan(square), scratch.ints);
    // A negative info is an argument LAPACK refused, the workspace too
    // small among them: a bug of the caller's.
    SQ_EXPECTS(info >= 0);
    if (info > 0) {
        throw core::Error(
            std::format("sqlearn_eigh: LAPACK's dsyevd did not converge on a {} × {} matrix", p, p),
            std::format("the divide and conquer failed to compute an eigenvalue of a "
                        "submatrix (info {}), which LAPACK's documentation calls rare",
                        info),
            "report the matrix to sqlearn's issues; meanwhile scale it, or add a small ridge "
            "(a + αI)");
    }

    // The sign rule: each vector's entry of largest |·| positive, the first
    // such entry on a tie. A negation is exact.
    for (std::size_t k = 0; k < p; ++k) {
        const auto from = copy.subspan(k * p, p);
        const auto to = vectors.subspan(k * p, p);
        // max_element gives the first of the largest.
        const auto largest = std::ranges::max_element(
            from, [](double x, double y) { return std::fabs(x) < std::fabs(y); });
        if (*largest < 0) {
            std::ranges::transform(from, to.begin(), [](double v) { return -v; });
        } else {
            std::ranges::copy(from, to.begin());
        }
    }
}

} // namespace sq::linalg
