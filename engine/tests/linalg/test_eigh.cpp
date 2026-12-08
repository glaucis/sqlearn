/// @file
/// The linalg group's eigen-decomposition: matrices whose answer is known,
/// the residual and orthogonality of random symmetric ones, the sign rule,
/// a rank-deficient Gram matrix, and the refusals of a matrix that is not
/// one eigh takes.
#include "core/error.hpp"
#include "linalg/eigh.hpp"
#include "linalg/matrix.hpp"
// Accelerate's threads, set in the test of them, macOS's alone (below).
#if defined(__APPLE__)
#include "raw/lapack.hpp"
#endif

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

/// The SQL name every refusal here is made for.
constexpr std::string_view function = "sqlearn_eigh";

/// The machine epsilon of a double.
constexpr double eps = std::numeric_limits<double>::epsilon();

/// The values and vectors of one decomposition, owned.
struct Decomposition {
    std::vector<double> values;
    std::vector<double> vectors;
};

/// Return the eigen-decomposition of the p × p matrix `a` (column-major),
/// with its scratch from eigh_scratch.
/// @param a The matrix, symmetric and finite.
/// @param p Its order.
/// @return The values, ascending, and the vectors, vector k at [k·p, k·p + p).
Decomposition decompose(const std::vector<double> &a, std::size_t p) {
    const auto size = sq::linalg::eigh_scratch(p);
    std::vector<double> doubles(size.doubles);
    std::vector<int> ints(size.ints);
    Decomposition out{.values = std::vector<double>(p), .vectors = std::vector<double>(p * p)};
    sq::linalg::eigh(Square{.values = a, .order = p}, out.values, out.vectors,
                     {.doubles = doubles, .ints = ints});
    return out;
}

/// Return the eigen-decomposition of `a` by the benchmark's `driver`
/// (SQ_LINALG_VARIANTS, the development copy alone), with its scratch.
/// @param a The matrix, symmetric and finite.
/// @param p Its order.
/// @param driver Which LAPACK driver.
/// @return The values, ascending, and the vectors, vector k at [k·p, k·p + p).
Decomposition decompose_by(const std::vector<double> &a, std::size_t p,
                           sq::linalg::EighDriver driver) {
    const auto size = sq::linalg::eigh_scratch(p, driver);
    std::vector<double> doubles(size.doubles);
    std::vector<int> ints(size.ints);
    Decomposition out{.values = std::vector<double>(p), .vectors = std::vector<double>(p * p)};
    sq::linalg::eigh(Square{.values = a, .order = p}, out.values, out.vectors,
                     {.doubles = doubles, .ints = ints}, driver);
    return out;
}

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

/// Return what eigh's refusal of `a` says, or nothing when every check
/// passes: the order, then finiteness, then symmetry, as a caller checks.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @return The error, when one is thrown.
std::optional<sq::core::Error> refusal(const std::vector<double> &a, std::size_t p) {
    try {
        sq::linalg::require_order(p, function);
        const Square square{.values = a, .order = p};
        sq::linalg::require_finite(square, function);
        sq::linalg::require_symmetric(square, function);
    } catch (const sq::core::PreconditionError &) {
        throw;
    } catch (const sq::core::Error &error) {
        return error;
    }
    return std::nullopt;
}

/// Return eigh's refusal of `a`, which must be refused.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @return The error.
/// @throws std::logic_error when every check passes, which fails the case.
sq::core::Error refused(const std::vector<double> &a, std::size_t p) {
    if (auto error = refusal(a, p)) {
        return *error;
    }
    throw std::logic_error("the matrix passed every check");
}

/// Check that `error` is sqlearn's form: what failed, naming the function,
/// then a non-empty Why: and Fix:.
/// @param error The refusal.
void check_named(const sq::core::Error &error) {
    const std::string what = error.what();
    INFO(what << "\nWhy: " << error.why() << "\nFix: " << error.fix());
    CHECK(what.starts_with(function));
    CHECK_FALSE(error.why().empty());
    CHECK_FALSE(error.fix().empty());
}

