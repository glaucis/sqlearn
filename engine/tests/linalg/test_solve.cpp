/// @file
/// The linalg group's solve and inv: matrices whose answers are known, the
/// residuals of random well-conditioned ones, an ill-conditioned matrix
/// answered with its rcond, the equilibration's gain on columns of unlike
/// scales, values near a double's limits, and the refusals of a singular
/// matrix.
#include "core/error.hpp"
#include "linalg/matrix.hpp"
#include "linalg/solve.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>
#include <rapidcheck.h>
#include <rapidcheck/catch.h>

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace {

using sq::linalg::Square;

/// The SQL names the refusals here are made for.
constexpr std::string_view solve_name = "sqlearn_solve";
constexpr std::string_view inv_name = "sqlearn_inv";

/// The machine epsilon of a double.
constexpr double eps = std::numeric_limits<double>::epsilon();

/// Return the largest absolute row sum of the r × c matrix `a`: ‖a‖∞.
/// @param a The matrix, column-major.
/// @param r Its rows.
/// @param c Its columns.
/// @return The norm.
double norm_inf(const std::vector<double> &a, std::size_t r, std::size_t c) {
    double most = 0;
    for (std::size_t i = 0; i < r; ++i) {
        double row = 0;
        for (std::size_t j = 0; j < c; ++j) {
            row += std::abs(a.at((j * r) + i));
        }
        most = std::max(most, row);
    }
    return most;
}

/// What solve or inv answers: the values and the rcond.
struct Answer {
    std::vector<double> values;
    double rcond = 0;
};

/// Return the order, finiteness checks then what `compute` answers, or
/// sqlearn's refusal.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @param function The SQL name.
/// @param compute Computes the answer on the checked matrix.
/// @param out The answer, written when there is one.
/// @return The error, when one is thrown.
template <typename Compute>
std::optional<sq::core::Error> attempt(const std::vector<double> &a, std::size_t p,
                                       std::string_view function, Compute compute, Answer &out) {
    try {
        sq::linalg::require_order(p, function);
        const Square square{.values = a, .order = p};
        sq::linalg::require_finite(square, function);
        out = compute(square);
    } catch (const sq::core::PreconditionError &) {
        throw;
    } catch (const sq::core::Error &error) {
        return error;
    }
    return std::nullopt;
}

/// Return x with A x = b, or sqlearn's refusal.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @param b The right-hand sides, column-major p × rhs.
/// @param rhs How many.
/// @param out x and the rcond, written when it is answered.
/// @return The error, when one is thrown.
std::optional<sq::core::Error> try_solve(const std::vector<double> &a, std::size_t p,
                                         const std::vector<double> &b, std::size_t rhs,
                                         Answer &out) {
    return attempt(
        a, p, solve_name,
        [&](Square square) {
            const auto size = sq::linalg::solve_scratch(p, rhs);
            std::vector<double> doubles(size.doubles);
            std::vector<int> ints(size.ints);
            Answer answer{.values = std::vector<double>(p * rhs, std::nan("")), .rcond = 0};
            answer.rcond = sq::linalg::solve(square, b, rhs, answer.values,
                                             {.doubles = doubles, .ints = ints});
            return answer;
        },
        out);
}

/// Return x with A x = b by the benchmark's `driver` (SQ_LINALG_VARIANTS, the
/// development copy alone), or sqlearn's refusal.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @param b The right-hand sides, column-major p × rhs.
/// @param rhs How many.
/// @param driver Which LAPACK driver.
/// @param out x and the rcond, written when it is answered.
/// @return The error, when one is thrown.
std::optional<sq::core::Error> try_solve_by(const std::vector<double> &a, std::size_t p,
                                            const std::vector<double> &b, std::size_t rhs,
                                            sq::linalg::SolveDriver driver, Answer &out) {
    return attempt(
        a, p, solve_name,
        [&](Square square) {
            const auto size = sq::linalg::solve_scratch(p, rhs, driver);
            std::vector<double> doubles(size.doubles);
            std::vector<int> ints(size.ints);
            Answer answer{.values = std::vector<double>(p * rhs, std::nan("")), .rcond = 0};
            answer.rcond = sq::linalg::solve(square, b, rhs, answer.values,
                                             {.doubles = doubles, .ints = ints}, driver);
            return answer;
        },
        out);
}

/// Return A⁻¹, or sqlearn's refusal.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @param out A⁻¹ and the rcond, written when it is answered.
/// @return The error, when one is thrown.
std::optional<sq::core::Error> try_inv(const std::vector<double> &a, std::size_t p, Answer &out) {
    return attempt(
        a, p, inv_name,
        [&](Square square) {
            const auto size = sq::linalg::inv_scratch(p);
            std::vector<double> doubles(size.doubles);
            std::vector<int> ints(size.ints);
            Answer answer{.values = std::vector<double>(p * p, std::nan("")), .rcond = 0};
            answer.rcond =
                sq::linalg::inv(square, answer.values, {.doubles = doubles, .ints = ints});
            return answer;
        },
        out);
}

/// Return what is answered, which must be.
/// @param error The refusal, if any.
/// @param answer The answer.
/// @return The answer.
/// @throws std::logic_error when it was refused, which fails the case.
Answer answered(const std::optional<sq::core::Error> &error, const Answer &answer) {
    if (error) {
        throw std::logic_error(std::string(error->what()) + "\nWhy: " + error->why());
    }
    return answer;
}

/// Return the refusal, which there must be.
/// @param error The refusal, if any.
/// @return The refusal.
/// @throws std::logic_error when it was answered, which fails the case.
sq::core::Error refusal(const std::optional<sq::core::Error> &error) {
    if (error) {
        return *error;
    }
    throw std::logic_error("the matrix was answered");
}

/// Check that `error` is sqlearn's form: what failed, naming the function,
/// then a non-empty Why: and Fix:.
/// @param error The refusal.
/// @param function The SQL name it starts with.
void check_named(const sq::core::Error &error, std::string_view function) {
    const std::string what = error.what();
    INFO(what << "\nWhy: " << error.why() << "\nFix: " << error.fix());
    CHECK(what.starts_with(function));
    CHECK(!error.why().empty());
    CHECK(!error.fix().empty());
}

/// Return the product of the p × p matrix `a` and the p × c matrix `x`.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @param x The other, column-major.
/// @param c Its columns.
/// @return A X, column-major p × c.
std::vector<double> product(const std::vector<double> &a, std::size_t p,
                            const std::vector<double> &x, std::size_t c) {
    std::vector<double> out(p * c);
    for (std::size_t k = 0; k < c; ++k) {
        for (std::size_t j = 0; j < p; ++j) {
            for (std::size_t i = 0; i < p; ++i) {
                out.at((k * p) + i) += a.at((j * p) + i) * x.at((k * p) + j);
            }
        }
    }
    return out;
}

/// Return whether A x = b holds for every right-hand side within
/// 64 · p · ε · ‖A‖∞ · ‖x‖∞.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @param b The right-hand sides, column-major p × rhs.
/// @param x The answers, column-major p × rhs.
/// @param rhs How many.
/// @return True when every residual is within the bound.
bool solves(const std::vector<double> &a, std::size_t p, const std::vector<double> &b,
            const std::vector<double> &x, std::size_t rhs) {
    const auto ax = product(a, p, x, rhs);
    const double scale = norm_inf(a, p, p);
    for (std::size_t k = 0; k < rhs; ++k) {
        double residual = 0;
        double size = 0;
        for (std::size_t i = 0; i < p; ++i) {
            residual = std::max(residual, std::abs(ax.at((k * p) + i) - b.at((k * p) + i)));
            size = std::max(size, std::abs(x.at((k * p) + i)));
        }
        const double bound = 64 * static_cast<double>(p) * eps * scale * size;
        if (residual > bound) {
            return false;
        }
    }
    return true;
}

/// Return whether A A⁻¹ = I within 64 · p · ε · ‖A‖∞ · ‖A⁻¹‖∞.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @param inverse Its inverse, column-major.
/// @return True when every entry is within the bound.
bool inverts(const std::vector<double> &a, std::size_t p, const std::vector<double> &inverse) {
    const auto identity = product(a, p, inverse, p);
    const double bound =
        64 * static_cast<double>(p) * eps * norm_inf(a, p, p) * norm_inf(inverse, p, p);
    for (std::size_t j = 0; j < p; ++j) {
        for (std::size_t i = 0; i < p; ++i) {
            if (std::abs(identity.at((j * p) + i) - (i == j ? 1.0 : 0.0)) > bound) {
                return false;
            }
        }
    }
    return true;
}

/// Return whether every value is finite.
/// @param values The values.
/// @return True when none is a NaN or infinite.
bool finite(const std::vector<double> &values) {
    return std::ranges::all_of(values, [](double v) { return std::isfinite(v); });
}

/// Return a random well-conditioned p × p matrix, column-major: B + (p + 1)·I,
/// B's entries in ±1, so strictly diagonally dominant.
/// @param p Its order.
/// @return The generator.
rc::Gen<std::vector<double>> well_conditioned(std::size_t p) {
    return rc::gen::exec([p] {
        std::vector<double> a(p * p);
        for (std::size_t j = 0; j < p; ++j) {
            for (std::size_t i = 0; i < p; ++i) {
                // Steps of 1e-3 from −1 to 1.
                const double value = *rc::gen::inRange(-1'000, 1'001) * 1e-3;
                a.at((j * p) + i) = value + (i == j ? static_cast<double>(p + 1) : 0.0);
            }
        }
        return a;
    });
}

/// Return `count` random values in ±1e3, steps of 1e-3.
/// @param count How many.
/// @return The generator.
rc::Gen<std::vector<double>> values(std::size_t count) {
    return rc::gen::exec([count] {
        std::vector<double> out(count);
        for (auto &value : out) {
            const auto steps = *rc::gen::inRange(-1'000'000, 1'000'001);
            const double step = 1e-3;
            value = steps * step;
        }
        return out;
    });
}

/// Return the Hilbert matrix of order `p`, H(i, j) = 1 / (i + j + 1),
/// column-major (symmetric).
/// @param p Its order.
/// @return The matrix.
std::vector<double> hilbert(std::size_t p) {
    std::vector<double> h(p * p);
    for (std::size_t j = 0; j < p; ++j) {
        for (std::size_t i = 0; i < p; ++i) {
            h.at((j * p) + i) = 1.0 / static_cast<double>(i + j + 1);
        }
    }
    return h;
}

/// Matrices whose values sit near a double's limits, 2 × 2, column-major.
/// @return The matrices.
/// Whether `rcond` is one a reciprocal condition number can be: in
/// (0, 1], with four ε for the estimate's rounding.
/// @param rcond The rcond returned.
/// @return True when it is.
bool rcond_in_range(double rcond) {
    return rcond > 0 && rcond <= 1 + (4 * std::numeric_limits<double>::epsilon());
}

/// Whether every value is 0 or a normal double, none subnormal.
/// @param values The answer.
/// @return True when it is.
bool normal_or_zero(std::span<const double> values) {
    return std::ranges::all_of(values, [](double v) { return v == 0 || std::isnormal(v); });
}

std::vector<std::vector<double>> near_limits() {
    constexpr double huge = 1e300;
    constexpr double tiny = 1e-300;
    constexpr double most = std::numeric_limits<double>::max();
    constexpr double least = std::numeric_limits<double>::denorm_min();
    // Below the least normal double, 2.2e-308.
    constexpr double subnormal = 1e-310;
    return {
        {huge, 3 * huge, 2 * huge, huge},
        {huge, 0, 0, tiny},
        {tiny, 3 * tiny, 2 * tiny, tiny},
        {huge, tiny, tiny, huge},
        {huge, 1, 1, tiny},
        {most, most, -most, most},
        {least, 0, 0, least},
        {subnormal, 0, 0, 1},
    };
}

/// The largest order the properties try.
constexpr std::size_t most_order = 60;

/// The most right-hand sides the properties try.
constexpr std::size_t most_rhs = 5;

} // namespace

