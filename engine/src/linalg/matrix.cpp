/// @file
/// The checks of a matrix before it is decomposed, each refusal in
/// sqlearn's form: what, Why: and Fix:.
#include "linalg/matrix.hpp"

#include "core/expects.hpp"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <format>
#include <iterator>
#include <string>
#include <string_view>

namespace sq::linalg {

namespace {

/// Check that `a` holds order² values, the product checked by division.
/// @param a The matrix.
/// @throws sq::core::PreconditionError when it does not.
void expect_square(Square a) {
    SQ_EXPECTS(a.order == 0 || a.order <= a.values.size() / a.order);
    SQ_EXPECTS(a.values.size() == a.order * a.order);
}

/// Return entry (i, j) of `a`, the span's own bounds check on it.
/// @param a The matrix.
/// @param i Its row, below a.order.
/// @param j Its column, below a.order.
/// @return a(i, j).
double entry(Square a, std::size_t i, std::size_t j) {
    return a.values.subspan((j * a.order) + i, 1).front();
}

} // namespace

void require_order(std::size_t order, std::string_view function) {
    if (order == 0) {
        throw core::Error(std::format("{}: the matrix is 0 × 0", function),
                          "a decomposition needs a matrix of at least one row and one column",
                          "pass a matrix of at least 1 × 1, or leave out the rows whose matrix "
                          "is empty (WHERE len(a) > 0)");
    }
    if (order > max_columns) {
        throw core::Error(
            std::format("{}: the matrix has {} columns", function, order),
            std::format("sqlearn's linear algebra takes at most {} columns, as sqlearn_gram "
                        "does: a matrix of {} × {} doubles is already 128 MiB",
                        max_columns, max_columns, max_columns),
            "decompose fewer columns: select the ones the model needs, or reduce them first");
    }
}

void require_finite(Square a, std::string_view function) {
    expect_square(a);
    const auto bad = std::ranges::find_if(a.values, [](double v) { return !std::isfinite(v); });
    if (bad == a.values.end()) {
        return;
    }
    const auto at = static_cast<std::size_t>(std::distance(a.values.begin(), bad));
    const auto p = a.order;
    throw core::Error(std::format("{}: the matrix has {} at row {}, column {}", function,
                                  std::isnan(*bad) ? "a NaN" : "an infinite value", (at % p) + 1,
                                  (at / p) + 1),
                      "a decomposition of a matrix with a value that is not finite has no meaning: "
                      "LAPACK's answer would be NaN throughout",
                      "find where the value comes from (a division by zero, an overflow) and leave "
                      "out or replace the rows that give it before the matrix is built (WHERE "
                      "isfinite(x))");
}

void require_symmetric(Square a, std::string_view function) {
    expect_square(a);
    const auto p = a.order;
    for (std::size_t j = 0; j < p; ++j) {
        for (std::size_t i = 0; i < j; ++i) {
            const double upper = entry(a, i, j);
            const double lower = entry(a, j, i);
            if (upper == lower) {
                continue;
            }
            throw core::Error(
                std::format("{}: the matrix is not exactly symmetric: row {}, column {} is {}, "
                            "and row {}, column {} is {}",
                            function, i + 1, j + 1, upper, j + 1, i + 1, lower),
                "LAPACK reads one triangle of the matrix alone, so the matrix used as it is "
                "would answer for another one",
                "if the difference is rounding, pass (a + aᵀ) / 2; if it is not, the matrix is "
                "not symmetric, and it needs another decomposition");
        }
    }
}

} // namespace sq::linalg
