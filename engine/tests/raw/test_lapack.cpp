/// @file
/// The raw layer's LAPACK calls: the decompositions of matrices whose
/// answers are exact, the info each returns for a matrix it cannot take,
/// the workspace LAPACK asks for, and that BLAS's threading is a setting of
/// the calling thread alone.
#include "core/error.hpp"
#include "raw/lapack.hpp"

#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cmath>
#include <cstddef>
#include <limits>
#include <span>
#include <string>
#include <vector>

// The per-thread test below is Accelerate's alone: its threads only there.
#if defined(__APPLE__)
#include <latch>
#include <thread>
#endif

TEST_CASE("syevd_upper gives the eigenvalues of [[2, 1], [1, 2]] exactly", "[raw]") {
    std::array<double, 4> a{2, 1, 1, 2};
    std::array<double, 2> w{};
    const auto size = sq::raw::syevd_workspace(2);
    std::vector<double> work(size.doubles);
    std::vector<int> iwork(size.ints);
    CHECK(sq::raw::syevd_upper(a, 2, w, work, iwork) == 0);
    constexpr std::array<double, 2> want{1, 3};
    CHECK(w == want);
}

TEST_CASE("syevd_workspace is what LAPACK reports", "[raw]") {
    // dsyevd's documented sizes with eigenvectors: 1 and 1 for an order of 0
    // or 1; from 2 on, at least 1 + 6n + 2n² doubles and 3 + 5n integers.
    for (const std::size_t n : {0U, 1U}) {
        const auto size = sq::raw::syevd_workspace(n);
        CHECK(size.doubles == 1);
        CHECK(size.ints == 1);
    }
    const auto size = sq::raw::syevd_workspace(2);
    CHECK(size.doubles >= 1 + (6 * 2) + (2 * 4));
    CHECK(size.ints >= 3 + (5 * 2));
}

TEST_CASE("potrf_lower gives the Cholesky factor of [[4, 2], [2, 3]]", "[raw]") {
    std::array<double, 4> a{4, 2, 2, 3};
    CHECK(sq::raw::potrf_lower(a, 2) == 0);
    // L = [[2, 0], [1, √2]] in the lower triangle; the upper is untouched.
    CHECK(a.at(0) == 2);
    CHECK(a.at(1) == 1);
    CHECK(a.at(2) == 2);
    const double root_two = std::sqrt(2.0);
    CHECK(a.at(3) == root_two);
}

TEST_CASE("potrf_lower returns the leading minor that is not positive", "[raw]") {
    std::array<double, 4> a{1, 2, 2, 1};
    CHECK(sq::raw::potrf_lower(a, 2) == 2);
}

TEST_CASE("gesvx solves diag(2, 4) x = {2, 4} with rcond 0.5", "[raw]") {
    constexpr std::size_t n = 2;
    constexpr std::size_t rhs = 1;
    std::array<double, 4> a{2, 0, 0, 4};
    std::array<double, 2> b{2, 4};
    std::array<double, 2> x{};
    const auto size = sq::raw::gesvx_workspace(n, rhs);
    std::vector<double> work(size.doubles);
    std::vector<int> iwork(size.ints);
    const auto got = sq::raw::gesvx(a, n, b, rhs, x, work, iwork);
    CHECK(got.info == 0);
    // ‖A‖₁ ‖A⁻¹‖₁ = 4 · 0.5.
    constexpr double rcond = 0.5;
    CHECK(got.rcond == rcond);
    constexpr std::array<double, 2> want{1, 1};
    CHECK(x == want);
}

TEST_CASE("gesvx returns the column of an exactly zero pivot", "[raw]") {
    constexpr std::size_t n = 2;
    constexpr std::size_t rhs = 1;
    std::array<double, 4> a{1, 2, 2, 4};
    std::array<double, 2> b{1, 1};
    std::array<double, 2> x{};
    const auto size = sq::raw::gesvx_workspace(n, rhs);
    std::vector<double> work(size.doubles);
    std::vector<int> iwork(size.ints);
    const auto got = sq::raw::gesvx(a, n, b, rhs, x, work, iwork);
    CHECK(got.info == 2);
    CHECK(got.rcond == 0);
}

