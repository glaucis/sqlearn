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

#include <cmath>
#include <cstdlib>
#include <limits>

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
    const auto correction = [&](const Evaluation &at) {
        const double step = (target - at.value) / at.slope;
        return std::isfinite(step) ? step : 0.0;
    };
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

} // namespace sq::dist
