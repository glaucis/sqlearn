/// @file
/// The dist group's float32 kernels (dist/f32/): each of the 32 functions on
/// a float value, held within 4 float ULPs of mpmath's exact value rounded to
/// float at every float point of the gate's file (dist_tests/f32_references.hpp,
/// both tails, every kind), and within 1 float ULP of the float64 function's
/// answer rounded to float, on those points and on sweeps between them; NaN,
/// the edges and the refusals exactly the float64 function's
/// (docs/specs/native-engine-phase-3b.md §4.1).
#include "dist/dist.hpp"
#include "dist_tests/f32_references.hpp"
#include "dist_tests/support.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <format>
#include <limits>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace {

using sq::dist::Family;
using sq::dist::Kind;
using sq::dist::testing::F32Point;
using sq::dist::testing::is_inverse;
using sq::dist::testing::kind_name;
using sq::dist::testing::kinds;

/// The bar against mpmath's value, in floats.
constexpr std::uint32_t bar = 4;

/// Return how many floats lie between `a` and `b`: 0 when equal, or when
/// both are NaN; the most a uint32 holds when one alone is.
/// @param a One float.
/// @param b The other.
/// @return The distance in units in the last place.
std::uint32_t float_ulps(float a, float b) {
    if (std::isnan(a) || std::isnan(b)) {
        return std::isnan(a) && std::isnan(b) ? 0 : std::numeric_limits<std::uint32_t>::max();
    }
    const auto line = [](float v) {
        const auto bits = std::bit_cast<std::int32_t>(v);
        return bits < 0 ? std::int64_t{std::numeric_limits<std::int32_t>::min()} - bits
                        : std::int64_t{bits};
    };
    const std::int64_t d = line(a) - line(b);
    return static_cast<std::uint32_t>(d < 0 ? -d : d);
}

