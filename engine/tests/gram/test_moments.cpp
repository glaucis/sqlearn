/// @file
/// The gram group's moments: the count, the means and the centred
/// cross-products XᵀX of a few rows worked by hand, the cases where
/// centring matters, and that any split of the rows into blocks, added in
/// any order to two states and merged, gives the moments of the whole.
#include "core/error.hpp"
#include "gram/moments.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <limits>
#include <numeric>
#include <span>
#include <string>
#include <utility>
#include <vector>

namespace {

using sq::gram::Moments;
using sq::gram::Shape;

/// A state's memory and its row count, owned together, with the scratch
/// block add_block centres into: what DuckDB's state will hold.
struct State {
    /// Make a fresh state of `shape`: no rows yet.
    /// @param shape The columns, and whether a target follows them.
    explicit State(Shape shape)
        : shape(shape), memory(sq::gram::state_doubles(shape)),
          scratch(sq::gram::scratch_doubles(shape)) {}

    /// Return the moments over this state's memory.
    /// @return A view; it must not outlive the state.
    Moments moments() { return {shape, count, memory}; }

    /// Add `rows` rows of `values` (column-major: the columns, then the
    /// target if any).
    /// @param values The rows' values.
    /// @param rows How many rows.
    void add(std::span<const double> values, std::size_t rows) {
        moments().add_block(values, rows, scratch);
    }

    /// Merge `other`'s rows into this state, with this state's scratch as
    /// the merge's working memory, as DuckDB's combine will pass its own.
    /// @param other A state of the same shape.
    void merge(State &other) { moments().merge(other.moments(), scratch); }