/// Return the largest |A v − λ v| over the entries of vector k: its
/// residual.
/// @param a The matrix, column-major.
/// @param p Its order.
/// @param got Its decomposition.
/// @param k Which vector.
/// @return ‖A v_k − λ_k v_k‖∞.
double residual(const std::vector<double> &a, std::size_t p, const Decomposition &got,
                std::size_t k) {
    double most = 0;
    for (std::size_t i = 0; i < p; ++i) {
        double av = 0;
        for (std::size_t j = 0; j < p; ++j) {
            av += a.at((j * p) + i) * got.vectors.at((k * p) + j);
        }
        most = std::max(most, std::abs(av - (got.values.at(k) * got.vectors.at((k * p) + i))));
    }
    return most;
}

/// Return the dot product of vectors k and l.
/// @param vectors The vectors, vector k at [k·p, k·p + p).
/// @param p Their length.
/// @param k One vector.
/// @param l The other.
/// @return v_kᵀ v_l.
double dot(const std::vector<double> &vectors, std::size_t p, std::size_t k, std::size_t l) {
    double sum = 0;
    for (std::size_t i = 0; i < p; ++i) {
        sum += vectors.at((k * p) + i) * vectors.at((l * p) + i);
    }
    return sum;
}

/// Return a random symmetric p × p matrix, column-major, entries in ±1e3.
/// @param p Its order.
/// @return The generator.
rc::Gen<std::vector<double>> symmetric(std::size_t p) {
    return rc::gen::exec([p] {
        std::vector<double> a(p * p);
        for (std::size_t j = 0; j < p; ++j) {
            for (std::size_t i = 0; i <= j; ++i) {
                // Up to a million steps of 1e-3: every entry a double, with
                // its sign, from −1e3 to 1e3.
                const auto steps = *rc::gen::inRange(-1'000'000, 1'000'001);
                const double value = steps * 1e-3;
                a.at((j * p) + i) = value;
                a.at((i * p) + j) = value;
            }
        }
        return a;
    });
}

/// The largest order the properties try.
constexpr std::size_t most_order = 60;

} // namespace

TEST_CASE("the eigen-decomposition of [[2, 1], [1, 2]]", "[linalg]") {
    const auto got = decompose({2, 1, 1, 2}, 2);
    CHECK(within(got.values.at(0), 1, 2));
    CHECK(within(got.values.at(1), 3, 2));
    // The sign rule: both entries of each vector tie in |·|, so the first
    // is positive.
    const double half = std::sqrt(0.5);
    CHECK(within(got.vectors.at(0), half, 2));
    CHECK(within(got.vectors.at(1), -half, 2));
    CHECK(within(got.vectors.at(2), half, 2));
    CHECK(within(got.vectors.at(3), half, 2));
}

TEST_CASE("a 1 × 1 matrix is its own eigenvalue, with the vector {1}", "[linalg]") {
    constexpr double value = -7.5;
    const auto got = decompose({value}, 1);
    CHECK(got.values == std::vector<double>{value});
    CHECK(got.vectors == std::vector<double>{1});
}

TEST_CASE("a diagonal matrix gives its sorted diagonal and unit vectors", "[linalg]") {
    // diag(3, −1, 2): values −1, 2, 3, the vectors e1, e2, e0.
    const auto got = decompose({3, 0, 0, 0, -1, 0, 0, 0, 2}, 3);
    CHECK(got.values == std::vector<double>{-1, 2, 3});
    CHECK(got.vectors == std::vector<double>{0, 1, 0, 0, 0, 1, 1, 0, 0});
}

TEST_CASE("a repeated eigenvalue gives orthonormal vectors", "[linalg]") {
    constexpr std::size_t p = 3;
    const auto got = decompose({1, 0, 0, 0, 1, 0, 0, 0, 1}, p);
    CHECK(got.values == std::vector<double>{1, 1, 1});
    for (std::size_t k = 0; k < p; ++k) {
        for (std::size_t l = 0; l < p; ++l) {
            CHECK(std::abs(dot(got.vectors, p, k, l) - (k == l ? 1.0 : 0.0)) <= 64 * p * eps);
        }
    }
}