TEST_CASE("solve of diag(2, 4) x = {2, 4} is {1, 1} exactly, rcond 0.5", "[linalg]") {
    Answer out;
    const auto got = answered(try_solve({2, 0, 0, 4}, 2, {2, 4}, 1, out), out);
    CHECK(got.values == std::vector<double>{1, 1});
    // ‖A‖₁ ‖A⁻¹‖₁ = 4 · 0.5.
    constexpr double rcond = 0.5;
    CHECK(got.rcond == rcond);
}

TEST_CASE("random well-conditioned systems solve", "[linalg]") {
    rc::prop("A x = b", [] {
        const auto p = *rc::gen::inRange<std::size_t>(1, most_order + 1);
        const auto rhs = *rc::gen::inRange<std::size_t>(1, most_rhs + 1);
        const auto a = *well_conditioned(p);
        const auto b = *values(p * rhs);
        Answer out;
        const auto got = answered(try_solve(a, p, b, rhs, out), out);
        RC_ASSERT(got.rcond > 0);
        // 1 at best, give or take its rounding: 1 / (a · (1 / a)).
        RC_ASSERT(got.rcond <= 1 + (4 * eps));
        RC_ASSERT(solves(a, p, b, got.values, rhs));
    });
}

TEST_CASE("solve refuses a singular matrix, naming its column", "[linalg]") {
    Answer out;
    const auto error = refusal(try_solve({1, 2, 2, 4}, 2, {1, 1}, 1, out));
    check_named(error, solve_name);
    CHECK(error.why().contains("column 2"));
    CHECK(error.fix().contains("ridge"));
}