    Shape shape;
    std::uint64_t count = 0;
    std::vector<double> memory;
    std::vector<double> scratch;
};

/// Return the mean of column `i`.
/// @param m The moments.
/// @param i A column, below its columns.
/// @return The mean.
double mean_of(const Moments &m, std::size_t i) {
    return m.mean(i);
}

/// Return one unit in the last place of `scale`, a magnitude: the gap from
/// it to the next double up.
/// @param scale A finite number, 0 or more.
/// @return The gap; the smallest denormal for 0.
double ulp(double scale) {
    return std::nextafter(scale, std::numeric_limits<double>::infinity()) - scale;
}

/// Return whether `found` is within `ulps` units in the last place of
/// `scale` of `expected`.
/// @param found The value computed.
/// @param expected The value it should be.
/// @param scale The magnitude its error is measured against.
/// @param ulps How many units of `scale` the error may be.
/// @return True when |found − expected| ≤ ulps · ulp(scale).
bool within(double found, double expected, double scale, double ulps) {
    return std::abs(found - expected) <= ulps * ulp(std::abs(scale));
}

/// Return the scale an entry xtx(i, j) is measured against: sqrt(xtx(i, i)
/// xtx(j, j)), which bounds the entry by Cauchy–Schwarz.
/// @param m The moments whose diagonal gives the scale.
/// @param i A column.
/// @param j A column.
/// @return The scale.
double entry_scale(const Moments &m, std::size_t i, std::size_t j) {
    return std::sqrt(m.xtx(i, i) * m.xtx(j, j));
}

/// Return the scale a mean is measured against: its own magnitude, or the
/// column's spread when the mean is near zero, where summing values of that
/// spread leaves an error of its size, not of the mean's.
/// @param m The moments.
/// @param i A column.
/// @return The scale.
double mean_scale(const Moments &m, std::size_t i) {
    const auto spread = std::sqrt(m.xtx(i, i) / static_cast<double>(m.count()));
    return std::max(std::abs(mean_of(m, i)), spread);
}

/// Return the values of `rows` rows of `width` columns, column-major,
/// each column offset by k · 10^e (k within ±1,000, e from 0 to 6: from 0
/// to 1e9, near zero as often as far from it) with values within ±1e3 of
/// it.
/// @param rows How many rows.
/// @param width How many columns.
/// @return rows · width values.
rc::Gen<std::vector<double>> columns_of(std::size_t rows, std::size_t width) {
    return rc::gen::exec([rows, width] {
        std::vector<double> values;
        values.reserve(rows * width);
        for (std::size_t j = 0; j < width; ++j) {
            // Thousandths: a spread of ±1e3 in steps of 1e-3.
            constexpr int largest = 1'000'000;
            constexpr double per_unit = 1000;
            constexpr int most_k = 1000;
            constexpr int most_e = 6;
            constexpr double ten = 10;
            const auto offset = *rc::gen::inRange(-most_k, most_k + 1) *
                                std::pow(ten, *rc::gen::inRange(0, most_e + 1));
            for (std::size_t r = 0; r < rows; ++r) {
                const auto spread = *rc::gen::inRange(-largest, largest + 1);
                values.push_back(offset + (spread / per_unit));
            }
        }
        return values;
    });
}

/// Return the rows [begin, end) of `values` (rows rows, column-major).
/// @param values The whole block.
/// @param rows Its rows.
/// @param width Its columns.
/// @param begin The first row taken.
/// @param end One past the last row taken.
/// @return Those rows, column-major.
std::vector<double> rows_of(const std::vector<double> &values, std::size_t rows, std::size_t width,
                            std::size_t begin, std::size_t end) {
    std::vector<double> part;
    part.reserve((end - begin) * width);
    for (std::size_t j = 0; j < width; ++j) {
        for (std::size_t r = begin; r < end; ++r) {
            part.push_back(values.at((j * rows) + r));
        }
    }
    return part;
}

/// Add `values` (rows rows) to `state` in blocks of at most block_rows, in
/// order: the single-pass state every split is measured against.
/// @param state The state to add to.
/// @param values The rows, column-major.
/// @param rows How many rows.
/// @param width The columns of `values` (the target counted).
void add_in_order(State &state, const std::vector<double> &values, std::size_t rows,
                  std::size_t width) {
    for (std::size_t begin = 0; begin < rows; begin += sq::gram::block_rows) {
        const auto end = std::min(rows, begin + sq::gram::block_rows);
        state.add(rows_of(values, rows, width, begin, end), end - begin);
    }
}

/// The most rows, columns and cuts the properties draw.
constexpr std::size_t most_rows = 5000;
constexpr std::size_t most_columns = 20;
constexpr std::size_t most_cuts = 64;

/// How many units in the last place of its scale a merged value may be
/// from the single pass's.
constexpr double merged_ulps = 64;

/// Return the blocks [begin, end) that `cuts` (each in 1 to rows) make of
/// `rows` rows, every block cut again past block_rows.
/// @param cuts The cut points, in any order, repeats allowed.
/// @param rows The rows.
/// @return The blocks, in order, none empty.
std::vector<std::pair<std::size_t, std::size_t>> blocks_of(std::vector<std::size_t> cuts,
                                                           std::size_t rows) {
    cuts.push_back(0);
    cuts.push_back(rows);
    std::ranges::sort(cuts);
    std::vector<std::pair<std::size_t, std::size_t>> blocks;
    for (std::size_t k = 0; k + 1 < cuts.size(); ++k) {
        const auto end = cuts.at(k + 1);
        for (auto begin = cuts.at(k); begin < end; begin += sq::gram::block_rows) {
            blocks.emplace_back(begin, std::min(end, begin + sq::gram::block_rows));
        }
    }
    return blocks;
}

/// Assert that the first `width` columns of `got` have the means and
/// cross-products of `want`'s, within merged_ulps of the plain scale
/// (entry_scale), whatever the columns' offsets.
/// @param got The moments merged from parts.
/// @param want The single pass's.
/// @param width The columns compared.
void assert_agree(const Moments &got, const Moments &want, std::size_t width) {
    for (std::size_t i = 0; i < width; ++i) {
        RC_ASSERT(within(mean_of(got, i), mean_of(want, i), mean_scale(want, i), merged_ulps));
        for (std::size_t j = 0; j < width; ++j) {
            RC_ASSERT(within(got.xtx(i, j), want.xtx(i, j), entry_scale(want, i, j), merged_ulps));
        }
    }
}

/// Return splitmix64 of `x`: a well-mixed 64-bit number, the same on every
/// machine, so a test's values are random-looking and reproducible.
/// @param x Any number.
/// @return Its mix.
std::uint64_t splitmix64(std::uint64_t x) {
    constexpr std::uint64_t golden = 0x9E37'79B9'7F4A'7C15U;
    constexpr std::uint64_t first = 0xBF58'476D'1CE4'E5B9U;
    constexpr std::uint64_t second = 0x94D0'49BB'1331'11EBU;
    constexpr unsigned shift_a = 30;
    constexpr unsigned shift_b = 27;
    constexpr unsigned shift_c = 31;
    x += golden;
    x = (x ^ (x >> shift_a)) * first;
    x = (x ^ (x >> shift_b)) * second;
    return x ^ (x >> shift_c);
}

} // namespace