TEST_CASE("random symmetric matrices decompose", "[linalg]") {
    rc::prop("A V = V Λ and Vᵀ V = I", [] {
        const auto p = *rc::gen::inRange<std::size_t>(1, most_order + 1);
        const auto a = *symmetric(p);
        const auto got = decompose(a, p);
        const double scale = norm_inf(a, p);
        const auto bound = 64 * static_cast<double>(p) * eps;
        RC_ASSERT(std::ranges::is_sorted(got.values));
        for (std::size_t k = 0; k < p; ++k) {
            RC_ASSERT(residual(a, p, got, k) <= bound * scale);
            for (std::size_t l = 0; l < p; ++l) {
                RC_ASSERT(std::abs(dot(got.vectors, p, k, l) - (k == l ? 1.0 : 0.0)) <= bound);
            }
        }
    });
}

TEST_CASE("every vector's largest entry is positive", "[linalg]") {
    rc::prop("the sign rule holds", [] {
        const auto p = *rc::gen::inRange<std::size_t>(1, most_order + 1);
        const auto a = *symmetric(p);
        const auto got = decompose(a, p);
        for (std::size_t k = 0; k < p; ++k) {
            const auto v = std::span<const double>(got.vectors).subspan(k * p, p);
            // max_element gives the first of the largest.
            const auto largest = std::ranges::max_element(
                v, [](double x, double y) { return std::abs(x) < std::abs(y); });
            RC_ASSERT(*largest > 0);
        }
    });
}

TEST_CASE("a rank-deficient Gram matrix keeps its tiny eigenvalue", "[linalg]") {
    // XᵀX of the columns (x, x, y), x and y below, is singular: its least
    // eigenvalue is 0 exactly, computed as a rounding error of either sign,
    // which eigh returns as it is, not refused nor clamped.
    const std::vector<double> x{1, 2, 3, 4, 5};
    const std::vector<double> y{2, -1, 0, 7, 3};
    const std::vector<std::vector<double>> columns{x, x, y};
    constexpr std::size_t p = 3;
    std::vector<double> a(p * p);
    for (std::size_t i = 0; i < p; ++i) {
        for (std::size_t j = 0; j < p; ++j) {
            for (std::size_t r = 0; r < x.size(); ++r) {
                a.at((j * p) + i) += columns.at(i).at(r) * columns.at(j).at(r);
            }
        }
    }
    CHECK_FALSE(refusal(a, p).has_value());
    const auto got = decompose(a, p);
    const double scale = norm_inf(a, p);
    CHECK(std::abs(got.values.at(0)) <= 64 * eps * scale);
    CHECK(got.values.at(1) > 64 * eps * scale);
}

TEST_CASE("a matrix of order 0 or past 4,096 is refused", "[linalg]") {
    check_named(refused({}, 0));
    try {
        sq::linalg::require_order(sq::linalg::max_columns + 1, function);
        FAIL("an order of 4,097 passed");
    } catch (const sq::core::PreconditionError &) {
        throw;
    } catch (const sq::core::Error &error) {
        check_named(error);
    }
    CHECK_NOTHROW(sq::linalg::require_order(sq::linalg::max_columns, function));
}

TEST_CASE("a NaN or an infinite element is refused", "[linalg]") {
    for (const double bad :
         {std::numeric_limits<double>::quiet_NaN(), std::numeric_limits<double>::infinity(),
          -std::numeric_limits<double>::infinity()}) {
        check_named(refused({1, 0, 0, bad}, 2));
    }
}

TEST_CASE("a matrix not exactly symmetric is refused, (a + aᵀ) / 2 its fix", "[linalg]") {
    // a[0, 1] = 1 and a[1, 0] = 1 + ε: one rounding apart.
    const auto error = refused({2, 1 + eps, 1, 2}, 2);
    check_named(error);
    CHECK(error.fix().contains("(a + aᵀ) / 2"));
}

