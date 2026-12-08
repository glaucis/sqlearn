/// @file
/// The linear algebra's variants, the choices spec §4.2 leaves to
/// measurement (docs/benchmarks/linalg.md): dsyevd against dsyevr, dgesvx
/// against dgesv with dgecon, and Accelerate's own threads on and off for
/// one large matrix (macOS alone: Linux's OpenBLAS has no threads of its
/// own, so there the threaded variant is skipped, and said so). The core
/// alone, without DuckDB: what differs between the variants is LAPACK's
/// work, which the SQL call around it does not change. The variants exist
/// in the groups' development copies alone
/// (SQ_LINALG_VARIANTS), never in the module users get. Their answers are
/// held to the same bounds by the linalg group's tests
/// (tests/linalg/test_eigh.cpp, test_solve.cpp), and here, before each
/// variant is timed, at the size and threading it is timed at: a wrong
/// answer stops the program before any time of it is taken. Every timing
/// but the threaded ones runs with the library on one thread, as each
/// sqlearn call does inside DuckDB.
#define ANKERL_NANOBENCH_IMPLEMENT
#include <nanobench.h>

#include "linalg/cholesky.hpp"
#include "linalg/eigh.hpp"
#include "linalg/matrix.hpp"
#include "linalg/solve.hpp"
#include "raw/blas.hpp"
#include "raw/lapack.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <format>
#include <iostream>
#include <limits>
#include <random>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {

using sq::linalg::Square;

/// The orders measured, those of the SQL benchmark (spec §4.5).
constexpr std::array<std::size_t, 6> orders{10, 50, 200, 500, 1'000, 4'096};

/// The orders Accelerate's threads are measured at: one large matrix.
constexpr std::array<std::size_t, 2> threaded_orders{1'000, 4'096};

/// From this order on, each epoch is one call, and there are `large_epochs`.
constexpr std::size_t large_from = 500;

/// The epochs at a large order: one warm-up call, then five, the median
/// kept, as the SQL benchmark does.
constexpr std::size_t large_epochs = 5;

/// The epochs below `large_from`, each at least `small_epoch_time` long.
constexpr std::size_t small_epochs = 11;

/// The least time of an epoch below `large_from`.
constexpr std::chrono::milliseconds small_epoch_time{20};

/// The seed of the matrices: the same every run.
constexpr std::uint64_t seed = 20261203;

/// The machine epsilon of a double.
constexpr double eps = std::numeric_limits<double>::epsilon();

/// Return a symmetric, strictly diagonally dominant p × p matrix (so
/// positive definite, rcond near 1): entries uniform in ±1, the diagonal
/// raised by p + 1. Column-major, exactly symmetric.
/// @param p Its order.
/// @return The matrix.
std::vector<double> matrix(std::size_t p) {
    std::mt19937_64 engine(seed + p);
    std::uniform_real_distribution<double> uniform(-1.0, 1.0);
    std::vector<double> a(p * p);
    for (std::size_t j = 0; j < p; ++j) {
        for (std::size_t i = 0; i <= j; ++i) {
            const double value = uniform(engine) + (i == j ? static_cast<double>(p + 1) : 0.0);
            a.at((j * p) + i) = value;
            a.at((i * p) + j) = value;
        }
    }
    return a;
}

/// Return a bench set for order `p`: one call an epoch from `large_from`.
/// @param title The table's title.
/// @param p The order.
/// @return The bench.
ankerl::nanobench::Bench bench_for(const std::string &title, std::size_t p) {
    ankerl::nanobench::Bench bench;
    bench.title(title).unit("call").relative(true).warmup(1);
    if (p >= large_from) {
        bench.epochs(large_epochs).epochIterations(1);
    } else {
        bench.epochs(small_epochs).minEpochTime(small_epoch_time);
    }
    return bench;
}

// The checks: each variant's answer, at the size and threading it is timed
// at, held to the linalg group's test bounds (64 · p · ε times the norms)
// before any time is taken. A failure stops the program: no time of a wrong
// answer is ever printed.

/// The bounds' factor, the linalg group's tests'.
constexpr double bound_factor = 64;