TEST_CASE("the moments of three rows are the exact ones", "[gram]") {
    // a = {1, 2, 4}, b = {2, 0, 1}: means 7/3 and 1; a centred is
    // {−4/3, −1/3, 5/3}, b {1, −1, 0}.
    const std::vector<double> rows{1, 2, 4, 2, 0, 1};
    constexpr double mean_a = 7.0 / 3.0;
    constexpr double xtx_aa = 14.0 / 3.0;
    constexpr double xtx_bb = 2;
    State state(Shape{.columns = 2, .target = false});
    state.add(rows, 3);
    const auto m = state.moments();
    CHECK(m.count() == 3);
    CHECK(within(mean_of(m, 0), mean_a, mean_a, 4));
    CHECK(within(mean_of(m, 1), 1.0, 1.0, 4));
    CHECK(within(m.xtx(0, 0), xtx_aa, entry_scale(m, 0, 0), 4));
    CHECK(within(m.xtx(0, 1), -1.0, entry_scale(m, 0, 1), 4));
    CHECK(within(m.xtx(1, 0), -1.0, entry_scale(m, 1, 0), 4));
    CHECK(within(m.xtx(1, 1), xtx_bb, entry_scale(m, 1, 1), 4));
}

TEST_CASE("one row gives zero cross-products", "[gram]") {
    const std::vector<double> row{5, -2, 1e9};
    State state(Shape{.columns = 3, .target = false});
    state.add(row, 1);
    const auto m = state.moments();
    CHECK(m.count() == 1);
    for (std::size_t i = 0; i < 3; ++i) {
        CHECK(mean_of(m, i) == row.at(i));
        for (std::size_t j = 0; j < 3; ++j) {
            CHECK(m.xtx(i, j) == 0);
        }
    }
}

TEST_CASE("a constant column has zero cross-products with every column", "[gram]") {
    // a = {1, 2, 4}, c = {7, 7, 7}, b = {2, 0, 1}, added as two blocks, so
    // the merge's correction is tried too; then c = {0.1, 0.1, 0.1}, whose
    // sum over three is not 0.1 in doubles.
    constexpr double seven = 7;
    const std::vector<double> first{1, 2, seven, seven, 2, 0};
    const std::vector<double> second{4, seven, 1};
    State state(Shape{.columns = 3, .target = false});
    state.add(first, 2);
    state.add(second, 1);
    const auto m = state.moments();
    CHECK(mean_of(m, 1) == seven);
    for (std::size_t j = 0; j < 3; ++j) {
        CHECK(m.xtx(1, j) == 0);
        CHECK(m.xtx(j, 1) == 0);
    }

    constexpr double tenth = 0.1;
    const std::vector<double> tenths{1, 2, 4, tenth, tenth, tenth};
    State other(Shape{.columns = 2, .target = false});
    other.add(tenths, 3);
    const auto o = other.moments();
    CHECK(mean_of(o, 1) == tenth);
    CHECK(o.xtx(1, 1) == 0);
    CHECK(o.xtx(0, 1) == 0);

    // The tenths again, past the shift a first block of them set, then a
    // state of them merged in: still exactly zero.
    State more(Shape{.columns = 2, .target = false});
    more.add(std::vector<double>{3, 4, tenth, tenth}, 2);
    other.merge(more);
    other.add(std::vector<double>{2, tenth}, 1);
    const auto all = other.moments();
    CHECK(all.count() == 6);
    CHECK(mean_of(all, 1) == tenth);
    CHECK(all.xtx(1, 1) == 0);
    CHECK(all.xtx(0, 1) == 0);
}

