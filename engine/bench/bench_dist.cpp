/// @file
/// The float32 kernels against the float64 function rounded to float
/// (docs/benchmarks/distributions.md, spec §4.1 and §4.5 of
/// docs/specs/native-engine-phase-3b.md): for each family and each of its
/// eight kinds, the time a kernel takes over 200,000 float values against
/// the time the float64 function takes over the same values with each
/// answer rounded to float, which is what the SQL FLOAT overloads do until
/// this shows a kernel faster. A kernel that is not faster is removed after
/// the run. The dist group alone, without DuckDB, on one thread. Before any
/// time is taken, each kernel's answers are held to the float64 function's,
/// rounded, within `check_ulps` float ULPs: a wrong kernel stops the program.
/// The one argument, the values a call takes, is for a trial; the page's
/// numbers are the default's.
#include <nanobench.h>

#include "dist/dist.hpp"

#include <algorithm>
#include <array>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <format>
#include <iostream>
#include <iterator>
#include <limits>
#include <random>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace {

using sq::dist::Kind;

/// The values a call takes.
constexpr std::size_t default_values = 200'000;

/// The timed runs of each, after one warm-up; the median is kept.
constexpr std::size_t runs = 5;

/// The seed of the values: the same every run.
constexpr std::uint64_t seed = 20261213;

/// How far a kernel's answer may be from the float64 function's rounded, in
/// float ULPs: each is within 4 of the exact value, so 8 apart at most.
constexpr std::int64_t check_ulps = 8;

/// The eight kinds, scipy's names.
constexpr std::array<Kind, 8> kinds{Kind::pdf, Kind::logpdf, Kind::cdf, Kind::logcdf,
                                    Kind::sf,  Kind::logsf,  Kind::ppf, Kind::isf};

/// Return a kind's name.
/// @param kind The kind.
/// @return Its name.
std::string_view name_of(Kind kind) {
    switch (kind) {
    case Kind::pdf:
        return "pdf";
    case Kind::logpdf:
        return "logpdf";
    case Kind::cdf:
        return "cdf";
    case Kind::logcdf:
        return "logcdf";
    case Kind::sf:
        return "sf";
    case Kind::logsf:
        return "logsf";
    case Kind::ppf:
        return "ppf";
    case Kind::isf:
        return "isf";
    }
    return "?";
}

/// Whether a kind takes a probability, not a value.
/// @param kind The kind.
/// @return True for ppf and isf.
bool is_inverse(Kind kind) {
    return kind == Kind::ppf || kind == Kind::isf;
}

/// One family: its calls, both ways, and the range of its values (the
/// script's, validation/benchmarks/distributions.py).
struct Family {
    std::string_view name;
    float (*kernel)(Kind, float);
    float (*rounded)(Kind, float);
    float low;
    float high;
};

/// The parameters of each family, the script's (PARAMETERS in
/// validation/benchmarks/distributions.py): the normal's mean and standard
/// deviation, the degrees of freedom.
constexpr double norm_mean = 0.5;
constexpr double norm_sd = 2.0;
constexpr double t_df = 7.5;
constexpr double chi2_df = 4.5;
constexpr double f_dfn = 5.5;
constexpr double f_dfd = 12.0;

float norm_kernel(Kind kind, float x) {
    return sq::dist::f32::norm(kind, x, norm_mean, norm_sd);
}
float norm_rounded(Kind kind, float x) {
    return static_cast<float>(sq::dist::norm(kind, static_cast<double>(x), norm_mean, norm_sd));
}
float t_kernel(Kind kind, float x) {
    return sq::dist::f32::t(kind, x, t_df);
}
float t_rounded(Kind kind, float x) {
    return static_cast<float>(sq::dist::t(kind, static_cast<double>(x), t_df));
}
float chi2_kernel(Kind kind, float x) {
    return sq::dist::f32::chi2(kind, x, chi2_df);
}
float chi2_rounded(Kind kind, float x) {
    return static_cast<float>(sq::dist::chi2(kind, static_cast<double>(x), chi2_df));
}
float f_kernel(Kind kind, float x) {
    return sq::dist::f32::f(kind, x, f_dfn, f_dfd);
}
float f_rounded(Kind kind, float x) {
    return static_cast<float>(sq::dist::f(kind, static_cast<double>(x), f_dfn, f_dfd));
}

/// The four families, with the script's parameters and ranges.
constexpr std::array<Family, 4> families{{
    {"norm", norm_kernel, norm_rounded, -8.0F, 12.0F},
    {"t", t_kernel, t_rounded, -8.0F, 8.0F},
    {"chi2", chi2_kernel, chi2_rounded, 0.0F, 30.0F},
    {"f", f_kernel, f_rounded, 0.0F, 30.0F},
}};

