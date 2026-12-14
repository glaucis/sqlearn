/// @file
/// The property the distribution functions (the dist group) keep for every
/// input, one place for the fuzz target (libFuzzer's inputs) and the replay
/// (the kept corpus; docs/specs/native-engine-phase-3b.md §4.2, §4.4). The
/// input is a header (a family, a kind, the precision: the float64 function
/// or the float32 kernel) and then each argument, read from a selector byte:
/// a value of the hard ones (0, -0, ±1, ±inf, NaN, ±1e±300, the smallest
/// denormal, 0.5, 2), or eight bytes of any bits, two of a small value, or
/// three of a small value at any scale. The bytes repeat from the first when
/// they run out.
///
/// The core is called as the extension calls it after its own NaN check
/// (which refuses NaN unless sqlearn_nan says propagate; the core's primitive
/// is NaN in, NaN out, which the property keeps). Then exactly one of three
/// holds: a NaN argument gives NaN; an impossible parameter (degrees of
/// freedom or a standard deviation not above 0 or infinite, an infinite mean,
/// a probability outside [0, 1] for ppf and isf) gives sqlearn's own error,
/// written here from the spec's rule, not from the core's code; or the call
/// answers, never NaN, a cdf or sf within [0, 1], a log of a probability
/// (logcdf, logsf) at most 0, a density at least 0, an inverse not below the
/// support's lower end. A PreconditionError (sqlearn's own bug signal) or any
/// other exception breaks the property, and nothing may crash or make a
/// sanitizer fire.
#pragma once

#include "core/error.hpp"
#include "dist/dist.hpp"

#include <array>
#include <bit>
#include <cfloat>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <limits>
#include <optional>
#include <span>
#include <vector>

namespace sq::fuzz {

namespace dist_detail {

using sq::dist::Family;
using sq::dist::Kind;

/// The header's bytes: the family, the kind, the precision.
inline constexpr std::size_t header_bytes = 3;
/// The families, the kinds, and the bits of a byte.
inline constexpr std::size_t family_count = 4;
inline constexpr std::size_t kind_count = 8;
inline constexpr std::size_t byte_bits = 8;
/// The bytes of each reading of a value.
inline constexpr std::size_t raw_bytes = 8;
inline constexpr std::size_t tame_bytes = 2;
inline constexpr std::size_t scaled_bytes = 3;
/// The selector's values: below `special_count` a hard value, then the three readings.
inline constexpr unsigned selector_count = 16;
inline constexpr unsigned special_count = 13;
inline constexpr unsigned raw_selector = 13;
inline constexpr unsigned tame_selector = 14;
/// The tame reading: two bytes, a multiple of 1/16 within ±2048.
inline constexpr double tame_zero = 32768.0;
inline constexpr double tame_unit = 16.0;
/// The scaled reading: a tame value times 2^(8e − 1024).
inline constexpr int scale_step = 8;
inline constexpr int scale_bias = 1024;
/// The most arguments any function takes (F's x, dfn, dfd).
inline constexpr std::size_t most_arguments = 3;

/// The hard values, by selector.
/// @param selector Below special_count.
/// @return The value.
inline double special(unsigned selector) {
    constexpr double huge = 1e300;
    constexpr double tiny = 1e-300;
    constexpr double half = 0.5;
    switch (selector) {
    case 0:
        return 0.0;
    case 1:
        return -0.0;
    case 2:
        return 1.0;
    case 3:
        return -1.0;
    case 4:
        return std::numeric_limits<double>::infinity();
    case 5:
        return -std::numeric_limits<double>::infinity();
    case 6:
        return std::numeric_limits<double>::quiet_NaN();
    case 7:
        return huge;
    case 8:
        return -huge;
    case 9:
        return tiny;
    case 10:
        return std::numeric_limits<double>::denorm_min();
    case 11:
        return half;
    default:
        return 2.0;
    }
}

/// Read bytes, wrapping to the first when they run out.
class Reader {
public:
    /// @param bytes The input after its header, not empty.
    explicit Reader(std::span<const std::uint8_t> bytes) : bytes_(bytes) {}

    /// @return The next byte.
    std::uint8_t next() {
        const std::uint8_t byte = bytes_[at_];
        at_ = (at_ + 1) % bytes_.size();
        return byte;
    }