TEST_CASE("getrf, gecon_one and getri invert diag(2, 4)", "[raw]") {
    constexpr std::size_t n = 2;
    std::array<double, 4> a{2, 0, 0, 4};
    const double anorm = sq::raw::lange_one(a, n);
    CHECK(anorm == 4);
    std::array<int, 2> ipiv{};
    CHECK(sq::raw::getrf(a, n, ipiv) == 0);
    const auto con = sq::raw::gecon_workspace(n);
    std::vector<double> con_work(con.doubles);
    std::vector<int> con_iwork(con.ints);
    constexpr double rcond = 0.5;
    CHECK(sq::raw::gecon_one(a, n, anorm, con_work, con_iwork) == rcond);
    std::vector<double> work(sq::raw::getri_workspace(n));
    CHECK(sq::raw::getri(a, n, ipiv, work) == 0);
    constexpr std::array<double, 4> want{0.5, 0, 0, 0.25};
    CHECK(a == want);
}

TEST_CASE("getrf returns the column of an exactly zero pivot", "[raw]") {
    std::array<double, 4> a{1, 2, 2, 4};
    std::array<int, 2> ipiv{};
    CHECK(sq::raw::getrf(a, 2, ipiv) == 2);
}

TEST_CASE("lange_one is the largest absolute column sum", "[raw]") {
    // [[1, −3], [2, 4]]: the columns sum to 3 and 7.
    constexpr std::array<double, 4> a{1, 2, -3, 4};
    CHECK(sq::raw::lange_one(a, 2) == 7);
}

TEST_CASE("the workspaces are at least LAPACK's documented minimums", "[raw]") {
    // dgetri: n doubles, at least 1; dgecon: 4n doubles and n integers.
    CHECK(sq::raw::getri_workspace(0) >= 1);
    CHECK(sq::raw::getri_workspace(5) >= 5);
    const auto con = sq::raw::gecon_workspace(5);
    CHECK(con.doubles >= 4 * 5);
    CHECK(con.ints >= 5);
}

namespace {

/// The order the short-workspace cases use: past 1, where each routine's
/// documented minimum grows with it.
constexpr std::size_t order = 3;

/// Return the identity of `order`, column-major: a matrix every routine
/// takes.
/// @return The matrix.
std::vector<double> identity() {
    std::vector<double> a(order * order);
    for (std::size_t i = 0; i < order; ++i) {
        a.at((i * order) + i) = 1;
    }
    return a;
}

} // namespace

TEST_CASE("syevd_upper refuses a workspace below dsyevd's minimum", "[raw]") {
    // dsyevd with eigenvectors: 1 + 6n + 2n² doubles and 3 + 5n integers.
    constexpr std::size_t doubles = 1 + (6 * order) + (2 * order * order);
    constexpr std::size_t ints = 3 + (5 * order);
    auto a = identity();
    std::vector<double> w(order);
    std::vector<double> work(doubles);
    std::vector<int> iwork(ints);
    std::vector<double> short_work(doubles - 1);
    std::vector<int> short_iwork(ints - 1);
    CHECK_THROWS_AS(sq::raw::syevd_upper(a, order, w, short_work, iwork),
                    sq::core::PreconditionError);
    CHECK_THROWS_AS(sq::raw::syevd_upper(a, order, w, work, short_iwork),
                    sq::core::PreconditionError);
    CHECK(sq::raw::syevd_upper(a, order, w, work, iwork) == 0);
}