/// Return ‖a‖∞ of the r × c matrix `a`, column-major.
/// @param a The matrix.
/// @param r Its rows.
/// @param c Its columns.
/// @return Its largest absolute row sum.
double norm_inf(const std::vector<double> &a, std::size_t r, std::size_t c) {
    std::vector<double> rows(r);
    for (std::size_t j = 0; j < c; ++j) {
        for (std::size_t i = 0; i < r; ++i) {
            rows.at(i) += std::abs(a.at((j * r) + i));
        }
    }
    return r == 0 ? 0 : *std::ranges::max_element(rows);
}

/// Return the transpose of the p × p matrix `a`, column-major.
/// @param a The matrix.
/// @param p Its order.
/// @return aᵀ.
std::vector<double> transposed(const std::vector<double> &a, std::size_t p) {
    std::vector<double> out(p * p);
    for (std::size_t j = 0; j < p; ++j) {
        for (std::size_t i = 0; i < p; ++i) {
            out.at((i * p) + j) = a.at((j * p) + i);
        }
    }
    return out;
}

/// Return the largest |m − I| over the p × p matrix `m`.
/// @param m The matrix, column-major.
/// @param p Its order.
/// @return The largest entry of |m − I|.
double off_identity(const std::vector<double> &m, std::size_t p) {
    double worst = 0;
    for (std::size_t j = 0; j < p; ++j) {
        for (std::size_t i = 0; i < p; ++i) {
            worst = std::max(worst, std::abs(m.at((j * p) + i) - (i == j ? 1.0 : 0.0)));
        }
    }
    return worst;
}

/// Stop the program when `found` is past `bound`, naming what was checked.
/// @param what The variant and its order.
/// @param kind What was measured.
/// @param found The worst entry.
/// @param bound Its bound.
/// @throws std::runtime_error when found > bound or is NaN.
void require_within(const std::string &what, std::string_view kind, double found, double bound) {
    if (!(found <= bound)) {
        throw std::runtime_error(std::format("{}: its {} is {:.3g}, past its bound {:.3g}; no "
                                             "time is taken of a wrong answer",
                                             what, kind, found, bound));
    }
}

/// Check eigh's answer: A V − V Λ and every entry of Vᵀ V − I.
/// @param what The variant and its order.
/// @param a The matrix.
/// @param p Its order.
/// @param values The eigenvalues.
/// @param vectors The vectors, vector k in column k.
void check_eigh(const std::string &what, const std::vector<double> &a, std::size_t p,
                const std::vector<double> &values, const std::vector<double> &vectors) {
    const double unit = bound_factor * static_cast<double>(p) * eps;
    std::vector<double> product(p * p);
    sq::raw::multiply(a, vectors, p, product);
    double residual = 0;
    for (std::size_t k = 0; k < p; ++k) {
        for (std::size_t i = 0; i < p; ++i) {
            residual = std::max(residual, std::abs(product.at((k * p) + i) -
                                                   (values.at(k) * vectors.at((k * p) + i))));
        }
    }
    require_within(what, "residual A V − V Λ", residual, unit * norm_inf(a, p, p));
    sq::raw::multiply(transposed(vectors, p), vectors, p, product);
    require_within(what, "orthogonality Vᵀ V − I", off_identity(product, p), unit);
}

/// Check cholesky's answer: L Lᵀ − A.
/// @param what Its order and threading.
/// @param a The matrix.
/// @param p Its order.
/// @param lower L, column-major, its upper triangle zeros.
void check_cholesky(const std::string &what, const std::vector<double> &a, std::size_t p,
                    const std::vector<double> &lower) {
    std::vector<double> product(p * p);
    sq::raw::multiply(lower, transposed(lower, p), p, product);
    double worst = 0;
    for (std::size_t e = 0; e < p * p; ++e) {
        worst = std::max(worst, std::abs(product.at(e) - a.at(e)));
    }
    const double unit = bound_factor * static_cast<double>(p) * eps;
    require_within(what, "residual L Lᵀ − A", worst, unit * norm_inf(a, p, p));
}