TEST_CASE("a scratch below LAPACK's minimum is refused before the call", "[linalg]") {
    // The copy, p², then dsyevd's documented minimum with eigenvectors:
    // 1 + 6p + 2p² doubles and 3 + 5p integers.
    constexpr std::size_t p = 3;
    const std::vector<double> a{1, 0, 0, 0, 1, 0, 0, 0, 1};
    std::vector<double> values(p);
    std::vector<double> vectors(p * p);
    constexpr std::size_t lapack_doubles = 1 + (6 * p) + (2 * p * p);
    constexpr std::size_t lapack_ints = 3 + (5 * p);
    std::vector<double> doubles((p * p) + lapack_doubles);
    std::vector<int> ints(lapack_ints);
    const Square square{.values = a, .order = p};
    CHECK_THROWS_AS(
        sq::linalg::eigh(square, values, vectors,
                         {.doubles = std::span(doubles).first(doubles.size() - 1), .ints = ints}),
        sq::core::PreconditionError);
    CHECK_THROWS_AS(
        sq::linalg::eigh(square, values, vectors,
                         {.doubles = doubles, .ints = std::span(ints).first(ints.size() - 1)}),
        sq::core::PreconditionError);
    sq::linalg::eigh(square, values, vectors, {.doubles = doubles, .ints = ints});
    CHECK(values == std::vector<double>{1, 1, 1});
}

TEST_CASE("eigh answers values near a double's limits finite", "[linalg]") {
    constexpr double huge = 1e300;
    constexpr double tiny = 1e-300;
    constexpr double most = std::numeric_limits<double>::max();
    const std::vector<std::vector<double>> matrices{
        {huge, huge, huge, huge}, {tiny, tiny, tiny, 2 * tiny},
        {huge, 1, 1, tiny},       {std::numeric_limits<double>::denorm_min(), 0, 0, 1},
        {most, 0, 0, most},
    };
    for (const auto &a : matrices) {
        constexpr std::size_t p = 2;
        INFO("a = [" << a.at(0) << ", " << a.at(1) << ", " << a.at(2) << ", " << a.at(3) << "]");
        const auto got = decompose(a, p);
        CHECK(std::ranges::all_of(got.values, [](double v) { return std::isfinite(v); }));
        CHECK(std::ranges::all_of(got.vectors, [](double v) { return std::isfinite(v); }));
    }
}

TEST_CASE("an eigenvalue past a double's range is refused, not answered infinite", "[linalg]") {
    // [[max, max], [max, max]]: its eigenvalues are 0 and 2 · max, past a
    // double. The fuzzer found it at order 56 (engine/fuzz/corpus/linalg/
    // eigenvalue_past_a_double).
    constexpr double most = std::numeric_limits<double>::max();
    try {
        const auto got = decompose({most, most, most, most}, 2);
        FAIL("answered, values " << got.values.at(0) << " and " << got.values.at(1));
    } catch (const sq::core::PreconditionError &) {
        throw;
    } catch (const sq::core::Error &error) {
        check_named(error);
        CHECK(error.fix().contains("scale"));
    }
}

