/// @file
/// The moments' arithmetic: a block centred and merged by Chan's formula,
/// two states merged by the same formula, each state's values shifted by its
/// own first block's means, BLAS doing the products.
#include "gram/moments.hpp"

#include "core/expects.hpp"
#include "raw/blas.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <span>

namespace sq::gram {

namespace {

/// Return the doubles a target adds to a block's width: 1 or 0.
/// @param shape The state's shape.
/// @return 1 with a target, else 0.
std::size_t target_width(Shape shape) {
    return shape.target ? 1 : 0;
}

/// Return the doubles the target's terms take: its shift, its mean past
/// it, xty, yty.
/// @param shape The state's shape.
/// @return columns + 3 with a target, else 0.
std::size_t target_doubles(Shape shape) {
    return shape.target ? shape.columns + 3 : 0;
}

/// Return element `i` of `values`, checked as a subspan is.
/// @param values The span.
/// @param i An index below values.size().
/// @return The element.
double &at(std::span<double> values, std::size_t i) {
    return values.subspan(i, 1).front();
}

/// The mean of a block's column, in two parts: the sum over the count, and
/// the mean of what is left after it (the corrected two-pass mean), so that
/// the mean past a shift, (first − shift) + left, is rounded near the
/// spread: first − shift is exact where the two are within a factor of two
/// of each other (Sterbenz), as a large offset makes them.
struct BlockMean {
    /// The sum over the count.
    double first;
    /// The mean of the values less `first`.
    double left;

    /// Return the mean: a constant column's is its value exactly, whatever
    /// the count.
    /// @return first + left.
    [[nodiscard]] double whole() const { return first + left; }