/// Check solve's answer: A x − b.
/// @param what The variant and its order.
/// @param a The matrix.
/// @param p Its order.
/// @param b The right-hand side.
/// @param x The solution.
void check_solve(const std::string &what, const std::vector<double> &a, std::size_t p,
                 const std::vector<double> &b, const std::vector<double> &x) {
    double worst = 0;
    for (std::size_t i = 0; i < p; ++i) {
        double ax = 0;
        for (std::size_t j = 0; j < p; ++j) {
            ax += a.at((j * p) + i) * x.at(j);
        }
        worst = std::max(worst, std::abs(ax - b.at(i)));
    }
    const double unit = bound_factor * static_cast<double>(p) * eps;
    require_within(what, "residual A x − b", worst, unit * norm_inf(a, p, p) * norm_inf(x, p, 1));
}

/// Check inv's answer: A X − I.
/// @param what Its order and threading.
/// @param a The matrix.
/// @param p Its order.
/// @param inverse X, column-major.
void check_inv(const std::string &what, const std::vector<double> &a, std::size_t p,
               const std::vector<double> &inverse) {
    std::vector<double> product(p * p);
    sq::raw::multiply(a, inverse, p, product);
    const double unit = bound_factor * static_cast<double>(p) * eps;
    require_within(what, "residual A X − I", off_identity(product, p),
                   unit * norm_inf(a, p, p) * norm_inf(inverse, p, p));
}

/// Time eigh by each driver at order `p`.
/// @param p The order.
void eigh_drivers(std::size_t p) {
    using sq::linalg::EighDriver;
    const auto a = matrix(p);
    std::vector<double> values(p);
    std::vector<double> vectors(p * p);
    auto bench = bench_for(std::format("eigh, {} × {}", p, p), p);
    for (const auto &[name, driver] : {std::pair{"dsyevd", EighDriver::divide_and_conquer},
                                       std::pair{"dsyevr", EighDriver::mrrr}}) {
        const auto size = sq::linalg::eigh_scratch(p, driver);
        std::vector<double> doubles(size.doubles);
        std::vector<int> ints(size.ints);
        const auto what = std::format("eigh by {} at {} × {}", name, p, p);
        sq::linalg::eigh(Square{.values = a, .order = p}, values, vectors,
                         {.doubles = doubles, .ints = ints}, driver);
        if (driver == EighDriver::mrrr) {
            // dsyevr is known to miss the orthogonality bound on some
            // matrices (tests/linalg/test_eigh.cpp): a miss here is a
            // finding, said, and its time is not taken; dsyevd stays.
            try {
                check_eigh(what, a, p, values, vectors);
            } catch (const std::runtime_error &miss) {
                std::cout << "Not timed: " << miss.what() << ".\n";
                continue;
            }
        } else {
            check_eigh(what, a, p, values, vectors);
        }
        bench.run(name, [&] {
            sq::linalg::eigh(Square{.values = a, .order = p}, values, vectors,
                             {.doubles = doubles, .ints = ints}, driver);
            ankerl::nanobench::doNotOptimizeAway(values.data());
        });
    }
}

/// Time solve by each driver at order `p`, one right-hand side.
/// @param p The order.
void solve_drivers(std::size_t p) {
    using sq::linalg::SolveDriver;
    const auto a = matrix(p);
    const std::vector<double> b(p, 1.0);
    std::vector<double> x(p);
    auto bench = bench_for(std::format("solve, {} × {}", p, p), p);
    for (const auto &[name, driver] : {std::pair{"dgesvx", SolveDriver::expert},
                                       std::pair{"dgesv + dgecon", SolveDriver::plain}}) {
        const auto size = sq::linalg::solve_scratch(p, 1, driver);
        std::vector<double> doubles(size.doubles);
        std::vector<int> ints(size.ints);
        const auto what = std::format("solve by {} at {} × {}", name, p, p);
        static_cast<void>(sq::linalg::solve(Square{.values = a, .order = p}, b, 1, x,
                                            {.doubles = doubles, .ints = ints}, driver));
        check_solve(what, a, p, b, x);
        bench.run(name, [&] {
            const double rcond = sq::linalg::solve(Square{.values = a, .order = p}, b, 1, x,
                                                   {.doubles = doubles, .ints = ints}, driver);
            ankerl::nanobench::doNotOptimizeAway(rcond);
        });
    }
}