TEST_CASE("eigenvalues LAPACK leaves out of order are answered ascending, each with its vector",
          "[linalg]") {
    // The fuzzer's 6 × 6 matrix (engine/fuzz/corpus/linalg/
    // eigenvalues_out_of_order): six values from 1e-312 to 1.2e240, its upper
    // triangle filled column by column with them in turn and mirrored. On it
    // Accelerate's dsyevd returns info 0 with the values unsorted (−1.2e240,
    // 1.2e240, 2.7e224, 1.2e-229, 1.9e240, −7.4e239).
    const std::vector<double> six{0x1.b000000000000p-15,   -0x1.000e700000000p+17,
                                  0x1.55555555555a0p-2,    0x0.0003fc9999999p-1022,
                                  0x0.a9a3fd0000000p-1022, 0x1.71c71c71c0000p+797};
    constexpr std::size_t p = 6;
    std::vector<double> a(p * p);
    std::size_t next = 0;
    for (std::size_t j = 0; j < p; ++j) {
        for (std::size_t i = 0; i <= j; ++i) {
            const double value = six.at(next % six.size());
            ++next;
            a.at((j * p) + i) = value;
            a.at((i * p) + j) = value;
        }
    }
    CHECK_FALSE(refusal(a, p).has_value());
    const auto got = decompose(a, p);
    INFO("values " << got.values.at(0) << ", " << got.values.at(1) << ", " << got.values.at(2)
                   << ", " << got.values.at(3) << ", " << got.values.at(4) << ", "
                   << got.values.at(5));
    CHECK(std::ranges::is_sorted(got.values));
    // Each vector moved with its value: A v_k = λ_k v_k, and Vᵀ V = I.
    const double scale = norm_inf(a, p);
    const auto bound = 64 * static_cast<double>(p) * eps;
    for (std::size_t k = 0; k < p; ++k) {
        CHECK(residual(a, p, got, k) <= bound * scale);
        for (std::size_t l = 0; l < p; ++l) {
            CHECK(std::abs(dot(got.vectors, p, k, l) - (k == l ? 1.0 : 0.0)) <= bound);
        }
    }
}

// The benchmark's variants (SQ_LINALG_VARIANTS, the development copy, never
// the module): MRRR (dsyevr) beside dsyevd, and Accelerate's own threads for
// one large matrix, each held to dsyevd's bounds before its time can choose
// it (docs/specs/native-engine-phase-3a.md §4.2).

TEST_CASE("the MRRR driver gives [[2, 1], [1, 2]] and a 1 × 1 matrix their answers", "[linalg]") {
    const auto got = decompose_by({2, 1, 1, 2}, 2, sq::linalg::EighDriver::mrrr);
    CHECK(within(got.values.at(0), 1, 2));
    CHECK(within(got.values.at(1), 3, 2));
    const double half = std::sqrt(0.5);
    CHECK(within(got.vectors.at(0), half, 2));
    CHECK(within(got.vectors.at(1), -half, 2));
    CHECK(within(got.vectors.at(2), half, 2));
    CHECK(within(got.vectors.at(3), half, 2));
    constexpr double value = -7.5;
    const auto one = decompose_by({value}, 1, sq::linalg::EighDriver::mrrr);
    CHECK(one.values == std::vector<double>{value});
    CHECK(one.vectors == std::vector<double>{1});
}

// dsyevr's orthogonality is not held to dsyevd's bound here, because it misses
// it: RapidCheck's seed 7800733060965781254 (RC_PARAMS="seed=...") shrinks to
// a random symmetric matrix of order 35 whose vectors 12 and 13, eigenvalues
// 5.2 apart (a relative gap of 2.7e-4, no cluster), have |v₁₂ᵀ v₁₃| =
// 8.4e-13 against the bound 64 · p · ε = 5.0e-13, while dsyevd's are 1.8e-15
// apart from orthogonal on the same matrix. So dsyevr is never sqlearn's
// driver (spec §4.2: only where it passes the same bounds), and the benchmark
// does not time it where it misses (docs/benchmarks/linalg.md).
TEST_CASE("the MRRR driver's residuals, values and signs are within dsyevd's bounds", "[linalg]") {
    rc::prop("A V = V Λ, the sign rule, and dsyevd's values", [] {
        const auto p = *rc::gen::inRange<std::size_t>(1, most_order + 1);
        const auto a = *symmetric(p);
        const auto got = decompose_by(a, p, sq::linalg::EighDriver::mrrr);
        const auto reference = decompose(a, p);
        const double scale = norm_inf(a, p);
        const auto bound = 64 * static_cast<double>(p) * eps;
        RC_ASSERT(std::ranges::is_sorted(got.values));
        for (std::size_t k = 0; k < p; ++k) {
            RC_ASSERT(residual(a, p, got, k) <= bound * scale);
            RC_ASSERT(std::abs(got.values.at(k) - reference.values.at(k)) <= bound * scale);
            const auto v = std::span<const double>(got.vectors).subspan(k * p, p);
            const auto largest = std::ranges::max_element(
                v, [](double x, double y) { return std::abs(x) < std::abs(y); });
            RC_ASSERT(*largest > 0);
        }
    });
}