TEST_CASE("centring survives a mean of 1e9 with a spread of 1", "[gram]") {
    // a = 1e9 + {0, 1, 2, 3}: mean 1e9 + 1.5, xtx 2.25 + 0.25 + 0.25 + 2.25.
    constexpr double base = 1e9;
    constexpr double mean = base + 1.5;
    constexpr double xtx = 5;
    const std::vector<double> rows{base, base + 1, base + 2, base + 3};
    State state(Shape{.columns = 1, .target = false});
    state.add(rows, 4);
    const auto m = state.moments();
    CHECK(mean_of(m, 0) == mean);
    CHECK(within(m.xtx(0, 0), xtx, xtx, 4));
}

TEST_CASE("a mean of 1e9 merged from parts keeps its cross-products on the plain scale", "[gram]") {
    // a = 1e9 + {0, 1, 2, 3}, xtx 5, split 1 + 3 (as two blocks of one state,
    // and as two states merged), then as the blocks {3}, {0}, {1}, {2}, whose
    // running mean after three rows, 1e9 + 4/3, no double holds: a state
    // that keeps its mean as one double rounds it at 1e9 (1.2e-7), and the
    // next merge's correction carries that into xtx to first order, ~1e8
    // ULPs of 5. y = a as a target, its terms the same.
    constexpr double base = 1e9;
    constexpr double mean = base + 1.5;
    constexpr double xtx = 5;
    const Shape shape{.columns = 1, .target = true};
    const auto rows = [](const std::vector<double> &offsets) {
        std::vector<double> values;
        for (std::size_t k = 0; k < 2; ++k) {
            for (const auto o : offsets) {
                values.push_back(base + o);
            }
        }
        return values;
    };
    const auto check = [](const Moments &m) {
        INFO("xtx " << m.xtx(0, 0) << ", " << std::abs(m.xtx(0, 0) - xtx) / ulp(xtx)
                    << " ULPs off");
        CHECK(m.count() == 4);
        CHECK(within(mean_of(m, 0), mean, mean, 1));
        CHECK(within(m.xtx(0, 0), xtx, xtx, 4));
        CHECK(within(m.xty(0), xtx, xtx, 4));
        CHECK(within(m.yty(), xtx, xtx, 4));
        CHECK(within(m.y_mean(), mean, mean, 1));
    };

    State blocks(shape);
    blocks.add(rows({0}), 1);
    blocks.add(rows({1, 2, 3}), 3);
    check(blocks.moments());

    State one(shape);
    one.add(rows({0}), 1);
    State three(shape);
    three.add(rows({1, 2, 3}), 3);
    one.merge(three);
    check(one.moments());

    State singles(shape);
    for (const double o : {3, 0, 1, 2}) {
        singles.add(rows({o}), 1);
    }
    check(singles.moments());

    State first(shape);
    for (const double o : {3, 0, 1}) {
        first.add(rows({o}), 1);
    }
    State last(shape);
    last.add(rows({2}), 1);
    first.merge(last);
    check(first.moments());
}