TEST_CASE("gesvx refuses a workspace below its layout's", "[raw]") {
    constexpr std::size_t rhs = 2;
    const auto size = sq::raw::gesvx_workspace(order, rhs);
    auto a = identity();
    std::vector<double> b(order * rhs, 1);
    std::vector<double> x(order * rhs);
    std::vector<double> work(size.doubles);
    std::vector<int> iwork(size.ints);
    std::vector<double> short_work(size.doubles - 1);
    std::vector<int> short_iwork(size.ints - 1);
    CHECK_THROWS_AS(sq::raw::gesvx(a, order, b, rhs, x, short_work, iwork),
                    sq::core::PreconditionError);
    CHECK_THROWS_AS(sq::raw::gesvx(a, order, b, rhs, x, work, short_iwork),
                    sq::core::PreconditionError);
    CHECK(sq::raw::gesvx(a, order, b, rhs, x, work, iwork).info == 0);
}

TEST_CASE("getri refuses a workspace below dgetri's minimum", "[raw]") {
    // dgetri: n doubles.
    auto a = identity();
    std::vector<int> ipiv(order);
    REQUIRE(sq::raw::getrf(a, order, ipiv) == 0);
    std::vector<double> short_work(order - 1);
    CHECK_THROWS_AS(sq::raw::getri(a, order, ipiv, short_work), sq::core::PreconditionError);
    std::vector<double> work(order);
    CHECK(sq::raw::getri(a, order, ipiv, work) == 0);
}

TEST_CASE("gecon_one refuses a workspace below dgecon's minimum", "[raw]") {
    // dgecon: 4n doubles and n integers.
    auto a = identity();
    std::vector<int> ipiv(order);
    REQUIRE(sq::raw::getrf(a, order, ipiv) == 0);
    std::vector<double> work(4 * order);
    std::vector<int> iwork(order);
    std::vector<double> short_work((4 * order) - 1);
    std::vector<int> short_iwork(order - 1);
    CHECK_THROWS_AS(sq::raw::gecon_one(a, order, 1, short_work, iwork),
                    sq::core::PreconditionError);
    CHECK_THROWS_AS(sq::raw::gecon_one(a, order, 1, work, short_iwork),
                    sq::core::PreconditionError);
    CHECK(sq::raw::gecon_one(a, order, 1, work, iwork) == 1);
}

namespace {

/// The library's largest count, 2^31 − 1: an order LAPACK takes.
constexpr auto most = static_cast<std::size_t>(std::numeric_limits<int>::max());

/// Return the condition of the precondition `call` breaks, so a case can
/// tell which check refused it.
/// @param call The call, refused.
/// @return The condition's source text, or "" when the call is not refused.
template <typename Call> std::string refusal(Call call) {
    try {
        call();
    } catch (const sq::core::PreconditionError &error) {
        return error.condition();
    }
    return "";
}

/// What lapack_int checks: a count within the library's 32 bits.
constexpr auto limit_check = "n <= most";

/// The check by division that n · n is the matrix's size at most.
constexpr auto division_check = "n == 0 || n <= a.size() / n";

/// The check that the matrix holds exactly n · n values.
constexpr auto square_check = "a.size() == n * n";

/// Room enough for an order of 2 in every workspace, so that only the
/// matrix or b is short.
constexpr std::size_t room = 64;

/// The check by division that n · rhs is b's size at most.
constexpr auto rhs_check = "n == 0 || rhs <= b.size() / n";

/// Return the n × n diagonal matrix with `diagonal` on it, column-major.
/// @param diagonal Its diagonal.
/// @return The matrix.
std::vector<double> diagonal_matrix(std::span<const double> diagonal) {
    const auto n = diagonal.size();
    std::vector<double> a(n * n);
    std::size_t i = 0;
    for (const double value : diagonal) {
        a.at((i * n) + i) = value;
        ++i;
    }
    return a;
}

} // namespace

TEST_CASE("an order of 2^31 − 1 is the library's, and one more is refused", "[raw]") {
    // At 2^31 − 1 the order passes lapack_int, and the empty matrix is what
    // is refused; past it, the order itself.
    std::vector<double> none;
    CHECK(refusal([&] { static_cast<void>(sq::raw::potrf_lower(none, most)); }) == division_check);
    CHECK(refusal([&] { static_cast<void>(sq::raw::potrf_lower(none, most + 1)); }) == limit_check);
}