TEST_CASE("the MRRR driver keeps a rank-deficient Gram matrix's tiny eigenvalue", "[linalg]") {
    // XᵀX of the columns (x, x, y), singular: as dsyevd's case above.
    const std::vector<double> a{55, 55, 43, 55, 55, 43, 43, 43, 63};
    constexpr std::size_t p = 3;
    const auto got = decompose_by(a, p, sq::linalg::EighDriver::mrrr);
    const double scale = norm_inf(a, p);
    CHECK(std::abs(got.values.at(0)) <= 64 * eps * scale);
    CHECK(got.values.at(1) > 64 * eps * scale);
}

// Accelerate's alone: Linux's OpenBLAS has no threads of its own.
#if defined(__APPLE__)
TEST_CASE("Accelerate's own threads decompose one large matrix within the same bounds",
          "[linalg]") {
    // The benchmark times one large matrix with the library's threads on;
    // the answer must be within dsyevd's single-threaded bounds for its time
    // to count. Order 300, past where Accelerate splits its work.
    constexpr std::size_t p = 300;
    std::vector<double> a(p * p);
    for (std::size_t j = 0; j < p; ++j) {
        for (std::size_t i = 0; i <= j; ++i) {
            const double value = std::sin(static_cast<double>((i * 7) + (j * 13) + 1));
            a.at((j * p) + i) = value;
            a.at((i * p) + j) = value;
        }
    }
    const bool before = sq::raw::blas_threads_many();
    REQUIRE(sq::raw::set_blas_threads(true));
    const auto threaded = decompose(a, p);
    REQUIRE(sq::raw::set_blas_threads(false));
    const auto alone = decompose(a, p);
    REQUIRE(sq::raw::set_blas_threads(before));
    const double scale = norm_inf(a, p);
    const auto bound = 64 * static_cast<double>(p) * eps;
    for (std::size_t k = 0; k < p; ++k) {
        CHECK(residual(a, p, threaded, k) <= bound * scale);
        CHECK(std::abs(threaded.values.at(k) - alone.values.at(k)) <= bound * scale);
        CHECK(std::abs(dot(threaded.vectors, p, k, k) - 1.0) <= bound);
    }
}
#endif

