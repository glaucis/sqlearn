/// @file
/// The 32 distribution functions, sqlearn_<family>_<kind>, built from one
/// table: each family's parameters after x (or p), each of the eight kinds,
/// every argument DOUBLE (DuckDB casts any numeric type to it) and the result
/// DOUBLE. DuckDB's executor reads the vectors, flat, constant or dictionary
/// alike, and gives NULL for a row with a NULL argument without calling the
/// body; every other row is answered by the dist group, which knows no
/// DuckDB. A refusal (sqlearn's error, its message beginning with the
/// function's name) stops the query as DuckDB's InvalidInputException; an
/// error Boost.Math still reports reaches the user as DuckDB's internal error
/// through the guard, never a crash (guard.hpp). Every argument a constant
/// is answered once, as a constant, by the executor itself
/// (docs/specs/native-engine-phase-3b.md §4.1 to §4.3).
#include "dist_functions.hpp"

#include "guard.hpp"

#include "dist/dist.hpp"

// The executors' vector types and GetTypeId, which their templates
// instantiate: include-what-you-use counts them used, misc-include-cleaner
// does not.
#include "duckdb/common/enums/vector_type.hpp" // IWYU pragma: keep
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/type_util.hpp" // IWYU pragma: keep
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/vector.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/common/vector_operations/binary_executor.hpp"
#include "duckdb/common/vector_operations/ternary_executor.hpp"
#include "duckdb/execution/expression_executor_state.hpp"
#include "duckdb/function/function.hpp"
#include "duckdb/function/scalar_function.hpp"
#include "duckdb/main/extension/extension_loader.hpp"

#include <array>
#include <span>
#include <string>
#include <string_view>
#include <utility>

namespace sq::extension {

namespace {

using dist::Family;
using dist::Kind;

/// The eight kinds, in the order the functions are registered.
constexpr std::array kinds = {Kind::pdf, Kind::logpdf, Kind::cdf, Kind::logcdf,
                              Kind::sf,  Kind::logsf,  Kind::ppf, Kind::isf};

/// A family and the SQL names of its parameters after x (or p).
struct Shape {
    /// The distribution.
    Family family;
    /// Its parameters' names, in the SQL function's order.
    std::span<const std::string_view> parameters;
};

constexpr std::array<std::string_view, 2> norm_parameters = {"mean", "sd"};
constexpr std::array<std::string_view, 1> df_parameters = {"df"};
constexpr std::array<std::string_view, 2> f_parameters = {"dfn", "dfd"};

/// The four families, each with its parameters: the table the 32 are built
/// from.
constexpr std::array shapes = {
    Shape{.family = Family::norm, .parameters = norm_parameters},
    Shape{.family = Family::t, .parameters = df_parameters},
    Shape{.family = Family::chi2, .parameters = df_parameters},
    Shape{.family = Family::f, .parameters = f_parameters},
};

/// Answer a one-parameter family's `kind` over a chunk: x (or p) and its
/// parameter.
/// @tparam Answer The dist group's function: t or chi2.
/// @param name The SQL function's name, for the guard's message.
/// @param kind What it gives.
/// @param args The chunk: x (or p), then the parameter.
/// @param result The answers, NULL where an argument is NULL.
template <double (*Answer)(Kind, double, double)>
void two(const std::string &name, Kind kind, duckdb::DataChunk &args, duckdb::Vector &result) {
    refusing(name, [&] {
        duckdb::BinaryExecutor::Execute<double, double, double>(
            args.data.at(0), args.data.at(1), result,
            [kind](double x, double parameter) { return Answer(kind, x, parameter); });
    });
}

/// Answer a two-parameter family's `kind` over a chunk: x (or p) and its two
/// parameters.
/// @tparam Answer The dist group's function: norm or f.
/// @param name The SQL function's name, for the guard's message.
/// @param kind What it gives.
/// @param args The chunk: x (or p), then the two parameters.
/// @param result The answers, NULL where an argument is NULL.
template <double (*Answer)(Kind, double, double, double)>
void three(const std::string &name, Kind kind, duckdb::DataChunk &args, duckdb::Vector &result) {
    refusing(name, [&] {
        duckdb::TernaryExecutor::Execute<double, double, double, double>(
            args.data.at(0), args.data.at(1), args.data.at(2), result,
            [kind](double x, double first, double second) {
                return Answer(kind, x, first, second);
            });
    });
}

/// Return the body of sqlearn_<family>_<kind>.
/// @param family The distribution.
/// @param kind What it gives.
/// @return The body DuckDB calls a chunk at a time.
duckdb::scalar_function_t body(Family family, Kind kind) {
    auto name = dist::sql_name(family, kind);
    switch (family) {
    case Family::norm:
        return [name = std::move(name), kind](duckdb::DataChunk &args, duckdb::ExpressionState &,
                                              duckdb::Vector &result) {
            three<&dist::norm>(name, kind, args, result);
        };
    case Family::t:
        return [name = std::move(name), kind](duckdb::DataChunk &args, duckdb::ExpressionState &,
                                              duckdb::Vector &result) {
            two<&dist::t>(name, kind, args, result);
        };
    case Family::chi2:
        return [name = std::move(name), kind](duckdb::DataChunk &args, duckdb::ExpressionState &,
                                              duckdb::Vector &result) {
            two<&dist::chi2>(name, kind, args, result);
        };
    case Family::f:
        return [name = std::move(name), kind](duckdb::DataChunk &args, duckdb::ExpressionState &,
                                              duckdb::Vector &result) {
            three<&dist::f>(name, kind, args, result);
        };
    }
    return nullptr;
}

/// Build sqlearn_<family>_<kind>: x (or p) then the family's parameters, each
/// DOUBLE and named, the result DOUBLE; NULL in, NULL out by DuckDB's
/// default; fallible, since a refusal stops the query.
/// @param shape The family and its parameters.
/// @param kind What it gives.
/// @return The function, to register.
duckdb::ScalarFunction make_function(const Shape &shape, Kind kind) {
    duckdb::vector<duckdb::FunctionParameter> parameters;
    parameters.emplace_back(duckdb::Identifier(dist::first_argument(kind)),
                            duckdb::LogicalType::DOUBLE);
    for (const auto parameter : shape.parameters) {
        parameters.emplace_back(duckdb::Identifier(parameter), duckdb::LogicalType::DOUBLE);
    }
    duckdb::ScalarFunction made(
        duckdb::Identifier(dist::sql_name(shape.family, kind)),
        duckdb::FunctionSignature(std::move(parameters), duckdb::LogicalType::DOUBLE),
        body(shape.family, kind));
    made.SetFallible();
    return made;
}

} // namespace

void register_dist(duckdb::ExtensionLoader &loader) {
    for (const auto &shape : shapes) {
        for (const auto kind : kinds) {
            loader.RegisterFunction(make_function(shape, kind));
        }
    }
}

} // namespace sq::extension