TEST_CASE("a matrix shorter than n · n is refused by the check by division", "[raw]") {
    // Three values for an order of 2: 2 > 3 / 2, so the division refuses it
    // before the product is compared.
    std::array<double, 3> a{};
    CHECK(refusal([&] { static_cast<void>(sq::raw::potrf_lower(a, 2)); }) == division_check);
    std::array<double, 2> w{};
    std::vector<double> work(room);
    std::vector<int> iwork(room);
    CHECK(refusal([&] { static_cast<void>(sq::raw::syevd_upper(a, 2, w, work, iwork)); }) ==
          division_check);
}

TEST_CASE("every routine refuses a matrix longer than n · n", "[raw]") {
    // Five values for an order of 2: past the division, refused as not
    // n · n, before any other argument is read.
    std::array<double, 5> a{};
    std::span<double> none;
    std::span<int> no_ints;
    CHECK(refusal([&] { static_cast<void>(sq::raw::potrf_lower(a, 2)); }) == square_check);
    CHECK(refusal([&] { static_cast<void>(sq::raw::gesvx(a, 2, none, 1, none, none, no_ints)); }) ==
          square_check);
    CHECK(refusal([&] { static_cast<void>(sq::raw::getrf(a, 2, no_ints)); }) == square_check);
    CHECK(refusal([&] { static_cast<void>(sq::raw::getri(a, 2, no_ints, none)); }) == square_check);
    CHECK(refusal([&] { static_cast<void>(sq::raw::gecon_one(a, 2, 1, none, no_ints)); }) ==
          square_check);
    CHECK(refusal([&] { static_cast<void>(sq::raw::lange_one(a, 2)); }) == square_check);
    CHECK(refusal([&] {
              static_cast<void>(sq::raw::syevr_upper(a, 2, none, none, no_ints, none, no_ints));
          }) == square_check);
    CHECK(refusal([&] { static_cast<void>(sq::raw::getrs(a, 2, no_ints, none, 1)); }) ==
          square_check);
}

TEST_CASE("gesvx and getrs refuse right-hand sides shorter than n · rhs by division", "[raw]") {
    // One value for an order of 2 and one right-hand side: 1 > 1 / 2.
    std::array<double, 4> a{1, 0, 0, 1};
    std::array<double, 1> b{};
    std::array<double, 2> x{};
    std::vector<double> work(room);
    std::vector<int> iwork(room);
    CHECK(refusal([&] { static_cast<void>(sq::raw::gesvx(a, 2, b, 1, x, work, iwork)); }) ==
          rhs_check);
    const std::array<int, 2> ipiv{1, 2};
    CHECK(refusal([&] { static_cast<void>(sq::raw::getrs(a, 2, ipiv, b, 1)); }) == rhs_check);
}

TEST_CASE("the documented workspaces are sized up to an order of 2^31 − 1", "[raw]") {
    const auto gesvx_n = sq::raw::gesvx_workspace(most, 1);
    CHECK(gesvx_n.doubles == (most * most) + (6 * most) + 2);
    CHECK(gesvx_n.ints == 2 * most);
    const auto gesvx_rhs = sq::raw::gesvx_workspace(1, most);
    CHECK(gesvx_rhs.doubles == 1 + 6 + (2 * most));
    CHECK(gesvx_rhs.ints == 2);
    const auto gecon = sq::raw::gecon_workspace(most);
    CHECK(gecon.doubles == 4 * most);
    CHECK(gecon.ints == most);
    CHECK(refusal([] { static_cast<void>(sq::raw::gesvx_workspace(most + 1, 1)); }) ==
          "n <= most && rhs <= most");
    CHECK(refusal([] { static_cast<void>(sq::raw::gesvx_workspace(1, most + 1)); }) ==
          "n <= most && rhs <= most");
    CHECK(refusal([] { static_cast<void>(sq::raw::gecon_workspace(most + 1)); }) == "n <= most");
}

