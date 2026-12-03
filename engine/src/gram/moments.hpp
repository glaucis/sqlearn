/// @file
/// The moments of centred columns: the row count n, each column's mean, and
/// XᵀX of the centred columns, Σ (x − mean)(x − mean)ᵀ, not divided; with a
/// target y, also its mean, Σ (x − mean)(y − y_mean) and Σ (y − y_mean)².
/// Rows arrive in blocks, each centred on its own means, and blocks and
/// states merge by Chan, Golub and LeVeque's formula (1979), so the centring
/// costs no second pass and survives a large mean with a small spread. Each
/// state keeps a shift of its own, its first block's means, and its means as
/// that shift plus the means of the shifted values: the means it rounds, and
/// the differences of means that each merge's correction squares, are near
/// the spread, not near the offset. The pure core of sqlearn_gram
/// (docs/specs/archived/native-engine-phase-2.md §4.2): it knows nothing of DuckDB, whose aggregate
/// state holds the memory.
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <span>

namespace sq::gram {

/// What a state holds moments of.
struct Shape {
    /// How many columns x there are, 1 to max_columns.
    std::size_t columns;
    /// Whether a target y follows them.
    bool target;
};

/// The widest state: 4,096 columns, a matrix of 128 MiB (spec §4.1).
inline constexpr std::size_t max_columns = 4096;

/// The most rows one block holds: DuckDB's vector size.
inline constexpr std::size_t block_rows = 2048;

/// Return the doubles a state of `shape` needs: the shifts and the means
/// past them, the columns × columns matrix, and with a target its shift, its
/// mean past it, its cross terms and its sum of squares. The row count is a
/// std::uint64_t of its own, beside them.
/// @param shape The state's shape.
/// @return 2 columns + columns² (+ columns + 3 with a target).
[[nodiscard]] std::size_t state_doubles(Shape shape);

/// Return the doubles add_block's scratch needs: one block's values,
/// centred, then the block's own cross-products (a columns × columns
/// matrix) and with a target its own cross terms, summed apart from the
/// state's and added to it once a block, so the state's sums take one
/// addition per block, not one per row.
/// @param shape The state's shape.
/// @return block_rows · (columns + 1 with a target) + columns² (+ columns
///         with a target).
[[nodiscard]] std::size_t scratch_doubles(Shape shape);

/// Return the doubles merge's working memory needs: δ, the difference of
/// the two states' means, shifts and means past them apart. Never more than scratch_doubles, so
/// add_block's scratch serves; DuckDB's combine can take it from the aggregate's arena.
/// @param shape The state's shape.
/// @return columns (+ 1 with a target).
[[nodiscard]] std::size_t merge_doubles(Shape shape);

/// The moments over a state's memory: a view, not an owner. A state of no
/// rows (count 0) is fresh, whatever its memory holds: the first block or
/// merge into it sets every value, its shifts among them, which stay.
///
/// The memory's layout: the shifts s (columns), the means of x − s
/// (columns), the matrix (columns × columns, column-major, its upper
/// triangle alone kept), then with a target y's shift, the mean of y − its
/// shift, xty (columns) and yty.
class Moments {
public:
    /// View `memory` and `count` as the moments of `shape`.
    /// @param shape The columns, and whether a target follows them.
    /// @param count The state's row count; 0 for a fresh state.
    /// @param memory The state's doubles: exactly state_doubles(shape).
    /// @throws sq::core::PreconditionError when the columns are not 1 to
    ///         max_columns or the memory is not state_doubles(shape).
    Moments(Shape shape, std::uint64_t &count, std::span<double> memory);

