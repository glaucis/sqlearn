/// @file
/// The 32 distribution functions, sqlearn_<family>_<kind>, built from one
/// table: each family's parameters after x (or p), each of the eight kinds,
/// every argument DOUBLE (DuckDB casts any numeric type to it) and the result
/// DOUBLE. DuckDB's executor reads the vectors, flat, constant or dictionary
/// alike, and gives NULL for a row with a NULL argument without calling the
/// body; every other row is answered by the dist group, which knows no
/// DuckDB. A NaN argument is refused by default and answered with NaN under
/// `SET sqlearn_nan = 'propagate'` (the group itself keeps NaN in, NaN out;
/// the setting is read here, a chunk at a time). A refusal (sqlearn's error, its message beginning
/// with the function's name) stops the query as DuckDB's InvalidInputException; an error Boost.Math
/// still reports reaches the user as DuckDB's internal error through the guard, never a crash
/// (guard.hpp). Every argument a constant is answered once, as a constant, by the executor itself
/// (docs/specs/native-engine-phase-3b.md §4.1 to §4.3).
#include "dist_functions.hpp"

#include "guard.hpp"

#include "core/error.hpp"

#include "dist/dist.hpp"

// The executors' vector types and GetTypeId, which their templates
// instantiate: include-what-you-use counts them used, misc-include-cleaner
// does not.
#include "duckdb/common/enums/set_scope.hpp"
#include "duckdb/common/enums/vector_type.hpp" // IWYU pragma: keep
#include "duckdb/common/exception.hpp"
#include "duckdb/common/identifier.hpp"
#include "duckdb/common/type_util.hpp" // IWYU pragma: keep
#include "duckdb/common/types.hpp"
#include "duckdb/common/types/data_chunk.hpp"
#include "duckdb/common/types/value.hpp"
#include "duckdb/common/types/vector.hpp"
#include "duckdb/common/vector.hpp"
#include "duckdb/common/vector_operations/binary_executor.hpp"
#include "duckdb/common/vector_operations/ternary_executor.hpp"
#include "duckdb/execution/expression_executor_state.hpp"
#include "duckdb/function/function.hpp"
#include "duckdb/function/scalar_function.hpp"
#include "duckdb/main/client_context.hpp"
#include "duckdb/main/config.hpp"
#include "duckdb/main/database.hpp"
#include "duckdb/main/extension/extension_loader.hpp"
#include "duckdb/main/setting_info.hpp"

#include <array>
#include <cmath>
#include <cstddef>
#include <format>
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

/// The name of the setting that decides what a NaN argument does.
constexpr std::string_view nan_setting = "sqlearn_nan";
/// The setting's two values.
constexpr std::string_view refuse_nan = "refuse";
constexpr std::string_view propagate_nan = "propagate";

/// Return whether this query's NaN arguments are answered with NaN
/// (`sqlearn_nan` = 'propagate') and not refused (the default). It is read
/// once a chunk, from the client's own settings, and a query's settings do
/// not change while it runs.
/// @param state The executor's state, which knows the client's context.
/// @return True under 'propagate'; false under 'refuse', unset, or when the
/// executor has no client context.
bool propagates_nan(duckdb::ExpressionState &state) {
    if (!state.HasContext()) {
        return false;
    }
    duckdb::Value value;
    if (!state.GetContext().TryGetCurrentSetting(duckdb::Identifier(std::string(nan_setting)),
                                                 value)) {
        return false;
    }
    return value.ToString() == propagate_nan;
}

/// Refuse a NaN argument, in sqlearn's form (the group's own primitive keeps
/// NaN in, NaN out; the setting decides here).
/// @param name The SQL function's name, which the message begins with.
/// @param argument The argument's SQL name.
/// @throws sq::core::Error always.
[[noreturn]] void nan_refused(const std::string &name, std::string_view argument) {
    throw core::Error(
        std::format("{}: {} is NaN", name, argument),
        "a NaN has no probability; it usually means a constant column or a bug upstream",
        std::format("filter it with WHERE NOT isnan({}), or SET {} = '{}' to get NaN back",
                    argument, nan_setting, propagate_nan));
}

/// Refuse `value` when it is NaN and NaN is not propagated.
/// @param propagate Whether NaN is answered with NaN.
/// @param name The SQL function's name.
/// @param argument The argument's SQL name.
/// @param value The argument's value on this row.
void check_nan(bool propagate, const std::string &name, std::string_view argument, double value) {
    if (!propagate && std::isnan(value)) {
        nan_refused(name, argument);
    }
}

/// The SQL names of a function's arguments, in order: x (or p) then the
/// family's parameters.
using Names = std::array<std::string_view, 3>;