/// Return the family's name as its SQL functions spell it.
/// @param family The distribution.
/// @return "norm", "t", "chi2" or "f".
std::string family_name(Family family) {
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

/// Return the float32 kernel's answer.
/// @param family The distribution.
/// @param kind What it gives.
/// @param first x, or p.
/// @param parameter mean, df or dfn.
/// @param second sd or dfd; unused for t and chi².
/// @return The answer.
float kernel(Family family, Kind kind, float first, double parameter, double second) {
    switch (family) {
    case Family::norm:
        return sq::dist::norm(kind, first, parameter, second);
    case Family::t:
        return sq::dist::t(kind, first, parameter);
    case Family::chi2:
        return sq::dist::chi2(kind, first, parameter);
    case Family::f:
        return sq::dist::f(kind, first, parameter, second);
    }
    return std::numeric_limits<float>::quiet_NaN();
}

/// Return the float64 function's answer at the same value, rounded to float.
/// @param family The distribution.
/// @param kind What it gives.
/// @param first x, or p, a float.
/// @param parameter mean, df or dfn.
/// @param second sd or dfd; unused for t and chi².
/// @return The answer, rounded.
float rounded(Family family, Kind kind, float first, double parameter, double second) {
    const auto x = static_cast<double>(first);
    switch (family) {
    case Family::norm:
        return static_cast<float>(sq::dist::norm(kind, x, parameter, second));
    case Family::t:
        return static_cast<float>(sq::dist::t(kind, x, parameter));
    case Family::chi2:
        return static_cast<float>(sq::dist::chi2(kind, x, parameter));
    case Family::f:
        return static_cast<float>(sq::dist::f(kind, x, parameter, second));
    }
    return std::numeric_limits<float>::quiet_NaN();
}

/// What a sweep found: how many calls, the worst distance, and the calls
/// past the bound, named.
struct Found {
    std::size_t calls = 0;         ///< How many were measured.
    std::uint32_t worst = 0;       ///< The largest distance.
    std::vector<std::string> past; ///< The calls past the bound, the first 20.
    std::size_t past_count = 0;    ///< How many were past it.
};

/// Measure one call's distance and record it.
/// @param found What is found so far.
/// @param bound The most ULPs allowed.
/// @param distance The call's distance.
/// @param what The call, for the message.
void record(Found &found, std::uint32_t bound, std::uint32_t distance, const std::string &what) {
    ++found.calls;
    found.worst = std::max(found.worst, distance);
    if (distance > bound) {
        ++found.past_count;
        constexpr std::size_t shown = 20;
        if (found.past.size() < shown) {
            found.past.push_back(what);
        }
    }
}

/// Check that nothing was past the bound, naming the first calls that were.
/// @param found What a sweep found.
void check_found(const Found &found) {
    INFO(found.calls << " calls, worst " << found.worst << " float ULPs, " << found.past_count
                     << " past the bound");
    CHECK(found.calls > 0);
    for (const auto &line : found.past) {
        UNSCOPED_INFO(line);
    }
    CHECK(found.past_count == 0);
}

/// Name a call.
/// @param family The distribution.
/// @param kind What it gives.
/// @param first x, or p.
/// @param parameter mean, df or dfn.
/// @param second sd or dfd.
/// @param answer What the kernel answered.
/// @param expected What it was held to.
/// @return "sqlearn_t_cdf(…): … against …".
std::string named(Family family, Kind kind, float first, double parameter, double second,
                  float answer, float expected) {
    return std::format("sqlearn_{}_{}({:a}, {}, {}): {:a} against {:a}", family_name(family),
                       kind_name(kind), first, parameter, second, answer, expected);
}

/// The kinds of a forward point and of an inverse one, in the header's order.
constexpr std::array<Kind, 6> forward_kinds = {Kind::pdf,    Kind::logpdf, Kind::cdf,
                                               Kind::logcdf, Kind::sf,     Kind::logsf};
constexpr std::array<Kind, 2> inverse_kinds = {Kind::ppf, Kind::isf};

/// Measure each kernel at each point against mpmath's float, and against
/// the float64 answer rounded.
/// @tparam Count The kinds a point gives.
/// @param family The distribution.
/// @param points The points.
/// @param kinds_of The kinds, in the values' order.
/// @param against_mpmath What the mpmath measure found.
/// @param against_double What the float64 measure found.
template <std::size_t Count>
void measure(Family family, std::span<const F32Point<Count>> points,
             const std::array<Kind, Count> &kinds_of, Found &against_mpmath,
             Found &against_double) {
    for (const auto &point : points) {
        for (std::size_t i = 0; i < Count; ++i) {
            const Kind kind = kinds_of.at(i);
            const float answer = kernel(family, kind, point.first, point.parameter, point.second);
            const float exact = point.values.at(i);
            record(against_mpmath, bar, float_ulps(answer, exact),
                   named(family, kind, point.first, point.parameter, point.second, answer, exact));
            const float from_double =
                rounded(family, kind, point.first, point.parameter, point.second);
            record(against_double, 1, float_ulps(answer, from_double),
                   named(family, kind, point.first, point.parameter, point.second, answer,
                         from_double));
        }
    }
}

/// Measure every kind's kernel against the float64 answer rounded on a
/// sweep: values `firsts` (p for the inverses from `ps`) at each parameter
/// pair.
/// @param family The distribution.
/// @param firsts The forward kinds' values.
/// @param ps The inverses' probabilities.
/// @param parameters The parameter pairs (the second 0 for t and chi²).
/// @return What it found.
Found sweep(Family family, std::span<const float> firsts, std::span<const float> ps,
            std::span<const std::array<double, 2>> parameters) {
    Found found;
    for (const auto &[parameter, second] : parameters) {
        for (const Kind kind : kinds) {
            for (const float first : is_inverse(kind) ? ps : firsts) {
                const float answer = kernel(family, kind, first, parameter, second);
                const float expected = rounded(family, kind, first, parameter, second);
                record(found, 1, float_ulps(answer, expected),
                       named(family, kind, first, parameter, second, answer, expected));
            }
        }
    }
    return found;
}

/// A sweep's values: `count` floats from `low` to `high`.
struct Range {
    double low;  ///< The first.
    double high; ///< The last.
    int count;   ///< How many.
};

/// Return the range's floats, evenly spaced in their logs when both ends
/// are positive, else evenly.
/// @param range The range.
/// @return The floats.
std::vector<float> spaced(const Range &range) {
    std::vector<float> out;
    out.reserve(static_cast<std::size_t>(range.count));
    const bool logs = range.low > 0 && range.high > 0;
    for (int i = 0; i < range.count; ++i) {
        const double s = static_cast<double>(i) / (range.count - 1);
        const double v =
            logs
                ? std::exp(std::log(range.low) + (s * (std::log(range.high) - std::log(range.low))))
                : range.low + (s * (range.high - range.low));
        out.push_back(static_cast<float>(v));
    }
    return out;
}

/// The sweeps' ranges: the lower tails' p from float's smallest, the upper
/// tails' 1 − p, x from tiny to float's largest, and the bulk.
constexpr Range lower_ps = {.low = 1.4e-45, .high = 0.5, .count = 120};
constexpr Range upper_ps = {.low = 1e-7, .high = 0.5, .count = 60};
constexpr Range wide_x = {.low = 1e-30, .high = 3.4e38, .count = 160};
constexpr Range bulk_x = {.low = 0.01, .high = 40, .count = 160};
constexpr Range positive_x = {.low = 1.4e-45, .high = 3.4e38, .count = 200};
constexpr Range positive_bulk_x = {.low = 0.01, .high = 1e3, .count = 200};

/// Return the probabilities of the sweeps: both tails, to float's smallest,
/// and up to the largest float below 1.
/// @return The probabilities.
std::vector<float> sweep_ps() {
    std::vector<float> out = spaced(lower_ps);
    const auto upper = spaced(upper_ps);
    out.reserve(out.size() + upper.size() + 1);
    for (const float p : upper) {
        out.push_back(1 - p);
    }
    out.push_back(std::nextafter(1.0F, 0.0F));
    return out;
}

/// Return x on both sides of 0, from tiny to float's largest.
/// @return The values.
std::vector<float> both_sides() {
    std::vector<float> out = {0.0F};
    for (const auto &range : {wide_x, bulk_x}) {
        for (const float x : spaced(range)) {
            out.push_back(x);
            out.push_back(-x);
        }
    }
    return out;
}

/// Return x above 0, from float's smallest to its largest, dense in the bulk.
/// @return The values.
std::vector<float> above_zero() {
    std::vector<float> out = spaced(positive_x);
    const auto bulk = spaced(positive_bulk_x);
    out.insert(out.end(), bulk.begin(), bulk.end());
    return out;
}

/// Degrees of freedom across the range: 1e-3 to 1e10, whole and not.
constexpr std::array<double, 12> dfs = {1e-3, 0.03, 0.5, 1, 1.7, 2, 3, 7.5, 30, 1e3, 1e6, 1e10};

} // namespace