TEST_CASE("a spread of a few units in the offset's last place keeps its sum of squares", "[gram]") {
    // a = 1e9 + {0, 3} u, u = 2^-23, the gap between doubles at 1e9: its mean,
    // 1e9 + 1.5 u, no double holds, and the block centred on the nearest one
    // sums (u² + (2u)²) for the exact 2 (1.5 u)² = 4.5 u², 11 % over: the
    // centre's rounding, squared, m e², is near the spread's square here. The
    // block centred past its shift, (x − s) − c̄, rounds only near the spread.
    // Then twice over, in two states merged: 9 u².
    const double u = std::ldexp(1.0, -23);
    constexpr double base = 1e9;
    REQUIRE(ulp(base) == u);
    const std::vector<double> rows{base, base + (3 * u)};
    State one(Shape{.columns = 1, .target = false});
    one.add(rows, 2);
    const auto m = one.moments();
    const auto pair = 4.5 * u * u;
    INFO("xtx " << m.xtx(0, 0) / (u * u) << " u²");
    CHECK(within(m.xtx(0, 0), pair, pair, 4));
    // 1e9 + 1.5 u is a tie: either double beside it is the mean rounded.
    CHECK((mean_of(m, 0) == base + u || mean_of(m, 0) == base + (2 * u)));
    State other(Shape{.columns = 1, .target = false});
    other.add(rows, 2);
    one.merge(other);
    const auto both = one.moments();
    INFO("merged xtx " << both.xtx(0, 0) / (u * u) << " u²");
    CHECK(within(both.xtx(0, 0), 2 * pair, 2 * pair, 4));
}

TEST_CASE("the target's terms of three rows are the exact ones", "[gram]") {
    // x = {1, 2, 4}, y = {2, 0, 1}: the first test's columns, b as the target.
    const std::vector<double> rows{1, 2, 4, 2, 0, 1};
    State state(Shape{.columns = 1, .target = true});
    state.add(rows, 3);
    const auto m = state.moments();
    CHECK(m.y_mean() == 1);
    CHECK(within(m.xty(0), -1.0, std::sqrt(m.xtx(0, 0) * m.yty()), 4));
    CHECK(m.yty() == 2);
}

TEST_CASE("mirror-image columns over many blocks keep their cross-products", "[gram]") {
    // 16 columns of grid values (integers / 16 in [0, 128), drawn by
    // splitmix64), over 64 blocks of block_rows: column 0 is a, column 15 is
    // −a and column 9 is a again. Exactly, xtx(0, 15) = −xtx(0, 0) and
    // xtx(0, 9) = xtx(0, 0): sums of same-signed products, on which a state
    // that summed every block's products into itself built up rounding, 1,776
    // ULPs of the merged scale off at 131,072 rows (measured in Task 8; BLAS
    // splits the matrix into panels from about 12 columns, so the pairs are
    // far apart).
    constexpr std::size_t width = 16;
    constexpr std::size_t mirror = 15;
    constexpr std::size_t duplicate = 9;
    constexpr std::size_t rows = 64 * sq::gram::block_rows;
    constexpr std::uint64_t grid = 2048;
    constexpr double per_unit = 16;
    std::vector<double> values(width * rows);
    for (std::size_t j = 0; j < width; ++j) {
        const auto k = (j == mirror || j == duplicate) ? 0 : j;
        for (std::size_t r = 0; r < rows; ++r) {
            const auto a = static_cast<double>(splitmix64((r * width) + k) % grid) / per_unit;
            values.at((j * rows) + r) = j == mirror ? -a : a;
        }
    }
    State state(Shape{.columns = width, .target = false});
    add_in_order(state, values, rows, width);
    const auto m = state.moments();
    REQUIRE(m.count() == rows);
    const auto aa = m.xtx(0, 0);
    const auto off = [&m](std::size_t i, std::size_t j, double expected) {
        return std::abs(m.xtx(i, j) - expected) / ulp(entry_scale(m, i, j));
    };
    INFO("ULPs off: mirror " << off(0, mirror, -aa) << ", duplicate " << off(0, duplicate, aa));
    CHECK(within(m.xtx(mirror, mirror), aa, entry_scale(m, mirror, mirror), 8));
    CHECK(within(m.xtx(0, mirror), -aa, entry_scale(m, 0, mirror), 8));
    CHECK(within(m.xtx(0, duplicate), aa, entry_scale(m, 0, duplicate), 8));
    CHECK(within(m.xtx(duplicate, mirror), -aa, entry_scale(m, duplicate, mirror), 8));
}