TEST_CASE("syevd_upper takes one double and one integer for an order of 1", "[raw]") {
    // dsyevd's minimum for n <= 1 is 1 and 1, not 1 + 6n + 2n² and 3 + 5n.
    constexpr double value = 5;
    std::array<double, 1> a{value};
    std::array<double, 1> w{};
    std::array<double, 1> work{};
    std::array<int, 1> iwork{};
    CHECK(sq::raw::syevd_upper(a, 1, w, work, iwork) == 0);
    CHECK(w.at(0) == value);
}

TEST_CASE("syevd_upper hands LAPACK the workspace's own lengths", "[raw]") {
    // At an order of 8 dsyevd's minimum is 177 doubles and 43 integers, so a
    // length handed on wrongly (any fixed one below them) is refused by
    // LAPACK itself as a bad argument.
    constexpr std::size_t n = 8;
    const std::array<double, n> diagonal{8, 7, 6, 5, 4, 3, 2, 1};
    auto a = diagonal_matrix(diagonal);
    std::vector<double> w(n);
    constexpr std::size_t doubles = 1 + (6 * n) + (2 * n * n);
    constexpr std::size_t ints = 3 + (5 * n);
    std::vector<double> work(doubles);
    std::vector<int> iwork(ints);
    CHECK(sq::raw::syevd_upper(a, n, w, work, iwork) == 0);
    const std::vector<double> want{1, 2, 3, 4, 5, 6, 7, 8};
    CHECK(w == want);
}

TEST_CASE("gesvx scales x back by the column scales it equilibrated with", "[raw]") {
    // [[1, s], [1, −s]] with s = 2^−40: the second column is 2^40 times
    // smaller than the first, so dgesvx scales the columns (C = {1, 2^40})
    // and solves the scaled system, then returns C times its solution. The
    // scales must stay where gesvx's layout put them while LAPACK writes
    // the factor beside them. b = A {1, 1}; every step is exact.
    constexpr std::size_t n = 2;
    constexpr std::size_t rhs = 1;
    constexpr double s = 0x1p-40;
    std::array<double, 4> a{1, 1, s, -s};
    std::array<double, 2> b{1 + s, 1 - s};
    std::array<double, 2> x{};
    const auto size = sq::raw::gesvx_workspace(n, rhs);
    std::vector<double> work(size.doubles);
    std::vector<int> iwork(size.ints);
    const auto got = sq::raw::gesvx(a, n, b, rhs, x, work, iwork);
    CHECK(got.info == 0);
    constexpr std::array<double, 2> want{1, 1};
    CHECK(x == want);
}

TEST_CASE("getri hands LAPACK the workspace's own length", "[raw]") {
    // At an order of 43 dgetri's minimum is 43 doubles, so a length handed
    // on wrongly (any fixed one below it) is refused by LAPACK itself. The
    // diagonal holds powers of two, so the inverse is exact.
    constexpr std::size_t n = 43;
    std::vector<double> diagonal(n);
    std::vector<double> inverse(n);
    constexpr std::size_t powers = 8;
    for (std::size_t i = 0; i < n; ++i) {
        const auto power = static_cast<int>(i % powers);
        diagonal.at(i) = std::ldexp(1.0, power);
        inverse.at(i) = std::ldexp(1.0, -power);
    }
    auto a = diagonal_matrix(diagonal);
    std::vector<int> ipiv(n);
    REQUIRE(sq::raw::getrf(a, n, ipiv) == 0);
    std::vector<double> work(n);
    CHECK(sq::raw::getri(a, n, ipiv, work) == 0);
    CHECK(a == diagonal_matrix(inverse));
}

TEST_CASE("getri_workspace is 1 for an order of 0 and LAPACK's blocked size above", "[raw]") {
    // ASSUMPTION: dgetri's query asks for n · nb doubles, nb its block size
    // (64 in Accelerate and in reference LAPACK), more than the minimum n;
    // at n = 0 it reports 1 (Accelerate) or 0 (reference), and 1 is taken.
    CHECK(sq::raw::getri_workspace(0) == 1);
    CHECK(sq::raw::getri_workspace(5) > 5);
}

