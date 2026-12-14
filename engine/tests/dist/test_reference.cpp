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
/// A point is skipped, and counted, where Boost at 50 digits itself fails or
/// cannot hold the answer (its policy's handler, below; `skips` lists
/// them), or where the double side refuses it (core::PreconditionError:
/// none on this grid, so each such count is 0). A defect of the double side
/// (an infinite answer against a finite reference, or 0 against a normal
/// double) is no skip: it is a miss of defect_ulps, past any bar. logsf
/// and logcdf are not measured where their tail is above 1/2
/// (Verdict::off_grid): there the log is of a tail near 1, ill conditioned
/// by its definition, and sf's and cdf's own references measure the tail.
/// Each count is held to what was measured, so a new skip fails the test as
/// surely as a new error.
// dist/policy.hpp sets Boost's default policy, so it comes before any Boost
// header, Boost.Multiprecision's included.
#include "dist/policy.hpp" // IWYU pragma: keep

#include "core/error.hpp"
#include "dist/dist.hpp"
#include "dist_tests/support.hpp"
#include "reference_open_list.hpp"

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
using sq::dist::testing::defect_ulps;
using sq::dist::testing::is_inverse;
using sq::dist::testing::kind_name;
using sq::dist::testing::open_list;
using sq::dist::testing::open_list_cap_total;
using sq::dist::testing::open_list_caps;
using sq::dist::testing::OpenListCap;
using sq::dist::testing::OpenPoint;
using sq::dist::testing::this_place;
namespace place = sq::dist::testing::place;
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

