/// @file
/// The distribution functions: for each family (normal, t, chi², F) its
/// density, its log, its lower and upper tails, the tails' logs, and the two
/// inverses, as the sqlearn_<family>_<kind> SQL functions answer
/// them (docs/specs/native-engine-phase-3b.md §4.1, §4.2). NaN in any
/// argument gives NaN; impossible parameters are refused with sqlearn's
/// error, Why: and Fix:; values outside the support, or infinite, are
/// answered. The pure core of the sqlearn_* distribution functions, over
/// Boost.Math: it knows nothing of DuckDB.
#pragma once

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

} // namespace sq::dist