TEST_CASE("a mirror-image target over many blocks keeps its cross terms", "[gram]") {
    // The mirror test's 16 columns, and y = −column 0, over 64 blocks:
    // exactly, xty(0) = −xtx(0, 0) and yty = xtx(0, 0). Guards xty against
    // its products being summed into the state row by row (264.5 ULPs off,
    // seen); BLAS's gemv adding into the state (beta 1) passes, as it forms
    // each block's dot product before its one addition.
    constexpr std::size_t width = 16;
    constexpr std::size_t rows = 64 * sq::gram::block_rows;
    constexpr std::uint64_t grid = 2048;
    constexpr double per_unit = 16;
    std::vector<double> values((width + 1) * rows);
    for (std::size_t j = 0; j < width; ++j) {
        for (std::size_t r = 0; r < rows; ++r) {
            values.at((j * rows) + r) =
                static_cast<double>(splitmix64((r * width) + j) % grid) / per_unit;
        }
    }
    for (std::size_t r = 0; r < rows; ++r) {
        values.at((width * rows) + r) = -values.at(r);
    }
    State state(Shape{.columns = width, .target = true});
    add_in_order(state, values, rows, width + 1);
    const auto m = state.moments();
    REQUIRE(m.count() == rows);
    const auto aa = m.xtx(0, 0);
    const auto scale = entry_scale(m, 0, 0);
    INFO("ULPs off: xty " << std::abs(m.xty(0) + aa) / ulp(scale) << ", yty "
                          << std::abs(m.yty() - aa) / ulp(scale));
    CHECK(within(m.xty(0), -aa, scale, 8));
    CHECK(within(m.yty(), aa, scale, 8));
}

TEST_CASE("merging a state of no rows changes nothing, and into one copies", "[gram]") {
    const Shape shape{.columns = 2, .target = true};
    State some(shape);
    const std::vector<double> rows{1, 2, 4, 2, 0, 1, 3, 5, 9};
    some.add(rows, 3);
    const auto before = some.memory;
    State none(shape);
    some.merge(none);
    CHECK(some.count == 3);
    CHECK(some.memory == before);
    State into(shape);
    into.merge(some);
    CHECK(into.count == 3);
    CHECK(into.memory == before);
}

TEST_CASE("a state's shape is checked", "[gram]") {
    std::uint64_t count = 0;
    std::vector<double> memory(sq::gram::state_doubles(Shape{.columns = 2, .target = false}));
    CHECK_THROWS_AS(Moments(Shape{.columns = 3, .target = false}, count, memory),
                    sq::core::PreconditionError);
    CHECK_THROWS_AS(Moments(Shape{.columns = 0, .target = false}, count, memory),
                    sq::core::PreconditionError);
    std::vector<double> widest(
        sq::gram::state_doubles(Shape{.columns = sq::gram::max_columns, .target = false}));
    CHECK_NOTHROW(Moments(Shape{.columns = sq::gram::max_columns, .target = false}, count, widest));
    std::vector<double> too_wide(
        sq::gram::state_doubles(Shape{.columns = sq::gram::max_columns + 1, .target = false}));
    CHECK_THROWS_AS(
        Moments(Shape{.columns = sq::gram::max_columns + 1, .target = false}, count, too_wide),
        sq::core::PreconditionError);
}

TEST_CASE("a block past block_rows, or of the wrong size, is refused", "[gram]") {
    State state(Shape{.columns = 1, .target = false});
    const std::vector<double> too_many(sq::gram::block_rows + 1);
    CHECK_THROWS_AS(state.add(too_many, sq::gram::block_rows + 1), sq::core::PreconditionError);
    CHECK_THROWS_AS(state.add(std::vector<double>{1, 2}, 3), sq::core::PreconditionError);
    State other(Shape{.columns = 2, .target = false});
    CHECK_THROWS_AS(state.merge(other), sq::core::PreconditionError);
}

