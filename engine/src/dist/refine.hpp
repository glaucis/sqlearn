/// @file
/// A bounded Newton refinement of an inverse: the x where a monotone function
/// (a distribution's cdf or sf, or the special function under it) takes a
/// target value, started from an estimate (Boost's own inverse), for where
/// Boost's inverse misses the 4-ULP bar (docs/specs/native-engine-phase-3b.md
/// §4.3). Bounded: at most a given number of steps, a step leaving the
/// domain halved back into it, and the best iterate kept (the one whose
/// value is nearest the target), so it never hangs and never answers worse
/// than its start. Near the root Newton doubles the correct digits a step;
/// at the root it ends when a step no longer moves x, or the value is the
/// target. Its answer also carries the last Newton correction from the best
/// iterate, unapplied: a double-double of the root, for a caller that forms
/// mean + sd · x and would lose digits to the cancellation (the normal's
/// ppf). The dist group's own.
#pragma once

#include "dist/double_double.hpp"

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <limits>
#include <numbers>
#include <optional>

namespace sq::dist {

/// A function's value at a point and its slope there.
struct Evaluation {
    double value; ///< The function's value.
    double slope; ///< Its derivative, not 0 where the root is sought.
};

/// The domain an iterate must stay inside, open at both ends.
struct Domain {
    double lower = -std::numeric_limits<double>::infinity(); ///< Below every iterate.
    double upper = std::numeric_limits<double>::infinity();  ///< Above every iterate.
};

/// Return the Newton step from `at` towards `target`, (target − value) /
/// slope, or 0 when it is not finite. A zero slope gives 0 without
/// dividing, so MSVC sees no division by zero (C4723) where a caller's
/// slope is a constant 0.
/// @param target The value sought.
/// @param at The value and slope at the current iterate.
/// @return The step, finite.
[[nodiscard]] inline double newton_step(double target, const Evaluation &at) {
    if (at.slope == 0.0) {
        return 0.0;
    }
    const double step = (target - at.value) / at.slope;
    return std::isfinite(step) ? step : 0.0;
}

/// Return the x where `function` takes `target`, as a double-double: hi the
/// best iterate of at most `most_steps` Newton steps from `start`, lo the
/// Newton correction from it, (target − value) / slope, unapplied (0 when
/// the slope or the value is not finite).
/// @param function Called with an x inside `domain`; returns its value and
/// slope (Evaluation).
/// @param target The value sought.
/// @param start The first iterate, inside `domain`.
/// @param most_steps The most Newton steps taken, at least 0.
/// @param domain Where the iterates stay: a step past a bound goes halfway
/// to it instead.
/// @return The root, hi + lo.
template <class Function>
[[nodiscard]] DoubleDouble refine_root(Function function, double target, double start,
                                       int most_steps, Domain domain = {}) {
    const auto correction = [&](const Evaluation &at) { return newton_step(target, at); };
    double x = start;
    Evaluation at = function(x);
    double best = x;
    Evaluation best_at = at;
    for (int step = 0; step < most_steps; ++step) {
        if (at.value == target) {
            break;
        }
        double next = x + correction(at);
        if (next <= domain.lower) {
            next = x - ((x - domain.lower) / 2);
        } else if (next >= domain.upper) {
            next = x + ((domain.upper - x) / 2);
        }
        if (next == x || !std::isfinite(next)) {
            break;
        }
        x = next;
        at = function(x);
        if (std::abs(target - at.value) < std::abs(target - best_at.value) ||
            std::isnan(best_at.value)) {
            best = x;
            best_at = at;
        }
    }
    return {.hi = best, .lo = correction(best_at)};
}

/// Return the x where `cdf_or_sf` takes `p`: refine_root's root rounded to
/// the nearest double.
/// @param cdf_or_sf Called with an x inside `domain`; returns the tail's
/// value and its slope (negative for sf).
/// @param p The probability sought.
/// @param start The first iterate, Boost's inverse.
/// @param most_steps The most Newton steps taken.
/// @param domain Where the iterates stay.
/// @return The quantile.
template <class Function>
[[nodiscard]] double refine_quantile(Function cdf_or_sf, double p, double start, int most_steps,
                                     Domain domain = {}) {
    return to_double(refine_root(cdf_or_sf, p, start, most_steps, domain));
}

/// An inverse's residual at x, where Newton's method runs in u = log x on
/// a tail's log: the log miss and the step in u.
struct NewtonStep {
    double miss; ///< log T − log r: rising with x for the lower tail, falling for the upper.
    double du;   ///< Newton's step in u.
};

/// Newton's search for the root in x: the bracket the steps have found, and
/// the best iterate (its miss the smallest).
struct NewtonSearch {
    double below = 0;                                       ///< The root lies above.
    double above = std::numeric_limits<double>::infinity(); ///< And below.
    double best = 0;                                        ///< The best iterate.
    NewtonStep best_step{.miss = std::numeric_limits<double>::infinity(), .du = 0}; ///< Its step.

