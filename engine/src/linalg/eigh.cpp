/// @file
/// The eigen-decomposition over raw/lapack's dsyevd: a copy of the matrix
/// into the scratch, LAPACK on the copy, then the sign rule as the vectors
/// are written out. The benchmark's build adds dsyevr beside it
/// (SQ_LINALG_VARIANTS), finished alike.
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

namespace {

/// Put the eigenpairs in ascending order of value where LAPACK left them out
/// of it, each vector moving with its value: a selection sort, as LAPACK's
/// own dsteqr sorts (its label 160), which swaps the fewest vectors. It is not
/// stable on ties, which is harmless: the vectors of equal values span one
/// eigenspace, and the order is deterministic. Already ascending, nothing
/// moves.
/// @param p The order.
/// @param values The eigenvalues, finite.
/// @param vectors Their vectors, vector k at [k · p, k · p + p).
void ascending(std::size_t p, std::span<double> values, std::span<double> vectors) {
    if (std::ranges::is_sorted(values)) {
        return;
    }
    for (std::size_t i = 0; i + 1 < p; ++i) {
        const auto rest = values.subspan(i);
        const auto least = std::ranges::min_element(rest);
        if (least != rest.begin()) {
            const auto k = i + static_cast<std::size_t>(least - rest.begin());
            std::iter_swap(rest.begin(), least);
            std::ranges::swap_ranges(vectors.subspan(i * p, p), vectors.subspan(k * p, p));
        }
    }
}

/// Check what a driver answered, put it in ascending order, then write the
/// vectors out with the sign rule.
/// @param driver LAPACK's routine, for the message.
/// @param p The order.
/// @param info LAPACK's info.
/// @param values The eigenvalues it wrote, put in ascending order here.
/// @param from Its vectors, vector k at [k · p, k · p + p), moved with them.
/// @param to The vectors returned, the same layout.
/// @throws sq::core::Error when LAPACK did not converge, or a value is not
///         finite.
void finish(std::string_view driver, std::size_t p, int info, std::span<double> values,
            std::span<double> from, std::span<double> to) {
    // A negative info is an argument LAPACK refused, the workspace too
    // small among them: a bug of the caller's.
    SQ_EXPECTS(info >= 0);
    if (info > 0) {
        throw core::Error(
            std::format("sqlearn_eigh: LAPACK's {} did not converge on a {} × {} matrix", driver, p,
                        p),
            std::format("the algorithm failed to compute an eigenvalue (info {}), which "
                        "LAPACK's documentation calls rare",
                        info),
            "report the matrix to sqlearn's issues; meanwhile scale it, or add a small ridge "
            "(a + αI)");
    }
    // A matrix of finite values can have an eigenvalue past a double:
    // [[max, max], [max, max]]'s is 2 · max. dsyevd scales it back to
    // infinity; refused, never answered so.
    const auto finite = [](double v) { return std::isfinite(v); };
    if (!std::ranges::all_of(values, finite) || !std::ranges::all_of(from, finite)) {
        throw core::Error(
            std::format("sqlearn_eigh: an eigenvalue of the {} × {} matrix is not finite in a "
                        "double",
                        p, p),
            "the matrix's values are finite, but an eigenvalue (at most p times its largest "
            "value) is past ±1.8e308",
            "scale the matrix by a factor s that brings its values nearer 1 (s · a), whose "
            "eigenvalues are the true ones times s and whose eigenvectors are the same, and keep "
            "s beside it");
    }

    // LAPACK promises the values ascending when info is 0, but Accelerate's
    // dsyevd (and dsyev) can return them unsorted with info 0 on a badly
    // scaled matrix. Reference LAPACK's dsteqr has such a path: at its
    // iteration cap it returns before its sort, with info 0 when every
    // off-diagonal has deflated. The pairs themselves were within eigh's
    // bounds; only their order was wrong, and a permutation is exact
    // (engine/fuzz/corpus/linalg/eigenvalues_out_of_order).
    ascending(p, values, from);

    // The sign rule: each vector's entry of largest |·| positive, the first
    // such entry on a tie. A negation is exact.
    for (std::size_t k = 0; k < p; ++k) {
        const auto vector = from.subspan(k * p, p);
        const auto out = to.subspan(k * p, p);
        // max_element gives the first of the largest.
        const auto largest = std::ranges::max_element(
            vector, [](double x, double y) { return std::fabs(x) < std::fabs(y); });
        if (*largest < 0) {
            std::ranges::transform(vector, out.begin(), [](double v) { return -v; });
        } else {
            std::ranges::copy(vector, out.begin());
        }
    }
}

/// Check the sizes every driver shares.
/// @param a The matrix.
/// @param values The eigenvalues.
/// @param vectors The eigenvectors.
void expect_sizes(Square a, std::span<double> values, std::span<double> vectors) {
    const auto p = a.order;
    SQ_EXPECTS(p >= 1 && p <= max_columns);
    SQ_EXPECTS(a.values.size() == p * p);
    SQ_EXPECTS(values.size() == p);
    SQ_EXPECTS(vectors.size() == p * p);
}

} // namespace

ScratchSize eigh_scratch(std::size_t order) {
    SQ_EXPECTS(order <= max_columns);
    const auto lapack = raw::syevd_workspace(order);
    return {.doubles = (order * order) + lapack.doubles, .ints = lapack.ints};
}

void eigh(Square a, std::span<double> values, std::span<double> vectors, Scratch scratch) {
    expect_sizes(a, values, vectors);
    const auto p = a.order;
    const auto square = p * p;
    SQ_EXPECTS(scratch.doubles.size() > square);

    // LAPACK overwrites the matrix with the vectors: on the copy, so the
    // caller's matrix stays as it was.
    const auto copy = scratch.doubles.first(square);
    std::ranges::copy(a.values, copy.begin());
    const auto info =
        raw::syevd_upper(copy, p, values, scratch.doubles.subspan(square), scratch.ints);
    finish("dsyevd", p, info, values, copy, vectors);
}

#ifdef SQ_LINALG_VARIANTS
ScratchSize eigh_scratch(std::size_t order, EighDriver driver) {
    if (driver == EighDriver::divide_and_conquer) {
        return eigh_scratch(order);
    }
    SQ_EXPECTS(order <= max_columns);
    const auto lapack = raw::syevr_workspace(order);
    return {.doubles = (2 * order * order) + lapack.doubles, .ints = (2 * order) + lapack.ints};
}

void eigh(Square a, std::span<double> values, std::span<double> vectors, Scratch scratch,
          EighDriver driver) {
    if (driver == EighDriver::divide_and_conquer) {
        eigh(a, values, vectors, scratch);
        return;
    }
    expect_sizes(a, values, vectors);
    const auto p = a.order;
    const auto square = p * p;
    SQ_EXPECTS(scratch.doubles.size() > 2 * square);
    SQ_EXPECTS(scratch.ints.size() > 2 * p);

    // dsyevr destroys the matrix and writes the vectors apart: a copy, and
    // the vectors' own block.
    const auto copy = scratch.doubles.first(square);
    const auto z = scratch.doubles.subspan(square, square);
    std::ranges::copy(a.values, copy.begin());
    const auto info =
        raw::syevr_upper(copy, p, values, z, scratch.ints.first(2 * p),
                         scratch.doubles.subspan(2 * square), scratch.ints.subspan(2 * p));
    finish("dsyevr", p, info, values, z, vectors);
}
#endif

} // namespace sq::linalg
