/// @file
/// The linalg group's Cholesky factor: a matrix whose factor is known, the
/// reconstruction of random positive definite ones, values near a double's
/// limits, and the refusals of a matrix that is not positive definite or not
/// symmetric.
#include "core/error.hpp"
#include "linalg/cholesky.hpp"
#include "linalg/matrix.hpp"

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
#include <utility>
#include <vector>

namespace {

using sq::linalg::Square;

/// The SQL name every refusal here is made for.
constexpr std::string_view function = "sqlearn_cholesky";

/// The machine epsilon of a double.
constexpr double eps = std::numeric_limits<double>::epsilon();

/// Return one unit in the last place of `scale`.
/// @param scale A finite magnitude.
/// @return The gap from it to the next double up.
double ulp(double scale) {
    return std::nextafter(scale, std::numeric_limits<double>::infinity()) - scale;
}

/// Return whether `found` is within `ulps` units in the last place of
/// `expected`.
/// @param found The value computed.
/// @param expected The exact value, rounded.
/// @param ulps How many units it may be off.
/// @return True when |found − expected| ≤ ulps · ulp(|expected|).
bool within(double found, double expected, double ulps) {
    return std::abs(found - expected) <= ulps * ulp(std::abs(expected));
}

/// Return the largest absolute row sum of the p × p matrix `a`: ‖a‖∞.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @return The norm.
double norm_inf(const std::vector<double> &a, std::size_t p) {
    double most = 0;
    for (std::size_t i = 0; i < p; ++i) {
        double row = 0;
        for (std::size_t j = 0; j < p; ++j) {
            row += std::abs(a.at((j * p) + i));
        }
        most = std::max(most, row);
    }
    return most;
}

/// What cholesky answers or refuses.
struct Outcome {
    /// L, column-major, when it is answered.
    std::vector<double> lower;
    /// The refusal, when there is one.
    std::optional<sq::core::Error> error;
};

/// Return the Cholesky factor of `a`, or sqlearn's refusal of it: the order,
/// finiteness and symmetry checked first, as a caller checks.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @return The factor, or the error when one is thrown.
Outcome factor(const std::vector<double> &a, std::size_t p) {
    Outcome out;
    try {
        sq::linalg::require_order(p, function);
        const Square square{.values = a, .order = p};
        sq::linalg::require_finite(square, function);
        sq::linalg::require_symmetric(square, function);
        const auto size = sq::linalg::cholesky_scratch(p);
        std::vector<double> doubles(size.doubles);
        std::vector<int> ints(size.ints);
        out.lower.assign(p * p, std::numeric_limits<double>::quiet_NaN());
        sq::linalg::cholesky(square, out.lower, {.doubles = doubles, .ints = ints});
    } catch (const sq::core::PreconditionError &) {
        throw;
    } catch (const sq::core::Error &error) {
        out.error = error;
    }
    return out;
}

/// Return the Cholesky factor of `a`, which must be answered.
/// @param a The matrix, column-major, symmetric positive definite.
/// @param p Its order.
/// @return L, column-major, its upper triangle zeros.
/// @throws std::logic_error when it is refused, which fails the case.
std::vector<double> cholesky(const std::vector<double> &a, std::size_t p) {
    auto got = factor(a, p);
    if (got.error) {
        throw std::logic_error(std::string(got.error->what()) + "\nWhy: " + got.error->why());
    }
    return std::move(got.lower);
}

/// Return the refusal of `a`, which must be refused.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @return The error.
/// @throws std::logic_error when it is answered, which fails the case.
sq::core::Error refused(const std::vector<double> &a, std::size_t p) {
    if (auto got = factor(a, p); got.error) {
        return *got.error;
    }
    throw std::logic_error("the matrix was answered");
}

/// Check that `error` is sqlearn's form: what failed, naming the function,
/// then a non-empty Why: and Fix:.
/// @param error The refusal.
void check_named(const sq::core::Error &error) {
    const std::string what = error.what();
    INFO(what << "\nWhy: " << error.why() << "\nFix: " << error.fix());
    CHECK(what.starts_with(function));
    CHECK(!error.why().empty());
    CHECK(!error.fix().empty());
}

/// Return the largest |(L Lᵀ − A)(i, j)|, and check that L's upper triangle
/// is zeros.
/// @param a The matrix, column-major.
/// @param lower Its factor, column-major.
/// @param p Their order.
/// @return ‖L Lᵀ − A‖max, or infinity when L's upper triangle is not zeros.
double reconstruction(const std::vector<double> &a, const std::vector<double> &lower,
                      std::size_t p) {
    double most = 0;
    for (std::size_t j = 0; j < p; ++j) {
        for (std::size_t i = 0; i < p; ++i) {
            if (i < j && lower.at((j * p) + i) != 0) {
                return std::numeric_limits<double>::infinity();
            }
            double llt = 0;
            for (std::size_t k = 0; k <= std::min(i, j); ++k) {
                llt += lower.at((k * p) + i) * lower.at((k * p) + j);
            }
            most = std::max(most, std::abs(llt - a.at((j * p) + i)));
        }
    }
    return most;
}

/// Return a random symmetric positive definite p × p matrix, column-major:
/// BᵀB + p·I, B's entries in ±1.
/// @param p Its order.
/// @return The generator.
rc::Gen<std::vector<double>> positive_definite(std::size_t p) {
    return rc::gen::exec([p] {
        std::vector<double> b(p * p);
        for (auto &value : b) {
            // Steps of 1e-3 from −1 to 1.
            const auto steps = *rc::gen::inRange(-1'000, 1'001);
            const double step = 1e-3;
            value = steps * step;
        }
        std::vector<double> a(p * p);
        for (std::size_t j = 0; j < p; ++j) {
            for (std::size_t i = 0; i <= j; ++i) {
                double sum = i == j ? static_cast<double>(p) : 0.0;
                for (std::size_t k = 0; k < p; ++k) {
                    sum += b.at((i * p) + k) * b.at((j * p) + k);
                }
                a.at((j * p) + i) = sum;
                a.at((i * p) + j) = sum;
            }
        }
        return a;
    });
}

/// The largest order the properties try.
constexpr std::size_t most_order = 60;

} // namespace