TEST_CASE("each float32 kernel is within 4 float ULPs of mpmath at every float point") {
    using namespace sq::dist::testing;
    const auto check_family = [](Family family, auto forward, auto inverse) {
        INFO(family_name(family));
        Found mpmath;
        Found from_double;
        measure<forward_kinds.size()>(family, forward, forward_kinds, mpmath, from_double);
        measure<inverse_kinds.size()>(family, inverse, inverse_kinds, mpmath, from_double);
        check_found(mpmath);
        check_found(from_double);
    };
    check_family(Family::norm, std::span(norm_f32_forward), std::span(norm_f32_inverse));
    check_family(Family::t, std::span(t_f32_forward), std::span(t_f32_inverse));
    check_family(Family::chi2, std::span(chi2_f32_forward), std::span(chi2_f32_inverse));
    check_family(Family::f, std::span(f_f32_forward), std::span(f_f32_inverse));
}

TEST_CASE("each float32 kernel is the float64 answer rounded, within 1 float ULP, off the grid") {
    const auto ps = sweep_ps();
    SECTION("norm") {
        const std::array<std::array<double, 2>, 6> parameters = {
            {{0, 1}, {5, 2}, {-3, 0.01}, {1e6, 1e3}, {0.5, 1e-20}, {-1e30, 1e31}}};
        check_found(sweep(Family::norm, both_sides(), ps, parameters));
    }
    SECTION("t") {
        std::vector<std::array<double, 2>> parameters;
        parameters.reserve(dfs.size());
        for (const double df : dfs) {
            parameters.push_back({df, 0});
        }
        check_found(sweep(Family::t, both_sides(), ps, parameters));
    }
    SECTION("chi2") {
        std::vector<std::array<double, 2>> parameters;
        parameters.reserve(dfs.size());
        for (const double df : dfs) {
            parameters.push_back({df, 0});
        }
        check_found(sweep(Family::chi2, above_zero(), ps, parameters));
    }
    SECTION("f") {
        std::vector<std::array<double, 2>> parameters;
        constexpr std::array<double, 7> f_dfs = {1e-3, 0.5, 1, 2, 5.5, 1e3, 1e10};
        parameters.reserve(f_dfs.size() * f_dfs.size());
        for (const double dfn : f_dfs) {
            for (const double dfd : f_dfs) {
                parameters.push_back({dfn, dfd});
            }
        }
        check_found(sweep(Family::f, above_zero(), ps, parameters));
    }
}