/// Run `call` with the library's threads set to `many`, then on one again.
/// @param many Whether Accelerate may use threads of its own.
/// @param call What to run.
template <typename Call> void with_threads(bool many, Call call) {
    if (!sq::raw::set_blas_threads(many)) {
        throw std::runtime_error("Accelerate refused the threading setting");
    }
    call();
    if (!sq::raw::set_blas_threads(false)) {
        throw std::runtime_error("Accelerate refused one thread");
    }
}

/// Time each function, its library on one thread and on its own threads,
/// on one matrix of order `p`.
/// @param p The order.
void threads(std::size_t p) {
    const auto a = matrix(p);
    const Square square{.values = a, .order = p};
    const std::vector<double> b(p, 1.0);
    std::vector<double> values(p);
    std::vector<double> out(p * p);
    std::vector<double> x(p);
    const auto eigh_size = sq::linalg::eigh_scratch(p);
    const auto solve_size = sq::linalg::solve_scratch(p, 1);
    const auto inv_size = sq::linalg::inv_scratch(p);
    const auto cholesky_size = sq::linalg::cholesky_scratch(p);
    std::vector<double> doubles(
        std::max({eigh_size.doubles, solve_size.doubles, inv_size.doubles, cholesky_size.doubles}));
    std::vector<int> ints(
        std::max({eigh_size.ints, solve_size.ints, inv_size.ints, cholesky_size.ints}));
    const sq::linalg::Scratch scratch{.doubles = doubles, .ints = ints};
    auto bench = bench_for(std::format("one {} × {} matrix, Accelerate's threads", p, p), p);
    for (const bool many : {false, true}) {
        const std::string mode = many ? "threads" : "one thread";
        with_threads(many, [&] {
            const auto what = [&](std::string_view function) {
                return std::format("{} at {} × {}, {}", function, p, p, mode);
            };
            sq::linalg::eigh(square, values, out, scratch);
            check_eigh(what("eigh"), a, p, values, out);
            bench.run("eigh, " + mode, [&] {
                sq::linalg::eigh(square, values, out, scratch);
                ankerl::nanobench::doNotOptimizeAway(values.data());
            });
            sq::linalg::cholesky(square, out, scratch);
            check_cholesky(what("cholesky"), a, p, out);
            bench.run("cholesky, " + mode, [&] {
                sq::linalg::cholesky(square, out, scratch);
                ankerl::nanobench::doNotOptimizeAway(out.data());
            });
            static_cast<void>(sq::linalg::solve(square, b, 1, x, scratch));
            check_solve(what("solve"), a, p, b, x);
            bench.run("solve, " + mode, [&] {
                ankerl::nanobench::doNotOptimizeAway(sq::linalg::solve(square, b, 1, x, scratch));
            });
            static_cast<void>(sq::linalg::inv(square, out, scratch));
            check_inv(what("inv"), a, p, out);
            bench.run("inv, " + mode, [&] {
                ankerl::nanobench::doNotOptimizeAway(sq::linalg::inv(square, out, scratch));
            });
        });
    }
}

/// Run the benchmarks and print nanobench's tables.
void run() {
    // The main thread's default is Accelerate's own threads: one, as each
    // sqlearn call runs inside DuckDB (OpenBLAS has one alone).
    if (!sq::raw::set_blas_threads(false)) {
        throw std::runtime_error("the library refused one thread");
    }
    for (const auto p : orders) {
        eigh_drivers(p);
    }
    for (const auto p : orders) {
        solve_drivers(p);
    }
    // A library without threads of its own refuses them: nothing to measure.
    if (!sq::raw::set_blas_threads(true)) {
        std::cout << "The library has no threads of its own: the threaded variant is skipped.\n";
        return;
    }
    if (!sq::raw::set_blas_threads(false)) {
        throw std::runtime_error("Accelerate refused one thread");
    }
    for (const auto p : threaded_orders) {
        threads(p);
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