/// Return `count` floats: values in the family's range, or probabilities
/// in (0, 1) for an inverse kind, from (2k + 1) / 2^24, exact in a float.
/// @param family The family.
/// @param inverse Whether to make probabilities.
/// @param count How many.
/// @return The values.
std::vector<float> make_values(const Family &family, bool inverse, std::size_t count) {
    constexpr std::uint32_t steps = 8'388'608U; // 2^23
    std::mt19937_64 engine(seed + count);
    std::uniform_int_distribution<std::uint32_t> pick(0, steps - 1);
    std::vector<float> out;
    out.reserve(count);
    for (std::size_t i = 0; i < count; ++i) {
        const float u = static_cast<float>((2 * pick(engine)) + 1) / static_cast<float>(2 * steps);
        out.push_back(inverse ? u : family.low + ((family.high - family.low) * u));
    }
    return out;
}

/// Map a float to an integer that counts the floats in order.
/// @param value The float.
/// @return Its place in the order, -0 as 0.
std::int64_t ordered(float value) {
    const auto bits = static_cast<std::int64_t>(std::bit_cast<std::int32_t>(value));
    return bits >= 0 ? bits : std::numeric_limits<std::int32_t>::min() - bits;
}

/// Hold the kernel's answers to the rounded float64 function's.
/// @param family The family.
/// @param kind The kind.
/// @param values The values.
/// @throws std::runtime_error when an answer is apart by more than `check_ulps`.
void check(const Family &family, Kind kind, const std::vector<float> &values) {
    for (const float x : values) {
        const float found = family.kernel(kind, x);
        const float expected = family.rounded(kind, x);
        if (std::isnan(found) != std::isnan(expected)) {
            throw std::runtime_error(std::format("{} {} at {}: {} against {}", family.name,
                                                 name_of(kind), x, found, expected));
        }
        if (!std::isnan(found) && std::abs(ordered(found) - ordered(expected)) > check_ulps) {
            throw std::runtime_error(std::format("{} {} at {}: {} against {}, more than {} ULPs",
                                                 family.name, name_of(kind), x, found, expected,
                                                 check_ulps));
        }
    }
}

/// Return the seconds one pass of `call` over `values` takes.
/// @param call The function.
/// @param kind The kind.
/// @param values The values.
/// @return The seconds.
double pass(float (*call)(Kind, float), Kind kind, const std::vector<float> &values) {
    const auto start = std::chrono::steady_clock::now();
    float sum = 0.0F;
    for (const float x : values) {
        sum += call(kind, x);
    }
    ankerl::nanobench::doNotOptimizeAway(sum);
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
}

/// Return the median of one warm-up pass and `runs` timed ones.
/// @param call The function.
/// @param kind The kind.
/// @param values The values.
/// @return The median seconds of a pass.
double median_pass(float (*call)(Kind, float), Kind kind, const std::vector<float> &values) {
    pass(call, kind, values);
    std::array<double, runs> seconds{};
    for (double &s : seconds) {
        s = pass(call, kind, values);
    }
    std::ranges::sort(seconds);
    return seconds.at(runs / 2);
}

/// Check, then time, every family's kinds, printing a table line each.
/// @param count The values a call takes.
void run(std::size_t count) {
    std::cout << std::format("The float32 kernels against the float64 function rounded, {} "
                             "values a call, one thread.\n\n",
                             count);
    std::cout << "| function | float64 rounded (ns/value) | kernel (ns/value) | kernel / float64 "
                 "| verdict |\n|---|---|---|---|---|\n";
    for (const Family &family : families) {
        for (const Kind kind : kinds) {
            const std::vector<float> values = make_values(family, is_inverse(kind), count);
            check(family, kind, values);
            const double rounded = median_pass(family.rounded, kind, values);
            const double kernel = median_pass(family.kernel, kind, values);
            const double per_value = 1e9 / static_cast<double>(count);
            const double ratio = kernel / rounded;
            std::cout << std::format("| sqlearn_{}_{} | {:.4g} | {:.4g} | {:.2f} | {} |\n",
                                     family.name, name_of(kind), rounded * per_value,
                                     kernel * per_value, ratio,
                                     ratio < 1.0 ? "keep" : "remove after the run");
        }
    }
}

} // namespace

/// Run the comparison; an exception is reported, never let out of main.
/// @param argc The arguments' count.
/// @param argv The arguments: optionally the values a call takes.
/// @return 0, or 1 when a kernel's answer is past its check or a call threw.
int main(int argc, char **argv) {
    try {
        std::size_t count = default_values;
        if (argc > 1) {
            const std::string text(*std::next(argv));
            std::size_t used = 0;
            count = std::stoull(text, &used);
            if (used != text.size()) {
                throw std::runtime_error("the argument must be a whole number of values");
            }
        }
        if (count == 0) {
            throw std::runtime_error("the values a call takes must be above 0");
        }
        run(count);
        return 0;
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