TEST_CASE("the float32 kernels answer NaN, the edges and the refusals as the float64 functions") {
    constexpr float nan = std::numeric_limits<float>::quiet_NaN();
    constexpr float half = 0.5F;
    constexpr float past_one = 1.5F;
    constexpr float inf = std::numeric_limits<float>::infinity();
    for (const Kind kind : kinds) {
        INFO(kind_name(kind));
        const float edge = is_inverse(kind) ? 0.0F : -inf;
        const float other = is_inverse(kind) ? 1.0F : inf;
        CHECK(std::isnan(sq::dist::norm(kind, nan, 0, 1)));
        CHECK(std::isnan(sq::dist::t(kind, half, std::nan(""))));
        CHECK(std::isnan(sq::dist::chi2(kind, nan, 3)));
        CHECK(std::isnan(sq::dist::f(kind, half, 2, std::nan(""))));
        for (const float first : {edge, other, is_inverse(kind) ? half : 0.0F}) {
            CHECK(float_ulps(sq::dist::norm(kind, first, 5, 2),
                             rounded(Family::norm, kind, first, 5, 2)) == 0);
            CHECK(float_ulps(sq::dist::t(kind, first, 3), rounded(Family::t, kind, first, 3, 0)) ==
                  0);
            CHECK(float_ulps(sq::dist::chi2(kind, first, 3),
                             rounded(Family::chi2, kind, first, 3, 0)) == 0);
            CHECK(float_ulps(sq::dist::f(kind, first, 2, 97),
                             rounded(Family::f, kind, first, 2, 97)) == 0);
        }
        sq::dist::testing::check_refused(
            "norm", kind, [&] { return sq::dist::norm(kind, half, 0, 0); }, "sd", 0);
        sq::dist::testing::check_refused(
            "norm", kind,
            [&] { return sq::dist::norm(kind, half, std::numeric_limits<double>::infinity(), 1); },
            "mean", std::numeric_limits<double>::infinity());
        sq::dist::testing::check_refused(
            "t", kind, [&] { return sq::dist::t(kind, half, -1); }, "df", -1);
        sq::dist::testing::check_refused(
            "chi2", kind, [&] { return sq::dist::chi2(kind, half, 0); }, "df", 0);
        sq::dist::testing::check_refused(
            "f", kind, [&] { return sq::dist::f(kind, half, 2, 0); }, "dfd", 0);
        if (is_inverse(kind)) {
            sq::dist::testing::check_refused(
                "chi2", kind, [&] { return sq::dist::chi2(kind, past_one, 3); }, "p",
                static_cast<double>(past_one));
        }
    }
}
