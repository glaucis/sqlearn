/// @file
/// solve over raw/lapack's dgesvx, on copies of the matrix and b in the
/// scratch; inv over dgetrf, dgecon and dgetri, the LU made in the answer.
/// Both refuse alike: an exact zero pivot, an rcond of 0 or NaN, an answer
/// that is not finite.
#include "linalg/solve.hpp"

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

/// Refuse a matrix whose LU has an exact zero pivot in `column`.
/// @param function The SQL function's name.
/// @param p The matrix's order.
/// @param column The pivot's column, 1-based: LAPACK's info.
/// @throws sq::core::Error always.
[[noreturn]] void singular(std::string_view function, std::size_t p, int column) {
    throw core::Error(
        std::format("{}: the {} × {} matrix is singular", function, p, p),
        std::format("its LU with partial pivoting has an exact zero pivot in column {}: that "
                    "column is, to the last bit, a combination of the columns before it, so "
                    "no answer exists",
                    column),
        std::format("drop column {} (or the column it repeats), or add a small ridge (a + αI)",
                    column));
}

/// Refuse solve's matrix when its rcond is 0 or NaN: singular to working
/// precision once equilibrated, with no zero pivot to name.
/// @param function The SQL function's name.
/// @param p The matrix's order.
/// @param rcond The rcond LAPACK estimated.
/// @throws sq::core::Error always.
[[noreturn]] void singular_rcond(std::string_view function, std::size_t p, double rcond) {
    throw core::Error(
        std::format("{}: the {} × {} matrix is singular to working precision", function, p, p),
        std::format("its reciprocal condition number (rcond) is {}: no digit of an answer would "
                    "be right",
                    rcond),
        "scale the matrix so its values are nearer 1 and its columns alike in size, drop the "
        "columns that depend on others, or add a small ridge (a + αI)");
}

/// Refuse inv's matrix when dgecon's rcond is 0 or NaN with no zero pivot:
/// the estimate of ‖A⁻¹‖₁ left a double's range, whether because the
/// matrix or its inverse has entries past the normal doubles (diag(max,
/// max), whose rcond is 1, among them) or because it is that near singular.
/// @param p The matrix's order.
/// @param rcond The rcond LAPACK estimated.
/// @throws sq::core::Error always.
[[noreturn]] void inv_out_of_range(std::size_t p, double rcond) {
    throw core::Error(
        std::format("sqlearn_inv: the {} × {} matrix's condition cannot be estimated in doubles", p,
                    p),
        std::format("LAPACK's dgecon gave an rcond of {}: its estimate of the inverse's norm left "
                    "a double's range, because the matrix or its inverse has entries past the "
                    "normal doubles (below 2.2e-308 or above 1.8e308), or because the matrix is "
                    "that near singular",
                    rcond),
        "scale the matrix first, by a factor s that brings its values nearer 1 (s · a, whose "
        "inverse is the true one divided by s); if it is still refused, the matrix is singular "
        "to working precision: drop the columns that depend on others, or add a small ridge "
        "(a + αI)");
}

/// Refuse a matrix whose 1-norm overflows a double: its rcond cannot be
/// estimated.
/// @param function The SQL function's name.
/// @param p The matrix's order.
/// @throws sq::core::Error always.
[[noreturn]] void norm_overflows(std::string_view function, std::size_t p) {
    throw core::Error(
        std::format("{}: the {} × {} matrix's 1-norm is past a double", function, p, p),
        "its largest absolute column sum is past ±1.8e308, so its condition number cannot be "
        "estimated",
        "scale the matrix by a factor s that brings its values nearer 1 (s · a), whose inverse "
        "is the true one divided by s, and keep s beside it");
}

/// Refuse an answer with a value that is not finite: past a double's range,
/// though the matrix is not singular.
/// @param function The SQL function's name.
/// @param values The answer.
/// @param answer What the answer is, for the message.
/// @param rcond The matrix's rcond.
/// @throws sq::core::Error when a value is not finite.
void require_finite_answer(std::string_view function, std::span<const double> values,
                           std::string_view answer, double rcond) {
    if (std::ranges::all_of(values, [](double v) { return std::isfinite(v); })) {
        return;
    }
    throw core::Error(
        std::format("{}: the {} is not finite in a double", function, answer),
        std::format("an entry of the {} is past ±1.8e308 or NaN: the matrix's values are too "
                    "small or too large for its answer (rcond {})",
                    answer, rcond),
        "scale the matrix by a factor s (s · a), whose answer is the true one divided by s, and "
        "keep s beside it; or add a small ridge (a + αI)");
}

} // namespace

ScratchSize solve_scratch(std::size_t order, std::size_t rhs) {
    SQ_EXPECTS(order <= max_columns);
    const auto lapack = raw::gesvx_workspace(order, rhs);
    return {.doubles = (order * order) + (order * rhs) + lapack.doubles, .ints = lapack.ints};
}