TEST_CASE("a merge's working memory smaller than merge_doubles is refused", "[gram]") {
    const Shape shape{.columns = 2, .target = true};
    CHECK(sq::gram::merge_doubles(shape) == 3);
    CHECK(sq::gram::merge_doubles(Shape{.columns = 2, .target = false}) == 2);
    CHECK(sq::gram::merge_doubles(shape) <= sq::gram::scratch_doubles(shape));
    const std::vector<double> rows{1, 2, 4, 2, 0, 1, 3, 5, 9};
    State into(shape);
    into.add(rows, 3);
    State other(shape);
    other.add(rows, 3);
    std::vector<double> small(sq::gram::merge_doubles(shape) - 1);
    CHECK_THROWS_AS(into.moments().merge(other.moments(), small), sq::core::PreconditionError);
    CHECK(into.count == 3);
    std::vector<double> exact(sq::gram::merge_doubles(shape));
    into.moments().merge(other.moments(), exact);
    CHECK(into.count == 6);
}

TEST_CASE("any split of the rows merges to the whole", "[gram]") {
    rc::prop("blocks in any order, in two states merged, give the single pass", [] {
        const auto rows = *rc::gen::inRange<std::size_t>(1, most_rows + 1);
        const auto width = *rc::gen::inRange<std::size_t>(1, most_columns + 1);
        const auto values = *columns_of(rows, width);
        const Shape shape{.columns = width, .target = false};

        State whole(shape);
        add_in_order(whole, values, rows, width);

        const auto cuts = *rc::gen::container<std::vector<std::size_t>>(
            *rc::gen::inRange<std::size_t>(0, most_cuts + 1),
            rc::gen::inRange<std::size_t>(1, rows + 1));
        const auto blocks = blocks_of(cuts, rows);
        // Any order: the blocks sorted by a random key each.
        const auto keys =
            *rc::gen::container<std::vector<int>>(blocks.size(), rc::gen::arbitrary<int>());
        std::vector<std::size_t> shuffled(blocks.size());
        std::iota(shuffled.begin(), shuffled.end(), std::size_t{0});
        std::ranges::stable_sort(shuffled, std::ranges::less{},
                                 [&keys](std::size_t k) { return keys.at(k); });
        const auto to_second =
            *rc::gen::container<std::vector<bool>>(shuffled.size(), rc::gen::arbitrary<bool>());

        State first(shape);
        State second(shape);
        for (std::size_t k = 0; k < shuffled.size(); ++k) {
            const auto [begin, end] = blocks.at(shuffled.at(k));
            auto &state = to_second.at(k) ? second : first;
            state.add(rows_of(values, rows, width, begin, end), end - begin);
        }
        first.merge(second);

        RC_ASSERT(first.count == rows);
        RC_ASSERT(whole.count == rows);
        assert_agree(first.moments(), whole.moments(), width);
    });
}

TEST_CASE("the target's terms agree with treating y as one more column", "[gram]") {
    rc::prop("xty and yty are the last column of the plain moments", [] {
        const auto rows = *rc::gen::inRange<std::size_t>(1, most_rows + 1);
        const auto width = *rc::gen::inRange<std::size_t>(1, most_columns + 1);
        // The columns, then y: one block of values for both states.
        const auto values = *columns_of(rows, width + 1);

        State plain(Shape{.columns = width + 1, .target = false});
        add_in_order(plain, values, rows, width + 1);
        // The target's state in two parts, cut anywhere, merged.
        const auto cut = *rc::gen::inRange<std::size_t>(0, rows + 1);
        State target(Shape{.columns = width, .target = true});
        add_in_order(target, rows_of(values, rows, width + 1, 0, cut), cut, width + 1);
        State rest(Shape{.columns = width, .target = true});
        add_in_order(rest, rows_of(values, rows, width + 1, cut, rows), rows - cut, width + 1);
        target.merge(rest);

        const auto p = plain.moments();
        const auto t = target.moments();
        RC_ASSERT(t.count() == rows);
        RC_ASSERT(within(t.y_mean(), mean_of(p, width), mean_scale(p, width), merged_ulps));
        RC_ASSERT(within(t.yty(), p.xtx(width, width), entry_scale(p, width, width), merged_ulps));
        for (std::size_t i = 0; i < width; ++i) {
            RC_ASSERT(within(t.xty(i), p.xtx(i, width), entry_scale(p, i, width), merged_ulps));
        }
        assert_agree(t, p, width);
    });
}
