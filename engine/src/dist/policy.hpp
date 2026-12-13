/// @file
/// The one Boost.Math policy every distribution call takes, and the one
/// header that includes Boost's policy headers: every distribution source
/// includes it before any Boost distribution header
/// (docs/specs/native-engine-phase-3b.md §4.3).
///
/// Double is computed in double (no promotion to long double), so every
/// platform runs the same algorithm. sqlearn answers every edge (NaN, the
/// support's ends, infinities, p of 0 or 1) before Boost is called, so an
/// overflow or an underflow Boost meets is an honest answer (±∞, 0), ignored.
/// A domain, pole or evaluation error Boost still reports is sqlearn's bug:
/// its handlers (dist.cpp) throw core::PreconditionError, which the
/// extension's guard turns into DuckDB's error, never a crash (ADR 0065).
#pragma once

#include <boost/math/policies/error_handling.hpp> // IWYU pragma: export
#include <boost/math/policies/policy.hpp>         // IWYU pragma: export

namespace sq::dist {

/// The policy of every Boost.Math call of the dist group.
using Policy = boost::math::policies::policy<
    boost::math::policies::promote_float<false>, boost::math::policies::promote_double<false>,
    boost::math::policies::overflow_error<boost::math::policies::ignore_error>,
    boost::math::policies::underflow_error<boost::math::policies::ignore_error>,
    boost::math::policies::domain_error<boost::math::policies::user_error>,
    boost::math::policies::pole_error<boost::math::policies::user_error>,
    boost::math::policies::evaluation_error<boost::math::policies::user_error>>;

} // namespace sq::dist

// The handlers Policy's user_error calls, for double alone: defined and
// instantiated once, in dist.cpp, so no source instantiates its own.
namespace boost::math::policies {
extern template double user_domain_error<double>(const char *function, const char *message,
                                                 const double &val);
extern template double user_pole_error<double>(const char *function, const char *message,
                                               const double &val);
extern template double user_evaluation_error<double>(const char *function, const char *message,
                                                     const double &val);
} // namespace boost::math::policies