TEST_CASE("the Hilbert matrix of order 12 is answered with its tiny rcond", "[linalg]") {
    constexpr std::size_t p = 12;
    const auto h = hilbert(p);
    const std::vector<double> b(p, 1.0);
    Answer out;
    const auto got = answered(try_solve(h, p, b, 1, out), out);
    CHECK(got.rcond > 0);
    // Its condition number is about 1.7e16.
    constexpr double ill = 1e-15;
    CHECK(got.rcond < ill);
    CHECK(finite(got.values));
}

TEST_CASE("a matrix of unlike scales is equilibrated: its rcond is the scaled one's", "[linalg]") {
    // Each matrix is a well-conditioned one with a row or a column scaled by
    // 1e20 or 1e12. Unequilibrated, LAPACK's rcond is about 1e-20 or 4e-13,
    // the scales' and not the matrix's own; equilibrated, it is the scaled
    // matrix's, above 0.1. Partial pivoting and the refinement give x right
    // either way, so x alone cannot tell; the rcond does.
    struct Case {
        std::vector<double> a;
        std::vector<double> b;
        std::vector<double> x;
    };
    const std::vector<Case> cases{
        // [[1e-20, 1], [1, 1]] with its first row scaled by 1e20: x ≈ {1, 1}.
        {.a = {1, 1, 1e20, 1}, .b = {1e20, 2}, .x = {1, 1}},
        // [[2, 1], [1, 3]] with its second column scaled by 1e12.
        {.a = {2, 1, 1e12, 3e12}, .b = {3, 4}, .x = {1, 1e-12}},
    };
    constexpr double scaled_rcond = 0.1;
    constexpr double accuracy = 1e-10;
    for (const auto &one : cases) {
        INFO("a = [" << one.a.at(0) << ", " << one.a.at(1) << ", " << one.a.at(2) << ", "
                     << one.a.at(3) << "]");
        Answer out;
        const auto got = answered(try_solve(one.a, 2, one.b, 1, out), out);
        CHECK(got.rcond > scaled_rcond);
        for (std::size_t i = 0; i < one.x.size(); ++i) {
            INFO("x[" << i << "] = " << got.values.at(i));
            CHECK(std::abs(got.values.at(i) - one.x.at(i)) <= accuracy * std::abs(one.x.at(i)));
        }
    }
}

