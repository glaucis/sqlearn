/// @file
/// The dist group's exact references (#102's layer 1, spec §4.4 of
/// docs/specs/native-engine-phase-3b.md): each of the 32 functions against
/// the same Boost.Math distribution computed at 50 digits
/// (Boost.Multiprecision's cpp_bin_float_50, through the same policy, its
/// type changed), on a fixed grid, the double's error measured in ULPs of
/// the correctly rounded 50-digit answer (for ppf and isf, in x). They catch
/// rounding errors of the double path, not mistakes of Boost's method, which
/// both share; mpmath stays the independent witness (validate_dist).
///
/// A point is skipped, and counted, where the double side refuses it as one
/// of Boost's known limits (core::PreconditionError, the families' own
/// tests list them), or where Boost at 50 digits itself fails (its policy's
/// handler, below): each count is held to what was measured, so a new skip
/// fails the test as surely as a new error.
// dist/policy.hpp sets Boost's default policy, so it comes before any Boost
// header, Boost.Multiprecision's included.
#include "dist/policy.hpp" // IWYU pragma: keep

#include "core/error.hpp"
#include "dist/dist.hpp"
#include "dist_tests/support.hpp"

#include <boost/multiprecision/cpp_bin_float.hpp>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <format>
#include <limits>
#include <map>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view> // IWYU pragma: keep (kind_name's, streamed)
#include <tuple>
#include <utility>
#include <vector>

namespace {

/// The 50-digit type of the references.
using Real = boost::multiprecision::cpp_bin_float_50;

/// What the 50-digit side's policy handlers throw: Boost at 50 digits
/// itself failed at the point, which is then skipped and counted.
class ReferenceFailure : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

/// Throw ReferenceFailure naming Boost's error.
/// @param what The error's kind.
/// @param function Boost's function.
/// @param message Boost's message.
[[noreturn]] void reference_failure(const char *what, const char *function, const char *message) {
    throw ReferenceFailure(std::format("{} error at 50 digits in {}: {}", what,
                                       function == nullptr ? "?" : function,
                                       message == nullptr ? "" : message));
}

} // namespace

// The handlers sq::dist::Policy's user_error calls, at 50 digits: the
// double's are dist.cpp's, which throw core::PreconditionError; these throw
// ReferenceFailure, so a failure of the reference is never taken for one of
// the double's. Declared before any Boost distribution header instantiates
// a call of them.
namespace boost::math::policies {
template <>
Real user_domain_error<Real>(const char *function, const char *message, const Real & /*val*/) {
    reference_failure("domain", function, message);
}
template <>
Real user_pole_error<Real>(const char *function, const char *message, const Real & /*val*/) {
    reference_failure("pole", function, message);
}
template <>
Real user_evaluation_error<Real>(const char *function, const char *message, const Real & /*val*/) {
    reference_failure("evaluation", function, message);
}
template <>
Real user_rounding_error<Real, Real>(const char *function, const char *message,
                                     const Real & /*val*/, const Real & /*t*/) {
    reference_failure("rounding", function, message);
}
template <>
int user_rounding_error<Real, int>(const char *function, const char *message, const Real & /*val*/,
                                   const int & /*t*/) {
    reference_failure("rounding", function, message);
}
template <>
long user_rounding_error<Real, long>(const char *function, const char *message,
                                     const Real & /*val*/, const long & /*t*/) {
    reference_failure("rounding", function, message);
}
template <>
long long user_rounding_error<Real, long long>(const char *function, const char *message,
                                               const Real & /*val*/, const long long & /*t*/) {
    reference_failure("rounding", function, message);
}
// Boost.Multiprecision rounds a float, or a long double, through Boost.Math's
// default policy as it converts one (cpp_bin_float's assign_float), which
// policy.hpp's default sends here too: a float on every place, a long double
// where it is wider than a double (Linux on arm64 and x64).
template <>
float user_rounding_error<float, float>(const char *function, const char *message,
                                        const float & /*val*/, const float & /*t*/) {
    reference_failure("rounding", function, message);
}
template <>
int user_rounding_error<float, int>(const char *function, const char *message,
                                    const float & /*val*/, const int & /*t*/) {
    reference_failure("rounding", function, message);
}
template <>
long double user_rounding_error<long double, long double>(const char *function, const char *message,
                                                          const long double & /*val*/,
                                                          const long double & /*t*/) {
    reference_failure("rounding", function, message);
}
template <>
int user_rounding_error<long double, int>(const char *function, const char *message,
                                          const long double & /*val*/, const int & /*t*/) {
    reference_failure("rounding", function, message);
}
} // namespace boost::math::policies