TEST_CASE("the Cholesky factor of [[4, 2], [2, 3]] is [[2, 0], [1, √2]]", "[linalg]") {
    const auto lower = cholesky({4, 2, 2, 3}, 2);
    CHECK(within(lower.at(0), 2, 2));
    CHECK(within(lower.at(1), 1, 2));
    CHECK(lower.at(2) == 0);
    const double root_two = std::sqrt(2.0);
    CHECK(within(lower.at(3), root_two, 2));
}

TEST_CASE("random positive definite matrices factor", "[linalg]") {
    rc::prop("L Lᵀ = A", [] {
        const auto p = *rc::gen::inRange<std::size_t>(1, most_order + 1);
        const auto a = *positive_definite(p);
        const auto lower = cholesky(a, p);
        const auto bound = 64 * static_cast<double>(p) * eps * norm_inf(a, p);
        RC_ASSERT(reconstruction(a, lower, p) <= bound);
    });
}

TEST_CASE("a matrix not positive definite is refused, naming its leading minor", "[linalg]") {
    // [[1, 2], [2, 1]]: the first minor is 1, the second 1 − 4 = −3.
    const auto error = refused({1, 2, 2, 1}, 2);
    check_named(error);
    CHECK(error.why().contains("leading minor 2"));
    CHECK(error.fix().contains("ridge"));
    CHECK(error.fix().contains("sqlearn_eigh"));
}

TEST_CASE("a matrix not exactly symmetric is refused by cholesky", "[linalg]") {
    const auto error = refused({4, 2 + (2 * eps), 2, 3}, 2);
    check_named(error);
    CHECK(error.fix().contains("(a + aᵀ) / 2"));
}

