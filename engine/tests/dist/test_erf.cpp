/// @file
/// The dist group's erf and erfc in double-double (dist/erf.hpp) against
/// mpmath at 60 digits, each value and its remainder rounded to doubles:
/// erf within 1e-31 of it relative and erfc within 2e-31, on both sides of the switch from the
/// series to the continued fraction, in the far tail and below 0; the scaled
/// erfc within 2e-16 (1e-18 from 10).
#include "dist/double_double.hpp"
#include "dist/erf.hpp"
#include "dist_tests/erfc_references.hpp"
#include "dist_tests/support.hpp"

#include <catch2/catch_message.hpp>
#include <catch2/catch_test_macros.hpp>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdlib>

namespace {

using sq::dist::DoubleDouble;
using sq::dist::testing::ulps;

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
    // erf within 1e-31, erfc within 2e-31.
    constexpr double within = 1e-31;
    constexpr double complement_within = 2e-31;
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

TEST_CASE("erfc_rounded is within 2 ULPs of mpmath, its low part counted") {
    // mp.erfc at 50 digits, rounded to the nearest double; either side of
    // the rational's ranges (½, 1.5, 2.5, 4.5), the far tail, and below −½.
    struct Rounded {
        double u;
        double erfc;
    };
    constexpr std::array known = {
        Rounded{.u = 0.5, .erfc = 0.4795001221869535},
        Rounded{.u = 0.75, .erfc = 0.28884436634648486},
        Rounded{.u = 1.4999999999999998, .erfc = 0.0338948535246893},
        Rounded{.u = 1.5, .erfc = 0.033894853524689274},
        Rounded{.u = 2.5, .erfc = 0.0004069520174449589},
        Rounded{.u = 4.5, .erfc = 1.9661604415428876e-10},
        Rounded{.u = 7.553844954401683, .erfc = 1.2258551783496091e-26},
        Rounded{.u = 20.0, .erfc = 5.395865611607901e-176},
        Rounded{.u = 26.5, .erfc = 2.2109076642637343e-307},
        Rounded{.u = -0.6, .erfc = 1.6038560908479258},
        Rounded{.u = -3.0, .erfc = 1.9999779095030015},
    };
    for (const Rounded &k : known) {
        const double answer = sq::dist::erfc_rounded({.hi = k.u, .lo = 0});
        INFO("erfc(" << k.u << ") = " << answer << ", " << ulps(answer, k.erfc) << " ULPs");
        CHECK(ulps(answer, k.erfc) <= 2);
    }
    // The low part: erfc(20 + 2^-50), 1.9e2 ULPs from erfc(20).
    constexpr double twenty = 20;
    constexpr int low_exponent = -50;
    constexpr double shifted = 5.395865611607709e-176;
    const double answer =
        sq::dist::erfc_rounded({.hi = twenty, .lo = std::ldexp(1.0, low_exponent)});
    CHECK(ulps(answer, shifted) <= 2);
}

TEST_CASE("erfc_dd keeps its relative digits from 0 to 27, in steps of 1/32") {
    // mpmath's erfc at 60 digits (dist_tests/erfc_references.hpp). 1 − erf
    // up to 2.5 once lost them where erfc is small: 6e-28 at 2.49; the
    // continued fraction from 1, evaluated backward, keeps them. From 25.75
    // (erfc below 2e-289) erfc's low part nears the subnormals, and only its
    // high part is held. Measured worst 1.1e-31, at 0.84 (1 − erf).
    constexpr double within = 2e-31;
    constexpr double subnormal_low = 25.75;
    double worst = 0;
    for (const sq::dist::testing::ErfcReference &r : sq::dist::testing::erfc_references) {
        INFO("u = " << r.u);
        const DoubleDouble answer = sq::dist::erfc_dd(r.u);
        if (r.u < subnormal_low) {
            const double error = relative(answer, r.erfc);
            worst = std::max(worst, error);
            CHECK(error <= within);
        } else {
            CHECK(answer.hi == r.erfc.hi);
        }
    }
    INFO("worst " << worst);
    CHECK(worst <= within);
}

TEST_CASE("the scaled erfc agrees with mpmath, within 2e-16 by the rational, 1e-18 past it") {
    // mp.exp(u**2) * mp.erfc(u) at 50 digits, a double-double: Boost's
    // rational over its four intervals (from ½, 1.5, 2.5 and 4.5), then the
    // asymptotic series from 10 (where the rational would stray to 1.2e-12).
    struct Scaled {
        double u;
        DoubleDouble value;
    };
    constexpr std::array known = {
        Scaled{.u = 0.5, .value = {.hi = 0.6156903441929259, .lo = -2.312175868623341e-17}},
        Scaled{.u = 0.75, .value = {.hi = 0.5069376502931449, .lo = -5.335681035462232e-17}},
        Scaled{.u = 1.4999, .value = {.hi = 0.3216017795076341, .lo = 9.408553399343058e-18}},
        Scaled{.u = 2.0, .value = {.hi = 0.25539567631050575, .lo = -4.276022290165946e-18}},
        Scaled{.u = 3.0, .value = {.hi = 0.17900115118138996, .lo = -5.4272175920200274e-18}},
        Scaled{.u = 4.5, .value = {.hi = 0.12248480427384142, .lo = -6.888693135744294e-18}},
        Scaled{.u = 12.0, .value = {.hi = 0.04685422101489376, .lo = 1.3316767690684354e-18}},
        Scaled{.u = 30.0, .value = {.hi = 0.01879588886141675, .lo = 8.878686195683187e-19}},
        Scaled{.u = 1000.0, .value = {.hi = 0.0005641893014533876, .lo = 2.3118263082589717e-20}},
        Scaled{.u = 100000000.0,
               .value = {.hi = 5.641895835477562e-09, .lo = 3.2112571487601016e-25}},
    };
    constexpr double rational = 2e-16;
    constexpr double asymptotic = 1e-18;
    constexpr double asymptotic_from = 10;
    for (const Scaled &k : known) {
        INFO("u = " << k.u);
        const DoubleDouble answer = sq::dist::erfc_scaled({.hi = k.u, .lo = 0});
        CHECK(relative(answer, k.value) <= (k.u < asymptotic_from ? rational : asymptotic));
    }
}