    /// Add `rows` rows: centre them on their own means into `scratch`, sum
    /// their own cross-products there too, and merge them into the state by
    /// Chan's formula. Into a fresh state, the block's means become its
    /// shifts.
    /// @param values The rows, column-major: each column's `rows` values,
    ///        then the target's if any; exactly rows · (columns + target).
    ///        Finite: refusing NULL, NaN and infinity is the caller's.
    /// @param rows How many rows, at most block_rows; 0 adds nothing.
    /// @param scratch At least scratch_doubles(shape) doubles, overwritten.
    /// @throws sq::core::PreconditionError when a size disagrees.
    void add_block(std::span<const double> values, std::size_t rows, std::span<double> scratch);

    /// Merge `other`'s rows into this state, by Chan's formula, keeping
    /// this state's shifts (`other`'s, into a fresh one). It allocates
    /// nothing: δ is held in `scratch`.
    /// @param other The moments of other rows, of the same shape.
    /// @param scratch At least merge_doubles(shape) doubles, overwritten.
    /// @throws sq::core::PreconditionError when the shapes differ or the
    ///         scratch is too small, before anything is changed.
    void merge(const Moments &other, std::span<double> scratch);

    /// Return the rows added.
    /// @return n.
    [[nodiscard]] std::uint64_t count() const;

    /// Return a column's mean: its shift plus the mean past it, rounded
    /// once; meaningless while count() is 0.
    /// @param i A column, below columns.
    /// @return The mean.
    /// @throws sq::core::PreconditionError when the column is out of range.
    [[nodiscard]] double mean(std::size_t i) const;

    /// Return Σ (x_i − mean_i)(x_j − mean_j) over the rows.
    /// @param i A column, below columns.
    /// @param j A column, below columns; either triangle reads the same.
    /// @return The entry.
    /// @throws sq::core::PreconditionError when a column is out of range.
    [[nodiscard]] double xtx(std::size_t i, std::size_t j) const;

    /// Return the target's mean.
    /// @return y_mean.
    /// @throws sq::core::PreconditionError when the shape has no target.
    [[nodiscard]] double y_mean() const;

    /// Return Σ (x_i − mean_i)(y − y_mean) over the rows.
    /// @param i A column, below columns.
    /// @return The entry.
    /// @throws sq::core::PreconditionError when the shape has no target or
    ///         the column is out of range.
    [[nodiscard]] double xty(std::size_t i) const;

    /// Return Σ (y − y_mean)² over the rows.
    /// @return yty.
    /// @throws sq::core::PreconditionError when the shape has no target.
    [[nodiscard]] double yty() const;

private:
    /// Return the shift of block column `j`: x_j's, or the target's at
    /// j = columns.
    /// @param j A column of a block, the target counted.
    /// @return The shift, to read, and to set in a fresh state.
    double &shift(std::size_t j);

    /// Return the running mean of block column `j` past its shift: x_j's,
    /// or the target's at j = columns.
    /// @param j A column of a block, the target counted.
    /// @return The mean of the shifted values, to read and move.
    double &running_mean(std::size_t j);

    /// Return xty, the target's cross terms; empty without a target.
    /// @return `columns` doubles of the state.
    [[nodiscard]] std::span<double> xty_terms() const;

    /// Add Chan's correction alpha δ δᵀ: to the matrix, and with a target to
    /// xty and yty.
    /// @param delta δ: the columns', then the target's if any.
    /// @param alpha n_a n_b / n.
    void correct(std::span<const double> delta, double alpha);

    /// Add a centred block's own cross-products: M_b, and with a target its
    /// cross terms and sum of squares, each summed first in `own` from
    /// nothing, then added to the state's.
    /// @param centred The block, column-major, the target's column last.
    /// @param rows Its rows.
    /// @param own The block's own sums: columns² (+ columns with a target)
    ///        doubles, overwritten.
    void add_cross_products(std::span<const double> centred, std::size_t rows,
                            std::span<double> own);

    Shape shape_;
    std::reference_wrapper<std::uint64_t> count_;
    std::span<double> shift_;
    std::span<double> mean_;
    std::span<double> xtx_;
    std::span<double> target_;
};

} // namespace sq::gram
