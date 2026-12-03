/// @file
/// A square matrix as the linear algebra takes it, and the checks a matrix
/// passes before it is decomposed: its order, its values finite, and for
/// eigh and cholesky its symmetry, exact. Each refusal is sqlearn's error,
/// with Why: and Fix:, its message starting with the SQL function's name
/// (docs/specs/native-engine-phase-3a.md §4.1). The pure core of the
/// sqlearn_* linear algebra: it knows nothing of DuckDB.
#pragma once

#include <cstddef>
#include <span>
#include <string_view>

namespace sq::linalg {

/// The widest matrix: 4,096 columns, as sqlearn_gram's (a matrix of
/// 128 MiB).
inline constexpr std::size_t max_columns = 4096;

/// A p × p matrix, column-major, a view over values the caller owns: entry
/// (i, j) at j · p + i.
struct Square {
    /// The values: exactly order · order of them.
    std::span<const double> values;
    /// The order p.
    std::size_t order;
};

/// Refuse a matrix of order 0 (0 × 0) or of more than max_columns.
/// @param order The matrix's order.
/// @param function The SQL function's name, which the message starts with.
/// @throws sq::core::Error when the order is 0 or past max_columns.
void require_order(std::size_t order, std::string_view function);

/// Refuse a matrix with a NaN or an infinite value, naming its row and
/// column.
/// @param a The matrix.
/// @param function The SQL function's name, which the message starts with.
/// @throws sq::core::Error when a value is not finite.
/// @throws sq::core::PreconditionError when a's values are not order² long.
void require_finite(Square a, std::string_view function);

/// Refuse a matrix that is not exactly symmetric, a(i, j) = a(j, i) equal
/// as doubles (0 and −0 among them, which LAPACK reads alike), naming the first pair that differs:
/// LAPACK reads one triangle, so a matrix used as it is would answer for another.
/// @param a The matrix, finite.
/// @param function The SQL function's name, which the message starts with.
/// @throws sq::core::Error when a pair differs; its fix names (a + aᵀ) / 2.
/// @throws sq::core::PreconditionError when a's values are not order² long.
void require_symmetric(Square a, std::string_view function);

/// The working memory a decomposition asks for, in counts.
struct ScratchSize {
    /// How many doubles.
    std::size_t doubles;
    /// How many integers.
    std::size_t ints;
};

/// The working memory a decomposition is handed, which the caller owns; its
/// contents are overwritten.
struct Scratch {
    /// The doubles: at least ScratchSize::doubles.
    std::span<double> doubles;
    /// The integers: at least ScratchSize::ints.
    std::span<int> ints;
};

} // namespace sq::linalg
