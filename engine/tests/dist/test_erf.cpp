/// @file
/// The dist group's erf and erfc in double-double (dist/erf.hpp) against
/// mpmath at 60 digits, each value and its remainder rounded to doubles:
/// erf within 1e-31 of it relative and erfc within 1e-28, on both sides of the switch from the
/// series to the continued fraction, in the far tail and below 0.
#include "dist/double_double.hpp"
#include "dist/erf.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <array>
#include <cmath>
#include <cstdlib>

namespace {

using sq::dist::DoubleDouble;

/// A point and mpmath's erf and erfc there, as double-doubles.
struct Known {
    double u;          ///< The argument.
    DoubleDouble erf;  ///< mp.erf(u).
    DoubleDouble erfc; ///< mp.erfc(u).
};

/// Return how far `answer` is from `exact`, relative to it.
/// @param answer The double-double answer.
/// @param exact The double-double reference.
/// @return The relative distance.
double relative(DoubleDouble answer, DoubleDouble exact) {
    return std::abs((answer.hi - exact.hi) + (answer.lo - exact.lo)) / std::abs(exact.hi);
}

} // namespace

TEST_CASE("erf and erfc in double-double agree with mpmath") {
    constexpr std::array known = {
        Known{.u = 0.0625,
              .erf = {.hi = 0.07043197772238707, .lo = 4.502285385811322e-18},
              .erfc = {.hi = 0.9295680222776129, .lo = -4.502285385811322e-18}},
        Known{.u = 0.5,
              .erf = {.hi = 0.5204998778130465, .lo = 1.900077467916287e-17},
              .erfc = {.hi = 0.4795001221869535, .lo = -1.900077467916287e-17}},
        Known{.u = 1.0,
              .erf = {.hi = 0.8427007929497149, .lo = -2.4801011789118602e-17},
              .erfc = {.hi = 0.15729920705028513, .lo = -2.954563826510312e-18}},
        Known{.u = 2.0,
              .erf = {.hi = 0.9953222650189527, .lo = 2.20719858329765e-17},
              .erfc = {.hi = 0.004677734981047266, .lo = -3.8794238326641256e-19}},
        // Either side of the switch at 2.5.
        Known{.u = 2.4999999999999996,
              .erf = {.hi = 0.999593047982555, .lo = 4.5957798574356046e-17},
              .erfc = {.hi = 0.0004069520174449599, .lo = 1.2373539029341264e-20}},
        Known{.u = 2.5,
              .erf = {.hi = 0.999593047982555, .lo = 4.6925151097042234e-17},
              .erfc = {.hi = 0.0004069520174449589, .lo = 2.080297158010754e-20}},
        Known{.u = 3.0,
              .erf = {.hi = 0.9999779095030014, .lo = 5.363397058636269e-17},
              .erfc = {.hi = 2.209049699858544e-05, .lo = 1.5563377960343457e-22}},
        Known{.u = 6.0,
              .erf = {.hi = 1.0, .lo = -2.1519736712498913e-17},
              .erfc = {.hi = 2.1519736712498913e-17, .lo = 3.1898197253599377e-34}},
        Known{.u = 26.0,
              .erf = {.hi = 1.0, .lo = 0.0},
              .erfc = {.hi = 5.663192408856143e-296, .lo = -3.454309640217e-312}},
        Known{.u = -1.5,
              .erf = {.hi = -0.9661051464753108, .lo = 3.3867031441680696e-17},
              .erfc = {.hi = 1.9661051464753108, .lo = -3.3867031441680696e-17}},
    };
    // erf within 1e-31; erfc within 1e-28, its 1 − erf just below 2.5
    // measured 4.5e-29 off (erf's 1.8e-32 over erfc's 4e-4).
    constexpr double within = 1e-31;
    constexpr double complement_within = 1e-28;
    for (const Known &k : known) {
        INFO("u = " << k.u);
        CHECK(relative(sq::dist::erf_dd(k.u), k.erf) <= within);
        CHECK(relative(sq::dist::erf_dd(-k.u), -k.erf) <= within);
        CHECK(relative(sq::dist::erfc_dd(k.u), k.erfc) <= complement_within);
    }
    // erfc(−u) = 2 − erfc(u), past the switch too.
    constexpr double far = 3;
    const DoubleDouble below = sq::dist::erfc_dd(-far);
    const DoubleDouble expected = DoubleDouble{.hi = 2, .lo = 0} - sq::dist::erfc_dd(far);
    CHECK(relative(below, expected) <= within);
    CHECK(sq::dist::erf_dd(0).hi == 0);
    CHECK(sq::dist::erfc_dd(0).hi == 1);
}