TEST_CASE("solve's rcond is the equilibrated matrix's, inv's is A's", "[linalg]") {
    // [[1, 1e20], [1, 1]]: well conditioned once its first row is scaled
    // down, so solve's rcond is above 0.1 and inv's about 1e-20.
    const std::vector<double> a{1, 1, 1e20, 1};
    constexpr double scaled_rcond = 0.1;
    constexpr double ill = 1e-15;
    Answer solved;
    const auto x = answered(try_solve(a, 2, {1e20, 2}, 1, solved), solved);
    Answer inverted;
    const auto inverse = answered(try_inv(a, 2, inverted), inverted);
    CHECK(x.rcond > scaled_rcond);
    CHECK(inverse.rcond < ill);
}

TEST_CASE("solve near a double's limits answers finite or refuses", "[linalg]") {
    constexpr std::size_t p = 2;
    for (const auto &a : near_limits()) {
        INFO("a = [" << a.at(0) << ", " << a.at(1) << ", " << a.at(2) << ", " << a.at(3) << "]");
        const std::vector<double> b{1, 1};
        Answer out;
        if (auto error = try_solve(a, p, b, 1, out)) {
            check_named(*error, solve_name);
            continue;
        }
        CHECK(finite(out.values));
        CHECK(rcond_in_range(out.rcond));
        CHECK(solves(a, p, b, out.values, 1));
    }
}