    /// Return the mean of the values less `shift`: a constant column's is
    /// exactly 0 when the shift is its value.
    /// @param shift The shift.
    /// @return (first − shift) + left.
    [[nodiscard]] double past(double shift) const { return (first - shift) + left; }
};

/// Return the mean of `column`, a block's values, in its two parts.
/// @param column One or more values.
/// @return Its parts.
BlockMean block_mean(std::span<const double> column) {
    const auto m = static_cast<double>(column.size());
    const auto first = std::ranges::fold_left(column, 0.0, std::plus<>{}) / m;
    const auto left = std::ranges::fold_left(
        column, 0.0, [first](double total, double x) { return total + (x - first); });
    return {.first = first, .left = left / m};
}

/// Add `scale` · `a`, element by element, to `out`.
/// @param out The vector added to.
/// @param a A vector as long.
/// @param scale The factor.
void add_scaled(std::span<double> out, std::span<const double> a, double scale) {
    std::ranges::transform(out, a, out.begin(),
                           [scale](double o, double x) { return o + (scale * x); });
}

} // namespace

std::size_t state_doubles(Shape shape) {
    return (2 * shape.columns) + (shape.columns * shape.columns) + target_doubles(shape);
}

std::size_t scratch_doubles(Shape shape) {
    const auto p = shape.columns;
    return (block_rows * (p + target_width(shape))) + (p * p) + (shape.target ? p : 0);
}

std::size_t merge_doubles(Shape shape) {
    return shape.columns + target_width(shape);
}

Moments::Moments(Shape shape, std::uint64_t &count, std::span<double> memory)
    : shape_(shape), count_(count) {
    SQ_EXPECTS(shape.columns >= 1 && shape.columns <= max_columns);
    SQ_EXPECTS(memory.size() == state_doubles(shape));
    const auto p = shape.columns;
    shift_ = memory.first(p);
    mean_ = memory.subspan(p, p);
    xtx_ = memory.subspan(2 * p, p * p);
    target_ = memory.subspan((2 * p) + (p * p));
}

// The block's update, past the state's shifts s: the state's running mean
// μ − s is r. With n rows so far and m rows in the block, whose means past s
// are c̄, Chan's formula is n′ = n + m, δ = c̄ − r, r′ = r + δ m / n′ and
// M′ = M + M_b + δ δᵀ n m / n′, where M_b is the block's own centred
// cross-products. Every number the formula rounds is near the spread, not
// near the offset: a mean kept as one double near 1e9 is off by up to 6e-8,
// and each merge's correction carried that into M to first order (Task 8c).
// A fresh state takes the block's means as its shifts first. M_b is summed
// in a matrix of the block's own, past the centred block in `scratch`
// (syrk_upper overwriting it), then added to M once: summed straight into M,
// every row's products were added to the state's whole sum, and on strongly
// correlated columns the rounding built up to hundreds of ULPs over 64
// blocks (docs/specs/archived/native-engine-phase-2.md §4.2). The order of the two
// additions is free. δ lives at the head of `scratch` while the correction
// is added, before the centred block overwrites it: the columns are centred
// last first, and column j writes scratch[j·m, (j + 1)·m), past every δ_k
// (k < j) still to read, as k < j ≤ j·m. The block is centred as (x − s) −
// (r + δ): x − s is exact where x is within a factor of two of s, so the
// centre's rounding is near the spread too.
void Moments::add_block(std::span<const double> values, std::size_t rows,
                        std::span<double> scratch) {
    const auto width = shape_.columns + target_width(shape_);
    SQ_EXPECTS(rows <= block_rows);
    SQ_EXPECTS(values.size() == rows * width);
    SQ_EXPECTS(scratch.size() >= scratch_doubles(shape_));
    if (rows == 0) {
        return;
    }
    const auto n = count_.get();
    if (n == 0) {
        // A fresh state: whatever its memory held, its moments are zero, and
        // its shifts are set below from the block's means.
        std::ranges::fill(mean_, 0.0);
        std::ranges::fill(xtx_, 0.0);
        std::ranges::fill(target_, 0.0);
    }
    const auto column = [&](std::size_t j) { return values.subspan(j * rows, rows); };
    for (std::size_t j = 0; j < width; ++j) {
        const auto block = block_mean(column(j));
        if (n == 0) {
            shift(j) = block.whole();
        }
        at(scratch, j) = block.past(shift(j)) - running_mean(j);
    }
    const auto m = static_cast<double>(rows);
    const auto total = static_cast<double>(n) + m;
    if (n != 0) {
        correct(scratch.first(width), static_cast<double>(n) * m / total);
    }
    // The block centred on its own means past s, c̄_j = r_j + δ_j, last column
    // first, and each running mean moved to r_j + δ_j m / n′.
    for (std::size_t j = width; j-- > 0;) {
        const auto delta = at(scratch, j);
        auto &mean = running_mean(j);
        const auto centre = mean + delta;
        const auto by = shift(j);
        std::ranges::transform(column(j), scratch.subspan(j * rows, rows).begin(),
                               [by, centre](double x) { return (x - by) - centre; });
        mean += delta * (m / total);
    }
    add_cross_products(
        scratch.first(rows * width), rows,
        scratch.subspan(block_rows * width, scratch_doubles(shape_) - (block_rows * width)));
    count_.get() = n + rows;
}

// Two states, ours with shifts s_a and running means r_a past them, theirs
// with s_b and r_b: n = n_a + n_b, δ = (s_b − s_a) + (r_b − r_a), the
// difference of the means, r = r_a + δ n_b / n past our shifts, kept, and
// M = M_a + M_b + δ δᵀ n_a n_b / n. s_b − s_a is exact where the shifts are
// within a factor of two of each other (Sterbenz), and else rounded near
// itself, a distance the rows span; so δ is rounded near the spread, as a
// block's is. δ is held at the head of the caller's scratch, so a merge
// allocates nothing.
void Moments::merge(const Moments &other, std::span<double> scratch) {
    SQ_EXPECTS(other.shape_.columns == shape_.columns && other.shape_.target == shape_.target);
    SQ_EXPECTS(scratch.size() >= merge_doubles(shape_));
    const auto theirs = other.count_.get();
    if (theirs == 0) {
        return;
    }
    const auto ours = count_.get();
    if (ours == 0) {
        std::ranges::copy(other.shift_, shift_.begin());
        std::ranges::copy(other.mean_, mean_.begin());
        std::ranges::copy(other.xtx_, xtx_.begin());
        std::ranges::copy(other.target_, target_.begin());
        count_.get() = theirs;
        return;
    }
    const auto total = static_cast<double>(ours) + static_cast<double>(theirs);
    const auto width = merge_doubles(shape_);
    const auto delta = scratch.first(width);
    for (std::size_t j = 0; j < width; ++j) {
        // other is const: its shift and mean read from its spans, as
        // shift(j) and running_mean(j) read ours.
        const auto their_shift = j < shape_.columns ? at(other.shift_, j) : other.target_.front();
        const auto their_mean =
            j < shape_.columns ? at(other.mean_, j) : other.target_.subspan(1, 1).front();
        at(delta, j) = (their_shift - shift(j)) + (their_mean - running_mean(j));
    }
    std::ranges::transform(xtx_, other.xtx_, xtx_.begin(), std::plus<>{});
    if (shape_.target) {
        std::ranges::transform(xty_terms(), other.xty_terms(), xty_terms().begin(), std::plus<>{});
        target_.back() += other.target_.back();
    }
    correct(delta, static_cast<double>(ours) * static_cast<double>(theirs) / total);
    const auto share = static_cast<double>(theirs) / total;
    for (std::size_t j = 0; j < width; ++j) {
        running_mean(j) += at(delta, j) * share;
    }
    count_.get() = ours + theirs;
}

double &Moments::shift(std::size_t j) {
    return j < shape_.columns ? at(shift_, j) : target_.front();
}

double &Moments::running_mean(std::size_t j) {
    return j < shape_.columns ? at(mean_, j) : at(target_, 1);
}

std::span<double> Moments::xty_terms() const {
    return target_.subspan(2, shape_.columns);
}

void Moments::correct(std::span<const double> delta, double alpha) {
    const auto delta_x = delta.first(shape_.columns);
    raw::rank_one_upper(alpha, delta_x, xtx_);
    if (shape_.target) {
        const auto delta_y = delta.back();
        add_scaled(xty_terms(), delta_x, alpha * delta_y);
        target_.back() += alpha * delta_y * delta_y;
    }
}

void Moments::add_cross_products(std::span<const double> centred, std::size_t rows,
                                 std::span<double> own) {
    const auto p = shape_.columns;
    const auto x = centred.first(rows * p);
    const auto own_xtx = own.first(p * p);
    raw::syrk_upper(x, rows, p, own_xtx, raw::Output::overwrite);
    // The upper triangle alone: the lower one of own_xtx holds whatever the
    // scratch held.
    for (std::size_t j = 0; j < p; ++j) {
        const auto ours = xtx_.subspan(j * p, j + 1);
        std::ranges::transform(ours, own_xtx.subspan(j * p, j + 1), ours.begin(), std::plus<>{});
    }
    if (shape_.target) {
        const auto y = centred.subspan(rows * p, rows);
        const auto own_xty = own.subspan(p * p, p);
        raw::gemv_transposed(x, rows, p, y, own_xty, raw::Output::overwrite);
        std::ranges::transform(xty_terms(), own_xty, xty_terms().begin(), std::plus<>{});
        target_.back() +=
            std::ranges::fold_left(y, 0.0, [](double total, double v) { return total + (v * v); });
    }
}

std::uint64_t Moments::count() const {
    return count_.get();
}

double Moments::mean(std::size_t i) const {
    SQ_EXPECTS(i < shape_.columns);
    return at(shift_, i) + at(mean_, i);
}

double Moments::xtx(std::size_t i, std::size_t j) const {
    const auto p = shape_.columns;
    SQ_EXPECTS(i < p && j < p);
    // Column-major, the upper triangle kept: (i, j) with i ≤ j.
    return at(xtx_, std::min(i, j) + (std::max(i, j) * p));
}

double Moments::y_mean() const {
    SQ_EXPECTS(shape_.target);
    return target_.front() + at(target_, 1);
}

double Moments::xty(std::size_t i) const {
    SQ_EXPECTS(shape_.target && i < shape_.columns);
    return at(xty_terms(), i);
}

double Moments::yty() const {
    SQ_EXPECTS(shape_.target);
    return target_.back();
}

} // namespace sq::gram