TEST_CASE("gecon_one takes a norm of 0 and gives an rcond of 0", "[raw]") {
    auto a = identity();
    std::vector<int> ipiv(order);
    REQUIRE(sq::raw::getrf(a, order, ipiv) == 0);
    std::vector<double> work(4 * order);
    std::vector<int> iwork(order);
    CHECK(sq::raw::gecon_one(a, order, 0, work, iwork) == 0);
}

TEST_CASE("gecon_one gives NaN when the rcond LAPACK computed is infinite", "[raw]") {
    // 1 / (‖A⁻¹‖₁ ‖A‖₁) with an LU of 10^300 and a norm of 10^−300 is
    // 10^300 / 10^−300, past the largest double: Accelerate's dgecon
    // reports info 1, and the C translation OpenBLAS builds on Linux
    // (LAPACK 3.7.0's) returns infinity with info 0. NaN on both.
    const std::array<double, 1> lu{1e300};
    std::array<double, 4> work{};
    std::array<int, 1> iwork{};
    constexpr double anorm = 1e-300;
    CHECK(std::isnan(sq::raw::gecon_one(lu, 1, anorm, work, iwork)));
}

// The benchmark's variants (SQ_LINALG_VARIANTS, a preset's build alone).

TEST_CASE("syevr_workspace is LAPACK's query, at least dsyevr's minimum", "[raw]") {
    // 1 and 1 for an order of 0; from 1 on, at least 26n doubles and 10n
    // integers, which Linux's dsyevr asks for at n = 1 too, though
    // Accelerate's query reports 1 and 1 there.
    const auto none = sq::raw::syevr_workspace(0);
    CHECK(none.doubles == 1);
    CHECK(none.ints == 1);
    const auto one = sq::raw::syevr_workspace(1);
    CHECK(one.doubles >= 26);
    CHECK(one.ints >= 10);
    // LAPACK's own query, above the minimum at an order of 5: it asks for
    // dsytrd's block size more per column, (nb + 1)n.
    CHECK(sq::raw::syevr_workspace(5).doubles > 26 * 5);
    const auto two = sq::raw::syevr_workspace(2);
    CHECK(two.doubles >= 26 * 2);
    CHECK(two.ints >= 10 * 2);
}

TEST_CASE("syevr_upper gives the eigenvalues at dsyevr's minimum workspace", "[raw]") {
    // At an order of 5: 130 doubles and 50 integers exactly, each above any
    // fixed length a mutant could hand on, and the diagonal's eigenvalues
    // are exact.
    constexpr std::size_t n = 5;
    const std::array<double, n> diagonal{5, 4, 3, 2, 1};
    auto a = diagonal_matrix(diagonal);
    std::vector<double> w(n);
    std::vector<double> z(n * n);
    std::vector<int> support(2 * n);
    constexpr std::size_t doubles = 26 * n;
    constexpr std::size_t ints = 10 * n;
    std::vector<double> work(doubles);
    std::vector<int> iwork(ints);
    CHECK(sq::raw::syevr_upper(a, n, w, z, support, work, iwork) == 0);
    const std::vector<double> want{1, 2, 3, 4, 5};
    CHECK(w == want);
}