TEST_CASE("inv of diag(2, 4) is diag(0.5, 0.25), rcond 0.5", "[linalg]") {
    Answer out;
    const auto got = answered(try_inv({2, 0, 0, 4}, 2, out), out);
    const std::vector<double> want{0.5, 0, 0, 0.25};
    CHECK(got.values == want);
    constexpr double rcond = 0.5;
    CHECK(got.rcond == rcond);
}

TEST_CASE("random well-conditioned matrices invert", "[linalg]") {
    rc::prop("A A⁻¹ = I", [] {
        const auto p = *rc::gen::inRange<std::size_t>(1, most_order + 1);
        const auto a = *well_conditioned(p);
        Answer out;
        const auto got = answered(try_inv(a, p, out), out);
        RC_ASSERT(got.rcond > 0);
        // 1 at best, give or take its rounding: 1 / (a · (1 / a)).
        RC_ASSERT(got.rcond <= 1 + (4 * eps));
        RC_ASSERT(inverts(a, p, got.values));
    });
}

TEST_CASE("inv refuses a singular matrix, naming its column", "[linalg]") {
    Answer out;
    const auto error = refusal(try_inv({1, 2, 2, 4}, 2, out));
    check_named(error, inv_name);
    CHECK(error.why().contains("column 2"));
    CHECK(error.fix().contains("ridge"));
}

TEST_CASE("inv refuses a matrix whose rcond underflows to 0", "[linalg]") {
    // diag(1e300, 1e-300): ‖A‖₁ ‖A⁻¹‖₁ = 1e600, past a double, so rcond is 0.
    Answer out;
    const auto error = refusal(try_inv({1e300, 0, 0, 1e-300}, 2, out));
    check_named(error, inv_name);
    CHECK(std::string(error.what()).contains("cannot be estimated in doubles"));
    CHECK(error.why().contains("rcond"));
    CHECK(error.fix().contains("scale the matrix"));
}

namespace {

/// Check that `error` is inv's refusal of a matrix whose inverse or
/// condition a double cannot hold, not of a singular one.
/// @param error The refusal.
void check_out_of_range(const sq::core::Error &error) {
    check_named(error, inv_name);
    const std::string what = error.what();
    CHECK(what.contains("in doubles"));
    CHECK_FALSE(what.contains("singular"));
    CHECK(error.why().contains("2.2e-308"));
    CHECK(error.fix().contains("scale the matrix"));
}

} // namespace

TEST_CASE("inv refuses diag(max, max), whose inverse is below the normal doubles", "[linalg]") {
    // Its rcond is 1, but its inverse, diag(1 / max), is subnormal: refused
    // alike on every platform, whether the library's estimate underflows,
    // overflows or holds.
    constexpr double most = std::numeric_limits<double>::max();
    Answer out;
    check_out_of_range(refusal(try_inv({most, 0, 0, most}, 2, out)));
}

TEST_CASE("inv refuses an inverse with a subnormal entry", "[linalg]") {
    // diag(1e308, 1e308): rcond 1, the inverse 1e-308, below the least
    // normal double, where a double keeps fewer than 53 bits.
    constexpr double large = 1e308;
    Answer out;
    check_out_of_range(refusal(try_inv({large, 0, 0, large}, 2, out)));
}

