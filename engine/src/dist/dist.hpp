/// @file
/// The distribution functions: for each family (normal, t, chi², F) its
/// density, its log, its lower and upper tails, the tails' logs, and the two
/// inverses, as the sqlearn_<family>_<kind> SQL functions answer
/// them (docs/specs/native-engine-phase-3b.md §4.1, §4.2). NaN in any
/// argument gives NaN here, the core's primitive: the SQL extension refuses
/// a NaN argument by default and passes it through only under SET
/// sqlearn_nan = 'propagate'. Impossible parameters are refused with
/// sqlearn's error, Why: and Fix:; values outside the support, or infinite,
/// are answered. The pure core of the sqlearn_* distribution functions,
/// sqlearn's own algorithms with Boost.Math under a few of them (the
/// normal's erf and erfc and their inverses, t's and chi²'s quantiles'
/// starting points): it knows nothing of DuckDB.
#pragma once

#include <concepts>
#include <cstdint>
#include <string>
#include <string_view>

namespace sq::dist {

/// What a function gives, scipy's names.
enum class Kind : std::uint8_t {
    pdf,    ///< The density at x.
    logpdf, ///< The density's natural log.
    cdf,    ///< P(X ≤ x).
    logcdf, ///< The lower tail's natural log, finite where the tail underflows.
    sf,     ///< P(X > x), the upper tail itself, never 1 − cdf.
    logsf,  ///< The upper tail's natural log.
    ppf,    ///< The x with P(X ≤ x) = p.
    isf,    ///< The x with P(X > x) = p.
};

/// The distribution, scipy's names.
enum class Family : std::uint8_t {
    norm, ///< The normal, its mean and standard deviation.
    t,    ///< Student's t, its degrees of freedom.
    chi2, ///< Chi², its degrees of freedom.
    f,    ///< Fisher's F, its two degrees of freedom.
};

/// Return the SQL function's name, which a refusal's message starts with.
/// @param family The distribution.
/// @param kind What it gives.
/// @return "sqlearn_f_sf", for one.
[[nodiscard]] std::string sql_name(Family family, Kind kind);

/// Return the SQL name of the kind's first argument.
/// @param kind What it gives.
/// @return "p" for ppf and isf, "x" for every other kind.
[[nodiscard]] std::string_view first_argument(Kind kind);

/// Answer the normal distribution's `kind` at `x` (p for ppf and isf).
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param mean The mean, finite.
/// @param sd The standard deviation, above 0 and finite.
/// @return The answer; NaN when any argument is NaN.
/// @throws sq::core::Error when mean is infinite, sd is not above 0 or is
/// infinite, or p is outside [0, 1].
[[nodiscard]] double norm(Kind kind, double x, double mean, double sd);

/// Answer Student's t distribution's `kind` at `x` (p for ppf and isf).
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param df The degrees of freedom, above 0 and finite, whole or not.
/// @return The answer; NaN when any argument is NaN.
/// @throws sq::core::Error when df is not above 0 or is infinite (its fix
/// names the normal, t's limit), or p is outside [0, 1].
[[nodiscard]] double t(Kind kind, double x, double df);

/// Answer the chi² distribution's `kind` at `x` (p for ppf and isf).
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param df The degrees of freedom, above 0 and finite, whole or not.
/// @return The answer; NaN when any argument is NaN.
/// @throws sq::core::Error when df is not above 0 or is infinite, or p is
/// outside [0, 1].
[[nodiscard]] double chi2(Kind kind, double x, double df);

/// Answer Fisher's F distribution's `kind` at `x` (p for ppf and isf).
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The answer; NaN when any argument is NaN.
/// @throws sq::core::Error when dfn or dfd is not above 0 or is infinite,
/// or p is outside [0, 1].
[[nodiscard]] double f(Kind kind, double x, double dfn, double dfd);

/// The float32 kernels (dist/f32/): each family's eight kinds at a float
/// value, its parameters doubles, within 4 float ULPs of the exact value,
/// doing only the work a float answer needs (plain double, no double-double,
/// Boost's series and root finders stopped at about 2^-36), and handing to
/// the float64 function, rounded, the calls where that cannot be certain
/// (kernel.hpp). NaN, the edges and the refusals are the float64
/// function's. The SQL functions' FLOAT overloads are served by the float64
/// function rounded to float until the benchmark shows a kernel faster (ADR
/// 0087, spec §4.1, §4.5): these are reached from the tests and the
/// benchmark alone.
namespace f32 {

/// Answer the normal distribution's `kind` at a float `x` (p for ppf and
/// isf), as norm() does at the double.
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param mean The mean, finite.
/// @param sd The standard deviation, above 0 and finite.
/// @return The answer, rounded to float.
/// @throws sq::core::Error as norm() refuses.
[[nodiscard]] float norm(Kind kind, float x, double mean, double sd);

/// Answer Student's t distribution's `kind` at a float `x`, as t() does.
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The answer, rounded to float.
/// @throws sq::core::Error as t() refuses.
[[nodiscard]] float t(Kind kind, float x, double df);

/// Answer the chi² distribution's `kind` at a float `x`, as chi2() does.
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param df The degrees of freedom, above 0 and finite.
/// @return The answer, rounded to float.
/// @throws sq::core::Error as chi2() refuses.
[[nodiscard]] float chi2(Kind kind, float x, double df);

/// Answer Fisher's F distribution's `kind` at a float `x`, as f() does.
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability.
/// @param dfn The numerator's degrees of freedom, above 0 and finite.
/// @param dfd The denominator's degrees of freedom, above 0 and finite.
/// @return The answer, rounded to float.
/// @throws sq::core::Error as f() refuses.
[[nodiscard]] float f(Kind kind, float x, double dfn, double dfd);

} // namespace f32

/// The float32 overloads: a float value chooses its family's float32 kernel
/// (f32::norm and the rest). Only a float does: an integer or a double
/// value chooses the float64 function, as a plain overload on float would
/// leave ambiguous.
/// @param kind What it gives.
/// @param x The value, or for ppf and isf the probability, a float.
/// @param mean The mean.
/// @param sd The standard deviation.
/// @return The kernel's answer.
[[nodiscard]] inline float norm(Kind kind, std::same_as<float> auto x, double mean, double sd) {
    return f32::norm(kind, x, mean, sd);
}

/// t's float32 overload (norm's above).
/// @param kind What it gives.
/// @param x The value or probability, a float.
/// @param df The degrees of freedom.
/// @return The kernel's answer.
[[nodiscard]] inline float t(Kind kind, std::same_as<float> auto x, double df) {
    return f32::t(kind, x, df);
}

/// chi²'s float32 overload (norm's above).
/// @param kind What it gives.
/// @param x The value or probability, a float.
/// @param df The degrees of freedom.
/// @return The kernel's answer.
[[nodiscard]] inline float chi2(Kind kind, std::same_as<float> auto x, double df) {
    return f32::chi2(kind, x, df);
}

/// F's float32 overload (norm's above).
/// @param kind What it gives.
/// @param x The value or probability, a float.
/// @param dfn The numerator's degrees of freedom.
/// @param dfd The denominator's degrees of freedom.
/// @return The kernel's answer.
[[nodiscard]] inline float f(Kind kind, std::same_as<float> auto x, double dfn, double dfd) {
    return f32::f(kind, x, dfn, dfd);
}

} // namespace sq::dist
