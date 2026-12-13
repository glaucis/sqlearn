/// @file
/// The dist group's bounded Newton refinement (dist/refine.hpp): a root to
/// the nearest double and its correction beyond it, the domain kept, the
/// best iterate answered where Newton wanders, and never more steps than
/// allowed.
#include "dist/double_double.hpp"
#include "dist/refine.hpp"

#include <catch2/catch_test_macros.hpp>

#include <cmath>
#include <cstdlib>
#include <limits>

namespace {

using sq::dist::DoubleDouble;
using sq::dist::Evaluation;
using sq::dist::refine_quantile;
using sq::dist::refine_root;

/// u, half the machine epsilon.
constexpr double u = std::numeric_limits<double>::epsilon() / 2;

} // namespace

TEST_CASE("refine_root finds a root and its correction") {
    // x³ = 2 from 1: the cube root of 2 to the nearest double, mpmath's
    // (mp.cbrt(2) rounded), not libm's: glibc's cbrt(2) is an ULP above it.
    constexpr double target = 2;
    constexpr double cube_root = 1.2599210498948732;
    constexpr int steps = 20;
    const auto cube = [](double x) { return Evaluation{.value = x * x * x, .slope = 3 * x * x}; };
    CHECK(refine_root(cube, target, 1, steps).hi == cube_root);
    CHECK(refine_quantile(cube, target, 1, steps) == cube_root);

    // The correction is as good as the value it comes of: with the residual
    // x³ − 2 formed in double-double and rounded once, so exact to u of
    // itself, hi + lo is the root to double-double. mpmath at 40 digits:
    // mp.cbrt(2) − 1.2599210498948732 = −2.589933375300507e-17.
    const auto residual = [](double x) {
        const DoubleDouble cubed = sq::dist::square({.hi = x, .lo = 0}) * x;
        return Evaluation{.value = sq::dist::to_double(cubed - target), .slope = 3 * x * x};
    };
    constexpr double low = -2.589933375300507e-17;
    const DoubleDouble root = refine_root(residual, 0, 1, steps);
    CHECK(root.hi == cube_root);
    CHECK(std::abs(root.lo - low) <= 4 * u * std::abs(low));
}

TEST_CASE("refine_root keeps its iterates inside the domain") {
    // log x = 0 from 10: Newton's first step goes to 10 − 2.3 · 10 < 0,
    // outside log's domain; halved back toward 0 instead, it reaches 1.
    constexpr double start = 10;
    constexpr int steps = 60;
    int calls = 0;
    const auto log = [&](double x) {
        ++calls;
        CHECK(x > 0);
        return Evaluation{.value = std::log(x), .slope = 1 / x};
    };
    const DoubleDouble root = refine_root(log, 0, start, steps, {.lower = 0});
    CHECK(root.hi == 1);
    CHECK(root.lo == 0);
    CHECK(calls <= steps + 1);
}

TEST_CASE("refine_root answers its best iterate and never hangs") {
    // atan x = 0 from 2: Newton diverges (|x| grows each step). The answer
    // is the start, the best of the iterates, and only the steps allowed are
    // taken.
    constexpr double start = 2;
    constexpr int steps = 5;
    int calls = 0;
    const auto atan = [&](double x) {
        ++calls;
        return Evaluation{.value = std::atan(x), .slope = 1 / (1 + (x * x))};
    };
    const DoubleDouble root = refine_root(atan, 0, start, steps);
    CHECK(root.hi == start);
    CHECK(calls == steps + 1);
    // No step at all: the start, and its correction.
    calls = 0;
    const DoubleDouble none = refine_root(atan, 0, start, 0);
    CHECK(none.hi == start);
    CHECK(calls == 1);
    // A slope of 0 moves nothing: the start, no correction.
    const auto flat = [](double) { return Evaluation{.value = 1, .slope = 0}; };
    const DoubleDouble still = refine_root(flat, 0, start, steps);
    CHECK(still.hi == start);
    CHECK(still.lo == 0);
}