namespace {

/// Return Q Λ Q for the Householder reflector Q = I − 2 v vᵀ / (vᵀ v) of
/// v(i) = 1 + i mod 7, column-major and mirrored from its upper triangle so it
/// is exactly symmetric: a dense matrix whose eigenvalues are `lambda`.
/// @param lambda The eigenvalues.
/// @return The matrix.
std::vector<double> reflected(const std::vector<double> &lambda) {
    // v's entries cycle through 1 to 7: no two halves alike.
    constexpr std::size_t cycle = 7;
    const auto p = lambda.size();
    std::vector<double> v(p);
    double norm = 0;
    for (std::size_t i = 0; i < p; ++i) {
        v.at(i) = 1.0 + static_cast<double>(i % cycle);
        norm += v.at(i) * v.at(i);
    }
    const auto q = [&](std::size_t i, std::size_t j) {
        return (i == j ? 1.0 : 0.0) - (2 * v.at(i) * v.at(j) / norm);
    };
    std::vector<double> a(p * p);
    for (std::size_t j = 0; j < p; ++j) {
        for (std::size_t i = 0; i <= j; ++i) {
            double sum = 0;
            for (std::size_t k = 0; k < p; ++k) {
                sum += q(i, k) * lambda.at(k) * q(k, j);
            }
            a.at((j * p) + i) = sum;
            a.at((i * p) + j) = sum;
        }
    }
    return a;
}

/// Return Wilkinson's W⁺ of order p (odd): diagonal |(p − 1) / 2 − i|, ones
/// beside it. Its largest eigenvalues come in pairs that agree to many
/// digits (about 1e-14 apart at order 21).
/// @param p Its order.
/// @return The matrix, column-major.
std::vector<double> wilkinson(std::size_t p) {
    std::vector<double> a(p * p);
    const auto half = static_cast<double>(p - 1) / 2;
    for (std::size_t i = 0; i < p; ++i) {
        a.at((i * p) + i) = std::abs(half - static_cast<double>(i));
        if (i + 1 < p) {
            a.at(((i + 1) * p) + i) = 1;
            a.at((i * p) + i + 1) = 1;
        }
    }
    return a;
}

/// Check the MRRR driver on `a` with the full bounds: every residual, every
/// entry of Vᵀ V − I, every value within the bound of dsyevd's.
/// @param a The matrix, symmetric.
/// @param p Its order.
void check_mrrr_fully(const std::vector<double> &a, std::size_t p) {
    const auto got = decompose_by(a, p, sq::linalg::EighDriver::mrrr);
    const auto reference = decompose(a, p);
    const double scale = norm_inf(a, p);
    const auto bound = 64 * static_cast<double>(p) * eps;
    CHECK(std::ranges::is_sorted(got.values));
    double worst_residual = 0;
    double worst_orthogonal = 0;
    double worst_value = 0;
    for (std::size_t k = 0; k < p; ++k) {
        worst_residual = std::max(worst_residual, residual(a, p, got, k));
        worst_value = std::max(worst_value, std::abs(got.values.at(k) - reference.values.at(k)));
        for (std::size_t l = 0; l < p; ++l) {
            worst_orthogonal = std::max(worst_orthogonal,
                                        std::abs(dot(got.vectors, p, k, l) - (k == l ? 1.0 : 0.0)));
        }
    }
    INFO("residual " << worst_residual << ", orthogonality " << worst_orthogonal << ", values "
                     << worst_value << ", bound " << bound);
    CHECK(worst_residual <= bound * scale);
    CHECK(worst_orthogonal <= bound);
    CHECK(worst_value <= bound * scale);
}

} // namespace

TEST_CASE("the MRRR driver keeps clustered and repeated eigenvalues' vectors orthonormal",
          "[linalg]") {
    // MRRR's weak point: eigenvalues close together. Order 60, a cluster of
    // 20 spaced 1e-12 apart from 1, 10 repeated exactly at 2, 30 spread
    // from 3.
    constexpr std::size_t clustered = 20;
    constexpr double gap = 1e-12;
    constexpr std::size_t repeated = 10;
    constexpr double twice = 2;
    constexpr std::size_t spread = 30;
    constexpr double from = 3;
    constexpr std::size_t p = clustered + repeated + spread;
    std::vector<double> lambda(p);
    for (std::size_t k = 0; k < p; ++k) {
        const auto at = static_cast<double>(k);
        lambda.at(k) = k < clustered ? 1.0 + (at * gap)
                       : k < clustered + repeated
                           ? twice
                           : from + at - static_cast<double>(clustered + repeated);
    }
    SECTION("clustered, repeated and spread, behind a reflector") {
        check_mrrr_fully(reflected(lambda), p);
    }
    SECTION("the identity plus 1e-10 times a matrix of ones in its corner") {
        std::vector<double> a(p * p);
        for (std::size_t i = 0; i < p; ++i) {
            a.at((i * p) + i) = 1;
        }
        constexpr std::size_t corner = 10;
        constexpr double tiny = 1e-10;
        for (std::size_t j = 0; j < corner; ++j) {
            for (std::size_t i = 0; i < corner; ++i) {
                a.at((j * p) + i) += tiny;
            }
        }
        check_mrrr_fully(a, p);
    }
    SECTION("Wilkinson's W⁺ of order 21, its pairs nearly equal") {
        constexpr std::size_t order = 21;
        check_mrrr_fully(wilkinson(order), order);
    }
}
