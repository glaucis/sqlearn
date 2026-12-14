/// @file
/// The edges the families share, answered before any computation begins.
#include "dist/edges.hpp"

#include "dist/checks.hpp"
#include "dist/dist.hpp"

#include <cmath>
#include <limits>
#include <numbers>
#include <optional>

namespace sq::dist {

namespace {

/// Infinity.
constexpr double inf = std::numeric_limits<double>::infinity();

/// Answer ppf and isf at p of 0 or 1, the support's ends.
/// @param kind ppf or isf.
/// @param p The probability, in [0, 1].
/// @param lowest The support's lower end: −∞ or 0.
/// @return The end, or nothing for a p inside (0, 1).
std::optional<double> inverse_edge(Kind kind, double p, double lowest) {
    if (p != 0 && p != 1) {
        return std::nullopt;
    }
    const bool lower_end = (kind == Kind::ppf) == (p == 0);
    return lower_end ? lowest : inf;
}

/// Answer a kind of x below the support (or at its lower end, the density
/// aside) or above it.
/// @param kind One of pdf, logpdf, cdf, logcdf, sf and logsf.
/// @param upper Whether x lies above the support, not below.
/// @return The answer.
double outside(Kind kind, bool upper) {
    switch (kind) {
    case Kind::pdf:
        return 0.0;
    case Kind::logpdf:
        return -inf;
    case Kind::cdf:
        return upper ? 1.0 : 0.0;
    case Kind::logcdf:
        return upper ? 0.0 : -inf;
    case Kind::sf:
        return upper ? 0.0 : 1.0;
    case Kind::logsf:
        return upper ? -inf : 0.0;
    case Kind::ppf:
    case Kind::isf:
        break; // inverse_edge()'s
    }
    return std::numeric_limits<double>::quiet_NaN();
}

} // namespace

std::optional<double> line_edge(Kind kind, double x) {
    if (is_inverse(kind)) {
        return inverse_edge(kind, x, -inf);
    }
    if (!std::isinf(x)) {
        return std::nullopt;
    }
    return outside(kind, x > 0);
}

std::optional<double> half_line_edge(Kind kind, double x, double shape, double limit) {
    if (is_inverse(kind)) {
        return inverse_edge(kind, x, 0);
    }
    if (x > 0 && !std::isinf(x)) {
        return std::nullopt;
    }
    if (x == 0 && (kind == Kind::pdf || kind == Kind::logpdf)) {
        double density = 0;
        if (shape < 2) {
            density = inf;
        } else if (shape == 2) {
            density = limit;
        }
        return kind == Kind::pdf ? density : std::log(density);
    }
    return outside(kind, x > 0);
}

double power_of_product(double r, double factor, double sign, double divisor) {
    constexpr int scale = 64;
    const bool subnormal = r < std::numeric_limits<double>::min();
    const int shift = subnormal ? scale : 0;
    const double base = std::ldexp(r, shift) * factor;
    const double exponent = sign / divisor;
    const double remainder = -std::fma(divisor, exponent, -sign) / divisor;
    const double log_base = std::log(base) - (shift * std::numbers::ln2);
    return std::pow(base, exponent) * std::exp2(-shift * exponent) * std::exp(remainder * log_base);
}

} // namespace sq::dist