    /// @return The next argument.
    double argument() {
        const unsigned selector = next() % selector_count;
        if (selector < special_count) {
            return special(selector);
        }
        if (selector == raw_selector) {
            std::uint64_t bits = 0;
            for (std::size_t i = 0; i < raw_bytes; ++i) {
                bits |= static_cast<std::uint64_t>(next()) << (i * byte_bits);
            }
            return std::bit_cast<double>(bits);
        }
        const std::uint32_t low = next();
        const std::uint32_t high = next();
        const double small =
            (static_cast<double>(low | (high << byte_bits)) - tame_zero) / tame_unit;
        if (selector == tame_selector) {
            return small;
        }
        const int exponent = (static_cast<int>(next()) * scale_step) - scale_bias;
        return std::ldexp(small, exponent);
    }

private:
    std::span<const std::uint8_t> bytes_;
    std::size_t at_ = 0;
};

/// A call: which function, at which precision, with which arguments.
struct Call {
    Family family;
    Kind kind;
    bool single;
    /// x (or p), then the family's parameters.
    std::array<double, most_arguments> a;
};

/// @return How many arguments the family's function takes.
inline std::size_t arity(Family family) {
    return (family == Family::norm || family == Family::f) ? 3 : 2;
}

/// A double as the float the SQL FLOAT argument holds: out of range, the
/// float's largest of its sign.
inline float to_float(double value) {
    if (std::isfinite(value) && std::fabs(value) > static_cast<double>(FLT_MAX)) {
        return std::copysign(FLT_MAX, static_cast<float>(value < 0 ? -1.0 : 1.0));
    }
    return static_cast<float>(value);
}

/// Decode an input.
/// @param input The input's bytes.
/// @return The call, or nothing when the input has no argument bytes.
inline std::optional<Call> decode(std::span<const std::uint8_t> input) {
    if (input.size() <= header_bytes) {
        return std::nullopt;
    }
    Call call{};
    call.family = static_cast<Family>(input[0] % family_count);
    call.kind = static_cast<Kind>(input[1] % kind_count);
    call.single = (input[2] & 1U) != 0;
    Reader reader{input.subspan(header_bytes)};
    for (double &value : std::span{call.a}.first(arity(call.family))) {
        value = reader.argument();
    }
    if (call.single) {
        call.a[0] = static_cast<double>(to_float(call.a[0]));
    }
    return call;
}

/// What the spec's §4.2 says the call does, the arguments as passed.
enum class Outcome : std::uint8_t { nan, refused, answers };

/// @param call The call.
/// @return The spec's outcome, written from its rules.
inline Outcome expected(const Call &call) {
    for (const double value : std::span{call.a}.first(arity(call.family))) {
        if (std::isnan(value)) {
            return Outcome::nan;
        }
    }
    const bool inverse = call.kind == Kind::ppf || call.kind == Kind::isf;
    if (inverse && !(call.a[0] >= 0.0 && call.a[0] <= 1.0)) {
        return Outcome::refused;
    }
    const auto positive_finite = [](double v) { return v > 0.0 && std::isfinite(v); };
    switch (call.family) {
    case Family::norm:
        if (!std::isfinite(call.a[1]) || !positive_finite(call.a[2])) {
            return Outcome::refused;
        }
        break;
    case Family::t:
    case Family::chi2:
        if (!positive_finite(call.a[1])) {
            return Outcome::refused;
        }
        break;
    case Family::f:
        if (!positive_finite(call.a[1]) || !positive_finite(call.a[2])) {
            return Outcome::refused;
        }
        break;
    }
    return Outcome::answers;
}

/// Whether an answer is one the kind can give.
/// @param call The call, whose family and kind the answer is of.
/// @param answer The answer.
/// @return Whether it breaks no rule of its kind.
inline bool possible(const Call &call, double answer) {
    if (std::isnan(answer)) {
        return false;
    }
    switch (call.kind) {
    case Kind::pdf:
        return answer >= 0.0;
    case Kind::logpdf:
        return true;
    case Kind::cdf:
    case Kind::sf:
        return answer >= 0.0 && answer <= 1.0;
    case Kind::logcdf:
    case Kind::logsf:
        return answer <= 0.0;
    case Kind::ppf:
    case Kind::isf:
        return (call.family == Family::chi2 || call.family == Family::f) ? answer >= 0.0 : true;
    }
    return false;
}

/// Run the call at its precision.
/// @param call The call.
/// @return The answer, a float widened for the single precision.
inline double run(const Call &call) {
    namespace d = sq::dist;
    if (call.single) {
        const float x = static_cast<float>(call.a[0]);
        switch (call.family) {
        case Family::norm:
            return static_cast<double>(d::norm(call.kind, x, call.a[1], call.a[2]));
        case Family::t:
            return static_cast<double>(d::t(call.kind, x, call.a[1]));
        case Family::chi2:
            return static_cast<double>(d::chi2(call.kind, x, call.a[1]));
        case Family::f:
            return static_cast<double>(d::f(call.kind, x, call.a[1], call.a[2]));
        }
    }
    switch (call.family) {
    case Family::norm:
        return d::norm(call.kind, call.a[0], call.a[1], call.a[2]);
    case Family::t:
        return d::t(call.kind, call.a[0], call.a[1]);
    case Family::chi2:
        return d::chi2(call.kind, call.a[0], call.a[1]);
    case Family::f:
        return d::f(call.kind, call.a[0], call.a[1], call.a[2]);
    }
    return 0.0;
}

} // namespace dist_detail

/// Whether the property holds for an input.
/// @param input The input's bytes.
/// @return False when a call breaks it.
inline bool dist_holds(std::span<const std::uint8_t> input) {
    const auto call = dist_detail::decode(input);
    if (!call) {
        return true;
    }
    using dist_detail::Outcome;
    const Outcome outcome = dist_detail::expected(*call);
    try {
        const double answer = dist_detail::run(*call);
        switch (outcome) {
        case Outcome::nan:
            return std::isnan(answer);
        case Outcome::refused:
            return false;
        case Outcome::answers:
            return dist_detail::possible(*call, answer);
        }
    } catch (const sq::core::PreconditionError &) {
        return false;
    } catch (const sq::core::Error &) {
        return outcome == Outcome::refused;
    } catch (const std::exception &) {
        return false;
    }
    return false;
}

} // namespace sq::fuzz