double solve(Square a, std::span<const double> b, std::size_t rhs, std::span<double> x,
             Scratch scratch) {
    constexpr std::string_view function = "sqlearn_solve";
    const auto p = a.order;
    SQ_EXPECTS(p >= 1 && p <= max_columns);
    const auto square = p * p;
    SQ_EXPECTS(a.values.size() == square);
    SQ_EXPECTS(rhs >= 1 && rhs <= b.size() / p);
    SQ_EXPECTS(b.size() == p * rhs);
    SQ_EXPECTS(x.size() == p * rhs);
    SQ_EXPECTS(scratch.doubles.size() >= square + b.size());

    // dgesvx overwrites the matrix and b with their equilibrated forms: on
    // copies, so the caller's stay as they were.
    const auto a_copy = scratch.doubles.first(square);
    const auto b_copy = scratch.doubles.subspan(square, b.size());
    std::ranges::copy(a.values, a_copy.begin());
    std::ranges::copy(b, b_copy.begin());
    const auto got = raw::gesvx(a_copy, p, b_copy, rhs, x,
                                scratch.doubles.subspan(square + b.size()), scratch.ints);
    // A negative info is an argument LAPACK refused, the workspace too
    // small among them: a bug of the caller's.
    SQ_EXPECTS(got.info >= 0);
    // info = p + 1 is an rcond below ε, x computed: answered, with it.
    if (got.info > 0 && static_cast<std::size_t>(got.info) <= p) {
        singular(function, p, got.info);
    }
    if (!(got.rcond > 0)) {
        singular_rcond(function, p, got.rcond);
    }
    require_finite_answer(function, x, "solution x", got.rcond);
    return got.rcond;
}

ScratchSize inv_scratch(std::size_t order) {
    SQ_EXPECTS(order <= max_columns);
    const auto con = raw::gecon_workspace(order);
    return {.doubles = std::max(raw::getri_workspace(order), con.doubles),
            .ints = order + con.ints};
}

double inv(Square a, std::span<double> out, Scratch scratch) {
    constexpr std::string_view function = "sqlearn_inv";
    const auto p = a.order;
    SQ_EXPECTS(p >= 1 && p <= max_columns);
    SQ_EXPECTS(a.values.size() == p * p);
    SQ_EXPECTS(out.size() == p * p);
    SQ_EXPECTS(scratch.ints.size() > p);

    // dgecon wants the norm of the matrix before it is factored.
    const double anorm = raw::lange_one(a.values, p);
    if (!std::isfinite(anorm)) {
        norm_overflows(function, p);
    }
    std::ranges::copy(a.values, out.begin());
    const auto pivots = scratch.ints.first(p);
    const auto info = raw::getrf(out, p, pivots);
    SQ_EXPECTS(info >= 0);
    if (info > 0) {
        singular(function, p, info);
    }
    const double rcond = raw::gecon_one(out, p, anorm, scratch.doubles, scratch.ints.subspan(p));
    if (!(rcond > 0)) {
        inv_out_of_range(p, rcond);
    }
    const auto inverted = raw::getri(out, p, pivots, scratch.doubles);
    // getri's info > 0 is a zero pivot, which getrf has already refused.
    SQ_EXPECTS(inverted == 0);
    require_finite_answer(function, out, "inverse", rcond);
    return rcond;
}

#ifdef SQ_LINALG_VARIANTS
ScratchSize solve_scratch(std::size_t order, std::size_t rhs, SolveDriver driver) {
    if (driver == SolveDriver::expert) {
        return solve_scratch(order, rhs);
    }
    SQ_EXPECTS(order <= max_columns);
    const auto con = raw::gecon_workspace(order);
    return {.doubles = (order * order) + con.doubles, .ints = order + con.ints};
}

double solve(Square a, std::span<const double> b, std::size_t rhs, std::span<double> x,
             Scratch scratch, SolveDriver driver) {
    if (driver == SolveDriver::expert) {
        return solve(a, b, rhs, x, scratch);
    }
    constexpr std::string_view function = "sqlearn_solve";
    const auto p = a.order;
    SQ_EXPECTS(p >= 1 && p <= max_columns);
    const auto square = p * p;
    SQ_EXPECTS(a.values.size() == square);
    SQ_EXPECTS(rhs >= 1 && rhs <= b.size() / p);
    SQ_EXPECTS(b.size() == p * rhs);
    SQ_EXPECTS(x.size() == p * rhs);
    SQ_EXPECTS(scratch.doubles.size() > square);
    SQ_EXPECTS(scratch.ints.size() > p);

    // dgesv as numpy calls it (dgetrf, then dgetrs on b in place), with
    // dgecon for the rcond dgesv does not give.
    const double anorm = raw::lange_one(a.values, p);
    if (!std::isfinite(anorm)) {
        norm_overflows(function, p);
    }
    const auto lu = scratch.doubles.first(square);
    std::ranges::copy(a.values, lu.begin());
    const auto pivots = scratch.ints.first(p);
    const auto info = raw::getrf(lu, p, pivots);
    SQ_EXPECTS(info >= 0);
    if (info > 0) {
        singular(function, p, info);
    }
    const double rcond =
        raw::gecon_one(lu, p, anorm, scratch.doubles.subspan(square), scratch.ints.subspan(p));
    if (!(rcond > 0)) {
        singular_rcond(function, p, rcond);
    }
    std::ranges::copy(b, x.begin());
    const auto solved = raw::getrs(lu, p, pivots, x, rhs);
    SQ_EXPECTS(solved == 0);
    require_finite_answer(function, x, "solution x", rcond);
    return rcond;
}
#endif

} // namespace sq::linalg
