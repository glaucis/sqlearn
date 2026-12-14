/// @file
/// What the float32 kernels share (docs/specs/native-engine-phase-3b.md
/// §4.1): the Boost.Math policy of a float answer, the logs of a tail and of
/// a density, and the hand-over to the float64 function.
///
/// A float answer needs about 2^-24 of itself, so each kernel computes in
/// plain double to about 1e-11 relative, far inside 4 float ULPs and close
/// enough that its rounding to float is the float64 function's rounding, or
/// its neighbour where the exact value lies within about 1e-11 of halfway
/// between two floats: no double-double, Boost's series and root finders
/// stopped at FloatPolicy's 36 bits, no refinement steps. Where that cannot
/// be certain (a log near 0, a cancellation, a tail or density near the
/// doubles' underflow, degrees of freedom where Boost's own error grows, an
/// error Boost reports, the edges and the refusals) a kernel hands the call
/// to the float64 function and rounds its answer, which is within 4 double
/// ULPs: those calls cost what the float64 function costs. The dist group's
/// own.
#pragma once

#include "dist/policy.hpp" // IWYU pragma: keep (first: the policy before any distribution)

#include "core/error.hpp"

#include <cmath>
#include <cstdlib>
#include <optional>

namespace sq::dist::f32 {

/// The bits a float kernel's Boost.Math calls stop at: their series end and
/// their root finders settle about 2^-36 (1.5e-11) of the answer, against
/// a float's 2^-24 (6e-8).
inline constexpr int float_digits = 36;

/// The policy of a float kernel's Boost.Math calls: the dist group's, its
/// precision cut to float_digits (which keeps Boost's 53-bit rational
/// approximations and Lanczos sum: it picks the float ones only at 24 bits
/// or fewer).
using FloatPolicy =
    boost::math::policies::normalise<Policy, boost::math::policies::digits2<float_digits>>::type;

/// Below this a tail or a density is too near the doubles' underflow for
/// its log from its value: Boost's chi² density at 1e-307 was 2% off (its
/// intermediate products in the subnormals).
inline constexpr double smallest_logged = 1e-250;

/// A tail whose rough log (its density's log and log x, the leading term's
/// size) is below this lies far below smallest_logged (log 1e-250 is
/// −575.6): its log is the float64 function's, handed on before Boost's
/// tail is computed only to be dropped. The estimate decides cost alone:
/// a call handed on wrongly is answered exactly all the same.
inline constexpr double hopeless_log = -640;

/// Return the log of the asked tail T, computing first the tail guessed to
/// be the smaller (below ½), so most calls cost one tail: where T is that
/// one, log T; where its complement U is, log1p(−U) (U computed as itself:
/// its relative error is the log's). A misjudged guess (the first tail
/// computed is above ½) costs the other tail too, and gives the same
/// answer. log T is formed only where T is at most ½ (its log at least
/// log 2 in size, so T's relative error is the log's absolute error and at
/// most 1.5 times its relative) and at least smallest_logged; else nothing.
/// @tparam Asked A callable returning T.
/// @tparam Other A callable returning U = 1 − T.
/// @param asked_is_small Whether T is guessed the smaller tail.
/// @param asked T's maker.
/// @param other U's maker.
/// @return The log, or nothing.
template <class Asked, class Other>
[[nodiscard]] std::optional<double> log_of_tail(bool asked_is_small, Asked asked, Other other) {
    constexpr double half = 0.5;
    const auto from_asked = [](double tail) -> std::optional<double> {
        if (!(tail >= smallest_logged)) {
            return std::nullopt;
        }
        return std::log(tail);
    };
    if (asked_is_small) {
        const double tail = asked();
        return tail <= half ? from_asked(tail) : std::log1p(-other());
    }
    const double complement = other();
    return complement <= half ? std::log1p(-complement) : from_asked(asked());
}

/// Return the log of a density from the density, where it is at least
/// smallest_logged, finite, and its log at least 1e-2 in size: where the
/// log is near 0, the density's error of about 1e-13 would be the log's
/// relative error divided by its size, past a float's digits (the zero of
/// logpdf, a ruled corner of the float64 functions).
/// @param density The density, to about 1e-12 relative.
/// @return The log, or nothing.
[[nodiscard]] inline std::optional<double> log_of_density(double density) {
    constexpr double log_density_floor = 1e-2;
    if (!(density >= smallest_logged) || !std::isfinite(density)) {
        return std::nullopt;
    }
    const double log = std::log(density);
    if (std::abs(log) < log_density_floor) {
        return std::nullopt;
    }
    return log;
}

/// Return `sum` where a sum of terms whose sizes add to `magnitude` keeps a
/// float's digits: the terms' roundings, a few times 1e-16 of `magnitude`,
/// stay below about 1e-12 of the sum. Nothing where they cancel more.
/// @param sum The sum.
/// @param magnitude The sum of the terms' sizes.
/// @return The sum, or nothing.
[[nodiscard]] inline std::optional<double> without_cancellation(double sum, double magnitude) {
    constexpr double most_cancellation = 1e4;
    if (std::isfinite(sum) && std::abs(sum) * most_cancellation >= magnitude) {
        return sum;
    }
    return std::nullopt;
}

/// Return a quantile Boost answered where it is finite: where it is not,
/// Boost met an overflow it ignored (F's quantile is ∞ wherever its
/// incomplete beta's inverse rounds to 1, at isf below 2^-54 with both
/// degrees of freedom 2, though the answer, about 1/p, is a float down to
/// p of 3e-39), and the float64 function answers.
/// @param quantile Boost's answer.
/// @return It, or nothing.
[[nodiscard]] inline std::optional<double> finite(double quantile) {
    if (std::isfinite(quantile)) {
        return quantile;
    }
    return std::nullopt;
}

/// Return the kernel's answer: `fast`'s, rounded to float, or the float64
/// function's where `fast` gives nothing or Boost reports an error. Boost's
/// errors reach the dist group's handlers (dist.cpp), which throw
/// core::PreconditionError: in the float64 functions sqlearn's own bug,
/// here only a sign that Boost's double cannot answer the call (its root
/// finder at F's quantiles with degrees of freedom below about 0.02
/// converged onto its range's end), so the float64 function, whose code
/// is sqlearn's own, answers it.
/// @tparam Fast A callable returning std::optional<double>.
/// @tparam Float64 A callable returning the float64 function's answer.
/// @param fast The kernel's own way.
/// @param float64 The float64 function, at the same arguments.
/// @return The answer, rounded to float.
template <class Fast, class Float64> [[nodiscard]] float answered(Fast fast, Float64 float64) {
    try {
        if (const std::optional<double> answer = fast()) {
            return static_cast<float>(*answer);
        }
    } catch (const core::PreconditionError &) {
        // Boost could not answer it: the float64 function does.
        return static_cast<float>(float64());
    }
    return static_cast<float>(float64());
}

} // namespace sq::dist::f32