    /// Take in the step at x: the best iterate, and the bracket's side.
    /// @param x The iterate.
    /// @param s Its step.
    void see(double x, const NewtonStep &s) {
        if (std::abs(s.miss) < std::abs(best_step.miss) || std::isnan(best_step.miss)) {
            best = x;
            best_step = s;
        }
        // The root is above x where the step goes up.
        if (s.du > 0) {
            below = x;
        } else {
            above = x;
        }
    }

    /// Return the next iterate from x: Newton's step, as x + x du under ¼
    /// and x e^du above (at most e^40); outside the bracket, its halving in u
    /// where both ends are known, else the largest step toward the root;
    /// kept inside the doubles above 0.
    /// @param x The iterate.
    /// @param s Its step.
    /// @return The next iterate.
    [[nodiscard]] double next(double x, const NewtonStep &s) const {
        constexpr double small_step = 0.25;
        constexpr double largest_step = 40;
        double to = std::abs(s.du) < small_step
                        ? std::fma(x, s.du, x)
                        : x * std::exp(std::clamp(s.du, -largest_step, largest_step));
        if (to < below || to > above) {
            to = below > 0 && std::isfinite(above)
                     ? std::sqrt(below) * std::sqrt(above)
                     : x * std::exp(s.du > 0 ? largest_step : -largest_step);
        }
        return std::clamp(to, std::numeric_limits<double>::denorm_min(),
                          std::numeric_limits<double>::max());
    }
};

/// Return the answer where the step at x settles it: x itself at no miss;
/// where x is the largest double and the root lies above, ∞ from half an
/// ULP past it and the largest double below that; 0 or the least
/// double where x is the least and the root lies below, as the root rounds;
/// x + x du where du is below 2^-40 (Newton's next error, about du², is
/// beneath the doubles). Else nothing.
/// @param x The iterate.
/// @param s Its step.
/// @return The answer, or nothing.
[[nodiscard]] inline std::optional<double> settled(double x, const NewtonStep &s) {
    constexpr double converged = 0x1p-40;
    if (s.miss == 0) {
        return x;
    }
    if (x == std::numeric_limits<double>::max() && s.du > 0) {
        // The root is about x e^du: ∞ only from half an ULP of the largest
        // double past it (relative 2^-54), as it rounds; else the largest
        // (at chi²'s df = the largest double, the mean plus a few sd rounds
        // there).
        constexpr double half_ulp = 0x1p-54;
        return s.du < half_ulp ? x : std::numeric_limits<double>::infinity();
    }
    const double least = std::numeric_limits<double>::denorm_min();
    if (x == least && s.du < 0) {
        return s.du < -std::numbers::ln2 ? 0 : least;
    }
    if (std::abs(s.du) < converged) {
        return std::fma(x, s.du, x);
    }
    return std::nullopt;
}

} // namespace sq::dist