TEST_CASE("inv near a double's limits answers finite or refuses", "[linalg]") {
    constexpr std::size_t p = 2;
    for (const auto &a : near_limits()) {
        INFO("a = [" << a.at(0) << ", " << a.at(1) << ", " << a.at(2) << ", " << a.at(3) << "]");
        Answer out;
        if (auto error = try_inv(a, p, out)) {
            check_named(*error, inv_name);
            continue;
        }
        CHECK(finite(out.values));
        CHECK(normal_or_zero(out.values));
        CHECK(rcond_in_range(out.rcond));
        CHECK(inverts(a, p, out.values));
    }
}

TEST_CASE("solve refuses an answer past a double's range", "[linalg]") {
    // diag(m, m), m the least subnormal: rcond 1, but x = 1 / m is past
    // a double.
    constexpr double least = std::numeric_limits<double>::denorm_min();
    Answer out;
    const auto error = refusal(try_solve({least, 0, 0, least}, 2, {1, 1}, 1, out));
    check_named(error, solve_name);
    CHECK(std::string(error.what()).contains("not finite"));
}

TEST_CASE("inv refuses a matrix whose 1-norm is past a double", "[linalg]") {
    // A column of two maxima: its absolute sum overflows, and LAPACK's
    // dgecon takes no infinite norm.
    constexpr double most = std::numeric_limits<double>::max();
    Answer out;
    const auto error = refusal(try_inv({most, most, -most, most}, 2, out));
    check_named(error, inv_name);
    CHECK(error.why().contains("column sum"));
}

// The benchmark's variant (SQ_LINALG_VARIANTS, the development copy, never
// the module): numpy's dgesv (dgetrf, dgetrs) with dgecon for the rcond,
// beside dgesvx, held to dgesvx's bounds before its time can count
// (docs/specs/native-engine-phase-3a.md §4.2).

TEST_CASE("the plain driver solves diag(2, 4) x = {2, 4} exactly, rcond 0.5", "[linalg]") {
    Answer out;
    const auto got = answered(
        try_solve_by({2, 0, 0, 4}, 2, {2, 4}, 1, sq::linalg::SolveDriver::plain, out), out);
    CHECK(got.values == std::vector<double>{1, 1});
    constexpr double rcond = 0.5;
    CHECK(got.rcond == rcond);
}

TEST_CASE("the plain driver solves random well-conditioned systems within dgesvx's bounds",
          "[linalg]") {
    rc::prop("A x = b, and the rcond in (0, 1]", [] {
        const auto p = *rc::gen::inRange<std::size_t>(1, most_order + 1);
        const auto rhs = *rc::gen::inRange<std::size_t>(1, most_rhs + 1);
        const auto a = *well_conditioned(p);
        const auto b = *values(p * rhs);
        Answer out;
        const auto got =
            answered(try_solve_by(a, p, b, rhs, sq::linalg::SolveDriver::plain, out), out);
        RC_ASSERT(got.rcond > 0);
        RC_ASSERT(got.rcond <= 1 + (4 * eps));
        RC_ASSERT(solves(a, p, b, got.values, rhs));
    });
}

TEST_CASE("the plain driver refuses a singular matrix, naming its column", "[linalg]") {
    Answer out;
    const auto error =
        refusal(try_solve_by({1, 2, 2, 4}, 2, {1, 1}, 1, sq::linalg::SolveDriver::plain, out));
    check_named(error, solve_name);
    CHECK(error.why().contains("column 2"));
    CHECK(error.fix().contains("ridge"));
}

TEST_CASE("the expert driver, named, is the one solve uses", "[linalg]") {
    // The Hilbert matrix of order 8: dgesvx's equilibration and refinement
    // give answers that differ from dgesv's in their last bits, so equal
    // bits say the named driver is dgesvx.
    constexpr std::size_t p = 8;
    const auto h = hilbert(p);
    const std::vector<double> b(p, 1.0);
    Answer by_default;
    Answer named;
    const auto got = answered(try_solve(h, p, b, 1, by_default), by_default);
    const auto expert =
        answered(try_solve_by(h, p, b, 1, sq::linalg::SolveDriver::expert, named), named);
    CHECK(got.values == expert.values);
    CHECK(got.rcond == expert.rcond);
}