TEST_CASE("syevr_upper takes 26 doubles and 10 integers for an order of 1", "[raw]") {
    // Reference LAPACK's Fortran takes 1 and 1 below n = 2, but the C
    // translation OpenBLAS builds on Linux (LAPACK 3.7.1's dsyevr) refuses
    // fewer than 26n and 10n (info -18): the larger, on every platform.
    constexpr double value = 7;
    std::array<double, 1> a{value};
    std::array<double, 1> w{};
    std::array<double, 1> z{};
    std::array<int, 2> support{};
    std::array<double, 26> work{};
    std::array<int, 10> iwork{};
    CHECK(sq::raw::syevr_upper(a, 1, w, z, support, work, iwork) == 0);
    CHECK(w.at(0) == value);
    std::array<double, 25> short_work{};
    std::array<int, 9> short_iwork{};
    CHECK(refusal([&] {
              static_cast<void>(sq::raw::syevr_upper(a, 1, w, z, support, short_work, iwork));
          }) == "work.size() >= std::max<std::size_t>(syevr_doubles * n, 1)");
    CHECK(refusal([&] {
              static_cast<void>(sq::raw::syevr_upper(a, 1, w, z, support, work, short_iwork));
          }) == "iwork.size() >= std::max<std::size_t>(syevr_ints * n, 1)");
}

TEST_CASE("syevr_upper refuses a workspace below dsyevr's minimum", "[raw]") {
    constexpr std::size_t n = 2;
    std::array<double, 4> a{2, 0, 0, 1};
    std::array<double, 2> w{};
    std::array<double, 4> z{};
    std::array<int, 4> support{};
    constexpr std::size_t doubles = 26 * n;
    constexpr std::size_t ints = 10 * n;
    std::vector<double> work(doubles);
    std::vector<int> iwork(ints);
    std::vector<double> short_work(doubles - 1);
    std::vector<int> short_iwork(ints - 1);
    CHECK(refusal([&] {
              static_cast<void>(sq::raw::syevr_upper(a, n, w, z, support, short_work, iwork));
          }) == "work.size() >= std::max<std::size_t>(syevr_doubles * n, 1)");
    CHECK(refusal([&] {
              static_cast<void>(sq::raw::syevr_upper(a, n, w, z, support, work, short_iwork));
          }) == "iwork.size() >= std::max<std::size_t>(syevr_ints * n, 1)");
}

TEST_CASE("getrs solves two right-hand sides from getrf's LU", "[raw]") {
    // diag(2, 4) X = [[2, 4], [4, 8]]: X = [[1, 2], [1, 2]], column-major.
    constexpr std::size_t n = 2;
    std::array<double, 4> a{2, 0, 0, 4};
    std::array<int, 2> ipiv{};
    REQUIRE(sq::raw::getrf(a, n, ipiv) == 0);
    // b's second column, {4, 8}, written as twice its first.
    std::array<double, 4> b{2, 4, 2 * 2, 2 * 4};
    CHECK(sq::raw::getrs(a, n, ipiv, b, 2) == 0);
    constexpr std::array<double, 4> want{1, 1, 2, 2};
    CHECK(b == want);
}

#if defined(__APPLE__)
TEST_CASE("BLAS threading is set per thread", "[raw]") {
    // Thread B asks for one thread, then thread A for many: if the setting
    // were the process's, B would read many afterwards.
    bool b_set = false;
    bool a_set = false;
    bool b_many = true;
    bool a_many = false;
    std::latch b_single{1};
    std::latch a_multi{1};
    std::latch b_read{1};
    std::thread b([&] {
        b_set = sq::raw::set_blas_threads(false);
        b_single.count_down();
        a_multi.wait();
        b_many = sq::raw::blas_threads_many();
        b_read.count_down();
    });
    std::thread a([&] {
        b_single.wait();
        a_set = sq::raw::set_blas_threads(true);
        a_multi.count_down();
        b_read.wait();
        a_many = sq::raw::blas_threads_many();
    });
    a.join();
    b.join();
    CHECK(b_set);
    CHECK(a_set);
    CHECK_FALSE(b_many);
    CHECK(a_many);
}
#else
TEST_CASE("OpenBLAS without threads of its own takes one thread and refuses many", "[raw]") {
    // Built with USE_THREAD=0 (engine/cmake/blas.cmake): nothing to set, and
    // a caller asking for the library's threads is told it has none.
    CHECK(sq::raw::set_blas_threads(false));
    CHECK_FALSE(sq::raw::set_blas_threads(true));
    CHECK_FALSE(sq::raw::blas_threads_many());
}
#endif