/// Answer a one-parameter family's `kind` over a chunk: x (or p) and its
/// parameter.
/// @tparam Answer The dist group's function: t or chi2.
/// @param name The SQL function's name, for the guard's message.
/// @param names Its arguments' SQL names.
/// @param kind What it gives.
/// @param state The executor's state: the client's settings.
/// @param args The chunk: x (or p), then the parameter.
/// @param result The answers, NULL where an argument is NULL.
template <double (*Answer)(Kind, double, double)>
void two(const std::string &name, const Names &names, Kind kind, duckdb::ExpressionState &state,
         duckdb::DataChunk &args, duckdb::Vector &result) {
    refusing(name, [&] {
        const bool propagate = propagates_nan(state);
        duckdb::BinaryExecutor::Execute<double, double, double>(
            args.data.at(0), args.data.at(1), result, [&](double x, double parameter) {
                check_nan(propagate, name, names.at(0), x);
                check_nan(propagate, name, names.at(1), parameter);
                return Answer(kind, x, parameter);
            });
    });
}

/// Answer a two-parameter family's `kind` over a chunk: x (or p) and its two
/// parameters.
/// @tparam Answer The dist group's function: norm or f.
/// @param name The SQL function's name, for the guard's message.
/// @param names Its arguments' SQL names.
/// @param kind What it gives.
/// @param state The executor's state: the client's settings.
/// @param args The chunk: x (or p), then the two parameters.
/// @param result The answers, NULL where an argument is NULL.
template <double (*Answer)(Kind, double, double, double)>
void three(const std::string &name, const Names &names, Kind kind, duckdb::ExpressionState &state,
           duckdb::DataChunk &args, duckdb::Vector &result) {
    refusing(name, [&] {
        const bool propagate = propagates_nan(state);
        duckdb::TernaryExecutor::Execute<double, double, double, double>(
            args.data.at(0), args.data.at(1), args.data.at(2), result,
            [&](double x, double first, double second) {
                check_nan(propagate, name, names.at(0), x);
                check_nan(propagate, name, names.at(1), first);
                check_nan(propagate, name, names.at(2), second);
                return Answer(kind, x, first, second);
            });
    });
}

/// Return the body of sqlearn_<family>_<kind>.
/// @param shape The family and its parameters.
/// @param kind What it gives.
/// @return The body DuckDB calls a chunk at a time.
duckdb::scalar_function_t body(const Shape &shape, Kind kind) {
    auto name = dist::sql_name(shape.family, kind);
    Names names;
    names.at(0) = dist::first_argument(kind);
    for (std::size_t i = 0; i < shape.parameters.size(); ++i) {
        names.at(i + 1) = shape.parameters.subspan(i, 1).front();
    }
    switch (shape.family) {
    case Family::norm:
        return [name = std::move(name), names, kind](duckdb::DataChunk &args,
                                                     duckdb::ExpressionState &state,
                                                     duckdb::Vector &result) {
            three<&dist::norm>(name, names, kind, state, args, result);
        };
    case Family::t:
        return [name = std::move(name), names, kind](duckdb::DataChunk &args,
                                                     duckdb::ExpressionState &state,
                                                     duckdb::Vector &result) {
            two<&dist::t>(name, names, kind, state, args, result);
        };
    case Family::chi2:
        return [name = std::move(name), names, kind](duckdb::DataChunk &args,
                                                     duckdb::ExpressionState &state,
                                                     duckdb::Vector &result) {
            two<&dist::chi2>(name, names, kind, state, args, result);
        };
    case Family::f:
        return [name = std::move(name), names, kind](duckdb::DataChunk &args,
                                                     duckdb::ExpressionState &state,
                                                     duckdb::Vector &result) {
            three<&dist::f>(name, names, kind, state, args, result);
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
        body(shape, kind));
    made.SetFallible();
    return made;
}

/// Refuse a value of `sqlearn_nan` that is neither of the two, at SET, in
/// sqlearn's form (an unset option is its default, 'refuse').
/// @param value The value being set; a RESET gives the default.
/// @throws duckdb::InvalidInputException when it is neither.
void check_nan_setting(duckdb::ClientContext &, duckdb::SetScope, duckdb::Value &value) {
    const auto text = value.ToString();
    if (text == refuse_nan || text == propagate_nan) {
        return;
    }
    throw duckdb::InvalidInputException(message(
        nan_setting, std::format("'{}' is neither '{}' nor '{}'", text, refuse_nan, propagate_nan),
        "sqlearn_nan decides what a NaN argument of a sqlearn_* distribution function does: it "
        "is refused, or answered with NaN",
        std::format("SET {} = '{}' (the default) or SET {} = '{}'", nan_setting, refuse_nan,
                    nan_setting, propagate_nan)));
}

/// Register `sqlearn_nan`, a VARCHAR option, 'refuse' by default.
/// @param db The database being opened.
void register_nan_setting(duckdb::DatabaseInstance &db) {
    duckdb::DBConfig::GetConfig(db).AddExtensionOption(
        duckdb::Identifier(std::string(nan_setting)),
        "What a NaN argument of a sqlearn_* distribution function does: 'refuse' (the default) "
        "stops the query, 'propagate' answers NaN",
        duckdb::LogicalType::VARCHAR, duckdb::Value(std::string(refuse_nan)), check_nan_setting);
}

} // namespace

void register_dist(duckdb::ExtensionLoader &loader) {
    register_nan_setting(loader.GetDatabaseInstance());
    for (const auto &shape : shapes) {
        for (const auto kind : kinds) {
            loader.RegisterFunction(make_function(shape, kind));
        }
    }
}

} // namespace sq::extension
