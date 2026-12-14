/// @file
/// One tail's log in double-double, and the other tail and both values from
/// it, for the families whose tails come one at a time from the incomplete
/// gamma and beta functions (chi², F): the other tail kept to its own
/// digits where it is small (docs/specs/native-engine-phase-3b.md §4.3).
/// The dist group's own.
#pragma once

#include "dist/double_double.hpp"
#include "dist/log_gamma.hpp"

#include <cmath>
#include <cstdlib>
#include <numbers>

namespace sq::dist {

/// One tail's log at a point, in double-double; the other tail and the
/// values follow from it (Tail's functions), only those asked for.
struct Tail {
    DoubleDouble log; ///< log P or log Q.
    bool upper;       ///< Whether it is Q's.
};

/// Below this |log T|, the other tail is −expm1(log T), Taylor's.
inline constexpr double expm1_end = 0.25;

/// Return the other tail's value: −expm1(log T) where T is near 1, so a
/// small other tail keeps its digits; 1 − e^(log T) by exp_dd (within 1e-31)
/// while T is above ½, the other tail below it then and its relative error
/// that of e^(log T) times up to 3 (an inverse's condition can magnify
/// exp_extended's 5e-19 past the bar: 3 ULPs seen at chi² ppf(0.75, 0.001));
/// else by exp_extended.
/// @param t The tail.
/// @return The other tail.
[[nodiscard]] inline DoubleDouble other_value(const Tail &t) {
    if (std::abs(t.log.hi) < expm1_end) {
        return -expm1_small(t.log);
    }
    return DoubleDouble{.hi = 1, .lo = 0} -
           (t.log.hi > -std::numbers::ln2 ? exp_dd(t.log) : exp_extended(t.log));
}

/// Return the asked-for tail's value: P (cdf) or Q (sf).
/// @param t The tail known.
/// @param upper Whether Q is asked for.
/// @return Its value, within about 5e-19 of it relative (exp_extended).
[[nodiscard]] inline DoubleDouble tail_value(const Tail &t, bool upper) {
    return t.upper == upper ? exp_extended(t.log) : other_value(t);
}

/// Return the asked-for tail's log: the known one's, or the other's, log1p(−T)
/// where T is at most ½ (so a log near 0 keeps its digits), else the log of
/// the other tail (at most ½).
/// @param t The tail known.
/// @param upper Whether log Q is asked for.
/// @return The log.
[[nodiscard]] inline DoubleDouble tail_log(const Tail &t, bool upper) {
    if (t.upper == upper) {
        return t.log;
    }
    if (t.log.hi <= -std::numbers::ln2) {
        return log1p_dd(-exp_extended(t.log));
    }
    return fast_log_dd(other_value(t));
}

} // namespace sq::dist