#include <boost/math/distributions/chi_squared.hpp>
#include <boost/math/distributions/complement.hpp>
#include <boost/math/distributions/fisher_f.hpp>
#include <boost/math/distributions/normal.hpp>
#include <boost/math/distributions/students_t.hpp>

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

namespace {

using sq::dist::Family;
using sq::dist::Kind;
using sq::dist::testing::is_inverse;
using sq::dist::testing::kind_name;
using sq::dist::testing::ulps;

/// The degrees of freedom of the grid, for t, chi² and each of F's two.
constexpr std::array dfs = {0.5, 1.0, 2.5, 10.0, 1e3, 1e9};

/// The probabilities of the grid: ppf's and isf's p, and the tails the x
/// grid reaches (x_grid).
constexpr std::array ps = {1e-300, 1e-10, 0.05, 0.5, 0.95, 1 - 1e-10};

/// The x of every chi² and F grid: the support's edge, 0 and 1e-300, and two
/// points of the bulk.
constexpr std::array edge_xs = {0.0, 1e-300, 1.0, 2.0};

/// The standard units off the centre of every normal and t grid.
constexpr std::array standard_units = {-2.0, -1.0, 1.0, 2.0};

/// The probabilities whose 50-digit quantiles, in each tail, are x of the
/// grid: the tails down to 1e-300 and the bulk.
constexpr std::array tail_ps = {1e-300, 1e-100, 1e-30, 1e-10, 0.05, 0.5, 0.95};

/// The largest upper tail at which logsf is measured (expected_logsf).
constexpr double largest_logsf_tail = 0.5;

/// A degree of freedom from which Boost's double path loses about df × ε:
/// the bounds' second column.
constexpr double large_df = 1e9;

/// The normal's (mean, sd) pairs of the grid.
constexpr std::array<std::array<double, 2>, 3> normals = {{{0.0, 1.0}, {2.5, 10.0}, {-1e3, 1e-3}}};

/// A distribution and its parameters: the normal's mean and sd, t's and
/// chi²'s df (second unused), F's dfn and dfd.
struct Case {
    Family family; ///< The distribution.
    double first;  ///< The mean, df, or dfn.
    double second; ///< The sd, or dfd; 0 for t and chi².
};

/// Return the family's SQL name.
/// @param family The family.
/// @return "norm", "t", "chi2" or "f".
[[nodiscard]] std::string family_name(Family family) {
    switch (family) {
    case Family::norm:
        return "norm";
    case Family::t:
        return "t";
    case Family::chi2:
        return "chi2";
    case Family::f:
        return "f";
    }
    return "";
}

/// Return the double answer, sqlearn's.
/// @param c The distribution.
/// @param kind What it gives.
/// @param x x, or p for ppf and isf.
/// @return The answer.
[[nodiscard]] double ours(const Case &c, Kind kind, double x) {
    switch (c.family) {
    case Family::norm:
        return sq::dist::norm(kind, x, c.first, c.second);
    case Family::t:
        return sq::dist::t(kind, x, c.first);
    case Family::chi2:
        return sq::dist::chi2(kind, x, c.first);
    case Family::f:
        return sq::dist::f(kind, x, c.first, c.second);
    }
    return std::numeric_limits<double>::quiet_NaN();
}

/// Return the kind's answer at 50 digits from Boost's distribution `d`,
/// the logs aside: they are made from the density and the tails
/// (expected).
/// @param d The distribution, on Real.
/// @param kind What it gives: pdf, cdf, sf, ppf or isf.
/// @param x x, or p for ppf and isf.
/// @return The answer at 50 digits.
// NOLINTBEGIN(clang-analyzer-security.ArrayBound): the static analyser
// follows Boost.Multiprecision's cpp_int arithmetic, under the 50-digit
// functions and the logs called from here to expected's end, into an array
// access past a limb buffer it cannot prove the size of
// (cpp_int/add_unsigned.hpp, misc.hpp); the findings lie in Boost's
// headers, reached from these lines alone.
template <class Distribution>
[[nodiscard]] Real exact(const Distribution &d, Kind kind, const Real &x) {
    using boost::math::cdf;
    using boost::math::complement;
    using boost::math::pdf;
    using boost::math::quantile;
    switch (kind) {
    case Kind::pdf:
    case Kind::logpdf:
        return pdf(d, x);
    case Kind::cdf:
    case Kind::logcdf:
        return cdf(d, x);
    case Kind::sf:
    case Kind::logsf:
        return cdf(complement(d, x));
    case Kind::ppf:
        return quantile(d, x);
    case Kind::isf:
        return quantile(complement(d, x));
    }
    return Real{0};
}

/// Return the reference's answer at 50 digits, the same Boost distribution
/// as sqlearn's through the same policy: for logpdf the density, for logcdf
/// the lower tail, for logsf the upper tail, whose logs expected takes.
/// @param c The distribution.
/// @param kind What it gives.
/// @param x x, or p for ppf and isf.
/// @return The answer at 50 digits.
/// @throws ReferenceFailure when Boost at 50 digits fails.
[[nodiscard]] Real reference(const Case &c, Kind kind, double x) {
    using sq::dist::Policy;
    const Real at{x};
    switch (c.family) {
    case Family::norm:
        return exact(boost::math::normal_distribution<Real, Policy>(Real{c.first}, Real{c.second}),
                     kind, at);
    case Family::t:
        return exact(boost::math::students_t_distribution<Real, Policy>(Real{c.first}), kind, at);
    case Family::chi2:
        return exact(boost::math::chi_squared_distribution<Real, Policy>(Real{c.first}), kind, at);
    case Family::f:
        return exact(
            boost::math::fisher_f_distribution<Real, Policy>(Real{c.first}, Real{c.second}), kind,
            at);
    }
    return Real{0};
}

/// Return the reference's answer, or nothing where Boost at 50 digits fails.
/// @param c The distribution.
/// @param kind What it gives.
/// @param x x, or p for ppf and isf.
/// @return The answer at 50 digits, or nothing.
[[nodiscard]] std::optional<Real> try_reference(const Case &c, Kind kind, double x) {
    // Each 50-digit answer once: the grid's quantiles are ppf's and isf's
    // too, logpdf takes pdf's density and logsf sf's tail (exact), and a
    // quantile at 50 digits with a df of 1e9 takes seconds.
    const auto base_of = [](Kind k) {
        switch (k) {
        case Kind::logpdf:
            return Kind::pdf;
        case Kind::logcdf:
            return Kind::cdf;
        case Kind::logsf:
            return Kind::sf;
        case Kind::pdf:
        case Kind::cdf:
        case Kind::sf:
        case Kind::ppf:
        case Kind::isf:
            break;
        }
        return k;
    };
    const Kind base = base_of(kind);
    using Key = std::tuple<Family, double, double, Kind, double>;
    static std::map<Key, std::optional<Real>> answers;
    const Key key{c.family, c.first, c.second, base, x};
    if (const auto found = answers.find(key); found != answers.end()) {
        return found->second;
    }
    std::optional<Real> answer;
    try {
        answer = reference(c, base, x);
    } catch (const ReferenceFailure &) {
        answer = std::nullopt;
    }
    answers.emplace(key, answer);
    return answer;
}

/// Add `x` to `xs` when it is finite and not there yet.
/// @param xs The x so far.
/// @param x The x.
void add_once(std::vector<double> &xs, double x) {
    if (std::isfinite(x) && std::ranges::find(xs, x) == xs.end()) {
        xs.push_back(x);
    }
}

/// Return the x of the grid for one distribution: the support's edge (0 and
/// 1e-300 for chi² and F, whose support starts at 0), the bulk (the 50-digit
/// quantiles at 0.05, 0.5 and 0.95, and 1 and 2 standard units off the
/// centre), and both tails down to probabilities of 1e-300 (the 50-digit
/// quantiles at 1e-300, 1e-100, 1e-30 and 1e-10 of each tail), each rounded
/// to a double; an x past the doubles is left out.
/// @param c The distribution.
/// @return The x, each once.
[[nodiscard]] std::vector<double> x_grid(const Case &c) {
    std::vector<double> xs;
    const auto add = [&xs](double x) { add_once(xs, x); };
    if (c.family == Family::chi2 || c.family == Family::f) {
        std::ranges::for_each(edge_xs, add);
    } else {
        // The normal's units are its sd; t's are 1.
        const double centre = c.family == Family::norm ? c.first : 0.0;
        const double unit = c.family == Family::norm ? c.second : 1.0;
        for (const double k : standard_units) {
            add(centre + k * unit);
        }
    }
    // A quantile Boost cannot give at 50 digits gives no x: the grid is the
    // rest.
    for (const double p : tail_ps) {
        for (const Kind kind : {Kind::ppf, Kind::isf}) {
            if (const std::optional<Real> x = try_reference(c, kind, p)) {
                add(static_cast<double>(*x));
            }
        }
    }
    return xs;
}

/// What a point of the grid gives.
enum class Verdict : std::uint8_t {
    measured,  ///< Its error is measured.
    reference, ///< Boost at 50 digits fails, or its answer is unreliable.
    off_grid,  ///< Not on this kind's grid (logsf or logcdf where its tail is above 1/2).
};

/// The expected double answer of a point, or why it has none.
struct Expected {
    Verdict verdict = Verdict::measured; ///< Whether it is measured.
    double value = 0;                    ///< The answer, when measured.
};

/// Return whether the double side's answer is wrong at the doubles' edges,
/// a defect, not a rounding: one of it and the reference infinite and the
/// other not, or one 0 and the other a normal double. A 0 against a
/// subnormal is the bottom of the doubles' rounding, measured in ULPs.
/// @param answer The double side's answer.
/// @param expected The reference's.
/// @return Whether it is a defect.
[[nodiscard]] bool is_defect(double answer, double expected) {
    if (std::isinf(answer) != std::isinf(expected)) {
        return true;
    }
    const auto is_normal = [](double v) {
        return std::abs(v) >= std::numeric_limits<double>::min();
    };
    return (answer == 0 && is_normal(expected)) || (expected == 0 && is_normal(answer));
}

/// Return logpdf's expected answer from the 50-digit density (expected).
/// @param density The density at 50 digits.
/// @param x Where.
/// @return The expected answer, or the verdict that skips the point.
[[nodiscard]] Expected expected_logpdf(const Real &density, double x) {
    if (density == 0) {
        if (x == 0) {
            return {.value = -std::numeric_limits<double>::infinity()};
        }
        return {.verdict = Verdict::reference};
    }
    return {.value = static_cast<double>(log(density))};
}

/// Return logsf's expected answer from the 50-digit upper tail (expected).
/// @param c The distribution.
/// @param tail The upper tail at 50 digits.
/// @return The expected answer, or the verdict that skips the point.
[[nodiscard]] Expected expected_logsf(const Case &c, const Real &tail) {
    if (tail > Real{largest_logsf_tail}) {
        return {.verdict = Verdict::off_grid};
    }
    if (c.family == Family::norm) {
        if (tail == 0) {
            return {.verdict = Verdict::reference};
        }
        return {.value = static_cast<double>(log(tail))};
    }
    const auto rounded = static_cast<double>(tail);
    return {.value = rounded == 0 ? -std::numeric_limits<double>::infinity()
                                  : static_cast<double>(log(Real{rounded}))};
}

/// Return logcdf's expected answer from the 50-digit lower tail (expected).
/// @param first Where.
/// @param tail The lower tail at 50 digits.
/// @return The expected answer, or the verdict that skips the point.
[[nodiscard]] Expected expected_logcdf(double first, const Real &tail) {
    if (tail > Real{largest_logsf_tail}) {
        return {.verdict = Verdict::off_grid};
    }
    if (tail == 0) {
        if (first <= 0) {
            return {.value = -std::numeric_limits<double>::infinity()};
        }
        return {.verdict = Verdict::reference};
    }
    return {.value = static_cast<double>(log(tail))};
}

/// Return the double the double side should answer at a point, from the
/// reference, or why the point is not measured.
///
/// - logpdf is the log of the 50-digit density, −∞ where the density is 0
///   (chi² and F at 0 with a df, or a dfn, above 2); where the density lies
///   below cpp_bin_float_50's range elsewhere (0 at 50 digits: chi² and F
///   with a df of 1e9 at 1e-300, 1 or 2), the reference is unreliable and
///   the point is skipped (Verdict::reference).
/// - logsf is measured where the upper tail is at most 1/2. Above, it is
///   the log of an sf near 1 (spec §4.2: the log of sf, never of 1 − cdf),
///   whose rounding the log turns into a relative error of up to
///   ε / |log sf| (at sf = 1 − 1e-30, log sf is −1e-30 and the double's 0):
///   ill conditioned by its definition, and sf's own reference measures the
///   tail there. For t, chi² and F it is the log of the tail rounded to a
///   double, −∞ where that is 0 (spec §4.2); the normal's is the log of the
///   50-digit tail, finite past the underflow (its series).
/// - logcdf is measured where the lower tail is at most 1/2: the log of the
///   50-digit lower tail, finite past the underflow, for all four (spec §4.2
///   as amended); −∞ at the support's edge, 0; a lower tail below
///   cpp_bin_float_50's range elsewhere is skipped (Verdict::reference).
///   Above 1/2 logcdf is log1p(−sf), its error sf's own, which sf's
///   reference measures.
/// @param c The distribution.
/// @param kind What it gives.
/// @param first x, or p for ppf and isf.
/// @return The expected answer, or the verdict that skips the point.
[[nodiscard]] Expected expected(const Case &c, Kind kind, double first) {
    const std::optional<Real> exact_answer = try_reference(c, kind, first);
    if (!exact_answer) {
        return {.verdict = Verdict::reference};
    }
    switch (kind) {
    case Kind::logpdf:
        return expected_logpdf(*exact_answer, first);
    case Kind::logcdf:
        return expected_logcdf(first, *exact_answer);
    case Kind::logsf:
        return expected_logsf(c, *exact_answer);
    case Kind::pdf:
    case Kind::cdf:
    case Kind::sf:
    case Kind::ppf:
    case Kind::isf:
        return {.value = static_cast<double>(*exact_answer)};
    }
    return {.verdict = Verdict::reference};
}
// NOLINTEND(clang-analyzer-security.ArrayBound)

/// Return whether a case has a degree of freedom of 1e9, where Boost's
/// double path loses about df × ε (the bounds' second column).
/// @param c The distribution.
/// @return Whether it does.
[[nodiscard]] bool is_large(const Case &c) {
    return c.family != Family::norm && (c.first >= large_df || c.second >= large_df);
}

/// The largest error found, and where.
struct Worst {
    std::uint64_t ulps = 0; ///< The distance in ULPs.
    std::string at;         ///< The call, its answer and the reference's.
};

/// A function's errors on the grid, and how many points each verdict took.
struct Measure {
    Worst worst;                      ///< Over the cases with every df up to 1e3.
    Worst worst_large;                ///< Over the cases with a df of 1e9.
    std::size_t points = 0;           ///< The points measured.
    std::size_t limits = 0;           ///< Refused by the double side.
    std::size_t reference = 0;        ///< Failed or unreliable at 50 digits.
    std::vector<std::string> defects; ///< The double side's wrong answers (is_defect).
};

/// Return a call as the SQL function reads it.
/// @param c The distribution.
/// @param kind What it gives.
/// @param first x, or p for ppf and isf.
/// @return "f_sf(4.2, 2, 97)", for one.
[[nodiscard]] std::string call_name(const Case &c, Kind kind, double first) {
    const bool two = c.family == Family::norm || c.family == Family::f;
    return std::format("{}_{}({}, {}{})", family_name(c.family), kind_name(kind), first, c.first,
                       two ? std::format(", {}", c.second) : std::string{});
}

/// Count a point's verdict into `m`, and return whether it is measured.
/// @param verdict The point's verdict.
/// @param m What is measured so far.
/// @return Whether the point is measured.
[[nodiscard]] bool counted(Verdict verdict, Measure &m) {
    switch (verdict) {
    case Verdict::measured:
        return true;
    case Verdict::reference:
        ++m.reference;
        return false;
    case Verdict::off_grid:
        return false;
    }
    return false;
}

/// Measure the kind of the case's family at every point of its grid into
/// `m`.
/// @param c The distribution.
/// @param kind What it gives.
/// @param xs The x of its grid.
/// @param m What is measured so far.
void measure(const Case &c, Kind kind, std::span<const double> xs, Measure &m) {
    const std::span<const double> firsts = is_inverse(kind) ? std::span<const double>(ps) : xs;
    for (const double first : firsts) {
        double answer = 0;
        try {
            answer = ours(c, kind, first);
        } catch (const sq::core::PreconditionError &) {
            ++m.limits;
            continue;
        }
        const Expected want = expected(c, kind, first);
        if (!counted(want.verdict, m)) {
            continue;
        }
        // A wrong answer at the doubles' edges has no distance in ULPs:
        // listed, and the list must be empty.
        if (is_defect(answer, want.value)) {
            m.defects.push_back(std::format("{} = {}, at 50 digits {}", call_name(c, kind, first),
                                            answer, want.value));
            continue;
        }
        ++m.points;
        const std::string call = call_name(c, kind, first);
        INFO(call << " = " << answer << ", at 50 digits " << want.value);
        REQUIRE(!std::isnan(answer));
        REQUIRE(!std::isnan(want.value));
        const std::uint64_t error = ulps(answer, want.value);
        Worst &worst = is_large(c) ? m.worst_large : m.worst;
        if (worst.at.empty() || error > worst.ulps) {
            worst = {
                .ulps = error,
                .at = std::format("{} = {:.17g}, at 50 digits {:.17g}", call, answer, want.value)};
        }
    }
}

/// The cases of a family on the grid.
/// @param family The family.
/// @return Its cases.
[[nodiscard]] std::vector<Case> cases(Family family) {
    std::vector<Case> out;
    switch (family) {
    case Family::norm:
        for (const auto &[mean, sd] : normals) {
            out.push_back({.family = family, .first = mean, .second = sd});
        }
        break;
    case Family::t:
    case Family::chi2:
        for (const double df : dfs) {
            out.push_back({.family = family, .first = df, .second = 0});
        }
        break;
    case Family::f:
        for (const double dfn : dfs) {
            for (const double dfd : dfs) {
                out.push_back({.family = family, .first = dfn, .second = dfd});
            }
        }
        break;
    }
    return out;
}

/// A function's bounds in ULPs and the skips measured on the grid.
struct Bound {
    Family family = Family::norm; ///< The distribution.
    Kind kind = Kind::pdf;        ///< What it gives.
    std::uint64_t ulps = 0;       ///< The bound with every df up to 1e3.
    std::uint64_t ulps_large = 0; ///< The bound with a df of 1e9; 0 for the normal.
    std::size_t limits = 0;       ///< The double side's known limits on the grid.
    std::size_t reference = 0;    ///< Boost's failures at 50 digits on the grid.
};

// The bounds, each with every df up to 1e3 and with a df of 1e9: 16 ULPs for
// pdf, logpdf, cdf, sf and logsf, 4 for logcdf (the amended spec's bar, §8),
// 64 for ppf and isf (the brief's), or where
// a function's measured worst on macOS, Linux or Windows is past that, the
// measured worst rounded up to the next power of two, beside it the
// measurement, its point and the reason. Each point named below, and every
// function's worst on this grid (49 points), was checked against mpmath at
// 80 digits (task 3's report of phase 3b, its fix round, holds the script):
// at each the 50-digit answer, rounded to a double, was within 8.1e-17 of
// mpmath's, so every error measured is the double path's own.
//
// With a df of 1e9, Boost's double path loses about df × ε (up to 6e-8 of
// relative error), whatever the function: chi²'s pdf at x = 1000512773.722767
// is 286673683 ULPs off (relative 4.75e-8; mpmath: the 50-digit answer right
// to 1.9e-17). These are Boost.Math's double algorithms (its incomplete gamma
// and beta for large parameters), not sqlearn's.
//
// The counts beside each bound: the points the double side refuses (known
// limits, none on this grid: Boost's lie at dfs of 1e10 and more), and
// those Boost at 50 digits fails or cannot hold (the density below
// cpp_bin_float_50's range: chi² with a df of 1e9 at 1e-300, 1 and 2, F with
// a dfn of 1e9 at 1e-300; F's ppf at p = 1e-300 with (2.5, 0.5), its isf with
// (0.5, 2.5), Boost's evaluation error at 50 digits). No point may be a
// defect (is_defect): the inverses past the doubles and t's tails past
// x = 1e150, which this test found, are sqlearn's own now (t.cpp's
// far_tail and far_inverse, f.cpp's far_inverse).
constexpr std::array bounds = {
    // z = (x − mean) / sd is rounded to a double, its error amplified by z²
    // (1372 at z = 37) through exp(−z²/2): 893 ULPs at
    // norm_pdf(−367.970962993612, 2.5, 10).
    Bound{.family = Family::norm, .kind = Kind::pdf, .ulps = 1024, .ulps_large = 0},
    Bound{.family = Family::norm, .kind = Kind::logpdf, .ulps = 16, .ulps_large = 0},
    // The same rounding through erfc: 755 ULPs at norm_cdf(−37.0470962993612,
    // 0, 1) and norm_sf(37.0470962993612, 0, 1) (Task 1 measured 47 at
    // sf(10); scipy's is 35 there).
    Bound{.family = Family::norm, .kind = Kind::cdf, .ulps = 1024, .ulps_large = 0},
    Bound{.family = Family::norm, .kind = Kind::logcdf, .ulps = 4, .ulps_large = 0},
    Bound{.family = Family::norm, .kind = Kind::sf, .ulps = 1024, .ulps_large = 0},
    Bound{.family = Family::norm, .kind = Kind::logsf, .ulps = 16, .ulps_large = 0},
    Bound{.family = Family::norm, .kind = Kind::ppf, .ulps = 64, .ulps_large = 0},
    Bound{.family = Family::norm, .kind = Kind::isf, .ulps = 64, .ulps_large = 0},
    // The tail's argument (1 + x²/df) rounded, its error amplified by the
    // tail's slope: 329 ULPs at t_pdf(−23.930617087826445, 1e3); 539 at
    // t_pdf(−37.04710902029432, 1e9).
    Bound{.family = Family::t, .kind = Kind::pdf, .ulps = 512, .ulps_large = 1024},
    Bound{.family = Family::t, .kind = Kind::logpdf, .ulps = 16, .ulps_large = 16},
    // The same through the incomplete beta: 444 ULPs at
    // t_cdf(−54.291388553051746, 1e3) and t_sf(54.291388553051746, 1e3); 346
    // at t_cdf(−37.04710902029432, 1e9).
    Bound{.family = Family::t, .kind = Kind::cdf, .ulps = 512, .ulps_large = 512},
    Bound{.family = Family::t, .kind = Kind::logcdf, .ulps = 4, .ulps_large = 4},
    Bound{.family = Family::t, .kind = Kind::sf, .ulps = 512, .ulps_large = 512},
    Bound{.family = Family::t, .kind = Kind::logsf, .ulps = 16, .ulps_large = 16},
    // Boost's double inverse of the incomplete beta stops at its tolerance in
    // the far tail: 53696 ULPs (relative 1.2e-11) at t_ppf(1e-300, 10) =
    // −2.5645257189179698e30, whose cdf is 1.00000000012e-300 (mpmath).
    Bound{.family = Family::t, .kind = Kind::ppf, .ulps = 65536, .ulps_large = 64},
    Bound{.family = Family::t, .kind = Kind::isf, .ulps = 65536, .ulps_large = 64},
    // Boost's double path for a density at a tiny x or far in the tail: 475
    // ULPs at chi2_pdf(1e-300, 2.5) (mpmath: 6.3e-14 off); with a df of 1e9,
    // 286673683 at chi2_pdf(1000512773.722767, 1e9) (df × ε, above).
    Bound{.family = Family::chi2, .kind = Kind::pdf, .ulps = 512, .ulps_large = 536870912},
    // With a df of 1e9: 3341418 ULPs at chi2_logpdf(1000512773.722767, 1e9).
    Bound{.family = Family::chi2,
          .kind = Kind::logpdf,
          .ulps = 16,
          .ulps_large = 4194304,
          .reference = 3},
    // 214 ULPs at chi2_cdf(570.4494208964034, 1e3), 156 at
    // chi2_sf(453.943082238799, 1), the incomplete gamma in its tails; with
    // a df of 1e9, 95718222 at chi2_cdf(998344117.6852958, 1e9) and 271085953
    // at chi2_sf(1000512773.722767, 1e9).
    Bound{.family = Family::chi2, .kind = Kind::cdf, .ulps = 256, .ulps_large = 134217728},
    // With a df of 1e9 logcdf below 1/2 is the tail's log in parts (chi2.cpp's
    // log_lower_tail), not the log of cdf (95718222 ULPs off there): 1499
    // ULPs at chi2_logcdf(999926441.0465885, 1e9), from the rounding of
    // Boost's lower_gamma_series over its 139876 terms (relative 1.8e-13; a
    // compensated sum leaves 3e-14, the terms' own recurrence), not the
    // prefix's. With every df up to 1e3, within 4 on this grid alone (3
    // measured, at chi2_logcdf(1.8738477677808791, 2.5)); off the grid it
    // misses 4 by up to 65 ULPs (test_chi2.cpp pins each point found, the
    // open list until Task 7). The skips: cdf at
    // 50 digits below cpp_bin_float_50's range with a df of 1e9 at 1e-300, 1
    // and 2, as logpdf's.
    Bound{.family = Family::chi2,
          .kind = Kind::logcdf,
          .ulps = 4,
          .ulps_large = 2048,
          .reference = 3},
    Bound{.family = Family::chi2, .kind = Kind::sf, .ulps = 256, .ulps_large = 536870912},
    // With a df of 1e9: 3341392 ULPs at chi2_logsf(1000512773.722767, 1e9),
    // sf's error.
    Bound{.family = Family::chi2, .kind = Kind::logsf, .ulps = 16, .ulps_large = 4194304},
    Bound{.family = Family::chi2, .kind = Kind::ppf, .ulps = 64, .ulps_large = 64},
    // With a df of 1e9: 286 ULPs at chi2_isf(1e-300, 1e9).
    Bound{.family = Family::chi2, .kind = Kind::isf, .ulps = 64, .ulps_large = 512},
    // z = ρ / (1 + ρ) and y = 1 − z are rounded to doubles, their errors
    // multiplied by the powers' exponents dfn/2 and dfd/2 (500 each) in
    // z^(dfn/2) y^(dfd/2): 1018 ULPs at f_pdf(0.07290054305068289, 1e3, 1e3);
    // with dfs of 1e9, 545841 at f_pdf(1.0023458114890615, 1e9, 1e9)
    // (mpmath: 8.1e-11 off).
    Bound{.family = Family::f, .kind = Kind::pdf, .ulps = 1024, .ulps_large = 1048576},
    // The log of the density (1.47 there): the density's own error, some 35
    // ULPs from its powers above, is an absolute error of the log, which at
    // the log's small value 0.384 is 70 of its ULPs, at
    // f_logpdf(1.1096882902429865, 1e3, 1e3); with dfs of 1e9, 15386 at
    // f_logpdf(0.9995977543965189, 1e9, 1e9).
    Bound{.family = Family::f,
          .kind = Kind::logpdf,
          .ulps = 128,
          .ulps_large = 16384,
          .reference = 6},
    // The incomplete beta's power terms, z^(dfn/2) y^(dfd/2), carry the
    // same roundings times exponents of 500: 875 ULPs at
    // f_cdf(0.000170316522963427, 1e3, 0.5) (I_z(500, 0.25)), 590 at
    // f_sf(13.717318941023068, 1e3, 1e3) (I_y(500, 500)); with a df of 1e9,
    // 7162799 at f_cdf(0.007003914636513693, 1e9, 10) and 7163344 at
    // f_sf(142.7772969685658, 10, 1e9).
    Bound{.family = Family::f, .kind = Kind::cdf, .ulps = 1024, .ulps_large = 8388608},
    // logcdf below 1/2 is the log of cdf, which carries cdf's relative error
    // as an absolute one: 15 ULPs at f_logcdf(0.9011539625970385, 1e3, 1e3)
    // = −2.996, where Boost's f_cdf is 50 ULPs off (relative 6.9e-15; mpmath,
    // the log of the exact cdf rounded 0 ULPs off); with a df of 1e9, 10445
    // at f_logcdf(0.007003914636513693, 1e9, 10) = −690.8, f_cdf 7162799 ULPs
    // off there (df × ε, above). The skips: the 50-digit cdf below
    // cpp_bin_float_50's range, as logpdf's.
    Bound{
        .family = Family::f, .kind = Kind::logcdf, .ulps = 16, .ulps_large = 16384, .reference = 6},
    Bound{.family = Family::f, .kind = Kind::sf, .ulps = 1024, .ulps_large = 8388608},
    // With a df of 1e9: 10446 ULPs at f_logsf(142.7772969685658, 10, 1e9),
    // sf's error.
    Bound{.family = Family::f, .kind = Kind::logsf, .ulps = 16, .ulps_large = 16384},
    // Boost's double cdf at the answer, whose power z^(dfn/2) it takes at
    // |dfn/2 · log z| of about 700 (y = 1 − z is 1.0 as a double there, its
    // power 1): at the 50-digit x of f_ppf(1e-300, 2.5, 1e3) Boost's f_cdf
    // is 1.24e-14 off, at f_ppf(1e-300, 2.5, 1e9)'s 3.4e-14 (mpmath; built
    // with this policy); the inverse carries that error divided by the
    // tail's slope 1.25, with its root finder's own: 134 ULPs (2.0e-14) at
    // f_ppf(1e-300, 2.5, 1e3), 123 at f_isf(1e-300, 1e3, 2.5), its mirror;
    // with a df of 1e9, 586 (8.8e-14) at f_ppf(1e-300, 2.5, 1e9), 540 at
    // f_isf(1e-300, 1e9, 2.5).
    Bound{.family = Family::f, .kind = Kind::ppf, .ulps = 256, .ulps_large = 1024, .reference = 1},
    Bound{.family = Family::f, .kind = Kind::isf, .ulps = 128, .ulps_large = 1024, .reference = 1},
};

/// Check one family's eight functions against their bounds and skips.
/// @param family The family.
void check_family(Family family) {
    // Each case with the x of its grid, made once for the eight functions.
    std::vector<std::pair<Case, std::vector<double>>> grid;
    for (const Case &c : cases(family)) {
        grid.emplace_back(c, x_grid(c));
    }
    for (const Bound &bound : bounds) {
        if (bound.family != family) {
            continue;
        }
        Measure m;
        for (const auto &[c, xs] : grid) {
            measure(c, bound.kind, xs, m);
        }
        INFO(family_name(family) << "_" << kind_name(bound.kind) << ": " << m.points
                                 << " points; worst " << m.worst.ulps << " ULPs at " << m.worst.at
                                 << "; with a df of 1e9 " << m.worst_large.ulps << " ULPs at "
                                 << m.worst_large.at << "; skipped " << m.limits
                                 << " (known limits), " << m.reference << " (Boost at 50 digits)");
        for (const std::string &defect : m.defects) {
            UNSCOPED_INFO("defect: " << defect);
        }
        CHECK(m.points > 0);
        CHECK(m.worst.ulps <= bound.ulps);
        CHECK(m.worst_large.ulps <= bound.ulps_large);
        CHECK(m.limits == bound.limits);
        CHECK(m.reference == bound.reference);
        CHECK(m.defects.empty());
    }
}

} // namespace

TEST_CASE("The normal's eight functions agree with Boost at 50 digits") {
    check_family(Family::norm);
}

TEST_CASE("t's eight functions agree with Boost at 50 digits") {
    check_family(Family::t);
}

TEST_CASE("chi²'s eight functions agree with Boost at 50 digits") {
    check_family(Family::chi2);
}

TEST_CASE("F's eight functions agree with Boost at 50 digits") {
    check_family(Family::f);
}
