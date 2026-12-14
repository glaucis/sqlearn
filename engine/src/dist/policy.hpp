/// @file
/// The one Boost.Math policy every distribution call takes, and the one
/// header that includes Boost's policy headers: every distribution source
/// includes it before any Boost distribution header
/// (docs/specs/native-engine-phase-3b.md §4.3).
///
/// Double is computed in double (no promotion to long double), so every
/// platform runs the same algorithm. sqlearn answers every edge (NaN, the
/// support's ends, infinities, p of 0 or 1) before any computation, so an
/// overflow or an underflow Boost meets is an honest answer (±∞, 0), ignored.
/// A domain, pole, evaluation or rounding error Boost still reports is
/// sqlearn's bug, never Boost's own exception:
/// its handlers (dist.cpp) throw core::PreconditionError, which the
/// extension's guard turns into DuckDB's error, never a crash (ADR 0065).
///
/// Boost's root finders (behind t's quantile and chi²'s starting point;
/// F's quantiles are sqlearn's own) raise their
/// evaluation errors through Boost's default policy, not the caller's, and
/// that default throws Boost's own exception. So the default is set here to
/// match Policy, before any Boost header: its errors go to the same
/// handlers, and its overflow and underflow are ignored.
#pragma once

#ifdef BOOST_MATH_POLICY_HPP
#error "dist/policy.hpp must be included before any Boost.Math header"
#endif

// NOLINTBEGIN(cppcoreguidelines-macro-usage): Boost's default policy is set
// by these macros alone.
#define BOOST_MATH_DOMAIN_ERROR_POLICY user_error
#define BOOST_MATH_POLE_ERROR_POLICY user_error
#define BOOST_MATH_EVALUATION_ERROR_POLICY user_error
#define BOOST_MATH_ROUNDING_ERROR_POLICY user_error
#define BOOST_MATH_OVERFLOW_ERROR_POLICY ignore_error
#define BOOST_MATH_UNDERFLOW_ERROR_POLICY ignore_error
#define BOOST_MATH_PROMOTE_DOUBLE_POLICY false
// NOLINTEND(cppcoreguidelines-macro-usage)

// MSVC's C4714, a function marked __forceinline left out of line: Boost.Math
// marks some of its own so (BOOST_MATH_FORCEINLINE), and MSVC's optimiser
// warns as it compiles their code in ours, past /external:W0, which turns off
// every other warning of Boost's headers. Whether the optimiser inlines them
// changes no answer. Every source that includes Boost includes this header
// first, so the warning is off for the whole of each.
#ifdef _MSC_VER
#pragma warning(disable : 4714)
#endif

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
    boost::math::policies::evaluation_error<boost::math::policies::user_error>,
    boost::math::policies::rounding_error<boost::math::policies::user_error>>;

} // namespace sq::dist

// The handlers Policy's user_error calls, for double alone (the rounding
// error's for each type Boost rounds a double to: double, int, long and
// long long): defined and
// instantiated once, in dist.cpp, so no source instantiates its own, and a
// call with another type fails to link.
namespace boost::math::policies {
extern template double user_domain_error<double>(const char *function, const char *message,
                                                 const double &val);
extern template double user_pole_error<double>(const char *function, const char *message,
                                               const double &val);
extern template double user_evaluation_error<double>(const char *function, const char *message,
                                                     const double &val);
extern template double user_rounding_error<double, double>(const char *function,
                                                           const char *message, const double &val,
                                                           const double &t);
extern template int user_rounding_error<double, int>(const char *function, const char *message,
                                                     const double &val, const int &t);
extern template long user_rounding_error<double, long>(const char *function, const char *message,
                                                       const double &val, const long &t);
extern template long long user_rounding_error<double, long long>(const char *function,
                                                                 const char *message,
                                                                 const double &val,
                                                                 const long long &t);
} // namespace boost::math::policies