/// The bar, in ULPs of the exact answer (in x for ppf and isf), for every
/// function and every df, the df of 1e9 included (Tomas's, spec §2).
constexpr std::uint64_t bar_ulps = 4;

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
/// @param tail The upper tail at 50 digits.
/// @return The expected answer, or the verdict that skips the point.
[[nodiscard]] Expected expected_logsf(const Real &tail) {
    if (tail > Real{largest_logsf_tail}) {
        return {.verdict = Verdict::off_grid};
    }
    if (tail == 0) {
        return {.verdict = Verdict::reference};
    }
    return {.value = static_cast<double>(log(tail))};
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
///   tail there. For all four it is the log of the 50-digit tail, finite
///   past the underflow (spec §2 and §4.2 as amended: a log tail is finite
///   wherever its true value is a finite double; F's logsf(2; 1e9, 1e9) is
///   −58891528.01, its tail e^(−5.9e7)); a tail below cpp_bin_float_50's
///   range is skipped (Verdict::reference).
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
        return expected_logsf(*exact_answer);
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

/// A point past the bar: a call, its distance from the reference, and what
/// the two answered.
struct Miss {
    std::string call;       ///< The call as the SQL function reads it.
    std::uint64_t ulps = 0; ///< The distance in ULPs; defect_ulps for a defect.
    std::string at;         ///< The call, its answer and the reference's.
};

/// A function's measure on the grid: the points, the skips and the misses.
struct Measure {
    std::size_t points = 0;    ///< The points measured.
    std::size_t limits = 0;    ///< Refused by the double side.
    std::size_t reference = 0; ///< Failed or unreliable at 50 digits.
    std::uint64_t worst = 0;   ///< The largest distance, in ULPs.
    std::vector<Miss> misses;  ///< The points past the bar, defects included.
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
        const std::string call = call_name(c, kind, first);
        // A wrong answer at the doubles' edges has no distance in ULPs: a miss
        // of defect_ulps.
        if (is_defect(answer, want.value)) {
            m.misses.push_back(
                {.call = call,
                 .ulps = defect_ulps,
                 .at = std::format("{} = {}, at 50 digits {}", call, answer, want.value)});
            continue;
        }
        ++m.points;
        INFO(call << " = " << answer << ", at 50 digits " << want.value);
        REQUIRE(!std::isnan(answer));
        REQUIRE(!std::isnan(want.value));
        const std::uint64_t error = ulps(answer, want.value);
        m.worst = std::max(m.worst, error);
        if (error > bar_ulps) {
            m.misses.push_back({.call = call,
                                .ulps = error,
                                .at = std::format("{} = {:.17g}, at 50 digits {:.17g}", call,
                                                  answer, want.value)});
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

/// The functions of a family, in the order of the list.
constexpr std::array kinds = {Kind::pdf, Kind::logpdf, Kind::cdf, Kind::logcdf,
                              Kind::sf,  Kind::logsf,  Kind::ppf, Kind::isf};

/// A function's skips measured on the grid.
struct Skips {
    Family family = Family::norm; ///< The distribution.
    Kind kind = Kind::pdf;        ///< What it gives.
    std::size_t limits = 0;       ///< The double side's known limits on the grid.
    std::size_t reference = 0;    ///< Boost's failures at 50 digits on the grid.
};

// The skips, held to what was measured, so a new skip fails the test as surely
// as a new error; a function not listed skips nothing. Limits: the points the
// double side refuses (Boost's lie at dfs of 1e10 and more, none on this
// grid). Reference: those Boost at 50 digits fails or cannot hold: the density
// below cpp_bin_float_50's range (chi² with a df of 1e9 at 1e-300, 1 and 2, F
// with a dfn of 1e9 at 1e-300), the cdf there for logcdf; F's ppf at
// p = 1e-300 with (2.5, 0.5) and its isf with (0.5, 2.5), Boost's evaluation
// error at 50 digits.
constexpr std::array skips = {
    Skips{.family = Family::chi2, .kind = Kind::logpdf, .reference = 3},
    Skips{.family = Family::chi2, .kind = Kind::logcdf, .reference = 3},
    Skips{.family = Family::f, .kind = Kind::logpdf, .reference = 6},
    Skips{.family = Family::f, .kind = Kind::logcdf, .reference = 6},
    Skips{.family = Family::f, .kind = Kind::ppf, .reference = 1},
    Skips{.family = Family::f, .kind = Kind::isf, .reference = 1},
};

/// Return the skips a function is held to.
/// @param family The family.
/// @param kind What it gives.
/// @return Its skips, 0 and 0 where it is not listed.
[[nodiscard]] Skips skips_of(Family family, Kind kind) {
    for (const Skips &s : skips) {
        if (s.family == family && s.kind == kind) {
            return s;
        }
    }
    return {.family = family, .kind = kind};
}

/// Return whether an entry of the open list holds on this place.
/// @param places The entry's places.
/// @return Whether it does.
[[nodiscard]] constexpr bool holds_here(std::uint8_t places) {
    return (places & this_place) != 0;
}

/// Check one function against the bar, the open list and its skips: a point
/// past the bar is listed, a listed point is past it still and no worse than
/// recorded, and the skips are those measured. A failure of the first kind
/// is printed as the entry to add.
/// @param family The family.
/// @param kind What it gives.
/// @param grid The family's cases with the x of their grids.
void check_function(Family family, Kind kind,
                    const std::vector<std::pair<Case, std::vector<double>>> &grid) {
    Measure m;
    for (const auto &[c, xs] : grid) {
        measure(c, kind, xs, m);
    }
    const std::string function = std::format("{}_{}", family_name(family), kind_name(kind));
    INFO(function << ": " << m.points << " points; worst " << m.worst << " ULPs; skipped "
                  << m.limits << " (known limits), " << m.reference << " (Boost at 50 digits)");
    CHECK(m.points > 0);
    const Skips want = skips_of(family, kind);
    CHECK(m.limits == want.limits);
    CHECK(m.reference == want.reference);
    const std::string prefix = function + "(";
    for (const Miss &miss : m.misses) {
        const auto listed = std::ranges::find_if(open_list, [&](const OpenPoint &e) {
            return e.call == miss.call && holds_here(e.places);
        });
        if (listed == open_list.end()) {
            FAIL_CHECK(std::format("past {} ULPs and not on the open list, add: {{\"{}\", {}, "
                                   "place::all}},   // {}",
                                   bar_ulps, miss.call, miss.ulps, miss.at));
        } else if (miss.ulps > listed->ulps) {
            FAIL_CHECK(std::format("{} measures {} ULPs, worse than the {} recorded: {}", miss.call,
                                   miss.ulps, listed->ulps, miss.at));
        }
    }
    for (const OpenPoint &entry : open_list) {
        if (!entry.call.starts_with(prefix) || !holds_here(entry.places)) {
            continue;
        }
        const bool still_past = std::ranges::any_of(
            m.misses, [&](const Miss &miss) { return miss.call == entry.call; });
        if (!still_past) {
            FAIL_CHECK(std::format("{} is within {} ULPs, or no longer measured: remove it from "
                                   "the open list",
                                   entry.call, bar_ulps));
        }
    }
}

/// Check one family's eight functions.
/// @param family The family.
void check_family(Family family) {
    // Each case with the x of its grid, made once for the eight functions.
    std::vector<std::pair<Case, std::vector<double>>> grid;
    for (const Case &c : cases(family)) {
        grid.emplace_back(c, x_grid(c));
    }
    for (const Kind kind : kinds) {
        check_function(family, kind, grid);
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

TEST_CASE("The open list is well formed, and its counts equal the caps") {
    // The caps are the list's counts, so lowering the list without lowering
    // them fails, as raising it does: each fix lowers both, and the numbers
    // only move down.
    std::map<std::string, std::size_t> counts;
    std::size_t total = 0;
    for (const OpenPoint &entry : open_list) {
        INFO(entry.call);
        CHECK(entry.ulps > bar_ulps);
        CHECK(entry.places != 0);
        const std::size_t paren = entry.call.find('(');
        REQUIRE(paren != std::string_view::npos);
        if (holds_here(entry.places)) {
            ++counts[std::string(entry.call.substr(0, paren))];
            ++total;
        }
        const auto same = std::ranges::count_if(open_list, [&](const OpenPoint &other) {
            return other.call == entry.call && (other.places & entry.places) != 0;
        });
        CHECK(same == 1);
    }
    const auto here = [](const OpenListCap &cap) {
        return this_place == place::macos    ? cap.macos
               : this_place == place::linux_ ? cap.linux_
                                             : cap.windows;
    };
    std::size_t capped = 0;
    for (const OpenListCap &cap : open_list_caps) {
        INFO(cap.function);
        const std::string function(cap.function);
        CHECK(counts[function] == here(cap));
        counts.erase(function);
        capped += here(cap);
    }
    CHECK(counts.empty());
    CHECK(total == capped);
    CHECK(open_list.size() == open_list_cap_total);
}
