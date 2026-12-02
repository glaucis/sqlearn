/// @file
/// The moments' arithmetic: a block centred and merged by Chan's formula,
/// two states merged by the same formula, BLAS doing the products.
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

/// Return the doubles the target's terms take: y_mean, xty, yty.
/// @param shape The state's shape.
/// @return columns + 2 with a target, else 0.
std::size_t target_doubles(Shape shape) {
    return shape.target ? shape.columns + 2 : 0;
}

/// Return element `i` of `values`, checked as a subspan is.
/// @param values The span.
/// @param i An index below values.size().
/// @return The element.
double &at(std::span<double> values, std::size_t i) {
    return values.subspan(i, 1).front();
}

/// Return the mean of `column`, a block's values: the sum over the count,
/// corrected by the mean of what is left after it (the corrected two-pass
/// mean), so a constant column's mean is its value exactly, and its
/// cross-products exactly zero, whatever the count.
/// @param column One or more values.
/// @return Their mean.
double block_mean(std::span<const double> column) {
    const auto m = static_cast<double>(column.size());
    const auto first = std::ranges::fold_left(column, 0.0, std::plus<>{}) / m;
    const auto left = std::ranges::fold_left(
        column, 0.0, [first](double total, double x) { return total + (x - first); });
    return first + (left / m);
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
    return shape.columns + (shape.columns * shape.columns) + target_doubles(shape);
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
    mean_ = memory.first(p);
    xtx_ = memory.subspan(p, p * p);
    target_ = memory.subspan(p + (p * p));
}

// The block's update. With n rows so far, mean μ and m rows in the block of
// means b̄, Chan's formula is n′ = n + m, δ = b̄ − μ, μ′ = μ + δ m / n′ and
// M′ = M + M_b + δ δᵀ n m / n′, where M_b is the block's own centred
// cross-products. M_b is summed in a matrix of the block's own, past the
// centred block in `scratch` (syrk_upper overwriting it), then added to M
// once: summed straight into M, every row's products were added to the
// state's whole sum, and on strongly correlated columns the rounding built
// up to hundreds of ULPs over 64 blocks (docs/specs/native-engine-phase-2.md
// §4.2). The order of the two additions is free. δ lives at the head of
// `scratch` while the correction is added, before the centred block
// overwrites it: the columns are centred last first, and column j writes
// scratch[j·m, (j + 1)·m), past every δ_k (k < j) still to read, as
// k < j ≤ j·m.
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
        // A fresh state: whatever its memory held, its moments are zero.
        std::ranges::fill(mean_, 0.0);
        std::ranges::fill(xtx_, 0.0);
        std::ranges::fill(target_, 0.0);
    }
    const auto column = [&](std::size_t j) { return values.subspan(j * rows, rows); };
    for (std::size_t j = 0; j < width; ++j) {
        at(scratch, j) = block_mean(column(j)) - running_mean(j);
    }
    const auto m = static_cast<double>(rows);
    const auto total = static_cast<double>(n) + m;
    if (n != 0) {
        correct(scratch.first(width), static_cast<double>(n) * m / total);
    }
    // The block centred on its own means b̄_j = μ_j + δ_j, last column first,
    // and each mean moved to μ_j + δ_j m / n′.
    for (std::size_t j = width; j-- > 0;) {
        const auto delta = at(scratch, j);
        auto &mean = running_mean(j);
        const auto centre = mean + delta;
        std::ranges::transform(column(j), scratch.subspan(j * rows, rows).begin(),
                               [centre](double x) { return x - centre; });
        mean += delta * (m / total);
    }
    add_cross_products(
        scratch.first(rows * width), rows,
        scratch.subspan(block_rows * width, scratch_doubles(shape_) - (block_rows * width)));
    count_.get() = n + rows;
}

// Two states: n = n_a + n_b, δ = μ_b − μ_a, μ = μ_a + δ n_b / n,
// M = M_a + M_b + δ δᵀ n_a n_b / n. δ is held at the head of the caller's
// scratch, so a merge allocates nothing.
void Moments::merge(const Moments &other, std::span<double> scratch) {
    SQ_EXPECTS(other.shape_.columns == shape_.columns && other.shape_.target == shape_.target);
    SQ_EXPECTS(scratch.size() >= merge_doubles(shape_));
    const auto theirs = other.count_.get();
    if (theirs == 0) {
        return;
    }
    const auto ours = count_.get();
    if (ours == 0) {
        std::ranges::copy(other.mean_, mean_.begin());
        std::ranges::copy(other.xtx_, xtx_.begin());
        std::ranges::copy(other.target_, target_.begin());
        count_.get() = theirs;
        return;
    }
    const auto total = static_cast<double>(ours) + static_cast<double>(theirs);
    const auto delta = scratch.first(merge_doubles(shape_));
    std::ranges::transform(other.mean_, mean_, delta.begin(), std::minus<>{});
    std::ranges::transform(xtx_, other.xtx_, xtx_.begin(), std::plus<>{});
    if (shape_.target) {
        delta.back() = other.target_.front() - target_.front();
        std::ranges::transform(xty_terms(), other.xty_terms(), xty_terms().begin(), std::plus<>{});
        target_.back() += other.target_.back();
    }
    correct(delta, static_cast<double>(ours) * static_cast<double>(theirs) / total);
    const auto share = static_cast<double>(theirs) / total;
    add_scaled(mean_, delta.first(shape_.columns), share);
    if (shape_.target) {
        target_.front() += delta.back() * share;
    }
    count_.get() = ours + theirs;
}

double &Moments::running_mean(std::size_t j) {
    return j < shape_.columns ? at(mean_, j) : target_.front();
}

std::span<double> Moments::xty_terms() const {
    return target_.subspan(1, shape_.columns);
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

std::span<const double> Moments::mean() const {
    return mean_;
}

double Moments::xtx(std::size_t i, std::size_t j) const {
    const auto p = shape_.columns;
    SQ_EXPECTS(i < p && j < p);
    // Column-major, the upper triangle kept: (i, j) with i ≤ j.
    return at(xtx_, std::min(i, j) + (std::max(i, j) * p));
}

double Moments::y_mean() const {
    SQ_EXPECTS(shape_.target);
    return target_.front();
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
