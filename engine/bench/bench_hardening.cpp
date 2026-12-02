/// @file
/// What libc++'s hardening modes cost: each operation of hardening_ops.hpp,
/// over a million elements, timed under the modes none, fast and extensive,
/// printed as one table with the two ratios to none
/// (docs/benchmarks/hardened-library.md).
#define ANKERL_NANOBENCH_IMPLEMENT
#include <nanobench.h>

#include "hardening_ops.hpp"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <format>
#include <functional>
#include <iostream>
#include <optional>
#include <random>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace {

/// The elements of each input.
constexpr std::size_t elements = 1'000'000;

/// The width of each slice of the text.
constexpr std::size_t slice_width = 16;

/// The fewest iterations nanobench times in each epoch.
constexpr std::uint64_t min_epoch_iterations = 20;

/// The seed of the positions' generator.
constexpr std::uint32_t seed = 20261202;

/// One in how many optional values is missing.
constexpr std::size_t missing_every = 4;

/// The inputs every mode reads alike.
struct Inputs {
    std::vector<double> values;               ///< The values.
    std::vector<std::uint64_t> counts;        ///< The integers 0, 1, 2, ...
    std::vector<std::size_t> positions;       ///< Positions into them, shuffled.
    std::string text;                         ///< Printable bytes.
    std::vector<std::optional<double>> holes; ///< Values, some missing.
};

/// Build the inputs. The positions are shuffled at run time, so the
/// compiler cannot prove one in range.
/// @return Inputs of `elements` each.
Inputs inputs() {
    Inputs in;
    in.values.reserve(elements);
    in.counts.reserve(elements);
    in.positions.reserve(elements);
    in.text.reserve(elements);
    in.holes.reserve(elements);
    constexpr std::size_t letters = 26;
    for (std::size_t i = 0; i < elements; ++i) {
        const double value = static_cast<double>(i) * 0.25;
        in.values.push_back(value);
        in.counts.push_back(i);
        in.positions.push_back(i);
        in.text.push_back(static_cast<char>('a' + (i % letters)));
        in.holes.push_back(i % missing_every == 0 ? std::nullopt : std::optional<double>(value));
    }
    // A fixed seed on purpose: every run, and every mode, gathers in the
    // same order.
    std::mt19937 generator(seed); // NOLINT(bugprone-random-generator-seed)
    std::ranges::shuffle(in.positions, generator);
    return in;
}

/// One operation, as each mode compiled it.
struct Operation {
    std::string_view name;                        ///< Its name in the table.
    std::array<std::function<double()>, 3> modes; ///< none, fast, extensive.
};

/// Time `run` with `bench`, nanobench's own table off.
/// @param bench The settings.
/// @param name The run's name.
/// @param run What is timed; its result is kept from the optimiser.
/// @return The median time of one element, in nanoseconds: nanobench's
/// median is of one call, `elements` elements; its batch divides only in its
/// own table, which is off.
double median_ns(ankerl::nanobench::Bench &bench, const std::string &name,
                 const std::function<double()> &run) {
    bench.run(name, [&] { ankerl::nanobench::doNotOptimizeAway(run()); });
    constexpr double ns_per_s = 1e9;
    const double per_call =
        bench.results().back().median(ankerl::nanobench::Result::Measure::elapsed);
    return per_call * ns_per_s / static_cast<double>(elements);
}

/// Run the benchmarks and print the table.
void run() {
    namespace none = sq::bench::none;
    namespace fast = sq::bench::fast;
    namespace extensive = sq::bench::extensive;

    const Inputs in = inputs();
    const std::span<const double> values(in.values);
    const std::span<const std::size_t> positions(in.positions);
    const std::span<const std::uint64_t> counts(in.counts);
    const std::span<const std::optional<double>> holes(in.holes);
    const std::string_view text(in.text);
    const auto slices = [&](auto view_slices) {
        return [&, view_slices] { return static_cast<double>(view_slices(text, slice_width)); };
    };

    const auto gathered = [&](auto gather_integers) {
        return [&, gather_integers] {
            return static_cast<double>(gather_integers(counts, positions));
        };
    };

    const std::array<Operation, 6> operations{{
        {"sum_indexed",
         {[&] { return none::sum_indexed(in.values); },
          [&] { return fast::sum_indexed(in.values); },
          [&] { return extensive::sum_indexed(in.values); }}},
        {"sum_span",
         {[&] { return none::sum_span(values); }, [&] { return fast::sum_span(values); },
          [&] { return extensive::sum_span(values); }}},
        {"at_positions",
         {[&] { return none::at_positions(values, positions); },
          [&] { return fast::at_positions(values, positions); },
          [&] { return extensive::at_positions(values, positions); }}},
        {"gather_integers",
         {gathered(none::gather_integers), gathered(fast::gather_integers),
          gathered(extensive::gather_integers)}},
        {"view_slices",
         {slices(none::view_slices), slices(fast::view_slices), slices(extensive::view_slices)}},
        {"optional_values",
         {[&] { return none::optional_values(holes); },
          [&] { return fast::optional_values(holes); },
          [&] { return extensive::optional_values(holes); }}},
    }};
    constexpr std::array<std::string_view, 3> mode_names{"none", "fast", "extensive"};

    ankerl::nanobench::Bench bench;
    bench.output(nullptr).minEpochIterations(min_epoch_iterations);

    std::cout << "libc++ hardening modes, " << elements << " elements, ns per element\n\n"
              << "| operation | none (ns/element) | fast (ns/element) | extensive (ns/element) "
                 "| fast / none | extensive / none |\n"
              << "|---|---:|---:|---:|---:|---:|\n";
    for (const auto &operation : operations) {
        std::array<double, 3> times{};
        for (std::size_t m = 0; m < mode_names.size(); ++m) {
            const std::string name =
                std::string(operation.name) + " " + std::string(mode_names.at(m));
            times.at(m) = median_ns(bench, name, operation.modes.at(m));
        }
        const auto [none_ns, fast_ns, extensive_ns] = times;
        std::cout << std::format("| {} | {:.3f} | {:.3f} | {:.3f} | {:.2f} | {:.2f} |\n",
                                 operation.name, none_ns, fast_ns, extensive_ns, fast_ns / none_ns,
                                 extensive_ns / none_ns);
    }
}

} // namespace

/// Run the benchmarks; an exception is reported, never let out of main.
/// @return 0, or 1 when a benchmark threw.
int main() {
    try {
        run();
        return 0;
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