TEST_CASE("values near a double's limits are answered finite or refused", "[linalg]") {
    constexpr double huge = 1e300;
    constexpr double tiny = 1e-300;
    const std::vector<std::vector<double>> matrices{
        {huge, huge, huge, 2 * huge}, // L of 1e150s
        {huge, 0, 0, huge},
        {tiny, 0, 0, tiny},
        {tiny, tiny, tiny, 2 * tiny},
        {huge, 1, 1, tiny}, // its second minor 1e300 · 1e-300 − 1 = 0
        {tiny, 1, 1, huge}, // L(2, 1) = 1e150, whose square cancels 1e300
        {std::numeric_limits<double>::max(), 0, 0, std::numeric_limits<double>::max()},
        {std::numeric_limits<double>::denorm_min(), 0, 0, 1},
    };
    for (const auto &a : matrices) {
        constexpr std::size_t p = 2;
        INFO("a = [" << a.at(0) << ", " << a.at(1) << ", " << a.at(2) << ", " << a.at(3) << "]");
        const auto got = factor(a, p);
        if (got.error) {
            check_named(*got.error);
            continue;
        }
        CHECK(std::ranges::all_of(got.lower, [](double v) { return std::isfinite(v); }));
        CHECK(reconstruction(a, got.lower, p) <= 64 * p * eps * norm_inf(a, p));
    }
}

TEST_CASE("a finite symmetric matrix whose factor overflows is refused by cholesky", "[linalg]") {
    // L(3, 1) = 1e300 / 1e-150 overflows to inf, L(3, 2) = 0 − inf · 0 is
    // NaN, and the last pivot 1 − (inf + NaN) is NaN, which OpenBLAS's own
    // dpotrf takes as positive (potf2_L.c tests ajj <= 0): refused on every
    // platform, never answered with NaN. The matrix is not positive
    // definite (its leading minor 3 is 1e-300 − 1e600), which Accelerate's
    // dpotrf finds; OpenBLAS's answer is refused by require_factor.
    constexpr double huge = 1e300;
    constexpr double tiny = 1e-300;
    const auto got = factor({tiny, 0, huge, 0, 1, 0, huge, 0, 1}, 3);
    REQUIRE(got.error);
    if (got.error) {
        check_named(*got.error);
    }
}

TEST_CASE("a factor with a NaN, an infinity or a pivot not positive is refused", "[linalg]") {
    const double nan = std::numeric_limits<double>::quiet_NaN();
    const double inf = std::numeric_limits<double>::infinity();
    constexpr double huge = 1e300;
    constexpr double root_tiny = 1e-150;
    // L of [[1e-300, 0, 1e300], [0, 1, 0], [1e300, 0, 1]] as OpenBLAS's
    // dpotrf answers it, column-major, the upper triangle as it was.
    const std::vector<std::pair<std::size_t, std::vector<double>>> factors{
        {3, {root_tiny, 0, inf, 0, 1, nan, huge, 0, nan}},
        {2, {1, 2, 0, inf}}, // the diagonal infinite
        {2, {1, nan, 0, 1}}, // below it
        {2, {1, 2, 0, 0}},   // a pivot 0
        {2, {-1, 2, 0, 1}},  // a pivot negative
    };
    for (const auto &[p, lower] : factors) {
        INFO("L(0) = " << lower.at(0) << ", order " << p);
        try {
            sq::linalg::require_factor(lower, p);
            FAIL("the factor was taken");
        } catch (const sq::core::PreconditionError &) {
            throw;
        } catch (const sq::core::Error &error) {
            check_named(error);
            CHECK(error.fix().contains("scale"));
        }
    }
}

TEST_CASE("a factor of finite entries and a positive diagonal is taken", "[linalg]") {
    // The upper triangle is not read: cholesky zeroes it after.
    constexpr double huge = 1e300;
    const std::vector<double> lower{std::numeric_limits<double>::denorm_min(), -3, 7, huge};
    CHECK_NOTHROW(sq::linalg::require_factor(lower, 2));
}
